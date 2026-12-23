"""Offline replay checks, with fake CLIs and no external calls."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent / 'replay'))
import history04 as study

CACHED = all((study.CACHE / pin[role]['sha']).exists() for pin in study.PINS.values()
             for role in ('parent', 'target'))


class PilotTest(unittest.TestCase):
    def test_codex_isolation_and_tool_rejection(self):
        events = [dict(type='item.completed', item=dict(type='agent_message', text='answer')),
                  dict(type='turn.completed', usage={'input_tokens': 13})]
        with patch('subprocess.run') as run:
            run.return_value.stdout = '\n'.join(map(json.dumps, events))
            row = study.codex('prompt')
            self.assertEqual(row['answer'], 'answer')
            self.assertEqual(row['usage'], {'input_tokens': 13})
            self.assertIn('read-only', run.call_args.args[0])
            self.assertIn('--ignore-user-config', run.call_args.args[0])
            self.assertFalse(Path(run.call_args.kwargs['cwd']).exists())
            events[0]['item']['type'] = 'command_execution'
            run.return_value.stdout = '\n'.join(map(json.dumps, events))
            with self.assertRaises(RuntimeError):
                study.codex('prompt')

    def test_claude_contract(self):
        with patch('subprocess.run') as run:
            run.return_value.stdout = json.dumps(dict(result='answer', subtype='success'))
            self.assertEqual(study.agent.ask('prompt', 'sonnet')['answer'], 'answer')
            args = run.call_args.args[0]
            self.assertEqual(args[args.index('--tools')+1], '')
            self.assertEqual(args[args.index('--max-budget-usd')+1], '0.30')

    def test_rotation_and_controls(self):
        frozen = json.loads(study.PLAN.read_text())
        self.assertEqual(len(frozen['schedule']), 24)
        self.assertEqual({tuple(c) for c in frozen['schedule']},
                         {(cli, case, arm) for cli in study.TOOLS for case in study.TASKS for arm in study.ARMS})
        for case, spec in frozen['cases'].items():
            hits, rules = study.instructions(case)
            self.assertEqual(hits, spec['hits'])
            self.assertEqual(rules['draft'], spec['draft'])
            self.assertEqual(rules['matched'] == rules['draft'], case == 'control')
            self.assertTrue(rules['generic'].endswith(study.preflight.advice({'general': {'language': 'en'}})))

    @unittest.skipUnless(CACHED, 'requires the history-04 sources')
    def test_answer_is_data(self):
        target = study.source('optional', 'target')
        checks = study.grade('optional', '```python\n' + target + '\n```')
        self.assertEqual(checks, dict(code_only=False, change=True, preserved=True))
        self.assertFalse(study.grade('optional', target.replace('id: str', 'id: int'))['preserved'])
        self.assertFalse(study.grade('optional', 'raise RuntimeError()')['change'])

    @unittest.skipUnless(CACHED, 'requires the history-04 sources')
    def test_offline_cycle(self):
        def fake(request, *args):
            case = next(k for k, task in study.TASKS.items() if request.startswith(task))
            answer = study.source(case, 'target')
            return dict(answer=answer, response=study.agent.digest(answer), request=study.agent.digest(request))
        with tempfile.TemporaryDirectory() as tmp, patch.object(study.agent, 'ask', fake), patch.object(study, 'codex', fake):
            # Exercise today's detector in a mock run only. Keep the historical
            # plan immutable and require identical hits, advice and request hashes.
            root = Path(tmp)
            frozen = json.loads(study.PLAN.read_text())
            current = study.plan()
            frozen['hashes']['preflight.py'] = current['hashes']['preflight.py']
            self.assertEqual(current, frozen)
            mock_plan = root / 'mock-plan.json'
            mock_plan.write_text(json.dumps(current))
            override = patch.object(study, 'PLAN', mock_plan)
            override.start()
            self.addCleanup(override.stop)
            for cli in study.TOOLS:
                study.execute(root, cli)
                with self.assertRaises(FileExistsError):
                    study.execute(root, cli)
            study.execute(root)
            rows = json.loads((root / 'evidence.json').read_text())['trials']
            self.assertTrue(all(all(t['checks'].values()) for t in rows))
            path = root / 'codex/remove-draft.json'
            path.write_text(json.dumps(dict(json.loads(path.read_text()), answer='changed')))
            with self.assertRaisesRegex(ValueError, 'digest'):
                study.execute(root)

    def test_published_comparison(self):
        import evidence
        self.assertEqual(list(evidence.transfer_results()), [
            ('claude', 'regression', ['optional/code_only']), ('codex', 'no advantage', [])])
