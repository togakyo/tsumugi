import io
from contextlib import redirect_stdout
from unittest.mock import patch

from helpers import TsumugiTestCase
from tsumugi import hooks, paths
from tsumugi.cli import main
from tsumugi.diagnostics import check_capture
from tsumugi.pipeline import analyze, report_saved, save_proposals
from tsumugi.proposals import Proposal
from tsumugi.service import ReadService
from tsumugi.store import Store


class DiagnosticsTest(TsumugiTestCase):
    def run_cli(self, *args):
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main([*args, "--repo", str(self.repo)]), 0)
        return out.getvalue()

    def test_self_test_leaves_pending_events_and_database_alone(self):
        self.register()
        hooks.install_claude(self.repo)
        self.feed([("UserPromptSubmit", {"cwd": str(self.repo), "prompt": "pending"})])
        inbox = next(paths.inbox_dir().glob("*.jsonl"))
        before = inbox.read_bytes()
        with patch("tsumugi.cli.ingest_all", side_effect=AssertionError("live ingestion")):
            output = self.run_cli("doctor", "--self-test")
        self.assertIn("[PASS] 一時環境", output)
        self.assertEqual(inbox.read_bytes(), before)
        self.assertFalse(paths.db_path().exists())
        self.assertFalse((self.repo / ".tsumugi").exists())
        self.assertIn("hook経由の受信: 1 件", self.run_cli("doctor"))

    def test_self_test_detects_silent_capture_failure(self):
        with self.assertRaisesRegex(ValueError, "未登録"):
            check_capture(self.repo)
        self.register()
        with patch("tsumugi.diagnostics.subprocess.run"):
            with self.assertRaisesRegex(RuntimeError, "inbox"):
                check_capture(self.repo)

    def test_empty_cycle_preserves_proposals_and_previous_counts(self):
        self.register()
        hooks.install_claude(self.repo)
        proposal = Proposal("instruction", "既存の提案", "logging", "- LOG_INFO")
        saved = save_proposals(self.repo, [proposal], "manual")
        before = saved.read_bytes()
        previous = saved.with_name("previous-signals.json")
        previous.write_text('{"s-old": 3}')
        with patch("tsumugi.pipeline.make_engine", side_effect=AssertionError("engine lookup")):
            for cmd in ["distill", "run"]:
                self.assertIn("変更していません", self.run_cli(cmd))
                self.assertEqual(saved.read_bytes(), before)
                self.assertEqual(previous.read_text(), '{"s-old": 3}')
        self.assertFalse(saved.with_name("out").exists())
        report = saved.with_name("HARNESS_REPORT.md").read_text()
        for expected in ["未評価", "期間: 記録なし", "既存の提案", "収集hooks設定あり",
                         "hookイベント 0 件", "doctor --self-test", "CIでのビルド/テスト"]:
            self.assertIn(expected, report)
        for unexpected in ["収集hooks稼働", "改善した可能性", "良好"]:
            self.assertNotIn(unexpected, report)

    def test_import_is_not_hook_delivery(self):
        self.register()
        store = Store()
        store.insert_events([dict(repo=str(self.repo), event="prompt", source="import", text="imported")])
        self.assertIn("[WARN] hook経由の受信: 0 件", self.run_cli("doctor"))
        self.assertEqual(ReadService(self.repo).overview()["hook_events"], 0)
        self.feed([("UserPromptSubmit", {"cwd": str(self.repo), "prompt": "received"})])
        self.run_cli("doctor")
        self.assertEqual(ReadService(self.repo).overview()["hook_events"], 1)
        analysis = analyze(self.repo, store)
        self.assertEqual(analysis.stats["events"], 2)
        self.assertEqual(analysis.stats["hook_events"], 1)
        report_saved(analysis, store)
        report = (self.repo / ".tsumugi/HARNESS_REPORT.md").read_text()
        self.assertIn("hookイベント 1 件", report)
        self.assertNotIn("分析期間内のイベントは0件", report)

    def test_first_event_without_a_signal_keeps_saved_proposals(self):
        self.register()
        saved = save_proposals(self.repo, [Proposal("instruction", "初期設計", "intro", "- intro")], "manual")
        before = saved.read_bytes()
        self.feed([("UserPromptSubmit", {"cwd": str(self.repo), "prompt": "hello"})])
        self.run_cli("run")
        self.assertEqual(saved.read_bytes(), before)
        report = saved.with_name("HARNESS_REPORT.md").read_text()
        self.assertIn("保存済みの提案", report)
        self.assertIn("hookイベント 1 件", report)
        self.assertIsNotNone(Store().last_run(str(self.repo)))

    def test_cycle_with_signals_keeps_unreviewed_design_proposals(self):
        from tsumugi.config import load_config
        from tsumugi.pipeline import load_proposals

        self.register()
        design = Proposal("instruction", "初期設計", "intro", "- intro", evidence=["AGENTS.md の記述"])
        old = Proposal("skill", "古いシグナルの手順", "old-steps", "- x", evidence=["s-0123abcd"])
        approved = Proposal("skill", "承認済みの手順", "kept-steps", "- y", evidence=["s-89abcdef"])
        vetoed = Proposal("instruction", "却下した設計", "vetoed", "- z", evidence=["メモ"])
        save_proposals(self.repo, [design, old, approved, vetoed], "初期設計")
        self.run_cli("accept", approved.id)
        self.run_cli("reject", vetoed.id)
        self.feed([("UserPromptSubmit", {"cwd": str(self.repo), "prompt": "token ghp_" + "Q" * 36})])
        self.run_cli("run")
        kept, _, _ = load_proposals(self.repo, load_config(self.repo))
        titles = [p.title for p in kept]
        self.assertEqual(titles[:2], ["初期設計", "承認済みの手順"])
        self.assertNotIn("古いシグナルの手順", titles)
        self.assertNotIn("却下した設計", titles)
        self.assertTrue(any("秘密情報" in t for t in titles[2:]))
        self.assertEqual(kept[0].engine, "初期設計")
        self.assertIn("初期設計", self.run_cli("list"))

    def test_session_boundaries_alone_do_not_imply_activity(self):
        self.register()
        self.feed([(kind, {"cwd": str(self.repo), "session_id": "probe"})
                   for kind in ("SessionStart", "SessionEnd")])
        work = paths.repo_work_dir(self.repo)
        (work / "previous-signals.json").write_text('{"s-before": 2}')
        self.assertIn("うちプロンプト 0 件", self.run_cli("doctor"))
        self.run_cli("run")
        report = (work / "HARNESS_REPORT.md").read_text()
        self.assertIn("開始・終了のみ", report)
        self.assertNotIn("改善した可能性", report)
        self.assertNotIn("良好", report)
        summary = ReadService(self.repo).overview()
        self.assertEqual((summary["hook_events"], summary["hook_prompts"]), (2, 0))
