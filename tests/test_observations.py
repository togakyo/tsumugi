"""Findings that cannot become a proposal: they stay visible but never displace the ones that can."""
import copy
import json
import unittest

from tsumugi.config import DEFAULTS
from tsumugi.distill import distill
from tsumugi.signals import extract_signals
from tsumugi.textutil import is_vague_request


def command(session, ts, text):
    return dict(session_id=session, ts=ts, event='tool_post', tool_name='Bash', tool_input=json.dumps({'command': text}), tool_result='ok')


def prompts(text, count=3):
    return [dict(session_id=f's{n}', ts=1000 + n, event='prompt', text=text) for n in range(count)]


class ObservationsTest(unittest.TestCase):
    def signals(self, events, **analysis):
        cfg = copy.deepcopy(DEFAULTS)
        cfg['analysis'].update(analysis)
        return extract_signals(events, cfg)[0]

    def events(self):
        # twenty frequent commands whose arguments always differ, and one plain command seen less often
        busy = [command(f's{n % 3}', n, f'tool{tool} run --id {n}') for tool in range(20) for n in range(12)]
        return busy + [command(f's{n}', 500 + n, 'make quota') for n in range(3)]

    def test_frequent_observations_do_not_displace_a_procedure(self):
        found = self.signals(self.events())
        self.assertEqual((found[0].data['commands'], len(found)), (['make quota'], 1 + 5))
        self.assertTrue(all(s.data.get('report_only') for s in found[1:]))
        self.assertEqual(len(self.signals(self.events(), max_observations=0)), 1)
        self.assertEqual(len(self.signals(self.events(), max_signals=1, max_observations=2)), 3)

    def test_ids_do_not_depend_on_the_limits(self):
        wide = {s.id for s in self.signals(self.events(), max_observations=1000)}
        self.assertLessEqual({s.id for s in self.signals(self.events())}, wide)

    def test_vague_requests(self):
        for text in ('進捗を確認してください。', 'Check the progress', 'テストを追加して', 'PRをレビューして'):
            self.assertTrue(is_vague_request(text), text)
        for text in ('ビルドエラーを直して', 'READMEを更新してください', 'east.csvを読み、エラー件数をJSONだけで返してください',
                     'Summarize errors in east.csv as JSON', '進捗を確認し、' + 'あ' * 40):
            self.assertFalse(is_vague_request(text), text)

    def test_a_vague_request_is_observed_without_a_skill(self):
        [signal] = self.signals(prompts('進捗を確認してください。'))
        self.assertTrue(signal.data['report_only'])
        self.assertIn('見送りました', signal.summary)
        proposals, _ = distill([signal], DEFAULTS, None, None)
        self.assertEqual([(p.kind, p.evidence) for p in proposals], [('harness', [signal.id])])

    def test_a_specific_request_still_becomes_a_skill(self):
        [signal] = self.signals(prompts('east.csvを読み、エラー件数をJSONだけで返して'))
        self.assertNotIn('report_only', signal.data)
        self.assertEqual(distill([signal], DEFAULTS, None, None)[0][0].kind, 'skill')


if __name__ == '__main__':
    unittest.main()
