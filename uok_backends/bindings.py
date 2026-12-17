"""One physical trigger per profile. Logical targets never recurse."""
import json
import re
from . import profile_shortcuts as service, shortcut_model as model, manual_shortcuts, physical_keys

# The third field is a conventional accelerator, not an application guarantee.
CATALOG = {
    "undo": ("Edición", "Deshacer", "Ctrl+Z"),
    "redo": ("Edición", "Rehacer", "Ctrl+Shift+Z"),
    "copy": ("Edición", "Copiar", "Ctrl+C"),
    "paste": ("Edición", "Pegar", "Ctrl+V"),
    "cut": ("Edición", "Cortar", "Ctrl+X"),
    "select-all": ("Edición", "Seleccionar todo", "Ctrl+A"),
    "save": ("Edición", "Guardar", "Ctrl+S"),
    "find": ("Edición", "Buscar", "Ctrl+F"),
    "zoom": ("Accesibilidad", "Ampliar pantalla", None),
    "screenshot": ("Capturas de pantalla", "Capturar pantalla", None),
    "next-source": ("Escritura", "Cambiar fuente de entrada", None),
    "terminal": ("Lanzadores", "Abrir terminal", None),
    "switch-window": ("Navegación", "Cambiar de ventana", None),
    "lock": ("Sistema", "Bloquear pantalla", None),
    "mute": ("Sonido y medios", "Silenciar", None),
    "maximize": ("Ventanas", "Maximizar ventana", None),
}
CATALOG.update({
    "new": ("Edición", "Nuevo documento", "Ctrl+N"),
    "open": ("Edición", "Abrir documento", "Ctrl+O"),
    "print": ("Edición", "Imprimir", "Ctrl+P"),
    "save-as": ("Edición", "Guardar como", "Ctrl+Shift+S"),
    "paste-text": ("Edición", "Pegar sin formato", "Ctrl+Shift+V"),
    "new-tab": ("Navegador", "Nueva pestaña", "Ctrl+T"),
    "close-tab": ("Navegador", "Cerrar pestaña", "Ctrl+W"),
    "reopen-tab": ("Navegador", "Recuperar pestaña cerrada", "Ctrl+Shift+T"),
    "reload": ("Navegador", "Recargar", "Ctrl+R"),
    "address": ("Navegador", "Barra de direcciones", "Ctrl+L"),
    "history": ("Navegador", "Historial", "Ctrl+H"),
    "downloads": ("Navegador", "Descargas", "Ctrl+J"),
})
for category, actions in {
    "Accesibilidad": {"reader":"Lector de pantalla", "onscreen":"Teclado en pantalla",
        "contrast":"Alto contraste", "zoom-in":"Ampliar", "zoom-out":"Reducir",
        "text-size":"Texto grande", "mouse-keys":"Teclas del ratón"},
    "Capturas de pantalla": {"record":"Grabar pantalla", "shot-window":"Capturar ventana",
        "shot-area":"Capturar una selección", "shot-full":"Capturar toda la pantalla"},
    "Escritura": {"prev-source":"Cambiar a la fuente anterior", "compose":"Tecla de composición"},
    "Lanzadores": {"browser":"Navegador web", "mail":"Correo electrónico", "home":"Carpeta personal",
        "settings":"Configuración", "calculator":"Calculadora", "help":"Ayuda", "search":"Buscar aplicaciones"},
    "Navegación": {"switch-app":"Cambiar de aplicación", "switch-system":"Cambiar entre controles del sistema",
        "switch-same":"Cambiar entre ventanas de una aplicación", "desktop":"Mostrar el escritorio",
        "left-space":"Área de trabajo anterior", "right-space":"Área de trabajo siguiente",
        "move-left":"Mover ventana al área de trabajo anterior", "move-right":"Mover ventana al área siguiente",
        "left-screen":"Mover a la pantalla izquierda", "right-screen":"Mover a la pantalla derecha"},
    "Sistema": {"logout":"Cerrar sesión", "overview":"Vista de actividades", "notifications":"Notificaciones",
        "run-dialog":"Ejecutar una orden", "apps":"Mostrar aplicaciones"},
    "Sonido y medios": {"vol-up":"Subir volumen", "vol-down":"Bajar volumen", "mic":"Silenciar micrófono",
        "play":"Reproducir o pausar", "stop":"Detener reproducción", "next":"Pista siguiente", "prev":"Pista anterior"},
    "Ventanas": {"close":"Cerrar ventana", "minimize":"Minimizar", "restore":"Restaurar ventana",
        "fullscreen":"Pantalla completa", "tile-left":"Ajustar a la izquierda", "tile-right":"Ajustar a la derecha",
        "move":"Mover ventana", "resize":"Redimensionar ventana", "above":"Mantener encima"},
}.items():
    for action_id, label in actions.items():
        CATALOG[action_id] = (category, label, None)
for number in range(1, 5):
    CATALOG[f"workspace-{number}"] = ("Navegación", f"Cambiar al área de trabajo {number}", None)
    CATALOG[f"move-workspace-{number}"] = ("Navegación", f"Mover ventana al área de trabajo {number}", None)

LABELS = {v: k for k, v in service.PHYSICAL.items()}
ALIASES = {value[2]: key for key, value in CATALOG.items() if value[2]}
SPECIAL = "Tab Return Space Escape BackSpace Delete Left Right Up Down Home End".split()
SPECIAL += ["F" + str(i) for i in range(1, 25)]
SPECIAL += sorted(physical_keys.KEYPAD_CODES)
# Logical keypad keysyms differ from physical positions (NumLock changes
# what the key emits); never normalize KP_1 to the ordinary number 1.
LOGICAL_SPECIAL = [name for name in SPECIAL if name not in physical_keys.KEYPAD_CODES]
LOGICAL_SPECIAL += ["KP_" + name for name in (
    *map(str, range(10)), "Add", "Subtract", "Multiply", "Divide", "Decimal",
    "Separator", "Enter", "Equal", "Home", "End", "Left", "Right", "Up",
    "Down", "Prior", "Next", "Begin", "Insert", "Delete")]


class Conflict(ValueError):
    pass


def chord(value, physical=True, first=True):
    if not isinstance(value, str):
        raise ValueError("Se esperaba una combinación")
    parts = value.strip().split("+")
    mods = model.modifiers([m.strip().lower() for m in parts[:-1]])
    if first and not mods:
        raise ValueError("Incluye un modificador en la primera pulsación")
    raw = parts[-1].strip()
    key = raw.upper()
    if physical:
        key = LABELS.get(key, key)
        if physical_keys.is_function(key):
            key = physical_keys.shortcut_label(key)
        if key not in service.PHYSICAL:
            key = next((name for name in SPECIAL if name.upper() == key), None)
    else:
        special = next((name for name in LOGICAL_SPECIAL if name.upper() == key), None)
        if special:
            key = special
        else:
            key = display_target(manual_shortcuts.target_key(raw))
    if not key:
        raise ValueError("Tecla desconocida")
    return "+".join([m.title() for m in mods] + [key])


def trigger(text):
    if not isinstance(text, str):
        raise ValueError("Entrada inválida")
    return ", ".join(chord(part, first=i == 0) for i, part in enumerate(text.split(",")))


def steps(text):
    if not isinstance(text, str):
        raise ValueError("Destino inválido")
    out = []
    for part in text.split(","):
        item = part.strip()
        if item in CATALOG:
            item = CATALOG[item][2] or item
        elif item.startswith("wait:"):
            if not re.fullmatch(r"wait:[1-9][0-9]{0,3}", item):
                raise ValueError("Espera de 1 a 9999 ms")
        elif item != "disabled":
            item = chord(item, physical=False, first=False)
        out.append(item)
    if ("disabled" in out and len(out) > 1) or all(x.startswith("wait:") for x in out):
        raise ValueError("Macro inválida")
    return ", ".join(out)


def assign(data, source, target, replace=False):
    key, value = trigger(source), steps(target)
    rules = data["rules"]
    for other in rules:
        if other == key and value != rules[other] and not replace:
            raise Conflict(f"{key} ya está asignado a {rules[other]}")
        if other.startswith(key + ", ") or key.startswith(other + ", "):
            raise ValueError(f"Conflicto de prefijo entre {other} y {key}")
    rules[key] = value


def decode(raw):
    if not isinstance(raw, dict):
        raise ValueError("Configuración inválida")
    result = {"version": 2, "reference": raw.get("reference"), "rules": {}}
    if raw.get("version") == 1:
        for entry in model.normalize(raw)["bindings"]:
            a, t = entry["action"], entry["trigger"]
            if a["type"] != "remap":
                raise ValueError("Solo se pueden migrar remapeos v1")
            assign(result, "+".join(t["modifiers"] + [t["key"]]),
                   "+".join(a["modifiers"] + [a["key"]]))
    else:
        if (set(raw) != set(result) or type(raw["version"]) is not int or raw["version"] != 2
                or raw["reference"] not in model.REFERENCES or not isinstance(raw["rules"], dict)):
            raise ValueError("Formato de atajos inválido")
        for key, value in raw["rules"].items():
            if trigger(key) in result["rules"]:
                raise ValueError("Entrada duplicada: " + key)
            assign(result, key, value)
    return result


def load(profile):
    data = decode(service.config(profile))
    for key, value in profile.get("shortcut_drafts", {}).items():
        assign(data, key, value)
    return data


def split_rules(data):
    data = decode(data)
    live = {"version": 1, "reference": data["reference"], "bindings": []}
    drafts = {}
    for key, value in data["rules"].items():
        if "," not in key and "+" in value and "," not in value:
            try:
                trial = service.bind(live, key, value)
                manual_shortcuts.plan(dict(trial, bindings=trial["bindings"][-1:]))
            except ValueError:
                pass
            else:
                live = trial
                continue
        drafts[key] = value
    return live, drafts


def project(data):
    live, drafts = split_rules(data)
    manual_shortcuts.plan(live)
    return live, drafts


def save(profile, data, directory, **kwargs):
    live, drafts = project(data)
    if not live["bindings"] and live["reference"] == "original":
        live = None
    return service.save(profile, live, directory, drafts=drafts, **kwargs)


def display_target(symbol):
    # Keep historical ASCII letter labels, but do not uppercase keysym names.
    return symbol.upper() if re.fullmatch(r"[a-z]", symbol) else symbol



def layer_rules(data, modifiers):
    """Keys whose first stroke uses exactly the selected layer."""
    layer = model.modifiers([m.lower() for m in modifiers])
    return [key for key in data["rules"]
            if key.split(", ", 1)[0].split("+")[:-1] == [m.title() for m in layer]]


def reset_layer(data, modifiers):
    result = decode(data)
    for key in layer_rules(result, modifiers):
        del result["rules"][key]
    return result


def original_level(symbols, modifiers):
    """Display the selected ordinary XKB level, not a simulated key event."""
    level = int("shift" in modifiers) + 2 * int("altgr" in modifiers)
    if level >= len(symbols) or symbols[level] in {"", "NoSymbol", "VoidSymbol"}:
        return None
    return symbols[level]


def automatic(data, key):
    ref = data["reference"]
    parts = key.split("+")
    if (ref == "original" or "," in key or "Altgr" in parts or
            not {"Ctrl", "Alt", "Super"}.intersection(parts)):
        return None
    label = parts[-1]
    if label not in service.PHYSICAL:
        return None
    try:
        symbol = model.references.letters(ref, "Shift" in parts)[label]
    except (OSError, ValueError):
        return None
    if symbol == "NoSymbol":
        return None
    # Logical targets express alphabetic case via Shift, not via a second name.
    try:
        symbol = manual_shortcuts.target_key(symbol)
    except ValueError:
        pass  # Dead keys etc. are valid automatic native reference symbols.
    return "+".join(parts[:-1] + [display_target(symbol)])


def describe(value):
    name = ALIASES.get(value, value)
    if name in CATALOG:
        return CATALOG[name][1] + (" · " + value if value in ALIASES else "")
    return "Desactivado" if value == "disabled" else value


def sources(data, target):
    value = steps(target)
    keys = [k for k, v in data["rules"].items() if v == value]
    if "+" not in value:
        return keys
    mods = value.rpartition("+")[0]
    for letter in service.PHYSICAL:
        key = mods + "+" + letter
        if key not in data["rules"] and automatic(data, key) == value:
            keys.append(key + " (auto)")
    return keys


def resolve(data, source):
    key = trigger(source)
    if any(other.startswith(key + ", ") for other in data["rules"]):
        return "Continuar secuencia…"
    return data["rules"].get(key) or automatic(data, key) or "Original"


def register(operations):
    operations.add_parser("references")
    for name in ("catalog", "assign", "sequence", "macro", "resolve", "edit"):
        p = operations.add_parser(name)
        if name != "catalog":
            p.add_argument("profile")
        if name in ("assign", "sequence", "macro", "resolve"):
            p.add_argument("source", help="Ctrl+H o 'Ctrl+K, Ctrl+C'")
        if name in ("assign", "sequence", "macro"):
            p.add_argument("target", help="undo, Ctrl+Z o 'select-all, wait:100, copy'")
            p.add_argument("--replace", action="store_true")


def parse_json(text):
    def unique(pairs):
        if len(dict(pairs)) != len(pairs):
            raise ValueError("Clave JSON duplicada")
        return dict(pairs)
    return decode(json.loads(text, object_pairs_hook=unique))


class Preview:
    """Resolve physical strokes without injecting events or launching programs."""
    def __init__(self, data, timeout=1.5):
        self.data = decode(data)
        self.timeout = timeout
        self.pending = ""
        self.deadline = 0

    def feed(self, key, now):
        if key.lower() == "escape":
            self.pending = ""
            return "Cancelada"
        if now >= self.deadline:
            self.pending = ""
        src = trigger((self.pending + ", " if self.pending else "") + key)
        self.pending = ""
        if any(other.startswith(src + ", ") for other in self.data["rules"]):
            self.pending = src
            self.deadline = now + self.timeout
            return "Esperando · " + src
        return describe(resolve(self.data, src))
