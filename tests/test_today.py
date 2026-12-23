import io
import json
import time
from contextlib import redirect_stdout

from helpers import TsumugiTestCase
from tsumugi import paths, today
from tsumugi.cli import main
from tsumugi.config import load_config
from tsumugi.pipeline import save_proposals
from tsumugi.proposals import Proposal
from tsumugi.service import ProjectIndex, ReadService
from tsumugi.store import Store

DAY = 86400
QUIET = dict(days=7, events=0, sessions=0, current=dict.fromkeys(today.RATES, 0), previous=dict.fromkeys(today.RATES, 0))


def row(pid, priority='推奨', recent=0, sessions=3):
    return dict(id=pid, title=pid, priority=priority, reason='', review_status='pending', recent_sessions=recent,
                session_count=sessions, occurrences=sessions)


def deployed(pid, verdict, ts):
    side = dict(count=1, base=10, unit='prompts', sessions=3)
    return dict(deployment='d-' + pid, ts=ts, seconds=7 * DAY, proposal=pid, title=pid, kind='instruction',
                signal='correction', verdict=verdict, before=side, after=side)


def audit(*findings, savings=0):
    return dict(findings=list(findings), savings=savings)


class BuildTest(TsumugiTestCase):
    def test_one_slot_is_kept_for_upkeep(self):
        rows = [row('a'), row('b'), row('c'), row('ref', '参考情報'), row('none', sessions=0)]
        recurrence = [deployed('old', 'not_improving', 1), deployed('new', 'not_improving', 2), deployed('ok', 'improving', 3)]
        result = today.build(rows, QUIET, recurrence, audit(dict(kind='duplicate', cross_agent=False), savings=40))
        self.assertEqual([(x['kind'], x['id']) for x in result['actions']], [('proposal', 'a'), ('proposal', 'b'), ('revise', 'new')])
        self.assertEqual(result['more'], 3)  # c, the older revision and the cleanup; reference and evidence-free rows never count
        self.assertEqual([r['proposal'] for r in result['results']], ['ok'])
        self.assertEqual((result['deployed'], result['measured'], result['improving']), (3, 3, 1))
        only_upkeep = today.build([], QUIET, [], audit(dict(kind='dead_path'), dict(kind='stale_command')))
        self.assertEqual(only_upkeep['actions'], [dict(kind='cleanup', id='', topic='stale', conflicts=0, duplicates=0, stale=2, savings=0)])

    def test_cleanup_skips_findings_that_may_be_deliberate(self):
        for findings in ([dict(kind='long')], [dict(kind='dead_scope')], [dict(kind='no_scope')],
                         [dict(kind='duplicate', cross_agent=True)]):
            self.assertIsNone(today._cleanup(audit(*findings)), findings)
        self.assertEqual(today._cleanup(audit(dict(kind='conflict', cross_agent=True), dict(kind='duplicate', cross_agent=False)))['topic'], 'conflict')
        self.assertIsNone(today._cleanup(None))

    def test_merge_shows_every_projects_first_action_first(self):
        busy = today.build([row('a1', recent=4), row('a2', recent=3), row('a3', recent=2)], QUIET, [], None)
        quiet = today.build([], dict(QUIET, events=5, current=dict(QUIET['current'], edited=2, verified=1)), [],
                            audit(dict(kind='conflict', cross_agent=False)))
        stale = today.build([row('c1', '要検討', recent=0)], dict(QUIET, events=2), [deployed('x', 'improving', 9)], None)
        merged = today.merge([('k1', 'busy', busy), ('k2', 'quiet', quiet), ('k3', 'stale', stale)])
        self.assertEqual([(x['name'], x['kind']) for x in merged['actions']],
                         [('busy', 'proposal'), ('quiet', 'cleanup'), ('stale', 'proposal'), ('busy', 'proposal'), ('busy', 'proposal')])
        self.assertEqual(merged['actions'][0]['project'], 'k1')
        self.assertEqual((merged['activity']['events'], merged['activity']['current']['verified']), (7, 1))
        self.assertEqual([(r['name'], r['proposal']) for r in merged['results']], [('stale', 'x')])
        self.assertEqual(merged['more'], 0)


class ServiceTest(TsumugiTestCase):
    def setUp(self):
        super().setUp()
        self.register()
        self.store = Store()
        self.addCleanup(self.store.close)
        self.old = Proposal('instruction', 'old habit', 'old-habit', '- old', evidence=['s-old'], confidence=.8)
        self.new = Proposal('instruction', 'new habit', 'new-habit', '- new', evidence=['s-new'], confidence=.8)
        save_proposals(self.repo, [self.old, self.new], 'heuristic')
        (paths.repo_work_dir(self.repo) / 'signals.json').write_text(json.dumps({'signals': [
            {'id': 's-old', 'count': 6, 'sessions': ['o1', 'o2', 'o3']},
            {'id': 's-new', 'count': 3, 'sessions': ['n1', 'n2']},
        ]}))
        now = time.time()

        def ev(sid, age, tool='Edit', kind='tool_post', command='make test'):
            return dict(repo=str(self.repo), session_id=sid, ts=now - age, event=kind, tool_name=tool,
                        tool_input=json.dumps({'command': command}), source='hook')
        # The last seven days: n1 edits and verifies, n2 edits only and a command fails.
        # The seven days before: o1 edits without verifying. Older records are outside both windows.
        self.store.insert_events([ev('n1', DAY), ev('n1', DAY - 60, 'Bash'), ev('n2', 2 * DAY),
                                  ev('n2', 2 * DAY - 60, 'Bash', 'tool_fail', 'ls'), ev('o1', 9 * DAY),
                                  ev('o2', 30 * DAY)])

    def test_recent_sessions_order_and_activity(self):
        service = ReadService(self.repo)
        rows = service.list()
        # Both are recommended; the one seen this week comes first despite fewer sessions overall.
        self.assertEqual([(r['id'], r['recent_sessions']) for r in rows], [(self.new.id, 2), (self.old.id, 0)])
        result = service.today()
        a = result['activity']
        self.assertEqual((a['events'], a['sessions']), (4, 2))
        self.assertEqual(a['current'], dict(edited=2, verified=1, calls=4, failures=1))  # edits are tool calls too
        self.assertEqual(a['previous'], dict(edited=1, verified=0, calls=1, failures=0))
        self.assertEqual([x['id'] for x in result['actions']], [self.new.id, self.old.id])
        self.assertNotIn('n1', json.dumps(result))  # aggregates only, no session IDs

    def test_rule_cleanup_project_index_api_and_cli(self):
        (self.repo / 'AGENTS.md').write_text('# Rules\n- Run make lint before committing.\n')
        (self.repo / '.github').mkdir()
        (self.repo / '.github/copilot-instructions.md').write_text('# Copilot\n- Run make lint before committing.\n')
        result = ReadService(self.repo).today()
        self.assertEqual(result['actions'][-1]['kind'], 'cleanup')
        self.assertEqual(result['actions'][-1]['topic'], 'duplicate')
        home = ProjectIndex().overview()['today']
        self.assertEqual(home['actions'][0]['name'], self.repo.name)
        self.assertEqual(len(home['actions']), 3)

        from tsumugi.dashboard import create_server
        import threading
        import urllib.request
        server, token = create_server(self.repo)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        request = urllib.request.Request(f'http://127.0.0.1:{server.server_port}/api/today',
                                         headers={'Authorization': 'Bearer ' + token})
        with urllib.request.urlopen(request) as response:
            self.assertEqual([x['kind'] for x in json.load(response)['actions']], ['proposal', 'proposal', 'cleanup'])

        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(main(['today', '--repo', str(self.repo)]), 0)
        text = out.getvalue()
        self.assertIn('今日の改善', text)
        self.assertIn('編集後の検証率 50%（1/2） · その前の7日間 0%（0/1）', text)
        self.assertIn('3. 重複している指示を整理する', text)
        self.assertIn('→ tsumugi audit', text)
        out = io.StringIO()
        with redirect_stdout(out):
            main(['today', '--lang', 'en', '--json', '--repo', str(self.repo)])
        self.assertEqual(json.loads(out.getvalue())['days'], 7)

    def test_describe_results_and_revisions(self):
        cfg = load_config(self.repo)
        result = today.build([], QUIET, [deployed('p-1', 'improving', 2), deployed('p-2', 'not_improving', 1)], None)
        text = '\n'.join(today.describe(result, cfg))
        self.assertIn('1. 効果が見えない指示を見直す: p-2 (p-2)', text)
        self.assertIn('✓ p-1: 同じ指摘 1/10 プロンプト → 1/10 プロンプト', text)
        self.assertIn('原因は断定できません', text)
        incomplete = '\n'.join(today.describe(today.build([], QUIET, [], None), cfg))
        self.assertIn('一部未完了', incomplete)
        self.assertNotIn('今すぐ確認したい提案や整理はありません。', incomplete)
        nothing = '\n'.join(today.describe(today.build([], QUIET, [deployed('p-3', 'insufficient', 1)], audit()), cfg))
        self.assertIn('今すぐ確認したい提案や整理はありません。', nothing)
        self.assertIn('適用 1 件のうち、改善傾向を確認できたものはまだありません。', nothing)

    def test_a_failing_measurement_keeps_the_project_listed(self):
        from unittest.mock import patch
        with patch('tsumugi.recurrence.measure', side_effect=ValueError('broken')):
            index = ProjectIndex().overview()
        project, = index['projects']
        self.assertTrue(project['available'])
        self.assertEqual(index['today']['actions'], [])
