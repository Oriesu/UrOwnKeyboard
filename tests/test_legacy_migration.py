import runpy
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


class LegacyMigrationTests(unittest.TestCase):
    def setUp(self):
        script = Path(__file__).resolve().parents[1] / "scripts/cleanup-legacy-xkb.py"
        self.plan = runpy.run_path(str(script))["plan"]
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "rules").mkdir()
        (self.root / "symbols").mkdir()
        self.registry = self.root / "rules/evdev.xml"
        self.symbols = self.root / "symbols/layers_probe"
        self.symbols.write_text("custom symbols")
        self.before = ('<xkbConfigRegistry><layoutList>\n'
                       '<layout><configItem><name>es</name></configItem></layout>\n'
                       ' <!-- UOK layout: layers_probe -->\n'
                       '<layout><configItem><name>layers_probe</name>'
                       '<shortDescription>uok</shortDescription>'
                       '<description>UOK - Test</description>'
                       '</configItem></layout>\n'
                       '<!-- /UOK layout: layers_probe -->\n'
                       '</layoutList></xkbConfigRegistry>')
        self.registry.write_text(self.before)
        self.query = patch("subprocess.run", return_value=subprocess.CompletedProcess(
            [], 1, "", "dpkg-query: no path found matching pattern")).start()
        self.addCleanup(patch.stopall)

    def test_plan_removes_exact_block_without_writing(self):
        registry, symbols, original, updated = self.plan(self.root, "layers_probe")
        self.assertEqual(registry, self.registry)
        self.assertEqual(symbols, self.symbols)
        self.assertNotIn(b"layers_probe", updated)
        self.assertIn(b"<name>es</name>", updated)
        self.assertEqual(self.registry.read_bytes(), original)
        self.assertTrue(self.symbols.exists())

    def test_package_owned_symbols_refused(self):
        self.query.return_value = subprocess.CompletedProcess([], 0, "package: path", "")
        with self.assertRaises(ValueError):
            self.plan(self.root, "layers_probe")

    def test_missing_marker_refused(self):
        self.registry.write_text(self.before.replace("<!-- /UOK layout: layers_probe -->", ""))
        with self.assertRaises(ValueError):
            self.plan(self.root, "layers_probe")

    def test_additional_rule_reference_refused(self):
        (self.root / "rules/evdev").write_text("layers_probe = layers_probe")
        with self.assertRaises(ValueError):
            self.plan(self.root, "layers_probe")

    def test_missing_symbols_allows_marked_registry_cleanup(self):
        self.symbols.unlink()
        registry, symbols, original, updated = self.plan(self.root, "layers_probe")
        self.assertEqual(registry, self.registry)
        self.assertFalse(symbols.exists())
        self.assertNotIn(b"layers_probe", updated)
        self.assertIn(b"<name>es</name>", updated)
        self.assertEqual(self.registry.read_bytes(), original)

    def test_dangling_symbol_symlink_is_not_treated_as_missing(self):
        self.symbols.unlink()
        self.symbols.symlink_to(self.root / "missing")
        with self.assertRaises(ValueError):
            self.plan(self.root, "layers_probe")
