import io
import json
from contextlib import redirect_stdout
from unittest.mock import patch

from helpers import TsumugiTestCase
from tsumugi.cli import main
from tsumugi.preflight import check, conflicts


class PreflightTest(TsumugiTestCase):
    def test_change_direction(self):
        text = '- Always use oldFactory()\n- Always use newFactory()\n- Never call oldFactory()'
        for task in ('Replace oldFactory with newFactory', 'oldFactoryを廃止してください'):
            self.assertEqual(conflicts(task, text), [dict(line=1, change='retire')])
        for task in ('Do not remove oldFactory', 'Test oldFactory', 'oldFactoryを廃止しない'):
            self.assertFalse(conflicts(task, text))

    def test_optional_and_ignored(self):
        self.assertTrue(conflicts('リスナーを任意に変更', 'リスナーは必須です'))
        self.assertFalse(conflicts('Remove oldFactory', '# Always use oldFactory\n<!-- Always use oldFactory -->'))

    def test_users_are_warned_about_code_names_only(self):
        (self.repo / 'AGENTS.md').write_text('- Always use the test helpers\n- Always use oldFactory()\n- Run `just` to use recipes\n')
        for task, lines in (('Remove unused test helpers', []), ('Remove the oldFactory helper', [2]),
                            ('Replace just with mise', [3]), ('Rename oldFactory', [])):
            self.assertEqual([h['line'] for h in check(self.repo, task)['conflicts']], lines, task)

    def test_stdin_never_echoed(self):
        (self.repo / 'AGENTS.md').write_text('- Always use oldFactory()\n')
        with patch('sys.stdin', io.StringIO('Drop oldFactory. PRIVATE')), redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(['preflight', '--repo', str(self.repo), '--stdin', '--json']), 0)
        self.assertNotIn('PRIVATE', out.getvalue())
        self.assertEqual(json.loads(out.getvalue())['conflicts'], [
            dict(path='AGENTS.md', line=1, change='retire')])
