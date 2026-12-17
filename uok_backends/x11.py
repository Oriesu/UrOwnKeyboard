import shlex
from .result import ActivationResult
from .session import is_wayland
from .source_utils import run

def query():
    return run(["setxkbmap", "-query"])

def parse_query_text(text):
    data = {}
    for line in (text or "").splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        data[key.strip()] = value.strip()
    return data

def current_layout():
    result = query()
    if result.returncode != 0:
        return ""
    return parse_query_text(result.stdout).get("layout", "")


def current_spec():
    if is_wayland():
        return ""
    result = query()
    if result.returncode != 0:
        return ""
    data = parse_query_text(result.stdout)
    layout_raw = (data.get("layout") or "").strip()
    variant_raw = (data.get("variant") or "").strip()
    if not layout_raw:
        return ""
    layouts = [x.strip() for x in layout_raw.split(",") if x.strip()]
    variants = [x.strip() for x in variant_raw.split(",")] if variant_raw else []
    if not layouts:
        return ""
    while len(variants) < len(layouts):
        variants.append("")
    layout = layouts[0]
    variant = variants[0]
    return f"{layout}({variant})" if variant else layout

def source_to_setxkbmap_cmd(source_type, source_id):
    if source_type != "xkb" or not source_id:
        return None
    if "+" in source_id:
        layout, variant = source_id.split("+", 1)
        return f"setxkbmap {shlex.quote(layout)} {shlex.quote(variant)}"
    return f"setxkbmap {shlex.quote(source_id)}"

def apply_source(source_type, source_id):
    cmd = source_to_setxkbmap_cmd(source_type, source_id)
    if not cmd:
        return ActivationResult.fail("Fuente XKB no válida para X11.",f"{source_type}:{source_id}")
    result = run(shlex.split(cmd))
    if result.returncode != 0:
        return ActivationResult.fail("No se pudo aplicar setxkbmap.",(result.stdout + "\n" + result.stderr).strip())
    return ActivationResult.ok_result("Fuente X11 aplicada.")
