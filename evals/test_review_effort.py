import io
import json
import random
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import review_effort as study


class ReviewEffortTest(unittest.TestCase):
    def test_balance_grouped_occurrences_and_ignore_unreviewable(self):
        findings = [dict(kind='duplicate')]
        for i in range(7):
            findings.append(dict(kind='dead_path' if i < 3 else 'stale_name', name=str(i),
                                 review_ids={f'a:{i+1}': 'x', f'b:{i+1}': 'y'}))
        findings.append(findings[-1])
        trials = study.schedule(findings, random.Random(1))
        self.assertEqual(trials, study.schedule(findings, random.Random(1)))
        self.assertEqual(len(trials), 7)
        self.assertEqual(len({f['name'] for _, f, _ in trials}), 7)
        for kind in ('dead_path', 'stale_name', None):
            arms = [a for a, f, _ in trials if not kind or f['kind'] == kind]
            self.assertLessEqual(abs(arms.count('inline') - arms.count('on_demand')), 1)
        self.assertIsNone(study.summarize([])['median_seconds'])

    def test_revealed_line_is_never_reused_across_targets(self):
        first = dict(kind='dead_path', ref='one', review_ids={'a:1': 'x'})
        second = dict(kind='dead_path', ref='two', review_ids={'a:1': 'y'})
        result = dict(name_check=dict(status='partial'), findings=[first, second])
        report, trials = study.plan(result, 42)
        self.assertFalse(report['comparable'])
        self.assertEqual(len(trials), 1)
        self.assertEqual(report['occurrences'], 2)
        second['review_ids']['a:2'] = 'z'
        report, trials = study.plan(result, 42)
        self.assertTrue(report['comparable'])
        self.assertEqual({place for _, _, place in trials}, {'a:1', 'a:2'})

    def test_plan_is_noninteractive_and_hides_source(self):
        result = dict(name_check=dict(status='complete'), findings=[
            dict(kind='dead_path', ref='SECRET', review_ids={'private:1': 'key'})])
        with patch.object(study.sys, 'argv', ['study', '.', '--plan']), \
                patch.object(study.audit, 'run', return_value=result), \
                patch('builtins.input', side_effect=AssertionError), \
                redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
            study.main()
        self.assertEqual(err.getvalue(), '')
        self.assertNotIn('SECRET', out.getvalue())
        self.assertNotIn('private', out.getvalue())
        self.assertFalse(json.loads(out.getvalue())['comparable'])

    def test_local_session_only_outputs_aggregates_and_never_saves(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp).resolve()
            subprocess.run(['git', 'init', '-q', str(repo)], check=True)
            src = repo / 'AGENTS.md'
            text = '- PRIVATE [設計](docs/design.md)\n- PRIVATE [案](docs/plan.md)\n'
            src.write_text(text)
            for choice in (['m', 'k', 'n'], ['p', 'l', '', '?']):
                out, terminal = io.StringIO(), io.StringIO()
                terminal.isatty = lambda: True
                answers = iter([''] + choice * 2)
                with redirect_stdout(out), redirect_stderr(terminal), \
                        patch.object(study.sys, 'argv', ['study', str(repo)]), \
                        patch.object(study.sys.stdin, 'isatty', return_value=True), \
                        patch('builtins.input', side_effect=answers), \
                        patch.object(study, 'time') as clock, \
                        patch.object(study.audit_reviews, '_path', return_value=repo / 'decisions.json'):
                    clock.monotonic.side_effect = [1, 3, 6, 11]
                    study.main()
                arms = json.loads(out.getvalue())['arms']
                self.assertEqual(terminal.getvalue().count('PRIVATE'), 2)
                for private in ('PRIVATE', 'AGENTS.md', 'docs/', str(repo)):
                    self.assertNotIn(private, out.getvalue())
                self.assertFalse((repo / 'decisions.json').exists())
                self.assertEqual(src.read_text(), text)
                self.assertEqual(sorted(a['median_seconds'] for a in arms.values()), [2, 5])
                self.assertEqual(arms['inline']['preview'], 1)
                self.assertEqual(arms['on_demand']['preview'], int(choice[0] == 'p'))
                for arm in arms.values():
                    self.assertEqual(arm['n'], 1)
                    self.assertEqual(arm['mute_reversed'], int(choice[0] == 'm'))
                    self.assertEqual(arm['unnecessary'], int(choice[0] == 'm'))
                    self.assertEqual(arm['unknown'], int(choice[0] == 'p'))

    def test_published_capacity_matches_pins_and_counts(self):
        from review_continuity import ROOT, sources
        rows = json.loads((ROOT / 'docs/review-capacity-evidence.json').read_text())
        self.assertEqual([r['repo'] for r in rows], [repo.name for repo, _, checkout in sources() if checkout])
        self.assertEqual(len(rows), 22)
        for row in rows:
            counts = row['arms']
            self.assertEqual(set(counts), set(study.ARMS))
            self.assertEqual(row['comparable'], min(counts.values()) > 0)
            self.assertLessEqual(abs(counts['inline'] - counts['on_demand']), 1)
            self.assertLessEqual(sum(counts.values()), row['occurrences'])
        self.assertEqual(sum(r['occurrences'] for r in rows), 28)
        self.assertEqual(sum(sum(r['arms'].values()) for r in rows), 21)
        self.assertEqual(sum(r['comparable'] for r in rows), 5)
        self.assertEqual(sum(min(r['arms'].values()) >= 2 for r in rows), 2)
        self.assertEqual(sum(r['name_check'] != 'complete' for r in rows), 1)
