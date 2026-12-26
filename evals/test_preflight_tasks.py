"""Offline regressions and controls for bilingual task descriptions."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).parent / 'preflight'))
import pr03
import task_cases
from tsumugi.preflight import conflicts


class TaskDescriptionsTest(unittest.TestCase):
    def test_published_sample(self):
        data = pr03.published()
        for row in data['manifest'] + data['results']:
            self.assertFalse({'title', 'body', 'note', 'rules', 'task', 'rule'} & row.keys())
        for lang in pr03.LANGS:
            self.assertEqual(sum(data['summary'][lang]['controls'].values()), 25)

    def test_bilingual_examples(self):
        seen = set()
        for lang, name, expected, result in task_cases.cases():
            with self.subTest(lang=lang, name=name):
                self.assertNotIn((lang, name), seen)
                seen.add((lang, name))
                self.assertEqual(expected, result)
        self.assertEqual({lang for lang, _ in seen}, {'ja', 'en'})

    def test_inline_code_remains_and_multiline_examples_do_not_leak(self):
        rule = 'Always use oldFactory()'
        for task in ('<!-- example\nRemove oldFactory\n-->', '~~~~\n~~~\nRemove oldFactory\n~~~~',
                     "We won't remove oldFactory.", 'We did not remove oldFactory.'):
            self.assertFalse(conflicts(task, rule, exact=True))
        for task in ('<!-- comment --> Remove `oldFactory()`', 'Remove oldFactory so it does not break.',
                     '~~~\nRemove otherFactory\n~~~\nRemove oldFactory'):
            self.assertEqual(conflicts(task, rule, exact=True), [dict(line=1, change='retire')])
        self.assertTrue(conflicts('> Remove oldFactory', rule))  # frozen broad mode

    def test_blinding_counts_and_public_data(self):
        row = dict(repo='example/repo', number=1, lang='en', sha='a' * 40, title='Remove oldFactory',
                   body='PRIVATE ' * 15, rules={'AGENTS.md': 'Always use oldFactory()\nAlways call otherMethod()'})
        def silent(task, text, exact):
            return []
        detectors = dict(before=conflicts, after=silent)
        chosen, sheet = pr03.prepare([row], detectors)
        self.assertEqual(len(sheet), 2)
        self.assertTrue(all('by' not in item and 'score' not in item for item in sheet.values()))
        with self.assertRaises(ValueError):
            pr03.prepare([row, row], detectors)
        with self.assertRaises(ValueError):
            pr03.report([row], chosen, {})
        labels = {k: dict(label='conflict' if 'oldFactory' in v['rule'] else 'clear', note='PRIVATE')
                  for k, v in sheet.items()}
        result = pr03.report([row], chosen, labels)
        self.assertNotIn('PRIVATE', str(result))
        self.assertNotIn('oldFactory', str(result))
        en = result['summary']['en']
        self.assertEqual(en['before']['judged'], 1)
        self.assertEqual(en['after']['missed'], 1)
        self.assertEqual(en['silent_missed'], 1)
        self.assertFalse(en['before']['measurable'])
        labels[next(iter(labels))]['note'] = ''
        with self.assertRaises(ValueError):
            pr03.report([row], chosen, labels)
