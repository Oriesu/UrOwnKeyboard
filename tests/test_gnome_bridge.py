import ast
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

from uok_backends import gnome_wayland as bridge, system_xkb_install as xkb
from uok_backends.result import ActivationResult

ROOT = Path(__file__).resolve().parents[1]


def completed(stdout, code=0, stderr=""):
    return subprocess.CompletedProcess([], code, stdout, stderr)


class GnomeBridgeTests(unittest.TestCase):
    def test_exact_identity_and_confirmation(self):
        with patch.object(bridge, "_call", side_effect=[completed("(true,)"), completed("('xkb', 'uok_layers_probe')")]) as call:
            result = bridge.activate_source("xkb", "uok_layers_probe")
        self.assertTrue(result.ok)
        self.assertEqual(call.call_args_list[0].args, ("Activate", "xkb", "uok_layers_probe"))
        self.assertEqual(call.call_args_list[1].args, ("GetCurrent",))

    def test_bridge_unavailable_does_not_fall_back(self):
        with patch.object(bridge, "_call", return_value=completed("", 1, "UnknownMethod")) as call:
            result = bridge.activate_source("xkb", "es")
        self.assertFalse(result.ok)
        call.assert_called_once_with("Activate", "xkb", "es")

    def test_accepted_is_not_confirmed(self):
        with patch.object(bridge, "_call", side_effect=[completed("(true,)")] + [completed("('xkb', 'es')")] * 5), patch.object(bridge.time, "sleep"):
            self.assertFalse(bridge.activate_source("xkb", "de").ok)

    def test_rejected_does_not_query_or_retry(self):
        with patch.object(bridge, "_call", return_value=completed("(false,)")) as call:
            self.assertFalse(bridge.activate_source("xkb", "de").ok)
        call.assert_called_once_with("Activate", "xkb", "de")

    def test_bridge_commands_only_use_dbus(self):
        with patch("subprocess.run", return_value=completed("(true,)")) as run:
            bridge._call("Activate", "xkb", "de")
        cmd = run.call_args.args[0]
        self.assertEqual(cmd[:2], ["gdbus", "call"])
        self.assertIn("org.urownkeyboard.InputSources.Activate", cmd)

    def test_profile_requires_verified_published_source(self):
        profile = {"id": "layers_probe"}
        with patch("uok_backends.user_xkb.published_source_id", return_value=None), patch.object(bridge, "activate_source") as activate:
            self.assertFalse(xkb.activate_profile_gnome_wayland(profile).ok)
            activate.assert_not_called()
        with patch("uok_backends.user_xkb.published_source_id", return_value="uok_layers_probe"), patch.object(xkb, "strict_gnome_sources", return_value=[("xkb", "uok_layers_probe")]), patch.object(bridge, "activate_source", return_value=ActivationResult.ok_result()) as activate:
            result = xkb.activate_profile_gnome_wayland(profile)
            self.assertTrue(result.ok)
            self.assertEqual(result.message, "uok_layers_probe")
            activate.assert_called_once_with("xkb", "uok_layers_probe")

    def test_plain_profile_registers_then_activates(self):
        profile = {"id": "test"}
        before = [("xkb", "es"), ("ibus", "example")]
        after = before + [("xkb", "uok_test")]
        with patch("uok_backends.user_xkb.published_source_id", return_value="uok_test"), \
             patch.object(xkb, "strict_gnome_sources", side_effect=[before, after]), \
             patch("uok_backends.profile_removal._write_sources") as write, \
             patch.object(bridge, "current_source", return_value=before[0]), \
             patch.object(bridge, "source_available", return_value=False), \
             patch.object(bridge, "refresh_source", return_value=True) as refresh, \
             patch.object(bridge, "confirm_source", return_value=True), \
             patch.object(bridge, "activate_source", return_value=ActivationResult.ok_result()) as activate:
            self.assertTrue(xkb.activate_profile_gnome_wayland(profile).ok)
        write.assert_called_once_with(before, after)
        refresh.assert_called_once_with("uok_test")
        activate.assert_called_once_with("xkb", "uok_test")

    def test_plain_profile_no_registration_when_bridge_unavailable(self):
        with patch("uok_backends.user_xkb.published_source_id", return_value="uok_test"), \
             patch.object(xkb, "strict_gnome_sources", return_value=[("xkb", "es")]), \
             patch.object(bridge, "current_source", return_value=None), \
             patch("uok_backends.profile_removal._write_sources") as write:
            self.assertFalse(xkb.activate_profile_gnome_wayland({"id": "test"}).ok)
        write.assert_not_called()

    def test_failed_registration_rolls_back_only_new_source(self):
        before = [("xkb", "es"), ("xkb", "de")]
        after = before + [("xkb", "uok_test")]
        with patch("uok_backends.user_xkb.published_source_id", return_value="uok_test"), \
             patch.object(xkb, "strict_gnome_sources", side_effect=[before, after]), \
             patch.object(bridge, "current_source", return_value=before[0]), \
             patch.object(bridge, "source_available", return_value=False), \
             patch.object(bridge, "refresh_source", return_value=True), \
             patch.object(bridge, "confirm_source", return_value=False), \
             patch("uok_backends.profile_removal._write_sources") as write:
            self.assertFalse(xkb.register_profile_gnome_wayland({"id": "test"}).ok)
        self.assertEqual([call.args for call in write.call_args_list], [(before, after), (after, before)])

    def test_registration_does_not_activate(self):
        before = [("xkb", "es")]
        with patch("uok_backends.user_xkb.published_source_id", return_value="uok_test"), \
             patch.object(xkb, "strict_gnome_sources", return_value=before), \
             patch.object(bridge, "current_source", return_value=before[0]), \
             patch.object(bridge, "source_available", return_value=False), \
             patch.object(bridge, "refresh_source", return_value=True), \
             patch.object(bridge, "confirm_source", return_value=True), \
             patch("uok_backends.profile_removal._write_sources"), \
             patch.object(bridge, "activate_source") as activate:
            self.assertTrue(xkb.register_profile_gnome_wayland({"id": "test"}).ok)
        activate.assert_not_called()

    def test_no_gnome_activation_at_indicator_startup(self):
        tree = ast.parse((ROOT / "teclado-indicador.py").read_text())
        fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "sincronizar_estado_al_arrancar")
        ns = {"is_gnome_wayland": lambda: True}
        exec(compile(ast.Module(body=[fn], type_ignores=[]), "<startup>", "exec"), ns)
        ns[fn.name]()  # no subprocess, keyd or profile helpers in namespace

    def test_current_source_unknown_is_not_first_source(self):
        with patch.object(bridge, "_call", return_value=completed("('', '')")):
            self.assertIsNone(bridge.current_source())
