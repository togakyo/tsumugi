"""preflight-01 runner on a synthetic repository, and its published counts. Offline."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'evals/preflight'))
import history as study  # noqa: E402
import history02 as second  # noqa: E402
from tsumugi import preflight  # noqa: E402


class PreflightHistoryTest(unittest.TestCase):
    def test_scan_reads_the_parents_rules_and_finds_references(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)

            def commit(message, **files):
                for name, text in files.items():
                    (repo / f'{name}.md').write_text(text)
                for args in (['add', '-A'], ['-c', 'user.name=t', '-c', 'user.email=t@example.com', 'commit', '-qm', message]):
                    subprocess.run(['git', *args], cwd=repo, check=True, capture_output=True)
            subprocess.run(['git', 'init', '-q'], cwd=repo, check=True)
            commit('Start', AGENTS='- Always use oldFactory()\n- Always use otherThing()\n')
            commit('Remove oldFactory (#12)', AGENTS='- Always use newFactory()\n- Always use otherThing()\n')
            commit('Remove oldFactory leftovers', notes='x\n')  # the rule is already gone
            counts, rows, refs = study.scan(repo, preflight)
        self.assertEqual((counts['commits'], counts['new_subjects']), (3, 2))
        self.assertEqual([(r['path'], r['line'], r['task'], r['by']) for r in rows],
                         [('AGENTS.md', 1, 'Remove oldFactory', ['old', 'new'])])
        self.assertEqual([(r['line'], r['names'], r['by']) for r in refs], [(1, ['oldFactory'], ['old', 'new'])])

    def test_every_warning_needs_a_label(self):
        rows = [dict(repo='r', sha='s', by=['new'])]
        with self.assertRaises(ValueError):
            study.summarize(rows, [dict(id=0, label='')], [])
        self.assertEqual(study.summarize(rows, [dict(id=0, label='false')], [])['new'],
                         {'false': 1, 'warnings': 1, 'commits': 1, 'references_found': 0})

    def test_published_counts(self):
        data = json.loads((ROOT / 'docs/preflight-01-evidence.json').read_text())
        self.assertEqual(data['plan_sha256'], study.digest(study.PLAN))
        for arm in ('old', 'new'):
            mine = [w for w in data['warnings'] if arm in w['by']]
            self.assertEqual(len(mine), data['summary'][arm]['warnings'])
            for label, count in Counter(w['label'] for w in mine).items():
                self.assertEqual(data['summary'][arm][label], count)
        self.assertFalse(any({'rule', 'task'} & set(w) for w in data['warnings'] + data['references']))
        # The detector may change; the published run needs the runner that froze it.
        runner = 'evals/preflight/history.py'
        self.assertEqual(json.loads(study.PLAN.read_text())['sha256'][runner], study.digest(ROOT / runner))


class SecondStudyTest(unittest.TestCase):
    def test_a_bare_fetch_keeps_the_pinned_commit_and_runs_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            origin = Path(tmp) / 'o/r'
            origin.mkdir(parents=True)
            git = lambda *a: subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@example.com', *a], cwd=origin,
                                            check=True, capture_output=True, text=True).stdout.strip()
            git('init', '-q')
            (origin / 'AGENTS.md').write_text('- Always use oldFactory()\n')
            git('add', '-A')
            git('commit', '-qm', 'Start')
            git('commit', '-qm', 'Drop oldFactory', '--allow-empty')
            sha = git('rev-parse', 'HEAD')
            repos = Path(tmp) / 'repos'
            self.assertTrue(second.fetch(dict(repo='o/r', sha=sha), repos, f'file://{tmp}/'))
            self.assertFalse(second.fetch(dict(repo='o/gone', sha=sha), repos, f'file://{tmp}/'))
            self.assertEqual([p.name for p in repos.iterdir()], ['o__r'])
            # The frozen runner works inside the clone; name the bare repository for safe.bareRepository=explicit.
            with mock.patch.dict(os.environ, GIT_DIR=str(repos / 'o__r')):
                _, rows, _ = study.scan(repos / 'o__r', preflight)
            self.assertEqual([(r['sha'], r['line']) for r in rows], [(sha, 1)])

    def test_cap_and_decision(self):
        rows = [dict(repo='r', sha=str(i), by=['new']) for i in range(12)]
        self.assertEqual(len(second.pick(rows)), second.COMMITS_PER_REPO)
        self.assertEqual(second.pick(rows), second.pick(rows))
        for good, choice in ((6, 'keep'), (3, 'show as something to check'), (1, 'narrow to exact code names')):
            sheet = [dict(label='correct' if i < good else 'false') for i in range(12)]
            self.assertEqual(second.verdict(rows, sheet)['decision'], choice)
        self.assertEqual(second.verdict(rows[:9], [dict(label='correct')] * 9)['decision'], 'not measurable')

    def test_published_result(self):
        data = json.loads((ROOT / 'docs/preflight-02-evidence.json').read_text())
        self.assertEqual(data['plan_sha256'], study.digest(second.PLAN))
        for arm in ('old', 'new'):
            self.assertEqual(data['summary']['commits'][arm], second.verdict(data['warnings'], data['warnings'], arm))
        self.assertFalse(any({'rule', 'task'} & set(w) for w in data['warnings'] + data['references']))

    def test_the_sample_is_new(self):
        import sample04
        repos = [r['repo'].lower() for r in json.loads(second.SAMPLE.read_text())['repos']]
        earlier = {r['repo'].lower() for r in json.loads(sample04.OUT.read_text())['repos']} | sample04.used()
        self.assertEqual((len(repos), len(set(repos)), set(repos) & earlier), (second.SIZE, second.SIZE, set()))


if __name__ == '__main__':
    unittest.main()
