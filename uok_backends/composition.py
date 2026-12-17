"""Portable, versioned composition dictionaries. No keyboard interception or publication."""
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import unicodedata
from .user_xkb import atomic_write, PublicationError


class CompositionError(ValueError):
    pass


_ID = re.compile(r"[a-z][a-z0-9_]{0,63}")
_CODE = re.compile(r"[a-z]{1,32}")
_MAX_RULES = 100000
_MAX_BYTES = 32 * 1024 * 1024


def _text(value, label, maximum):
    if (not isinstance(value, str) or not value.strip() or len(value) > maximum
            or any(unicodedata.category(c) in ('Cc', 'Cs') for c in value)):
        raise CompositionError(f"{label}: texto vacío, demasiado largo o con caracteres de control.")
    return value


@dataclass(frozen=True)
class Rule:
    code: str
    output: str
    priority: int = 0


@dataclass(frozen=True)
class Dictionary:
    id: str
    name: str
    rules: tuple

    def as_dict(self):
        return {'version': 1, 'id': self.id, 'name': self.name,
                'rules': [{'code': r.code, 'output': r.output, 'priority': r.priority} for r in self.rules]}


def parse(data):
    if not isinstance(data, dict) or set(data) != {'version', 'id', 'name', 'rules'} or type(data['version']) is not int or data['version'] != 1:
        raise CompositionError('Formato de diccionario UOK desconocido; se requiere versión 1.')
    ident = data['id']
    if not isinstance(ident, str) or not _ID.fullmatch(ident):
        raise CompositionError('ID: usa hasta 64 letras ASCII minúsculas, números o guiones bajos; comienza por letra.')
    name = _text(data['name'], 'Nombre', 120)
    rows = data['rules']
    if not isinstance(rows, list) or not 1 <= len(rows) <= _MAX_RULES:
        raise CompositionError('El diccionario requiere entre 1 y 100 000 reglas.')
    rules, seen = [], set()
    for i, row in enumerate(rows, 1):
        if not isinstance(row, dict) or set(row) != {'code', 'output', 'priority'}:
            raise CompositionError(f'Regla {i}: se requieren secuencia, resultado y prioridad.')
        code, output, priority = row['code'], row['output'], row['priority']
        if not isinstance(code, str) or not _CODE.fullmatch(code):
            raise CompositionError(f'Regla {i}: secuencia de 1–32 letras ASCII minúsculas.')
        _text(output, f'Regla {i}', 1024)
        if type(priority) is not int or not 0 <= priority <= 1000000:
            raise CompositionError(f'Regla {i}: prioridad entera de 0 a 1 000 000.')
        pair = (code, unicodedata.normalize('NFC', output))
        if pair in seen:
            raise CompositionError(f'Regla {i}: candidato duplicado para «{code}».')
        seen.add(pair)
        rules.append(Rule(code, output, priority))
    return Dictionary(ident, name, tuple(rules))


def encode(dictionary):
    validated = parse(dictionary.as_dict())
    raw = (json.dumps(validated.as_dict(), ensure_ascii=False, indent=2) + '\n').encode('utf-8')
    if len(raw) > _MAX_BYTES:
        raise CompositionError('Diccionario demasiado grande (máximo 32 MiB).')
    return raw


def load(path):
    path = Path(path)
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > _MAX_BYTES:
            raise CompositionError('Se requiere un archivo regular JSON de hasta 32 MiB.')
        with path.open('rb') as handle:
            raw = handle.read(_MAX_BYTES + 1)
        if len(raw) > _MAX_BYTES:
            raise CompositionError('Diccionario demasiado grande.')
        def unique(pairs):
            value = dict(pairs)
            if len(value) != len(pairs):
                raise CompositionError('El JSON contiene campos repetidos.')
            return value
        return parse(json.loads(raw.decode('utf-8'), object_pairs_hook=unique))
    except (OSError, UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise CompositionError(f'No se pudo leer el diccionario: {exc}') from exc


def candidates(dictionary, code):
    """Exact candidates ranked by priority; ties retain author order."""
    return sorted((r for r in dictionary.rules if r.code == code), key=lambda r: -r.priority)


def ambiguities(dictionary):
    """Count both multiple candidates and codes which prefix other codes."""
    counts = {}
    for rule in dictionary.rules:
        counts[rule.code] = counts.get(rule.code, 0) + 1
    prefixes = {code[:i] for code in counts for i in range(1, len(code)) if code[:i] in counts}
    return (sorted(code for code, count in counts.items() if count > 1), sorted(prefixes))


def root():
    home = Path.home().resolve()
    config = Path(os.environ.get('XDG_CONFIG_HOME') or home / '.config')
    path = config / 'teclado-indicador' / 'composition'
    if not path.is_absolute() or not path.is_relative_to(home) or path.resolve() != path:
        raise CompositionError('El directorio de diccionarios debe estar dentro de HOME y sin enlaces simbólicos.')
    return path


def _path(ident):
    if not isinstance(ident, str) or not _ID.fullmatch(ident):
        raise CompositionError('ID de diccionario no válido.')
    return root() / (ident + '.json')


def list_ids():
    return sorted(p.stem for p in root().glob('*.json') if _ID.fullmatch(p.stem) and p.is_file() and not p.is_symlink())


def get(ident):
    dictionary = load(_path(ident))
    if dictionary.id != ident:
        raise CompositionError('El ID del archivo no coincide con su contenido.')
    return dictionary


def save(dictionary, *, previous=None):
    """Create without replacing an existing dictionary; update only the expected version."""
    raw = encode(dictionary)
    path = _path(dictionary.id)
    path.parent.mkdir(parents=True, exist_ok=True)
    if previous is not None:
        if get(dictionary.id) != previous:
            raise CompositionError('El diccionario cambió desde que se abrió; vuelve a cargarlo.')
        atomic_write(path, raw)
    else:
        # Exclusive open prevents accidental replacement, even across instances.
        import tempfile
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
            tmp = Path(handle.name)
            try:
                handle.write(raw)
                handle.flush()
                os.fsync(handle.fileno())
                os.link(tmp, path)
            except FileExistsError as exc:
                raise CompositionError('Ya existe un diccionario con ese ID.') from exc
            finally:
                tmp.unlink(missing_ok=True)
    return path


def remove(dictionary):
    from . import composition_native
    if composition_native.publication(dictionary.id):
        raise CompositionError('Retira la publicación del método antes de eliminar el diccionario.')
    if get(dictionary.id) != dictionary:
        raise CompositionError('El diccionario cambió; vuelve a cargarlo antes de eliminarlo.')
    _path(dictionary.id).unlink()


def export(dictionary, path):
    try:
        atomic_write(Path(path), encode(dictionary))
    except (OSError, PublicationError) as exc:
        raise CompositionError(str(exc)) from exc
