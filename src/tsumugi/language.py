"""Language overrides are scoped to one CLI invocation."""
from contextvars import ContextVar

override = ContextVar("language_override", default=None)
display = ContextVar("display_language", default="ja")


def system_language() -> str:
    """ja or en from TSUMUGI_LANG, the locale variables or, where a terminal sets none, the macOS preference."""
    import os
    import subprocess
    import sys

    chosen = os.environ.get("TSUMUGI_LANG", "")
    if chosen in ("ja", "en"):
        return chosen
    for name in ("LC_ALL", "LC_MESSAGES", "LANG"):
        value = os.environ.get(name, "")
        if value and value.split(".")[0] not in ("C", "POSIX"):
            return "ja" if value.lower().startswith("ja") else "en"
    if sys.platform == "darwin":
        try:
            out = subprocess.run(["defaults", "read", "-g", "AppleLanguages"], capture_output=True, text=True, timeout=5).stdout
            return "ja" if out.strip(" (\n\"").lower().startswith("ja") else "en"
        except (OSError, subprocess.TimeoutExpired):
            pass
    return "en"


def english(cfg=None):
    if cfg is not None:
        return cfg.get("general", {}).get("language", "ja") == "en"
    return display.get() == "en"


def tr(ja, en):
    return en if english() else ja


def local(cfg, ja, en):
    return en if english(cfg) else ja


# Stable API values are translated only at the presentation boundary.
_LABELS = {
    "承認済み": "Approved",
    "却下": "Rejected",
    "適用済み": "Applied",
    "受信済み": "Active",
    "済み": "Yes",
    "未登録": "Unregistered",
    "未設定": "Not configured",
    "要確認": "Needs attention",
    "推奨": "Recommended",
    "記録なし": "No data",
    "要検討": "Review",
    "参考情報": "For reference",
    "未確認": "Unconfirmed",
    "最近の記録なし": "No recent activity",
    "却下・抑止または実行制限あり": "Rejected, suppressed or restricted",
    "観測結果のみ": "Observation only",
    "承認済み。適用状況を確認": "Approved. Check deployment status.",
    "影響範囲と権限を確認": "Review scope and permissions.",
    "既存ルールと照合し、適用範囲を確認": "Compare existing rules and check scope.",
    "対象ファイルが存在。差分を確認": "Target already exists. Review the diff.",
    "複数のセッションで繰り返し発生し、リスクが低い": "Repeated across sessions with low risk.",
    "頻度または確信度の根拠が限られる": "Limited evidence for frequency or confidence.",
    "記録のあるエージェントは出力先を読まない": "The agents in the records do not read the output.",
    "勧めるコマンドが最近使われていない": "The suggested command has not been used recently.",
    "最近のセッションでは発生していない": "Not seen in recent sessions.",
    "未完了の適用があります。履歴と実ファイルを確認してください。": "Incomplete deployment. Check history and files.",
    "収集設定に警告があります。tsumugi doctor で確認してください。": "Collection configuration warning. Run tsumugi doctor.",
    "tsumugi setup で収集先を設定してください。": "Run tsumugi setup to register this project.",
    "入力の受信実績がありません。tsumugi doctor --self-test で収集経路を確認できます。": "No input yet. Run tsumugi doctor --self-test to check collection.",
    "7日以上入力の記録がありません。作業していた場合は tsumugi doctor を実行してください。": "No input for seven days. If you worked here, run tsumugi doctor.",
    "未取り込みの記録があります。tsumugi ingest で取り込んでください。": "Captured events are not imported yet. Run tsumugi ingest.",
    "過去7日間に入力の記録があります。": "Input received in the past seven days.",
    "登録先と設定、保存データを確認してください。": "Check registration, settings and saved data.",
    "矛盾候補": "Possible conflict",
    "重複候補": "Possible duplicate",
    "形式を読めません": "Unreadable format",
    "コマンド形式が不正です": "Invalid command format",
    "保留中": "Snoozed"
}


def label(value, cfg=None):
    return _LABELS.get(value, value) if english(cfg) else value


def generation_summary(data, cfg=None):
    """Show proposal counts separately from signal counts, which include skipped duplicates.
    The dashboard mirrors this text in app.js (generationText)."""
    import time

    when = time.strftime("%Y-%m-%d %H:%M", time.localtime(data["ts"]))
    parts = [local(cfg, "直近の提案生成", "Last proposal generation") + " " + when]
    for key, name in (("copilot", "Copilot CLI"), ("openai", local(cfg, "OpenAI 互換", "OpenAI-compatible")),
                      ("heuristic", local(cfg, "規則ベース", "Rules"))):
        if data[key]:
            parts.append(local(cfg, "{0} {1} 件", "{0} {1}").format(name, data[key]))
    if not any(data[k] for k in ("copilot", "openai", "heuristic")):
        parts.append(local(cfg, "新規提案なし", "No new proposals"))
    if data.get("reused"):
        parts.append(local(cfg, "うち前回の LLM 結果を再利用 {0} 件", "{0} reused from earlier LLM answers").format(data["reused"]))
    if data["quota"]:
        parts.append(local(cfg, "Copilot 月間利用枠超過でシグナル {quota} 件を規則ベースで処理",
                           "Copilot monthly quota exceeded, rules used for {quota} signal(s)").format(**data))
    if data.get("limit"):
        parts.append(local(cfg, "呼び出し上限でシグナル {0} 件を規則ベースで処理",
                           "request limit reached, rules used for {0} signal(s)").format(data["limit"]))
    if data["errors"]:
        parts.append(local(cfg, "LLM エラーでシグナル {errors} 件を規則ベースで処理",
                           "LLM errors, rules used for {errors} signal(s)").format(**data))
    return " · ".join(parts)
