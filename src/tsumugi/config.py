"""Configuration: built-in defaults, merged with global and per-repo TOML files."""
from __future__ import annotations

import copy
import math
import re
from pathlib import Path
from typing import Any

from . import paths

try:  # Python 3.11+
    import tomllib as _toml
except ModuleNotFoundError:  # pragma: no cover - Python 3.10
    try:
        import tomli as _toml  # type: ignore[no-redef]
    except ModuleNotFoundError:  # pragma: no cover
        _toml = None  # type: ignore[assignment]

DEFAULT_DIMENSIONS: list[dict[str, str]] = [
    {"id": "context", "name": "コンテキスト（指示・知識・スキル）", "name_en": "Context (instructions, knowledge, skills)"},
    {"id": "tools", "name": "ツールと権限", "name_en": "Tools & permissions"},
    {"id": "verification", "name": "検証（ビルド・テスト・実機）", "name_en": "Verification (build, test, HIL)"},
    {"id": "hitl", "name": "人の介在（承認・レビュー）", "name_en": "Human in the loop"},
    {"id": "cost", "name": "コストと実行制御", "name_en": "Cost & execution control"},
    {"id": "observability", "name": "観測と監査", "name_en": "Observability & audit"},
    {"id": "safety", "name": "安全・機密", "name_en": "Safety & confidentiality"},
]

DEFAULTS: dict[str, Any] = {
    "general": {"language": "ja"},
    "collect": {
        "max_text_chars": 2000,
        "max_tool_chars": 1200,
        "store_tool_results": "truncated",  # truncated | metadata | none
        "transcripts": True,
        "capture_unregistered": False,
        "agent_logs": [],  # claude-code | codex: read the agents' own logs (sessions started in a parent folder)
    },
    "redact": {
        "emails": True,
        "ip_addresses": False,
        "home_paths": True,
        "extra_patterns": [],
    },
    "engine": {
        "kind": "auto",  # auto | openai | copilot-cli | heuristic | vscode
        "base_url": "http://localhost:11434/v1",
        "model": "",
        "api_key_env": "",
        "allow_external": False,
        "timeout_sec": 180,
        "temperature": 0.2,
        "max_tokens": 1500,
        "json_mode": True,
        "copilot_binary": "copilot",
        "copilot_model": "",
        "cache_days": 30,  # reuse an LLM proposal while its signal is unchanged; 0 disables
        "max_requests": 0,  # LLM requests per cycle; 0 means no limit
    },
    "analysis": {
        "lookback_days": 30,
        "min_cluster_size": 3,
        "min_sessions": 2,
        "similarity": 0.42,
        "max_signals": 12,
        "max_observations": 5,  # findings with nothing to act on, listed after the signals
        "long_session_prompts": 15,
        "verify_patterns": [
            "ctest", "make test", "make check", "cmake --build", "ninja", "pytest", "gtest",
            "colcon test", "bazel test", "npm test", "cargo test", "go test", "meson test",
        ],
        "ignore_commands": [
            "ls", "cat", "cd", "pwd", "echo", "grep", "rg", "find", "head", "tail", "wc", "which",
            "sed -n", "git status", "git diff", "git log", "git show", "git branch", "tree", "sleep",
        ],
    },
    "outputs": {
        "mode": "stage",  # stage | write | pr
        "instructions": True,
        "skills": True,
        "prompt_files": False,
        "workflows": True,
        "hooks": True,
        "ci_style": "gh-aw",  # gh-aw | actions | both
        "hook_style": "copilot",  # copilot | claude-code | both
        "agents": ["copilot"],  # who instructions and skills are written for: copilot, claude, codex
        "report_path": "docs/harness/HARNESS_REPORT.md",
        "pr_base": "",
        "pr_draft": True,
    },
    "retention": {"event_days": 90},
    "policy": {"allowed_commands": []},
    "daemon": {
        "ingest_interval_sec": 120,
        "cycle_hours": 24,
        "min_new_prompts": 10,
    },
    "dimensions": DEFAULT_DIMENSIONS,
}

DEFAULT_CONFIG_TOML = """\
# tsumugi 設定ファイル（このリポジトリ用）
# 値を消すと既定値に戻ります。グローバル設定は ~/.config/tsumugi/config.toml に置けます。

[general]
language = "ja"              # 表示と生成の言語 / Display and output language: ja | en

[engine]
# auto        : model が設定され base_url に接続できれば openai、だめなら heuristic
# openai      : OpenAI互換API（Ollama / LM Studio / Foundry Local / vLLM / Azure など）
# copilot-cli : Copilot CLI を非対話で呼ぶ（会話の要約がCopilotに送られる点に注意）
# heuristic   : LLMを使わず規則ベースで下書きを作る
# vscode      : VS Codeのチャットで /tsumugi-distill を実行して仕上げる（手動）
kind = "auto"
base_url = "http://localhost:11434/v1"   # Ollama。LM Studio なら http://localhost:1234/v1
model = ""                                # 例: "qwen2.5-coder:7b"（ollama list で確認）
allow_external = false                    # 外部送信の許可はグローバル設定でのみ有効
api_key_env = ""                          # 認証が要る場合だけ、キーを入れた環境変数名
timeout_sec = 180
temperature = 0.2
max_tokens = 1500
json_mode = true
cache_days = 30                           # シグナルが変わらなければLLMの提案を再利用する日数（0で無効）
max_requests = 0                          # 1回の生成でのLLM呼び出し上限（0で無制限）

[collect]
max_text_chars = 2000
max_tool_chars = 1200
store_tool_results = "truncated"          # truncated | metadata | none
transcripts = true
# 親フォルダ（複数プロジェクトを入れたワークスペース）で起動したセッションには、このプロジェクトの hooks が効かない。
# 下を有効にすると、その会話記録（~/.claude/projects・~/.codex/sessions）から、このプロジェクトで作業したターンだけを取り込む
agent_logs = []                           # 例: ["claude-code", "codex"]

[redact]
emails = true
ip_addresses = false
home_paths = true
extra_patterns = []                       # 社内固有の秘密情報パターン（正規表現）

[analysis]
lookback_days = 30
min_cluster_size = 3                      # 何回繰り返されたら「繰り返し」とみなすか
min_sessions = 2
max_signals = 12
max_observations = 5                      # 提案を作れない「観測だけ」の項目の上限（max_signals とは別枠）

[outputs]
mode = "stage"                            # stage: .tsumugi/out に下書き / write: 作業ツリーに書く / pr: ドラフトPR
instructions = true
skills = true
prompt_files = false                      # VS CodeのLocal harness専用（2027年2月に廃止予定）
workflows = true
hooks = true
ci_style = "gh-aw"                        # gh-aw | actions | both
hook_style = "copilot"                    # copilot | claude-code | both（claude-code は .claude/settings.json に手でマージする下書き）
agents = ["copilot"]                      # 指示・スキルの出力先: copilot（.github/）, claude（.claude/rules・.claude/skills）, codex（AGENTS.md への追記・.agents/skills）
report_path = "docs/harness/HARNESS_REPORT.md"
pr_draft = true

[retention]
event_days = 90                           # clean の既定期間（自動削除しない）

[daemon]
ingest_interval_sec = 120
cycle_hours = 24
min_new_prompts = 10

# ハーネス設計の観点（チームの枠組みに合わせて差し替え可能）
# [[dimensions]]
# id = "context"
# name = "コンテキスト（指示・知識・スキル）"
"""


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _deep_merge(base[key], value)
        else:
            base[key] = value
    return base


def _read_toml(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    if _toml is None:
        raise ValueError(f"{path} を読むには Python 3.11+ か tomli が必要です")
    try:
        with path.open("rb") as fh:
            return _toml.load(fh)
    except (OSError, ValueError) as exc:  # tomllib.TOMLDecodeError subclasses ValueError
        raise ValueError(f"設定ファイル {path} を読めません: {exc}") from exc



def _validate(cfg: dict[str, Any]) -> None:
    """Fail closed on invalid known settings; allow unknown extension keys."""
    def check(actual, default, key):
        if isinstance(default, dict):
            if not isinstance(actual, dict):
                raise ValueError(f'{key} must be a table')
            for name, value in default.items():
                check(actual[name], value, f'{key}.{name}' if key else name)
        elif isinstance(default, list):
            if not isinstance(actual, list):
                raise ValueError(f'{key} must be a list')
            if key != 'dimensions' and any(not isinstance(v, str) for v in actual):
                raise ValueError(f'{key} must contain strings')
        elif isinstance(default, float):
            if type(actual) not in (int, float) or not math.isfinite(actual):
                raise ValueError(f'{key} must be a finite number')
        elif type(actual) is not type(default):
            raise ValueError(f'{key} must be {type(default).__name__}')
    check(cfg, DEFAULTS, '')
    for section, key, choices in [
        ('general','language',('ja','en')),
        ('collect','store_tool_results',('truncated','metadata','none')),
        ('engine','kind',('auto','openai','copilot-cli','heuristic','vscode')),
        ('outputs','mode',('stage','write','pr')),
        ('outputs','ci_style',('gh-aw','actions','both')),
        ('outputs','hook_style',('copilot','claude-code','both')),
    ]:
        if cfg[section][key] not in choices:
            raise ValueError(f'{section}.{key} must be one of {", ".join(choices)}')
    for section, key, lower, upper in [
        ('analysis','lookback_days',1,3650),('analysis','min_cluster_size',1,10000),
        ('analysis','min_sessions',1,10000),('analysis','similarity',0,1),
        ('analysis','max_signals',1,1000),('analysis','max_observations',0,1000),('analysis','long_session_prompts',1,100000),
        ('retention','event_days',1,3650),('engine','timeout_sec',1,3600),
        ('engine','temperature',0,2),('engine','max_tokens',1,1000000),
        ('engine','cache_days',0,365),('engine','max_requests',0,100000),
        ('daemon','ingest_interval_sec',1,86400),('daemon','cycle_hours',1,8760),
        ('daemon','min_new_prompts',1,100000),
        ('collect','max_text_chars',0,1000000),('collect','max_tool_chars',0,1000000),
    ]:
        if not lower <= cfg[section][key] <= upper:
            raise ValueError(f'{section}.{key} must be between {lower} and {upper}')
    seen = set()
    for dim in cfg['dimensions']:
        if not isinstance(dim, dict) or not all(isinstance(dim.get(k), str) and dim[k].strip() for k in ('id','name')):
            raise ValueError('dimensions entries require id and name strings')
        if dim['id'] in seen:
            raise ValueError('duplicate dimension ID')
        seen.add(dim['id'])
    agents = cfg['outputs']['agents']
    if not agents or len(set(agents)) != len(agents) or any(a not in ('copilot', 'claude', 'codex') for a in agents):
        raise ValueError('outputs.agents must list one or more of copilot, claude, codex without repeats')
    from .agentlogs import SOURCES
    for source in cfg['collect']['agent_logs']:
        if source not in SOURCES:
            raise ValueError(f'collect.agent_logs entries must be one of {", ".join(SOURCES)}')
    for i, pattern in enumerate(cfg['redact']['extra_patterns']):
        try:
            re.compile(pattern)
        except re.error as exc:
            raise ValueError(f'redact.extra_patterns[{i}] is invalid') from exc


def repo_config_path(repo_root: Path) -> Path:
    return Path(repo_root) / ".tsumugi" / "config.toml"


def configured_language(repo_root: Path | None = None) -> str:
    """The language a config file names, or '' when the choice is left to the system."""
    found = ""
    for path in [paths.config_dir() / "config.toml"] + ([repo_config_path(repo_root)] if repo_root is not None else []):
        general = _read_toml(path).get("general")
        found = (general.get("language") if isinstance(general, dict) else "") or found
    return found


def load_config(repo_root: Path | None = None) -> dict[str, Any]:
    cfg = copy.deepcopy(DEFAULTS)
    _deep_merge(cfg, _read_toml(paths.config_dir() / "config.toml"))
    _validate(cfg)
    trusted = copy.deepcopy(cfg)
    if repo_root is not None:
        _deep_merge(cfg, _read_toml(repo_config_path(repo_root)))
        _validate(cfg)
        # Repository config cannot grant external permission or choose secret/binary sources.
        engine = cfg['engine']
        global_engine = trusted['engine']
        engine['allow_external'] = (global_engine.get('allow_external') is True and
                                    engine.get('base_url') == global_engine.get('base_url') and
                                    engine.get('kind') == global_engine.get('kind'))
        for key in ('api_key_env', 'copilot_binary'):
            engine[key] = global_engine[key]
        if engine.get('base_url') != global_engine.get('base_url'):
            engine['api_key_env'] = ''
        engine['allow_copilot_cli'] = bool(engine['allow_external'] and global_engine.get('kind') == 'copilot-cli')
        cfg['policy'] = trusted['policy']
    if repo_root is None:
        cfg['engine']['allow_copilot_cli'] = bool(cfg['engine'].get('allow_external') is True and cfg['engine'].get('kind') == 'copilot-cli')
    if type(cfg['retention']['event_days']) is not int or not 1 <= cfg['retention']['event_days'] <= 3650:
        raise ValueError('retention.event_days must be an integer between 1 and 3650')
    commands = cfg['policy']['allowed_commands']
    if not isinstance(commands, list) or any(not isinstance(c, str) or not c.strip() for c in commands):
        raise ValueError('policy.allowed_commands must be a list of nonempty strings')
    if not cfg.get("dimensions"):
        cfg["dimensions"] = copy.deepcopy(DEFAULT_DIMENSIONS)
    from .language import override
    if override.get():
        cfg["general"]["language"] = override.get()
    return cfg


def dimension_name(cfg: dict[str, Any], dim_id: str) -> str:
    lang = cfg.get("general", {}).get("language", "ja")
    for dim in cfg.get("dimensions", []):
        if dim.get("id") == dim_id:
            if lang == "en" and dim.get("name_en"):
                return str(dim["name_en"])
            return str(dim.get("name") or dim_id)
    return dim_id
