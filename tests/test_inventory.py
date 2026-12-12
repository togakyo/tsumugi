import json
import unittest

from helpers import TsumugiTestCase

CAPTURE = "PYTHONPATH=/x /venv/bin/python -m tsumugi capture --event {e} >/dev/null 2>&1 || true"


def claude_hooks(commands: dict[str, str]) -> str:
    return json.dumps({"hooks": {e: [{"hooks": [{"type": "command", "command": c}]}] for e, c in commands.items()}})


class ClaudeCodeInventoryTest(TsumugiTestCase):
    def write(self, files: dict[str, str]) -> None:
        for rel, text in files.items():
            path = self.repo / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")

    def test_rules_claude_md_and_settings_hooks_are_recognized(self) -> None:
        from tsumugi import inventory

        self.write({
            "CLAUDE.md": "# proj\n- ログ出力には LOG_INFO マクロを使う\n",
            ".claude/rules/logging.md": '---\npaths:\n  - "src/**/*.cpp"\n  - include/**\n---\n\n- printf を使わない\n',
            ".claude/rules/area/inline.md": '---\npaths: ["docs/**", "README.md"]\n---\n- 英日を揃える\n',
            ".claude/rules/general.md": "- いつも読み込まれるルール\n",
            ".claude/settings.json": claude_hooks({"Stop": "node .claude/hooks/verify.mjs"}),
            ".claude/settings.local.json": claude_hooks({"UserPromptSubmit": CAPTURE.format(e="UserPromptSubmit")}),
        })
        inv = inventory.scan(self.repo)

        rules = {i["path"]: i for i in inv.instructions}
        self.assertEqual(rules[".claude/rules/logging.md"]["apply_to"], "src/**/*.cpp, include/**")
        self.assertEqual(rules[".claude/rules/area/inline.md"]["apply_to"], "docs/**, README.md")
        self.assertEqual(rules[".claude/rules/general.md"]["apply_to"], "")
        self.assertIn("printf を使わない", rules[".claude/rules/logging.md"]["text"])

        texts = dict(inv.instruction_texts())
        self.assertIn("LOG_INFO", texts["CLAUDE.md"])
        self.assertIn(".claude/rules/logging.md", texts)

        team = [h for h in inv.hooks if not h["tsumugi"]]
        self.assertEqual([(h["path"], h["events"]) for h in team], [(".claude/settings.json", ["Stop"])])
        self.assertTrue(inv.has_capture_hooks)

        messages = " ".join(w["message"] for w in inv.warnings)
        self.assertNotIn("共有するhooks", messages)
        self.assertNotIn("指示ファイルがありません", messages)
        self.assertNotIn("applyTo", messages)  # Claude のルールは paths なし＝常時読み込みが正しい使い方

    def test_capture_hooks_in_shared_settings_do_not_count_as_team_hooks(self) -> None:
        from tsumugi import inventory

        self.write({".claude/settings.json": claude_hooks({"Stop": CAPTURE.format(e="Stop")})})
        inv = inventory.scan(self.repo)
        self.assertTrue(inv.has_capture_hooks)
        self.assertFalse([h for h in inv.hooks if not h["tsumugi"]])
        self.assertIn("共有するhooks", " ".join(w["message"] for w in inv.warnings))

    def test_personal_hooks_in_local_settings_are_not_team_hooks(self) -> None:
        from tsumugi import inventory

        self.write({".claude/settings.local.json": claude_hooks({"Stop": "say done"})})
        inv = inventory.scan(self.repo)
        self.assertFalse(inv.hooks)

    def test_broken_settings_json_is_ignored(self) -> None:
        from tsumugi import inventory

        self.write({".claude/settings.json": "{ not json"})
        inv = inventory.scan(self.repo)
        self.assertFalse(inv.hooks)


if __name__ == "__main__":
    unittest.main()
