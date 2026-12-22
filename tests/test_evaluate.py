import io
import json
import os
import time
from contextlib import redirect_stdout
from pathlib import Path

from helpers import TsumugiTestCase
from tsumugi import evaluate, paths
from tsumugi.actions import perform
from tsumugi.cli import main
from tsumugi.pipeline import save_proposals
from tsumugi.proposals import Proposal
from tsumugi.service import ReadService
from tsumugi.store import Store

DAY = 86400
RULE = 'printfじゃなくてログはLOG_INFOマクロを使って。'


def signal(sid, kind, sessions, **data):
    return dict(id=sid, kind=kind, title=sid, summary='', count=3, sessions=sessions, evidence=[], data=data)


class EvaluateTest(TsumugiTestCase):
    def setUp(self):
        super().setUp()
        self.register()
        self.service = ReadService(self.repo)
        self.store = Store()
        self.addCleanup(self.store.close)
        self.now = time.time()
        self.log_rule = Proposal('instruction', 'Use LOG_INFO', 'log-info', '- printf ではなく LOG_INFO を使う。',
                                 evidence=['s-log'], confidence=.8)
        self.push = Proposal('instruction', 'No push', 'no-push', '- Do not run `git push`; ask a person.',
                             evidence=['s-push'], confidence=.8)
        self.design = Proposal('instruction', 'Initial design', 'design', '- Follow the design notes.', confidence=.8)
        self.repeat = Proposal('skill', 'Build', 'build', 'Run the build.', evidence=['s-cmd'], confidence=.8)
        save_proposals(self.repo, [self.log_rule, self.push, self.design, self.repeat], 'heuristic')
        self.signals([signal('s-log', 'correction', ['c1', 'c2', 'c3'], rule=RULE, variants=[RULE]),
                      signal('s-push', 'permission_friction', ['p1', 'p2'], key='git push'),
                      signal('s-cmd', 'command_recurrence', ['p1', 'p2'])])
        self.claude(['c1', 'c2', 'c3'], self.now - 2 * DAY)
        self.copilot(['p1', 'p2'], self.now - DAY)

    def signals(self, items, generated=None):
        (paths.repo_work_dir(self.repo) / 'signals.json').write_text(
            json.dumps({'generated': generated or self.now, 'signals': items}))

    def events(self, rows):
        self.store.insert_events([dict(dict(repo=str(self.repo), event='prompt', text='続けて'), **r) for r in rows])

    def claude(self, ids, ts, text=RULE):
        self.events([dict(session_id=s, ts=ts + n * 600, source='claude-code-log', text=text) for n, s in enumerate(ids)])

    def copilot(self, ids, ts):
        self.events([dict(session_id=s, ts=ts + n * 600, source='hook', format='camel') for n, s in enumerate(ids)])

    def rows(self):
        return {r['id']: r for r in self.service.list()}

    def check(self, evaluation, name):
        return next((c for c in evaluation['checks'] if c['check'] == name), None)

    def test_agents_come_from_the_kind_of_record(self):
        transcript = str(Path(os.environ['CLAUDE_CONFIG_DIR']) / 'projects' / 'x' / 'k3.jsonl')
        self.events([dict(session_id='k1', ts=self.now, source='hook', format='snake', event='tool_post', tool_name='Bash'),
                     dict(session_id='k2', ts=self.now, source='hook', format='snake', event='tool_post', tool_name='run_in_terminal'),
                     dict(session_id='k3', ts=self.now, source='hook', format='snake', event='tool_post', tool_name='mcp__x__y',
                          extra=dict(transcript_path=transcript)),
                     dict(session_id='k4', ts=self.now, source='codex-log'),
                     dict(session_id='k5', ts=self.now, source='hook'),
                     dict(session_id='k6', ts=self.now, source='github', event='review_comment')])
        found = evaluate.sessions(self.store, self.repo)
        self.assertEqual({k: found[k]['agent'] for k in ('k1', 'k2', 'k3', 'k4', 'k5', 'k6', 'c1', 'p1')},
                         dict(k1='claude', k2='copilot', k3='claude', k4='codex', k5=None, k6=None, c1='claude', p1='copilot'))
        self.assertEqual([k for k, s in found.items() if s['review']], ['k6'])

    def test_output_the_evidence_agents_do_not_read(self):
        rows = self.rows()
        log = rows[self.log_rule.id]
        # Only Copilot reads .github/instructions, and the corrections came from Claude Code.
        self.assertEqual(log['evaluation']['verdict'], 'low')
        self.assertEqual(self.check(log['evaluation'], 'reach'),
                         dict(check='reach', level='low', basis='evidence', readers=['copilot'], agents={'claude': 3},
                              missed=['claude'], add=['claude']))
        self.assertEqual((log['priority'], log['reason']), ('要検討', '記録のあるエージェントは出力先を読まない'))
        push = rows[self.push.id]
        self.assertEqual((push['evaluation']['verdict'], push['priority']), ('ok', '推奨'))
        # No evidence of its own: who works in this project. Codex and Claude Code would miss it.
        design = self.check(rows[self.design.id]['evaluation'], 'reach')
        self.assertEqual((design['basis'], design['level'], design['missed']), ('project', 'check', ['claude']))
        # Some of the evidence reaches Copilot: worth a look, still recommended.
        self.copilot(['c4'], self.now - DAY)
        self.signals([signal('s-log', 'correction', ['c1', 'c2', 'c4'], rule=RULE, variants=[RULE]),
                      signal('s-push', 'permission_friction', ['p1', 'p2'], key='git push')])
        log = self.rows()[self.log_rule.id]
        self.assertEqual((log['evaluation']['verdict'], log['priority']), ('check', '推奨'))
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(['show', self.log_rule.id, '--repo', str(self.repo)]), 0)
        self.assertIn('事前評価: △ 確認が必要', out.getvalue())
        self.assertIn('△ 出力先を読むのは Copilot だけです。根拠は Claude Code 2 セッション・Copilot 1 セッションで、'
                      'Claude Code には届きません。出力先は .tsumugi/config.toml の [outputs] agents で選べます（"claude" を追加）。', out.getvalue())

    def test_a_signal_that_stopped_occurring(self):
        self.store.conn.execute('DELETE FROM events')
        self.store.conn.commit()
        self.copilot(['p1', 'p2'], self.now - 20 * DAY)
        self.copilot(['n1', 'n2', 'n3', 'n4'], self.now - 10 * DAY)
        push = self.rows()[self.push.id]
        self.assertEqual(self.check(push['evaluation'], 'recent'), dict(check='recent', level='ok', later=4, days=19))
        self.assertEqual(push['priority'], '推奨')  # four later sessions: too few to tell
        self.copilot(['n5'], self.now - 9 * DAY)
        push = self.rows()[self.push.id]
        self.assertEqual(self.check(push['evaluation'], 'recent')['level'], 'low')
        self.assertEqual((push['priority'], push['reason']), ('要検討', '最近のセッションでは発生していない'))
        # Sessions after the last analysis were never checked for the signal.
        self.signals([signal('s-push', 'permission_friction', ['p1', 'p2'], key='git push')], generated=self.now - 15 * DAY)
        self.assertEqual(self.check(self.rows()[self.push.id]['evaluation'], 'recent')['level'], 'ok')
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(['show', self.push.id, '--lang', 'en', '--repo', str(self.repo)]), 0)
        self.assertIn('✓ Last seen 19 days ago.', out.getvalue())

    def test_existing_copies_and_their_readers(self):
        (self.repo / '.claude' / 'rules').mkdir(parents=True)
        (self.repo / '.claude' / 'rules' / 'git.md').write_text('- Do not run `git push`; ask a person.\n')
        covered = self.check(self.rows()[self.push.id]['evaluation'], 'covered')
        self.assertEqual(covered, dict(check='covered', level='check', count=1))  # Claude Code's copy; Copilot never reads it
        (self.repo / '.github').mkdir()
        (self.repo / '.github' / 'copilot-instructions.md').write_text('- Do not run `git push`; ask a person.\n')
        push = self.rows()[self.push.id]
        self.assertEqual(self.check(push['evaluation'], 'covered'), dict(check='covered', level='low', count=2))
        self.assertEqual(push['evaluation']['verdict'], 'low')
        copilot = Path(os.environ['COPILOT_HOME'])
        (self.repo / '.github' / 'copilot-instructions.md').unlink()
        copilot.mkdir(parents=True)
        (copilot / 'copilot-instructions.md').write_text('- Do not run `git push`; ask a person.\n')
        self.assertEqual(self.check(self.rows()[self.push.id]['evaluation'], 'covered')['level'], 'low')  # user level

    def test_details_add_cost_baseline_and_earlier_results(self):
        (self.repo / 'AGENTS.md').write_text('- Keep commits small.\n')
        detail = self.service.show(self.push.id)['evaluation']
        cost = self.check(detail, 'cost')
        self.assertEqual((cost['level'], cost['agents'], cost['limit']), ('info', ['copilot'], 5000))
        self.assertGreater(cost['tokens'], 0)
        self.assertGreater(cost['total'], 0)  # AGENTS.md, which Copilot also reads
        self.assertEqual(self.check(self.service.show(self.design.id)['evaluation'], 'unmeasured')['reason'], 'no_signal')
        self.assertEqual(self.check(self.service.show(self.repeat.id)['evaluation'], 'unmeasured')['reason'], 'kind')
        self.assertIsNone(self.check(self.service.show(self.repeat.id)['evaluation'], 'cost'))  # skills load on demand
        baseline = self.check(self.service.show(self.log_rule.id)['evaluation'], 'baseline')
        self.assertEqual((baseline['count'], baseline['base'], baseline['unit'], baseline['sessions'], baseline['sufficient']),
                         (3, 3, 'prompts', 5, True))  # prompts that only say continue are not counted
        # An earlier rule for the same correction did not help: say so before stacking another one.
        old = Proposal('instruction', 'Old wording', 'old-wording', '- LOG_INFO を使うこと。', evidence=['s-log'], confidence=.8)
        save_proposals(self.repo, [self.log_rule, self.push, self.design, self.repeat, old], 'heuristic')
        rev = self.service.show(old.id)['revision']
        perform(self.service, 'accept', old.id, rev)
        op = perform(self.service, 'apply', old.id, rev)['deployment']
        pivot = self.now - 10 * DAY
        self.store.conn.execute('UPDATE deployments SET ts=? WHERE id=?', (pivot, op))
        self.store.conn.execute('DELETE FROM events')
        self.store.conn.commit()
        for side in (-5 * DAY, 2 * DAY):
            self.claude([f'x{side}-{n}' for n in range(4)], pivot + side)
            self.claude([f'y{side}-{n}' for n in range(2)], pivot + side + 3600, text='READMEを更新して')
        detail = self.service.show(self.log_rule.id)['evaluation']
        self.assertEqual(self.check(detail, 'previous')['proposal'], old.id)
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(['show', self.log_rule.id, '--repo', str(self.repo)]), 0)
        self.assertIn(f'△ 同じシグナルで以前に適用した提案（{old.id}、', out.getvalue())

    def test_cli_and_dashboard(self):
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(['show', self.log_rule.id, '--repo', str(self.repo)]), 0)
        text = out.getvalue()
        self.assertIn('事前評価: ⚠ 効果が薄い可能性', text)
        self.assertIn('⚠ 出力先を読むのは Copilot だけです。根拠は Claude Code 3 セッションで、Claude Code には届きません。', text)
        self.assertIn('· 適用後の効果を測定できます。比較の基準（直近14日）: 同じ指摘 3/3 プロンプト · 5 セッション', text)
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(['show', self.log_rule.id, '--json', '--repo', str(self.repo)]), 0)
        self.assertEqual(json.loads(out.getvalue())['evaluation']['verdict'], 'low')
        # Approving stays possible; the finding is repeated once.
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(['accept', self.log_rule.id, '--repo', str(self.repo)]), 0)
        self.assertIn(f'{self.log_rule.id}: accepted', out.getvalue())
        self.assertIn('⚠ 出力先を読むのは Copilot だけです。', out.getvalue())
        self.assertIn(f'tsumugi revoke {self.log_rule.id}', out.getvalue())
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(['accept', self.push.id, '--repo', str(self.repo)]), 0)
        self.assertEqual(out.getvalue().strip(), f'{self.push.id}: accepted')
        # Applied proposals are measured afterwards instead.
        rev = self.service.show(self.push.id)['revision']
        perform(self.service, 'apply', self.push.id, rev)
        self.assertIsNone(self.rows()[self.push.id]['evaluation'])
        script = (Path(__file__).resolve().parents[1] / 'src/tsumugi/dashboard/static/app.js').read_text()
        self.assertIn('function evaluationLines(e)', script)
        self.assertIn('if(p.evaluation)d.append(evaluationBox(p.evaluation));', script)
