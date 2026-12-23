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




class PublishedTest(unittest.TestCase):
    def test_published_history07(self):
        import evidence
        counts, decisions = evidence.rubric_results()
        primary = lambda case: [counts[case][arm]['primary'] for arm in history06.ARMS]
        self.assertEqual((primary('car'), primary('hash'), primary('widget'), primary('markdown')),
                         ([1, 3, 3], [3, 3, 3], [3, 3, 3], [3, 3, 3]))
        self.assertEqual([counts['widget'][arm]['syntax'] for arm in history06.ARMS], [0, 0, 0])
        self.assertEqual([counts['widget'][arm]['checks06'] for arm in history06.ARMS], [0, 0, 0])
        self.assertFalse(any(d['improved'] for d in decisions.values()))

    def test_published_history07_rejects_answers_and_edits(self):
        import evidence
        data = json.loads((evidence.ROOT / 'docs/history-07-evidence.json').read_text())
        data['trials'][0]['answer'] = 'private'
        with self.assertRaises(ValueError):
            evidence.rubric_results(data)
        del data['trials'][0]['answer']
        data['summary']['car']['none']['primary'] = 3
        with self.assertRaises(ValueError):
            evidence.rubric_results(data)


@unittest.skipUnless(CACHED, 'requires domains-fetch')
class RunnerTest(unittest.TestCase):
    def test_plan_keeps_history06_prompts_and_settings(self):
        import history07
        data, frozen06 = history07.plan(), json.loads(history06.PLAN.read_text())
        self.assertEqual((data['model'], data['budget'], data['timeout']), (frozen06['model'], frozen06['budget'], frozen06['timeout']))
        for case, spec in data['cases'].items():
            self.assertEqual(spec['requests'], frozen06['cases'][case]['requests'])
        self.assertEqual({d: len(c) for d, c in data['schedule'].items()}, {'auto': 6 * history07.REPEATS, 'notes': 6 * history07.REPEATS})
        self.assertEqual(data['cases']['widget']['primary'], ['retired', 'migrated', 'title', 'behaviour'])

    def test_frozen_plan_still_matches_the_evaluation_files(self):
        # Run and report compare everything, tsumugi's preflight.py included. Here only evaluation-owned files are
        # compared, so tsumugi can keep changing; a live run then needs the revision that froze history-07.
        import history07
        frozen, current = json.loads(history07.PLAN.read_text()), history07.plan()
        owned = {k: v for k, v in frozen['hashes'].items() if not k.startswith('src/')}
        self.assertEqual(owned, {k: current['hashes'][k] for k in owned})
        self.assertEqual((frozen['repeats'], sum(len(c) for c in frozen['schedule'].values())), (3, 36))
        self.assertEqual(frozen['schedule'], current['schedule'])
        with self.assertRaises(FileExistsError):
            history07.freeze()

    def test_offline_roundtrip_with_blind_review(self):
        import tempfile
        from unittest.mock import patch
        import history07
        fixtures = {f['name']: f['answer'] for f in json.loads(FIXTURES.read_text())['fixtures']}

        def fake(prompt, model, timeout):
            case = next(k for k, v in history06.TASKS.items() if prompt.startswith(v))
            arm = next(a for a in history06.ARMS if agent.digest(prompt) == history07.plan()['cases'][case]['requests'][a])
            answer = fixtures['missing_receiver'] if (case, arm) == ('widget', 'none') else checks06.render(case, 'target')
            return dict(answer=answer, models=[model], cost=0, request=agent.digest(prompt), response=agent.digest(answer))

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            with patch.object(history07, 'PLAN', folder / 'history-07.json'):
                history07.freeze()
                for domain in history06.DOMAINS:
                    history07.collect(folder / 'run', domain, fake)
                with self.assertRaises(FileExistsError):
                    history07.collect(folder / 'run', 'auto', fake)
                items = history07.blind(folder / 'run')
                self.assertEqual({(i['case'], tuple(i['undecided'])) for i in items}, {('widget', ('behaviour',))})
                self.assertTrue(all('arm' not in i and 'repeat' not in i for i in items))
                widget = history07.report(folder / 'run')['summary']['widget']
                self.assertEqual([widget[a]['primary'] for a in history06.ARMS], [0, 3, 3])
                self.assertIsNone(widget['none']['resolved'])
                labels = json.loads((folder / 'run/blind-labels.json').read_text())
                for value in labels.values():
                    value.update(behaviour=True, note='checked')
                (folder / 'run/blind-labels.json').write_text(json.dumps(labels))
                evidence = history07.report(folder / 'run')
                self.assertEqual(evidence['summary']['widget']['none']['resolved'], 0)  # migrated still fails
                self.assertFalse(any(v['improved'] for v in evidence['verdicts'].values()))
                self.assertNotIn('"answer"', json.dumps(evidence))
                path = folder / 'run/auto/car-none-1.json'
                path.write_text(json.dumps(dict(json.loads(path.read_text()), repeat=2)))
                with self.assertRaisesRegex(ValueError, 'provenance'):
                    history07.report(folder / 'run')


if __name__ == '__main__':
    unittest.main()
