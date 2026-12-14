from contextlib import redirect_stdout, redirect_stderr
import io
from unittest.mock import patch

from helpers import TsumugiTestCase
from tsumugi import paths
from tsumugi.cli import main
from tsumugi.handoff import live, handoff, refresh_live, LIVE_NAME
from tsumugi.pipeline import save_proposals
from tsumugi.proposals import Proposal
from tsumugi.service import ReadService


class LiveHandoffTest(TsumugiTestCase):
    def setUp(self):
        super().setUp()
        self.register()
        self.target = paths.repo_work_dir(self.repo) / LIVE_NAME
        self.p = Proposal('instruction', 'Keep tests', 'keep-tests', '- Run tests')
        save_proposals(self.repo, [self.p], 'heuristic')

    def cli(self, *args):
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            self.assertEqual(main([*args, '--repo', str(self.repo)]), 0, output.getvalue())
        return output.getvalue()

    def test_opt_in_keep_notes_and_stop(self):
        handoff(self.repo, goal='original')
        snapshot = self.target.with_name('HANDOFF.md')
        original = snapshot.read_bytes()
        self.assertFalse(refresh_live(self.repo))
        self.assertFalse(self.target.exists())
        self.cli('handoff', '--auto', '--goal', 'test', '--decision', 'token=abcdef123456')
        self.assertTrue(ReadService(self.repo).overview()['handoff_auto'])
        text = self.target.read_text()
        self.assertNotIn('abcdef123456', text)
        self.assertIn('未承認 1 件', text)
        self.assertEqual(self.target.stat().st_mode & 0o777, 0o600)
        self.target.write_text(text.replace('## 作業目的', '手書きメモ\n## 作業目的'))
        self.cli('accept', self.p.id)
        updated = self.target.read_text()
        self.assertIn('未承認 0 件', updated)
        self.assertIn('手書きメモ', updated)
        self.cli('handoff', '--stop-auto')
        self.cli('revoke', self.p.id)
        self.assertEqual(self.target.read_text(), updated)
        self.cli('handoff', '--auto')
        self.assertIn('未承認 1 件', self.target.read_text())
        self.assertEqual(snapshot.read_bytes(), original)

    def test_existing_files_and_modified_block_are_protected(self):
        self.target.write_text('manual')
        with self.assertRaises(ValueError):
            live(self.repo, enable=True)
        self.assertEqual(self.target.read_text(), 'manual')
        self.target.unlink()
        live(self.repo, enable=True)
        self.target.write_text(self.target.read_text()+'manual\n')
        saved = self.target.read_bytes()
        self.assertIn('更新できません', self.cli('accept', self.p.id))
        self.assertEqual(ReadService(self.repo).show(self.p.id)['review_status'], 'accepted')
        self.assertEqual(self.target.read_bytes(), saved)

    def test_no_symlink_or_implicit_recreation(self):
        external = self.tmp / 'external.md'
        self.target.symlink_to(external)
        with self.assertRaises(ValueError):
            live(self.repo, enable=True)
        self.assertFalse(external.exists())
        self.target.unlink()
        live(self.repo, enable=True)
        self.target.unlink()
        self.assertTrue(refresh_live(self.repo))
        self.assertFalse(self.target.exists())

    def test_no_write_when_unchanged(self):
        live(self.repo, enable=True)
        before = self.target.stat()
        self.assertFalse(refresh_live(self.repo))
        self.assertEqual(self.target.stat().st_ino, before.st_ino)
        with self.assertRaises(ValueError):
            live(self.repo, enable=True, goal='new')

    def test_daemon_refresh_even_when_cycle_is_not_due(self):
        from tsumugi.daemon import run_daemon
        live(self.repo, enable=True)
        (self.repo/'README.md').write_text('PRIVATE_DIFF')
        with patch('tsumugi.daemon.signal.signal'), patch('tsumugi.daemon.run_cycle') as cycle:
            self.assertEqual(run_daemon(once=True, log=lambda _: None), 0)
        cycle.assert_not_called()
        self.assertIn('変更 1 件', self.target.read_text())
        self.assertNotIn('PRIVATE_DIFF', self.target.read_text())
