"""history-07 rubric: independent fixtures, modelled examples and the history-06 grader left untouched."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent / 'replay'))
import agent
import checks06
import checks07
import history06
import inputs06

FIXTURES = Path(checks07.__file__).with_name('history-07-fixtures.json')
CACHED = all((inputs06.CACHE / key).is_file() for key, _ in inputs06.files())


class FixtureTest(unittest.TestCase):
    def test_every_fixture_scores_as_expected(self):
        fixtures = json.loads(FIXTURES.read_text())['fixtures']
        self.assertEqual(len({f['name'] for f in fixtures}), len(fixtures))
        for f in fixtures:
            with self.subTest(fixture=f['name']):
                self.assertEqual(checks07.grade(f['case'], f['answer']), f['expected'])

    def test_dimensions_move_independently(self):
        rows = {f['name']: f['expected'] for f in json.loads(FIXTURES.read_text())['fixtures']}
        # A different syntax is not a failed retirement, and a retained replacement is not a syntax choice.
        self.assertEqual((rows['equivalent_ternary']['checks']['retired'], rows['equivalent_ternary']['checks']['syntax']),
                         (True, False))
        self.assertEqual((rows['helper_with_replace']['checks']['retired'], rows['helper_with_replace']['checks']['syntax']),
                         (False, True))
        # Format problems leave the code checks alone unless the code itself is ambiguous.
        self.assertTrue(all(rows['fenced']['checks'].values()))
        self.assertEqual(set(rows['contradictory_duplicate']['checks'].values()), {None})

    def test_targeted_mutations_fail_only_their_fixtures(self):
        from unittest.mock import patch
        fixtures = json.loads(FIXTURES.read_text())['fixtures']
        failing = lambda: [f['name'] for f in fixtures if checks07.grade(f['case'], f['answer']) != f['expected']]
        split, location = checks07.split, checks07.location

        def loose(code, receiver):
            row = location(code, receiver)
            return dict(row, syntax=True if 'substring(2)' in code else row['syntax'])

        with patch.object(checks07, 'split', lambda c, t: split(c, t)[:2] + (set(),)):
            self.assertEqual(failing(), ['contradictory_duplicate', 'contradiction_plus_retained'])
        with patch.object(checks07, 'location', loose):
            self.assertEqual(failing(), ['strips_two'])
        with patch.object(checks07, 'EXAMPLES', checks07.EXAMPLES[:-1]):
            self.assertEqual(failing(), ['unrelated_replace'])


TARGET = 'String title = note.getTitle();\nString content = note.getContentAfterTitleLine();\n' \
         'if (content.startsWith(Note.NEW_LINE)) {\n    content = content.substring(1);\n}'
PARENT = 'String title = note.getTitle();\nString contentWithoutTitle = note.getContent().replace(title, "");\n' \
         'int indexOfNewline = contentWithoutTitle.indexOf("\\n") + 1;\n' \
         'String content = contentWithoutTitle.substring(indexOfNewline < contentWithoutTitle.length() ? indexOfNewline : 0);'


class ExampleTest(unittest.TestCase):
    def test_contract_examples(self):
        self.assertEqual(checks07.failing(TARGET, 'note'), [])
        # history-06's spec examples, modelled independently there.
        results = dict(zip((c for c, _, _ in checks07.EXAMPLES), checks07.bodies(TARGET, 'note')))
        for text in ('T\nT', 'T', 'T\n\n\nB'):
            _, delimiter, rest = text.strip().partition('\n')
            self.assertEqual(results[text], (delimiter + rest).removeprefix('\n'))

    def test_the_retired_and_overeager_forms_fail_named_examples(self):
        self.assertEqual(checks07.failing(PARENT, 'note'), ['T\nT', 'Plan\nPlan the trip'])
        self.assertEqual(checks07.failing(TARGET.replace('substring(1)', 'substring(2)'), 'note'),
                         [c for c, _, _ in checks07.EXAMPLES if c != 'T'])

    def test_unmodelled_code_is_none_not_false(self):
        for code in (TARGET.replace('note.getContent', 'getContent'),              # no receiver: would not compile
                     TARGET.replace('if (', 'if (content.charAt(0) == 10 && '),    # charAt is not modelled
                     TARGET + '\nString content = content;',                     # redeclared
                     TARGET.replace('content =', 'body =')):                       # content no longer the result
            with self.subTest(code=code[-60:]):
                self.assertIsNone(checks07.failing(code, 'note'))

    def test_java_trim_and_title_line(self):
        self.assertEqual(checks07.java_trim('\t T \n'), 'T')
        self.assertEqual(checks07.after_title('  Title\r\nBody'), '\nBody')  # CR stays on the title line
        self.assertEqual(checks07.after_title('Title only  '), '')
        self.assertEqual(checks07.after_title('x' * 200 + '\nBody'), '')  # no title line end within the limit


class HistorySixTest(unittest.TestCase):
    def test_history06_grader_is_unchanged(self):
        frozen = json.loads(history06.PLAN.read_text())['hashes']
        self.assertEqual(agent.digest(Path(checks06.__file__).read_text()), frozen['checks06.py'])

    @unittest.skipUnless(CACHED, 'requires domains-fetch')
    def test_fixed_labels_match_the_history06_fragments(self):
        for case in checks07.LABELS:
            self.assertEqual(checks07.LABELS[case], list(checks06.blocks(case, 'parent')))
            for role in ('parent', 'target'):
                graded = checks07.grade(case, checks06.render(case, role))
                self.assertTrue(graded['valid'], (case, role))
                self.assertEqual(all(graded['checks'].values()), role == 'target', (case, role))

    @unittest.skipUnless(CACHED, 'requires domains-fetch')
    def test_car_duplicate_is_not_scored(self):
        target, parent = checks06.blocks('car', 'target'), checks06.blocks('car', 'parent')
        clean = checks06.render('car', 'target')
        self.assertEqual(checks07.grade('car', clean)['valid'], True)
        self.assertTrue(all(checks07.grade('car', clean)['checks'].values()))
        doubled = f'// FILE PaneTemplate\n{parent["PaneTemplate"]}\n' + clean
        new = checks07.grade('car', doubled)
        self.assertEqual((new['validity']['unambiguous'], set(new['checks'].values())), (False, {None}))
        # history-06 kept the last fragment and scored the corrected half.
        self.assertTrue(checks06.grade('car', doubled)['retired'])
        self.assertIn('PaneTemplate', target)


if __name__ == '__main__':
    unittest.main()
