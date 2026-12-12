import io
import json
import subprocess
from contextlib import redirect_stdout
from pathlib import Path

from helpers import TsumugiTestCase


class ClaudeCaptureHooksTest(TsumugiTestCase):
    def settings(self) -> Path:
        return self.repo / ".claude" / "settings.local.json"

    def capture_groups(self, data: dict) -> dict:
        return {e: [g for g in gs if "-m tsumugi capture" in json.dumps(g)] for e, gs in data["hooks"].items()}

    def test_install_merges_into_existing_settings(self) -> None:
        from tsumugi import hooks

        self.settings().parent.mkdir()
        mine = {"permissions": {"allow": ["Bash(git add *)"]},
                "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "say done"}]}]}}
        self.settings().write_text(json.dumps(mine), encoding="utf-8")

        hooks.install_claude(self.repo)
        data = json.loads(self.settings().read_text(encoding="utf-8"))
        self.assertEqual(data["permissions"], mine["permissions"])
        self.assertEqual(data["hooks"]["Stop"][0], mine["hooks"]["Stop"][0], "自分の hook は先頭のまま残す")
        captured = self.capture_groups(data)
        self.assertEqual(sorted(e for e, gs in captured.items() if gs), sorted(hooks.CLAUDE_EVENTS))
        self.assertIn("-m tsumugi capture --event PostToolUseFailure", captured["PostToolUseFailure"][0]["hooks"][0]["command"])

        # 2回目は何も変えない（書き換えもしない）
        before = self.settings().read_bytes()
        mtime = self.settings().stat().st_mtime_ns
        hooks.install_claude(self.repo)
        self.assertEqual(self.settings().read_bytes(), before)
        self.assertEqual(self.settings().stat().st_mtime_ns, mtime)

        # git には含めない
        exclude = (self.repo / ".git" / "info" / "exclude").read_text(encoding="utf-8")
        self.assertIn(".claude/settings.local.json", exclude)

    def test_install_replaces_stale_capture_commands(self) -> None:
        from tsumugi import hooks

        self.settings().parent.mkdir()
        stale = {"hooks": {"Stop": [{"hooks": [{"type": "command",
                                                "command": "/old/venv/bin/python -m tsumugi capture --event Stop >/dev/null 2>&1 || true"}]}]}}
        self.settings().write_text(json.dumps(stale), encoding="utf-8")
        hooks.install_claude(self.repo)
        stop = json.loads(self.settings().read_text(encoding="utf-8"))["hooks"]["Stop"]
        self.assertEqual(len(stop), 1)
        self.assertNotIn("/old/venv", stop[0]["hooks"][0]["command"])

    def test_broken_settings_are_left_untouched(self) -> None:
        from tsumugi import hooks

        self.settings().parent.mkdir()
        for text in ("{ not json", '["a"]', '{"hooks": []}', '{"hooks": {"Stop": "x"}}'):
            with self.subTest(text=text):
                self.settings().write_text(text, encoding="utf-8")
                with self.assertRaises(ValueError):
                    hooks.install_claude(self.repo)
                self.assertEqual(self.settings().read_text(encoding="utf-8"), text)

    def test_uninstall_removes_only_capture_hooks(self) -> None:
        from tsumugi import hooks

        self.settings().parent.mkdir()
        mine = {"permissions": {"allow": ["Bash(git add *)"]},
                "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "say done"}]}], "Notification": []}}
        self.settings().write_text(json.dumps(mine), encoding="utf-8")
        hooks.install_claude(self.repo)
        self.assertEqual(hooks.uninstall(self.repo, "claude"), [".claude/settings.local.json"])
        self.assertEqual(json.loads(self.settings().read_text(encoding="utf-8")), mine)
        self.assertEqual(hooks.uninstall(self.repo, "claude"), [])

    def test_uninstall_deletes_file_that_only_held_capture_hooks(self) -> None:
        from tsumugi import hooks

        hooks.install_claude(self.repo)
        hooks.uninstall(self.repo, "claude")
        self.assertFalse(self.settings().exists())

    def test_custom_wrappers_survive_install_and_uninstall(self) -> None:
        from tsumugi import hooks

        self.settings().parent.mkdir()
        group = {"hooks": [{"type": "command", "command": "echo starting && " + hooks.capture_command("Stop")}]}
        original = {"hooks": {"Stop": [group]}}
        self.settings().write_text(json.dumps(original), encoding="utf-8")
        hooks.install_claude(self.repo)
        self.assertEqual(json.loads(self.settings().read_text())["hooks"]["Stop"][0], group)
        hooks.uninstall_claude(self.repo)
        self.assertEqual(json.loads(self.settings().read_text()), original)

    def test_status_reports_claude_capture(self) -> None:
        from tsumugi import hooks

        def claude_row():
            rows = [r for r in hooks.status(self.repo) if r[0].endswith(".claude/settings.local.json")]
            return rows[0] if rows else None

        self.assertIsNone(claude_row(), "Claude Code を使っていないリポジトリでは表示しない")
        (self.repo / "CLAUDE.md").write_text("# x\n", encoding="utf-8")
        self.assertEqual(claude_row()[1:], (False, "未設定"))
        hooks.install_claude(self.repo)
        self.assertEqual(claude_row()[1:], (True, "OK"))

        data = json.loads(self.settings().read_text(encoding="utf-8"))
        del data["hooks"]["SessionEnd"]
        self.settings().write_text(json.dumps(data), encoding="utf-8")
        installed, note = claude_row()[1:]
        self.assertTrue(installed)
        self.assertIn("SessionEnd", note)

    def test_installed_command_captures_a_claude_event(self) -> None:
        from tsumugi import hooks, paths

        self.register()
        hooks.install_claude(self.repo)
        data = json.loads(self.settings().read_text(encoding="utf-8"))
        cmd = data["hooks"]["PostToolUse"][-1]["hooks"][0]["command"]
        payload = json.dumps({"hook_event_name": "PostToolUse", "session_id": "c1", "cwd": str(self.repo),
                              "tool_name": "Edit", "tool_input": {"file_path": f"{self.repo}/src/a.py"},
                              "tool_response": {"success": True}})
        proc = subprocess.run(["sh", "-c", cmd], input=payload, text=True, capture_output=True, cwd=str(self.repo))
        self.assertEqual((proc.returncode, proc.stdout), (0, ""))
        lines = "".join(p.read_text(encoding="utf-8") for p in paths.inbox_dir().glob("*.jsonl"))
        self.assertIn('"tool_name": "Edit"', lines)

    def test_cli_init_claude_and_hooks_scope(self) -> None:
        from tsumugi.cli import main

        with redirect_stdout(io.StringIO()):
            self.assertEqual(main(["init", "--no-hooks", "--claude", "--repo", str(self.repo)]), 0)
        self.assertTrue(self.settings().exists())
        self.assertFalse((self.repo / ".github" / "hooks" / "tsumugi-capture.json").exists())
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(["hooks", "status", "--repo", str(self.repo)]), 0)
        self.assertIn(".claude/settings.local.json: OK", out.getvalue())
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main(["hooks", "uninstall", "--scope", "claude", "--repo", str(self.repo)]), 0)
        self.assertFalse(self.settings().exists())
