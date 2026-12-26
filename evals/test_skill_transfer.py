"""Exercise real skill drafts and grade fixed responses without model calls."""
import unittest

from skill_transfer import prepare, grade


class SkillTransferTest(unittest.TestCase):
    def test_current_request_controls_output_format(self):
        for lang, forced, expected in [('ja', '箇条書きで報告', '今回の依頼で指定された形式'),
                                       ('en', 'summarize the results in bullets', 'format requested for this task')]:
            for agent, directory in [('claude', '.claude'), ('codex', '.agents')]:
                with self.subTest(lang=lang, agent=agent):
                    _, files = prepare(lang, agent, 'generated', 'json')
                    (path, draft), = [(k, v) for k, v in files.items() if k.endswith('.md')]
                    self.assertTrue(path.startswith(directory + '/skills/'))
                    self.assertTrue(path.endswith('/SKILL.md'))
                    self.assertIn('east.csv', draft)
                    self.assertNotIn('west.csv', draft)
                    self.assertNotIn(forced, draft)
                    self.assertIn(expected, draft)

    def test_only_the_guidance_changes_between_arms(self):
        for lang in ('ja', 'en'):
            for output in ('json', 'text'):
                task, files = prepare(lang, 'codex', 'none', output)
                self.assertEqual(list(files), ['west.csv'])
                self.assertIn('west.csv', task)
                generic, control = prepare(lang, 'codex', 'generic', output)
                self.assertEqual(control, files)
                self.assertEqual(generic.splitlines()[0], task)
                generated, treatment = prepare(lang, 'codex', 'generated', output)
                self.assertEqual(generated, task)
                self.assertEqual(treatment['west.csv'], files['west.csv'])
                self.assertEqual(len(treatment), 2)
            self.assertEqual(prepare(lang, 'codex', 'generated', 'json')[1], treatment)

    def test_format_and_counts_are_independent(self):
        self.assertEqual(grade('{"failed":1, "ok":2}\n', 'json'), (True, True))
        self.assertEqual(grade('ok=2,failed=1\n', 'text'), (True, True))
        self.assertEqual(grade('ok=1,failed=2', 'text'), (True, False))
        self.assertEqual(grade('{"ok":2}', 'json'), (True, False))
        for answer in ('{"ok":2,"failed":1}', '- ok=2,failed=1', 'ok=2,failed=1\nMore'):
            self.assertEqual(grade(answer, 'text'), (False, None))
        for answer in ('{"ok":2,"failed":true}', '{"ok":2,"failed":1,"failed":1}',
                       'Here: {"ok":2,"failed":1}', '[]', 'ok=2,failed=1'):
            self.assertEqual(grade(answer, 'json'), (False, None))
