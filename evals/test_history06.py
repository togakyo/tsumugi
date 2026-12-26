"""History-06 public invariants and private-cache offline checks."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent / 'replay'))
import history06 as study
import checks06
import inputs06

CACHED = all((study.CACHE / key).is_file() for key, _ in inputs06.files())


class DomainsTest(unittest.TestCase):
    def test_public_contract(self):
        data = json.loads(study.PLAN.read_text())
        self.assertEqual(set(json.loads(inputs06.PINS.read_text())), {k for k, _ in inputs06.files()})
        for domain, cases in study.DOMAINS.items():
            schedule = data['schedule'][domain]
            expected = [[i, c, a] for i in (1, 2) for c in cases for a in study.ARMS]
            self.assertCountEqual(schedule, expected)
            for index, case in enumerate(cases):
                spec = data['cases'][case]
                self.assertFalse(all(spec['references']['parent'].values()))
                self.assertTrue(all(spec['references']['target'].values()))
                hits, instructions = study.guidance(domain, case)
                self.assertEqual(hits, spec['hits'])
                self.assertEqual(len(hits), 1 - index)
                self.assertEqual(instructions['none'], '')
                self.assertEqual('Review lines 5 ' in instructions['matched'], index == 0)

    def test_widget_delimiter_examples(self):
        # Spec examples only. No source or model-generated code is executed.
        for text, expected in [('T\nT', 'T'), ('T', ''), ('T\n\n\nB', '\n\nB')]:
            _, delimiter, rest = text.strip().partition('\n')
            self.assertEqual((delimiter + rest).removeprefix('\n'), expected)

    def test_controls_are_sensitive(self):
        good = ('public int hashCode(){return Objects.hash(mTitle,mText,mLeadingImage,'
                'mLeadingImageType,mTrailingImage,mTrailingImageType,mStyle,'
                'Objects.nonNull(mOnClickDelegate),mProgressBar,mIndexable);}')
        self.assertTrue(all(checks06.hash_code({'CondensedItem': checks06.compact(good)}).values()))
        for old, new, key in [('Objects.nonNull(mOnClickDelegate)', 'mOnClickDelegate', 'presence'),
                              (',mIndexable', '', 'indexable'), ('mText,', '', 'fields')]:
            self.assertFalse(checks06.hash_code({'CondensedItem': checks06.compact(good.replace(old, new))})[key])
        text = (r'val clean=sourceContent.replace("\r\n","\n").replace("\r","\n")'
                'val parsedTree=MarkdownParser(flavour).buildMarkdownTreeFromString(clean)'
                'var parsedMarkdown=HtmlGenerator(clean,parsedTree,flavour).generateHtml()')
        self.assertTrue(all(checks06.markdown({'Preview': checks06.compact(text)}).values()))
        broken = text.replace('HtmlGenerator(clean', 'HtmlGenerator(sourceContent')
        self.assertFalse(checks06.markdown({'Preview': checks06.compact(broken)})['generator'])

    @unittest.skipUnless(CACHED, 'requires domains-fetch')
    def test_individual_regressions(self):
        for case, old, new, key in [
            ('car', 'RequiresCarApi(9)', 'RequiresCarApi(8)', 'api9'),
            ('car', 'instanceof BannerSection', 'instanceof RowSection', 'section'),
            ('car', 'mPane = builder.mPane;', '', 'fields'),
            ('car', 'class Banner ', 'class Gone ', 'graduated'),
            ('widget', 'updatedNote.getTitle()', 'note.getTitle()', 'title'),
            ('widget', 'substring(1)', 'substring(2)', 'refresh'),
            ('widget', 'note.getContentAfterTitleLine()', 'note.getContent()', 'setup'),
        ]:
            with self.subTest(case=case, key=key):
                original = checks06.render(case, 'target')
                self.assertFalse(checks06.grade(case, original.replace(old, new, 1))[key])

    @unittest.skipUnless(CACHED, 'requires domains-fetch')
    def test_offline_roundtrip(self):
        def fake(prompt, model, timeout):
            case = next(k for k, v in study.TASKS.items() if prompt.startswith(v))
            response = checks06.render(case, 'target')
            return dict(answer=response, models=[model], cost=0, request=study.agent.digest(prompt),
                        response=study.agent.digest(response))

        with tempfile.TemporaryDirectory() as tmp, patch.object(study.agent, 'ask', fake):
            folder = Path(tmp)
            # Today's detector in a mock run only: hits, prompts and every other input must equal the frozen plan.
            frozen, current = json.loads(study.PLAN.read_text()), study.plan()
            frozen['hashes']['preflight.py'] = current['hashes']['preflight.py']
            self.assertEqual(current, frozen)
            mock_plan = folder / 'mock-plan.json'
            mock_plan.write_text(json.dumps(current))
            override = patch.object(study, 'PLAN', mock_plan)
            override.start()
            self.addCleanup(override.stop)
            for domain in study.DOMAINS:
                study.execute(folder, domain)
                with self.assertRaises(FileExistsError):
                    study.execute(folder, domain)
            study.execute(folder)
            rows = json.loads((folder / 'evidence.json').read_text())['trials']
            self.assertEqual(len(rows), 24)
            self.assertTrue(all('answer' not in r and all(r['checks'].values()) for r in rows))
            path = folder / 'auto/car-none-1.json'
            path.write_text(json.dumps(dict(json.loads(path.read_text()), repeat=2)))
            with self.assertRaisesRegex(ValueError, 'provenance'):
                study.execute(folder)

    def test_widget_diagnostic_is_narrow(self):
        from widget_review import classify
        code = ('String title = note.getTitle(); String body = note.getContentAfterTitleLine(); '
                'String content = body.startsWith("\\n") ? body.substring(1) : body;')
        self.assertEqual(classify(code, 'note'), 'ternary')
        self.assertEqual(classify(code, 'updatedNote'), 'other')
        for unsafe in (code.replace('(1)', '(2)'), code.replace('body;', 'title;'),
                       code.replace('\\n', ' '), code + 'content = content.trim();'):
            self.assertEqual(classify(unsafe, 'note'), 'other')

    def test_public_evidence(self):
        import evidence
        scores, decisions = evidence.domain_results()
        self.assertEqual([scores['car'][arm]['complete'] for arm in study.ARMS], [1, 1, 2])
        self.assertEqual([scores['widget'][arm]['structural'] for arm in study.ARMS], [0, 1, 0])
        self.assertFalse(any(item['improved'] for item in decisions.values()))
        self.assertEqual(evidence.widget_results(), {'if': 4, 'ternary': 20, 'other': 0})

    def test_evidence_rejects_mixed_trials_and_extra_text(self):
        import evidence
        data = json.loads((evidence.ROOT / 'docs/history-06-evidence.json').read_text())
        data['trials'][0]['answer'] = 'private'
        with self.assertRaises(ValueError):
            evidence.domain_results(data)
        del data['trials'][0]['answer']
        data['trials'][0] = data['trials'][1]
        with self.assertRaises(ValueError):
            evidence.domain_results(data)
