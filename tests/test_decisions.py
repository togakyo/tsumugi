import http.client
import io
import json
import threading
import time
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

from helpers import TsumugiTestCase
from tsumugi import paths
from tsumugi.cli import main
from tsumugi.dashboard import create_server
from tsumugi.decisions import poor_hints, records
from tsumugi.pipeline import analyze, save_proposals
from tsumugi.proposals import Proposal
from tsumugi.service import ReadService
from tsumugi.signals import Signal
from tsumugi.store import Store

DAY = 86400


class DecisionTest(TsumugiTestCase):
    def setUp(self):
        super().setUp()
        self.register()
        self.store = Store()
        self.addCleanup(self.store.close)
        self.service = ReadService(self.repo)
        self.wrong = Proposal('instruction', 'Use LOG_INFO', 'log-info', '- LOG_INFO', evidence=['s-0000aaaa'])
        self.weak = Proposal('instruction', 'Write tests', 'tests', '- テストを書く', evidence=['s-0000bbbb'])
        self.hook = Proposal('hook', 'format', 'format', hook={'event': 'Stop', 'command': 'make fmt'}, evidence=['s-0000cccc'])
        save_proposals(self.repo, [self.wrong, self.weak, self.hook], 'heuristic')

    def cli(self, *argv):
        with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
            code = main([*argv, '--repo', str(self.repo)])
        return code, out.getvalue() + err.getvalue()

    def row(self, proposal):
        return next(r for r in self.service.list() if r['id'] == proposal.id)

    def suppressed(self, sid):
        return bool(self.store.get_meta(f'rejected-signal:{self.repo}:{sid}'))

    def test_reasons_suppress_the_signal_or_ask_for_a_new_proposal(self):
        self.assertEqual(self.cli('reject', self.wrong.id, '--reason', 'false-signal')[0], 0)
        code, text = self.cli('reject', self.weak.id, '--reason', 'poor')
        self.assertEqual(code, 0)
        self.assertIn('作り直します', text)
        self.assertTrue(self.suppressed('s-0000aaaa'))
        self.assertFalse(self.suppressed('s-0000bbbb'))
        self.assertTrue(self.row(self.weak)['vetoed'])  # this version stays rejected
        self.assertIn('「Write tests」は内容が不十分', poor_hints(self.store, self.repo, None)['s-0000bbbb'])
        signal = Signal('s-0000bbbb', 'recurring_prompt', 'tests', '', 3, ['a', 'b'], [])
        with patch('tsumugi.pipeline.extract_signals', return_value=([signal], {})):
            hints = analyze(self.repo, self.store).hints
        self.assertIn('内容が不十分', hints['s-0000bbbb'])
        self.assertIn('内容が不十分', (paths.repo_work_dir(self.repo) / 'digest.md').read_text())
        code, text = self.cli('list', '--rejected')
        self.assertIn(f'{self.wrong.id} [却下 · シグナルの検出が誤り]', text)
        self.assertIn('提案内容を作り直す 1', text)
        code, text = self.cli('list', '--rejected', '--lang', 'en')
        self.assertIn('[Rejected · Wrong signal]', text)
        with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
            main(['reject', self.wrong.id, '--reason', 'nonsense', '--repo', str(self.repo)])

    def test_snooze_hides_until_the_date_and_follows_the_signal(self):
        before = self.service.overview()['pending']
        code, text = self.cli('snooze', self.wrong.id, '--days', '3')
        self.assertEqual(code, 0)
        row = self.row(self.wrong)
        self.assertEqual((row['priority'], row['reason']), ('参考情報', '保留中'))
        self.assertAlmostEqual(row['snoozed_until'], time.time() + 3 * DAY, delta=60)
        self.assertEqual(self.service.overview()['pending'], before - 1)
        reworded = Proposal('instruction', 'Log with LOG_INFO only', 'log-info-only', '- LOG_INFO だけ', evidence=['s-0000aaaa'])
        save_proposals(self.repo, [reworded, self.weak, self.hook], 'heuristic')
        self.assertEqual(self.row(reworded)['reason'], '保留中')  # a regenerated proposal for the same signal
        with patch('tsumugi.decisions.time.time', return_value=time.time() + 4 * DAY):
            self.assertIsNone(self.row(reworded)['snoozed_until'])
        save_proposals(self.repo, [self.wrong, self.weak, self.hook], 'heuristic')
        self.assertEqual(self.cli('restore', self.wrong.id)[0], 0)
        self.assertIsNone(self.row(self.wrong)['snoozed_until'])
        actions = [r['action'] for r in self.service.history()['reviews']]
        self.assertIn('snoozed', actions)
        self.assertIn('restored', actions)

    def test_restore_after_the_proposal_left_the_list(self):
        self.cli('reject', self.wrong.id, '--reason', 'unneeded')
        save_proposals(self.repo, [self.weak, self.hook], 'heuristic')  # the next cycle drops it
        code, text = self.cli('restore', self.wrong.id)
        self.assertEqual(code, 0)
        self.assertIn('次回の distill・run で再び提案されます', text)
        self.assertFalse(self.suppressed('s-0000aaaa'))
        state = next(r for r in self.store.proposals(str(self.repo)) if r['id'] == self.wrong.id)
        self.assertEqual(state['review_status'], 'pending')
        self.assertEqual(records(self.store, self.repo), [])
        self.assertEqual(self.cli('restore', self.wrong.id)[0], 1)

    def test_restore_keeps_a_signal_another_rejection_still_needs(self):
        twin = Proposal('skill', 'Logging skill', 'logging', 'steps', evidence=['s-0000aaaa'])
        save_proposals(self.repo, [self.wrong, twin], 'heuristic')
        self.cli('reject', self.wrong.id, '--reason', 'covered')
        self.cli('reject', twin.id, '--reason', 'covered')
        self.cli('restore', self.wrong.id)
        self.assertTrue(self.suppressed('s-0000aaaa'))

    def test_rejection_made_before_reasons_existed(self):
        from tsumugi.lifecycle import sync
        from tsumugi.config import load_config
        sync(self.store, self.repo, self.wrong, load_config(self.repo))
        self.store.set_status_by_id(self.wrong.fingerprint(), 'rejected', str(self.repo))
        self.store.set_meta(f'rejected-signal:{self.repo}:s-0000aaaa', '1')
        self.assertEqual(self.cli('restore', self.wrong.id)[0], 0)
        self.assertFalse(self.suppressed('s-0000aaaa'))
        self.assertFalse(self.row(self.wrong)['vetoed'])

    def test_dashboard_can_decline_any_kind_and_restore(self):
        server, token = create_server(self.repo, allow_write=True)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(lambda: (server.shutdown(), server.server_close(), thread.join(timeout=3)))

        def call(path, body=None):
            headers = {'Authorization': 'Bearer ' + token}
            if body is not None:
                headers.update({'Origin': f'http://127.0.0.1:{server.server_port}', 'Content-Type': 'application/json',
                                'X-CSRF-Token': call('/api/projects')[1]['csrf']})
            conn = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=4)
            try:
                conn.request('POST' if body is not None else 'GET', path, headers=headers,
                             body=json.dumps(body) if body is not None else None)
                response = conn.getresponse()
                return response.status, json.loads(response.read())
            finally:
                conn.close()

        def act(action, proposal, revision=None):
            rev = call('/api/proposal?id=' + proposal.id)[1]['revision'] if revision is None else revision
            return call('/api/action', dict(project='', action=action, id=proposal.id, revision=rev, confirm=True))[0]

        self.assertEqual(act('reject:covered', self.hook), 200)  # hooks can be declined, not applied
        self.assertEqual(act('reject:bogus', self.weak), 409)
        self.assertEqual(act('snooze', self.weak), 200)
        self.assertEqual(act('snooze', self.weak), 409)
        status, rows = call('/api/decisions')
        self.assertEqual({(r['id'], r['action'], r['reason']) for r in rows},
                         {(self.hook.id, 'rejected', 'covered'), (self.weak.id, 'snoozed', '')})
        self.assertEqual(act('restore', self.hook, revision=''), 200)
        self.assertFalse(self.suppressed('s-0000cccc'))
        self.assertEqual(len(call('/api/decisions')[1]), 1)
