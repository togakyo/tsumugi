"""Guidance appended to a file that belongs to the project, not to tsumugi: AGENTS.md, the only place Codex
reads project instructions from (one file per folder, no includes).

Everywhere else tsumugi only creates new files. Here it appends one marked block per proposal and, on
undo, removes exactly the bytes it added. Nothing else in the file is ever rewritten."""
from __future__ import annotations

import os
import re
import stat
import tempfile
from pathlib import Path

FILES = frozenset({"AGENTS.md"})
LIMIT = 512_000
_ID = re.compile(r"[A-Za-z0-9_.-]+")


def is_block(rel: str) -> bool:
    return rel in FILES


def markers(pid: str) -> tuple[bytes, bytes]:
    if not _ID.fullmatch(pid):
        raise ValueError(f"unsafe block id: {pid}")
    return f"<!-- tsumugi:begin {pid} -->".encode(), f"<!-- tsumugi:end {pid} -->".encode()


def wrap(pid: str, body: str) -> str:
    begin, end = markers(pid)
    return f"{begin.decode()}\n{body.strip()}\n{end.decode()}\n"


def owner(block: str) -> str:
    found = re.match(r"<!-- tsumugi:begin ([A-Za-z0-9_.-]+) -->\n", block)
    if not found:
        raise ValueError("not a tsumugi block")
    return found.group(1)


def span(data: bytes, pid: str) -> tuple[int, int] | None:
    """Where this proposal's block is, if it appears exactly once and intact."""
    begin, end = markers(pid)
    if data.count(begin) != 1 or data.count(end) != 1:
        return None
    start, stop = data.find(begin), data.find(end)
    if stop < start or (start and data[start - 1:start] != b"\n"):
        return None
    stop += len(end)
    if data[stop:stop + 1] == b"\n":
        stop += 1
    return start, stop


def separator(old: bytes) -> bytes:
    """A blank line between the existing text and the block."""
    if not old:
        return b""
    return (b"" if old.endswith(b"\n") else b"\n") + b"\n"


def read(target: Path) -> bytes | None:
    """The current bytes, or None when the file does not exist yet."""
    if not target.exists():
        return None
    if target.is_symlink() or not target.is_file() or target.stat().st_size > LIMIT:
        raise ValueError(f"cannot append to {target.name}: not a regular file or larger than {LIMIT} bytes")
    return target.read_bytes()


def state(old: bytes | None, block: str) -> str:
    """absent: can be appended · present: this exact block is there · stale: another version is there."""
    pid, data = owner(block), old or b""
    if markers(pid)[0] not in data:
        return "absent"
    where = span(data, pid)
    return "present" if where and data[where[0]:where[1]] == block.encode() else "stale"


def appended(old: bytes | None, block: str) -> bytes:
    data = old or b""
    return data + separator(data) + block.encode()


def replace(target: Path, expected: bytes | None, data: bytes) -> None:
    """Write next to the file and swap it in, only if nobody changed it in between."""
    if expected is None:
        with target.open("xb") as fh:  # created by us: never claim a file that appeared meanwhile
            fh.write(data)
        return
    mode = stat.S_IMODE(target.stat().st_mode)
    fd, name = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.tsumugi-")
    temp = Path(name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(temp, mode)
        if read(target) != expected:
            raise ValueError(f"{target.name} changed during the update; nothing was written")
        os.replace(temp, target)
    finally:
        temp.unlink(missing_ok=True)


def removed(data: bytes, pid: str, sep: bytes) -> bytes | None:
    """The file without this block and the blank line added before it, or None if it is not intact."""
    where = span(data, pid)
    if where is None:
        return None
    start, stop = where
    if sep and data[start - len(sep):start] == sep:
        start -= len(sep)
    return data[:start] + data[stop:]
