"""Offline checks for reference scoring, controls and feedback gating."""
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent / 'replay'))
from checks import car, http, slug
from cycle import feedback, verdict


class ReplayTest(unittest.TestCase):
    def test_repeated_only(self):
        good = {'checks': {'redirection': True}}
        bad = {'checks': {'redirection': False}}
        self.assertFalse(feedback('http', [bad, good]))
        self.assertFalse(feedback('http', [good, good]))
        self.assertIn('engine=heuristic', feedback('http', [bad, bad]))
        self.assertFalse(feedback('slug', [good, good]))

    def test_wrong_name_and_range(self):
        method = '@property\ndef is_redirection(self):\n    return 300 <= self < 400'
        self.assertTrue(http(method)['redirection'])
        self.assertFalse(http(method.replace('redirection', 'redirect'))['redirection'])
        self.assertFalse(http(method.replace('400', '401'))['redirection'])
        self.assertFalse(any(http('bad syntax').values()))

    def test_click_policy(self):
        test = 'if (mType == TYPE_MEDIA_PLAYBACK) { if (mOnClickDelegate == null) throw new IllegalStateException(); }'
        self.assertTrue(car(test)['listener'])
        self.assertFalse(car(test.replace('== null', '!= null'))['listener'])
        self.assertFalse(car('// ' + test)['listener'])

    def test_regression_is_not_averaged_away(self):
        self.assertEqual(verdict({'a': 0, 'b': 1}, {'a': 2, 'b': 0}), 'regression')
        self.assertEqual(verdict({'a': 0}, {'a': 0}), 'unchanged')
        self.assertEqual(verdict({'a': 0}, {'a': 1}), 'improved')

    def test_slug(self):
        self.assertFalse(any(slug('pass').values()))
        self.assertTrue(slug("def slugify(value): return value.strip('-_')")['final_strip'])

    def test_published_scores(self):
        from evidence import published
        self.assertCountEqual(published(), [
            ('car', 'base', 6, 14), ('car', 'retry', 11, 14), ('car', 'refine', 13, 14),
            ('http', 'base', 8, 10), ('http', 'retry', 10, 10), ('slug', 'base', 10, 10),
        ])

    def test_prompt_reads_only_parent_and_keeps_task_fixed(self):
        from unittest.mock import patch
        from agent import prompt
        parent = '\n'.join(f'line {i}' for i in range(1, 600))
        with patch('agent.read', return_value=parent) as read:
            for case in ('car', 'http', 'slug'):
                base = prompt(case)
                read.assert_called_once_with(case, 0)
                read.reset_mock()
                for guidance in ('review text', 'rendered instruction'):
                    actual = prompt(case, guidance)
                    read.assert_called_once_with(case, 0)
                    read.reset_mock()
                    self.assertEqual(actual.replace(f'Local instructions:\n{guidance}\n', ''), base)
