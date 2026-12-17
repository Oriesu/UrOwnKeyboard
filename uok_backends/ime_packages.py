"""Debian/Ubuntu IME package inventory and explicit authenticated operations.

No package manager is run with privileges until the user chooses an operation.
Package grouping does not pretend uninstalled packages are live IBus engines.
"""
from dataclasses import dataclass
import os
from pathlib import Path
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET

from . import ime
from .result import ActivationResult

# Known standalone engines. Table data packages are discovered from APT.
# The same package can provide several distinct IBus engines.
KNOWN = {
    "ibus-libpinyin": ("Chinese", "Pinyin inteligente", ("libpinyin", "libbopomofo")),
    "ibus-pinyin": ("Chinese", "Pinyin", ("pinyin",)),
    "ibus-sunpinyin": ("Chinese", "SunPinyin", ("sunpinyin",)),
    "ibus-rime": ("Chinese / multilingual", "Rime", ("rime",)),
    "ibus-chewing": ("Chinese", "Chewing (Zhuyin)", ("chewing",)),
    "ibus-libzhuyin": ("Chinese", "Zhuyin", ("libzhuyin",)),
    "ibus-cangjie": ("Chinese", "Cangjie", ("cangjie",)),
    "ibus-mozc": ("Japanese", "Mozc", ("mozc-jp", "mozc-on", "mozc-off")),
    "ibus-anthy": ("Japanese", "Anthy", ("anthy",)),
    "ibus-skk": ("Japanese", "SKK", ("skk",)),
    "ibus-kkc": ("Japanese", "Kana Kanji", ("kkc",)),
    "ibus-hangul": ("Korean", "Hangul", ("hangul",)),
    "ibus-unikey": ("Vietnamese", "UniKey", ("Unikey", "unikey")),
    "ibus-libthai": ("Thai", "LibThai", ("libthai",)),
    "ibus-m17n": ("Multilingual / Hindi / Bengali / Arabic / Tibetan", "m17n (varios idiomas)", ()),
    "ibus-avro": ("Bengali", "Avro", ("avro",)),
    "ibus-typing-booster": ("Multilingual", "Typing Booster", ("typing-booster",)),
}


@dataclass(frozen=True)
class Package:
    name: str
    label: str
    language: str
    installed: bool
    available: bool


@dataclass(frozen=True)
class Row:
    engine: str
    package: str
    label: str
    language: str
    installed: bool
    available: bool
    configured: bool
    active: bool
    ready: bool
    custom: str = ""
    published: bool = False

    @property
    def present(self):
        """Local installation/publication, independent of activation."""
        return self.published if self.custom else self.installed


def display_state(row, current, real_engine):
    """Accessible text plus a theme-native symbol; never infer installation from selection."""
    if row.engine and current == ("ibus", row.engine):
        if real_engine == row.engine:
            if row.present:
                return "Activo", "media-playback-start-symbolic"
            return "Activo · instalación no confirmada", "dialog-warning-symbolic"
        return "Seleccionado · IBus no confirmado", "dialog-warning-symbolic"
    if row.custom:
        if row.published:
            return ("Publicado" if row.ready else "Publicado · pendiente de IBus o cambios",
                    "emblem-ok-symbolic")
        return "Diccionario local", ""
    if row.installed:
        return ("Instalado" if row.ready else "Instalado · pendiente de IBus",
                "emblem-ok-symbolic")
    if row.configured:
        return "Configurado · no disponible", "dialog-warning-symbolic"
    return "Disponible para instalar" if row.available else "No disponible", ""


def _run(args, timeout=8):
    try:
        return subprocess.run(args, text=True, capture_output=True, timeout=timeout,
                              env={**os.environ, "LC_ALL": "C"})
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ime.IMEError("Gestor de paquetes no disponible: " + str(exc)) from exc


def is_package(name):
    if name in KNOWN:
        return True
    return bool(re.fullmatch(r"ibus-table-[a-z0-9](?:[a-z0-9+.-]*[a-z0-9])?", name)) and not name.endswith(
        ("-common", "-dbgsym", "-dev", "-doc", "-tests", "-data"))


def package_actions_available():
    return all(shutil.which(x) for x in ("apt-cache", "apt-get", "dpkg-query", "dpkg", "pkexec"))


def package_inventory():
    available = {}
    installed = set()
    catalog = _run(["apt-cache", "search", "--names-only", "^ibus-"])
    if catalog.returncode:
        raise ime.IMEError("APT no pudo consultar sus repositorios locales.")
    for line in catalog.stdout.splitlines():
        name, sep, desc = line.partition(" - ")
        if sep and is_package(name):
            available[name] = desc
    status = _run(["dpkg-query", "-W", "-f=${binary:Package}\\t${db:Status-Status}\\n", "ibus-*"])
    if status.returncode not in (0, 1):
        raise ime.IMEError("No se pudo consultar la lista de paquetes instalados.")
    for line in status.stdout.splitlines():
        name, sep, state = line.partition("\t")
        name = name.split(":")[0]
        if sep and state == "installed" and is_package(name):
            installed.add(name)
    packages = {}
    for name in sorted(set(available) | installed):
        table = name.removeprefix("ibus-table-")
        table_lang = ("Chinese" if table.startswith(("cangjie", "canton", "wubi", "array", "erbi", "quick", "zhuyin", "pinyin", "stroke", "cns11643")) else
                      "Thai" if table.startswith("thai") else
                      "Vietnamese" if table.startswith("vi") else
                      "Multilingual" if name.startswith("ibus-table-") else "")
        lang, label, _ = KNOWN.get(name, (table_lang, available.get(name, name), ()))
        packages[name] = Package(name, label, lang, name in installed, name in available)
    return packages


def _owned_engines(package):
    """Use installed component declarations and table filenames, never execute them."""
    result = _run(["dpkg-query", "-L", package])
    if result.returncode:
        return set()
    names = set()
    for line in result.stdout.splitlines():
        path = Path(line)
        if path.parent == Path("/usr/share/ibus/component") and path.suffix == ".xml":
            try:
                root = ET.parse(path).getroot()
                names.update(n.text for n in root.findall(".//engine/name") if n.text)
            except (OSError, ET.ParseError):
                continue
        if path.parent == Path("/usr/share/ibus-table/tables") and path.suffix == ".db" and path.is_file():
            names.add("table:" + path.stem)
    return names


def providers(packages, engine_ids):
    result = {}
    for package in packages.values():
        if not package.installed:
            continue
        names = _owned_engines(package.name)
        names.update(KNOWN.get(package.name, ("", "", ()))[2])
        for engine in engine_ids:
            if engine in names or (engine.startswith("table:") and any(n.casefold() == engine.casefold() for n in names)) or (package.name == "ibus-m17n" and engine.startswith("m17n:")):
                result.setdefault(engine, set()).add(package.name)
    return {engine: next(iter(names)) for engine, names in result.items() if len(names) == 1}


def require_installed_engine(engine):
    """The IBus registry is a cache, not proof of package installation."""
    packages = package_inventory()
    if engine not in providers(packages, {engine}):
        raise ime.IMEError("No se ha verificado la instalación del motor " + engine
                           + ". Instálalo antes de activarlo; la caché de IBus no es suficiente.")


def catalog():
    rows, warning = ime.inventory()
    try:
        packages = package_inventory()
    except ime.IMEError as exc:
        packages = {}
        warning = "; ".join(filter(None, (warning, str(exc))))
    current = ime.bridge.current_source() if ime.is_gnome_wayland() else None
    ids = {e.id for e, _, _ in rows}
    try:
        owner = providers(packages, ids)
    except ime.IMEError as exc:
        owner = {}
        warning = "; ".join(filter(None, (warning, str(exc))))
    result = []
    shown = set()
    for engine, announced, configured in rows:
        package = owner.get(engine.id, "")
        verified = bool(package and packages[package].installed)
        if verified:
            shown.add(package)
        # Keep configured missing sources visible for diagnosis, but never
        # present a cached orphan as installed or eligible for activation.
        if not verified and not configured and not engine.id.startswith("m17n:t:uok-"):
            continue
        result.append(Row(engine.id, package, engine.label, engine.language,
                          verified, bool(package and packages[package].available), configured,
                          current == ("ibus", engine.id), bool(announced and verified)))
    for package in packages.values():
        if package.name not in shown:
            result.append(Row("", package.name, package.label, package.language, package.installed,
                              package.available, False, False, False))
    from . import composition as c, composition_native as native
    try:
        local_ids = c.list_ids()
        for ident in local_ids:
            try:
                dictionary = c.get(ident)
                published = native.publication(ident)
                engine = native.engine_id(ident)
                live = next((row for row in result if row.engine == engine), None)
                if live:
                    result.remove(live)
                ready = bool(published and live and live.ready and
                             native._owned(ident)[0] == native.compile_mim(dictionary))
                result.append(Row(engine, "", dictionary.name, "Personalizado", published, True,
                                  bool(live and live.configured), current == ("ibus", engine),
                                  ready, ident, published))
            except (c.CompositionError, OSError) as exc:
                warning = "; ".join(filter(None, (warning, str(exc))))
        # A stale engine can remain in the native cache after unpublication.
        result = [row for row in result if row.custom or not row.engine.startswith("m17n:t:uok-")
                  or row.configured]
    except (c.CompositionError, OSError) as exc:
        warning = "; ".join(filter(None, (warning, str(exc))))
    return sorted(result, key=lambda row: (row.language.casefold(), row.label.casefold(), row.package)), warning, current



def activate_package(package, engine=None):
    """Resolve an installed package only to a unique, live, owned engine."""
    packages = package_inventory()
    item = packages.get(package)
    if not item or not item.installed or not is_package(package):
        raise ime.IMEError("El paquete no está instalado.")
    def matches(engines):
        owner = providers(packages, {e.id for e in engines})
        return [e for e in engines if owner.get(e.id) == package and (not engine or e.id == engine)]
    try:
        engines = ime.installed_engines()
    except ime.IMEError:
        engines = []
    found = matches(engines)
    if not found:
        engines = ime.refresh_registry(lambda live: bool(matches(live)))
        found = matches(engines)
    if len(found) != 1:
        raise ime.IMEError("El paquete ofrece varios métodos; selecciona uno de sus motores en el catálogo: "
                           + ", ".join(e.label for e in found))
    return ime.activate(found[0].id)


def _privileged(args):
    # No shell, no user-provided arbitrary command, no credentials handled by UOK.
    try:
        result = subprocess.run(["pkexec", *args], text=True, capture_output=True,
                                stdin=subprocess.DEVNULL, env={**os.environ, "LC_ALL": "C"})
    except OSError as exc:
        raise ime.IMEError("No se pudo iniciar la autorización de paquetes: " + str(exc)) from exc
    if result.returncode:
        raise ime.IMEError("Operación de paquetes no completada: " + (result.stderr or result.stdout).strip()[-1500:])


def install(package):
    packages = package_inventory()
    item = packages.get(package)
    if not package_actions_available() or not item or not item.available or not is_package(package):
        raise ime.IMEError("Paquete no disponible en los repositorios locales o falta pkexec/APT.")
    if item.installed:
        return ActivationResult.ok_result("El paquete ya está instalado.")
    _privileged(["/usr/bin/apt-get", "--yes", "--no-remove", "--no-install-recommends", "install", package])
    if not package_inventory().get(package, item).installed:
        raise ime.IMEError("APT no confirmó la instalación.")
    return ActivationResult.ok_result("Paquete instalado. Selecciona Activar para recargar IBus si el motor aún no aparece.")


def uninstall(package):
    packages = package_inventory()
    item = packages.get(package)
    if not package_actions_available() or not item or not item.installed or not is_package(package):
        raise ime.IMEError("Paquete no instalado o gestor de paquetes no disponible.")
    if not ime.is_gnome_wayland():
        raise ime.IMEError("Retirada protegida disponible por ahora en GNOME Wayland.")
    if package == "ibus-m17n":
        from . import composition as c, composition_native as native
        try:
            if any(native.publication(ident) for ident in c.list_ids()):
                raise ime.IMEError("Retira primero los métodos personalizados publicados mediante m17n.")
        except (c.CompositionError, OSError) as exc:
            raise ime.IMEError(str(exc)) from exc
    sources = ime.system.strict_gnome_sources()
    current = ime.bridge.current_source()
    if sources is None or current not in sources or current[0] != "xkb":
        raise ime.IMEError("Desactiva el método activo y selecciona una distribución normal antes de desinstalar.")
    live = {e.id for e in ime.installed_engines()}
    configured = {sid for kind, sid in sources if kind == "ibus" and ime.valid_engine(sid)}
    owner = providers(packages, live | configured)
    # A configured unknown provider could depend on this package; do not guess.
    if configured - owner.keys():
        raise ime.IMEError("No se puede verificar el paquete de todas las fuentes IME configuradas.")
    related = [sid for sid in configured if owner.get(sid) == package]
    simulation = _run(["apt-get", "-s", "remove", package], timeout=20)
    removals = {line.split()[1].split(":")[0] for line in simulation.stdout.splitlines()
                if line.startswith("Remv ") and len(line.split()) >= 2}
    if simulation.returncode or removals != {package} or any(line.startswith("Inst ") for line in simulation.stdout.splitlines()):
        raise ime.IMEError("La retirada afectaría a otros paquetes o no se pudo verificar. No se realizará.")
    after = [item for item in sources if item not in {("ibus", sid) for sid in related}]
    detached = False
    try:
        if after != sources:
            ime.profile_removal._write_sources(sources, after)
            detached = True
            if not all(ime._confirm(("ibus", sid), False) for sid in related):
                raise ime.IMEError("GNOME no confirmó la retirada de las fuentes.")
        if ime.system.strict_gnome_sources() != after or ime.bridge.current_source() != current:
            raise ime.IMEError("Las fuentes cambiaron antes de desinstalar; repite la operación.")
        # dpkg enforces reverse dependencies at execution, and removes only
        # the named package; no autoremove, purge or forced dependency flags.
        _privileged(["/usr/bin/dpkg", "--remove", package])
    except (ime.IMEError, ime.PublicationError, OSError) as exc:
        if detached and ime.system.strict_gnome_sources() == after and ime.bridge.current_source() == current:
            try:
                remaining = package_inventory().get(package)
                if remaining and remaining.installed:
                    ime.profile_removal._write_sources(after, sources)
            except (ime.IMEError, ime.PublicationError, OSError) as rollback:
                raise ime.IMEError(f"{exc}; no se pudo restaurar la lista: {rollback}") from exc
        raise ime.IMEError(str(exc)) from exc
    remaining = package_inventory().get(package)
    if remaining and remaining.installed:
        raise ime.IMEError("No se confirmó la desinstalación.")
    removed = {sid for sid in live | configured if owner.get(sid) == package}
    try:
        ime.refresh_registry(lambda engines: not any(e.id in removed for e in engines))
    except ime.IMEError as exc:
        return ActivationResult.ok_result("Paquete desinstalado; los motores sin instalación quedan bloqueados. "
                                          "No se confirmó la recarga de IBus: " + str(exc))
    return ActivationResult.ok_result("Paquete desinstalado y caché de IBus recargada; se conservan los diccionarios del usuario.")
