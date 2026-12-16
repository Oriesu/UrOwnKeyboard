import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uok_backends import update as u

ROOT = Path(__file__).resolve().parents[1]


class UpdateTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.addCleanup(patch.stopall)
        patch.object(u.shutil, "which", return_value="gnome-shell").start()
        patch.object(u, "extensions", return_value="").start()

    def test_repeat_and_preserve(self):
        u.deploy(ROOT, self.home)
        file = self.home / u.BIN / "uok"
        before = file.stat().st_ino
        u.deploy(ROOT, self.home)
        self.assertEqual(before, file.stat().st_ino)
        self.assertEqual(file.read_bytes(), (ROOT / "uok").read_bytes())

    def test_restore(self):
        file = self.home / u.BIN / "uok"
        file.parent.mkdir(parents=True)
        file.write_bytes(b"old")
        original = u.replace
        def fail(path, data, mode):
            if path.name == "teclado-indicador.py":
                raise OSError("full")
            original(path, data, mode)
        with patch.object(u, "replace", side_effect=fail), self.assertRaises(OSError):
            u.deploy(ROOT, self.home)
        self.assertEqual(file.read_bytes(), b"old")

    def test_disabled_probe(self):
        uuid = "state-probe@urownkeyboard"
        folder = self.home / u.EXT / uuid
        folder.mkdir(parents=True)
        for name in ("extension.js", "metadata.json"):
            (folder / name).write_bytes((ROOT / "experiments/gnome-state-probe" / name).read_bytes())
        with patch.object(u, "extensions", return_value=uuid):
            u.deploy(ROOT, self.home)
        self.assertFalse(folder.exists())

    def test_symlink(self):
        folder = self.home / u.BIN
        folder.mkdir(parents=True)
        (folder / "uok").symlink_to(self.home / "other")
        with self.assertRaises(ValueError):
            u.deploy(ROOT, self.home)
        self.assertFalse((self.home / "other").exists())
