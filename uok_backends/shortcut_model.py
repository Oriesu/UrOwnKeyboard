"""Backend-independent shortcut profile schema and validation.

Triggers describe physical keys; remap targets describe logical keys.
No command is executed by loading or validating a configuration.
"""
import itertools
import re

MODIFIERS = ("ctrl", "alt", "super", "shift", "altgr")
from . import references
REFERENCES = tuple(references.catalogue())
ACTIONS = ("remap", "disabled", "desktop", "command")
KEY = re.compile(r"[A-Z0-9]{2,8}")
SYMBOL = re.compile(r"[A-Za-z0-9_]+")


def modifiers(values):
    if (not isinstance(values, list) or not all(isinstance(v, str) for v in values)
            or set(values) - set(MODIFIERS) or len(values) != len(set(values))):
        raise ValueError("Invalid or repeated modifier")
    return [v for v in MODIFIERS if v in values]


def _text(value, label):
    if not isinstance(value, str) or not value.strip() or "\x00" in value:
        raise ValueError("Invalid " + label)
    return value


def normalize(data):
    if not isinstance(data, dict) or set(data) != {"version", "reference", "bindings"}:
        raise ValueError("Expected version, reference and bindings")
    if type(data["version"]) is not int or data["version"] != 1 or data["reference"] not in REFERENCES:
        raise ValueError("Unsupported shortcut version or reference")
    if not isinstance(data["bindings"], list):
        raise ValueError("Bindings must be a list")
    result, seen = [], set()
    for binding in data["bindings"]:
        if not isinstance(binding, dict) or set(binding) != {"trigger", "action"}:
            raise ValueError("Expected trigger and action")
        trigger, action = binding["trigger"], binding["action"]
        if not isinstance(trigger, dict) or set(trigger) != {"key", "modifiers"}:
            raise ValueError("Expected physical key and modifiers")
        key = _text(trigger["key"], "physical key")
        if not KEY.fullmatch(key):
            raise ValueError("Invalid physical key")
        mods = modifiers(trigger["modifiers"])
        if not mods:
            raise ValueError("A shortcut must include a modifier")
        identity = (key, tuple(mods))
        if identity in seen:
            raise ValueError("Duplicate shortcut trigger: " + key)
        seen.add(identity)
        if not isinstance(action, dict) or action.get("type") not in ACTIONS:
            raise ValueError("Unknown shortcut action")
        kind = action["type"]
        if kind == "remap":
            if set(action) != {"type", "key", "modifiers"}:
                raise ValueError("Remap requires logical key and modifiers")
            target = _text(action["key"], "logical key")
            if not SYMBOL.fullmatch(target):
                raise ValueError("Invalid logical key")
            action = {"type": kind, "key": target, "modifiers": modifiers(action["modifiers"])}
        elif kind == "disabled":
            if set(action) != {"type"}:
                raise ValueError("Disabled action takes no arguments")
        elif kind == "desktop":
            if set(action) != {"type", "id"}:
                raise ValueError("Desktop action requires an ID")
            _text(action["id"], "desktop action")
        elif kind == "command":
            if set(action) != {"type", "argv"} or not isinstance(action["argv"], list) or not action["argv"]:
                raise ValueError("Command action requires a nonempty argument list")
            for arg in action["argv"]:
                _text(arg, "command argument")
        result.append({"trigger": {"key": key, "modifiers": mods}, "action": dict(action)})
    return {"version": 1, "reference": data["reference"], "bindings": result}


def state_key(mods):
    return "+".join(mods)


def states():
    for bits in itertools.product((False, True), repeat=len(MODIFIERS)):
        yield [mod for mod, on in zip(MODIFIERS, bits) if on]
