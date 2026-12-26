"""Local SQLite store for events, proposals and run history (never leaves the machine)."""
from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from pathlib import Path
from typing import Any, Iterable

from . import paths
from .textutil import typed_text

_SCHEMA = """
CREATE TABLE IF NOT EXISTS events(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  dedupe TEXT UNIQUE,
  ts REAL, session_id TEXT, repo TEXT, cwd TEXT, source TEXT, format TEXT,
  event TEXT, text TEXT, tool_name TEXT, tool_input TEXT, tool_result TEXT, result_type TEXT,
  extra TEXT
);
CREATE INDEX IF NOT EXISTS idx_events_repo_ts ON events(repo, ts);
CREATE TABLE IF NOT EXISTS proposals(
  fingerprint TEXT NOT NULL, id TEXT, repo TEXT NOT NULL, kind TEXT, title TEXT,
  status TEXT, created REAL, updated REAL, review_status TEXT NOT NULL DEFAULT 'pending',
  deploy_status TEXT NOT NULL DEFAULT 'none', PRIMARY KEY(repo, fingerprint)
);
CREATE TABLE IF NOT EXISTS runs(id INTEGER PRIMARY KEY AUTOINCREMENT, repo TEXT, ts REAL, summary TEXT);
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS deployments(id TEXT PRIMARY KEY, repo TEXT, ts REAL, status TEXT, manifest TEXT);
CREATE TABLE IF NOT EXISTS audit(repo TEXT, ts REAL, action TEXT, proposal_id TEXT, revision TEXT);
"""

_EVENT_COLUMNS = (
    "ts", "session_id", "repo", "cwd", "source", "format", "event", "text",
    "tool_name", "tool_input", "tool_result", "result_type", "extra",
)


def dedupe_key(event: dict[str, Any]) -> str:
    # A final result must not collide with a start saved as success by older importers,
    # or with another copy of the same command started in the same second.
    process = (event.get("extra") or {}).get("codex_process")
    if event.get("source") == "codex-log" and type(process) is int:
        raw = f"codex-process|{event['session_id']}|{event['ts']}|{process}"
        return hashlib.sha1(raw.encode("utf-8")).hexdigest()
    raw = "|".join(
        [
            str(event.get("session_id", "")),
            str(event.get("event", "")),
            str(int(float(event.get("ts", 0)))),
            str(event.get("tool_name", "")),
            str(event.get("text", ""))[:300],
            str(event.get("tool_input", ""))[:300],
        ]
    )
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


class Store:
    def __init__(self, path: Path | None = None):
        self.path = Path(path or paths.db_path())
        self.conn = sqlite3.connect(str(self.path), timeout=30)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(_SCHEMA)
        self._migrate_proposals()
        self._migrate_notices()
        self.conn.commit()

    def _migrate_proposals(self) -> None:
        # Serialize migration across processes; never discard legacy rows.
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            columns = {r[1] for r in self.conn.execute("PRAGMA table_info(proposals)")}
            if "review_status" not in columns:
                self.conn.execute("ALTER TABLE proposals RENAME TO proposals_legacy")
                self.conn.execute("CREATE TABLE proposals(" + _SCHEMA.split("CREATE TABLE IF NOT EXISTS proposals(", 1)[1].split(";", 1)[0])
                self.conn.execute("""INSERT INTO proposals(fingerprint,id,repo,kind,title,status,created,updated,review_status,deploy_status)
                    SELECT fingerprint,id,repo,kind,title,status,created,updated,
                    CASE WHEN status IN ('accepted','rejected') THEN status ELSE 'pending' END,
                    CASE WHEN status IN ('staged','applied','pr') THEN status ELSE 'none' END FROM proposals_legacy""")
                self.conn.execute("DROP TABLE proposals_legacy")
            if "revision" not in {r[1] for r in self.conn.execute("PRAGMA table_info(proposals)")}:
                self.conn.execute("ALTER TABLE proposals ADD COLUMN revision TEXT NOT NULL DEFAULT ''")
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise

    def _migrate_notices(self) -> None:
        """Once: client messages that hooks delivered as prompts. The text and the dedupe key stay."""
        if self.get_meta("notices-v1"):
            return
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            rows = self.conn.execute("SELECT id, text FROM events WHERE event='prompt' AND source='hook' "
                                     "AND ltrim(text) LIKE '<%'").fetchall()
            self.conn.executemany("UPDATE events SET event='notice' WHERE id=?",
                                  [(row["id"],) for row in rows if not typed_text(row["text"]).strip()])
            self.conn.execute("INSERT OR REPLACE INTO meta(key,value) VALUES ('notices-v1','done')")
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise

    def close(self) -> None:
        self.conn.close()

    def __del__(self) -> None:
        try:
            self.conn.close()
        except Exception:  # noqa: BLE001 - interpreter shutdown
            pass

    # ---- events -------------------------------------------------------
    def insert_events(self, events: Iterable[dict[str, Any]]) -> int:
        inserted = 0
        cur = self.conn.cursor()
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            cutoffs = {}
            for ev in events:
                repo = str(ev.get("repo", ""))
                if repo not in cutoffs:
                    cutoffs[repo] = float(self.get_meta("retention-cutoff:" + repo, "0"))
                if float(ev.get("ts") or time.time()) < cutoffs[repo]:
                    continue
                row = [ev.get(col, "") for col in _EVENT_COLUMNS]
                row[_EVENT_COLUMNS.index("extra")] = json.dumps(ev.get("extra") or {}, ensure_ascii=False)
                row[_EVENT_COLUMNS.index("ts")] = float(ev.get("ts") or time.time())
                if ev.get("event") == "prompt" and ev.get("source") == "hook" and ev.get("text"):
                    # Hooks report client messages as prompts too. They are not the person's words.
                    typed = typed_text(ev["text"])
                    if typed.strip():
                        row[_EVENT_COLUMNS.index("text")] = typed
                    else:
                        row[_EVENT_COLUMNS.index("event")] = "notice"
                try:
                    cur.execute(
                        f"INSERT INTO events(dedupe,{','.join(_EVENT_COLUMNS)}) VALUES (?{',?' * len(_EVENT_COLUMNS)})",
                        [dedupe_key(ev), *row],
                    )
                    inserted += 1
                except sqlite3.IntegrityError:
                    continue
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise
        return inserted

    def events(self, repo: str, since_ts: float = 0.0) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM events WHERE repo = ? AND ts >= ? ORDER BY ts, id", (repo, since_ts)
        ).fetchall()
        out = []
        for row in rows:
            item = dict(row)
            try:
                item["extra"] = json.loads(item.get("extra") or "{}")
            except ValueError:
                item["extra"] = {}
            out.append(item)
        return out

    def count_events(self, repo: str | None = None, event: str | None = None, since_ts: float = 0.0,
                     *, source: str | None = None) -> int:
        sql = "SELECT COUNT(*) FROM events WHERE ts >= ?"
        args: list[Any] = [since_ts]
        if repo is not None:
            sql += " AND repo = ?"
            args.append(repo)
        if event is not None:
            sql += " AND event = ?"
            args.append(event)
        if source is not None:
            sql += " AND source = ?"
            args.append(source)
        return int(self.conn.execute(sql, args).fetchone()[0])

    def last_event_ts(self, repo: str | None = None) -> float:
        if repo is None:
            row = self.conn.execute("SELECT MAX(ts) FROM events").fetchone()
        else:
            row = self.conn.execute("SELECT MAX(ts) FROM events WHERE repo = ?", (repo,)).fetchone()
        return float(row[0] or 0.0)

    # ---- proposals ----------------------------------------------------
    def proposal_status(self, fingerprint: str, repo: str) -> str | None:
        row = self.conn.execute("SELECT review_status FROM proposals WHERE repo = ? AND fingerprint = ?", (repo, fingerprint)).fetchone()
        return str(row[0]) if row else None

    def upsert_proposal(self, fingerprint: str, pid: str, repo: str, kind: str, title: str, status: str) -> None:
        now = time.time()
        deploy = status if status in ("staged", "applied", "branch", "pushed", "pr") else "none"
        self.conn.execute(
            """INSERT INTO proposals(fingerprint,id,repo,kind,title,status,created,updated,deploy_status)
               VALUES (?,?,?,?,?,?,?,?,?)
               ON CONFLICT(repo,fingerprint) DO UPDATE SET
               deploy_status=CASE WHEN excluded.deploy_status='none' OR
                 (excluded.deploy_status='staged' AND proposals.deploy_status IN ('applied','branch','pushed','pr'))
                 THEN proposals.deploy_status ELSE excluded.deploy_status END,
               status=CASE WHEN proposals.review_status != 'pending' OR excluded.deploy_status='none' OR
                 (excluded.deploy_status='staged' AND proposals.deploy_status IN ('applied','branch','pushed','pr'))
                 THEN proposals.status ELSE excluded.status END,
               updated=excluded.updated, id=excluded.id, title=excluded.title""",
            (fingerprint, pid, repo, kind, title, status, now, now, deploy),
        )
        self.conn.commit()

    def set_status_by_id(self, pid: str, status: str, repo: str) -> int:
        if status not in ("accepted", "rejected", "pending"):
            raise ValueError("invalid review status")
        cur = self.conn.execute(
            "UPDATE proposals SET review_status = ?, status = ?, updated = ? WHERE repo = ? AND (id = ? OR fingerprint = ?)",
            (status, status, time.time(), repo, pid, pid),
        )
        self.conn.execute("INSERT INTO audit SELECT repo, ?, ?, id, revision FROM proposals WHERE repo=? AND (id=? OR fingerprint=?)", (time.time(),status,repo,pid,pid))
        self.conn.commit()
        return cur.rowcount

    def note_review(self, fingerprint: str, action: str, repo: str) -> None:
        """Audit a review decision that does not change the review status, such as a snooze."""
        self.conn.execute("INSERT INTO audit SELECT repo, ?, ?, id, revision FROM proposals WHERE repo=? AND fingerprint=?",
                          (time.time(), action, repo, fingerprint))
        self.conn.commit()

    def proposals(self, repo: str) -> list[dict[str, Any]]:
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM proposals WHERE repo = ? ORDER BY updated DESC", (repo,)
        ).fetchall()]

    # ---- runs / meta --------------------------------------------------

    _GENERATION = dict(copilot=0, openai=0, heuristic=0, quota=0, errors=0, reused=0, limit=0)

    def record_generation(self, repo: str, log: list[dict[str, Any]]) -> None:
        """Keep one aggregate per project, independent of daemon run watermarks.
        A cycle that sent nothing (every signal suppressed) keeps the previous aggregate."""
        if not log:
            return
        summary = dict(self._GENERATION, ts=time.time())
        for entry in log:
            if entry.get("fallback_reason") == "copilot_monthly_quota":
                summary["quota"] += 1
            elif entry.get("fallback_reason") == "request_limit":
                summary["limit"] += 1
            elif "llm_error" in entry and entry.get("engine") == "heuristic":
                summary["errors"] += 1  # an error answered from an earlier LLM result did not fall back
            if "proposal" in entry and entry.get("cache") == "hit":
                summary["reused"] += 1
            if "proposal" in entry:
                engine = str(entry.get("engine") or "heuristic").split(":", 1)[0]
                # make_engine builds only Copilot CLI and OpenAI-compatible engines.
                summary[{"copilot-cli": "copilot", "heuristic": "heuristic"}.get(engine, "openai")] += 1
        self.set_meta("generation:" + repo, json.dumps(summary))

    def last_generation(self, repo: str) -> dict[str, Any] | None:
        try:
            data = json.loads(self.get_meta("generation:" + repo) or "null")
            return {**self._GENERATION, **data, "ts": float(data["ts"])} if isinstance(data, dict) else None
        except (ValueError, TypeError, KeyError):
            return None

    def record_run(self, repo: str, summary: dict[str, Any]) -> None:
        self.conn.execute(
            "INSERT INTO runs(repo, ts, summary) VALUES (?,?,?)",
            (repo, time.time(), json.dumps(summary, ensure_ascii=False)),
        )
        self.conn.commit()

    def last_run(self, repo: str) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT ts, summary FROM runs WHERE repo = ? ORDER BY ts DESC LIMIT 1", (repo,)
        ).fetchone()
        if not row:
            return None
        try:
            summary = json.loads(row["summary"])
        except ValueError:
            summary = {}
        return {"ts": float(row["ts"]), "summary": summary}

    def get_meta(self, key: str, default: str = "") -> str:
        row = self.conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return str(row[0]) if row else default

    def meta_prefix(self, prefix: str) -> dict[str, str]:
        rows = self.conn.execute("SELECT key, value FROM meta WHERE substr(key, 1, ?) = ?", (len(prefix), prefix))
        return {str(k): str(v) for k, v in rows.fetchall()}

    def delete_meta(self, keys: list[str]) -> None:
        if keys:
            self.conn.executemany("DELETE FROM meta WHERE key = ?", [(k,) for k in keys])
            self.conn.commit()

    def set_meta(self, key: str, value: str) -> None:
        self.conn.execute(
            "INSERT INTO meta(key,value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )
        self.conn.commit()

    def prune_events(self, repo: str, cutoff: float, *, execute: bool = False) -> int:
        if not execute:
            return int(self.conn.execute("SELECT COUNT(*) FROM events WHERE repo=? AND ts<?", (repo,cutoff)).fetchone()[0])
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            key = "retention-cutoff:" + repo
            cutoff = max(cutoff, float(self.get_meta(key, "0")))
            self.conn.execute("INSERT INTO meta VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",(key,str(cutoff)))
            count = self.conn.execute("DELETE FROM events WHERE repo=? AND ts<?",(repo,cutoff)).rowcount
            self.conn.commit()
            return count
        except Exception:
            self.conn.rollback()
            raise
