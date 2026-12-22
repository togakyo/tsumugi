import io
import json
import time
from contextlib import redirect_stdout
from pathlib import Path

from helpers import TsumugiTestCase
from tsumugi.cli import main
from tsumugi.config import load_config
from tsumugi.service import ReadService
from tsumugi.store import Store
from tsumugi.worklog import lines, recent

TOKEN = 'ghp_' + 'A' * 36


class WorklogTest(TsumugiTestCase):
    def setUp(self):
        super().setUp()
        self.register()
        self.store = Store()
        self.addCleanup(self.store.close)
        self.now = time.time()
        self.cfg = load_config(self.repo)

    def add(self, sid, minutes, event, source='hook', fmt='snake', **fields):
        self.store.insert_events([dict(repo=str(self.repo), session_id=sid, ts=self.now - 3600 + minutes * 60,
                                       event=event, source=source, format=fmt, **fields)])

    def edit(self, sid, minutes, rel):
        self.add(sid, minutes, 'tool_post', tool_name='Edit', tool_input=json.dumps({'file_path': str(self.repo / rel)}),
                 tool_result='ok')

    def run_command(self, sid, minutes, command, ok=True):
        self.add(sid, minutes, 'tool_post' if ok else 'tool_fail', tool_name='Bash', tool_input=json.dumps({'command': command}),
                 tool_result='ok' if ok else 'make: *** No rule to make target')

    def session(self):
        self.add('older', -600, 'prompt', source='codex-log', fmt='codex', text='READMEを直して')
        self.add('last', 0, 'prompt', text='decoder の不具合を直して。秘密の相談内容')
        self.edit('last', 1, 'src/a.py')
        self.edit('last', 2, 'src/a.py')
        self.edit('last', 3, 'src/b.py')
        self.run_command('last', 4, 'make test', ok=False)
        self.run_command('last', 5, 'make test', ok=False)
        self.run_command('last', 6, f'ctest --test-dir build  # {TOKEN}')
        self.add('last', 7, 'prompt', text='続けて')
        self.edit('last', 8, 'src/a.py')

    def test_last_session_from_metadata_only(self):
        self.session()
        work = recent(self.store, self.repo, self.cfg, self.now)
        s = work['session']
        self.assertEqual((s['agent'], s['prompts'], s['edits']), ('claude', 1, 4))  # "続けて" is not a request
        self.assertEqual(work['today'], {'claude': 1, 'codex': 1})
        self.assertEqual(work['files'], [dict(path='src/a.py', count=3), dict(path='src/b.py', count=1)])
        self.assertEqual(work['verification']['status'], 'stale')  # edited again after the passing ctest
        self.assertNotIn(TOKEN, work['verification']['command'])
        self.assertEqual(work['failing'], [dict(command='make test', count=2)])
        self.assertNotIn('changes', work)  # uncommitted file names stay out (test_overview)
        text = '\n'.join(lines(work, self.cfg))
        self.assertIn('- 編集したファイル: `src/a.py`（3回）, `src/b.py`', text)
        self.assertIn('- 失敗したまま終わったコマンド: `make test`（2回）', text)
        self.assertIn('の後に編集があります', text)
        for private in ('秘密の相談内容', 'last', 'older', TOKEN):
            self.assertNotIn(private, text)

    def test_each_verification_state(self):
        self.edit('s', 0, 'src/a.py')
        self.assertEqual(recent(self.store, self.repo, self.cfg, self.now)['verification']['status'], 'missing')
        self.run_command('s', 1, 'make test', ok=False)
        self.assertEqual(recent(self.store, self.repo, self.cfg, self.now)['verification']['status'], 'failed')
        self.run_command('s', 2, 'make test')
        work = recent(self.store, self.repo, self.cfg, self.now)
        self.assertEqual((work['verification']['status'], work['failing']), ('passed', []))  # fixed by the later run
        self.assertIn('✓ passed `make test`', '\n'.join(lines(work, {'general': {'language': 'en'}})))

    def test_nothing_recorded_and_the_handoff(self):
        self.assertIn('- 直近14日間の作業記録はありません。', lines(recent(self.store, self.repo, self.cfg, self.now), self.cfg))
        self.session()
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(['handoff', '--stdout', '--repo', str(self.repo)]), 0)
        text = out.getvalue()
        section = text.split('## 直近の作業（保存済みの記録から）\n\n', 1)[1].split('\n\n## ', 1)[0]
        self.assertTrue(section.startswith('- 最後のセッション: '))
        self.assertIn('· Claude Code · 入力 1 件 · 編集 4 回', section)
        self.assertNotIn('秘密の相談内容', text)
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(['handoff', '--stdout', '--lang', 'en', '--repo', str(self.repo)]), 0)
        self.assertIn('## Recent work (from saved records)\n\n- Last session: ', out.getvalue())
        self.assertEqual(ReadService(self.repo).recent_work()['files'][0]['path'], 'src/a.py')
        script = (Path(__file__).resolve().parents[1] / 'src/tsumugi/dashboard/static/app.js').read_text()
        self.assertIn("const w=await api('work');", script)
