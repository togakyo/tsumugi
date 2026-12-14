"""LLM engines: OpenAI-compatible HTTP (local LLMs, Azure, ...) and Copilot CLI."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from .language import tr


class EngineError(RuntimeError):
    pass


class CopilotQuotaError(EngineError):
    """Further requests in this generation cycle would hit the same monthly limit."""


_THINK = re.compile(r"<think>[\s\S]*?</think>", re.IGNORECASE)


def extract_json(text: str) -> Any:
    """Pull the first JSON value out of model output (code fences, chatter, <think> blocks)."""
    if text is None:
        return None
    text = _THINK.sub("", str(text)).strip()
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
    candidates = [fence.group(1)] if fence else []
    start = min([i for i in (text.find("{"), text.find("[")) if i != -1], default=-1)
    if start != -1:
        candidates.append(_balanced(text, start))
    candidates.append(text)
    for cand in candidates:
        if not cand:
            continue
        for attempt in (cand, _repair(cand)):
            try:
                return json.loads(attempt)
            except ValueError:
                continue
    return None


def _balanced(text: str, start: int) -> str:
    opener = text[start]
    closer = "}" if opener == "{" else "]"
    depth, in_str, esc = 0, False, False
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch in "{[":
            depth += 1
        elif ch in "}]":
            depth -= 1
            if depth == 0 and ch == closer:
                return text[start: i + 1]
    return text[start:]


def _repair(text: str) -> str:
    text = text.replace("“", '"').replace("”", '"').replace("’", "'")
    text = re.sub(r",\s*([}\]])", r"\1", text)
    return text


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def external_allowed(ecfg: dict[str, Any]) -> bool:
    return ecfg.get("allow_external") is True


def local_endpoint(url: str) -> bool:
    parsed = urllib.parse.urlsplit(url)
    return parsed.scheme in ("http", "https") and parsed.hostname in ("localhost", "127.0.0.1", "::1") and not parsed.username and not parsed.password


class OpenAICompatEngine:
    """POST {base_url}/chat/completions. Works with Ollama, LM Studio, Foundry Local, vLLM, Azure, ..."""

    name = "openai"

    def __init__(self, ecfg: dict[str, Any]):
        self.base_url = str(ecfg.get("base_url") or "http://localhost:11434/v1").rstrip("/")
        self.model = str(ecfg.get("model") or "")
        self.timeout = float(ecfg.get("timeout_sec", 180))
        self.temperature = float(ecfg.get("temperature", 0.2))
        self.max_tokens = int(ecfg.get("max_tokens", 1500))
        self.json_mode = bool(ecfg.get("json_mode", True))
        key_env = str(ecfg.get("api_key_env") or "")
        self.api_key = os.environ.get(key_env, "") if key_env else ""
        host = urllib.parse.urlparse(self.base_url).hostname or ""
        if not local_endpoint(self.base_url) and not external_allowed(ecfg):
            raise EngineError("external endpoint blocked; set engine.allow_external=true explicitly")
        handlers = [NoRedirect()]
        if local_endpoint(self.base_url):
            handlers.append(urllib.request.ProxyHandler({}))
        self._opener = urllib.request.build_opener(*handlers)

    @property
    def label(self) -> str:
        return f"openai:{self.model}"

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
            headers["api-key"] = self.api_key  # Azure style
        return headers

    def ping(self, timeout: float = 3.0) -> tuple[bool, str]:
        req = urllib.request.Request(self.base_url + "/models", headers=self._headers())
        try:
            with self._opener.open(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace") or "{}")
        except (urllib.error.URLError, OSError, ValueError) as exc:
            return False, str(exc)
        ids = [str(m.get("id")) for m in data.get("data", []) if isinstance(m, dict)]
        if self.model and ids and self.model not in ids:
            return False, f"model '{self.model}' not found. available: {', '.join(ids[:8])}"
        return True, ", ".join(ids[:8])

    def complete(self, system: str, user: str) -> str:
        if not self.model:
            raise EngineError(tr('engine.model が未設定です（例: ollama list で表示されるモデル名）', 'engine.model is missing. See ollama list for model names.'))
        body: dict[str, Any] = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
            "stream": False,
        }
        if self.json_mode:
            body["response_format"] = {"type": "json_object"}
        for _ in range(2):
            req = urllib.request.Request(
                self.base_url + "/chat/completions", data=json.dumps(body).encode("utf-8"), headers=self._headers()
            )
            try:
                with self._opener.open(req, timeout=self.timeout) as resp:
                    data = json.loads(resp.read().decode("utf-8", errors="replace"))
                break
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", errors="replace")[:300]
                if exc.code in (400, 422) and "response_format" in body:
                    body.pop("response_format")  # server does not support JSON mode; rely on extract_json
                    continue
                raise EngineError(f"HTTP {exc.code}: {detail}") from exc
            except (urllib.error.URLError, OSError, ValueError) as exc:
                raise EngineError(tr('{0} に接続できません: {1}', 'Could not connect to {0}: {1}').format(self.base_url, exc)) from exc
        else:  # pragma: no cover
            raise EngineError("no response")
        try:
            message = data["choices"][0]["message"]
            return str(message.get("content") or message.get("reasoning_content") or "")
        except (KeyError, IndexError, TypeError) as exc:
            raise EngineError(f"unexpected response: {str(data)[:200]}") from exc


class CopilotCliEngine:
    """Run Copilot CLI non-interactively with tools denied. The prompt is piped on stdin."""

    name = "copilot-cli"

    def __init__(self, ecfg: dict[str, Any]):
        if not external_allowed(ecfg) or ecfg.get("allow_copilot_cli", True) is not True:
            raise EngineError("Copilot CLI external transmission blocked; set engine.allow_external=true explicitly")
        self.binary = str(ecfg.get("copilot_binary") or "copilot")
        self.model = str(ecfg.get("copilot_model") or "")
        self.timeout = float(ecfg.get("timeout_sec", 180))

    @property
    def label(self) -> str:
        return f"copilot-cli{':' + self.model if self.model else ''}"

    def ping(self, timeout: float = 3.0) -> tuple[bool, str]:
        path = shutil.which(self.binary)
        return (bool(path), path or tr('{0} が見つかりません', '{0} not found').format(self.binary))

    def complete(self, system: str, user: str) -> str:
        if not shutil.which(self.binary):
            raise EngineError(tr('{0} が見つかりません（npm install -g @github/copilot）', '{0} not found (npm install -g @github/copilot)').format(self.binary))
        cmd = [self.binary, "-s", "--no-ask-user", "--deny-tool=shell, write", "--disable-builtin-mcps"]
        if self.model:
            cmd += ["--model", self.model]
        prompt = f"{system}\n\n---\n\n{user}"
        with tempfile.TemporaryDirectory(prefix="tsumugi-") as tmp:
            try:
                proc = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=self.timeout, cwd=tmp)
            except subprocess.TimeoutExpired as exc:
                raise EngineError("copilot CLI timed out") from exc
        if proc.returncode != 0:
            if "you have exceeded your monthly quota" in (proc.stderr + "\n" + proc.stdout).lower():
                raise CopilotQuotaError(tr("Copilot の月間利用枠を超過しました。", "Copilot monthly quota exceeded."))
            raise EngineError(f"copilot exited {proc.returncode}: {proc.stderr.strip()[:300]}")
        return proc.stdout


def make_engine(ecfg: dict[str, Any], kind: str | None = None) -> tuple[Any | None, str]:
    """Return (engine or None, resolved kind). None means: use heuristics only."""
    kind = (kind or str(ecfg.get("kind") or "auto")).lower()
    if kind in ("heuristic", "none", "vscode"):
        return None, kind
    if kind == "copilot-cli":
        return CopilotCliEngine(ecfg), kind
    if kind == "openai":
        return OpenAICompatEngine(ecfg), kind
    # auto: use the OpenAI-compatible endpoint only if a model is set and it answers
    if ecfg.get("model") and (local_endpoint(str(ecfg.get("base_url") or "http://localhost:11434/v1")) or external_allowed(ecfg)):
        engine = OpenAICompatEngine(ecfg)
        ok, _ = engine.ping(timeout=2.0)
        if ok:
            return engine, "openai"
    return None, "heuristic"
