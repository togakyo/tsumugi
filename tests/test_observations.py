"""Findings that cannot become a proposal: they stay visible but never displace the ones that can."""
import copy
import json
import unittest

from tsumugi.config import DEFAULTS
from tsumugi.signals import extract_signals


def command(session, ts, text):
    return dict(session_id=session, ts=ts, event='tool_post', tool_name='Bash', tool_input=json.dumps({'command': text}), tool_result='ok')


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


if __name__ == '__main__':
    unittest.main()
