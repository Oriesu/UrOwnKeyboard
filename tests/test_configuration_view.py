import unittest
from unittest.mock import patch
from uok_backends import configuration_view as view, bindings


class ConfigurationViewTests(unittest.TestCase):
    def test_ime_uses_confirmed_xkb_base_not_engine_id(self):
        profile = {"id": "test", "name": "Dvorak test"}
        data = {"reference": "qwerty", "rules": {"Ctrl+H": "Ctrl+Z",
                                                "Ctrl+A": "Ctrl+A",
                                                "Ctrl+Q, K": "Ctrl+V, Ctrl+Z"}}
        profile["shortcut_drafts"] = {"Ctrl+Q, K": "Ctrl+V, Ctrl+Z"}
        with patch.object(view.session, "is_gnome_wayland", return_value=True), \
             patch.object(view.bridge, "current_source", return_value=("ibus", "anthy")), \
             patch.object(view.bridge, "ime_layout", return_value="uok_test"), \
             patch.object(view.ime, "current_engine", return_value="anthy"), \
             patch.object(view.ime, "installed_engines", return_value=[view.ime.Engine("anthy", "Anthy", "Japanese")]), \
             patch.object(view.profile_store, "load_profiles", return_value=[profile]), \
             patch.object(view.user_xkb, "published_source_id", return_value="uok_test"), \
             patch.object(view.user_xkb, "shortcut_token", return_value="token"), \
             patch.object(view.bridge, "shortcut_token", return_value="token"), \
             patch.object(view.layout_preview, "compile_profile", return_value="map") as compile_profile, \
             patch.object(bindings, "load", return_value=data), \
             patch.object(bindings, "automatic", side_effect=lambda d, k: "Ctrl+A" if k == "Ctrl+A" else None):
            snap = view.current_snapshot("/tmp/config")
        compile_profile.assert_called_once_with(profile, published=True)
        self.assertEqual((snap.title, snap.ime, snap.keymap), ("Dvorak test", "Anthy", "map"))
        self.assertEqual([c.trigger for c in snap.changes], ["Ctrl+H", "Ctrl+Q, K"])
        self.assertEqual([c.status for c in snap.changes], ["Configurado y cargado", "Solo local"])
        self.assertEqual(snap.changes[1].kind, "Combinación / macro")
        self.assertIn("QWERTY", snap.reference)

    def test_unknown_ime_base_is_not_guessed_from_saved_layout(self):
        with patch.object(view.session, "is_gnome_wayland", return_value=True), \
             patch.object(view.bridge, "current_source", return_value=("ibus", "anthy")), \
             patch.object(view.bridge, "ime_layout", return_value=None), \
             patch.object(view.ime, "current_engine", return_value="xkb:es::spa"), \
             patch.object(view.ime, "installed_engines", return_value=[]), \
             patch.object(view.profile_store, "load_profiles", return_value=[]), \
             patch.object(view.layout_preview, "compile_layout") as compile_layout:
            snap = view.current_snapshot("/tmp/config")
        compile_layout.assert_not_called()
        self.assertIsNone(snap.keymap)
        self.assertIn("IBus no confirmado", snap.ime)
        self.assertEqual(snap.reference, "No verificado")

    def test_system_layout_has_no_external_reference(self):
        with patch.object(view.session, "is_gnome_wayland", return_value=True), \
             patch.object(view.bridge, "current_source", return_value=("xkb", "es")), \
             patch.object(view.ime, "current_engine", return_value="xkb:es::spa"), \
             patch.object(view.profile_store, "load_profiles", return_value=[]), \
             patch.object(view.layout_preview, "compile_layout", return_value="map") as compile_layout:
            snap = view.current_snapshot("/tmp/config")
        compile_layout.assert_called_once_with("es")
        self.assertEqual(snap.ime, "Escritura normal")
        self.assertEqual(snap.reference, "Distribución original")
        self.assertEqual(snap.changes, ())


if __name__ == "__main__":
    unittest.main()
