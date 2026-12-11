import json
import unittest

from helpers import TsumugiTestCase


class CaptureIngestTest(TsumugiTestCase):
    def test_capture_registered_repo_only(self) -> None:
        from tsumugi.capture import capture

        payload = {"sessionId": "s1", "timestamp": 1765000000000, "cwd": str(self.repo / "src"), "prompt": "hello"}
        self.assertEqual(capture("userPromptSubmitted", json.dumps(payload)), 0)  # not registered yet
        self.register()
        self.assertEqual(capture("userPromptSubmitted", json.dumps(payload)), 1)
        self.assertEqual(capture("userPromptSubmitted", "this is not json"), 0)
        self.assertEqual(capture("userPromptSubmitted", ""), 0)  # empty payload, cwd falls back to process cwd

    def test_capture_redacts_before_writing(self) -> None:
        from tsumugi import paths
        from tsumugi.capture import capture

        self.register()
        capture("userPromptSubmitted", json.dumps({"sessionId": "s", "cwd": str(self.repo), "prompt": "use ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"}))
        raw = "".join(p.read_text(encoding="utf-8") for p in paths.inbox_dir().glob("*.jsonl"))
        self.assertNotIn("ghp_ABCDEF", raw)
        self.assertIn('"redactions": 1', raw)

    def test_ingest_is_incremental_and_deduplicates_formats(self) -> None:
        from tsumugi.ingest import ingest_inbox
        from tsumugi.store import Store

        self.register()
        cwd = str(self.repo)
        camel = ("userPromptSubmitted", {"sessionId": "s1", "timestamp": 1765000000000, "cwd": cwd, "prompt": "同じプロンプト"})
        snake = ("UserPromptSubmit", {"hook_event_name": "UserPromptSubmit", "session_id": "s1", "timestamp": "2025-12-06T05:46:40Z", "cwd": cwd, "prompt": "同じプロンプト"})
        self.feed([camel, snake])
        store = Store()
        first = ingest_inbox(store)
        self.assertEqual(first["lines"], 2)
        self.assertEqual(first["inserted"], 1)  # the same event delivered in two formats
        self.feed([("userPromptSubmitted", {"sessionId": "s1", "timestamp": 1765000100000, "cwd": cwd, "prompt": "次"})])
        second = ingest_inbox(store)
        self.assertEqual(second["lines"], 1)
        self.assertEqual(store.count_events(str(self.repo), "prompt"), 2)

    def test_transcript_assistant_turns(self) -> None:
        from tsumugi.ingest import ingest_all
        from tsumugi.store import Store

        self.register()
        transcript = self.tmp / "events.jsonl"
        transcript.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in [
            {"type": "user.message", "data": {"content": "テストを書いて"}, "timestamp": "2026-12-10T00:00:00Z"},
            {"type": "assistant.message", "data": {"content": "テストを追加しました"}, "timestamp": "2026-12-10T00:00:05Z"},
            {"type": "tool.execution_start", "data": {"toolName": "bash"}},
        ]) + "\n", encoding="utf-8")
        self.feed([("agentStop", {"sessionId": "s9", "cwd": str(self.repo), "transcriptPath": str(transcript), "stopReason": "end_turn"})])
        store = Store()
        stats = ingest_all(store)
        self.assertEqual(stats["assistant_turns"], 1)
        texts = [e["text"] for e in store.events(str(self.repo)) if e["event"] == "assistant"]
        self.assertEqual(texts, ["テストを追加しました"])


if __name__ == "__main__":
    unittest.main()
