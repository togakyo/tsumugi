import io
import json
import sys
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

from helpers import TsumugiTestCase
from tsumugi import hooks, paths
from tsumugi.cli import main
from tsumugi.config import load_config


class SetupTest(TsumugiTestCase):
    def setup_cli(self, *args, inputs=(), expected=0):
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(out), patch("builtins.input", side_effect=inputs):
            self.assertEqual(main(["setup", "--repo", str(self.repo), *args]), expected, out.getvalue())
        return out.getvalue()

    def test_preview_cancel_and_missing_client_change_nothing(self):
        exclude = self.repo / ".git/info/exclude"
        before = exclude.read_bytes() if exclude.exists() else None
        preview = self.setup_cli("--client", "both", "--dry-run")
        for rel in [hooks.CLAUDE_SETTINGS, *hooks.WORKSPACE_FILES, *hooks.DISTILL_FILES]:
            self.assertIn(rel, preview)
        for inputs in [("",), ("1", "n"), ("2", ""), (EOFError,), ("3", KeyboardInterrupt)]:
            self.assertIn("中止", self.setup_cli(inputs=inputs))
        self.assertIn("--client", self.setup_cli("--yes", expected=1))
        self.assertFalse((self.tmp / "home").exists())
        for folder in [".tsumugi", ".claude", ".github"]:
            self.assertFalse((self.repo / folder).exists())
        self.assertEqual(exclude.read_bytes() if exclude.exists() else None, before)

    def test_interactive_claude_preserves_settings_and_runs_self_test(self):
        path = hooks.claude_settings_path(self.repo)
        path.parent.mkdir()
        mine = {"permissions": {"allow": ["Read"]}}
        path.write_text(json.dumps(mine))
        output = self.setup_cli(inputs=("1", "y"))
        self.assertIn("[PASS]", output)
        self.assertEqual(load_config(self.repo)["outputs"]["hook_style"], "claude-code")
        self.assertEqual(paths.load_registry(), [str(self.repo)])
        self.assertFalse((self.repo / ".github").exists())
        self.assertFalse(paths.db_path().exists())
        settings = json.loads(path.read_text())
        self.assertEqual(settings["permissions"], mine["permissions"])
        self.assertIn("UserPromptSubmit", settings["hooks"])
        self.assertEqual(self.git(self.repo, "status", "--porcelain"), "")

    def test_copilot_and_both_keep_existing_config(self):
        self.setup_cli("--client", "copilot", "--yes")
        self.assertFalse(hooks.claude_settings_path(self.repo).exists())
        config = self.repo / ".tsumugi/config.toml"
        config.write_text("[analysis]\nlookback_days = 17\n")
        self.setup_cli("--client", "both", "--yes")
        self.assertEqual(config.read_text(), "[analysis]\nlookback_days = 17\n")
        self.assertTrue(hooks.claude_settings_path(self.repo).is_file())
        self.assertFalse(hooks.user_hook_path().exists())
        for rel in hooks.WORKSPACE_FILES:
            self.assertTrue((self.repo / rel).is_file())

    def test_conflict_prevents_partial_install(self):
        path = hooks.claude_settings_path(self.repo)
        path.parent.mkdir()
        path.write_text("invalid")
        self.assertIn("JSON", self.setup_cli("--client", "both", "--yes", expected=1))
        self.assertFalse((self.repo / ".github").exists())
        self.assertFalse((self.repo / ".tsumugi").exists())
        self.assertEqual(paths.load_registry(), [])
        self.assertEqual(path.read_text(), "invalid")

    def test_tracked_local_settings_are_never_rewritten(self):
        path = hooks.claude_settings_path(self.repo)
        path.parent.mkdir()
        path.write_text("{}")
        self.git(self.repo, "add", "-f", hooks.CLAUDE_SETTINGS)
        self.assertIn("追跡", self.setup_cli("--client", "claude-code", "--yes", expected=1))
        self.assertEqual(path.read_text(), "{}")
        self.assertEqual(paths.load_registry(), [])

    def test_same_interpreter_alias_is_reused_but_changed_commands_are_rejected(self):
        first, second = self.tmp / "python3", self.tmp / "python"
        for alias in [first, second]:
            alias.symlink_to(sys.executable)
        with patch.object(sys, "executable", str(first)):
            hooks.install_workspace(self.repo)
        path = self.repo / next(iter(hooks.WORKSPACE_FILES))
        original = path.read_bytes()
        with patch.object(sys, "executable", str(second)):
            hooks.install_workspace(self.repo)
            self.assertEqual(path.read_bytes(), original)
            changed = original.replace(b"capture --event", b"capture --other")
            path.write_bytes(changed)
            with self.assertRaisesRegex(ValueError, "differs"):
                hooks.install_workspace(self.repo)
            self.assertEqual(path.read_bytes(), changed)
