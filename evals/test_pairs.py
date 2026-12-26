"""Small public contrast pairs. Treat every submitted string as plain data."""
import json
from pathlib import Path
import unittest

from tsumugi.preflight import conflicts


class PairsTest(unittest.TestCase):
    def test_preflight_pairs(self):
        rows = json.loads(Path(__file__).with_name('preflight-pairs.json').read_text())
        self.assertTrue(rows)
        seen = set()
        for row in rows:
            with self.subTest(pair=row['id']):
                self.assertEqual(set(row), {'id', 'rule', 'warn', 'quiet', 'change'})
                self.assertNotIn(row['id'], seen)
                seen.add(row['id'])
                for value in row.values():
                    self.assertTrue(isinstance(value, str) and value.strip() and len(value) <= 500
                                    and len(value.splitlines()) == 1)
                self.assertIn(row['change'], ('retire', 'optional'))
                self.assertEqual(conflicts(row['quiet'], row['rule'], exact=True), [])
                self.assertEqual(conflicts(row['warn'], row['rule'], exact=True), [dict(line=1, change=row['change'])])
