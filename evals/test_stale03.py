"""Offline checks for stale-03: candidates without the detector, blind labels, then reveal."""
import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent / 'stale'))
import stale03

RULES = ('# Rules\n\n- Always call `start_engine` before tests\n- Use the helper for setup\n\n'
         '| Example | Use |\n| `legacy_example` | setup |\n')
CODE = 'def start_engine():\n    pass  # helper\n\n\ndef legacy_example():\n    pass\n\n\ndef stop_engine():\n    pass\n'


def git(repo, *args):
    return subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', *args], cwd=repo,
                          check=True, capture_output=True, text=True).stdout.strip()


class Stale03Test(unittest.TestCase):
    def test_plan_names_both_sets_and_keeps_them_apart(self):
        data = stale03.plan()
        self.assertEqual({k: len(v) for k, v in data['sets'].items()}, {'heldout': 5, 'development': 17})
        self.assertFalse(set(data['sets']['heldout']) & set(data['sets']['development']))
        self.assertIn('never pooled', ' '.join(data['rules']))

    def test_frozen_plan_is_current(self):
        if not stale03.PLAN.exists():
            self.skipTest('not frozen yet')
        stale03.frozen(detector=False)  # tsumugi may change later; reveal checks the detector

    def test_published_stale03(self):
        import evidence
        summary = evidence.published_blind_labels()
        self.assertEqual((summary['heldout']['stale'], summary['heldout']['findings']), (0, 0))
        dev = summary['development']
        self.assertEqual((dev['flagged_stale'], dev['stale'], dev['recall'], dev['precision']), (6, 8, 0.75, 0.857))
        data = json.loads((evidence.ROOT / 'docs/stale-03-evidence.json').read_text())
        plan = json.loads(stale03.PLAN.read_text())
        next(c for c in data['candidates'] if c['flagged'])['label'] = 'uncertain'
        with self.assertRaisesRegex(ValueError, 'summary does not match'):
            evidence.blind_labels(data, plan)

    def test_sheet_labels_and_reveal_on_a_local_repository(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / 'demo'
            repo.mkdir()
            git(repo, 'init', '-q', '-b', 'main')
            (repo / 'AGENTS.md').write_text(RULES)
            (repo / 'engine.py').write_text(CODE)
            git(repo, 'add', '-A')
            git(repo, 'commit', '-qm', 'rules and code')
            (repo / 'engine.py').write_text('def stop_engine():\n    pass\n')
            git(repo, 'commit', '-qam', 'drop helpers')
            head = git(repo, 'rev-parse', 'HEAD')
            fixture = dict(stale03.plan(), sets={'heldout': {'demo/engine': dict(sha=head, clone=str(repo))}})
            with patch.object(stale03, 'frozen', return_value=fixture):
                rows = stale03.sheet('t1', results=Path(tmp) / 'results')
                self.assertEqual(sorted((r['word'], r['line']) for r in rows),
                                 [('helper', 4), ('legacy_example', 7), ('start_engine', 3)])
                folder = Path(tmp) / 'results' / 't1'
                with self.assertRaisesRegex(ValueError, 'before reveal'):
                    stale03.reveal('t1', results=Path(tmp) / 'results')
                labels = json.loads((folder / 'labels.json').read_text())
                for row in rows:
                    labels[row['id']] = dict(label='not_reference' if row['word'] == 'helper' else 'stale', note='checked')
                (folder / 'labels.json').write_text(json.dumps(labels))
                with redirect_stdout(io.StringIO()):
                    evidence = stale03.reveal('t1', results=Path(tmp) / 'results')
            summary = evidence['summary']['heldout']
            self.assertEqual((summary['stale'], summary['flagged_stale'], summary['recall']), (2, 1, 0.5))
            self.assertEqual((summary['findings_matched'], summary['precision']), (1, 1.0))
            self.assertEqual(summary['missed']['not_rule_line'], 1)  # the table row
            self.assertTrue(all('text' not in c and 'clone' not in c for c in evidence['candidates']))


if __name__ == '__main__':
    unittest.main()
