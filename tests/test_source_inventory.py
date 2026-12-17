import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from uok_backends import source_utils, system_sources
import uok_xkb_sources


class SourceInventoryTests(unittest.TestCase):
    def test_gsettings_sources_are_valid_and_unique(self):
        self.assertEqual(source_utils.parse_gsettings_sources_literal(
            "[('xkb', 'es'), ('ibus', 'anthy'), ('xkb', 'es'), ('bad', 1)]"),
            [("xkb", "es"), ("ibus", "anthy")])
        for raw in ("@a(ss) []", "invalid", "123", "'es'", "None"):
            self.assertEqual(source_utils.parse_gsettings_sources_literal(raw), [])

    def test_variant_alignment(self):
        expected = [("xkb", "es"), ("xkb", "us+intl"), ("xkb", "de")]
        self.assertEqual(source_utils.sources_from_layouts_variants("es,us,de", ",intl,"), expected)
        with patch.object(source_utils, "run", return_value=subprocess.CompletedProcess(
                [], 0, "layout: es,us,de\nvariant: ,intl,\n", "")):
            self.assertEqual(system_sources.setxkbmap_sources(), expected)

    def test_gnome_wayland_inventory_does_not_consult_xwayland(self):
        sources = [("xkb", "es"), ("ibus", "anthy"), ("xkb", "us+intl")]
        with patch.object(system_sources, "gnome_sources", return_value=sources), \
                patch.object(system_sources, "setxkbmap_sources", side_effect=AssertionError):
            self.assertEqual(system_sources.sources_for_desktop("GNOME", "wayland"), sources)
        with patch.object(system_sources, "current_sources", return_value=sources):
            items = uok_xkb_sources.read_added_sources()
        self.assertEqual([item["source_id"] for item in items], ["es", "us+intl"])
        self.assertEqual([item["include"] for item in items], ["es", "us(intl)"])

    def test_mate_configured_sources_precede_fallbacks(self):
        def read_array(schema, key):
            return {
                "org.mate.peripherals-keyboard-xkb.kbd": ["es", "us\tintl"],
                "org.gnome.libgnomekbd.keyboard": ["de(nodeadkeys)", "es"],
            }.get(schema, [])
        with patch.object(system_sources, "read_gsettings_array", side_effect=read_array), \
                patch.object(system_sources, "gnome_sources", return_value=[("xkb", "es")]), \
                patch.object(system_sources, "setxkbmap_sources", return_value=[("xkb", "us+intl")]):
            self.assertEqual(system_sources.sources_for_desktop("MATE", "x11"),
                             [("xkb", "es"), ("xkb", "us+intl"), ("xkb", "de+nodeadkeys")])

    def test_configured_desktop_variants(self):
        expected = [("xkb", "es"), ("xkb", "us+intl")]
        with tempfile.TemporaryDirectory() as tmp, patch.object(Path, "home", return_value=Path(tmp)):
            config = Path(tmp) / ".config"
            (config / "lxqt").mkdir(parents=True)
            (config / "xfce4" / "panel").mkdir(parents=True)
            (config / "kxkbrc").write_text("[Layout]\nLayoutList=es,us\nVariantList=,intl\n")
            (config / "lxqt" / "session.conf").write_text('[Keyboard]\nlayout="es,us"\nvariant=",intl"\n')
            (config / "xfce4" / "panel" / "xkb-plugin-1.rc").write_text("layouts=es,us\nvariants=,intl\n")
            self.assertEqual(system_sources.kde_kxkbrc_sources(), expected)
            self.assertEqual(system_sources.lxqt_session_sources(), expected)
            self.assertEqual(system_sources.xfce_xkb_plugin_sources(), expected)
