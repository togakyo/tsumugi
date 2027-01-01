import io
import json
import time
from contextlib import redirect_stdout
from pathlib import Path

from helpers import TsumugiTestCase
from tsumugi.agentstats import describe
from tsumugi.cli import main
from tsumugi.service import ProjectIndex, ReadService
from tsumugi.store import Store

RULE = 'printfじゃなくてログはLOG_INFOマクロを使って。'


class AgentStatsTest(TsumugiTestCase):
    def setUp(self):
        super().setUp()
        self.register()
        self.store = Store()
        self.addCleanup(self.store.close)
        self.now = time.time()

    def add(self, repo, sid, minutes, event, source, **fields):
        self.store.insert_events([dict(repo=str(repo), session_id=sid, ts=self.now - 86400 + minutes * 60, event=event,
                                       source=source, **fields)])

    def work(self, repo, prefix, source, sessions, verify, fail=0, prompt=RULE, **fields):
        for n in range(sessions):
            sid = f'{prefix}{n}'
            self.add(repo, sid, n * 30, 'prompt', source, text=prompt, **fields)
            self.add(repo, sid, n * 30 + 1, 'prompt', source, text='続けて', **fields)
            self.add(repo, sid, n * 30 + 2, 'tool_post', source, tool_name='Edit',
                     tool_input=json.dumps({'file_path': str(repo / 'src/a.py')}), tool_result='ok', **fields)
            for k in range(4):
                failed = k < fail
                self.add(repo, sid, n * 30 + 3 + k, 'tool_fail' if failed else 'tool_post', source, tool_name='Bash',
                         tool_input=json.dumps({'command': 'make test' if n < verify else 'ls'}),
                         tool_result='make: *** error' if failed else 'ok', **fields)

    def by_agent(self, result):
        return {a['agent']: a for a in result['agents']}

    def test_rates_by_agent_with_their_counts(self):
        self.work(self.repo, 'c', 'claude-code-log', 4, verify=3)
        self.work(self.repo, 'x', 'codex-log', 2, verify=0, fail=3, prompt='READMEを更新して')
        self.work(self.repo, 'p', 'hook', 3, verify=3, format='camel')
        self.add(self.repo, 'pr-1', 0, 'review_comment', 'github', text='Use LOG_INFO.')  # a pull request, not an agent
        found = self.by_agent(ReadService(self.repo).agents())
        self.assertEqual(list(found), ['claude', 'codex', 'copilot'])
        claude, codex, copilot = found['claude'], found['codex'], found['copilot']
        self.assertEqual((claude['sessions'], claude['prompts'], claude['sources']), (4, 8, {'log': 4 * 7}))
        self.assertEqual(claude['verification'], dict(count=3, base=4, enough=True))
        self.assertEqual(claude['followups'], dict(count=4, base=8, enough=True))
        # The first Claude Code session said it first; the other three and Copilot's three repeat it.
        self.assertEqual(claude['corrections'], dict(count=3, base=4, enough=False))
        self.assertEqual(copilot['corrections']['count'], 3)
        self.assertEqual(codex['failures'], dict(count=6, base=10, enough=True))  # edits are tool calls too
        self.assertEqual(codex['verification'], dict(count=0, base=2, enough=False))
        self.assertEqual([a['reached'] for a in (claude, codex, copilot)], [0, 0, 1])  # default outputs: Copilot only
        text = '\n'.join(describe(ReadService(self.repo).agents()))
        self.assertIn('Claude Code · 4 セッション · 入力 8 件 · 記録: 会話記録 · tsumugi の出力: 届かない', text)
        self.assertIn('  編集後の検証率 75%（3/4 編集セッション）', text)
        self.assertIn('  ツール失敗率 60%（6/10 回）', text)
        self.assertIn('  編集後の検証率 データ不足（0/2 編集セッション）', text)
        self.assertIn('[outputs] agents に "codex" を加えてください。', text)
        self.assertIn('優劣ではなく傾向', text)
        (self.repo / '.tsumugi' / 'config.toml').write_text('[outputs]\nagents = ["claude", "codex"]\n')
        reached = {a['agent']: a['reached'] for a in ReadService(self.repo).agents()['agents']}
        self.assertEqual(reached, {'claude': 1, 'codex': 1, 'copilot': 1})  # Copilot reads AGENTS.md and .claude/skills

    def test_all_projects_and_the_cli(self):
        other = self.make_repo(self.tmp / 'other')
        self.register(other)
        self.work(self.repo, 'c', 'claude-code-log', 2, verify=2)
        self.work(other, 'd', 'claude-code-log', 2, verify=1)
        (other / '.tsumugi').mkdir(exist_ok=True)
        (other / '.tsumugi' / 'config.toml').write_text('[outputs]\nagents = ["claude"]\n')
        total = ProjectIndex().agents()
        claude, = total['agents']
        self.assertEqual((total['projects'], claude['sessions'], claude['verification']['count'], claude['reached']), (2, 4, 3, 1))
        # Weeks are added across projects: each session has one task and one "続けて".
        self.assertEqual([sum(w[k] for w in claude['weeks']) for k in ('prompts', 'continue', 'verify', 'vcs')], [8, 4, 0, 0])
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(['agents', '--all-projects']), 0)
        self.assertIn('エージェント別の傾向（直近30日・登録 2 プロジェクト）', out.getvalue())
        self.assertIn('tsumugi の出力が届く: 1/2 プロジェクト', out.getvalue())
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(['agents', '--json', '--days', '7', '--lang', 'en', '--repo', str(self.repo)]), 0)
        data = json.loads(out.getvalue())
        self.assertEqual((data['days'], data['agents'][0]['agent']), (7, 'claude'))
        weeks = data['agents'][0]['weeks']
        self.assertEqual((sum(w['prompts'] for w in weeks), sum(w['continue'] for w in weeks)), (4, 2))
        self.assertEqual(sorted(weeks[0]), ['complete', 'continue', 'prompts', 'vcs', 'verify', 'week'])
        self.assertNotIn('c0', out.getvalue())  # no session IDs
        self.assertEqual(main(['agents', '--days', '0', '--repo', str(self.repo)]), 1)
        with redirect_stdout(io.StringIO()) as out:
            main(['agents', '--days', '1', '--lang', 'en', '--repo', str(other)])
        self.assertIn('Tendencies by agent (last 1 days, this project)', out.getvalue())
        script = (Path(__file__).resolve().parents[1] / 'src/tsumugi/dashboard/static/app.js').read_text()
        self.assertIn("const a=await api('agents');", script)

    def test_no_work_recorded(self):
        result = ReadService(self.repo).agents()
        self.assertEqual(result['agents'], [])
        self.assertIn('  この期間の作業記録はありません。', describe(result))
