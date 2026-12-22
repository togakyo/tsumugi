"""Write fake Claude Code session logs for a sandbox repo, so proposals have Claude Code evidence.

The sandbox's captured sessions are all Copilot (CLI and VS Code). With these, the pre-evaluation shows
"only Copilot reads the output". Writes under $CLAUDE_CONFIG_DIR only (env.sh points it into the sandbox).
Usage: $PY claude-sessions.py <repo> [sessions]   then: tsumugi import --claude-code --repo <repo>"""
import json
import os
import sys
import time
from pathlib import Path

repo = str(Path(sys.argv[1]).resolve())
count = int(sys.argv[2]) if len(sys.argv) > 2 else 3
home = os.environ.get("CLAUDE_CONFIG_DIR")
if not home or "TSUMUGI_HOME" not in os.environ:
    sys.exit("claude-sessions.py: load the sandbox env.sh first (it must not write to your real ~/.claude)")
now = time.time()


def iso(t):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


for n in range(count):
    sid, start, records = f"cc-{Path(repo).name}-{n}", now - (count - n) * 86400 + 3600, []

    def add(kind, content, dt, **extra):
        records.append({"type": kind, "sessionId": sid, "cwd": repo, "timestamp": iso(start + dt),
                        "message": {"role": kind, "content": content}, **extra})

    add("user", [{"type": "text", "text": "decoder.cpp のエラー処理を直して"}], 0)
    add("assistant", [{"type": "tool_use", "id": f"e{n}", "name": "Edit",
                       "input": {"file_path": f"{repo}/src/media/decoder.cpp", "old_string": "a", "new_string": "b"}}], 10)
    add("user", [{"type": "tool_result", "tool_use_id": f"e{n}", "content": "ok"}], 20, toolUseResult={"stdout": "ok"})
    add("user", [{"type": "text", "text": "コードのコメントは必ず日本語で書いて。英語のコメントは禁止です"}], 30)
    add("assistant", [{"type": "text", "text": "直しました"}], 40)
    path = Path(home) / "projects" / f"-{Path(repo).name}" / f"{sid}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n", encoding="utf-8")
print(f"wrote {count} Claude Code sessions for {Path(repo).name}")
