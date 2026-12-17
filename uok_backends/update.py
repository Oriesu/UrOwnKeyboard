"""Per-user UOK updates. Never run as root or modify keyboard profiles."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import sys
import time
import subprocess
import tempfile

BRANCH = "feat/user-xkb-backend"
UUID = "input-source-bridge@urownkeyboard"
BIN = Path(".local/bin")
EXT = Path(".local/share/gnome-shell/extensions")
STATE = Path(".local/state/urownkeyboard")
PROGRAMS = ("uok", "teclado-indicador.py", "uok-layout-editor.py")
FILES = PROGRAMS + ("uok_xkb_symbols.py", "uok_xkb_sources.py")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read(path):
    if path.resolve() != path or (path.exists() and not path.is_file()):
        raise ValueError(f"Ruta no segura: {path}")
    return path.read_bytes() if path.exists() else None


def replace(path, data, mode):
    if data is None:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        tmp = Path(out.name)
        try:
            out.write(data)
            out.flush()
            os.fchmod(out.fileno(), mode)
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def extensions(*args):
    result = subprocess.run(["gnome-extensions", *args], capture_output=True,
                            text=True, timeout=8, env=dict(os.environ, LC_ALL="C"))
    return result.stdout if result.returncode == 0 else None


def report(home):
    path = home / EXT / UUID / "metadata.json"
    if not path.is_file():
        return
    version = json.loads(path.read_bytes())["version"]
    try:
        info = extensions("info", UUID) or ""
    except (OSError, subprocess.TimeoutExpired):
        info = ""
    match = re.search(r"Version:\s*(\d+)", info)
    active = re.search(r"State:\s*ACTIVE\b", info)
    loaded = match.group(1) if match else "desconocida"
    print(f"Puente GNOME instalado v{version}. GNOME informa de la versión {loaded}.")
    if loaded != str(version):
        print("No se pudo confirmar la nueva versión. Cierra sesión y vuelve a entrar.")
    elif not active:
        print("Puente inactivo. Para activar los atajos usa uok shortcuts setup.")


def obsolete_probes(root, home):
    # Only remove exact packaged byte copies confirmed disabled by Shell.
    try:
        disabled = set((extensions("list", "--disabled") or "").splitlines())
    except (OSError, subprocess.TimeoutExpired):
        return {}
    changes = {}
    for kind in ("group", "state"):
        uuid = kind + "-probe@urownkeyboard"
        folder = EXT / uuid
        source = root / "experiments" / ("gnome-" + kind + "-probe")
        if not (home / folder).exists():
            continue
        paths = [folder / name for name in ("extension.js", "metadata.json")]
        if uuid in disabled and all((source / p.name).is_file() and
                read(home / p) == (source / p.name).read_bytes() for p in paths):
            changes.update(dict.fromkeys(paths))
        else:
            print("Extensión experimental conservada (activa, modificada o sin verificar):", uuid)
    return changes


def deploy(root, home):
    manifest = STATE / "files.json"
    previous = json.loads(read(home / manifest) or b"{}")
    desired = {BIN / name: (root / name).read_bytes() for name in FILES}
    for path in (root / "uok_backends").glob("*.py"):
        desired[BIN / "uok_backends" / path.name] = path.read_bytes()
    if BIN / "uok_backends/update.py" not in desired:
        raise ValueError("Faltan módulos de UOK")
    for path, data in desired.items():
        compile(data, str(path), "exec")
    if shutil.which("gnome-shell") or (home / EXT / UUID).exists():
        for path in (root / "gnome-extension").iterdir():
            if path.suffix in (".js", ".json"):
                desired[EXT / UUID / path.name] = path.read_bytes()
        meta = json.loads(desired[EXT / UUID / "metadata.json"])
        if meta["uuid"] != UUID or not all(EXT / UUID / name in desired
                                            for name in ("extension.js", "shortcuts.js", "panel.js")):
            raise ValueError("Puente de GNOME incompleto")
    changes = dict(desired)
    for name, checksum in previous.items():
        path = Path(name)
        if path in desired or path.parent not in (BIN / "uok_backends", EXT / UUID):
            continue
        old = read(home / path)
        if old is not None and digest(old) == checksum:
            changes[path] = None
        elif old is not None:
            print("Archivo modificado conservado:", path)
    probes = obsolete_probes(root, home)
    changes.update(probes)
    changes[manifest] = json.dumps({str(p): digest(d) for p, d in desired.items()},
                                   sort_keys=True).encode()
    undo = []
    try:
        for relative, data in changes.items():
            path = home / relative
            old = read(path)
            mode = path.stat().st_mode & 0o777 if old is not None else 0o600
            new_mode = 0o755 if relative in [BIN / n for n in PROGRAMS] else 0o644
            if old == data and (data is None or mode == new_mode):
                continue
            replace(path, data, new_mode)
            undo.append((path, old, mode))
            if read(path) != data:
                raise ValueError(f"Falló la verificación de {path}")
    except BaseException:
        for path, old, mode in reversed(undo):
            replace(path, old, mode)
        raise
    for folder in {p.parent for p in probes}:
        try:
            (home / folder).rmdir()
        except OSError:
            pass
    print("Archivos de usuario verificados. Cambios:", len(undo))
    if undo:
        print("Vuelve a abrir el editor. Ejecuta uok restart-indicator para renovar el indicador de esta sesión.")
    report(home)


def indicator_pids(home, proc=Path("/proc"), environment=None):
    """Match only our installed (or tracked checkout) Python indicator in this session."""
    environment = os.environ if environment is None else environment
    identity = {k: environment[k] for k in ("DISPLAY", "WAYLAND_DISPLAY", "DBUS_SESSION_BUS_ADDRESS")
                if environment.get(k)}
    if not identity:
        raise ValueError("Ejecuta esta orden desde un terminal de la sesión gráfica")
    targets = {str(home / BIN / "teclado-indicador.py")}
    repo = read(home / STATE / "repository")
    if repo:
        targets.add(str(Path(os.fsdecode(repo)) / "teclado-indicador.py"))
    for entry in proc.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            if entry.stat().st_uid != os.getuid():
                continue
            args = (entry / "cmdline").read_bytes().decode(errors="replace").split("\0")
            if len(args) < 2 or not Path(args[0]).name.startswith("python") or args[1] not in targets:
                continue
            env = dict(item.split("=", 1) for item in
                       (entry / "environ").read_bytes().decode(errors="replace").split("\0") if "=" in item)
            if all(env.get(k) == v for k, v in identity.items()):
                yield int(entry.name)
        except (OSError, ValueError):
            continue


def restart_indicator(home):
    if os.geteuid() == 0:
        raise ValueError("Ejecuta uok restart-indicator sin sudo")
    script = home / BIN / "teclado-indicador.py"
    if not script.is_file():
        raise ValueError("Indicador no instalado")
    for pid in list(indicator_pids(home)):
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
    # Do not launch a duplicate if an old process is still alive.
    for _ in range(20):
        if not list(indicator_pids(home)):
            break
        time.sleep(.1)
    else:
        raise ValueError("El indicador anterior sigue activo; cierra sesión y vuelve a entrar")
    cache = home / ".cache/urownkeyboard"
    cache.mkdir(parents=True, exist_ok=True)
    with (cache / "indicator.log").open("a") as log:
        process = subprocess.Popen(["/usr/bin/python3", str(script)], stdin=subprocess.DEVNULL,
                                   stdout=log, stderr=log, start_new_session=True,
                                   env=dict(os.environ, UOK_INDICATOR_RESTART="1"))
    time.sleep(.5)
    if process.poll() is not None:
        raise ValueError("No se pudo iniciar el indicador; consulta ~/.cache/urownkeyboard/indicator.log")
    print("Indicador UOK reiniciado; no se ha cambiado la fuente de entrada.")


def update(args):
    home = Path.home().resolve()
    if os.geteuid() == 0:
        raise ValueError("Ejecuta uok update sin sudo")
    state = home / STATE
    if state.resolve() != state:
        raise ValueError("Directorio de estado redirigido")
    state.mkdir(parents=True, exist_ok=True)
    with os.fdopen(os.open(state / "update.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600), "r+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        saved = read(state / "repository")
        root = Path(args.repo or (os.fsdecode(saved) if saved else home / "Development/UrOwnKeyboard")).expanduser().resolve()

        def git(*parts):
            return subprocess.check_output(["git", "-C", str(root), *parts], text=True).strip()

        if git("rev-parse", "--show-toplevel") != str(root):
            raise ValueError("Indica la raíz del repositorio con --repo")
        remote = git("remote", "get-url", "origin")
        if not re.fullmatch(r"(?:https://github\.com/|git@github\.com:)Oriesu/UrOwnKeyboard(?:\.git)?/?", remote, re.I):
            raise ValueError("El origen no corresponde a Oriesu/UrOwnKeyboard")
        if git("branch", "--show-current") != BRANCH or git("status", "--porcelain"):
            raise ValueError("Se necesita la rama " + BRANCH + " sin cambios locales. Se conserva tu trabajo.")
        git("fetch", "--no-tags", "origin", "refs/heads/" + BRANCH)
        target = git("rev-parse", "FETCH_HEAD")
        git("merge-base", "--is-ancestor", "HEAD", target)
        print("Local", git("rev-parse", "--short", "HEAD"), "→ remoto", target[:8])
        if args.check:
            report(home)
            return
        git("merge", "--ff-only", target)
        # Use only tracked files, excluding ignored caches and local modules.
        with tempfile.TemporaryDirectory() as temp:
            stage = Path(temp)
            for name in git("ls-tree", "-r", "--name-only", target, "--", *FILES,
                            "uok_backends", "gnome-extension", "experiments").splitlines():
                if name in FILES or name.endswith((".py", ".js", ".json")):
                    dest = stage / name
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(subprocess.check_output(["git", "-C", str(root), "show", target + ":" + name]))
            deploy(stage, home)
        replace(state / "repository", os.fsencode(root), 0o600)


def command(args):
    try:
        update(args)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        raise SystemExit(f"No se completó la actualización: {exc}") from exc


def register(sub):
    parser = sub.add_parser("update", help="Actualizar UOK para el usuario actual")
    parser.add_argument("--repo", help="Ruta del repositorio local")
    parser.add_argument("--check", action="store_true", help="Consultar sin instalar")
    parser.set_defaults(func=command)
