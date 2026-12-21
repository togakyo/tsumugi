import io
import json
import time
from contextlib import redirect_stdout
from unittest.mock import patch

from helpers import TsumugiTestCase
from tsumugi import paths
from tsumugi.actions import perform
from tsumugi.cli import main
from tsumugi.pipeline import analyze, save_proposals
from tsumugi.proposals import Proposal
from tsumugi.recurrence import KEY, measure
from tsumugi.service import ReadService
from tsumugi.store import Store

DAY = 86400
RULE = 'printfじゃなくてログはLOG_INFOマクロを使って。'
SIGNALS = [
    dict(id='s-0000aaaa', kind='correction', title=RULE, summary='', count=3, sessions=[], evidence=[],
         data=dict(rule=RULE, variants=[RULE, 'ログ出力はprintfじゃなくてLOG_INFOマクロでお願いします'], covered_by='')),
    dict(id='s-0000bbbb', kind='tool_failure', title='make test', summary='', count=3, sessions=[], evidence=[],
         data=dict(tool='Bash', command_head='make test', error_sample='', recovered_with='', recovered_count=0)),
    dict(id='s-0000cccc', kind='routine_followup', title='', summary='', count=12, sessions=[], evidence=[],
         data={'continue': 12, 'verify': 0, 'vcs': 0, 'prompts': 16, 'examples': ['続けて']}),
]


class RecurrenceTest(TsumugiTestCase):
    def setUp(self):
        super().setUp()
        self.register()
        self.service = ReadService(self.repo)
        self.store = Store()
        self.addCleanup(self.store.close)
        self.log_rule = Proposal('instruction', 'Use LOG_INFO', 'log-info', '- LOG_INFO を使う', evidence=['s-0000aaaa'])
        self.ctest = Proposal('instruction', 'Use ctest', 'use-ctest', '- ctest を使う', evidence=['s-0000bbbb'])
        self.design = Proposal('instruction', 'Initial design', 'design', '- 設計に従う')
        self.keep_going = Proposal('instruction', 'Keep going', 'keep-going', '- 確認せずに進める', evidence=['s-0000cccc'])
        self.write_signals(SIGNALS)
        save_proposals(self.repo, [self.log_rule, self.ctest, self.design, self.keep_going], 'heuristic')
        self.now = time.time()
        self.pivot = self.now - 10 * DAY

    def write_signals(self, signals):
        (paths.repo_work_dir(self.repo) / 'signals.json').write_text(json.dumps({'signals': signals}))

    def deploy(self, proposal, age=10 * DAY):
        rev = self.service.show(proposal.id)['revision']
        perform(self.service, 'accept', proposal.id, rev)
        op = perform(self.service, 'apply', proposal.id, rev)['deployment']
        self.store.conn.execute('UPDATE deployments SET ts=? WHERE id=?', (self.now - age, op))
        self.store.conn.commit()
        return op

    def prompts(self, offset, sessions, texts):
        rows = []
        for n in range(sessions):
            for k, text in enumerate(texts(n)):
                rows.append(dict(repo=str(self.repo), session_id=f's{offset}-{n}', ts=self.pivot + offset + n * 600 + k,
                                 event='prompt', text=text, source='hook'))
        self.store.insert_events(rows)

    def runs(self, offset, sessions, failed):
        rows = []
        for n in range(sessions):
            kind = 'tool_fail' if n < failed else 'tool_post'
            rows.append(dict(repo=str(self.repo), session_id=f'r{offset}-{n}', ts=self.pivot + offset + n * 600,
                             event=kind, tool_name='Bash', tool_input='{"command":"make test"}',
                             tool_result='make: *** No rule to make target' if n < failed else 'ok', source='hook'))
        self.store.insert_events(rows)

    def measure(self):
        from tsumugi.config import load_config
        return measure(self.store, self.repo, load_config(self.repo), self.now)

    def test_correction_drops_after_deployment(self):
        self.deploy(self.log_rule)
        self.prompts(-5 * DAY, 4, lambda n: [RULE if n < 3 else 'READMEを更新して', 'テストを追加して'])
        self.prompts(+2 * DAY, 4, lambda n: ['READMEを更新して', 'テストを追加して'])
        item = {r['proposal']: r for r in self.measure()}[self.log_rule.id]
        self.assertEqual(item['signal'], 'correction')
        self.assertEqual(item['verdict'], 'improving')
        self.assertEqual((item['before']['count'], item['before']['base'], item['after']['count']), (3, 8, 0))
        self.assertEqual(item['seconds'], 10 * DAY)
        with patch('tsumugi.recurrence.time.time', return_value=self.now), redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(['effects', '--repo', str(self.repo)]), 0)
        self.assertIn('✓ 改善傾向 · Use LOG_INFO', out.getvalue())
        self.assertIn('同じ指摘 3/8 プロンプト → 0/8 プロンプト（前後各 10 日・セッション 4 → 4）', out.getvalue())
        with patch('tsumugi.recurrence.time.time', return_value=self.now), redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(['effects', '--lang', 'en', '--json', '--repo', str(self.repo)]), 0)
        data = json.loads(out.getvalue())
        self.assertEqual(data['proposals'][0]['verdict'], 'improving')
        self.assertIn('before', data)  # the project-wide comparison is kept alongside

    def test_no_clear_improvement_and_insufficient_data(self):
        self.deploy(self.log_rule)
        self.prompts(-5 * DAY, 4, lambda n: [RULE if n < 2 else 'READMEを更新して'])
        self.prompts(+2 * DAY, 4, lambda n: [RULE if n < 2 else 'READMEを更新して'])
        item = self.measure()[0]
        self.assertEqual(item['verdict'], 'not_improving')
        with patch('tsumugi.recurrence.time.time', return_value=self.now), redirect_stdout(io.StringIO()) as out:
            main(['effects', '--repo', str(self.repo)])
        self.assertIn('指示の内容や適用範囲の見直しを検討してください。', out.getvalue())
        self.store.conn.execute('DELETE FROM events WHERE ts >= ?', (self.pivot + 2 * DAY + 1200,))
        self.store.conn.commit()
        self.assertEqual(self.measure()[0]['verdict'], 'insufficient')  # two sessions after

    def test_failure_rate_of_the_same_command(self):
        self.deploy(self.ctest)
        self.runs(-5 * DAY, 4, failed=3)
        self.runs(+2 * DAY, 4, failed=0)
        item = self.measure()[0]
        self.assertEqual((item['signal'], item['before']['unit']), ('tool_failure', 'runs'))
        self.assertEqual((item['before']['count'], item['before']['base'], item['after']['count'], item['after']['base']),
                         (3, 4, 0, 4))
        self.assertEqual(item['verdict'], 'improving')

    def test_basis_keeps_no_text_and_is_filled_for_older_deployments(self):
        op = self.deploy(self.log_rule)
        stored = self.store.get_meta(KEY + op)
        self.assertTrue(stored)
        for text in ('printf', 'LOG_INFO', 'ログ', 'make test'):
            self.assertNotIn(text, stored)
        self.store.delete_meta([KEY + op])  # as if deployed by an older version
        self.assertEqual(self.measure()[0]['verdict'], 'unmeasured')
        analyze(self.repo, self.store)
        self.assertTrue(self.store.get_meta(KEY + op))

    def test_signal_less_proposal_is_listed_as_not_measured(self):
        self.deploy(self.design)
        item = self.measure()[0]
        self.assertEqual((item['verdict'], item['title']), ('unmeasured', 'Initial design'))
        self.assertNotIn('before', item)

    def test_old_and_undone_deployments_are_skipped(self):
        self.deploy(self.log_rule, age=120 * DAY)
        self.assertEqual(self.measure(), [])
        op = self.deploy(self.ctest)
        perform(self.service, 'undo', op, '')
        self.assertEqual(self.measure(), [])

    def test_approvals_are_measured_and_do_not_dilute_other_rates(self):
        self.deploy(self.keep_going)
        self.prompts(-5 * DAY, 4, lambda n: ['READMEを更新して', '続けて', '進めてください', 'OK'])
        self.prompts(+2 * DAY, 4, lambda n: ['READMEを更新して', 'テストを追加して'])
        item = self.measure()[0]
        self.assertEqual((item['signal'], item['verdict']), ('routine_followup', 'improving'))
        self.assertEqual((item['before']['count'], item['before']['base'], item['after']['count']), (12, 16, 0))
        self.deploy(self.log_rule)
        self.store.conn.execute('DELETE FROM events')
        self.store.conn.commit()
        # The same corrections, but the user only nudges the agent afterwards: still 3 of 4 real prompts.
        self.prompts(-5 * DAY, 4, lambda n: [RULE if n < 3 else 'READMEを更新して'])
        self.prompts(+2 * DAY, 4, lambda n: [RULE if n < 3 else 'READMEを更新して', '続けて', '続けて', 'OK'])
        rule = {r['proposal']: r for r in self.measure()}[self.log_rule.id]
        self.assertEqual((rule['before']['base'], rule['after']['base'], rule['after']['count']), (4, 4, 3))
        self.assertEqual(rule['verdict'], 'not_improving')
