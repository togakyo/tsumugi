"""Shared test helpers: an isolated tsumugi home and a throwaway git repository."""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path


class TsumugiTestCase(unittest.TestCase):
    """Each test gets its own TSUMUGI_HOME / TSUMUGI_CONFIG_HOME and an empty git repo."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="tsumugi-test-")
        self.tmp = Path(self._tmp.name)
        self._env = {k: os.environ.get(k) for k in ("TSUMUGI_HOME", "TSUMUGI_CONFIG_HOME", "COPILOT_HOME",
                                                    "CLAUDE_CONFIG_DIR", "CODEX_HOME", "TSUMUGI_LANG")}
        os.environ["TSUMUGI_LANG"] = "ja"  # not the language of the machine that runs the tests
        os.environ["TSUMUGI_HOME"] = str(self.tmp / "home")
        os.environ["TSUMUGI_CONFIG_HOME"] = str(self.tmp / "config")
        os.environ["COPILOT_HOME"] = str(self.tmp / "copilot")
        os.environ["CLAUDE_CONFIG_DIR"] = str(self.tmp / "claude")  # the agents' logs, never the real ones
        os.environ["CODEX_HOME"] = str(self.tmp / "codex")
        self.repo = self.make_repo(self.tmp / "repo")

    def tearDown(self) -> None:
        for key, value in self._env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self._tmp.cleanup()

    @staticmethod
    def git(repo: Path, *args: str) -> str:
        proc = subprocess.run(["git", *args], cwd=str(repo), check=True, capture_output=True, text=True)
        return proc.stdout.strip()

    def make_repo(self, path: Path, files: dict[str, str] | None = None) -> Path:
        path.mkdir(parents=True, exist_ok=True)
        for rel, content in (files or {"README.md": "# test\n"}).items():
            target = path / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
        self.git(path, "init", "-q", "-b", "main")
        self.git(path, "add", ".")
        self.git(path, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "init")
        return path.resolve()

    def register(self, repo: Path | None = None) -> None:
        from tsumugi import paths

        paths.register_repo(repo or self.repo)

    def feed(self, payloads: list[tuple[str, dict]]) -> int:
        from tsumugi.capture import capture

        return sum(capture(name, json.dumps(p, ensure_ascii=False)) for name, p in payloads)
