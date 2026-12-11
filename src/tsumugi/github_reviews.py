"""Collect review comments from merged pull requests (server-side source, uses `gh`)."""
from __future__ import annotations

import json
import shutil
import subprocess
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from .capture import sanitize
from .config import load_config
from .redact import Redactor
from .store import Store


def _gh_json(args: list[str], cwd: Path) -> Any:
    proc = subprocess.run(["gh", *args], cwd=str(cwd), capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip()[:300])
    return json.loads(proc.stdout or "null")


def _ts(value: str) -> float:
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except (ValueError, AttributeError):
        return time.time()


def mine_reviews(repo_root: Path, store: Store, since_days: int = 30, max_prs: int = 40) -> dict[str, int]:
    if not shutil.which("gh"):
        raise RuntimeError("gh コマンドが見つかりません")
    name = _gh_json(["repo", "view", "--json", "nameWithOwner"], repo_root)["nameWithOwner"]
    cutoff = time.time() - since_days * 86400
    pulls = _gh_json(["api", f"repos/{name}/pulls?state=closed&sort=updated&direction=desc&per_page={max_prs}"], repo_root) or []
    cfg = load_config(repo_root)
    redactor = Redactor(cfg)
    stats = {"prs": 0, "comments": 0, "inserted": 0}
    events = []
    for pr in pulls:
        if not pr.get("merged_at") or _ts(pr["merged_at"]) < cutoff:
            continue
        stats["prs"] += 1
        number = pr["number"]
        items = _gh_json(["api", f"repos/{name}/pulls/{number}/comments?per_page=100"], repo_root) or []
        items += [r for r in (_gh_json(["api", f"repos/{name}/pulls/{number}/reviews?per_page=100"], repo_root) or []) if r.get("body")]
        for item in items:
            body = str(item.get("body") or "").strip()
            if not body:
                continue
            login = str((item.get("user") or {}).get("login") or "")
            stats["comments"] += 1
            events.append(sanitize({
                "ts": _ts(item.get("created_at") or item.get("submitted_at") or ""),
                "session_id": f"pr#{number}", "repo": str(repo_root), "cwd": str(repo_root),
                "source": "github", "format": "github", "event": "review_comment", "text": body,
                "tool_name": "", "tool_input": "", "tool_result": "", "result_type": "",
                "extra": {"path": item.get("path") or "", "reviewer": "bot" if login.endswith("[bot]") or "copilot" in login.lower() else "human"},
            }, cfg, redactor))
    stats["inserted"] = store.insert_events(events)
    return stats
