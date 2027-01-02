import io
import json
import os
import time
from contextlib import redirect_stdout
from pathlib import Path

from helpers import TsumugiTestCase

SECRET = "ghp_" + "Z" * 36


def _claude(rec_type: str, cwd: str, content, **extra) -> dict:
    return {"type": rec_type, "sessionId": "cc-1", "cwd": cwd, "timestamp": extra.pop("ts", "2026-12-13T01:00:00Z"),
            "message": {"role": rec_type, "content": content}, **extra}


def _tool_use(cwd: str, tool_id: str, name: str, tool_input: dict, ts: str) -> dict:
    return _claude("assistant", cwd, [{"type": "tool_use", "id": tool_id, "name": name, "input": tool_input}], ts=ts)


def _tool_result(cwd: str, tool_id: str, text: str, ts: str, error: bool = False) -> dict:
    return _claude("user", cwd, [{"type": "tool_result", "tool_use_id": tool_id, "content": text, "is_error": error}],
                   ts=ts, toolUseResult={"stdout": text})


def _codex(rec_type: str, payload: dict, ts: str = "2026-12-13T02:00:00Z") -> dict:
    return {"timestamp": ts, "type": rec_type, "payload": payload}


class AgentLogsTest(TsumugiTestCase):
    """Sessions started in a parent folder: hooks never reach the project, the agents' logs do."""

    def setUp(self) -> None:
        super().setUp()
        self.ws = self.tmp / "ws"  # a workspace folder holding several projects, not under git
        self.proj = self.make_repo(self.ws / "proj", {"src/a.py": "x = 1\n"})
        self.tool = self.make_repo(self.ws / "tool", {"t.py": "y = 2\n"})  # unregistered repository
        self.ws = self.ws.resolve()
        self.register(self.proj)

    # ---- fixtures ----------------------------------------------------------
    def write_claude(self, records: list[dict], name: str = "cc-1") -> Path:
        path = self.tmp / "claude" / "projects" / "-ws" / f"{name}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n", encoding="utf-8")
        return path

    def claude_session(self) -> Path:
        ws, proj, tool = str(self.ws), str(self.proj), str(self.tool)
        return self.write_claude([
            _claude("user", ws, [{"type": "text", "text": "<ide_opened_file>a.py was opened</ide_opened_file>"},
                                 {"type": "text", "text": f"proj のテストを直して {SECRET}"}], ts="2026-12-13T01:00:00Z"),
            _tool_use(ws, "t1", "Bash", {"command": f"cd {proj} && make test", "description": "run"},
                      "2026-12-13T01:00:01Z"),
            _tool_result(ws, "t1", "FAILED: 1 error", "2026-12-13T01:00:02Z", error=True),
            _tool_use(ws, "t2", "Edit", {"file_path": f"{proj}/src/a.py", "old_string": f"{tool}/x {tool}/y {tool}/z",
                                         "new_string": "x = 2"}, "2026-12-13T01:00:03Z"),
            _tool_result(ws, "t2", "ok", "2026-12-13T01:00:04Z"),
            _claude("assistant", ws, [{"type": "text", "text": "直しました"}], ts="2026-12-13T01:00:05Z"),
            _claude("user", ws, "<task-notification>done</task-notification>", ts="2026-12-13T01:00:06Z",
                    origin={"kind": "task-notification"}),
            _claude("user", ws, [{"type": "text", "text": "subagent prompt"}], ts="2026-12-13T01:00:07Z",
                    isSidechain=True),
            # work on the unregistered repository that only mentions proj
            _claude("user", ws, "tool の不具合を直して", ts="2026-12-13T01:10:00Z"),
            _tool_use(ws, "t3", "Bash", {"command": f"cd {tool} && python3 t.py --target {proj}"}, "2026-12-13T01:10:01Z"),
            _tool_result(ws, "t3", "ok", "2026-12-13T01:10:02Z"),
            _tool_use(ws, "t4", "Edit", {"file_path": f"{tool}/t.py"}, "2026-12-13T01:10:03Z"),
            _tool_result(ws, "t4", "ok", "2026-12-13T01:10:04Z"),
            _claude("user", ws, "質問だけ", ts="2026-12-13T01:20:00Z"),  # no tool calls, ran in the workspace
            _claude("assistant", ws, [{"type": "text", "text": "答え"}], ts="2026-12-13T01:20:01Z"),
        ])

    def codex_session(self) -> Path:
        ws, proj = str(self.ws), str(self.proj)
        base = self.tmp / "codex" / "sessions" / "2026" / "12" / "13"
        base.mkdir(parents=True, exist_ok=True)
        helper = "async(cmd,opts={})=>{let r=await tools.exec_command({cmd,workdir:load('k'),...opts}); text(r.output)}"
        records = [
            _codex("session_meta", {"id": "cx-1", "cwd": ws, "source": "vscode", "thread_source": "user"}),
            _codex("turn_context", {"cwd": ws}),
            # the prompt arrives twice: as message items (with added context) and as an event
            _codex("response_item", {"type": "message", "role": "user", "content": [
                {"type": "input_text", "text": f"<environment_context>\n  <cwd>{ws}</cwd>\n</environment_context>"}]}),
            _codex("response_item", {"type": "message", "role": "user", "content": [
                {"type": "input_text", "text": "proj で実験して\n"}]}),
            _codex("event_msg", {"type": "user_message", "message": "proj で実験して\n"}),
            _codex("response_item", {"type": "custom_tool_call", "name": "exec", "call_id": "c1",
                                     "input": f'store("k","{proj}");store("ks",`{helper}`);'
                                              'await eval(load("ks"))(`make where`)'}, "2026-12-13T02:00:01Z"),
            _codex("response_item", {"type": "custom_tool_call_output", "call_id": "c1", "output": [
                {"type": "input_text", "text": "Script completed\nOutput:\n"},
                {"type": "input_text", "text": '{"exit_code":2,"output":"make: *** No rule to make target"}'}]}),
            _codex("response_item", {"type": "custom_tool_call", "name": "exec", "call_id": "c2",
                                     "input": 'await Promise.allSettled(["ls src","git status"].map('
                                              'cmd=>tools.exec_command({cmd,workdir:load("k")})))'},
                   "2026-12-13T02:00:03Z"),
            _codex("response_item", {"type": "custom_tool_call_output", "call_id": "c2", "output": [
                {"type": "input_text", "text": '{"exit_code":0,"output":"a.py"} {"exit_code":0,"output":"clean"}'}]}),
            _codex("response_item", {"type": "custom_tool_call", "name": "exec", "call_id": "c3",
                                     "input": "text(await tools.write_stdin({session_id:1,chars:''}))"}),
            _codex("event_msg", {"type": "patch_apply_end", "call_id": "p1", "success": True, "stdout": "Success",
                                 "changes": {f"{proj}/src/a.py": {"type": "update"}}}, "2026-12-13T02:00:05Z"),
            _codex("event_msg", {"type": "agent_message", "message": "終わりました"}, "2026-12-13T02:00:06Z"),
        ]
        path = base / "rollout-2026-12-13T02-00-00-cx-1.jsonl"
        path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n", encoding="utf-8")
        reviewer = [_codex("session_meta", {"id": "cx-2", "cwd": proj, "source": {"subagent": {"other": "guardian"}},
                                            "thread_source": "guardian_review"}),
                    _codex("event_msg", {"type": "user_message", "message": "judge this action"})]
        (base / "rollout-2026-12-13T02-00-09-cx-2.jsonl").write_text(
            "\n".join(json.dumps(r) for r in reviewer) + "\n", encoding="utf-8")
        return path

    def run_cli(self, *args: str) -> str:
        from tsumugi.cli import main

        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(list(args)), 0)
        return out.getvalue()

    def events(self, repo: Path, source: str | None = None) -> list[dict]:
        from tsumugi.store import Store

        store = Store()
        try:
            return [e for e in store.events(str(repo)) if source is None or e["source"] == source]
        finally:
            store.close()

    # ---- parsing -----------------------------------------------------------
    def test_claude_turns_keep_typed_prompts_and_tool_results(self) -> None:
        from tsumugi.agentlogs import parse_claude

        session = parse_claude(self.claude_session())
        self.assertEqual(session.id, "cc-1")
        prompts = [e["text"] for t in session.turns for e in t.events if e["event"] == "prompt"]
        self.assertEqual(prompts, [f"proj のテストを直して {SECRET}", "tool の不具合を直して", "質問だけ"])
        first = session.turns[0].events
        self.assertEqual([e["event"] for e in first], ["prompt", "tool_fail", "tool_post", "assistant"])
        self.assertEqual(first[1]["tool_name"], "Bash")
        self.assertIn("FAILED", first[1]["text"])
        self.assertEqual(first[1]["source"], "claude-code-log")

    def test_codex_answers_come_from_message_items_once(self) -> None:
        from tsumugi.agentlogs import parse_codex

        def item(role, text):
            return _codex("response_item", {"type": "message", "role": role, "content": [{"type": "output_text", "text": text}]})
        path = self.tmp / "codex/sessions/answers.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        for extra, expected in (([item("assistant", "直しました")], ["直しました"]), ([], ["古い形式"])):
            path.write_text("\n".join(json.dumps(r) for r in [
                _codex("session_meta", {"id": "cx-4", "cwd": str(self.ws)}), item("user", "直して"),
                _codex("event_msg", {"type": "agent_message", "message": "古い形式"}), *extra]) + "\n", encoding="utf-8")
            events = parse_codex(path).turns[0].events
            self.assertEqual([e["text"] for e in events if e["event"] == "assistant"], expected)

    def test_codex_commands_workdir_and_reviewer_sessions(self) -> None:
        from tsumugi.agentlogs import codex_commands, parse_codex

        session = parse_codex(self.codex_session())
        self.assertEqual(session.id, "cx-1")
        self.assertEqual([e["text"] for t in session.turns for e in t.events if e["event"] == "prompt"],
                         ["proj で実験して"])
        events = session.turns[0].events
        tools = [(e["event"], e["tool_name"], json.loads(e["tool_input"]).get("command")) for e in events
                 if e["event"].startswith("tool")]
        self.assertEqual(tools, [("tool_fail", "exec_command", "make where"), ("tool_post", "exec_command", "ls src"),
                                 ("tool_post", "exec_command", "git status"), ("tool_post", "apply_patch", None)])
        self.assertTrue(all(e["cwd"] == str(self.proj) for e in events if e["tool_name"] == "exec_command"))
        self.assertEqual(events[1]["text"], "make: *** No rule to make target")  # the wrapper is gone
        self.assertEqual([e["tool_result"] for e in events[2:4]], ["a.py", "clean"])
        reviewer = next(p for p in (self.tmp / "codex").rglob("*cx-2.jsonl"))
        self.assertIsNone(parse_codex(reviewer))
        self.assertEqual(codex_commands('await eval(load("sh"))("cd a; ls")'), ["cd a; ls"])
        # versions that only send the event
        older = self.tmp / "codex" / "sessions" / "older.jsonl"
        older.write_text("\n".join(json.dumps(r) for r in [
            _codex("session_meta", {"id": "cx-3", "cwd": str(self.ws)}),
            _codex("event_msg", {"type": "user_message", "message": "hello"})]) + "\n", encoding="utf-8")
        self.assertEqual(parse_codex(older).turns[0].events[0]["text"], "hello")
        self.assertEqual(codex_commands("text(await tools.exec_command({cmd:\"echo \\\"hi\\\"\"}))"), ['echo "hi"'])

    # ---- attribution ---------------------------------------------------------
    def test_turns_go_to_the_project_they_worked_in(self) -> None:
        from tsumugi.agentlogs import Attributor, Turn, parse_claude

        attr = Attributor([str(self.proj)])
        turns = parse_claude(self.claude_session()).turns
        self.assertEqual([attr(t) for t in turns], [str(self.proj), "", ""])
        # relative names of folders in the workspace, programs left out, a turn without tools in the project
        rel = Turn(cwd=str(self.ws), refs=[(str(self.ws), "ls proj/src && /opt/tool/bin/x tool/bin/run")])
        self.assertEqual(attr(rel), str(self.proj))
        self.assertEqual(attr(Turn(cwd=str(self.proj / "src"))), str(self.proj))
        # a project nested inside another registered project wins for its own paths
        inner = self.proj / "sub"
        inner.mkdir()
        nested = Attributor([str(self.proj), str(inner)])
        self.assertEqual(nested(Turn(cwd=str(self.ws), refs=[("", f"{inner}/a {inner}/b {self.proj}/c")])), str(inner))

    # ---- import ----------------------------------------------------------------
    def test_running_commands_complete_once_in_the_original_turn(self) -> None:
        from tsumugi.agentlogs import parse_codex
        from tsumugi.signals import build_sessions

        path = self.tmp / "codex/sessions/rollout-test.jsonl"
        path.parent.mkdir(parents=True)
        rows = [_codex("session_meta", {"id": "long", "cwd": str(self.proj)}),
                _codex("event_msg", {"type": "user_message", "message": "run checks"})]

        def execute(code, output):
            cid = str(len(rows))
            rows.extend([
                _codex("response_item", {"type": "custom_tool_call", "call_id": cid,
                                         "name": "exec", "input": code}),
                _codex("response_item", {"type": "custom_tool_call_output", "call_id": cid,
                                         "output": "Script completed\nOutput:\n" + json.dumps(output)}),
            ])

        def save_and_import():
            path.write_text("".join(json.dumps(row) + "\n" for row in rows))
            self.run_cli("import", "--codex", "--repo", str(self.proj))
            return self.events(self.proj, "codex-log")

        execute('text(await tools.exec_command({cmd:"make test"}))', {"session_id": 23, "output": "started"})
        execute('text(await tools.exec_command({cmd:"make lint"}))', {"session_id": 24, "output": ""})
        execute('text(await tools.write_stdin({session_id:23,chars:""}))', {"session_id": 23, "output": "partial"})
        self.assertEqual(build_sessions(save_and_import())["long"].commands, [])
        rows.extend([_codex("turn_context", {"cwd": str(self.tool)}),
                     _codex("event_msg", {"type": "user_message", "message": "other project"})])
        execute('store("poll","async id=>text(await tools.write_stdin({session_id:id}))");'
                'await eval(load("poll"))(24,500)', {"exit_code": 0, "output": "ok"})
        execute('text(await tools.write_stdin({session_id:23}))', {"exit_code": 1, "output": "failed"})
        execute('text(await tools.write_stdin({session_id:23}))', {"exit_code": 0, "output": "duplicate"})
        events = save_and_import()
        self.assertEqual(len(events), 3)
        tools = parse_codex(path).turns[0].events[1:]
        self.assertEqual([(e["event"], e["tool_result"]) for e in tools],
                         [("tool_post", "ok"), ("tool_fail", "failed")])
        self.assertTrue(all(e["cwd"] == str(self.proj) for e in tools))
        session = build_sessions(events)["long"]
        self.assertCountEqual([(cmd, ok) for _, cmd, ok in session.commands],
                              [("make test", False), ("make lint", True)])
        self.run_cli("import", "--codex", "--force", "--repo", str(self.proj))
        self.assertEqual(len(self.events(self.proj)), 3)

    def test_native_poll_and_mixed_process_results(self) -> None:
        from tsumugi.agentlogs import parse_codex

        path = self.tmp / "native.jsonl"
        rows = [_codex("session_meta", {"id": "cx", "cwd": str(self.proj)}),
                _codex("event_msg", {"type": "user_message", "message": "check"})]
        for i, (name, args, result) in enumerate([
            ("exec_command", {"cmd": "make test"}, "Process running with session ID 44\nOutput:\n"),
            ("write_stdin", {"session_id": 44}, "Process exited with code 2\nOutput:\nbad"),
            ("write_stdin", {"session_id": 999}, '{"exit_code":0,"output":"unknown"}'),
        ]):
            rows.append(_codex("response_item", {"type": "function_call", "name": name, "call_id": i,
                                                 "arguments": json.dumps(args)}))
            rows.append(_codex("response_item", {"type": "function_call_output", "call_id": i, "output": result}))
        rows.extend([
            _codex("response_item", {"type": "custom_tool_call", "name": "exec", "call_id": "batch",
                                     "input": '["make lint","make check"].map(cmd=>tools.exec_command({cmd}))'}),
            _codex("response_item", {"type": "custom_tool_call_output", "call_id": "batch",
                                     "output": '[{"session_id":5,"output":""},{"exit_code":0,"output":"done"}]'}),
        ])
        path.write_text("".join(json.dumps(row) + "\n" for row in rows))
        _, fail, ok = parse_codex(path).turns[0].events
        self.assertEqual((fail["event"], fail["text"]), ("tool_fail", "bad"))
        self.assertEqual(json.loads(ok["tool_input"])["command"], "make check")

    def test_old_process_handles_do_not_count_as_checks_or_block_final_results(self) -> None:
        from tsumugi.signals import build_sessions, compute_stats
        from tsumugi.store import Store

        start = dict(ts=123, repo=str(self.proj), session_id="old", event="tool_post", source="codex-log",
                     tool_name="exec_command", tool_input='{"command":"make test"}', result_type="success",
                     tool_result='{"session_id":23,"output":"starting"}')
        self.assertEqual(build_sessions([start]), {})
        prefix = 'starting\n{"wall_time_seconds":0.5,"session_id":23,"output":"partial'
        self.assertEqual(build_sessions([dict(start, tool_result=prefix)]), {})
        store = Store()
        try:
            end = dict(start, tool_result="ok", extra={"codex_process": 23})
            self.assertEqual(store.insert_events([start, end, end]), 2)
            events = store.events(str(self.proj))
            sessions = build_sessions(events)
            self.assertEqual(len(sessions["old"].commands), 1)
            self.assertEqual(compute_stats(events, sessions)["tool_calls"], 1)
        finally:
            store.close()

    def test_import_stores_only_this_projects_turns_once_and_masked(self) -> None:
        self.claude_session()
        self.codex_session()
        out = self.run_cli("import", "--claude-code", "--codex", "--repo", str(self.proj))
        self.assertIn("Claude Code:", out)
        self.assertIn("Codex:", out)
        claude = self.events(self.proj, "claude-code-log")
        self.assertEqual([e["event"] for e in claude], ["prompt", "tool_fail", "tool_post", "assistant"])
        self.assertNotIn(SECRET, json.dumps(claude, ensure_ascii=False))
        self.assertTrue(claude[0]["extra"].get("redactions"))
        codex = self.events(self.proj, "codex-log")
        self.assertEqual(len(codex), 6)
        self.assertEqual(self.events(self.tool), [])
        # unchanged logs are skipped; reading them again adds nothing
        self.assertIn("読んだ記録 0 件", self.run_cli("import", "--claude-code", "--repo", str(self.proj)))
        again = self.run_cli("import", "--claude-code", "--codex", "--force", "--repo", str(self.proj))
        self.assertIn("から 0 件を取り込み", again)
        self.assertEqual(len(self.events(self.proj)), 10)

    def test_sessions_recorded_by_hooks_are_not_imported_twice(self) -> None:
        from tsumugi.agentlogs import import_agent_logs
        from tsumugi.ingest import ingest_inbox
        from tsumugi.store import Store

        self.claude_session()
        self.feed([("UserPromptSubmit", {"hook_event_name": "UserPromptSubmit", "session_id": "cc-1",
                                         "cwd": str(self.proj), "prompt": "hello"})])
        store = Store()
        try:
            ingest_inbox(store)
            stats = import_agent_logs(store, {str(self.proj): {"claude-code"}})
        finally:
            store.close()
        self.assertEqual(stats["claude-code"]["skipped_hooked"], 1)
        self.assertEqual(self.events(self.proj, "claude-code-log"), [])

    def test_config_enables_import_during_ingest(self) -> None:
        from tsumugi.ingest import ingest_all
        from tsumugi.store import Store

        self.codex_session()
        store = Store()
        try:
            self.assertNotIn("agent_log_events", ingest_all(store))  # off by default
            (self.proj / ".tsumugi").mkdir(exist_ok=True)
            (self.proj / ".tsumugi" / "config.toml").write_text('[collect]\nagent_logs = ["codex"]\n', encoding="utf-8")
            self.assertEqual(ingest_all(store)["agent_log_events"], 6)
        finally:
            store.close()
        (self.proj / ".tsumugi" / "config.toml").write_text('[collect]\nagent_logs = ["copilot"]\n', encoding="utf-8")
        from tsumugi.config import load_config

        with self.assertRaises(ValueError):
            load_config(self.proj)

    def test_all_projects_does_not_register_the_folder_it_runs_in(self) -> None:
        from tsumugi import paths

        self.codex_session()
        cwd = os.getcwd()
        os.chdir(self.tool)
        try:
            out = self.run_cli("import", "--codex", "--all-projects")
        finally:
            os.chdir(cwd)
        self.assertIn(f"{self.proj}: 保存済み 6 件", out)
        self.assertEqual(paths.load_registry(), [str(self.proj)])

    def test_doctor_points_to_turns_that_hooks_missed(self) -> None:
        self.claude_session()
        out = self.run_cli("doctor", "--repo", str(self.proj))
        self.assertIn("[WARN] Claude Code の記録に、このプロジェクトで作業したターンが 1 件", out)
        self.assertIn(str(self.ws), out)
        self.assertIn("tsumugi import --claude-code", out)
        (self.proj / ".tsumugi").mkdir(exist_ok=True)
        (self.proj / ".tsumugi" / "config.toml").write_text('[collect]\nagent_logs = ["claude-code"]\n',
                                                              encoding="utf-8")
        out = self.run_cli("doctor", "--repo", str(self.proj))
        self.assertIn("[PASS] Claude Code の記録からの取り込み: 4 件", out)
        self.assertIn("[INFO] hook経由の受信: 0 件", out)
        self.assertNotIn("取り込んでいません", out)

    def test_old_logs_are_not_read(self) -> None:
        from tsumugi.agentlogs import log_files

        path = self.claude_session()
        old = time.time() - 40 * 86400
        os.utime(path, (old, old))
        self.assertEqual(log_files("claude-code", time.time() - 30 * 86400), [])


class SecretSignalTest(TsumugiTestCase):
    def test_emails_are_masked_but_not_reported_as_secrets(self) -> None:
        from tsumugi.capture import sanitize
        from tsumugi.config import load_config
        from tsumugi.redact import Redactor
        from tsumugi.signals import secret_signals

        cfg = load_config(None)
        email = sanitize({"event": "tool_post", "tool_result": "Author: a <a@example.com>"}, cfg, Redactor(cfg))
        token = sanitize({"event": "tool_post", "tool_result": f"token {SECRET}"}, cfg, Redactor(cfg))
        self.assertNotIn("a@example.com", email["tool_result"])
        self.assertEqual(email["extra"], {"redactions": 1, "secrets": 0})
        self.assertEqual(secret_signals([email]), [])
        self.assertEqual(secret_signals([email, token])[0].count, 1)
        self.assertEqual(secret_signals([{"extra": {"redactions": 2}}])[0].count, 2)  # stored by older versions

    def test_documentation_about_tokens_is_masked_but_not_a_secret(self) -> None:
        from tsumugi.capture import sanitize
        from tsumugi.config import load_config
        from tsumugi.redact import Redactor
        from tsumugi.signals import secret_signals

        cfg = load_config(None)
        doc = sanitize({"event": "tool_post", "tool_result": "    token: Optional Hugging Face authentication"},
                       cfg, Redactor(cfg))
        self.assertIn("token: [REDACTED]", doc["tool_result"])
        self.assertEqual(doc["extra"], {"redactions": 1, "secrets": 0})
        self.assertEqual(secret_signals([doc]), [])
        for value in ("hf_abc123XYZ", "correcthorsebatterystaple", "'s3cr3t!'"):
            ev = sanitize({"event": "tool_post", "tool_result": f"password={value} done"}, cfg, Redactor(cfg))
            self.assertNotIn(value.strip("'"), ev["tool_result"])
            self.assertEqual(ev["extra"]["secrets"], 1, value)


class VerificationTest(TsumugiTestCase):
    def test_project_checks_count_as_verification(self) -> None:
        from tsumugi.config import load_config
        from tsumugi.textutil import is_verification

        patterns = [p.lower() for p in load_config(None)["analysis"]["verify_patterns"]]
        for cmd in ("timeout 900 make kit-check GPU=1", "make -s lint", "cd x && python3 -B experiments/test_content.py -v",
                    "HARNESS_MODULE=a python3 -B test_content.py", "python -m unittest discover", "uv run pytest -q",
                    "python3 tools/check_test.py", "set -o pipefail; make -s kit-check GPU=1 2>&1 | cat",
                    "set -euo pipefail\nmake -s test"):
            self.assertTrue(is_verification(cmd, patterns), cmd)
        for cmd in ("cat tests/test_x.py", "make where", "git checkout main", "python3 train.py", "rg test_ src",
                    "make -n test", "make --dry-run kit-check", "make -sn check", "make test -n",
                    'echo "make test"', 'printf "python3 test_x.py"', "make checkout", "make latest"):
            self.assertFalse(is_verification(cmd, patterns), cmd)

    def test_kit_check_after_an_edit_is_not_a_gap(self) -> None:
        from tsumugi.config import load_config
        from tsumugi.signals import build_sessions, verification_gap_signals

        cfg = load_config(None)

        def session(sid: str, check: str) -> list[dict]:
            return [{"session_id": sid, "ts": 1.0, "event": "tool_post", "tool_name": "Edit",
                     "tool_input": '{"file_path": "a.py"}', "result_type": "success"},
                    {"session_id": sid, "ts": 2.0, "event": "tool_post", "tool_name": "Bash",
                     "tool_input": '{"command": "%s"}' % check, "result_type": "success"}]

        checked = build_sessions(session("a", "timeout 900 make kit-check GPU=1") + session("b", "python3 -B test_x.py"))
        self.assertEqual(verification_gap_signals(checked, cfg), [])
        unchecked = build_sessions(session("a", "make where") + session("b", "git status"))
        self.assertEqual(verification_gap_signals(unchecked, cfg)[0].count, 2)
        cases = (session("a", "make -n test") + session("b", "echo 'make test'") +
                 session("c", "set -o pipefail; make -s kit-check GPU=1"))
        self.assertEqual(verification_gap_signals(build_sessions(cases), cfg)[0].sessions, ["a", "b"])


class HomeRepositoryTest(TsumugiTestCase):
    def test_a_home_under_git_is_not_a_project(self) -> None:
        from tsumugi import paths

        home = self.make_repo(self.tmp / "userhome")
        workspace = home / "work" / "ws"
        workspace.mkdir(parents=True)
        old_home, cwd = os.environ.get("HOME"), os.getcwd()
        os.environ["HOME"] = str(home)
        try:
            self.assertIsNone(paths.find_repo_root(workspace))
            self.assertEqual(paths.find_repo_root(self.repo), self.repo)
            os.chdir(workspace)
            from tsumugi.cli import main

            with redirect_stdout(io.StringIO()) as out:
                self.assertEqual(main(["status"]), 0)
            self.assertNotIn("このリポジトリ", out.getvalue())
        finally:
            os.chdir(cwd)
            if old_home is None:
                os.environ.pop("HOME", None)
            else:
                os.environ["HOME"] = old_home


class ShellHeadTest(TsumugiTestCase):
    def test_leading_cd_is_skipped(self) -> None:
        from tsumugi.textutil import shell_head

        self.assertEqual(shell_head("cd /work/proj && make test", 2), "make test")
        self.assertEqual(shell_head('cd "/a b"; cd sub && git status --short', 2), "git status")
        self.assertEqual(shell_head("cd /work/proj", 2), "cd /work/proj")

    def test_options_that_only_say_how_to_run_are_skipped(self) -> None:
        from tsumugi.textutil import is_inline_script, shell_head

        self.assertEqual(shell_head("make -s gpu-logs", 2), "make gpu-logs")
        self.assertEqual(shell_head("make -C sub -j8 test", 2), "make test")
        self.assertEqual(shell_head("git -C tsumugi status --short", 2), "git status")
        self.assertEqual(shell_head("/opt/homebrew/bin/python3.12 -I -B -m unittest -v", 2), "python3.12 -m unittest")
        self.assertEqual(shell_head("python3 -u train.py --lr 1", 2), "python3 train.py")
        self.assertEqual(shell_head("cmake --build build -j8", 2), "cmake --build")
        self.assertEqual(shell_head("make -s gpu-logs 2>&1 | tail -15", 3), "make gpu-logs")
        self.assertEqual(shell_head("date; cd ~/p && pytest -q > out.txt", 2), "pytest -q")
        self.assertEqual(shell_head('LOG=ple/runs/x-$(date +%Y%m%d-%H%M%S).log && nohup bash run.sh 1 > "$LOG" 2>&1', 2),
                         "bash run.sh")
        self.assertEqual(shell_head("date +%H:%M:%S; cd ~/p && make where", 2), "make where")
        self.assertEqual(shell_head("timeout 60 make -s quota 2>&1 | grep gpu", 2), "make quota")
        self.assertEqual(shell_head("timeout -k 5 900 make kit-check GPU=1", 2), "make kit-check")
        self.assertEqual(shell_head("FOO=$(echo a b) BAR='c d' python3 train.py", 2), "python3 train.py")
        self.assertEqual(shell_head("sudo nice -n 5 time cmake --build build", 2), "cmake --build")
        self.assertEqual(shell_head('for i in $(seq 1 120); do grep -q done "$L" && break; sleep 30; done', 2), "grep -q")
        self.assertEqual(shell_head("while true\ndo\n  make poll\ndone", 2), "make poll")
        self.assertEqual(shell_head("cd ~/p && L=a.log; for i in 1 2; do make check; done", 2), "make check")
        self.assertEqual(shell_head("if [ -f x ]; then pytest -q; fi", 2), "pytest -q")
        self.assertEqual(shell_head("mkdir -p out/a && cd out/a && uv run train.py", 2), "uv run")
        self.assertEqual(shell_head("mkdir -p out", 2), "mkdir -p")
        self.assertTrue(is_inline_script("cd x && python3.12 -I - <<'EOF'"))
        self.assertTrue(is_inline_script("bash -c 'make test'"))
        self.assertFalse(is_inline_script("python3 train.py"))
