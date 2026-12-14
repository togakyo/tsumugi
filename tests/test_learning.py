from unittest.mock import Mock, patch

from helpers import TsumugiTestCase
from tsumugi.actions import perform
from tsumugi.distill import distill
from tsumugi.learning import observations
from tsumugi.pipeline import analyze, propose, save_proposals
from tsumugi.proposals import Proposal
from tsumugi.service import ReadService
from tsumugi.signals import Signal
from tsumugi.store import Store


class LearningTest(TsumugiTestCase):
    def setUp(self):
        super().setUp()
        self.store = Store()
        self.addCleanup(self.store.close)
        self.service = ReadService(self.repo)
        self.signal = Signal('s-12345678', 'correction', 'Test first', 'summary', 3, [], [],
                             dimensions=['verification'])
        self.other = Signal('s-87654321', 'correction', 'Other', 'summary', 3, [], [],
                            dimensions=['context'])
        self.p = Proposal('instruction', 'private title', 'checks', '- private content',
                          evidence=[self.signal.id], dimensions=['verification'])
        save_proposals(self.repo, [self.p], 'manual')
        rev = self.service.show(self.p.id)['revision']
        perform(self.service, 'accept', self.p.id, rev)
        self.op = perform(self.service, 'apply', self.p.id, rev)['deployment']
        self.ts = self.service.history()['deployments'][0]['ts']
        clock = patch('tsumugi.insights.time.time', return_value=self.ts + 100)
        clock.start()
        self.addCleanup(clock.stop)

    def events(self, start, count, failed):
        self.store.insert_events([dict(repo=str(self.repo), session_id=str(i), ts=self.ts+i,
                                       event='tool_fail' if failed else 'tool_post', tool_name='Bash',
                                       tool_input='{"command":"make test"}') for i in range(start, start+count)])

    def improve(self):
        self.events(-10, 10, True)
        self.events(1, 10, False)

    def cycle(self):
        with patch('tsumugi.pipeline.extract_signals', return_value=([self.other, self.signal], {})):
            return analyze(self.repo, self.store)

    def test_digest_prompt_and_order(self):
        self.improve()
        analysis = self.cycle()
        hint = analysis.hints[self.signal.id]
        self.assertIn('10/10 → 0/10', hint)
        self.assertNotIn(self.other.id, analysis.hints)
        self.assertIn(hint, (self.repo/'.tsumugi/digest.md').read_text())
        self.assertNotIn('private', self.store.get_meta('observations:' + str(self.repo)))
        engine = Mock(label='fake')
        engine.complete.return_value = '{"kind":"instruction","title":"Draft","content":"check"}'
        distill(analysis.signals, analysis.cfg, None, engine, hints=analysis.hints)
        calls = engine.complete.call_args_list
        self.assertIn(hint, calls[0].args[1])
        self.assertNotIn('private', calls[0].args[1])
        self.assertNotIn(hint, calls[1].args[1])
        proposals, log, _ = propose(analysis, self.store, 'heuristic')
        self.assertEqual(proposals[0].evidence, [self.signal.id])
        self.assertEqual(log[0]['observation'], hint)
        self.assertEqual(self.cycle().hints, analysis.hints)
        self.assertFalse(analyze(self.make_repo(self.tmp/'other'), self.store).hints)

    def test_remeasure_and_invalidate(self):
        self.events(-10, 5, True)
        self.events(-5, 5, False)
        self.events(1, 9, False)
        self.assertFalse(self.cycle().hints)
        self.events(10, 1, False)
        self.assertTrue(self.cycle().hints)
        self.events(11, 10, True)
        self.assertFalse(self.cycle().hints)

    def test_undo(self):
        self.improve()
        self.assertTrue(self.cycle().hints)
        perform(self.service, 'undo', self.op, '')
        self.assertFalse(self.cycle().hints)

    def test_archive_and_drift(self):
        self.improve()
        a = self.cycle()
        new = Proposal('instruction', 'Another', 'another', '- something')
        save_proposals(self.repo, [new], 'manual')
        rev = self.service.show(new.id)['revision']
        perform(self.service, 'accept', new.id, rev)
        perform(self.service, 'apply', new.id, rev)
        self.signal.id = 's-00000000'
        self.assertIn('共通の観点', self.cycle().hints[self.signal.id])
        (self.repo/'.github/instructions/checks.instructions.md').write_text('changed')
        self.assertEqual(observations(self.repo, self.store, a.cfg), [])
