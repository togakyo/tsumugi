import json
import re
import unittest

from tsumugi.config import DEFAULTS, load_config
from tsumugi.distill import heuristic_proposal
from tsumugi.examples import _copy
from tsumugi.inventory import read_frontmatter
from tsumugi.lifecycle import revision
from tsumugi.signals import Signal
from tsumugi.proposals import Proposal, from_dict, load_proposals_file
from tsumugi.render import render, target_paths
from tsumugi.templates import CI_REVIEW_MINER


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

    def test_example_titles_survive_review_and_local_reuse(self):
        self.cfg['outputs']['prompt_files'] = True
        for kind in ('skill', 'prompt'):
            with self.subTest(kind=kind):
                signal = Signal('s-0000abcd', 'recurring_prompt', 'Read "east.csv"', 'Three sessions',
                                3, ['a', 'b', 'c'], [], data={'multi_step': kind == 'skill'})
                draft = heuristic_proposal(signal, self.cfg)
                self.assertEqual(draft.kind, kind)
                loaded, errors = load_proposals_file(json.dumps([draft.to_dict()]))
                self.assertEqual(errors, [])
                saved, = loaded
                for p in (saved, _copy(saved, self.cfg)):
                    self.assertEqual(p.id, draft.id)
                    self.assertEqual(target_paths(p, self.cfg), target_paths(draft, self.cfg))
                    text, = render(p, self.cfg).values()
                    meta, _ = read_frontmatter(text)
                    self.assertIn('過去の依頼例', meta['description'])
                    self.assertIn('east.csv', meta['description'])

    def test_legacy_titles_keep_their_revision_and_path(self):
        self.cfg['outputs']['prompt_files'] = True
        for kind in ('skill', 'prompt'):
            with self.subTest(kind=kind):
                old = Proposal(kind, 'Build', 'build', 'Run the build.')
                data = old.to_dict()
                self.assertNotIn('title_is_example', data)
                restored = from_dict(data, engine=old.engine)
                self.assertEqual(restored.to_dict(), data)
                text, = render(restored, self.cfg).values()
                meta, _ = read_frontmatter(text)
                self.assertEqual(meta['description'], 'Build。' if kind == 'skill' else 'Build')
                self.assertEqual(revision(restored, DEFAULTS), revision(old, DEFAULTS))
                new = from_dict(dict(data, title_is_example=True), engine=old.engine)
                self.assertEqual(old.id, new.id)
                self.assertEqual(target_paths(old, self.cfg), target_paths(new, self.cfg))
                self.assertNotEqual(revision(old, DEFAULTS), revision(new, DEFAULTS))
                self.assertFalse(from_dict(dict(data, title_is_example='false')).title_is_example)

    def test_hook_json(self) -> None:
        hook = Proposal(kind="hook", title="fmt", slug="fmt", hook={"event": "postToolUse", "command": "clang-format -i x.cpp", "timeout": 30})
        [(path, text)] = render(hook, self.cfg).items()
        data = json.loads(text)
        self.assertEqual(path, ".github/hooks/tsumugi-fmt.json")
        self.assertEqual(data["version"], 1)
        entry = data["hooks"]["postToolUse"][0]
        self.assertEqual(entry["command"], "clang-format -i x.cpp")
        self.assertNotIn("(?i)", entry["matcher"])  # JS regex has no inline flags

    @staticmethod
    def _snippet(text: str) -> dict:
        return json.loads(re.search(r"```json\n(.*?)\n```", text, re.S).group(1))

    def test_claude_code_hook_is_a_markdown_draft(self) -> None:
        cfg = load_config(None)
        cfg["outputs"]["hook_style"] = "claude-code"
        hook = Proposal(kind="hook", title="整形", slug="fmt", rationale="整形の指摘が5回",
                        hook={"event": "postToolUse", "command": "clang-format -i x.cpp", "timeout": 30})
        [(path, text)] = render(hook, cfg, "2026-12-12").items()
        # JSON の設定ファイルではなく Markdown にする（写しても hook が動き出さない）
        self.assertEqual(path, ".claude/hooks/tsumugi-fmt.hook.md")
        group = self._snippet(text)["hooks"]["PostToolUse"][0]
        self.assertEqual(group["matcher"], "Edit|Write|MultiEdit|NotebookEdit")
        self.assertEqual(group["hooks"], [{"type": "command", "command": "clang-format -i x.cpp", "timeout": 30}])
        self.assertIn(".claude/settings.json", text)
        self.assertIn(hook.id, text)
        self.assertIn("整形の指摘が5回", text)

    def test_claude_code_hook_event_mapping(self) -> None:
        cfg = load_config(None)
        cfg["outputs"]["hook_style"] = "claude-code"
        stop = Proposal(kind="hook", title="verify", slug="verify", hook={"event": "agentStop", "command": "make test", "timeout": 120})
        [(_, text)] = render(stop, cfg).items()
        group = self._snippet(text)["hooks"]["Stop"][0]
        self.assertNotIn("matcher", group)
        self.assertEqual(group["hooks"][0]["timeout"], 120)
        for event, expected in [("sessionStart", "SessionStart"), ("userPromptSubmitted", "UserPromptSubmit"),
                                ("preToolUse", "PreToolUse"), ("sessionEnd", "SessionEnd")]:
            p = Proposal(kind="hook", title=event, slug="x", hook={"event": event, "command": "make x", "timeout": 10})
            [(_, text)] = render(p, cfg).items()
            self.assertEqual(list(self._snippet(text)["hooks"]), [expected])
        # Claude Code に対応するイベントがないものは下書きを作らない
        err = Proposal(kind="hook", title="err", slug="err", hook={"event": "errorOccurred", "command": "make x", "timeout": 10})
        self.assertEqual(target_paths(err, cfg), [])
        self.assertEqual(render(err, cfg), {})

    def test_hook_style_both_and_default(self) -> None:
        hook = Proposal(kind="hook", title="fmt", slug="fmt", hook={"event": "postToolUse", "command": "make fmt", "timeout": 30})
        self.assertEqual(target_paths(hook, self.cfg), [".github/hooks/tsumugi-fmt.json"])  # 既定は従来どおり
        cfg = load_config(None)
        cfg["outputs"]["hook_style"] = "both"
        self.assertEqual(sorted(render(hook, cfg)), [".claude/hooks/tsumugi-fmt.hook.md", ".github/hooks/tsumugi-fmt.json"])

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
        for text, steps in ((yml, ["checkout", "setup-node"]), (CI_REVIEW_MINER, ["checkout", "setup-python", "setup-node"])):
            # These versions run on Node.js 24. setup-node caches by itself since v5, which fails without a lock file.
            self.assertEqual(re.findall(r"uses: actions/(\S+)", text), [f"{s}@v7" for s in steps])
            self.assertIn('node-version: "22"\n          package-manager-cache: false\n', text)


if __name__ == "__main__":
    unittest.main()
