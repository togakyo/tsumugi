"""Offline checks for stale-01: the frozen plan, and run and report against a local repository, without network."""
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
import stale01

CODE = 'def start_engine():\n    pass\n\n\ndef old_helper():\n    pass\n\n\ndef legacy_example():\n    pass\n'
RULES = ('# Rules\n\n- Always call `start_engine` before tests\n- Use old_helper for setup\n\n'
         '| Example | Use |\n| `legacy_example` | setup |\n')


def git(repo, *args):
    return subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', *args], cwd=repo,
                          check=True, capture_output=True, text=True).stdout.strip()


def upstream(root):
    """demo/engine: a helper and an example leave the code, maintainers fix the rules, then start_engine leaves
    the code while the rules keep it."""
    repo = root / 'demo' / 'engine'
    repo.mkdir(parents=True)
    git(repo, 'init', '-q', '-b', 'main')
    steps = [(CODE, RULES, 'add'),
             ('def start_engine():\n    pass\n', RULES, 'drop helpers'),
             ('def start_engine():\n    pass\n', '# Rules\n\n- Always call `start_engine` before tests\n', 'fix rules'),
             ('', '# Rules\n\n- Always call `start_engine` before tests\n', 'drop start_engine')]
    shas = []
    for code, rules, message in steps:
        (repo / 'engine.py').write_text(code)
        (repo / 'AGENTS.md').write_text(rules)
        git(repo, 'add', '-A')
        git(repo, 'commit', '-qm', message)
        shas.append(git(repo, 'rev-parse', 'HEAD'))
    return shas


class PlanTest(unittest.TestCase):
    def test_fixture_is_current(self):
        fixture = stale01.frozen(detector=False)  # the detector may change later; run and report check it
        sample = fixture['sample']
        self.assertEqual((sample['sample_size'], sample['reserves']), (20, 10))
        self.assertEqual(len(sample['repos']), sample['counts']['chosen'])  # 17: fewer qualified than planned
        self.assertEqual(len({r['repo'] for r in sample['repos']}), len(sample['repos']))
        for r in sample['repos']:
            self.assertRegex(r['sha'], r'^[0-9a-f]{40}$')
            self.assertTrue(r['rule_since'] <= '2026-06-26')  # rules at least 180 days old at selection
        self.assertEqual(set(fixture['labels']), {'findings', 'candidates'})
        self.assertEqual(sorted(fixture['detector_sha256']), sorted(stale01.DETECTOR))

    def test_published_stale01(self):
        import evidence
        q1, q2, q3 = evidence.published_stale()
        self.assertEqual((q1['labels']['stale'], q1['labels']['not_code'], q1['labelled'], q1['precision']), (9, 2, 11, 0.818))
        self.assertEqual((q2['confirmed'], q2['flagged'], q2['missed']['not_rule_line'], q2['missed']['presence']), (11, 5, 5, 1))
        self.assertEqual(q3['over_30_seconds'], 4)

    def test_a_changed_detector_stops_a_run(self):
        fixture = json.loads(stale01.FIXTURE.read_text())
        fixture['detector_sha256'] = dict.fromkeys(fixture['detector_sha256'], '0' * 64)
        with patch.object(stale01, 'FIXTURE') as path:
            path.read_text.return_value = json.dumps(fixture)
            with self.assertRaisesRegex(ValueError, 'commit that froze it'):
                stale01.frozen()
            stale01.frozen(detector=False)


class OfflineRunTest(unittest.TestCase):
    def test_run_and_report_on_a_local_repository(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            shas = upstream(tmp / 'upstream')
            fixture = dict(run='stale-test', sample_sha256='s', detector_sha256={}, runner_sha256='r', sample=dict(
                sample_size=1, repos=[dict(repo='demo/missing', branch='main', sha='0' * 40),
                                      dict(repo='demo/engine', branch='main', sha=shas[-1])]))
            with patch.object(stale01, 'frozen', return_value=fixture), redirect_stdout(io.StringIO()):
                stale01.run('t1', origin=str(tmp / 'upstream' / '{repo}'), results=tmp / 'results')
                folder = tmp / 'results' / 't1'
                repos = json.loads((folder / 'repos.json').read_text())
                self.assertEqual(repos['unavailable'], ['demo/missing'])
                self.assertEqual([(r['repo'], r['head_findings'], r['fixes_with_candidates']) for r in repos['repos']],
                                 [('demo/engine', 1, 1)])
                findings = json.loads((folder / 'findings.json').read_text())
                self.assertEqual(sorted((f['name'], f['at']) for f in findings),
                                 [('old_helper', shas[1]), ('start_engine', shas[3])])
                cands = json.loads((folder / 'candidates.json').read_text())
                self.assertEqual([(c['word'], c['fix'], c['flagged'], c['reason']) for c in cands],
                                 [('legacy_example', shas[2], False, 'not_rule_line'), ('old_helper', shas[2], True, None)])
                labels = json.loads((folder / 'labels.json').read_text())
                with self.assertRaises(ValueError):
                    stale01.report('t1', results=tmp / 'results')  # unlabelled
                for kind, label in (('findings', 'stale'), ('candidates', 'confirmed')):
                    for value in labels[kind].values():
                        value.update(label=label, note='checked')
                (folder / 'labels.json').write_text(json.dumps(labels))
                evidence = stale01.report('t1', results=tmp / 'results')
            s = evidence['summary']
            self.assertEqual((s['q1']['findings'], s['q1']['precision']), (2, 1.0))
            self.assertEqual((s['q2']['confirmed'], s['q2']['flagged'], s['q2']['missed']['not_rule_line']), (2, 1, 1))
            self.assertNotIn('text', json.dumps(evidence['candidates']))
            self.assertNotIn('| setup |', json.dumps(evidence))

    def test_code_words_leave_out_documentation_and_binary_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            git(repo, 'init', '-q', '-b', 'main')
            (repo / 'docs').mkdir()
            (repo / 'docs/guide.md').write_text('only_in_docs\n')
            (repo / 'logo.bin').write_bytes(b'only_in_binary\0' + b'x' * 100)
            (repo / 'long.json').write_text('{"a": "start_engine-value"}' * 5000 + '\n')
            git(repo, 'add', '-A')
            git(repo, 'commit', '-qm', 'files')
            stale01._VOCAB.clear()
            words = ['only_in_docs', 'only_in_binary', 'start_engine', 'missing_word']
            self.assertEqual(stale01.present(repo, 'HEAD', words), {'start_engine'})

    def test_a_run_needs_a_new_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / 'old').mkdir()
            fixture = dict(sample=dict(sample_size=0, repos=[]))
            with patch.object(stale01, 'frozen', return_value=fixture), self.assertRaises(FileExistsError):
                stale01.run('old', results=Path(tmp))


if __name__ == '__main__':
    unittest.main()
