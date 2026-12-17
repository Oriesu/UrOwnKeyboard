import ast
import json
import runpy
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch, Mock

from uok_backends import bindings as b

ROOT = Path(__file__).resolve().parents[1]


class ShortcutPanelTests(unittest.TestCase):
    def test_import_with_shortcuts(self):
        with tempfile.TemporaryDirectory() as d:
            home = Path(d)
            with patch("pathlib.Path.home", return_value=home):
                cli = runpy.run_path(str(ROOT / "uok"), run_name="uok_test")
            source = home / "input"
            source.write_text('default xkb_symbols "basic" { include "es" };')
            config = home / "shortcuts.json"
            data = {"version": 2, "reference": "qwerty", "rules": {
                "Ctrl+H": "Ctrl+Z", "Ctrl+K, C": "Ctrl+C"}}
            config.write_text(json.dumps(data))
            args = SimpleNamespace(name="Copia", xkb=str(source), keyd=None,
                                   shortcuts=str(config), print_id=True)
            fn = cli["cmd_import"]
            with patch.dict(fn.__globals__, {"current_system_sources": lambda: [], "is_gnome_wayland": lambda: False}), \
                 patch.object(cli["user_xkb"], "user_root", return_value=home / "xkb"), \
                 patch.object(cli["user_xkb"], "validate"), \
                 patch.object(cli["user_xkb"], "validate_live"), \
                 patch.object(cli["user_xkb"].manual_shortcuts, "verify_map"):
                fn(args)
                saved = json.loads((cli["PROFILES"] / "copia.json").read_text())
                self.assertEqual(cli["user_xkb"].published_source_id(saved), "uok_copia")
            saved = json.loads((cli["PROFILES"] / "copia.json").read_text())
            self.assertEqual(b.load(saved), data)
            self.assertEqual(source.read_bytes(), Path(saved["xkb_file"]).read_bytes())

    def test_visual_creation_refreshes_and_selects_published_profile_without_shortcuts(self):
        import subprocess
        import sys
        module = ast.parse((ROOT / "uok-layout-editor.py").read_text())
        fn = next(node for cls in module.body if isinstance(cls, ast.ClassDef)
                  for node in cls.body if getattr(node, "name", "") == "on_save")
        run = Mock(return_value=subprocess.CompletedProcess([], 0, "copia\n", "Publicada: uok_copia\n"))
        ns = {"Path": Path, "sys": sys, "tempfile": tempfile, "__file__": str(ROOT / "uok-layout-editor.py"),
              "subprocess": SimpleNamespace(run=run, PIPE=subprocess.PIPE), "json": json,
              "CURRENT_PROFILE": ROOT / "current.json", "CONFIG": ROOT,
              "load_xkb_sources": Mock(return_value=["new"])}
        finish = next(node for cls in module.body if isinstance(cls, ast.ClassDef)
                      for node in cls.body if getattr(node, "name", "") == "finish_save")
        exec(compile(ast.Module(body=[fn, finish], type_ignores=[]), "<editor>", "exec"), ns)
        obj = SimpleNamespace(shortcut_panel=None, changes={}, mode="new",
            warn_if_no_changes=Mock(return_value=False), layout_name=Mock(return_value="Copia"),
            build_xkb=Mock(return_value="symbols"), sources_search=Mock(),
            rebuild_sources_list=Mock(), select_source=Mock(), message=Mock())
        obj.finish_save = lambda *args: ns["finish_save"](obj, *args)
        ns["on_save"](obj, None)
        obj.warn_if_no_changes.assert_not_called()
        self.assertIn("--print-id", run.call_args.args[0])
        self.assertNotIn("--shortcuts", run.call_args.args[0])
        obj.select_source.assert_called_once_with("copia")
        self.assertEqual(obj.source_items, ["new"])
        self.assertEqual(obj.saved_changes, obj.changes)
        self.assertIn("Publicada", obj.message.call_args.args[1])

    def test_conflict_confirmation_and_cancel(self):
        # Exercise the actual callback without requiring GTK or a display.
        module = ast.parse((ROOT / "uok_backends/shortcut_editor.py").read_text())
        panel = next(node for node in module.body if getattr(node, "name", "") == "ShortcutPanel")
        fn = next(node for node in panel.body if getattr(node, "name", "") == "apply")
        ask = Mock(return_value=False)
        ns = {"b": b, "message": ask}
        exec(compile(ast.Module(body=[fn], type_ignores=[]), "<panel>", "exec"), ns)
        data = {"version": 2, "reference": "qwerty", "rules": {"Ctrl+H": "Ctrl+Z"}}
        obj = SimpleNamespace(data=data, editing=None, form=None, refresh=Mock(), notebook=Mock())
        self.assertFalse(ns["apply"](obj, "Ctrl+H", "copy"))
        self.assertEqual(obj.data["rules"]["Ctrl+H"], "Ctrl+Z")
        self.assertIn("Deshacer", ask.call_args.args[1])
        self.assertIn("Copiar", ask.call_args.args[1])
        ask.return_value = True
        self.assertTrue(ns["apply"](obj, "Ctrl+H", "copy"))
        self.assertEqual(obj.data["rules"]["Ctrl+H"], "Ctrl+C")
