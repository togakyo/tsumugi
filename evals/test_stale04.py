"""Offline checks for stale-04: sampling, blind labels, the stop rule, both detectors, decoys and the summary."""
import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent / 'stale'))
import sample04
import stale04

RULES = ('# Rules\n\n- Always call `start_engine` before tests\n- Keep the fob in mind\n\n'
         '```py\nsave_state()\n```\n\n```\nsrc/\n  store/   # Files\n```\n')
CODE = 'def start_engine():\n    pass  # fob\n\n\ndef save_state():\n    pass\n'
LATE = '- The gate calls `start_engine` first\n'  # written after the removal, so it is not a candidate
HAVE = all(subprocess.run(['git', 'cat-file', '-e', f'{r}^{{commit}}'], cwd=stale04.ROOT, capture_output=True).returncode == 0
           for r in stale04.DETECTORS.values())


def git(repo, *args):
    return subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', *args], cwd=repo,
                          check=True, capture_output=True, text=True).stdout.strip()


def upstream(repo):
    (repo / 'src/store').mkdir(parents=True)
    git(repo, 'init', '-q', '-b', 'main')
    (repo / 'AGENTS.md').write_text(RULES)
    (repo / 'src/engine.py').write_text(CODE)
    (repo / 'src/store/disk.py').write_text('x = 1\n')
    git(repo, 'add', '-A')
    git(repo, 'commit', '-qm', 'rules and code')
    (repo / 'src/engine.py').write_text('def stop_engine():\n    pass\n')
    (repo / 'src/store/disk.py').unlink()
    git(repo, 'commit', '-qam', 'drop')
    drop = git(repo, 'rev-parse', 'HEAD')
    (repo / 'CLAUDE.md').write_text(LATE)
    git(repo, 'add', '-A')
    git(repo, 'commit', '-qm', 'late rule')
    return git(repo, 'rev-parse', 'HEAD'), drop


def fill(path, choose):
    labels = json.loads(path.read_text())
    for key, value in labels.items():
        value.update(label=choose(key), note='checked')
    path.write_text(json.dumps(labels))


class SampleTest(unittest.TestCase):
    def meta(self, name, **changes):
        return dict(dict(nameWithOwner=name, isFork=False, isArchived=False, isTemplate=False, isPrivate=False,
                         diskUsage=90_000, stargazerCount=20, pushedAt='2026-12-20T00:00:00Z', licenseInfo=dict(spdxId='MIT'),
                         defaultBranchRef=dict(name='main', target=dict(oid='a' * 40, history=dict(totalCount=200))),
                         agents=dict(id='x'), claude=None), **changes)

    def test_criteria_owner_cap_and_rule_age(self):
        names = ['a/1', 'a/2', 'a/3', 'b/new', 'c/few']
        meta = {n: self.meta(n) for n in names}
        meta['c/few']['stargazerCount'] = 19
        age = lambda repo, branch, path: '2026-12-01' if repo == 'b/new' else '2026-06-01'
        chosen, counts = sample04.choose(meta, datetime(2026, 12, 24, tzinfo=timezone.utc), age)
        self.assertEqual({r['repo'].split('/')[0] for r in chosen}, {'a'})
        self.assertEqual((len(chosen), counts['owner_cap'], counts['rule_too_new'], counts['passed_metadata']), (2, 1, 1, 4))

    def test_earlier_repositories_are_excluded(self):
        self.assertEqual(len(sample04.used()), 23)
        self.assertLessEqual({'cli/cli', 'symfony/ai', 'androidx/androidx'}, sample04.used())

    def test_an_interrupted_search_resumes_from_saved_pages(self):
        page = json.dumps(dict(items=[dict(path='AGENTS.md', repository=dict(full_name='a/1')),
                                      dict(path='docs/AGENTS.md', repository=dict(full_name='a/2'))]))
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(sample04.base, 'gh', return_value=page) as gh:
                self.assertEqual(sample04.search(Path(tmp), pause=0), (['a/1'], 16))
                self.assertEqual(gh.call_count, 16)
                sample04.search(Path(tmp), pause=0)
                self.assertEqual(gh.call_count, 16)

    def test_metadata_retries_failures_and_accounts_for_every_repository(self):
        now, calls = datetime(2026, 12, 24, tzinfo=timezone.utc), []

        def asker(batch, fields):
            calls.append(list(batch))
            if len(batch) > 1 and 'a/slow' in batch:
                return {}, batch
            return {r: None if r == 'a/gone' else dict(self.meta(r), stargazerCount=1 if r == 'a/few' else 50)
                    for r in batch}, []
        repos = ['a/slow', 'a/gone', 'a/few', 'a/ok']
        with tempfile.TemporaryDirectory() as tmp:
            meta, counts = sample04.metadata(repos, now, Path(tmp), asker, 0)
            self.assertEqual(set(meta), {'a/slow', 'a/ok'})
            self.assertEqual((counts['asked'], counts['with_metadata'], counts['unanswered']), (4, 3, 0))
            before = len(calls)
            sample04.metadata(repos, now, Path(tmp), asker, 0)
            self.assertEqual(len(calls), before)
        with tempfile.TemporaryDirectory() as tmp, self.assertRaisesRegex(RuntimeError, 'no answer'):
            sample04.metadata(repos, now, Path(tmp), lambda batch, fields: ({}, batch), 0)

    def test_an_answer_separates_gone_from_failed_repositories(self):
        reply = dict(data=dict(r0=dict(x=1), r1=None, r2=None, r3=dict(x=None)),
                     errors=[dict(type='NOT_FOUND', path=['r1']), dict(message='timeout', path=['r2']),
                             dict(message='timeout', path=['r3', 'x'])])
        run = lambda *a, **k: sample04.subprocess.CompletedProcess(a, 1, json.dumps(reply), '')
        with patch.object(sample04.subprocess, 'run', run):
            self.assertEqual(sample04.ask(['a/0', 'a/1', 'a/2', 'a/3'], ''), ({'a/0': dict(x=1), 'a/1': None}, ['a/2', 'a/3']))

    def test_a_failed_history_request_stops_the_run(self):
        with patch.object(sample04.base, 'gh', side_effect=RuntimeError('502')), self.assertRaisesRegex(RuntimeError, 'history'):
            sample04.oldest('a/1', 'main', 'AGENTS.md', pause=0)
        with patch.object(sample04.base, 'gh', return_value='HTTP/2 200\r\n\r\n[]'):
            self.assertIsNone(sample04.oldest('a/1', 'main', 'AGENTS.md', pause=0))


class RunTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        origin = self.tmp / 'origin/demo/engine'
        origin.mkdir(parents=True)
        self.head, self.drop = upstream(origin)
        entry = lambda repo: dict(repo=repo, branch='main', sha=self.head)
        (self.tmp / 'sample.json').write_text(json.dumps(dict(repos=[entry('demo/gone'), entry('demo/engine')])))
        self.results = self.tmp / 'results'
        self.folder = self.results / 't'
        plan = dict(run='stale-04', labels=stale04.stale03.LABELS,
                    detectors={k: dict(revision=v) for k, v in stale04.DETECTORS.items()})
        for p in (patch.object(stale04, 'SAMPLE', self.tmp / 'sample.json'), patch.object(stale04, 'frozen', return_value=plan),
                  patch.object(stale04, 'PAUSE', 0),
                  redirect_stdout(io.StringIO())):
            p.__enter__()
            self.addCleanup(p.__exit__, None, None, None)

    def start(self):
        stale04.clone('t', self.results, str(self.tmp / 'origin/{repo}'))
        stale04.sheet('t', self.results)
        return json.loads((self.folder / 'blind/sheet-1.json').read_text())

    def label(self, stem, choose):
        for who in stale04.LABELLERS:
            fill(self.folder / f'blind/labels-{stem}-{who}.json', choose)

    def test_candidates_and_an_unavailable_repository(self):
        rows = self.start()
        self.assertEqual(json.loads((self.folder / 'state.json').read_text())['unavailable'], ['demo/gone'])
        self.assertEqual({(r['kind'], r['line'], r['name']) for r in rows if r['file'] == 'AGENTS.md'},
                         {('word', 3, 'start_engine'), ('word', 4, 'fob'), ('word', 7, 'save_state'), ('folder', 12, 'store/')})
        self.assertEqual([r for r in rows if r['file'] == 'CLAUDE.md'], [])
        self.assertIn('private/', (self.folder / 'blind/task-1-codex.md').read_text())

    def test_a_fetch_keeps_finished_clones_and_stops_on_a_network_fault(self):
        origin = str(self.tmp / 'origin/{repo}')
        entry = dict(repo='demo/engine', branch='main', sha=self.head)
        dest = self.tmp / 'demo__engine'
        self.assertTrue(stale04.fetched(entry, dest, origin))
        with patch.object(stale04.stale01, 'clone', side_effect=AssertionError('fetched again')):
            self.assertTrue(stale04.fetched(entry, dest, origin))
        timeout = stale04.subprocess.TimeoutExpired('git', 1)
        with patch.object(stale04.stale01, 'clone', side_effect=[timeout, None, dest]):
            self.assertTrue(stale04.fetched(dict(entry, sha='0' * 40), dest, origin))
        with patch.object(stale04, 'MAX_LOST', 0), self.assertRaisesRegex(ValueError, 'network'):
            stale04.clone('t', self.results, origin)
        self.assertFalse((self.folder / 'state.json').exists())

    def test_labels_must_be_complete_settled_and_unchanged(self):
        rows = self.start()
        with self.assertRaisesRegex(ValueError, 'and a note'):
            stale04.settle(self.folder, 1)
        self.label(1, lambda key: 'not_reference')
        fill(self.folder / 'blind/labels-1-codex.json', lambda key: 'uncertain' if key == rows[0]['id'] else 'not_reference')
        self.assertEqual(stale04.settle(self.folder, 1), 1)
        split = (self.folder / 'blind/settled-1.json').read_text()
        self.assertFalse(any(who in split for who in stale04.LABELLERS))
        with self.assertRaisesRegex(ValueError, 'settled'):
            stale04.seal('t', self.results)
        fill(self.folder / 'blind/settled-1.json', lambda key: 'not_reference')
        stale04.seal('t', self.results)
        fill(self.folder / 'blind/labels-1-claude.json', lambda key: 'stale')
        with self.assertRaises(ValueError):
            stale04.sealed(self.folder, 1)

    def test_the_stop_rule_uses_blind_labels(self):
        self.start()
        more = json.loads(stale04.SAMPLE.read_text())
        more['repos'].append(dict(repo='demo/next', branch='main', sha=self.head))
        stale04.SAMPLE.write_text(json.dumps(more))
        with self.assertRaisesRegex(ValueError, 'Seal the current batch'):
            stale04.clone('t', self.results, 'unused')
        self.label(1, lambda key: 'stale')
        stale04.settle(self.folder, 1)
        stale04.seal('t', self.results)
        self.assertEqual(stale04.progress(self.folder), dict(repos=1, changes=1, stop=False))  # one commit removed all
        with self.assertRaisesRegex(ValueError, 'stop rule is not met'):
            stale04.reveal('t', self.results)
        with patch.object(stale04, 'TARGET_CHANGES', 1), self.assertRaisesRegex(ValueError, 'reveal instead'):
            stale04.clone('t', self.results, 'unused')

    @unittest.skipUnless(HAVE, 'the detector revisions are not in this clone')
    def test_reveal_mixes_decoys_and_report_compares_both_detectors(self):
        rows = self.start()
        names = {r['id']: r['name'] for r in rows}
        self.label(1, lambda key: 'not_reference' if names[key] == 'fob' else 'stale')
        stale04.settle(self.folder, 1)
        stale04.seal('t', self.results)
        self.assertEqual(set(json.loads((self.folder / 'blind/seal-1.json').read_text())['removed_in'].values()), {self.drop})
        # The late rule is a second name here, so that its finding has no candidate.
        real = stale04.flagged
        with patch.object(stale04, 'flagged', side_effect=lambda new, old: real(new, old) + [
                dict(kind='word', name='start_engine', places=['CLAUDE.md:1'], removed_in=self.drop[:7], new=True, old=True)]):
            stale04.reveal('t', self.results)
        key = json.loads((self.folder / 'private/findings.json').read_text())['key']
        mixed = json.loads((self.folder / 'blind/sheet-mixed.json').read_text())
        self.assertEqual((len(mixed), sum(v is None for v in key.values())), (2, 1))
        self.assertEqual(len({frozenset(r) for r in mixed}), 1)  # nothing in the sheet tells a decoy apart
        self.label('mixed', lambda k: 'not_reference')
        stale04.settle(self.folder, 'mixed')
        s = stale04.report('t', self.results)['summary']
        self.assertEqual((s['q1']['precision']['right'], s['q1']['precision']['of']), (3, 4))
        self.assertEqual((s['q2']['recall']['right'], s['q2']['recall']['of'], s['q2']['by_change']['of']), (3, 3, 1))
        self.assertEqual(s['q3'], dict(added_right=2, added_wrong=0, lost_right=0, lost_wrong=0))
        self.assertEqual(s['verdict'], dict(precision='not measurable', code_blocks='not decided'))
        evidence = json.loads((self.folder / 'evidence.json').read_text())
        self.assertTrue(all('text' not in r and 'clone' not in r for r in evidence['candidates'] + evidence['mixed']))
        self.assertNotIn(str(self.tmp), json.dumps(evidence))


class SummaryTest(unittest.TestCase):
    def test_decision_boundaries(self):
        v = lambda right, of, added=(1, 0): stale04.verdict(stale04.rate(right, of), *added)
        self.assertEqual([v(8, 10)['precision'], v(79, 100)['precision'], v(6, 10)['precision'], v(5, 10)['precision'],
                          v(9, 9)['precision']], ['keep', 'repair', 'repair', 'demote', 'not measurable'])
        self.assertEqual([v(8, 10, a)['code_blocks'] for a in ((0, 0), (2, 1), (1, 1), (0, 1))],
                         ['keep', 'keep', 'remove', 'remove'])

    def test_interval_agreement_and_uncertain_findings(self):
        self.assertEqual(stale04.wilson(16, 20), [0.584, 0.919])
        self.assertEqual(stale04.agreement([('stale', 'stale'), ('stale', 'uncertain'), ('uncertain', 'uncertain'),
                                            ('uncertain', 'stale')])['kappa'], 0.0)
        labels = dict(a=dict(label='uncertain'), b=dict(label='stale'), c=dict(label='prohibited'))
        self.assertEqual([stale04.judge(dict(items=i), labels) for i in ('a', 'ab', 'ac')], [None, True, False])

    @unittest.skipUnless(stale04.PLAN.exists(), 'not frozen yet')
    def test_frozen_plan_is_current(self):
        self.assertEqual(stale04.frozen()['run'], 'stale-04')

    def test_the_plan_text_and_the_runner_agree(self):
        text = (stale04.HERE / 'stale-04-plan.md').read_text()
        for value in (*stale04.DETECTORS.values(), '最大100件', '25件ずつ', '精度80%以上', '60%未満', '10件未満', '20個'):
            self.assertIn(value, text)
        if stale04.PLAN.exists():
            stale04.frozen()


if __name__ == '__main__':
    unittest.main()
