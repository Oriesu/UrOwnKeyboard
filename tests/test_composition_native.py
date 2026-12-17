from ctypes.util import find_library
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uok_backends import composition as c, composition_native as n, ime, ime_packages
from uok_backends.result import ActivationResult


def dictionary():
    return c.parse(dict(version=1, id="mi_metodo", name='Unicode "personal"', rules=[
        dict(code="ni", output="你", priority=3),
        dict(code="ni", output="尼", priority=1),
        dict(code="nihao", output="你好", priority=0),
        dict(code="expr", output='a "b" \\ c', priority=0)]))


class NativeCompositionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.addCleanup(patch.stopall)
        patch.object(Path, "home", return_value=self.home).start()
        patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.home / ".config"),
                                "M17NDIR": str(self.home / ".m17n.d")}).start()
        self.d = dictionary()
        c.save(self.d)
        self.source = ("xkb", "es")
        self.target = ("ibus", n.engine_id(self.d.id))
        self.session = patch.object(n, "_session", return_value=([self.source], self.source)).start()
        self.engines = patch.object(ime, "installed_engines", return_value=[]).start()
        self.probe = patch.object(n, "_probe").start()
        patch.object(ime_packages, "package_inventory", return_value={
            "ibus-m17n": ime_packages.Package("ibus-m17n", "m17n", "Multilingual", True, True)
        }).start()

    def test_compiler_groups_escaping_and_prefix(self):
        raw = n.compile_mim(self.d).decode()
        self.assertIn('(input-method t uok-mi_metodo)', raw)
        self.assertIn('("ni " (("你" "尼")))', raw)
        self.assertIn('("nihao " (("你好")))', raw)
        self.assertIn('a \\"b\\" \\\\ c', raw)

    def test_publish_unpublish_preserve_foreign_registry(self):
        path, registry = n._paths(self.d.id)
        path.parent.mkdir()
        foreign = b';; unrelated\n(input-method t other "other.mim")\n'
        registry.write_bytes(foreign)
        self.assertTrue(n.publish(self.d.id).ok)
        self.assertTrue(n.publication(self.d.id))
        self.assertTrue(registry.read_bytes().startswith(foreign))
        self.probe.assert_called_once()
        with self.assertRaises(c.CompositionError):
            c.remove(self.d)
        self.assertTrue(n.unpublish(self.d.id).ok)
        self.assertEqual(registry.read_bytes(), foreign)
        self.assertFalse(path.exists())
        c.remove(self.d)

    def test_no_overwrite_foreign_file(self):
        path, registry = n._paths(self.d.id)
        path.parent.mkdir()
        path.write_text("external")
        with self.assertRaises(c.CompositionError):
            n.publish(self.d.id)
        self.assertEqual(path.read_text(), "external")
        self.assertFalse(registry.exists())

    def test_modified_mim_cannot_be_removed(self):
        n.publish(self.d.id)
        path, registry = n._paths(self.d.id)
        path.write_bytes(b"changed")
        with self.assertRaises(c.CompositionError):
            n.unpublish(self.d.id)
        self.assertEqual(path.read_bytes(), b"changed")
        self.assertIn(n._entry(self.d.id), registry.read_bytes())

    def test_activation_waits_for_engine_and_active_removal_blocked(self):
        n.publish(self.d.id)
        with self.assertRaises(c.CompositionError):
            n.activate(self.d.id)
        self.engines.return_value = [ime.Engine(self.target[1], "Mine", "Other")]
        with patch.object(ime, "activate", return_value=ActivationResult.ok_result()) as activate:
            self.assertTrue(n.activate(self.d.id).ok)
            activate.assert_called_once_with(self.target[1])
        self.session.return_value = ([self.source, self.target], self.target)
        with self.assertRaises(c.CompositionError):
            n.unpublish(self.d.id)

    def test_catalog_lists_custom_draft_and_published_pending(self):
        with patch.object(ime, "inventory", return_value=([], "")), patch.object(ime, "is_gnome_wayland", return_value=False):
            rows, _, _ = ime_packages.catalog()
            row = next(r for r in rows if r.custom)
            self.assertFalse(row.published)
            self.assertFalse(row.ready)
            n.publish(self.d.id)
            rows, _, _ = ime_packages.catalog()
            row = next(r for r in rows if r.custom)
            self.assertTrue(row.published)
            self.assertFalse(row.ready)

    def test_native_parser_when_available(self):
        if not find_library("m17n"):
            self.skipTest("libm17n not installed")
        # The real isolated subprocess check, independent of mocked publication.
        with tempfile.TemporaryDirectory() as tmp:
            import subprocess, sys
            root = Path(tmp)
            (root / "t-uok-mi_metodo.mim").write_bytes(n.compile_mim(self.d))
            (root / "mdb.dir").write_bytes(n._entry(self.d.id) + b"\n")
            process = subprocess.run([sys.executable, "-m", "uok_backends.composition_probe", "uok-mi_metodo"],
                                     env={**os.environ, "M17NDIR": tmp}, capture_output=True, text=True, timeout=15)
            self.assertEqual(process.returncode, 0, process.stderr)
            for keys, expected in [(list("ni ") + ["Return"], "你"),
                                   (list("ni ") + ["Down", "Return"], "尼"),
                                   (list("nihao ") + ["Return"], "你好")]:
                process = subprocess.run([sys.executable, "-m", "uok_backends.composition_probe",
                                          "uok-mi_metodo", *keys],
                                         env={**os.environ, "M17NDIR": tmp},
                                         capture_output=True, text=True, timeout=15)
                self.assertEqual(process.returncode, 0, process.stderr)
                self.assertEqual(process.stdout.rstrip("\n"), expected)
