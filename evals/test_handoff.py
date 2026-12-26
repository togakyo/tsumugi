"""The entry point for every agent must stay short, link to real files and hold no labelling results."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class HandoffTest(unittest.TestCase):
    def test_entry_point(self):
        text = (ROOT / 'docs/handoff.md').read_text(encoding='utf-8')
        self.assertLess(len(text.encode()), 8000)
        for heading in ('いまの状態', '次の作業', 'してはいけないこと', '始め方と終わり方'):
            self.assertIn(heading, text)
        for target in re.findall(r'\]\(([^)#:]+)\)', text):
            self.assertTrue((ROOT / 'docs' / target).exists(), target)
        for name in re.findall(r'`((?:tests|evals|\.claude)/[\w./-]+)`', text):
            self.assertTrue((ROOT / name).exists(), name)
        # Labellers may read this file, so it must not reveal earlier labels.
        self.assertNotRegex(text, r'still_exists|not_reference|\d+ stale')
        for name in ('AGENTS.md', 'CLAUDE.md'):
            self.assertIn('docs/handoff.md', (ROOT / name).read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
