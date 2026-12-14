import io
import json
import time
from contextlib import redirect_stdout
from unittest.mock import patch

from helpers import TsumugiTestCase
from tsumugi import paths
from tsumugi.cli import main
from tsumugi.handoff import handoff
from tsumugi.pipeline import save_proposals
from tsumugi.proposals import Proposal
from tsumugi.service import ProjectIndex, ReadService
from tsumugi.store import Store


class OverviewTest(TsumugiTestCase):
    def setUp(self):
        super().setUp()
        self.register()
        self.work = paths.repo_work_dir(self.repo)
        self.ready = Proposal('instruction', 'check inputs', 'inputs', '- validate',
                              evidence=['s-first', 's-next'], confidence=.8)
        self.report = Proposal('harness', 'inspect logs', 'logs', 'notes')
        self.other = Proposal('skill', 'format', 'format', 'format code')
        self.save()

    def save(self):
        save_proposals(self.repo, [self.report, self.other, self.ready], 'heuristic')
        (self.work / 'signals.json').write_text(json.dumps({'signals': [
            {'id': 's-first', 'count': 4, 'sessions': ['private-a', 'private-b']},
            {'id': 's-next', 'count': 3, 'sessions': ['private-b', 'private-c']},
        ]}))

    def record(self, age, source='codex-log'):
        store = Store()
        try:
            store.insert_events([dict(repo=str(self.repo), ts=time.time() - age, session_id='local',
                                      event='prompt', text='PRIVATE_PROMPT', source=source)])
        finally:
            store.close()

    def test_priorities_and_no_double_count(self):
        service = ReadService(self.repo)
        rows = service.list()
        self.assertEqual([r['priority'] for r in rows], ['推奨', '要検討', '参考情報'])
        self.assertEqual(rows[0]['occurrences'], 4)
        self.assertEqual(rows[0]['session_count'], 3)
        self.assertEqual(service.show(self.ready.id)['priority'], '推奨')
        index = ProjectIndex().overview()
        self.assertEqual([r['id'] for r in index['recommended']], [self.ready.id])
        self.assertNotIn('private-a', json.dumps(index))
        target = self.repo / '.github/instructions/inputs.instructions.md'
        target.parent.mkdir(parents=True)
        target.write_text('existing')
        self.assertEqual(ProjectIndex().overview()['recommended'], [])

    def test_risk_and_rejection_override_counts(self):
        self.ready.risk = 'high'
        self.save()
        self.assertEqual(ProjectIndex().overview()['recommended'], [])
        self.assertEqual(main(['reject', self.ready.id, '--repo', str(self.repo)]), 0)
        self.assertEqual(ReadService(self.repo).show(self.ready.id)['priority'], '参考情報')

    def test_low_confidence_has_separate_review_queue(self):
        self.ready.confidence = .35
        self.save()
        index = ProjectIndex().overview()
        self.assertEqual(index['recommended'], [])
        self.assertEqual([r['id'] for r in index['review']], [self.ready.id])

    def test_diagnosis_distinguishes_old_and_absent_input(self):
        service = ReadService(self.repo)
        self.assertEqual(service.overview()['health'], '未確認')
        self.record(9 * 86400)
        self.assertEqual(service.overview()['health'], '最近の記録なし')
        self.record(1, 'hook')
        self.assertEqual(service.overview()['health'], '受信済み')

    def test_bad_project_is_isolated_and_status_skips_ingestion(self):
        bad = self.make_repo(self.tmp / 'bad')
        self.register(bad)
        (paths.repo_work_dir(bad) / 'proposals.json').write_text('broken')
        missing = self.tmp / 'missing'
        self.register(missing)
        with patch('tsumugi.cli.ingest_all', side_effect=AssertionError), redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(['status', '--all-projects', '--json']), 0)
        projects = json.loads(out.getvalue())['projects']
        self.assertEqual([p['repo'] for p in projects if p['available']], [str(self.repo)])
        self.assertEqual(len(projects), 3)
        self.assertFalse(missing.exists())

    def test_handoff_is_explicit_masked_and_preserves_previous_file(self):
        self.record(1)
        (self.repo / 'README.md').write_text('PRIVATE_CHANGE')
        (self.repo / 'private-name.txt').write_text('PRIVATE_CHANGE')
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(['handoff', '--repo', str(self.repo), '--goal', 'local only',
                                   '--decision', 'no fees', '--next', 'review', '--result',
                                   'token=secret123 https://example.invalid/abc', '--stdout']), 0)
        text = out.getvalue()
        for item in ('local only', 'no fees', 'review', '変更 1 件', 'tsumugi show', 'REDACTED'):
            self.assertIn(item, text)
        for item in ('PRIVATE_PROMPT', 'PRIVATE_CHANGE', 'private-name', 'secret123', 'example.invalid'):
            self.assertNotIn(item, text)
        target = self.work / 'HANDOFF.md'
        self.assertFalse(target.exists())
        self.assertEqual(handoff(self.repo), str(target))
        self.assertEqual(target.stat().st_mode & 0o777, 0o600)
        target.write_text('manual notes')
        self.assertNotEqual(handoff(self.repo), str(target))
        self.assertEqual(target.read_text(), 'manual notes')

    def test_handoff_never_follows_symlink(self):
        external = self.tmp / 'external'
        (self.work / 'HANDOFF.md').symlink_to(external)
        handoff(self.repo)
        self.assertFalse(external.exists())
