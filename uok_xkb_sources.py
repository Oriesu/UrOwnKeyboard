"""Visual editor catalogue, derived from the same desktop inventory as the CLI."""
import json
import xml.etree.ElementTree as ET
from pathlib import Path

from uok_backends import system_sources
from uok_backends.source_utils import (
    source_id_from_layout_variant, source_id_to_include, include_to_source_id,
    normalize_source_id,
)

SYSTEM_RULE_FILES = [Path("/usr/share/X11/xkb/rules/evdev.xml"), Path("/usr/share/X11/xkb/rules/base.xml")]

def make_added_item(source_id, kind="system-added"):
    source_id = normalize_source_id(source_id)
    include = source_id_to_include(source_id)
    return {"section":"Added to system","kind":kind,"id":f"added:{source_id}","source_id":source_id,"include":include,"label":include,"description":"",
        "xkb_file":""}


def unique_items(items, key_name="source_id"):
    out = []
    seen = set()
    for item in items:
        key = item.get(key_name) or item.get("include") or item.get("id")
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(item)
    return out


def parse_system_xkb_sources():
    xml_file = next((p for p in SYSTEM_RULE_FILES if p.exists()), None)
    if not xml_file:
        return []
    try:
        tree = ET.parse(xml_file)
    except Exception:
        return []
    root = tree.getroot()
    out = []
    for layout in root.findall("./layoutList/layout"):
        config = layout.find("configItem")
        if config is None:
            continue
        layout_name = (config.findtext("name") or "").strip()
        layout_desc = (config.findtext("description") or layout_name).strip()
        if not layout_name:
            continue
        out.append({"section":"Others","kind":"system-other","id":f"other:{layout_name}","source_id":layout_name,"include":layout_name,
            "label":layout_desc,"description":layout_name,"xkb_file":""})
        variant_list = layout.find("variantList")
        if variant_list is None:
            continue
        for variant in variant_list.findall("variant"):
            vconfig = variant.find("configItem")
            if vconfig is None:
                continue
            variant_name = (vconfig.findtext("name") or "").strip()
            variant_desc = (vconfig.findtext("description") or variant_name).strip()
            if not variant_name:
                continue
            source_id = source_id_from_layout_variant(layout_name, variant_name)
            include = source_id_to_include(source_id)

            out.append({"section":"Others","kind":"system-other","id":f"other:{source_id}","source_id":source_id,"include":include,"label":variant_desc,
                "description":source_id,"xkb_file":""})
    return out


def enrich_added_items_from_system(added_items, system_items):
    system_by_source_id = {item["source_id"]: item for item in system_items}
    system_by_include = {item["include"]: item for item in system_items}
    for item in added_items:
        match = system_by_source_id.get(item["source_id"]) or system_by_include.get(item["include"])
        if match:
            item["label"] = match["label"]
            item["description"] = match["description"]
    return added_items


def read_uok_profiles(profiles_dir):
    profiles_dir = Path(profiles_dir).expanduser()
    symbols_dir = Path.home() / ".xkb" / "symbols"
    out = []
    seen_ids = set()
    if profiles_dir.exists():
        for profile_file in sorted(profiles_dir.glob("*.json")):
            try:
                data = json.loads(profile_file.read_text(encoding="utf-8"))
            except Exception:
                continue
            if data.get("type") != "imported-profile":
                continue
            profile_id = data.get("id") or profile_file.stem
            name = data.get("name") or profile_id
            xkb_file = data.get("xkb_file") or str(symbols_dir / profile_id)
            seen_ids.add(profile_id)
            out.append({"section":"UOK","kind":"uok","id":f"uok:{profile_id}","source_id":profile_id,"include":profile_id,"label":name,"description":profile_id,
                "xkb_file":xkb_file})
    # Also show user XKB symbol files that do not have a JSON profile.
    if symbols_dir.exists():
        for xkb_file in sorted(symbols_dir.iterdir()):
            if not xkb_file.is_file():
                continue
            profile_id = xkb_file.name
            if profile_id in seen_ids:
                continue
            if profile_id.startswith(".") or profile_id.endswith(("~", ".bak", ".tmp")):
                continue
            seen_ids.add(profile_id)
            out.append({"section":"UOK","kind":"uok","id":f"uok:{profile_id}","source_id":profile_id,"include":profile_id,"label":profile_id,
                "description":str(xkb_file),"xkb_file":str(xkb_file)})
    return out


def build_sources(uok_items, added_items, system_items):
    added_items = enrich_added_items_from_system(unique_items(added_items), system_items)
    added_source_ids = {item["source_id"] for item in added_items}
    added_includes = {item["include"] for item in added_items}
    other_items = [item for item in system_items
        if item["source_id"] not in added_source_ids and item["include"] not in added_includes]
    return uok_items + added_items + other_items


def read_added_sources():
    # IME engines are managed by the IME dialog, not by the XKB editor.
    return unique_items(make_added_item(sid)
                        for kind, sid, *_ in system_sources.current_sources() if kind == "xkb")


def load_xkb_sources(profiles_dir):
    uok_items = read_uok_profiles(profiles_dir)
    added_items = read_added_sources()
    system_items = parse_system_xkb_sources()
    return build_sources(uok_items, added_items, system_items)
