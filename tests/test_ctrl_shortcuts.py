import ctypes as C
import ctypes.util
import importlib.util
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

path = Path(__file__).resolve().parents[1] / "experiments" / "ctrl_shortcuts.py"
spec = importlib.util.spec_from_file_location("ctrl_shortcuts", path)
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)

SOURCE = '''default partial alphanumeric_keys
xkb_symbols "basic" {
    include "us(dvorak)"
    include "level3(ralt_switch)"
    key <AB01> { [ quotedbl, apostrophe, grave, U201C ] };
    key <AB02> { [ q, Q, questiondown, U2200 ] };
    key <AB03> { [ j, J, exclamdown, U2203 ] };
    key <AB04> { [ k, K, U00B1, U03BA ] };
    key <AB05> { [ x, X, U2213, U2297 ] };
};'''


class CtrlShortcutProbeTests(unittest.TestCase):
    def test_only_selected_keys_change(self):
        output = probe.symbols_text(SOURCE)
        self.assertIn("j, J, exclamdown, U2203, c, C", output)
        self.assertIn("quotedbl, apostrophe, grave, U201C, z, Z", output)
        self.assertIn("key <AB05> { [ x, X, U2213, U2297 ] };", output)
        self.assertEqual(output.count("type[Group1]"), 4)

    def test_missing_or_unrecognized_key_refused(self):
        with self.assertRaises(ValueError):
            probe.symbols_text(SOURCE.replace("AB04", "AB06"))
        with self.assertRaises(ValueError):
            probe.symbols_text(SOURCE.replace("k, K, U00B1, U03BA", "k, K"))

    def test_control_and_altgr_rules(self):
        types = probe.types_text()
        self.assertIn("map[Control] = Level5;", types)
        self.assertIn("preserve[Control] = Control;", types)
        self.assertIn("map[Shift+Control] = Level6;", types)
        self.assertIn("preserve[Shift+Control] = Control+Shift;", types)
        self.assertIn("map[Control+LevelThree] = Level3;", types)

    def test_isolated_output_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "probe"
            probe.create_probe(SOURCE, root)
            self.assertTrue((root / "rules/evdev.post").is_file())
            self.assertTrue((root / "types/uok_ctrl_probe").is_file())
            with self.assertRaises(FileExistsError):
                probe.create_probe(SOURCE, root)


def has_modern_xkbcli():
    if not shutil.which("xkbcli"):
        return False
    result = subprocess.run(["xkbcli", "--version"], capture_output=True, text=True)
    match = re.search(r"(\d+)\.(\d+)", result.stdout)
    return bool(match and tuple(map(int, match.groups())) >= (1, 13))


@unittest.skipUnless(has_modern_xkbcli() and ctypes.util.find_library("xkbcommon"),
                     "requires libxkbcommon and xkbcli >= 1.13")
class RealCtrlShortcutProbeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = probe.create_probe(SOURCE, Path(tmp.name) / "probe")
        self.lib = C.CDLL(ctypes.util.find_library("xkbcommon"))
        signatures = {
            "xkb_context_new": ([C.c_int], C.c_void_p),
            "xkb_context_unref": ([C.c_void_p], None),
            "xkb_keymap_new_from_string": ([C.c_void_p, C.c_char_p, C.c_int, C.c_int], C.c_void_p),
            "xkb_keymap_unref": ([C.c_void_p], None),
            "xkb_keymap_key_by_name": ([C.c_void_p, C.c_char_p], C.c_uint),
            "xkb_keymap_mod_get_index": ([C.c_void_p, C.c_char_p], C.c_uint),
            "xkb_state_new": ([C.c_void_p], C.c_void_p),
            "xkb_state_unref": ([C.c_void_p], None),
            "xkb_state_update_key": ([C.c_void_p, C.c_uint, C.c_int], C.c_int),
            "xkb_state_update_mask": ([C.c_void_p] + [C.c_uint]*6, C.c_int),
            "xkb_state_key_get_one_sym": ([C.c_void_p, C.c_uint], C.c_uint),
            "xkb_state_mod_index_is_consumed2": ([C.c_void_p, C.c_uint, C.c_uint, C.c_int], C.c_int),
            "xkb_keysym_get_name": ([C.c_uint, C.c_char_p, C.c_size_t], C.c_int),
        }
        for name, (args, ret) in signatures.items():
            fn = getattr(self.lib, name)
            fn.argtypes, fn.restype = args, ret
        self.ctx = self.lib.xkb_context_new(0)
        self.assertTrue(self.ctx)
        self.addCleanup(self.lib.xkb_context_unref, self.ctx)

    def compile(self, layout):
        result = subprocess.run(["xkbcli", "compile-keymap", "--include", str(self.root),
                                 "--include-defaults", "--layout", layout],
                                capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
        keymap = self.lib.xkb_keymap_new_from_string(self.ctx, result.stdout, 1, 0)
        self.assertTrue(keymap)
        self.addCleanup(self.lib.xkb_keymap_unref, keymap)
        return keymap

    def symbol(self, keymap, key, mods=(), group=0, preserved=()):
        lib = self.lib
        state = lib.xkb_state_new(keymap)
        self.assertTrue(state)
        try:
            if group:
                lib.xkb_state_update_mask(state, 0, 0, 0, 0, 0, group)
            for mod in mods:
                code = lib.xkb_keymap_key_by_name(keymap, mod.encode())
                lib.xkb_state_update_key(state, code, 1)
            code = lib.xkb_keymap_key_by_name(keymap, key.encode())
            sym = lib.xkb_state_key_get_one_sym(state, code)
            name = C.create_string_buffer(128)
            lib.xkb_keysym_get_name(sym, name, len(name))
            for mod in preserved:
                idx = lib.xkb_keymap_mod_get_index(keymap, mod.encode())
                self.assertNotEqual(idx, 0xffffffff)
                self.assertEqual(lib.xkb_state_mod_index_is_consumed2(state, code, idx, 0), 0)
            return name.value.decode()
        finally:
            lib.xkb_state_unref(state)

    def test_actual_keysyms_and_preserved_modifiers(self):
        km = self.compile(probe.PROBE_ID)
        for key, base, ctrl, shifted in (("AB01", "quotedbl", "z", "Z"),
                                        ("AB02", "q", "x", "X"),
                                        ("AB03", "j", "c", "C"),
                                        ("AB04", "k", "v", "V")):
            with self.subTest(key=key):
                self.assertEqual(self.symbol(km, key), base)
                self.assertEqual(self.symbol(km, key, ["LCTL"], preserved=["Control"]), ctrl)
                self.assertEqual(self.symbol(km, key, ["RCTL"], preserved=["Control"]), ctrl)
                self.assertEqual(self.symbol(km, key, ["LCTL", "LFSH"],
                                             preserved=["Control", "Shift"]), shifted)
        self.assertEqual(self.symbol(km, "AB03", ["RALT"]), "exclamdown")
        self.assertEqual(self.symbol(km, "AB03", ["LCTL", "RALT"], preserved=["Control"]), "exclamdown")

    def test_multiple_layouts_keep_native_group(self):
        km = self.compile("es," + probe.PROBE_ID + ",de")
        self.assertEqual(self.symbol(km, "AB03", ["LCTL"], group=0), "c")
        self.assertEqual(self.symbol(km, "AB03", group=1), "j")
        self.assertEqual(self.symbol(km, "AB03", ["LCTL"], group=1,
                                     preserved=["Control"]), "c")
