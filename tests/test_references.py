import ctypes.util
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uok_backends import bindings as b, references, manual_shortcuts as compiler


class ReferencesTests(unittest.TestCase):
    def test_shared_group_is_not_a_draft(self):
        data = {"version": 2, "reference": "qwerty",
                "rules": {"Ctrl+H": "undo", "Ctrl+Shift+H": "redo", "Alt+V": "Alt+B"}}
        live, drafts = b.split_rules(data)
        self.assertEqual(len(live["bindings"]), 3)
        self.assertFalse(drafts)
        _, groups, states = compiler.plan(b.project(data)[0])
        self.assertEqual(len(groups), 2)
        self.assertNotEqual(states["ctrl"], states["alt"])
        self.assertEqual(states["ctrl+shift"], states["ctrl"])
        self.assertEqual(states["alt+shift"], states["alt"])
        self.assertEqual(states["ctrl+altgr"], 0)
        del data["rules"]["Alt+V"]
        self.assertFalse(b.project(data)[1])

    @unittest.skipUnless(ctypes.util.find_library("xkbcommon") and
                         Path("/usr/share/X11/xkb/symbols/us").exists(), "no XKB")
    def test_actual_shared_symbols_and_modifiers(self):
        config, _ = b.project({"version": 2, "reference": "qwerty", "rules": {
            "Ctrl+H": "undo", "Ctrl+Shift+H": "redo", "Alt+V": "Alt+B"}})
        original = 'default xkb_symbols "basic" { include "us(dvorak)" };'
        symbols, manifest, _ = compiler.build(original, config, False, sid="uok_test")
        # Direct component includes also exercise the compiled map on older
        # libxkbcommon releases without evdev.post support.
        source = (b'xkb_keymap { xkb_keycodes { include "evdev+aliases(qwerty)" }; '
                  b'xkb_types { include "complete+uok_test(basic)" }; '
                  b'xkb_compatibility { include "complete" }; '
                  b'xkb_symbols { include "pc+uok_test+uok_test(uok_shortcuts_1):2+'
                  b'uok_test(uok_shortcuts_2):3+es:4+inet(evdev)" }; };')
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {"XKB_CONFIG_EXTRA_PATH": d}):
            root = Path(d)
            (root / "types").mkdir()
            (root / "symbols").mkdir()
            (root / "types/uok_test").write_bytes(compiler.publication_types(config, "uok_test"))
            (root / "symbols/uok_test").write_text(symbols)
            with compiler.xkb.Keymap(source) as km:
                compiler.verify_shared(km, config, manifest)
                self.assertEqual(km.sample("AC06", (False,) * 6)[0], "d")
                self.assertEqual(km.sample("AC06", (False,) * 6, 2)[0], "z")
                self.assertEqual(km.sample("AC06", (True,) + (False,) * 5, 2)[0], "Z")
                ctrl = (False, False, True, False, False, False)
                alt = (False, False, False, True, False, False)
                self.assertEqual(km.sample("AC06", ctrl, 2), ("z", ("Control",)))
                self.assertEqual(km.sample("AB04", ctrl, 2), ("v", ("Control",)))
                self.assertEqual(km.sample("AC06", alt, 1), ("h", ("Alt",)))
                self.assertEqual(km.sample("AB04", alt, 1), ("b", ("Alt",)))

    @unittest.skipUnless(ctypes.util.find_library("xkbcommon") and
                         Path("/usr/share/X11/xkb/symbols/us").exists(), "no XKB")
    def test_shared_numeric_punctuation_and_iso_across_references(self):
        for ref in ("qwerty", "qwertz", "azerty", "es", "us+dvorak", "ru", "gr",
                    "fr+bepo", "jp", "ara", "il", "in", "th", "ua",
                    "ru+phonetic", "gb+extd", "latam", "br", "es+cat", "es+nodeadkeys",
                    "us+colemak", "de+neo", "us+intl", "it", "pt", "pl", "cz",
                    "tr", "se", "hu", "ca+multix", "de+nodeadkeys"):
            if ref not in references.catalogue():
                continue
            with self.subTest(reference=ref):
                cfg, drafts = b.project({"version": 2, "reference": ref, "rules": {
                    "Ctrl+H": "undo", "Ctrl+Shift+H": "redo", "Alt+V": "Alt+B",
                    "Alt+1": "Alt+minus", "Alt+AC10": "Alt+3", "Super+LSGT": "Super+period",
                    "Ctrl+AE02": "Ctrl+2", "Ctrl+Shift+AE02": "Ctrl+Shift+2"}})
                self.assertFalse(drafts)
                original = 'default xkb_symbols "basic" { include "us(dvorak)" include "level3(ralt_switch)" };'
                symbols, manifest, _ = compiler.build(original, cfg, False, sid="uok_test")
                self.assertTrue(symbols.startswith(original))
                self.assertEqual(len(manifest["groups"]), 2)
                with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {"XKB_CONFIG_EXTRA_PATH": d}):
                    root = Path(d)
                    (root / "types").mkdir()
                    (root / "symbols").mkdir()
                    (root / "types/uok_test").write_bytes(compiler.publication_types(cfg, "uok_test"))
                    (root / "symbols/uok_test").write_text(symbols)
                    source = (b'xkb_keymap { xkb_keycodes { include "evdev+aliases(qwerty)" }; '
                              b'xkb_types { include "complete+uok_test(basic)" }; '
                              b'xkb_compatibility { include "complete" }; '
                              b'xkb_symbols { include "pc+uok_test+uok_test(uok_shortcuts_1):2+'
                              b'uok_test(uok_shortcuts_2):3+es:4+inet(evdev)" }; };')
                    base_source = source.replace(b"+uok_test(basic)", b"").replace(
                        b"+uok_test(uok_shortcuts_1):2+uok_test(uok_shortcuts_2):3+es:4", b"")
                    with compiler.xkb.Keymap(source) as km, compiler.xkb.Keymap(base_source) as base:
                        compiler.verify_original(km, base)
                        compiler.verify_shared(km, cfg, manifest)
                        compiler.verify_reference(km, cfg, manifest)
                        if references.nonstandard_caps(ref):
                            self.assertNotIn(f'include "{references.include(ref)}"', symbols)
                            self.assertEqual(km.sample("CAPS", (False,) * 6, 0),
                                             base.sample("CAPS", (False,) * 6, 0))
                        # Compare unaffected keys AND remapped positions on other
                        # layers to the real reference, including Caps and Shift.
                        for state in compiler.xkb.STATES:
                            shift, lock, ctrl, alt, super_, altgr = state
                            mask = compiler.model.state_key([m for m, on in zip(
                                compiler.model.MODIFIERS, (ctrl, alt, super_, shift, altgr)) if on])
                            group = manifest["states"][mask]
                            if not group:
                                for key in compiler.xkb.PHYSICAL:
                                    self.assertEqual(km.sample(key, state, 0), base.sample(key, state),
                                                     (ref, mask, key))
                                continue
                            overrides = {e["trigger"]["key"] for e in cfg["bindings"]
                                         if compiler.model.state_key(e["trigger"]["modifiers"]) == mask}
                            for key in compiler.xkb.PHYSICAL - overrides:
                                self.assertEqual(km.sample(key, state, group)[0],
                                                 references.samples(ref, state)[key][0], (ref, mask, key))
                        ctrl = (False, False, True, False, False, False)
                        alt = (False, False, False, True, False, False)
                        self.assertEqual(km.sample("AC06", (False,) * 6, 2)[0], "z")
                        self.assertEqual(km.sample("AE02", ctrl, 2)[0], "2")
                        self.assertEqual(km.sample("AE01", alt, 1)[0], "minus")
                        self.assertEqual(km.sample("AC10", alt, 1)[0], "3")
                        self.assertEqual(km.sample("AC06", (False,) * 6, 0)[0], "d")

    @unittest.skipUnless("de+neo" in references.catalogue(), "no Neo reference")
    def test_nonstandard_reference_gets_local_types_even_without_overrides(self):
        config, _ = b.project({"version": 2, "reference": "de+neo", "rules": {}})
        original = 'default xkb_symbols "basic" { include "es" };'
        symbols, manifest, _ = compiler.build(original, config, False, sid="uok_test")
        self.assertIn("UOK_ISO_", symbols)
        self.assertNotIn('include "de(neo)"', symbols)
        self.assertIsNotNone(compiler.publication_types(config, "uok_test"))
        self.assertEqual(manifest["states"]["ctrl+altgr"], 0)

    def test_unsupported_is_separate(self):
        data = {"version": 2, "reference": "qwerty",
                "rules": {"Ctrl+H": "undo", "Ctrl+J": "disabled", "Super+P": "shot-area"}}
        live, drafts = b.project(data)
        self.assertEqual(len(live["bindings"]), 1)
        self.assertEqual(set(drafts), {"Ctrl+J", "Super+P"})

    @unittest.skipUnless("us+dvorak" in references.catalogue(), "no XKB catalogue")
    def test_extra_variant(self):
        data = {"version": 2, "reference": "us+dvorak", "rules": {}}
        self.assertEqual(b.automatic(data, "Ctrl+H"), "Ctrl+D")
        live, _ = b.project(data)
        symbols = compiler.build_publication('default xkb_symbols "basic" { include "es" };',
                                             live, "uok_test", verify=False)
        self.assertIn('include "us(dvorak)"', symbols)
        plan = compiler.read_publication_plan(symbols)
        self.assertEqual(plan["groups"][0]["layout"], "uok_test")
        self.assertEqual(plan["states"]["altgr"], 0)

    def test_catalogue_is_restricted(self):
        for name in ('../etc', 'us")', 'uok_custom', 'xx+../abc'):
            with self.assertRaises(ValueError):
                b.decode({"version": 2, "reference": name, "rules": {}})

    def test_actions_roundtrip(self):
        for name, (_, _, combo) in b.CATALOG.items():
            self.assertEqual(b.steps(name), combo or name)

    def test_audit_reports_unavailable_without_hiding_other_references(self):
        with patch.object(references, "catalogue", return_value={"original": (), "es": (), "custom": ()}), \
             patch.object(references, "letters", side_effect=[{}, {}, ValueError("missing symbols")]):
            self.assertEqual(references.audit_levels(), {"es": None, "custom": "missing symbols"})

    def test_validation_reports_reference_and_caps_lock(self):
        # A map with a physical Caps Lock key cannot always share a reference
        # that maps Caps to a different modifier or BackSpace.
        config, _ = b.project({"version": 2, "reference": "qwerty", "rules": {
            "Ctrl+H": "undo", "Ctrl+Shift+H": "redo", "Alt+V": "Alt+B"}})
        _, _, states = compiler.plan(config)
        manifest = {"states": states}
        class InconsistentMap:
            def sample(self, key, state, group=0):
                shift, lock, ctrl, alt, super_, altgr = state
                mask = compiler.model.state_key([m for m,on in zip(
                    compiler.model.MODIFIERS, (ctrl, alt, super_, shift, altgr)) if on])
                if not any((ctrl, alt, super_, altgr)):
                    return compiler.target_symbol("z", shift), ()
                overrides = {("ctrl", "AC06"): "z", ("ctrl+shift", "AC06"): "z",
                             ("alt", "AB04"): "b"}
                target = overrides.get((mask, key))
                expected = (compiler.target_sample(target, state) if target else
                            references.samples("qwerty", state)[key])
                if lock:
                    return ("NoSymbol", ())
                return expected
        with self.assertRaisesRegex(ValueError, "Referencia qwerty.*Caps Lock.*publicación no es segura"):
            compiler.verify_shared(InconsistentMap(), config, manifest)

    @unittest.skipUnless(ctypes.util.find_library("xkbcommon") and
                         Path("/usr/share/X11/xkb/symbols/us").exists(), "no XKB")
    def test_full_state_audit(self):
        self.assertEqual(references.audit_states(["qwerty", "es", "missing-reference"]),
                         {"qwerty": None, "es": None,
                          "missing-reference": "compilation: 'missing-reference'"})

    def test_original_validation_detects_numlock_only_regression(self):
        class Original:
            def keycodes(self):
                return {91: "KPDL"}
            def sample(self, key, state, group=0, *, numlock=False):
                return ("KP_Decimal" if numlock else "KP_Delete"), ()
        class Changed(Original):
            def sample(self, key, state, group=0, *, numlock=False):
                return ("KP_Separator" if numlock else "KP_Delete"), ()
        compiler.verify_original(Original(), Original())
        with self.assertRaisesRegex(ValueError, "KPDL.*Num Lock=True"):
            compiler.verify_original(Changed(), Original())

    @unittest.skipUnless("jp" in references.catalogue(), "no Japanese reference")
    def test_jis_original_retains_positions_absent_in_reference(self):
        original = 'default xkb_symbols "basic" { include "jp" };'
        exercised = 0
        for ref in ("qwerty", "es", "de+neo"):
            if ref not in references.catalogue():
                continue
            with self.subTest(reference=ref):
                if not {"AE13", "AB11"} <= references.missing_positions(ref):
                    continue
                exercised += 1
                cfg, drafts = b.project({"version": 2, "reference": ref, "rules": {
                    "Ctrl+H": "Ctrl+Z", "Ctrl+Shift+H": "Ctrl+Shift+Z", "Alt+AE13": "Alt+minus"}})
                self.assertFalse(drafts)
                symbols, manifest, _ = compiler.build(original, cfg, False, sid="uok_test")
                types = compiler.publication_types(cfg, "uok_test", original)
                with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {"XKB_CONFIG_EXTRA_PATH": d}):
                    root = Path(d)
                    (root / "types").mkdir()
                    (root / "symbols").mkdir()
                    (root / "types/uok_test").write_bytes(types)
                    (root / "symbols/uok_test").write_text(symbols)
                    source = (b'xkb_keymap { xkb_keycodes { include "evdev+aliases(qwerty)" }; '
                              b'xkb_types { include "complete+uok_test(basic)" }; '
                              b'xkb_compatibility { include "complete" }; '
                              b'xkb_symbols { include "pc+uok_test+uok_test(uok_shortcuts_1):2+'
                              b'uok_test(uok_shortcuts_2):3+es:4+inet(evdev)" }; };')
                    with compiler.xkb.Keymap(source) as km:
                        compiler.verify_shared(km, cfg, manifest)
                        compiler.verify_reference(km, cfg, manifest)
                        ctrl = (False, False, True, False, False, False)
                        alt = (False, False, False, True, False, False)
                        super_ = (False, False, False, False, True, False)
                        self.assertEqual(km.sample("AE13", alt, manifest["states"]["alt"])[0], "minus")
                        for state, mask in ((ctrl, "ctrl"), (super_, "super")):
                            self.assertEqual(km.sample("AE13", state, manifest["states"][mask]),
                                             km.sample("AE13", state, 0))
                        self.assertEqual(km.sample("AB11", alt, manifest["states"]["alt"]),
                                         km.sample("AB11", alt, 0))

        self.assertGreater(exercised, 0)

    def test_jis_fallback_real_publication_rules(self):
        from test_ctrl_shortcuts import has_modern_xkbcli
        if not has_modern_xkbcli():
            self.skipTest("requires xkbcli >= 1.13")
        from uok_backends import user_xkb
        with tempfile.TemporaryDirectory() as d:
            home = Path(d)
            source = home / "original"
            source.write_text('default xkb_symbols "basic" { include "jp" };')
            cfg, _ = b.project({"version": 2, "reference": "qwerty", "rules": {
                "Ctrl+H": "Ctrl+Z", "Ctrl+Shift+H": "Ctrl+Shift+Z", "Alt+AE13": "Alt+minus"}})
            profile = {"id": "test_jis", "name": "JIS test", "xkb_file": str(source), "shortcuts": cfg}
            with patch("pathlib.Path.home", return_value=home), \
                 patch.dict(os.environ, {"HOME": str(home), "XDG_CONFIG_HOME": str(home / ".config")}):
                self.assertEqual(user_xkb.publish(profile), "uok_test_jis")
                self.assertEqual(user_xkb.published_source_id(profile), "uok_test_jis")
                user_xkb.unpublish(profile, [])
                self.assertEqual(source.read_text(), 'default xkb_symbols "basic" { include "jp" };')
