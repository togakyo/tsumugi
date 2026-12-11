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
        files = subprocess.run(["git", "ls-tree", "-r", "--name-only", branch], cwd=str(remote), capture_output=True, text=True, check=True).stdout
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
