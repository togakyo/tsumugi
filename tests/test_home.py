"""`tsumugi` with no arguments, from past conversations to an applied instruction, and back out again."""
import io
import json
import os
import re
import sys
import time
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from helpers import TsumugiTestCase
from tsumugi import hooks, language, mirror, paths, state, uninstall
from tsumugi.cli import main
from tsumugi.config import load_config
from tsumugi.signals import Session
from tsumugi.textutil import plain_rule


TASKS = ["ログイン画面のバリデーションを追加", "READMEのインストール手順を更新", "APIのタイムアウトを30秒に", "CSVの読み込みを高速化"]


class Terminal(io.StringIO):
    def isatty(self):
        return True


def stamp(ts):
    return datetime.fromtimestamp(ts, timezone.utc).isoformat().replace("+00:00", "Z")


class HomeCase(TsumugiTestCase):
    def setUp(self):
        super().setUp()
        self._cwd = os.getcwd()
        os.chdir(self.repo)
        self._home = patch.dict(os.environ, {"HOME": str(self.tmp / "user"), "XDG_CONFIG_HOME": str(self.tmp / "xdg")})
        self._home.start()

    def tearDown(self):
        self._home.stop()
        os.chdir(self._cwd)
        super().tearDown()

    def claude_logs(self, count=4):
        folder = self.tmp / "claude/projects" / re.sub(r"[^A-Za-z0-9]", "-", str(self.repo))
        folder.mkdir(parents=True)
        for s in range(count):
            rows, t = [], time.time() - 86400 * (5 - s)
            for i, text in enumerate([TASKS[s], "進めてください", "続けて", "OK"]):
                base = dict(sessionId=f"s{s}", cwd=str(self.repo))
                rows.append(dict(base, type="user", uuid=f"u{s}{i}", timestamp=stamp(t + i * 600), message=dict(role="user", content=text)))
                rows.append(dict(base, type="assistant", uuid=f"a{s}{i}", timestamp=stamp(t + i * 600 + 300),
                                 message=dict(role="assistant", content=[dict(type="text", text="できました。次に進めますか？")])))
            (folder / f"s{s}.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows))

    def cli(self, *args, inputs=(), tty=False, expected=0):
        out = Terminal() if tty else io.StringIO()
        with redirect_stdout(out), redirect_stderr(out), patch.object(sys, "stdin", Terminal() if tty else io.StringIO()), \
                patch("builtins.input", side_effect=[*inputs, EOFError, EOFError]):
            self.assertEqual(main(list(args)), expected, out.getvalue())
        return out.getvalue()


class HomeTest(HomeCase):
    def test_one_command_from_past_conversations_to_an_applied_rule(self):
        self.claude_logs()
        text = self.cli(inputs=("y", "y"), tty=True)
        self.assertIn("あなたの依頼の 75% は「進めて」のような一言でした。", text)
        rule = self.repo / ".claude/rules/keep-going.md"
        self.assertTrue(rule.is_file(), text)  # Claude Code reads this folder, not .github/instructions
        self.assertIn("費用がかかる実行", rule.read_text())
        self.assertFalse((self.repo / ".github").exists())
        self.assertIn("適用の前後を比べ", text)
        self.assertEqual(self.git(self.repo, "status", "--porcelain", "-uall"), "?? .claude/rules/keep-going.md")
        undo = re.search(r"tsumugi undo ([0-9a-f]{32})", text)[1]
        self.cli("undo", undo)
        self.assertFalse(rule.exists())

    def test_looking_or_declining_writes_nothing(self):
        self.claude_logs()
        for kwargs in (dict(), dict(tty=True, inputs=("n",)), dict(tty=True)):
            self.assertIn("75%", self.cli(**kwargs))
            self.assertEqual(paths.load_registry(), [])
            self.assertFalse(paths.registry_path().with_name("tsumugi.db").exists())
            self.assertEqual(sorted(p.name for p in self.repo.iterdir()), [".git", "README.md"])

    def test_edit_later_and_never(self):
        self.claude_logs()
        editor = self.tmp / "editor"
        editor.write_text("#!/bin/sh\nprintf '# 自分で書いた文\\n\\n- 最後まで進める\\n' > \"$1\"\n")
        editor.chmod(0o755)
        with patch.dict(os.environ, {"GIT_EDITOR": str(editor)}):
            text = self.cli(inputs=("y", "x", "d", "e", "y"), tty=True)
        self.assertIn("のどれかを入力", text)
        self.assertIn("自分で書いた文", (self.repo / ".claude/rules/keep-going.md").read_text())

    def test_later_hides_the_proposal_and_never_rejects_it(self):
        self.claude_logs()
        self.assertIn("2 週間後", self.cli(inputs=("y", "l"), tty=True))
        again = self.cli(tty=True)
        self.assertNotIn("1/1", again)
        pid = json.loads(self.cli("list", "--json"))[0]["id"]
        self.cli("restore", pid)
        self.assertIn("もう提案しません", self.cli(inputs=("n",), tty=True))
        self.assertNotIn("1/1", self.cli(tty=True))
        self.assertFalse((self.repo / ".claude/rules").exists())

    def test_a_target_that_appears_meanwhile_is_not_overwritten(self):
        self.claude_logs()
        target = self.repo / ".claude/rules/keep-going.md"

        def answer(_):
            if not target.parent.exists() and paths.load_registry():
                target.parent.mkdir(parents=True)
                target.write_text("mine")
            return "y"
        out = Terminal()
        with redirect_stdout(out), patch.object(sys, "stdin", Terminal()), patch("builtins.input", side_effect=answer):
            self.assertEqual(main([]), 0)
        self.assertIn("書き込めませんでした", out.getvalue())
        self.assertEqual(target.read_text(), "mine")

    def test_without_a_repository_it_prints_help(self):
        os.chdir(self.tmp)
        self.assertIn("引数なしの tsumugi", self.cli())


class OutputTargetTest(HomeCase):
    def test_setup_writes_for_the_chosen_client_and_keeps_existing_settings(self):
        for client, agents in (("claude-code", ["claude"]), ("copilot", ["copilot"]), ("both", ["copilot", "claude"])):
            repo = self.make_repo(self.tmp / client)
            self.cli("setup", "--repo", str(repo), "--client", client, "--yes")
            self.assertEqual(load_config(repo)["outputs"]["agents"], agents)
        repo = self.make_repo(self.tmp / "old")
        self.cli("setup", "--repo", str(repo), "--client", "copilot", "--yes")
        before = (repo / ".tsumugi/config.toml").read_bytes()
        self.assertIn('agents = ["copilot", "claude"]', self.cli("setup", "--repo", str(repo), "--client", "claude-code", "--yes"))
        self.assertEqual((repo / ".tsumugi/config.toml").read_bytes(), before)

    def test_agents_configured_globally_are_kept(self):
        paths.config_dir().mkdir(parents=True)
        (paths.config_dir() / "config.toml").write_text('[outputs]\nagents = ["codex"]\n')
        self.cli("setup", "--client", "claude-code", "--yes")
        self.assertEqual(load_config(self.repo)["outputs"]["agents"], ["codex", "claude"])


class StateTest(HomeCase):
    def test_every_empty_state_names_its_reason_and_next_step(self):
        for command, code in (("run", 1), ("today", 0)):
            self.assertIn("まだ設定していません", self.cli(command, expected=code))
            self.assertFalse((self.repo / ".tsumugi").exists())
        self.cli("setup", "--client", "claude-code", "--yes")
        for command in ("run", "today", "status"):
            self.assertIn("まだ記録がありません", self.cli(command))
        self.claude_logs()
        for command in ("run", "today", "status"):
            self.assertIn("tsumugi import --claude-code", self.cli(command))
        self.cli("import", "--claude-code")
        self.assertIn("前回の分析より後", "\n".join(state.lines({"kind": "analyze"})))
        self.cli("run")
        self.assertIn("進める", self.cli("today"))

    def test_waiting_and_quiet(self):
        from tsumugi.store import Store
        self.register()
        self.feed([("UserPromptSubmit", dict(cwd=str(self.repo), session_id="s", prompt="ログを直して"))])
        store = Store()
        self.addCleanup(store.close)
        self.assertEqual(state.of(store, self.repo)["kind"], "waiting")
        self.cli("run")
        self.assertEqual(state.of(store, self.repo)["kind"], "quiet")


class UninstallTest(HomeCase):
    def test_scoped_uninstall_says_what_still_collects(self):
        self.cli("setup", "--client", "claude-code", "--yes")
        text = self.cli("hooks", "uninstall")
        self.assertIn("削除する hooks はありません", text)
        self.assertIn("まだ記録しています", text)
        self.assertIn("tsumugi uninstall", text)

    def test_removes_everything_that_collects_and_keeps_the_rest(self):
        other = self.make_repo(self.tmp / "other")
        self.cli("setup", "--client", "both", "--yes")
        self.cli("setup", "--repo", str(other), "--client", "claude-code", "--yes")
        hooks.install_user()
        settings = hooks.claude_settings_path(self.repo)
        data = json.loads(settings.read_text())
        data["permissions"] = {"allow": ["Read"]}
        settings.write_text(json.dumps(data))
        # another installation wrote this file
        shared = self.repo / ".github/hooks/tsumugi-capture.json"
        shared.write_text(shared.read_text().replace(sys.executable, "/opt/old/bin/python3"))
        plist = Path(os.environ["HOME"]) / "Library/LaunchAgents" / f"{uninstall.LAUNCHD_LABEL}.plist"
        plist.parent.mkdir(parents=True)
        from tsumugi.cli import launchd_plist
        plist.write_bytes(launchd_plist())
        with patch.object(uninstall, "_stop", return_value=True) as stop:
            self.assertIn("変更していません", self.cli("uninstall", "--dry-run"))
            self.assertIn("変更していません", self.cli("uninstall", inputs=("n",)))
            self.assertTrue(shared.exists() and plist.exists())
            stop.assert_not_called()
            text = self.cli("uninstall", "--yes")
            stop.assert_called_once()
        self.assertFalse(shared.exists() or plist.exists() or hooks.user_hook_path().exists())
        self.assertFalse(hooks.claude_settings_path(other).exists())
        self.assertEqual(json.loads(settings.read_text()), {"permissions": {"allow": ["Read"]}})
        self.assertEqual(paths.load_registry(), [])
        self.assertTrue((self.repo / ".tsumugi/config.toml").exists())
        self.assertIn(str(paths.registry_path().parent), text)
        self.assertIn("外すものはありません", self.cli("uninstall", "--yes"))

    def test_an_edited_hook_or_running_service_is_reported_and_kept(self):
        self.cli("setup", "--client", "both", "--yes")
        edited = self.repo / ".github/hooks/tsumugi-capture.json"
        edited.write_text("mine")
        self.assertIn("外せませんでした", self.cli("uninstall", "--yes", expected=1))
        self.assertEqual(edited.read_text(), "mine")
        self.assertFalse(hooks.claude_settings_path(self.repo).exists())
        self.assertEqual(paths.load_registry(), [str(self.repo)])


class WordingTest(TsumugiTestCase):
    def test_corrections_lose_only_the_words_that_answered_the_agent(self):
        self.assertEqual({t: plain_rule(t) for t in (
            "そうじゃなくて、日付は必ず dayjs を使って。", "No, always use tabs", "No console.log", "Never push to main")},
            {"そうじゃなくて、日付は必ず dayjs を使って。": "日付は必ず dayjs を使って。", "No, always use tabs": "Always use tabs",
             "No console.log": "No console.log", "Never push to main": "Never push to main"})

    def test_mirror_leaves_out_commands_and_small_samples(self):
        few = mirror.measure({"a": Session("a", prompts=[(1.0, "続けて"), (2.0, "/model"), (3.0, "<command-name>/model</command-name>")])})
        self.assertEqual((few["prompts"], few["nudges"]), (1, 1))
        self.assertIn("少なすぎ", mirror.lines(few)[0])
        none = mirror.measure({"a": Session("a", prompts=[(float(i), f"画面{i}の色を直して") for i in range(12)])})
        self.assertIn("ありませんでした", mirror.lines(none)[0])

    def test_mirror_compares_weeks_that_have_enough_requests(self):
        def at(day, hour):  # local time; 7, 14 and 21 December 2026 are Mondays
            return datetime(2026, 12, day, hour).timestamp()

        def week(day, nudges):
            return [(at(day, 9) + i, "続けて" if i < nudges else f"画面{i}の色を直して") for i in range(10)]
        prompts = sorted(week(7, 2) + week(14, 5) + [(at(13, 23), "はい"), (at(21, 1), "コミットして"), (at(21, 2), "/model")])
        m = mirror.measure({"a": Session("a", prompts=prompts)}, days=30, now=at(22, 12))
        self.assertEqual([(w["week"], w["prompts"], w["continue"], w["vcs"], w["complete"]) for w in m["weeks"]],
                         [("2026-12-07", 11, 3, 0, True), ("2026-12-14", 10, 5, 0, True), ("2026-12-21", 1, 0, 1, False)])
        # Sunday night belongs to the week before; the week with one request has no share.
        self.assertIn("  週ごとの続行・承認（月曜からの週）: 12/7 27%（3/11） → 12/14 50%（5/10）", mirror.lines(m))
        cut = mirror.measure({"a": Session("a", prompts=prompts)}, days=10, now=at(22, 12))  # the window starts on 12 December
        self.assertIn("12/7 27%（3/11、途中）", "\n".join(mirror.lines(cut)))
        one = mirror.measure({"a": Session("a", prompts=week(14, 5))}, days=30, now=at(22, 12))
        self.assertNotIn("週ごと", "\n".join(mirror.lines(one)))  # nothing to compare with

    def test_system_language(self):
        clean = {k: "" for k in ("TSUMUGI_LANG", "LC_ALL", "LC_MESSAGES", "LANG")}
        for env, want in (({"LANG": "ja_JP.UTF-8"}, "ja"), ({"LANG": "fr_FR.UTF-8"}, "en"), ({"LC_ALL": "en_US", "LANG": "ja_JP"}, "en"),
                          ({"TSUMUGI_LANG": "ja", "LANG": "en_US"}, "ja")):
            with patch.dict(os.environ, {**clean, **env}):
                self.assertEqual(language.system_language(), want)
        with patch.dict(os.environ, {**clean, "LANG": "C.UTF-8"}), patch.object(sys, "platform", "linux"):
            self.assertEqual(language.system_language(), "en")
