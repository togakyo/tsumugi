import time
from unittest.mock import patch

from helpers import TsumugiTestCase
from tsumugi.actions import perform
from tsumugi.pipeline import save_proposals
from tsumugi.proposals import Proposal
from tsumugi.service import ReadService
from tsumugi.store import Store


class InsightTest(TsumugiTestCase):
    def setUp(self):
        super().setUp()
        self.service = ReadService(self.repo)
        self.p = Proposal('instruction', 'Test', 'test-rule', '- Always run pytest.\n- 必ず単体テストを実行する')
        save_proposals(self.repo, [self.p], 'heuristic')
        self.rev = self.service.show(self.p.id)['revision']

    def test_rules_are_hints_not_content(self):
        (self.repo/'CLAUDE.md').write_text('- Never run pytest.\n- 単体テストを実行する。')
        (self.repo/'AGENTS.md').write_text('```\nAlways run pytest.\n```')
        self.assertEqual(self.service.show(self.p.id)['matches'], [
            {'kind': '矛盾候補', 'path': 'CLAUDE.md'}, {'kind': '重複候補', 'path': 'CLAUDE.md'}])

    def test_apply_requires_current_approval_and_undo_refuses_edits(self):
        def act(action):
            return perform(self.service, action, self.p.id, self.rev)
        with self.assertRaises(ValueError):
            act('apply')
        act('accept')
        act('revoke')
        with self.assertRaises(ValueError):
            act('apply')
        act('accept')
        result = act('apply')
        target = self.repo / '.github/instructions/test-rule.instructions.md'
        original = target.read_text()
        target.write_text('mine')
        with self.assertRaises(ValueError):
            perform(self.service, 'undo', result['deployment'], '')
        self.assertEqual(target.read_text(), 'mine')
        target.write_text(original)
        perform(self.service, 'undo', result['deployment'], '')
        self.assertFalse(target.exists())
        self.assertIsNone(self.service.effects())

    def test_stale_and_executable(self):
        self.p.content = 'something else'
        hook = Proposal('hook','format','fmt',hook={'command':'make fmt'})
        save_proposals(self.repo, [self.p,hook], 'heuristic')
        for pid,rev in [(self.p.id,self.rev),(hook.id,self.service.show(hook.id)['revision'])]:
            with self.assertRaises(ValueError):
                perform(self.service,'accept',pid,rev)

    def test_rates_equal_windows_and_exclude_shared_sessions(self):
        perform(self.service, 'accept', self.p.id, self.rev)
        perform(self.service, 'apply', self.p.id, self.rev)
        ts = self.service.history()['deployments'][0]['ts']
        def event(sid, seconds, tool, kind='tool_post'):
            return dict(repo=str(self.repo), session_id=sid, ts=ts+seconds, event=kind,
                        tool_name=tool, tool_input='{"command":"make test"}')
        store = Store()
        try:
            store.insert_events([event('first',-50,'Edit'),event('first',-30,'Bash','tool_fail'),
                                 event('second',10,'Edit'),event('second',20,'Bash'),
                                 event('overlap',-10,'Edit'),event('overlap',10,'Bash'),
                                 event('extra',-110,'Edit')])
        finally:
            store.close()
        with patch('tsumugi.insights.time.time',return_value=ts+100):
            rates = self.service.effects()
        self.assertEqual(rates['before'], dict(edited=1,verified=0,calls=2,failures=1))
        self.assertEqual(rates['after'], dict(edited=1,verified=1,calls=2,failures=0))
