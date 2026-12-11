import unittest
from pathlib import Path

from tsumugi.normalize import is_failure, normalize_hook, parse_ts
from tsumugi.redact import Redactor


class RedactTest(unittest.TestCase):
    def setUp(self) -> None:
        self.r = Redactor({"redact": {"emails": True, "home_paths": True, "extra_patterns": [r"PROJ-SECRET-\d+"]}})

    def test_tokens_and_keys(self) -> None:
        text = (
            "token ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 and github_pat_11ABCDEFG0123456789_abcdefghijk "
            "aws AKIAABCDEFGHIJKLMNOP key sk-proj-abcdefghijklmnopqrstuvwxyz012345 "
            "-----BEGIN RSA PRIVATE KEY-----\nMIIEow\n-----END RSA PRIVATE KEY----- "
            "https://user:hunter2@example.com/repo password=supersecret PROJ-SECRET-42 mail a.b@example.co.jp"
        )
        out, hits = self.r.redact(text)
        for leaked in ("ghp_ABC", "github_pat_11", "AKIAABCDEF", "sk-proj-abc", "MIIEow", "hunter2", "supersecret", "PROJ-SECRET-42", "a.b@example"):
            self.assertNotIn(leaked, out)
        self.assertGreaterEqual(hits, 9)
        self.assertIn("password=[REDACTED]", out)

    def test_home_path(self) -> None:
        out, _ = self.r.redact(f"{Path.home()}/work/x.cpp and /home/alice/y.cpp")
        self.assertIn("~/work/x.cpp", out)
        self.assertIn("/home/<user>/y.cpp", out)

    def test_plain_text_untouched(self) -> None:
        out, hits = self.r.redact("printfじゃなくてLOG_INFOを使って")
        self.assertEqual(out, "printfじゃなくてLOG_INFOを使って")
        self.assertEqual(hits, 0)


class NormalizeTest(unittest.TestCase):
    def test_camel_prompt(self) -> None:
        [ev] = normalize_hook("userPromptSubmitted", {"sessionId": "s1", "timestamp": 1765000000000, "cwd": "/r", "prompt": "hi"})
        self.assertEqual((ev["event"], ev["session_id"], ev["text"], ev["format"]), ("prompt", "s1", "hi", "camel"))
        self.assertAlmostEqual(ev["ts"], 1765000000.0)

    def test_snake_post_tool_use_with_tool_response(self) -> None:
        [ev] = normalize_hook("PostToolUse", {
            "hook_event_name": "PostToolUse", "session_id": "s2", "timestamp": "2026-12-10T00:00:00Z", "cwd": "/r",
            "tool_name": "run_in_terminal", "tool_input": {"command": "ctest"}, "tool_response": "ok",
        })
        self.assertEqual(ev["event"], "tool_post")
        self.assertEqual(ev["result_type"], "success")
        self.assertIn('"command": "ctest"', ev["tool_input"])
        self.assertEqual(ev["tool_result"], "ok")
        self.assertFalse(is_failure(ev))

    def test_failures(self) -> None:
        [fail] = normalize_hook("postToolUseFailure", {"sessionId": "s", "toolName": "bash", "toolArgs": {"command": "make test"}, "error": "boom"})
        self.assertTrue(is_failure(fail))
        self.assertEqual(fail["text"], "boom")
        [err] = normalize_hook("errorOccurred", {"sessionId": "s", "error": {"message": "timeout", "name": "TimeoutError"}, "errorContext": "model_call"})
        self.assertEqual((err["event"], err["text"], err["extra"]["error_context"]), ("error", "timeout", "model_call"))
        [denied] = normalize_hook("postToolUse", {"sessionId": "s", "toolName": "bash", "toolResult": {"resultType": "denied"}})
        self.assertTrue(is_failure(denied))

    def test_session_start_with_initial_prompt_and_unknown(self) -> None:
        evs = normalize_hook("sessionStart", {"sessionId": "s", "source": "new", "initialPrompt": "fix it"})
        self.assertEqual([e["event"] for e in evs], ["session_start", "prompt"])
        self.assertEqual(normalize_hook("notification", {"message": "x"}), [])
        self.assertEqual(normalize_hook("", {"hook_event_name": "Stop", "session_id": "s", "transcript_path": "/t"})[0]["extra"]["transcript_path"], "/t")

    def test_parse_ts(self) -> None:
        self.assertEqual(parse_ts(1765000000), 1765000000.0)
        self.assertEqual(parse_ts(1765000000000), 1765000000.0)
        self.assertAlmostEqual(parse_ts("2026-12-10T00:00:00Z"), parse_ts("2026-12-10T00:00:00+00:00"))


if __name__ == "__main__":
    unittest.main()
