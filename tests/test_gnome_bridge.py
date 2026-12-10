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

    def test_no_gnome_activation_at_indicator_startup(self):
        tree = ast.parse((ROOT / "teclado-indicador.py").read_text())
        fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "sincronizar_estado_al_arrancar")
        ns = {"is_gnome_wayland": lambda: True}
        exec(compile(ast.Module(body=[fn], type_ignores=[]), "<startup>", "exec"), ns)
        ns[fn.name]()  # no subprocess, keyd or profile helpers in namespace

    def test_current_source_unknown_is_not_first_source(self):
        with patch.object(bridge, "_call", return_value=completed("('', '')")):
            self.assertIsNone(bridge.current_source())
