import ast
import importlib
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
ADAPTERS = ("kde", "mate", "cinnamon", "xfce", "lxqt")


class NativeIndicatorTests(unittest.TestCase):
    def test_adapter_install_has_no_external_commands_or_panel_writes(self):
        for desktop in ADAPTERS:
            with self.subTest(desktop=desktop), tempfile.TemporaryDirectory() as tmp:
                home = Path(tmp)
                config = home / ".config"
                config.mkdir()
                panel = config / "kxkbrc"
                panel.write_text("[Layout]\nShowLayoutIndicator=true\n")
                before = {p.relative_to(home): p.read_bytes() for p in home.rglob("*") if p.is_file()}
                module = importlib.import_module("uok_backends." + desktop)
                with patch("pathlib.Path.home", return_value=home), \
                     patch("subprocess.run") as run, patch("subprocess.Popen") as popen:
                    app = SimpleNamespace()
                    with patch.object(module, "_is_" + desktop, return_value=True):
                        module.install(app)
                    run.assert_not_called()
                    popen.assert_not_called()
                    self.assertTrue(callable(app.abrir_ajustes_teclado))
                after = {p.relative_to(home): p.read_bytes() for p in home.rglob("*") if p.is_file()}
                self.assertEqual(before, after)

    def test_indicator_does_not_call_legacy_hooks(self):
        text = (ROOT / "teclado-indicador.py").read_text()
        ast.parse(text)
        for marker in ("native_indicators", "uok_hide_", "ocultar_menu_xfce",
                       "uok_lxqt_cleanup_tray", "disable-user-extensions",
                       "ensure_gnome_hide_extension_enabled"):
            self.assertNotIn(marker, text)

    def test_extension_is_only_a_source_bridge(self):
        text = (ROOT / "gnome-extension/extension.js").read_text()
        for marker in ("Main.panel", ".hide(", ".show(", "_startHideWatcher",
                       "_hideNativeInputIndicator"):
            self.assertNotIn(marker, text)
        self.assertIn("source.activate()", text)
        meta = json.loads((ROOT / "gnome-extension/metadata.json").read_text())
        self.assertEqual(meta["uuid"], "hide-input-source@urownkeyboard")
        self.assertIn("Bridge", meta["name"])

    def test_installer_does_not_force_extensions(self):
        text = (ROOT / "install.sh").read_text()
        self.assertNotIn("disable-user-extensions", text)
        self.assertNotIn("gnome-extensions enable", text)
        self.assertIn('gnome-extensions disable "$EXT_UUID"', text)
        self.assertFalse((ROOT / "uok_backends/native_indicators.py").exists())


if __name__ == "__main__":
    unittest.main()
