import subprocess
import unittest
from unittest.mock import patch

from uok_backends import ime, gnome_wayland as bridge
from uok_backends.result import ActivationResult

CATALOG = """language: Chinese
  libpinyin - Intelligent Pinyin
  rime - Rime
language: Japanese
  mozc-jp - Mozc
language: Spanish
  xkb:es::spa - Spanish
"""


class IMETests(unittest.TestCase):
    def setUp(self):
        self.target = ("ibus", "libpinyin")
        self.before = [("xkb", "es"), ("ibus", "mozc-jp")]
        self.sources = self.before.copy()
        self.current = self.sources[0]
        self.addCleanup(patch.stopall)
        self.session = patch.object(ime, "is_gnome_wayland", return_value=True).start()
        patch.object(ime.system, "strict_gnome_sources", side_effect=lambda: self.sources.copy()).start()
        patch.object(bridge, "current_source", side_effect=lambda: self.current).start()
        self.has = patch.object(bridge, "has_input_source",
                                side_effect=lambda *target: target in self.sources).start()
        self.write = patch.object(ime.profile_removal, "_write_sources", side_effect=self.set_sources).start()
        self.installed = patch.object(ime, "installed_engines", return_value=ime.parse_engines(CATALOG)).start()
        self.owner = patch("uok_backends.ime_packages.require_installed_engine").start()
        patch.object(ime, "configure_native_shortcuts", return_value="").start()
        self.remember = patch.object(ime, "_remember_normal").start()
        patch.object(ime, "_remember_engine").start()
        patch.object(bridge, "ime_layout", return_value=None).start()

    def set_sources(self, before, after):
        self.assertEqual(self.sources, before)
        self.sources = after.copy()

    def test_inventory_excludes_xkb_and_keeps_configured_missing_engine(self):
        self.sources.append(("ibus", "missing"))
        rows, warning = ime.inventory()
        self.assertEqual(warning, "")
        by_id = {engine.id: (installed, configured) for engine, installed, configured in rows}
        self.assertEqual(by_id, {"libpinyin": (True, False), "rime": (True, False),
                                 "mozc-jp": (True, True), "missing": (False, True)})

    def test_add_preserves_sources_and_selection(self):
        with patch.object(bridge, "activate_source") as activate:
            self.assertTrue(ime.add("libpinyin").ok)
        self.assertEqual(self.sources, self.before + [self.target])
        activate.assert_not_called()

    def test_unknown_engine_and_xkb_refused(self):
        for sid in ("not-installed", "xkb:es::spa", "x;bad"):
            with self.assertRaises(ime.IMEError):
                ime.add(sid)
        self.write.assert_not_called()

    def test_unsupported_desktop_read_only(self):
        self.session.return_value = False
        with self.assertRaises(ime.IMEError):
            ime.add("libpinyin")
        self.write.assert_not_called()

    def test_old_bridge_refuses_registration(self):
        self.has.side_effect = None
        self.has.return_value = None
        with self.assertRaises(ime.IMEError):
            ime.add("libpinyin")
        self.write.assert_not_called()

    def test_failed_registration_restores_exact_list(self):
        self.has.side_effect = None
        self.has.return_value = False
        with patch.object(ime.time, "sleep"):
            with self.assertRaises(ime.IMEError):
                ime.add("libpinyin")
        self.assertEqual(self.sources, self.before)
        self.assertEqual(self.write.call_count, 2)

    def test_remove_active_requires_switch_first(self):
        self.current = self.sources[1]
        with self.assertRaises(ime.IMEError):
            ime.remove("mozc-jp")
        self.write.assert_not_called()

    def test_remove_only_explicit_native_source(self):
        self.assertTrue(ime.remove("mozc-jp").ok)
        self.assertEqual(self.sources, [("xkb", "es")])

    def test_activation_exact_type_and_id(self):
        with patch.object(ime, "current_engine", return_value="mozc-jp"), \
             patch.object(bridge, "activate_ime", return_value=ActivationResult.ok_result()) as activate:
            self.assertTrue(ime.activate("mozc-jp").ok)
            activate.assert_called_once_with("mozc-jp", "es")
        self.write.assert_not_called()

    def test_activate_automatically_adds_and_remembers_normal(self):
        with patch.object(ime, "current_engine", return_value="libpinyin"), \
             patch.object(bridge, "activate_ime", return_value=ActivationResult.ok_result()) as activate:
            self.assertTrue(ime.activate("libpinyin").ok)
        self.remember.assert_called_once_with(("xkb", "es"))
        self.assertIn(self.target, self.sources)
        activate.assert_called_once_with("libpinyin", "es")

    def test_shell_selection_without_engine_is_not_success(self):
        with patch.object(ime, "current_engine", return_value="xkb:es::spa"), \
             patch.object(ime.time, "sleep"), \
             patch.object(bridge, "activate_ime", return_value=ActivationResult.ok_result()):
            with self.assertRaisesRegex(ime.IMEError, "IBus informa"):
                ime.activate("mozc-jp")

    def test_cached_uninstalled_engine_cannot_be_registered_or_activated(self):
        self.owner.side_effect = ime.IMEError("instalación no verificada")
        for operation in (ime.add, ime.activate):
            with self.assertRaisesRegex(ime.IMEError, "instalación"):
                operation("libpinyin")
        self.sources.append(self.target)
        with self.assertRaises(ime.IMEError):
            ime.activate("libpinyin")
        self.write.assert_not_called()

    def test_failed_activation_removes_new_source(self):
        with patch.object(ime, "current_engine", return_value="xkb:es::spa"), \
             patch.object(ime.time, "sleep"), \
             patch.object(bridge, "activate_ime", return_value=ActivationResult.ok_result()):
            with self.assertRaisesRegex(ime.IMEError, "IBus informa"):
                ime.activate("libpinyin")
        self.assertEqual(self.sources, self.before)

    def test_deactivate_restores_previous_xkb_without_removing_sources(self):
        self.current = self.sources[1]
        self.sources.append(("xkb", "de"))
        with patch.object(ime, "_last_normal", return_value=("xkb", "de")), \
             patch.object(bridge, "activate_source", return_value=ActivationResult.ok_result()) as activate:
            self.assertTrue(ime.deactivate().ok)
        activate.assert_called_once_with("xkb", "de")
        self.write.assert_not_called()

    def test_change_layout_keeps_engine(self):
        self.current = self.sources[1]
        self.sources.append(("xkb", "de"))
        with patch.object(bridge, "activate_ime", return_value=ActivationResult.ok_result()) as activate:
            self.assertTrue(ime.change_layout("de").ok)
        activate.assert_called_once_with("mozc-jp", "de")
        self.remember.assert_called_once_with(("xkb", "de"))

    def test_toggle_current_engine_returns_to_normal(self):
        self.current = self.sources[1]
        with patch.object(ime, "deactivate", return_value=ActivationResult.ok_result()) as deactivate:
            self.assertTrue(ime.toggle("mozc-jp").ok)
        deactivate.assert_called_once_with()

    def test_toggle_normal_uses_last_method(self):
        with patch.object(ime, "last_engine", return_value="mozc-jp"), \
             patch.object(ime, "activate", return_value=ActivationResult.ok_result()) as activate:
            self.assertTrue(ime.toggle().ok)
        activate.assert_called_once_with("mozc-jp")

    def test_deactivate_when_normal_does_not_change_anything(self):
        with patch.object(bridge, "activate_source") as activate:
            self.assertTrue(ime.deactivate().ok)
        activate.assert_not_called()

    def test_unavailable_catalog_does_not_hide_added_engines(self):
        self.installed.side_effect = ime.IMEError("offline")
        rows, warning = ime.inventory()
        self.assertEqual(warning, "offline")
        self.assertEqual([(e.id, installed, configured) for e, installed, configured in rows],
                         [("mozc-jp", False, True)])

class BridgeIMETests(unittest.TestCase):
    def test_native_source_query_uses_type_and_id(self):
        with patch.object(bridge, "_call", return_value=subprocess.CompletedProcess([], 0, "(false,)", "")) as call:
            self.assertIs(bridge.has_input_source("ibus", "mozc-jp"), False)
            call.assert_called_once_with("HasInputSource", "ibus", "mozc-jp")
        with patch.object(bridge, "_call", return_value=subprocess.CompletedProcess([], 1, "", "UnknownMethod")):
            self.assertIsNone(bridge.has_input_source("ibus", "mozc-jp"))

class RefreshTests(unittest.TestCase):
    def setUp(self):
        self.source = ("xkb", "es")
        self.sources = [self.source]
        self.addCleanup(patch.stopall)
        patch.object(ime, "is_gnome_wayland", return_value=True).start()
        patch.object(ime.system, "strict_gnome_sources", return_value=self.sources).start()
        self.current = patch.object(ime.bridge, "current_source", return_value=self.source).start()
        self.command = patch.object(ime.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "", "")).start()
        patch.object(ime.time, "sleep").start()

    def test_waits_until_requested_engine_announced(self):
        engine = ime.Engine("anthy", "Anthy", "Japanese")
        with patch.object(ime, "installed_engines", side_effect=[[], ime.IMEError("restarting"), [engine]]):
            self.assertEqual(ime.refresh_registry(lambda xs: engine in xs), [engine])
        self.assertEqual([call.args[0] for call in self.command.call_args_list],
                         [["ibus", "write-cache"], ["ibus", "restart"]])

    def test_refuses_when_composition_active(self):
        self.sources.append(("ibus", "anthy"))
        self.current.return_value = self.sources[-1]
        with self.assertRaises(ime.IMEError):
            ime.refresh_registry()
        self.command.assert_not_called()

    def test_unconfirmed_engine_never_reports_success(self):
        with patch.object(ime, "installed_engines", return_value=[]):
            with self.assertRaisesRegex(ime.IMEError, "todavía no confirma"):
                ime.refresh_registry(lambda xs: bool(xs))

    def test_failed_cache_write_never_restarts(self):
        self.command.return_value = subprocess.CompletedProcess([], 1, "", "error")
        with self.assertRaises(ime.IMEError):
            ime.refresh_registry()
        self.command.assert_called_once()


class CompositionModeTests(unittest.TestCase):
    def setUp(self):
        self.hira = {"key": "InputMode.Hiragana", "label": "Hiragana",
                     "type": "radio", "checked": False}
        self.latin = {"key": "InputMode.Latin", "label": "Latin",
                      "type": "radio", "checked": True}
        self.kata = {"key": "InputMode.Katakana", "label": "Katakana",
                     "type": "radio", "checked": True}
        self.addCleanup(patch.stopall)
        patch.object(bridge, "current_source", return_value=("ibus", "anthy")).start()
        patch.object(ime, "current_engine", return_value="anthy").start()
        patch.object(ime.time, "sleep").start()

    def test_explicit_activation_turns_latin_into_hiragana(self):
        with patch.object(bridge, "ime_properties", return_value=[self.hira, self.latin]), \
             patch.object(ime, "set_mode", return_value=True) as change:
            self.assertIn("Hiragana confirmado", ime.ensure_composition("anthy"))
        change.assert_called_once_with("anthy", "InputMode.Hiragana")

    def test_preserves_active_katakana(self):
        with patch.object(bridge, "ime_properties", return_value=[self.hira, self.kata]), \
             patch.object(ime, "set_mode") as change:
            self.assertIn("Katakana", ime.ensure_composition("anthy"))
        change.assert_not_called()

    def test_unannounced_property_is_not_guessed(self):
        with patch.object(bridge, "ime_properties", return_value=[self.latin]), \
             patch.object(ime, "set_mode") as change:
            self.assertIn("no confirmado", ime.ensure_composition("anthy"))
        change.assert_not_called()

    def test_other_engines_are_not_modified(self):
        with patch.object(bridge, "ime_properties") as props:
            self.assertEqual(ime.ensure_composition("mozc-jp"), "")
        props.assert_not_called()

    def test_checked_mode_requires_readback(self):
        with patch.object(bridge, "ime_properties", return_value=[self.hira, self.latin]), \
             patch.object(bridge, "set_ime_property", return_value=True) as set_prop:
            self.assertFalse(ime.set_mode("anthy", self.hira["key"]))
        set_prop.assert_called_once_with("anthy", self.hira["key"])
        with patch.object(bridge, "ime_properties", side_effect=[
                [self.hira, self.latin], [dict(self.hira, checked=True)]]), \
             patch.object(bridge, "set_ime_property", return_value=True):
            self.assertTrue(ime.set_mode("anthy", self.hira["key"]))


class NativeShortcutTests(unittest.TestCase):
    def test_anthy_only_disables_composition_toggles(self):
        bindings = {"circle_input_mode": ["Ctrl+comma", "Ctrl+less"], "on_off": ["F10"],
                    "latin_mode": ["Alt+L"], "circle_kana_mode": ["Ctrl+greater"],
                    "convert": ["space"], "select_next_candidate": ["Down"]}
        result = ime._without_anthy_toggles(bindings)
        self.assertEqual(result["circle_input_mode"], [])
        self.assertEqual(result["on_off"], [])
        self.assertEqual(result["latin_mode"], [])
        for key in ("circle_kana_mode", "convert", "select_next_candidate"):
            self.assertEqual(result[key], bindings[key])
        self.assertEqual(bindings["circle_input_mode"], ["Ctrl+comma", "Ctrl+less"])
