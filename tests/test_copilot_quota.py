import io
import json
from contextlib import redirect_stderr, redirect_stdout
from subprocess import CompletedProcess
from unittest.mock import patch

from helpers import TsumugiTestCase
from tsumugi.cli import main
from tsumugi.distill import distill, quota_warning
from tsumugi.engines import CopilotCliEngine
from tsumugi.language import generation_summary
from tsumugi.pipeline import analyze, carried_over, propose, save_proposals
from tsumugi.proposals import Proposal
from tsumugi.signals import Signal
from tsumugi.store import Store


class CopilotQuotaTest(TsumugiTestCase):
    def setUp(self):
        super().setUp()
        self.store = Store()
        self.addCleanup(self.store.close)
        self.analysis = analyze(self.repo, self.store)
        self.analysis.signals = [
            Signal(f's-{n:08x}', 'correction', title, 'Repeated', 3, [], [])
            for n, title in enumerate(['Run tests', 'Build docs', 'Check formatting'])
        ]
        self.engine = CopilotCliEngine({'allow_external': True})
        self.quota = CompletedProcess([], 1, '', 'You have exceeded your monthly quota (Request ID: private)')
        self.success = CompletedProcess([], 0, json.dumps(dict(kind='instruction', title='Run tests',
                                                               content='- Run tests')), '')

    def test_quota_stops_only_this_cycle(self):
        with patch('tsumugi.engines.shutil.which', return_value='copilot'), \
             patch('tsumugi.engines.subprocess.run', side_effect=[self.quota, self.success]) as run:
            _, log = distill(self.analysis.signals, self.analysis.cfg, None, self.engine)
            self.assertEqual(run.call_count, 1)
            self.assertNotIn('private', str(log))
            self.assertIn('3 件', quota_warning(log))
            self.assertIn('3 signal', quota_warning(log, {'general': {'language': 'en'}}))
            proposals, new_log = distill(self.analysis.signals[:1], self.analysis.cfg, None, self.engine)
            self.assertFalse(quota_warning(new_log))
            self.assertEqual(proposals[0].engine, 'copilot-cli')

    def test_mixed_generation_and_transient_failure(self):
        failure = CompletedProcess([], 1, '', 'Temporary error')
        with patch('tsumugi.pipeline.make_engine', return_value=(self.engine, 'copilot-cli')), \
             patch('tsumugi.engines.shutil.which', return_value='copilot'), \
             patch('tsumugi.engines.subprocess.run', side_effect=[self.success, failure, self.quota]) as run:
            proposals, log, label = propose(self.analysis, self.store)
        self.assertEqual(run.call_count, 3)
        self.assertEqual(label, 'copilot-cli + heuristic')
        self.assertEqual([p.engine for p in proposals], ['copilot-cli', 'heuristic', 'heuristic'])
        self.assertIn('1 件', quota_warning(log))

    def test_generation_summary_is_saved_and_shown(self):
        failure = CompletedProcess([], 1, '', 'Temporary error')
        self.register()
        with patch('tsumugi.pipeline.make_engine', return_value=(self.engine, 'copilot-cli')), \
             patch('tsumugi.engines.shutil.which', return_value='copilot'), \
             patch('tsumugi.engines.subprocess.run', side_effect=[self.success, failure, self.quota]):
            propose(self.analysis, self.store)
        saved = self.store.last_generation(str(self.repo))
        self.assertEqual({k: saved[k] for k in ('copilot', 'openai', 'heuristic', 'quota', 'errors')},
                         dict(copilot=1, openai=0, heuristic=2, quota=1, errors=1))
        for lang, expected in [('ja', ['Copilot CLI 1 件', '規則ベース 2 件', '月間利用枠超過でシグナル 1 件']),
                               ('en', ['Copilot CLI 1', 'Rules 2', 'quota exceeded, rules used for 1 signal'])]:
            with patch('tsumugi.cli.ingest_all'), redirect_stdout(io.StringIO()) as out:
                self.assertEqual(main(['status', '--lang', lang, '--repo', str(self.repo)]), 0)
            with redirect_stdout(io.StringIO()) as handoff:
                self.assertEqual(main(['handoff', '--lang', lang, '--repo', str(self.repo), '--stdout']), 0)
            for text in (out.getvalue(), handoff.getvalue()):
                for item in expected:
                    self.assertIn(item, text)
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(['status', '--all-projects', '--json']), 0)
        self.assertEqual(json.loads(out.getvalue())['projects'][0]['last_generation']['quota'], 1)

    def test_generation_record_keeps_last_cycle_that_ran(self):
        repo = str(self.repo)
        self.store.record_generation(repo, [])
        self.assertIsNone(self.store.last_generation(repo))
        self.store.record_generation(repo, [dict(signal='s-1', engine='openai:qwen', proposal='p-1'),
                                            dict(signal='s-2', engine='heuristic', skipped='duplicate')])
        self.store.record_generation(repo, [])  # every signal suppressed: nothing was sent
        saved = self.store.last_generation(repo)
        self.assertEqual((saved['openai'], saved['heuristic']), (1, 0))
        self.assertIn('OpenAI-compatible 1', generation_summary(saved, {'general': {'language': 'en'}}))
        self.assertIn('新規提案なし', generation_summary(dict(saved, openai=0)))
        self.store.set_meta('generation:' + repo, 'broken')
        self.assertIsNone(self.store.last_generation(repo))

    def test_summary_never_replaces_carried_proposal_source(self):
        saved = [Proposal('instruction', name, name, '- Test', engine=name)
                 for name in ('heuristic', 'vscode')]
        for summary in ('none', 'copilot-cli + heuristic'):
            save_proposals(self.repo, saved, summary)
            kept = carried_over(self.analysis, self.store, [])
            self.assertEqual([p.engine for p in kept], ['heuristic', 'vscode'])

    def test_cli_reports_real_source_once(self):
        for lang, message in [('ja', '月間利用枠'), ('en', 'monthly quota')]:
            with patch('tsumugi.cli.analyze', return_value=self.analysis), \
                 patch('tsumugi.pipeline.make_engine', return_value=(self.engine, 'copilot-cli')), \
                 patch('tsumugi.engines.shutil.which', return_value='copilot'), \
                 patch('tsumugi.engines.subprocess.run', return_value=self.quota), \
                 redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
                self.assertEqual(main(['distill', '--lang', lang, '--repo', str(self.repo)]), 0)
            self.assertEqual((out.getvalue()+err.getvalue()).count(message), 1)
            payload = json.loads((self.repo/'.tsumugi/proposals.json').read_text())
            self.assertEqual(payload['engine'], 'heuristic')
            self.assertEqual(len(payload['proposals']), 3)
