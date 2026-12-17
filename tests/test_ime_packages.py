import subprocess
import unittest
from unittest.mock import patch
from uok_backends import ime, ime_packages as pk


class PackageTests(unittest.TestCase):
    def setUp(self):
        self.available = pk.Package("ibus-mozc", "Mozc", "Japanese", False, True)
        self.installed = pk.Package("ibus-mozc", "Mozc", "Japanese", True, True)
        self.pinyin = pk.Package("ibus-libpinyin", "Pinyin", "Chinese", True, True)

    def test_installed_visual_state_distinguishes_pending_and_active(self):
        from dataclasses import replace
        row = pk.Row("anthy", "ibus-anthy", "Anthy", "Japanese", True, True, False, False, False)
        self.assertTrue(row.present)
        self.assertEqual(pk.display_state(row, None, None),
                         ("Instalado · pendiente de IBus", "emblem-ok-symbolic"))
        ready = replace(row, ready=True)
        self.assertEqual(pk.display_state(ready, None, None), ("Instalado", "emblem-ok-symbolic"))
        self.assertEqual(pk.display_state(ready, ("ibus", "anthy"), "anthy"),
                         ("Activo", "media-playback-start-symbolic"))
        self.assertEqual(pk.display_state(ready, ("ibus", "anthy"), "xkb:es::spa")[1],
                         "dialog-warning-symbolic")
        available = replace(row, engine="", installed=False)
        self.assertFalse(available.present)
        self.assertEqual(pk.display_state(available, None, None), ("Disponible para instalar", ""))

    def test_custom_visual_state_distinguishes_local_and_published(self):
        from dataclasses import replace
        local = pk.Row("m17n:t:uok-test", "", "Test", "Personalizado", False, True, False, False, False, "test")
        self.assertFalse(local.present)
        self.assertEqual(pk.display_state(local, None, None), ("Diccionario local", ""))
        published = replace(local, published=True, ready=True)
        self.assertTrue(published.present)
        self.assertEqual(pk.display_state(published, None, None), ("Publicado", "emblem-ok-symbolic"))

    def test_catalog_search_filters_non_engines_and_verifies_installed(self):
        search = subprocess.CompletedProcess([], 0, "ibus-mozc - Mozc\nibus-table-cangjie3 - Cangjie3\nibus-table - framework\nibus-mozc-dbgsym - debug\n", "")
        dpkg = subprocess.CompletedProcess([], 0, "ibus-mozc:amd64\tinstalled\nibus-table-cangjie3\tconfig-files\n", "")
        with patch.object(pk, "_run", side_effect=[search, dpkg]):
            items = pk.package_inventory()
        self.assertEqual(set(items), {"ibus-mozc", "ibus-table-cangjie3"})
        self.assertTrue(items["ibus-mozc"].installed)
        self.assertFalse(items["ibus-table-cangjie3"].installed)

    def test_catalog_merges_live_engines_without_inventing_uninstalled_ids(self):
        engines = [(ime.Engine("libpinyin", "Pinyin", "Chinese"), True, True)]
        with patch.object(ime, "inventory", return_value=(engines, "")), \
             patch.object(pk, "package_inventory", return_value={"ibus-mozc": self.available, "ibus-libpinyin": self.pinyin}), \
             patch.object(pk, "providers", return_value={"libpinyin": "ibus-libpinyin"}), \
             patch.object(ime, "is_gnome_wayland", return_value=True), \
             patch.object(ime.bridge, "current_source", return_value=("ibus", "libpinyin")):
            rows, warning, current = pk.catalog()
        self.assertEqual(len(rows), 2)
        self.assertEqual(sum(r.active for r in rows), 1)
        self.assertEqual(next(r for r in rows if r.package == "ibus-mozc").engine, "")

    def test_install_only_uses_verified_repository_package(self):
        with patch.object(pk, "package_inventory", side_effect=[{"ibus-mozc": self.available}, {"ibus-mozc": self.installed}]), \
             patch.object(pk, "package_actions_available", return_value=True), \
             patch.object(pk, "_privileged") as action:
            self.assertTrue(pk.install("ibus-mozc").ok)
        action.assert_called_once_with(["/usr/bin/apt-get", "--yes", "--no-remove", "--no-install-recommends", "install", "ibus-mozc"])

    def test_install_refuses_unknown_package(self):
        with patch.object(pk, "package_inventory", return_value={}), \
             patch.object(pk, "package_actions_available", return_value=True), patch.object(pk, "_privileged") as action:
            with self.assertRaises(ime.IMEError):
                pk.install("gnome-shell")
        action.assert_not_called()

    def test_remove_blocks_dependency_removals(self):
        sources = [("xkb", "es"), ("ibus", "mozc-jp")]
        simulation = subprocess.CompletedProcess([], 0, "Remv ibus-mozc [1]\nRemv gnome-shell [1]\n", "")
        with patch.object(pk, "package_inventory", return_value={"ibus-mozc": self.installed}), \
             patch.object(pk, "package_actions_available", return_value=True), \
             patch.object(ime, "is_gnome_wayland", return_value=True), \
             patch.object(ime.system, "strict_gnome_sources", return_value=sources), \
             patch.object(ime.bridge, "current_source", return_value=sources[0]), \
             patch.object(ime, "installed_engines", return_value=[ime.Engine("mozc-jp", "Mozc", "Japanese")]), \
             patch.object(pk, "providers", return_value={"mozc-jp": "ibus-mozc"}), \
             patch.object(pk, "_run", return_value=simulation), patch.object(pk, "_privileged") as action, \
             patch.object(ime.profile_removal, "_write_sources") as write:
            with self.assertRaises(ime.IMEError):
                pk.uninstall("ibus-mozc")
        action.assert_not_called()
        write.assert_not_called()

    def test_uninstall_detaches_only_matching_sources(self):
        sources = [("xkb", "es"), ("ibus", "mozc-jp"), ("ibus", "libpinyin")]
        simulation = subprocess.CompletedProcess([], 0, "Remv ibus-mozc [1]\n", "")
        with patch.object(pk, "package_inventory", side_effect=[{"ibus-mozc": self.installed, "ibus-libpinyin": self.pinyin}, {"ibus-mozc": self.available}]), \
             patch.object(pk, "package_actions_available", return_value=True), \
             patch.object(ime, "is_gnome_wayland", return_value=True), \
             patch.object(ime.system, "strict_gnome_sources", side_effect=[sources, [sources[0], sources[2]]]), \
             patch.object(ime.bridge, "current_source", return_value=sources[0]), \
             patch.object(ime, "installed_engines", return_value=[]), \
             patch.object(pk, "providers", return_value={"mozc-jp": "ibus-mozc", "libpinyin": "ibus-libpinyin"}), \
             patch.object(pk, "_run", return_value=simulation), patch.object(pk, "_privileged") as action, \
             patch.object(ime.profile_removal, "_write_sources") as write, patch.object(ime, "_confirm", return_value=True), \
             patch.object(ime, "refresh_registry") as refresh:
            self.assertTrue(pk.uninstall("ibus-mozc").ok)
        write.assert_called_once_with(sources, [sources[0], sources[2]])
        action.assert_called_once_with(["/usr/bin/dpkg", "--remove", "ibus-mozc"])
        predicate = refresh.call_args.args[0]
        self.assertFalse(predicate([ime.Engine("mozc-jp", "Mozc", "Japanese")]))
        self.assertTrue(predicate([ime.Engine("libpinyin", "Pinyin", "Chinese")]))

    def test_activate_installed_package_waits_for_real_engine(self):
        anthy = pk.Package("ibus-anthy", "Anthy", "Japanese", True, True)
        engine = ime.Engine("anthy", "Anthy", "Japanese")
        def refresh(check):
            self.assertTrue(check([engine]))
            return [engine]
        with patch.object(pk, "package_inventory", return_value={anthy.name: anthy}), \
             patch.object(pk, "_owned_engines", return_value={"anthy"}), \
             patch.object(ime, "installed_engines", return_value=[]), \
             patch.object(ime, "refresh_registry", side_effect=refresh) as reloader, \
             patch.object(ime, "activate") as activate:
            pk.activate_package(anthy.name)
        reloader.assert_called_once()
        activate.assert_called_once_with("anthy")

    def test_package_multiple_live_engines_does_not_guess(self):
        engines = [ime.Engine("mozc-jp", "Mozc", "Japanese"), ime.Engine("mozc-on", "Mozc on", "Japanese")]
        with patch.object(pk, "package_inventory", return_value={self.installed.name: self.installed}), \
             patch.object(pk, "_owned_engines", return_value=set()), \
             patch.object(ime, "installed_engines", return_value=engines), \
             patch.object(ime, "refresh_registry") as reloader, \
             patch.object(ime, "activate") as activate:
            with self.assertRaisesRegex(ime.IMEError, "varios métodos"):
                pk.activate_package(self.installed.name)
        reloader.assert_not_called()
        activate.assert_not_called()


    def test_cached_uninstalled_engine_not_ready_or_installed(self):
        engine = ime.Engine("mozc-jp", "Mozc", "Japanese")
        with patch.object(ime, "inventory", return_value=([(engine, True, True)], "")), \
             patch.object(pk, "package_inventory", return_value={self.available.name: self.available}), \
             patch.object(ime, "is_gnome_wayland", return_value=True), \
             patch.object(ime.bridge, "current_source", return_value=("xkb", "es")):
            rows, _, _ = pk.catalog()
            ghost = next(row for row in rows if row.engine)
            self.assertFalse(ghost.present)
            self.assertFalse(ghost.ready)
            with self.assertRaises(ime.IMEError):
                pk.require_installed_engine(engine.id)

    def test_verified_table_owner_matches_engine_case(self):
        item = pk.Package("ibus-table-cangjie3", "Cangjie3", "Chinese", True, True)
        with patch.object(pk, "_owned_engines", return_value={"table:cangjie3"}):
            self.assertEqual(pk.providers({item.name: item}, {"table:Cangjie3"}),
                             {"table:Cangjie3": item.name})
