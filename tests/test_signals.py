import unittest

from helpers import TsumugiTestCase

from tsumugi.textutil import cluster_keywords, directive_sentences, keywords, shell_head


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


if __name__ == "__main__":
    unittest.main()
