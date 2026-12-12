import json
import unittest

from tsumugi.config import load_config
from tsumugi.proposals import Proposal, from_dict, load_proposals_file
from tsumugi.render import render


class ProposalTest(unittest.TestCase):
    def test_validation_and_sanitizing(self) -> None:
        p = from_dict({"kind": "instruction", "slug": "../../etc/passwd", "title": "T", "content": "- x", "apply_to": "../../*"})
        self.assertNotIn("/", p.slug)
        self.assertNotIn("..", p.slug)
        self.assertEqual(p.apply_to, "**")
        # ホームのマスク（~/…）やリポジトリ外を指す glob は、どれか1つでも含めば使わない
        for bad in ("~/**/*.js", "src/**, ~/work/x/**", "src/**,/etc/**"):
            self.assertEqual(from_dict({"kind": "instruction", "title": "T", "content": "- x", "apply_to": bad}).apply_to, "**", bad)
        self.assertEqual(from_dict({"kind": "instruction", "title": "T", "content": "- x", "apply_to": "src/**, include/**"}).apply_to,
                         "src/**, include/**")
        with self.assertRaises(ValueError):
            from_dict({"kind": "rm -rf", "title": "x", "content": "y"})
        with self.assertRaises(ValueError):
            from_dict({"kind": "skill", "title": "x", "content": ""})
        with self.assertRaises(ValueError):
            from_dict({"kind": "hook", "title": "x", "hook": {"event": "postToolUse"}})

    def test_workflow_and_hook_risk(self) -> None:
        wf = from_dict({"kind": "workflow", "title": "fix", "workflow": {"trigger": "push", "task": "do", "output": "pull_request"}})
        self.assertEqual(wf.workflow["trigger"], "pull_request")  # unknown trigger falls back
        self.assertEqual(wf.risk, "high")
        hook = from_dict({"kind": "hook", "title": "fmt", "hook": {"event": "whatever", "command": "make fmt", "timeout": 9999}})
        self.assertEqual((hook.hook["event"], hook.hook["timeout"], hook.risk), ("agentStop", 600, "high"))

    def test_load_file_formats(self) -> None:
        items, errors = load_proposals_file('```json\n[{"kind":"skill","title":"s","content":"c"},{"kind":"nope","title":"x"}]\n```')
        self.assertEqual(len(items), 1)
        self.assertEqual(len(errors), 1)
        items, _ = load_proposals_file(json.dumps({"engine": "x", "proposals": [{"kind": "harness", "title": "h", "content": "c"}]}))
        self.assertEqual(items[0].kind, "harness")


class RenderTest(unittest.TestCase):
    def setUp(self) -> None:
        self.cfg = load_config(None)

    def test_instruction_and_skill(self) -> None:
        inst = Proposal(kind="instruction", title='ログは "LOG_INFO"', slug="logging", content="- LOG_INFO を使う", apply_to="src/**/*.cpp")
        [(path, text)] = render(inst, self.cfg, "2026-12-11").items()
        self.assertEqual(path, ".github/instructions/logging.instructions.md")
        self.assertTrue(text.startswith('---\napplyTo: "src/**/*.cpp"\ndescription: "ログは \\"LOG_INFO\\""\n---\n'))
        skill = Proposal(kind="skill", title="レビュー", slug="review", content="# x")
        [(path, text)] = render(skill, self.cfg).items()
        self.assertEqual(path, ".github/skills/review/SKILL.md")
        self.assertIn("name: review\n", text)

    def test_hook_json(self) -> None:
        hook = Proposal(kind="hook", title="fmt", slug="fmt", hook={"event": "postToolUse", "command": "clang-format -i x.cpp", "timeout": 30})
        [(path, text)] = render(hook, self.cfg).items()
        data = json.loads(text)
        self.assertEqual(path, ".github/hooks/tsumugi-fmt.json")
        self.assertEqual(data["version"], 1)
        entry = data["hooks"]["postToolUse"][0]
        self.assertEqual(entry["command"], "clang-format -i x.cpp")
        self.assertNotIn("(?i)", entry["matcher"])  # JS regex has no inline flags

    def test_workflows_both_styles_and_expression_injection(self) -> None:
        cfg = load_config(None)
        cfg["outputs"]["ci_style"] = "both"
        wf = Proposal(kind="workflow", title="ビルド", slug="build", workflow={
            "trigger": "pull_request", "schedule": "daily", "task": "ビルドして ${{ secrets.TOKEN }}",
            "bash_allow": ["cmake --build build", "ctest --test-dir build"], "output": "comment"})
        files = render(wf, cfg)
        aw = files[".github/workflows/tsumugi-build.md"]
        yml = files[".github/workflows/tsumugi-build.yml"]
        self.assertIn("engine: copilot", aw)
        self.assertIn("safe-outputs:\n  add-comment:", aw)
        self.assertIn('bash: ["cmake --build build", "ctest --test-dir build"]', aw)
        self.assertNotIn("${{ secrets.TOKEN", aw + yml)
        self.assertIn("npm install -g @github/copilot", yml)
        self.assertIn("--allow-tool='read, shell(cmake:*), shell(ctest:*)'", yml)
        self.assertIn("pull-requests: write", yml)


if __name__ == "__main__":
    unittest.main()
