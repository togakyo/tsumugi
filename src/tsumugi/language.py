"""Language overrides are scoped to one CLI invocation."""
from contextvars import ContextVar

override = ContextVar("language_override", default=None)
display = ContextVar("display_language", default="ja")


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
    "未完了の適用があります。履歴と実ファイルを確認してください。": "Incomplete deployment. Check history and files.",
    "収集設定に警告があります。tsumugi doctor で確認してください。": "Collection configuration warning. Run tsumugi doctor.",
    "tsumugi setup で収集先を設定してください。": "Run tsumugi setup to register this project.",
    "入力の受信実績がありません。tsumugi doctor --self-test で収集経路を確認できます。": "No input yet. Run tsumugi doctor --self-test to check collection.",
    "7日以上入力の記録がありません。作業していた場合は tsumugi doctor を実行してください。": "No input for seven days. If you worked here, run tsumugi doctor.",
    "過去7日間に入力の記録があります。": "Input received in the past seven days.",
    "登録先と設定、保存データを確認してください。": "Check registration, settings and saved data.",
    "矛盾候補": "Possible conflict",
    "重複候補": "Possible duplicate",
    "形式を読めません": "Unreadable format",
    "コマンド形式が不正です": "Invalid command format"
}


def label(value, cfg=None):
    return _LABELS.get(value, value) if english(cfg) else value
