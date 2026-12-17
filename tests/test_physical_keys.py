"""Regression tests for the shared physical position model without a display."""
import os
import unittest
from unittest.mock import patch, Mock
from pathlib import Path
import ast
import tempfile

from uok_backends import physical_keys as k, bindings as b, manual_shortcuts as compiler

ROOT = Path(__file__).resolve().parents[1]


class PositionTests(unittest.TestCase):
    def test_numeric_codes_and_aliases_are_distinct(self):
        text = """
        xkb_keycodes "test" {
            <AC06> = 100;
            <AB04> = 43;
            alias <AC12> = <BKSL>;
            <BKSL> = 51;
            <AE13> = 132;
        };"""
        codes = k.parse_keycodes(text)
        self.assertEqual(codes, {100: "AC06", 43: "AB04", 51: "BKSL", 132: "AE13"})
        self.assertEqual(k.captured_label(100, codes), "H")
        self.assertEqual(k.captured_label(43, codes), "V")
        with self.assertRaises(ValueError):
            k.captured_label(55, codes)
        self.assertEqual(k.parse_keycodes("<AC06> = 42; <AB04> = 42;"), {})

    def test_layout_rows_do_not_assume_physical_device_geometry(self):
        codes = {10: "AE01", 38: "AC01", 94: "LSGT", 132: "AE13",
                 97: "AB11", 50: "LFSH", 51: "BKSL"}
        self.assertEqual(k.layout_positions(codes, {}),
                         {"AE01", "AC01", "LSGT", "BKSL"})
        positions = k.layout_positions(codes, {"AE13": ["yen"], "AB11": ["NoSymbol"]})
        self.assertIn("AE13", positions)
        self.assertNotIn("AB11", positions)
        self.assertNotIn("LFSH", positions)
        self.assertEqual(k.rows(positions), (("AE01", "AE13"), (), ("AC01", "BKSL"), ("LSGT",)))

    def test_wayland_does_not_read_xwayland(self):
        with patch.dict(os.environ, {"XDG_SESSION_TYPE": "wayland", "DISPLAY": ":1"}, clear=True), \
                patch.object(k, "evdev_keycodes", return_value={99: "AC06"}), \
                patch.object(k.subprocess, "run") as run:
            self.assertEqual(k.session_keycodes(), {99: "AC06"})
            run.assert_not_called()

    def test_x11_reads_current_mapping_instead_of_guessing(self):
        with patch.dict(os.environ, {"XDG_SESSION_TYPE": "x11", "DISPLAY": ":1"}, clear=True), \
                patch.object(k.subprocess, "run", return_value=Mock(returncode=0, stdout="<AC06> = 100;")) as run:
            self.assertEqual(k.session_keycodes(), {100: "AC06"})
            self.assertEqual(run.call_args.args[0], ["xkbcomp", "-xkb", ":1", "-"])
        with patch.dict(os.environ, {"XDG_SESSION_TYPE": "x11", "DISPLAY": ":1"}, clear=True), \
                patch.object(k.subprocess, "run", side_effect=FileNotFoundError), \
                patch.object(k, "evdev_keycodes") as native:
            self.assertEqual(k.session_keycodes(), {})
            native.assert_not_called()

    def test_unknown_session_has_no_assumed_keycodes(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(k.session_keycodes(), {})

    def test_main_editor_uses_same_rows_as_shortcut_panel(self):
        # Exercise the actual pure layout helper in the editor without GTK.
        module = ast.parse((ROOT / "uok-layout-editor.py").read_text())
        nodes = [node for node in module.body if
                 (isinstance(node, ast.FunctionDef) and node.name == "layout_rows") or
                 (isinstance(node, ast.Assign) and any(
                     getattr(t, "id", None) in {"_ROW_FRAMES", "_BOTTOM_ROW", "_EDITOR_LABELS"}
                     for t in node.targets))]
        ns = {"physical_keys": k}
        exec(compile(ast.Module(body=nodes, type_ignores=[]), "<editor>", "exec"), ns)
        positions = {"AE01", "AE13", "AC06", "AB11", "LSGT"}
        rows = ns["layout_rows"](positions)
        editor = tuple(tuple(code for code, _, _ in row if k.is_alphanumeric(code)) for row in rows[:4])
        self.assertEqual(editor, k.rows(positions))

    def test_shared_geometry_frames_and_stable_function_wrapping(self):
        for geometry in ("iso", "ansi", "jis"):
            rows = k.layout_rows(k.ISO_POSITIONS, geometry)
            self.assertEqual(len(rows), 5)
            self.assertEqual(rows[-1][3], ("SPCE", "Space", 5.5))
            self.assertEqual(rows[1 if geometry != "ansi" else 2][-1][0], "RTRN")
            with patch.object(k, "native_special_editability", side_effect=frozenset):
                functions = k.function_row({f"FK{i:02}" for i in range(1, 25)},
                                           captured={f"FK{i:02}" for i in range(13, 25)})
            wrapped = k.wrap_key_items(functions, rows)
            self.assertEqual([item for row in wrapped for item in row], functions)
            self.assertGreater(len(wrapped[0]), 12)
        self.assertEqual(k.shortcut_label("SPCE"), "Space")
        self.assertEqual(k.shortcut_label("BKSP"), "BackSpace")

    @unittest.skipUnless({"AE13", "AB11"} <= k.supported_positions(), "XKB JIS positions unavailable")
    def test_jis_positions_roundtrip_and_compile(self):
        config, drafts = b.project({"version": 2, "reference": "jp", "rules": {
            "Ctrl+H": "Ctrl+Z", "Ctrl+Shift+H": "Ctrl+Shift+Z",
            "Alt+AE13": "Alt+minus", "Alt+AB11": "Alt+period"}})
        self.assertFalse(drafts)
        self.assertEqual(set(e["trigger"]["key"] for e in config["bindings"]),
                         {"AC06", "AE13", "AB11"})
        original = 'default xkb_symbols "basic" { include "jp" };'
        symbols, manifest, _ = compiler.build(original, config, False, sid="uok_test")
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {"XKB_CONFIG_EXTRA_PATH": d}):
            root = Path(d)
            (root / "types").mkdir()
            (root / "symbols").mkdir()
            (root / "types/uok_test").write_bytes(compiler.publication_types(config, "uok_test"))
            (root / "symbols/uok_test").write_text(symbols)
            source = (b'xkb_keymap { xkb_keycodes { include "evdev+aliases(qwerty)" }; '
                      b'xkb_types { include "complete+uok_test(basic)" }; '
                      b'xkb_compatibility { include "complete" }; '
                      b'xkb_symbols { include "pc+uok_test+uok_test(uok_shortcuts_1):2+'
                      b'uok_test(uok_shortcuts_2):3+es:4+inet(evdev)" }; };')
            with compiler.xkb.Keymap(source) as km:
                compiler.verify_shared(km, config, manifest)
                alt = (False, False, False, True, False, False)
                self.assertEqual(km.sample("AE13", alt, manifest["states"]["alt"])[0], "minus")
                self.assertEqual(km.sample("AB11", alt, manifest["states"]["alt"])[0], "period")

class HardwareGeometryTests(unittest.TestCase):
    def test_bitmap_multiple_words(self):
        self.assertEqual(k.parse_capabilities("4 80000001", 32), {0, 31, 34})

    def test_hardware_detection_and_no_inference_from_map(self):
        keys = {28, 30, 44, 57, 59, 60, 71, 72, 73, 75, 76, 77, 79, 80, 81, 82}
        words = [sum(1 << (x % 64) for x in keys if x // 64 == i) for i in range(2)]
        codes = {x + 8: name for x, name in zip(
            (59, 60, 82, 79, 80, 81, 75, 76, 77, 71, 72, 73),
            ("FK01", "FK02", *(f"KP{i}" for i in range(10))))}
        codes[200] = "FK24"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "event1/device/capabilities/key"
            path.parent.mkdir(parents=True)
            path.write_text(" ".join(f"{word:x}" for word in reversed(words)))
            with patch.object(k, "evdev_keycodes", return_value=codes), \
                 patch.object(k, "native_special_editability", side_effect=frozenset):
                advertised = k.hardware_positions(root)
                self.assertTrue(k.has_numeric_keypad(advertised))
                self.assertEqual([x[0] for x in k.function_row(advertised)], ["FK01", "FK02"])
                self.assertEqual(k.function_row(advertised, {"FK24"})[-1][0], "FK24")
        self.assertFalse(k.has_numeric_keypad(None))
        with patch.object(k, "native_special_editability", side_effect=frozenset):
            self.assertEqual(len(k.function_row(None)), 12)

    def test_virtual_input_does_not_inflate_physical_function_inventory(self):
        import struct
        bits = struct.calcsize("L") * 8
        def bitmap(numbers):
            words = [sum(1 << (x % bits) for x in numbers if x // bits == i)
                     for i in range(max(numbers) // bits + 1)]
            return " ".join(f"{word:x}" for word in reversed(words))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            input_root = root / "class/input"
            input_root.mkdir(parents=True)
            for name, keys in [("platform", {28, 30, 44, 57, 59}),
                               ("virtual", {28, 30, 44, 57, 59, 183, 194})]:
                device = root / "devices" / name / "input/input0"
                (device / "capabilities").mkdir(parents=True)
                (device / "capabilities/key").write_text(bitmap(keys))
                event = input_root / ("event0" if name == "platform" else "event1")
                event.mkdir()
                (event / "device").symlink_to(device, target_is_directory=True)
            with patch.object(k, "evdev_keycodes", return_value={67: "FK01", 191: "FK13", 202: "FK24"}):
                self.assertEqual(k.hardware_positions(input_root), {"FK01"})
                (input_root / "event0/device").unlink()
                self.assertIsNone(k.hardware_positions(input_root))

    def test_secondary_keyboard_interfaces_are_associated_by_physical_path(self):
        import struct
        bits = struct.calcsize("L") * 8
        def bitmap(numbers):
            words = [sum(1 << (x % bits) for x in numbers if x // bits == i)
                     for i in range(max(numbers) // bits + 1)]
            return " ".join(f"{word:x}" for word in reversed(words))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for number, phys, keys in [(0, "usb-1/keyboard/input0", {28, 30, 44, 57, 59}),
                                       (1, "usb-1/keyboard/input1", {171}),
                                       (2, "usb-2/mouse/input0", {172})]:
                device = root / f"event{number}/device"
                (device / "capabilities").mkdir(parents=True)
                (device / "phys").write_text(phys)
                (device / "capabilities/key").write_text(bitmap(keys))
            with patch.object(k, "evdev_keycodes", return_value={67: "FK01", 179: "I179", 180: "I180"}):
                self.assertEqual(k.hardware_positions(root), {"FK01", "I179"})

    def test_function_and_media_positions_are_not_inferred_from_symbols(self):
        mapping = {"FK01": ["F1"] * 4 + ["XF86Switch_VT_1"],
                   "FK13": ["XF86Tools"], "FK19": ["NoSymbol"],
                   "I179": ["XF86Tools"], "I180": ["XF86Launch7"],
                   "AC01": ["XF86Tools"]}
        hardware = {"FK01", "FK13", "FK19", "I179", "AC01"}
        with patch.object(k, "native_special_editability", return_value=frozenset()):
            self.assertEqual(k.function_row(hardware, symbols=mapping), [])
        with patch.object(k, "native_special_editability", return_value=frozenset({"FK01", "FK19", "I179", "I180"})):
            self.assertEqual([item[0] for item in k.function_row(hardware, symbols=mapping)],
                             ["FK01", "FK19", "I179"])
            # Capturing a fixed key cannot bypass the filter.
            self.assertEqual([item[0] for item in k.function_row(hardware, {"FK22"}, symbols=mapping)],
                             ["FK01", "FK19", "I179"])
        with patch.object(k, "native_special_editability", return_value=None):
            self.assertEqual(k.function_row(hardware, symbols=mapping), [])
        self.assertEqual(k.function_key_legend("FK01", mapping["FK01"]), "F1")
        self.assertEqual(k.function_key_legend("FK13", mapping["FK13"]), "FK13\nTools")
        self.assertEqual(k.function_key_legend("FK19", mapping["FK19"]), "FK19\n—")
        self.assertEqual(k.function_key_legend("I179", mapping["I179"]), "I179\nTools")
        self.assertEqual(k.function_key_legend("FK01", mapping["FK01"],
                                                 output="XF86Switch_VT_1"), "F1\nVT 1")
        self.assertIn("Sin símbolo asignado", k.function_key_tooltip("FK19", (), advertised=hardware))
        self.assertIn("no verificadas", k.function_key_tooltip("FK13", mapping["FK13"], advertised=hardware))
        self.assertIn("capturada", k.function_key_tooltip("FK13", mapping["FK13"], captured=True))
        self.assertIn("Hardware desconocido", k.function_key_tooltip("FK01", mapping["FK01"]))
        self.assertNotIn("I179", {row[0] for row in k.function_row(None, symbols=mapping)})

    def test_keypad_geometry_no_overlap(self):
        cells = set()
        for code, label, col, row, width, height in k.KEYPAD:
            for x in range(col, col + width):
                for y in range(row, row + height):
                    self.assertNotIn((x, y), cells)
                    cells.add((x, y))
        self.assertEqual(len(cells), 20)

    def test_select_geometry_without_removing_compiler_positions(self):
        names = k.ISO_POSITIONS | {"AE13", "AB11"}
        codes = dict(enumerate(sorted(names), 8))
        symbols = {"AE13": ["yen"], "AB11": ["backslash"]}
        ansi = k.ISO_POSITIONS - {"LSGT"}
        self.assertEqual(k.visible_positions(codes, symbols, ansi), ansi)
        self.assertEqual(k.visible_positions(codes, symbols, None), names)
        self.assertEqual(k.visible_positions(codes, symbols, {"KP1"}), names)
        self.assertEqual(k.visible_positions(codes, symbols, ansi, {"LSGT"}), k.ISO_POSITIONS)
        self.assertEqual(k.visible_positions(codes, symbols, ansi, geometry="map"), names)
        self.assertEqual(k.visible_positions(codes, symbols, ansi, geometry="iso"), k.ISO_POSITIONS)
        self.assertEqual(k.visible_positions(codes, symbols, ansi, geometry="jis"),
                         ansi | {"AE13", "AB11"})
        self.assertEqual(k.visible_positions(codes, symbols, names, geometry="ansi"), ansi)
        self.assertEqual(k.row_geometry("auto", ansi), "ansi")
        self.assertIn("BKSL", k.rows(ansi, "ansi")[1])
        self.assertIn("BKSL", k.rows(k.ISO_POSITIONS, "iso")[2])
        self.assertIn("LSGT", k.supported_positions())

    def test_physical_special_capture_is_not_logical_keysym(self):
        codes = {79: "KP7", 198: "FK24", 10: "AE01"}
        self.assertEqual(k.captured_label(79, codes), "KP7")
        self.assertEqual(k.captured_label(198, codes), "F24")
        self.assertEqual(k.captured_label(10, codes), "1")
        self.assertEqual(k.shortcut_label("KP7"), "KP7")
        self.assertEqual(k.shortcut_display("KP7"), "Num 7")

    def test_compact_keyboard_and_external_keypad(self):
        # Linux key capability words on a compact keyboard + standalone keypad.
        import struct
        bits = struct.calcsize("L") * 8
        def bitmap(numbers):
            words = [sum(1 << (x % bits) for x in numbers if x // bits == i)
                     for i in range(max(numbers) // bits + 1)]
            return " ".join(f"{word:x}" for word in reversed(words))
        codes = k.evdev_keycodes()
        if not codes:
            self.skipTest("evdev map unavailable")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for device, keys in [(0, {28, 30, 44, 57, 59, 60}), (1, {272})]:
                path = root / f"event{device}/device/capabilities/key"
                path.parent.mkdir(parents=True)
                path.write_text(bitmap(keys))
            keys = k.hardware_positions(root)
            self.assertFalse(k.has_numeric_keypad(keys))
            with patch.object(k, "native_special_editability", side_effect=frozenset):
                self.assertEqual([x[0] for x in k.function_row(keys)], ["FK01", "FK02"])
            path = root / "event2/device/capabilities/key"
            path.parent.mkdir(parents=True)
            path.write_text(bitmap({71, 72, 73, 75, 76, 77, 79, 80, 81, 82}))
            self.assertTrue(k.has_numeric_keypad(k.hardware_positions(root)))
            path.write_text("invalid")
            self.assertFalse(k.has_numeric_keypad(k.hardware_positions(root)))

    def test_inventory_does_not_infer_keypad_from_unrelated_devices(self):
        import struct
        bits = struct.calcsize("L") * 8
        def bitmap(numbers):
            words = [sum(1 << (x % bits) for x in numbers if x // bits == i)
                     for i in range(max(numbers) // bits + 1)]
            return " ".join(f"{word:x}" for word in reversed(words))
        digits = (82, 79, 80, 81, 75, 76, 77, 71, 72, 73)
        mapping = {number + 8: f"KP{i}" for i, number in enumerate(digits)}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for i, subset in enumerate((digits[:5], digits[5:])):
                device = root / f"event{i}/device"
                (device / "capabilities").mkdir(parents=True)
                (device / "phys").write_text(f"private-identifier-{i}/input0")
                (device / "capabilities/key").write_text(bitmap({28, 30, 44, 57, *subset}))
            with patch.object(k, "evdev_keycodes", return_value=mapping):
                inventory = k.hardware_inventory(root)
                self.assertEqual(len(inventory), 2)
                self.assertEqual(k.advertised_positions(inventory), set(mapping.values()))
                self.assertFalse(k.inventory_has_numeric_keypad(inventory))
                report = k.hardware_report(root)
                self.assertIn("Automatic keypad: no", report)
                self.assertIn("Keyboard device groups: 2", report)
                self.assertNotIn("private-identifier", report)
                # The same two interfaces associated with one physical unit
                # may jointly expose a complete keypad.
                (root / "event1/device/phys").write_text("private-identifier-0/input1")
                self.assertTrue(k.inventory_has_numeric_keypad(k.hardware_inventory(root)))

    def test_controller_advertising_all_slots_does_not_invent_extended_geometry(self):
        names = k.ISO_POSITIONS | {"AE13", "AB11"}
        hardware = names | {f"FK{i:02}" for i in range(1, 25)} | {"I179"}
        codes = dict(enumerate(sorted(names), 8))
        symbols = {"AE13": ["NoSymbol"], "AB11": ["NoSymbol"], "I179": ["XF86Tools"]}
        self.assertEqual(k.visible_positions(codes, symbols, hardware), k.ISO_POSITIONS)
        self.assertEqual(k.row_geometry("auto", hardware), "iso")
        self.assertIn("AE13", k.visible_positions(codes, symbols, hardware, captured={"AE13"}))
        self.assertIn("AE13", k.visible_positions(codes, symbols, hardware, geometry="jis"))
        with patch.object(k, "native_special_editability", side_effect=frozenset):
            self.assertEqual({row[0] for row in k.function_row(hardware, symbols=symbols)},
                             {f"FK{i:02}" for i in range(1, 13)})
            captured = {row[0] for row in k.function_row(hardware, {"FK24", "I179"}, symbols=symbols)}
            self.assertTrue({"FK24", "I179"} <= captured)
