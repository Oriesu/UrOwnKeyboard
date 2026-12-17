import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uok_backends import composition as c


def sample():
    return {'version': 1, 'id': 'personal', 'name': 'Símbolos y palabras', 'rules': [
        {'code': 'ni', 'output': '你', 'priority': 2},
        {'code': 'ni', 'output': '尼', 'priority': 1},
        {'code': 'nihao', 'output': '你好', 'priority': 10},
        {'code': 'pi', 'output': 'π', 'priority': 0},
        {'code': 'saludo', 'output': 'Buenos días 👋', 'priority': 5}]}


class CompositionTests(unittest.TestCase):
    def test_candidates_and_prefix(self):
        d = c.parse(sample())
        self.assertEqual([r.output for r in c.candidates(d, 'ni')], ['你', '尼'])
        self.assertEqual(c.ambiguities(d), (['ni'], ['ni']))
        self.assertEqual(c.candidates(d, 'n'), [])

    def test_roundtrip(self):
        d = c.parse(sample())
        self.assertEqual(c.parse(json.loads(c.encode(d))), d)

    def test_invalid_fields(self):
        for field, value in [('id', '../a'), ('version', True), ('name', 'a\n'), ('rules', [])]:
            data = sample(); data[field] = value
            with self.subTest(field=field), self.assertRaises(c.CompositionError):
                c.parse(data)
        for field, value in [('code', 'a 1'), ('output', '\t'), ('priority', True), ('priority', -1)]:
            data = sample(); data['rules'][0][field] = value
            with self.subTest(field=field), self.assertRaises(c.CompositionError):
                c.parse(data)

    def test_normalized_duplicate(self):
        data = sample()
        data['rules'] += [{'code': 'a', 'output': 'é', 'priority': 1}, {'code': 'a', 'output': 'e\u0301', 'priority': 2}]
        with self.assertRaises(c.CompositionError):
            c.parse(data)

    def test_tie_preserves_order(self):
        data = sample(); data['rules'][1]['priority'] = 2
        self.assertEqual([r.output for r in c.candidates(c.parse(data), 'ni')], ['你', '尼'])

    def test_local_lifecycle_and_collision(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(c.Path, 'home', return_value=Path(tmp)), patch.dict(os.environ, {'XDG_CONFIG_HOME': str(Path(tmp)/'config')}):
            d = c.parse(sample()); path = c.save(d)
            self.assertEqual(c.list_ids(), ['personal']); self.assertEqual(c.get('personal'), d)
            with self.assertRaises(c.CompositionError): c.save(d)
            data = sample(); data['name'] = 'Otro'; updated = c.parse(data)
            c.save(updated, previous=d)
            with self.assertRaises(c.CompositionError): c.remove(d)
            exported = Path(tmp)/'copy.json'; c.export(updated, exported)
            self.assertEqual(c.load(exported), updated)
            c.remove(updated); self.assertFalse(path.exists())

    def test_refuse_symlink_and_duplicate_json_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'data.json'; path.write_text('{"version":1,"version":1}')
            with self.assertRaises(c.CompositionError): c.load(path)
            symlink = Path(tmp)/'link.json'; symlink.symlink_to(path)
            with self.assertRaises(c.CompositionError): c.load(symlink)
