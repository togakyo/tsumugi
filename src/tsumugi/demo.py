"""`tsumugi demo`: run the whole loop on realistic sample conversations.

The sample is a fictional embedded C++ media-player repository. Hook payloads are fed
through the real capture path (both Copilot camelCase and VS Code snake_case formats).
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .language import english, tr

SAMPLE_FILES = {
    "CMakeLists.txt": "cmake_minimum_required(VERSION 3.16)\nproject(ivi_media_player CXX)\nset(CMAKE_CXX_STANDARD 17)\nenable_testing()\n",
    "src/media/player.cpp": "#include \"player.h\"\n// MediaPlayer implementation\n",
    "src/media/decoder.cpp": "#include \"decoder.h\"\n// Decoder implementation\n",
    "src/hal/audio_out.cpp": "#include \"audio_out.h\"\n// Audio output HAL\n",
    ".github/copilot-instructions.md": (
        "# プロジェクトの指示\n\n- C++17で書く\n- ログ出力には LOG_INFO / LOG_ERROR マクロを使う\n- 公開APIには Doxygen コメントを付ける\n"
    ),
}


def _camel(sid: str, t: float, cwd: str, **fields: Any) -> dict[str, Any]:
    return {"sessionId": sid, "timestamp": int(t * 1000), "cwd": cwd, **fields}


def _snake(name: str, sid: str, t: float, cwd: str, **fields: Any) -> dict[str, Any]:
    iso = datetime.fromtimestamp(t, tz=timezone.utc).isoformat().replace("+00:00", "Z")
    return {"hook_event_name": name, "session_id": sid, "timestamp": iso, "cwd": cwd, **fields}


def sample_payloads(repo: str, now: float | None = None) -> list[tuple[str, dict[str, Any]]]:
    now = now or time.time()
    out: list[tuple[str, dict[str, Any]]] = []
    ok = lambda text="ok": {"resultType": "success", "textResultForLlm": text}  # noqa: E731
    make_fail = "make: *** No rule to make target 'test'.  Stop."

    def camel_session(sid: str, start: float, steps: list[tuple[str, dict[str, Any]]]) -> None:
        for i, (name, fields) in enumerate(steps):
            out.append((name, _camel(sid, start + i * 60, repo, **fields)))

    def snake_session(sid: str, start: float, steps: list[tuple[str, dict[str, Any]]]) -> None:
        for i, (name, fields) in enumerate(steps):
            out.append((name, _snake(name, sid, start + i * 60, repo, **fields)))

    day = 86400
    camel_session("cli-a1", now - 6 * day, [
        ("sessionStart", {"source": "new"}),
        ("userPromptSubmitted", {"prompt": tr('MediaPlayerクラスに再生位置のシーク機能を追加して', 'Add seeking to the MediaPlayer class')}),
        ("postToolUse", {"toolName": "edit", "toolArgs": {"path": f"{repo}/src/media/player.cpp"}, "toolResult": ok()}),
        ("postToolUseFailure", {"toolName": "bash", "toolArgs": {"command": "make test"}, "error": make_fail}),
        ("postToolUse", {"toolName": "bash", "toolArgs": {"command": "ctest --test-dir build"}, "toolResult": ok("100% tests passed")}),
        ("userPromptSubmitted", {"prompt": tr('printfじゃなくてログはLOG_INFOマクロを使って。printfは禁止です', 'Do not use printf. Always log with the LOG_INFO macro.')}),
        ("postToolUse", {"toolName": "edit", "toolArgs": {"path": f"{repo}/src/media/player.cpp"}, "toolResult": ok()}),
        ("permissionRequest", {"toolName": "bash", "toolInput": {"command": "git push origin feature/seek"}}),
        ("agentStop", {"stopReason": "end_turn"}),
        ("sessionEnd", {"reason": "complete"}),
    ])
    snake_session("vsc-b2", now - 5 * day, [
        ("SessionStart", {"source": "new"}),
        ("UserPromptSubmit", {"prompt": tr('このPRの差分をレビューして、MISRA C++の観点で問題を指摘して', 'Review this PR for MISRA C++ issues')}),
        ("PostToolUse", {"tool_name": "run_in_terminal", "tool_input": {"command": "git diff main...HEAD"}, "tool_response": "diff --git ..."}),
        ("UserPromptSubmit", {"prompt": tr('例外は使わないで。エラーはResult型で返すようにして', 'Do not use exceptions. Return errors with Result.')}),
        ("PostToolUse", {"tool_name": "replace_string_in_file", "tool_input": {"filePath": f"{repo}/src/media/decoder.cpp"}, "tool_response": "ok"}),
        ("PreCompact", {"trigger": "auto"}),
        ("Stop", {}),
    ])
    camel_session("cli-c3", now - 4 * day, [
        ("userPromptSubmitted", {"prompt": tr('ビルドエラーを直して', 'Fix the build errors')}),
        ("postToolUseFailure", {"toolName": "bash", "toolArgs": {"command": "make test"}, "error": make_fail}),
        ("postToolUse", {"toolName": "bash", "toolArgs": {"command": "ctest --test-dir build"}, "toolResult": ok()}),
        ("userPromptSubmitted", {"prompt": tr('printfは使わないで、LOG_INFOを使ってって言ったよね', 'Do not use printf. Always log with the LOG_INFO macro.')}),
        ("postToolUse", {"toolName": "edit", "toolArgs": {"path": f"{repo}/src/media/decoder.cpp"}, "toolResult": ok()}),
        ("permissionRequest", {"toolName": "bash", "toolInput": {"command": "git push origin fix/build"}}),
        ("userPromptSubmitted", {"prompt": tr('コミット前に必ずclang-formatをかけて', 'Always run clang-format before committing')}),
        ("postToolUse", {"toolName": "bash", "toolArgs": {"command": "clang-format -i src/media/decoder.cpp"}, "toolResult": ok()}),
        ("postToolUse", {"toolName": "bash", "toolArgs": {"command": "cmake --build build -j8"}, "toolResult": ok()}),
        ("sessionEnd", {"reason": "complete"}),
    ])
    snake_session("vsc-d4", now - 3 * day, [
        ("UserPromptSubmit", {"prompt": tr('このPRの差分をレビューして。MISRA C++的にまずいところを指摘して', 'Review this PR for MISRA C++ issues')}),
        ("PostToolUse", {"tool_name": "run_in_terminal", "tool_input": {"command": "git diff main...HEAD"}, "tool_response": "diff --git ..."}),
        ("UserPromptSubmit", {"prompt": tr('例外じゃなくてResult型でエラーを返して', 'Do not use exceptions. Return errors with Result.')}),
        ("PostToolUse", {"tool_name": "editFiles", "tool_input": {"files": [f"{repo}/src/hal/audio_out.cpp"]}, "tool_response": "ok"}),
        ("Stop", {}),
    ])
    camel_session("cli-e5", now - 2 * day, [
        ("userPromptSubmitted", {"prompt": tr('ビルドエラーを直して', 'Fix the build errors')}),
        ("postToolUse", {"toolName": "bash", "toolArgs": {"command": "cmake --build build -j8"}, "toolResult": ok()}),
        ("postToolUse", {"toolName": "edit", "toolArgs": {"path": f"{repo}/src/hal/audio_out.cpp"}, "toolResult": ok()}),
        ("userPromptSubmitted", {"prompt": tr('勝手にgit pushしないで。pushは人がやります', 'Never run git push. A person will push the changes.')}),
        ("permissionRequest", {"toolName": "bash", "toolInput": {"command": "git push origin fix/audio"}}),
        ("userPromptSubmitted", {"prompt": tr('コミット前に必ずclang-formatをかけてね', 'Always run clang-format before committing')}),
        ("errorOccurred", {"error": {"message": "Request timed out", "name": "TimeoutError"}, "errorContext": "model_call", "recoverable": True}),
        ("sessionEnd", {"reason": "complete"}),
    ])
    camel_session("cli-f6", now - 1 * day, [
        ("userPromptSubmitted", {"prompt": tr('このPRの差分をレビューして、MISRA C++の観点でコメントして', 'Review this PR for MISRA C++ issues')}),
        ("postToolUse", {"toolName": "bash", "toolArgs": {"command": "git diff main...HEAD"}, "toolResult": ok()}),
        ("postToolUse", {"toolName": "bash", "toolArgs": {"command": "cmake --build build -j8"}, "toolResult": ok()}),
        ("userPromptSubmitted", {"prompt": tr('ビルドエラーを直して', 'Fix the build errors')}),
        ("postToolUseFailure", {"toolName": "bash", "toolArgs": {"command": "make test"}, "error": make_fail}),
        ("postToolUse", {"toolName": "bash", "toolArgs": {"command": "ctest --test-dir build"}, "toolResult": ok()}),
        ("postToolUse", {"toolName": "edit", "toolArgs": {"path": f"{repo}/src/media/player.cpp"}, "toolResult": ok()}),
        ("permissionRequest", {"toolName": "bash", "toolInput": {"command": "git push origin fix/player"}}),
        ("userPromptSubmitted", {"prompt": tr(
            'このトークン ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 でCIを再実行して',
            'Rerun CI with this token ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789',
        )}),
        ("preCompact", {"trigger": "auto"}),
        ("sessionEnd", {"reason": "complete"}),
    ])
    return out


def build_sample_repo(repo: Path) -> None:
    for rel, content in SAMPLE_FILES.items():
        if english() and rel == ".github/copilot-instructions.md":
            content = ("# Project instructions\n\n- Use C++17\n- Use LOG_INFO / LOG_ERROR for logging\n"
                       "- Add Doxygen comments to public APIs\n")
        target = repo / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    run = lambda *a: subprocess.run(["git", *a], cwd=str(repo), check=True, capture_output=True)  # noqa: E731
    run("init", "-q", "-b", "main")
    run("add", ".")
    run("-c", "user.name=tsumugi-demo", "-c", "user.email=demo@example.invalid", "commit", "-q", "-m", "initial")


def run_demo(args: argparse.Namespace) -> int:
    base = Path(args.dir).resolve() if args.dir else Path(tempfile.mkdtemp(prefix="tsumugi-demo-"))
    base.mkdir(parents=True, exist_ok=True)
    os.environ["TSUMUGI_HOME"] = str(base / "home")
    os.environ["TSUMUGI_CONFIG_HOME"] = str(base / "config")

    # imports after env is set so that every path resolves inside the demo directory
    from . import hooks, paths
    from .capture import capture
    from .config import DEFAULT_CONFIG_TOML
    from .ingest import ingest_all
    from .pipeline import run_cycle
    from .store import Store

    repo = base / "ivi-media-player"
    if not (repo / ".git").exists():
        build_sample_repo(repo)
    paths.register_repo(repo)
    hooks.install_workspace(repo)
    cfg_text = DEFAULT_CONFIG_TOML
    if english():
        cfg_text = cfg_text.replace('language = "ja"', 'language = "en"', 1)
    cfg_text = cfg_text.replace('kind = "auto"', f'kind = "{args.engine}"')
    if args.model:
        cfg_text = cfg_text.replace('model = ""', f'model = "{args.model}"', 1)
    if args.base_url:
        cfg_text = cfg_text.replace('base_url = "http://localhost:11434/v1"', f'base_url = "{args.base_url}"')
    (paths.repo_work_dir(repo) / "config.toml").write_text(cfg_text, encoding="utf-8")

    payloads = sample_payloads(str(repo))
    written = sum(capture(name, json.dumps(payload, ensure_ascii=False)) for name, payload in payloads)
    store = Store()
    stats = ingest_all(store)
    print(tr('デモ用リポジトリ: {0}', 'Demo repository: {0}').format(repo))
    print(tr('サンプルのhookイベント {0} 件 → 記録 {1} 件 → 取り込み {2} 件', 'Sample events {0} → recorded {1} → imported {2}').format(len(payloads), written, stats['inserted']))
    print(tr('エンジン: {0}{1}', 'Engine: {0}{1}').format(args.engine, ' / ' + args.model if args.model else ''))
    print(tr('提案を作成中...', 'Generating proposals…'))

    def progress(sig: Any, proposal: Any, entry: dict[str, Any]) -> None:
        note = tr('（LLM失敗→規則ベース）', '(LLM failed, using rules instead)') if entry.get("llm_error") else ""
        print(f"  - {sig.kind:<19} → {proposal.kind:<11} {proposal.title[:46]} {note}")

    result = run_cycle(repo, store, args.engine, "stage", progress)
    if result.get("handoff"):
        print(f"digest: {result['digest']}")
        print(tr(
            'VS Codeで ivi-media-player を開き、チャットで /tsumugi-distill を実行 → `tsumugi apply --repo <path>`',
            'Open ivi-media-player in VS Code, run /tsumugi-distill in Chat and then `tsumugi apply --repo <path>`',
        ))
        return 0
    print(tr('\n下書き: {0}', '\nDrafts: {0}').format(result['dir']))
    for rel in result["files"]:
        print(f"  {rel}")
    for pid, reason in result.get("blocked", {}).items():
        print(tr('  生成保留: {0}: {1}', '  Blocked: {0}: {1}').format(pid, reason))
    print(tr('レポート: {0}\n', 'Report: {0}\n').format(result['report']))
    report = Path(result["report"]).read_text(encoding="utf-8").splitlines()
    print("\n".join(report[:24]))
    print("…")
    return 0
