import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from followups import CASES, replay, saved
from tsumugi.recurrence import _count, _verdict
from tsumugi.store import Store
from tsumugi.textutil import followup_kind


def prompts(*texts):
    return [dict(session_id=str(s), ts=i+1, event='prompt', text=text)
            for s in range(3) for i, text in enumerate(texts)]


class FollowupEval(unittest.TestCase):
    def test_classification(self):
        for expected, texts in CASES.items():
            for text in texts:
                with self.subTest(text=text):
                    self.assertEqual(followup_kind(text), expected)

    def test_refusals_do_not_trigger_a_proposal(self):
        self.assertFalse(replay(prompts('進めないで', 'Do not commit'))['keep_going'])
        self.assertTrue(replay(prompts('進めて', 'Go ahead'))['keep_going'])

    def test_half_rate_and_insufficient_data(self):
        def count(*texts):
            return _count({'kind': 'routine_followup'}, prompts(*texts), {})
        before = count('続けて', '進めて')
        after = count('続けて', 'コミットしないで')
        self.assertEqual(_verdict(before, after), 'improving')
        self.assertEqual(_verdict(before, before), 'not_improving')
        self.assertEqual(_verdict(before, count()), 'insufficient')

    def test_snapshot_reports_only_counts_and_proposal_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'data.db'
            with closing(Store(path)) as store:
                store.conn.execute("INSERT INTO events(repo, event, text, ts) VALUES('private','prompt','secret',1)")
                store.conn.commit()
            original = path.read_bytes()
            self.assertEqual(saved(path, ['private']), [dict(prompts=1, sessions=1, kinds={}, keep_going=False)])
            self.assertEqual(path.read_bytes(), original)
