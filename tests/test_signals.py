import json
import os
import unittest

from helpers import TsumugiTestCase

from tsumugi.textutil import cluster_keywords, directive_sentences, keywords, shell_head


class FileTaskTest(unittest.TestCase):
    def test_only_the_basename_may_change(self):
        from tsumugi.signals import _file_task

        east = 'Read data/east.csv then count errors'
        west = east.replace('east', 'west')
        self.assertFalse(_file_task([east, east])['varies'])
        self.assertTrue(_file_task([east, west])['varies'])
        for other in [west.replace('count', 'list'), west.replace('data/', 'private/'),
                      west.replace('.csv', '.yaml'), west.replace('.csv', '.csv.gz'),
                      west + ' and logs.csv', 'Read logs']:
            with self.subTest(other=other):
                self.assertIsNone(_file_task([east, other]))

    def test_all_requests_and_the_full_suffix_must_agree(self):
        from tsumugi.signals import _file_task

        requests = ['Read ' + name + '.csv then ' + 'check records ' * 15
                    for name in ('east', 'west', 'one', 'two', 'three', 'four')]
        self.assertIsNone(_file_task(requests[:-1] + [requests[-1] + 'as JSON']))
        first = _file_task(requests)
        second = _file_task([text + 'as JSON' for text in requests])
        self.assertEqual(first['title'], second['title'])
        self.assertNotEqual(first['slug'], second['slug'])


class RepeatedCommandsTest(unittest.TestCase):
    def signals(self, commands):
        from tsumugi.config import DEFAULTS
        from tsumugi.signals import command_signals, Session

        sessions = {sid: Session(sid, commands=[(i, cmd, True) for i, cmd in enumerate(commands)])
                    for sid in ("a", "b", "c")}
        return command_signals(sessions, DEFAULTS)

    def test_incomplete_commands_only_yield_observations(self):
        from unittest.mock import Mock
        from tsumugi.config import DEFAULTS
        from tsumugi.distill import distill

        signals = self.signals(["sed -i '' 's/source/dest/' local.txt", "uv run python task.py",
                                "make -n test", "uv run", "make check MODE=local"])
        self.assertTrue(signals)
        engine = Mock()
        proposals, _ = distill(signals, DEFAULTS, None, engine)
        engine.complete.assert_not_called()
        self.assertTrue(proposals)
        for p in proposals:
            self.assertEqual(p.kind, "harness")
            self.assertNotIn("local.txt", p.content)
            self.assertNotIn("実行する", p.content)

    def test_distinct_uv_programs_do_not_share_a_skill(self):
        from tsumugi.config import DEFAULTS
        from tsumugi.distill import heuristic_proposal

        signals = self.signals(["uv run pytest", "uv run server", "make -s quota"])
        kinds = {s.data["commands"][0]: heuristic_proposal(s, DEFAULTS).kind for s in signals}
        self.assertEqual(kinds, {"uv run pytest": "workflow", "uv run server": "skill", "make quota": "skill"})

    def test_steps_around_the_command_do_not_hide_it(self):
        from tsumugi.textutil import command_example

        # an agent started in a parent folder wraps most commands like this
        self.assertEqual(command_example("cd /w/p && make -s quota 2>&1 | grep -i gpu"), "make quota")
        self.assertEqual(command_example("date; cd /w/p && timeout 60 make -s gpu-status"), "make gpu-status")
        for cmd in ("cd /w/p && make check MODE=local", "FOO=1 make quota", "cd /w/p && sed -i 's/a/b/' f",
                    "cd /w/p && make -n test | head", "cd /w/p && python3 train.py --lr 1", "$K kernels status x"):
            self.assertEqual(command_example(cmd), "", cmd)
        signal, = self.signals(["cd /w/p && make -s quota 2>&1 | grep -i gpu"])
        self.assertEqual(signal.data, {"commands": ["make quota"], "is_verify": False})

    def test_make_preview_does_not_change_the_real_check_group(self):
        signal, = self.signals(["make -n test", "make -s test"])
        self.assertEqual(signal.count, 3)
        self.assertEqual(signal.data, {"commands": ["make test"], "is_verify": True})


class TextUtilTest(unittest.TestCase):
    def test_directives(self) -> None:
        self.assertEqual(directive_sentences("ビルドして。printfは禁止です。ありがとう"), ["printfは禁止です。"])
        self.assertTrue(directive_sentences("Don't use exceptions here."))

    def test_keyword_clustering_groups_paraphrases(self) -> None:
        texts = [
            "printfじゃなくてログはLOG_INFOマクロを使って",
            "例外は使わないで",
            "printfは使わないで、LOG_INFOを使ってって言ったよね",
            "例外じゃなくてResult型でエラーを返して",
            "勝手にgit pushしないで",
        ]
        clusters = cluster_keywords([keywords(t) for t in texts], 0.5, "overlap")
        self.assertIn([0, 2], clusters)
        self.assertIn([1, 3], clusters)
        self.assertIn([4], clusters)

    def test_shell_head(self) -> None:
        self.assertEqual(shell_head("CC=gcc cmake --build build -j8", 2), "cmake --build")
        self.assertEqual(shell_head("/usr/bin/ctest --test-dir build && echo ok", 3), "ctest --test-dir build")
        self.assertEqual(shell_head("git push origin main", 2), "git push")


class SignalsTest(TsumugiTestCase):
    def _analyze(self, with_instructions: bool = True):
        from tsumugi import inventory
        from tsumugi.config import load_config
        from tsumugi.demo import sample_payloads
        from tsumugi.ingest import ingest_all
        from tsumugi.signals import extract_signals
        from tsumugi.store import Store

        if with_instructions:
            (self.repo / ".github").mkdir(exist_ok=True)
            (self.repo / ".github/copilot-instructions.md").write_text("- ログ出力には LOG_INFO / LOG_ERROR マクロを使う\n", encoding="utf-8")
        self.register()
        self.feed(sample_payloads(str(self.repo)))
        store = Store()
        ingest_all(store)
        cfg = load_config(self.repo)
        return extract_signals(store.events(str(self.repo)), cfg, inventory.scan(self.repo))

    def test_demo_conversations_produce_expected_signals(self) -> None:
        signals, stats = self._analyze()
        kinds = [s.kind for s in signals]
        for kind in ("correction", "recurring_prompt", "tool_failure", "permission_friction",
                     "verification_gap", "context_pressure", "command_recurrence", "secret_exposure"):
            self.assertIn(kind, kinds)
        self.assertEqual(stats["sessions"], 6)
        self.assertEqual(kinds.count("correction"), 3)

        failure = next(s for s in signals if s.kind == "tool_failure")
        self.assertEqual(failure.data["command_head"], "make test")
        self.assertEqual(failure.data["recovered_with"], "ctest --test-dir build")

        perm = next(s for s in signals if s.kind == "permission_friction")
        self.assertTrue(perm.data["risky"])
        self.assertEqual(perm.count, 4)

        printf = next(s for s in signals if s.kind == "correction" and "printf" in s.data["rule"].lower())
        self.assertEqual(printf.data["covered_by"], ".github/copilot-instructions.md")
        self.assertEqual(printf.targets, ["src/**/*.cpp"])

        cmd = next(s for s in signals if s.kind == "command_recurrence")
        self.assertEqual(cmd.data["commands"], ["cmake --build build", "ctest --test-dir build"])

    def test_without_instructions_no_coverage(self) -> None:
        signals, _ = self._analyze(with_instructions=False)
        printf = next(s for s in signals if s.kind == "correction" and "printf" in s.data["rule"].lower())
        self.assertEqual(printf.data["covered_by"], "")


    def test_absolute_paths_under_home_map_to_repo_globs(self) -> None:
        # リポジトリがホームの下にあると、保存前のマスクでツール入力の絶対パスが
        # ~/… になる（リポジトリのパスは生のまま）。それでも applyTo を推定できること。
        old_home = os.environ.get("HOME")
        self.addCleanup(lambda: os.environ.__setitem__("HOME", old_home) if old_home is not None else os.environ.pop("HOME", None))
        os.environ["HOME"] = str(self.repo.parent)

        signals, _ = self._analyze()
        printf = next(s for s in signals if s.kind == "correction" and "printf" in s.data["rule"].lower())
        self.assertEqual(printf.targets, ["src/**/*.cpp"])
        for sig in signals:
            for target in sig.targets:
                self.assertFalse(target.startswith(("~", "/")), f"{sig.kind}: {target}")

    def test_edits_outside_repo_do_not_become_globs(self) -> None:
        from tsumugi.signals import _edit_globs, build_sessions

        def edit(path: str, ts: float) -> dict:
            return {"session_id": "s1", "ts": ts, "event": "tool_post", "tool_name": "Edit", "repo": str(self.repo),
                    "tool_input": json.dumps({"file_path": path}), "result_type": "success"}

        sessions = build_sessions([edit("/tmp/scratch/notes.py", 1), edit("~/elsewhere/a.py", 2),
                                   edit(f"{self.repo}/src/app.py", 3)])
        self.assertEqual(_edit_globs(sessions, {"s1"}), ["src/**/*.py"])

    def test_claude_md_counts_as_existing_instruction(self) -> None:
        (self.repo / "CLAUDE.md").write_text("# rules\n- ログ出力には LOG_INFO / LOG_ERROR マクロを使う\n", encoding="utf-8")
        signals, _ = self._analyze(with_instructions=False)
        printf = next(s for s in signals if s.kind == "correction" and "printf" in s.data["rule"].lower())
        self.assertEqual(printf.data["covered_by"], "CLAUDE.md")


if __name__ == "__main__":
    unittest.main()
