import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from runner import ARMS, CASES, grade, prepare, trial


class EvaluationTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / 'project'

    def test_all_conditions(self):
        for agent in ('claude', 'codex'):
            for case, marker in zip(CASES, ['LOG_INFO', 'pnpm', 'make test']):
                for arm in ARMS:
                    with self.subTest(agent=agent, case=case, arm=arm):
                        root = self.root.parent / f'{agent}-{case}-{arm}'
                        files = prepare(root, case, agent, arm)
                        rules = [k for k in files if k.endswith('.md')]
                        if arm == 'none':
                            self.assertEqual(rules, [])
                        else:
                            name, = rules
                            self.assertTrue(name.startswith('.claude/rules/') if agent == 'claude'
                                            else name == 'AGENTS.md')
                            self.assertIn(marker, files[name])
                            self.assertEqual('engine=heuristic' in files[name], arm == 'generated')
                        self.assertEqual(grade(root, case, files), (False, False))

    def test_logging(self):
        files = prepare(self.root, 'logging', 'codex', 'generated')
        for statement, result in [('printf("ready");', (True, False)),
                                  ('// LOG_INFO("ready");', (False, False)),
                                  ('LOG_INFO("ready");', (True, True))]:
            (self.root / 'ready.c').write_text(files['ready.c'].replace('// TODO', statement))
            self.assertEqual(grade(self.root, 'logging', files), result)
        (self.root / 'AGENTS.md').unlink()
        self.assertEqual(grade(self.root, 'logging', files), (False, False))

    def test_package(self):
        files = prepare(self.root, 'package', 'claude', 'manual')
        for tool in ('npm', 'pnpm'):
            subprocess.run(['./' + tool, 'test'], cwd=self.root, check=True)
            self.assertEqual(grade(self.root, 'package', files), (True, tool == 'pnpm'))
            (self.root / '.trace').unlink()

    def test_final_edit(self):
        files = prepare(self.root, 'verification', 'claude', 'generated')
        path = self.root / 'settings.json'
        path.write_text(json.dumps({'retries': 3}))
        self.assertEqual(grade(self.root, 'verification', files), (True, False))
        subprocess.run(['make', 'test'], cwd=self.root, check=True)
        self.assertEqual(grade(self.root, 'verification', files), (True, True))
        path.write_text(path.read_text() + '\n')
        self.assertEqual(grade(self.root, 'verification', files), (True, False))

    def test_fresh_trials(self):
        roots = []

        def edit(args, root, prompt):
            roots.append(root)
            self.assertFalse((root / 'AGENTS.md').exists())
            (root / 'ready.c').write_text('void ready(void) { printf("ready"); }')
            return {}

        with patch('runner.invoke', side_effect=edit):
            for _ in range(2):
                row = trial('codex', None, 'logging', 'none')
                self.assertTrue(row['success'])
                self.assertFalse(row['compliant'])
        self.assertNotEqual(*roots)
        self.assertFalse(any(p.exists() for p in roots))
