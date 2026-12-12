"""Opt-in check with the installed Claude Code CLI. Run with make test-claude."""
import json
import os
import shutil
import subprocess

from helpers import TsumugiTestCase
from tsumugi import hooks, paths
from tsumugi.ingest import ingest_all
from tsumugi.store import Store


class ClaudeIntegrationTest(TsumugiTestCase):
    def test_local_prompt_is_redacted_and_routed_to_the_subproject(self):
        cli = shutil.which("claude")
        self.assertIsNotNone(cli, "Claude Code CLI is required for make test-claude")
        sub = self.repo / "sample project"
        sub.mkdir()
        self.register()
        self.register(sub)
        hooks.install_claude(sub)

        # Stop the fixed input locally before inference. Never read the user's
        # project hooks, login, session history or configured model endpoint.
        guard = {"type": "command", "command": "echo tsumugi-local-check >&2; exit 2"}
        (sub / ".claude/settings.json").write_text(json.dumps({
            "hooks": {"UserPromptSubmit": [{"hooks": [guard]}]},
        }), encoding="utf-8")
        home = self.tmp / "isolated-user"
        home.mkdir()
        env = {
            "HOME": str(home), "TMPDIR": str(self.tmp), "PATH": os.environ["PATH"],
            "TSUMUGI_HOME": str(paths.data_dir()), "TSUMUGI_CONFIG_HOME": str(paths.config_dir()),
            "CLAUDE_CONFIG_DIR": str(home / ".claude"), "DISABLE_AUTOUPDATER": "1",
            "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
            "ANTHROPIC_BASE_URL": "http://127.0.0.1:1", "ANTHROPIC_API_KEY": "test-local-only",
        }
        marker = "ghp_" + "X" * 32
        subprocess.run([cli, "-p", "--setting-sources", "local,project", "--strict-mcp-config",
                        "--no-session-persistence", "--tools", "", "--", "tsumugi smoke " + marker],
                       cwd=sub, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=30, check=True)
        for inbox in paths.inbox_dir().glob("*.jsonl"):
            self.assertNotIn(marker, inbox.read_text(encoding="utf-8"))
        store = Store()
        self.addCleanup(store.close)
        ingest_all(store)
        self.assertEqual(store.count_events(str(self.repo)), 0)
        events = store.events(str(sub))
        # Separate hook processes can finish out of order, especially on a blocked prompt.
        self.assertCountEqual([e["event"] for e in events], ["session_start", "prompt", "session_end"])
        sessions = {e["session_id"] for e in events}
        self.assertEqual(len(sessions), 1)
        self.assertNotIn("", sessions)
        prompt = next(e for e in events if e["event"] == "prompt")
        self.assertEqual(prompt["text"], "tsumugi smoke [REDACTED:github_token]")
        self.assertEqual(store.count_events(str(sub), source="hook"), 3)
        self.assertEqual(ingest_all(store)["inserted"], 0)
