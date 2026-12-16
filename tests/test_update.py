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

    def test_restart_targets_only_current_session_indicator(self):
        proc = self.home / "proc"
        proc.mkdir()
        target = self.home / u.BIN / "teclado-indicador.py"
        for pid, cmd, display in [
            (101, ["/usr/bin/python3", str(target)], ":1"),
            (102, ["/usr/bin/python3", str(target)], ":2"),
            (103, ["/usr/bin/python3", "/tmp/teclado-indicador.py"], ":1"),
            (104, ["/usr/bin/python3", str(target), "extra"], ":1"),
            (105, ["/bin/bash", str(target)], ":1"),
        ]:
            entry = proc / str(pid)
            entry.mkdir()
            (entry / "cmdline").write_bytes(("\0".join(cmd) + "\0").encode())
            (entry / "environ").write_bytes(f"DISPLAY={display}\0".encode())
        self.assertEqual(set(u.indicator_pids(self.home, proc, {"DISPLAY": ":1"})), {101, 104})

    def test_removed_backend_file_only_if_owned(self):
        import json
        old = self.home / u.BIN / "uok_backends/keyd.py"
        old.parent.mkdir(parents=True)
        old.write_bytes(b"old packaged backend")
        manifest = self.home / u.STATE / "files.json"
        manifest.parent.mkdir(parents=True)
        manifest.write_text(json.dumps({str(u.BIN / "uok_backends/keyd.py"): u.digest(old.read_bytes())}))
        preserved = self.home / ".config/teclado-indicador/keyd/legacy.conf"
        preserved.parent.mkdir(parents=True)
        preserved.write_text("legacy user data")
        u.deploy(ROOT, self.home)
        self.assertFalse(old.exists())
        self.assertEqual(preserved.read_text(), "legacy user data")
