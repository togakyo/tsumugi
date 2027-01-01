import json
import subprocess
import unittest
from pathlib import Path

from helpers import TsumugiTestCase


class PipelineTest(TsumugiTestCase):
    def _prepare(self) -> None:
        from tsumugi import hooks
        from tsumugi.demo import sample_payloads

        self.register()
        hooks.install_workspace(self.repo)
        self.feed(sample_payloads(str(self.repo)))

    def test_hooks_install_and_excludes(self) -> None:
        from tsumugi import hooks

        written = hooks.install_workspace(self.repo)
        self.assertIn(".github/hooks/tsumugi-capture.json", written)
        data = json.loads((self.repo / ".github/hooks/tsumugi-capture.json").read_text(encoding="utf-8"))
        self.assertEqual(sorted(data["hooks"]), sorted(hooks.COMMON_EVENTS))
        self.assertIn("-m tsumugi capture --event UserPromptSubmit", data["hooks"]["UserPromptSubmit"][0]["command"])
        exclude = (self.repo / ".git/info/exclude").read_text(encoding="utf-8")
        self.assertIn(".tsumugi/", exclude)
        self.assertEqual(self.git(self.repo, "status", "--porcelain"), "")  # nothing leaks into git
        self.assertTrue(all(ok for _, installed, ok in hooks.status(self.repo) if installed))
        hooks.uninstall(self.repo, "workspace")
        self.assertFalse((self.repo / ".github/hooks/tsumugi-capture.json").exists())

    def test_hook_command_runs_through_shell(self) -> None:
        from tsumugi import hooks, paths

        self.register()
        cmd = hooks.capture_command("UserPromptSubmit")
        payload = json.dumps({"hook_event_name": "UserPromptSubmit", "session_id": "x", "cwd": str(self.repo), "prompt": "テスト"})
        proc = subprocess.run(["sh", "-c", cmd], input=payload, text=True, capture_output=True, cwd=str(self.repo))
        self.assertEqual((proc.returncode, proc.stdout), (0, ""))
        lines = "".join(p.read_text(encoding="utf-8") for p in paths.inbox_dir().glob("*.jsonl"))
        self.assertIn("テスト", lines)

    def test_run_cycle_stage(self) -> None:
        from tsumugi.ingest import ingest_all
        from tsumugi.pipeline import run_cycle
        from tsumugi.store import Store

        self._prepare()
        store = Store()
        ingest_all(store)
        result = run_cycle(self.repo, store, "heuristic", "stage")
        out = Path(result["dir"])
        self.assertTrue((out / "docs/harness/HARNESS_REPORT.md").exists())
        self.assertTrue(any(f.startswith(".github/instructions/") for f in result["files"]))
        self.assertTrue(any(f.startswith(".github/skills/") for f in result["files"]))
        self.assertFalse(any(f.startswith(".github/workflows/") for f in result["files"]))
        self.assertTrue(result["blocked"])
        self.assertEqual(self.git(self.repo, "status", "--porcelain"), "")  # stage mode never touches the tree
        report = Path(result["report"]).read_text(encoding="utf-8")
        self.assertIn("観点別スコアカード", report)

        # second run: unchanged signals show a trend against the previous run
        result2 = run_cycle(self.repo, store, "heuristic", "stage")
        report2 = Path(result2["report"]).read_text(encoding="utf-8")
        self.assertIn("前回 3 → 今回 3", report2)

    def _file_signal(self, cfg, names, template='Read {}.csv then count errors by status'):
        from tsumugi.signals import extract_signals

        events = [dict(session_id=str(i), ts=1700000000 + i, event='prompt', text=template.format(name))
                  for i, name in enumerate(names)]
        signal, = [s for s in extract_signals(events, cfg)[0] if s.kind == 'recurring_prompt']
        return signal

    def _recurring_analysis(self):
        from tsumugi.pipeline import analyze
        from tsumugi.store import Store

        store = Store()
        analysis = analyze(self.repo, store)
        analysis.signals = [self._file_signal(analysis.cfg, ('east', 'west', 'test'))]
        return store, analysis

    def test_file_task_identity_across_reordering_and_new_inputs(self):
        from tsumugi.pipeline import propose
        from tsumugi.lifecycle import revision

        store, analysis = self._recurring_analysis()
        first, = propose(analysis, store, 'heuristic')[0]
        for names in [('west', 'test', 'east'), ('north', 'south', 'sales')]:
            analysis.signals = [self._file_signal(analysis.cfg, names)]
            current, = propose(analysis, store, 'heuristic')[0]
            self.assertEqual((current.id, current.slug), (first.id, first.slug))
        self.assertNotEqual(revision(first, analysis.cfg), revision(current, analysis.cfg))
        store.set_status_by_id(first.id, 'rejected', str(self.repo))
        analysis.signals = [self._file_signal(analysis.cfg, ('item', 'batch', 'jobs'))]
        self.assertEqual(propose(analysis, store, 'heuristic')[0], [])
        analysis.signals = [self._file_signal(analysis.cfg, ('item', 'batch', 'jobs'),
                                              'Read {}.csv then count errors by date')]
        changed, = propose(analysis, store, 'heuristic')[0]
        self.assertNotEqual(first.slug, changed.slug)

    def test_recurring_target_keeps_existing_identity_and_rejection(self):
        from tsumugi.distill import heuristic_proposal
        from tsumugi.lifecycle import sync
        from tsumugi.pipeline import propose, save_proposals

        store, analysis = self._recurring_analysis()
        old = heuristic_proposal(analysis.signals[0], analysis.cfg)
        old.title_is_example = False
        save_proposals(self.repo, [old], 'heuristic')
        sync(store, self.repo, old, analysis.cfg)
        store.set_status_by_id(old.id, 'accepted', str(self.repo))
        current, = propose(analysis, store, 'heuristic')[0]
        self.assertEqual((current.id, current.slug), (old.id, old.slug))
        self.assertEqual(store.proposal_status(old.fingerprint(), str(self.repo)), 'pending')
        store.set_status_by_id(old.id, 'rejected', str(self.repo))
        self.assertEqual(propose(analysis, store, 'heuristic')[0], [])
        self.assertEqual(len(store.proposals(str(self.repo))), 1)

    def test_legacy_file_task_follows_a_new_representative(self):
        from tsumugi.decisions import reject, restore
        from tsumugi.distill import heuristic_proposal
        from tsumugi.lifecycle import sync
        from tsumugi.pipeline import propose, save_proposals
        from tsumugi.render import target_paths

        store, analysis = self._recurring_analysis()
        old = heuristic_proposal(analysis.signals[0], analysis.cfg)
        old.title_is_example = False
        save_proposals(self.repo, [old], 'heuristic')
        sync(store, self.repo, old, analysis.cfg)
        store.set_status_by_id(old.id, 'accepted', str(self.repo))
        names = ('west', 'test', 'demo', 'more', 'days', 'time', 'east')
        analysis.signals = [self._file_signal(analysis.cfg, names)]
        self.assertNotIn('east.csv', json.dumps(analysis.signals[0].to_dict()))
        current, = propose(analysis, store, 'heuristic')[0]
        self.assertEqual(current.id, old.id)
        self.assertEqual(target_paths(current, analysis.cfg), target_paths(old, analysis.cfg))
        self.assertEqual(current.evidence, [analysis.signals[0].id])
        self.assertEqual(store.proposal_status(old.fingerprint(), str(self.repo)), 'pending')
        reject(store, self.repo, current, analysis.cfg, 'unneeded')
        analysis.signals = [self._file_signal(analysis.cfg, ('test', 'west', 'east'))]
        self.assertEqual(propose(analysis, store, 'heuristic')[0], [])
        restore(store, self.repo, old.id)
        restored, = propose(analysis, store, 'heuristic')[0]
        self.assertEqual(restored.id, old.id)
        self.assertEqual(len(store.proposals(str(self.repo))), 1)

    def test_legacy_file_task_does_not_guess_between_histories(self):
        from tsumugi.distill import heuristic_proposal
        from tsumugi.lifecycle import sync
        from tsumugi.pipeline import propose

        store, analysis = self._recurring_analysis()
        for name in ('east', 'west'):
            old = heuristic_proposal(self._file_signal(analysis.cfg, [name] * 3), analysis.cfg)
            sync(store, self.repo, old, analysis.cfg)
            store.set_status_by_id(old.id, 'rejected', str(self.repo))
        analysis.signals = [self._file_signal(analysis.cfg, ('test', 'east', 'west'))]
        fresh, = propose(analysis, store, 'heuristic')[0]
        self.assertRegex(fresh.slug, r'^csv-task-[a-f0-9]{8}$')
        self.assertEqual(store.proposal_status(fresh.fingerprint(), str(self.repo)), 'pending')

    def test_legacy_file_task_does_not_match_a_truncated_title(self):
        from tsumugi.distill import heuristic_proposal
        from tsumugi.lifecycle import sync
        from tsumugi.pipeline import propose

        store, analysis = self._recurring_analysis()
        template = 'Read {}.csv then count errors by status and return the full report as '
        old = heuristic_proposal(self._file_signal(analysis.cfg, ['east'] * 3, template + 'JSON'), analysis.cfg)
        self.assertTrue(old.title.endswith('…'))
        sync(store, self.repo, old, analysis.cfg)
        store.set_status_by_id(old.id, 'rejected', str(self.repo))
        for names in [('east', 'west', 'test'), ('west', 'east', 'test')]:
            with self.subTest(names=names):
                analysis.signals = [self._file_signal(analysis.cfg, names, template + 'text')]
                fresh, = propose(analysis, store, 'heuristic')[0]
                self.assertRegex(fresh.slug, r'^csv-task-[a-f0-9]{8}$')

    def test_recurring_target_survives_example_window_changes(self):
        from tsumugi.pipeline import propose

        store, analysis = self._recurring_analysis()
        first, = propose(analysis, store, 'heuristic')[0]
        self.assertRegex(first.slug, r'^csv-task-[a-f0-9]{8}$')
        analysis.signals = [self._file_signal(analysis.cfg, ['east'] * 3)]
        again, = propose(analysis, store, 'heuristic')[0]
        self.assertEqual((first.id, first.slug), (again.id, again.slug))
        store.set_status_by_id(first.id, 'rejected', str(self.repo))
        self.assertEqual(propose(analysis, store, 'heuristic')[0], [])

    def test_reject_skips_signal_next_time(self) -> None:
        from tsumugi.cli import main
        from tsumugi.ingest import ingest_all
        from tsumugi.pipeline import run_cycle
        from tsumugi.store import Store

        self._prepare()
        store = Store()
        ingest_all(store)
        first = run_cycle(self.repo, store, "heuristic", "stage")
        target = first["proposals"][0]
        self.assertEqual(main(["reject", target, "--repo", str(self.repo)]), 0)
        second = run_cycle(self.repo, Store(), "heuristic", "stage")
        self.assertNotIn(target, second["proposals"])

    def test_pr_mode_uses_worktree_and_pushes(self) -> None:
        from tsumugi.ingest import ingest_all
        from tsumugi.pipeline import analyze, propose, apply
        from tsumugi.store import Store

        remote = self.tmp / "remote.git"
        subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
        self.git(self.repo, "remote", "add", "origin", str(remote))
        self.git(self.repo, "push", "-q", "origin", "main")
        self._prepare()
        store = Store()
        ingest_all(store)
        analysis = analyze(self.repo, store)
        proposals, _, label = propose(analysis, store, "heuristic")
        result = apply(analysis, store, proposals, label, "pr", publish=True, require_approval=False)
        self.assertEqual(result["pushed"], "yes")
        branch = result["branch"]
        # --git-dir: Git refuses to discover a bare repository when safe.bareRepository is "explicit".
        files = subprocess.run(["git", "--git-dir", str(remote), "ls-tree", "-r", "--name-only", branch], capture_output=True, text=True, check=True).stdout
        self.assertNotIn("docs/harness/HARNESS_REPORT.md", files)
        self.assertIn(".github/instructions/", files)
        self.assertNotIn(".tsumugi/", files)
        self.assertEqual(self.git(self.repo, "rev-parse", "--abbrev-ref", "HEAD"), "main")
        self.assertEqual(self.git(self.repo, "status", "--porcelain"), "")
        self.assertEqual(self.git(self.repo, "worktree", "list").count("\n"), 0)  # temp worktree removed

    def test_write_mode_does_not_overwrite_human_files(self) -> None:
        from tsumugi.ingest import ingest_all
        from tsumugi.pipeline import analyze, apply
        from tsumugi.proposals import Proposal
        from tsumugi.store import Store

        self.register()
        human = self.repo / ".github/instructions/logging.instructions.md"
        human.parent.mkdir(parents=True)
        human.write_text("---\napplyTo: \"**\"\n---\n- 人が書いた指示\n", encoding="utf-8")
        store = Store()
        ingest_all(store)
        analysis = analyze(self.repo, store)
        p = Proposal(kind="instruction", title="ログ", slug="logging", content="- x")
        result = apply(analysis, store, [p], "test", "write", require_approval=False)
        self.assertIn(".github/instructions/logging.instructions.md", result["skipped"])
        self.assertIn("人が書いた指示", human.read_text(encoding="utf-8"))

    def test_daemon_once_runs_when_due(self) -> None:
        from tsumugi.daemon import run_daemon
        from tsumugi.store import Store

        self._prepare()
        cfg_path = self.repo / ".tsumugi" / "config.toml"
        cfg_path.parent.mkdir(parents=True, exist_ok=True)
        cfg_path.write_text('[engine]\nkind = "heuristic"\n[daemon]\nmin_new_prompts = 5\n', encoding="utf-8")
        logs: list[str] = []
        self.assertEqual(run_daemon(once=True, log=logs.append), 0)
        self.assertIsNotNone(Store().last_run(str(self.repo)))
        self.assertTrue(any("提案サイクル" in line for line in logs))
        logs.clear()
        run_daemon(once=True, log=logs.append)  # not due again right away
        self.assertFalse(any("提案サイクル" in line for line in logs))


if __name__ == "__main__":
    unittest.main()
