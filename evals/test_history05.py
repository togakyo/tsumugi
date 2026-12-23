import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import evidence

sys.path.insert(0, str(Path(__file__).resolve().parent / 'replay'))
import history05 as study

CACHED = all((study.prior.CACHE / study.prior.PINS['control'][k]['sha']).exists() for k in ('parent', 'target'))


class PlacementTest(unittest.TestCase):
    def test_unchanged_control_and_balanced_order(self):
        previous = json.loads(study.prior.PLAN.read_text())['cases']['control']['requests']
        frozen = json.loads(study.PLAN.read_text())
        self.assertEqual(previous['draft'], previous['matched'])
        self.assertEqual(previous['draft'], frozen['requests']['early'])
        self.assertEqual(frozen['order'], ['early', 'last', 'last', 'early'] * 3)

    def test_evidence(self):
        self.assertEqual(list(evidence.placement_results()), [
            ('early', 6, dict(code_only=5, change=6, preserved=6)),
            ('last', 6, dict(code_only=6, change=6, preserved=6))])

    @unittest.skipUnless(CACHED, 'requires transfer-fetch')
    def test_only_position_changes_and_answers_stay_private(self):
        requests = study.prompts()
        self.assertEqual(requests['early'].replace(study.FORMAT + ' ', ''),
                         requests['last'].removesuffix('\n' + study.FORMAT))
        target = study.prior.source('control', 'target')

        def fake(request, model, timeout):
            text = target if request.endswith(study.FORMAT) else '```python\n' + target + '\n```'
            return dict(models=[model], cost=0, request=study.agent.digest(request),
                        answer=text, response=study.agent.digest(text))

        with tempfile.TemporaryDirectory() as tmp, patch.object(study.agent, 'ask', fake):
            folder = Path(tmp) / 'trial'
            study.run(folder, live=True)
            with self.assertRaises(FileExistsError):
                study.run(folder, live=True)
            rows = json.loads((folder / 'evidence.json').read_text())['trials']
            for row in rows:
                self.assertNotIn('answer', row)
                self.assertEqual(row['checks']['code_only'], row['arm'] == 'last')
            path = folder / '01.json'
            path.write_text(json.dumps(dict(json.loads(path.read_text()), arm='last')))
            with self.assertRaises(ValueError):
                study.run(folder)
