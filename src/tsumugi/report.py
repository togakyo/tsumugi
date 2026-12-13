"""Harness design report: dimension scorecard, findings, proposals and inventory."""
from __future__ import annotations

import time
from typing import Any

from .config import dimension_name
from .inventory import Inventory
from .proposals import Proposal
from .render import target_paths
from .signals import Signal

STATUS = {"good": "良好", "warn": "注意", "bad": "要対応", "unknown": "未評価"}
KIND_LABEL = {
    "correction": "繰り返しの指摘", "recurring_prompt": "繰り返しの依頼", "tool_failure": "ツールの失敗",
    "permission_friction": "承認待ち", "verification_gap": "検証漏れ", "context_pressure": "文脈の圧迫",
    "command_recurrence": "繰り返しのコマンド", "review_feedback": "レビュー指摘", "secret_exposure": "秘密情報",
}
PROPOSAL_LABEL = {"instruction": "指示", "skill": "スキル", "prompt": "プロンプト", "workflow": "CI", "hook": "hook", "harness": "所見"}


def _dimension_rows(cfg: dict[str, Any], signals: list[Signal], inv: Inventory, proposals: list[Proposal],
                    stats: dict[str, Any]) -> list[list[str]]:
    rows = []
    for dim in cfg.get("dimensions", []):
        dim_id = str(dim.get("id"))
        sigs = [s for s in signals if dim_id in s.dimensions]
        score = sum(s.strength for s in sigs)
        per_kind: dict[str, int] = {}
        for s in sigs:
            per_kind[s.kind] = per_kind.get(s.kind, 0) + s.count
        notes = [f"{KIND_LABEL.get(k, k)}×{n}" for k, n in list(per_kind.items())[:3]]
        if dim_id == "context":
            if not (inv.copilot_instructions or inv.instructions or inv.agents_md):
                score += 4
                notes.append("指示ファイルなし")
            if any(s.data.get("covered_by") for s in sigs):
                score += 3
                notes.append("既存の指示が守られていない")
        elif dim_id == "verification":
            if not any(w.get("runs_tests") for w in inv.workflows):
                score += 2
                notes.append("CIでのビルド/テストが見当たらない")
        elif dim_id == "observability":
            if not any(not h.get("tsumugi") for h in inv.hooks):
                score += 1
                notes.append("共有hooksなし")
            if inv.has_capture_hooks:
                notes.append("tsumugi収集hooks設定あり")
            notes.append(f"期間内のhookイベント {stats.get('hook_events', 0)} 件")
            if stats.get("log_events"):
                notes.append(f"会話記録からの取り込み {stats['log_events']} 件")
        elif dim_id == "cost":
            if any(w.get("dimension") == "cost" for w in inv.warnings):
                score += 1
                notes.append("timeoutのないCopilotワークフロー")
        elif dim_id == "hitl":
            if cfg.get("outputs", {}).get("mode") == "pr":
                notes.append("提案はドラフトPRで人がレビュー")
        status = "bad" if score >= 8 else ("warn" if score > 0 else "good")
        if status == "good" and (not stats.get("activity_events") or
                                 (dim_id == "observability" and not stats.get("hook_events")
                                  and not stats.get("log_events"))):
            status = "unknown"
        nxt = next((p for p in proposals if dim_id in p.dimensions), None)
        rows.append([
            dimension_name(cfg, dim_id), STATUS[status], " / ".join(notes) or "—",
            f"{nxt.title}（{nxt.id}）" if nxt else "—",
        ])
    return rows


def _table(header: list[str], rows: list[list[str]]) -> str:
    esc = lambda s: str(s).replace("|", "\\|").replace("\n", " ")  # noqa: E731
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(esc(c) for c in row) + " |" for row in rows]
    return "\n".join(lines)


def build_report(repo_name: str, cfg: dict[str, Any], inv: Inventory, signals: list[Signal], stats: dict[str, Any],
                 proposals: list[Proposal], engine_label: str, previous: dict[str, int] | None = None) -> str:
    by_signal = {e: p for p in proposals for e in p.evidence}
    period = f"{stats['since']} 〜 {stats['until']}" if stats.get("since") and stats.get("until") else "記録なし"
    out = [
        "# ハーネス設計レポート（tsumugi）",
        "",
        f"- リポジトリ: {repo_name}",
        f"- 期間: {period}",
        f"- 生成: {time.strftime('%Y-%m-%d %H:%M')} / エンジン: {engine_label}",
        f"- データ: セッション {stats.get('sessions', 0)} / プロンプト {stats.get('prompts', 0)} / ツール実行 {stats.get('tool_calls', 0)}"
        f" / 失敗 {stats.get('failures', 0)} / 承認要求 {stats.get('permissions', 0)} / 圧縮 {stats.get('compacts', 0)}"
        f" / マスク {stats.get('redactions', 0)} 件",
        "",
        "> 会話ログそのものは手元のPCから出ていません。以下の抜粋は秘密情報をマスクしたものです。",
        "",
        "## 観点別スコアカード",
        "",
        _table(["観点", "状態", "根拠", "次の一手"], _dimension_rows(cfg, signals, inv, proposals, stats)),
        "",
        "## 主な所見",
    ]
    if not stats.get("events"):
        out += ["", "分析期間内のイベントは0件です。ファイルから確認できる注意点だけを示しています。",
                "収集を確認するには `tsumugi doctor --self-test` を実行し、Claude Code または Copilot を使った後に `tsumugi doctor` で受信件数を確認してください。"]
    elif not stats.get("activity_events"):
        out += ["", "記録はセッションの開始・終了のみです。プロンプトやツール実行が届いてから再分析してください。"]
    elif not signals:
        out += ["", "分析期間内に設定した検出条件を満たすシグナルはありませんでした。"]
    for i, sig in enumerate(signals, 1):
        dims = "、".join(dimension_name(cfg, d) for d in sig.dimensions)
        trend = ""
        if previous is not None:
            before = previous.get(sig.id)
            trend = "（新規）" if before is None else f"（前回 {before} → 今回 {sig.count}）"
        out += ["", f"### {i}. [{KIND_LABEL.get(sig.kind, sig.kind)}] {sig.title} {trend}".rstrip(), "", f"{sig.summary}", "", f"- 観点: {dims}"]
        for ev in sig.evidence[:3]:
            after = f"（直前の応答: {ev['after']}）" if ev.get("after") else ""
            out.append(f"- 証拠 {ev.get('time', '')}: {ev.get('text', '')}{after}")
        prop = by_signal.get(sig.id)
        if prop:
            where = ", ".join(target_paths(prop, cfg)) or "このレポートのみ"
            out.append(f"- 提案: {prop.id}（{PROPOSAL_LABEL.get(prop.kind, prop.kind)} → {where}）")
    if previous and stats.get("activity_events"):
        resolved = [sid for sid in previous if sid not in {s.id for s in signals}]
        if resolved:
            out += ["", f"前回あったシグナルのうち {len(resolved)} 件は今回見られませんでした（改善した可能性があります）。"]

    out += ["", "## 提案一覧", ""]
    if proposals:
        if not signals:
            out += ["以下は保存済みの提案です。今回の分析では新しいシグナルを検出していません。", ""]
        rows = []
        for p in proposals:
            rows.append([p.id, PROPOSAL_LABEL.get(p.kind, p.kind), ", ".join(target_paths(p, cfg)) or "（レポートのみ）",
                         p.risk, f"{p.confidence:.2f}", p.engine, p.title])
        out.append(_table(["ID", "種類", "出力先", "リスク", "確度", "エンジン", "タイトル"], rows))
        out += ["", "不要な提案は `tsumugi reject <ID>` で却下すると、次回以降は出なくなります。"]
    else:
        out.append("提案はありません。")

    out += ["", "## 既存ハーネスの棚卸し", ""]
    inv_lines = []
    if inv.copilot_instructions:
        ci = inv.copilot_instructions
        inv_lines.append(f"- {ci['path']}（{ci['lines']}行 / {ci['chars']}文字）")
    inv_lines += [f"- {n}" for n in inv.agents_md]
    inv_lines += [f"- {i['path']}（applyTo: {i['apply_to'] or 'なし'}）" for i in inv.instructions]
    inv_lines += [f"- skill: {s['path']}" for s in inv.skills]
    inv_lines += [f"- hook: {h['path']}（{', '.join(h['events'])}）" + ("［tsumugi収集用］" if h.get("tsumugi") else "") for h in inv.hooks]
    inv_lines += [f"- workflow: {w['path']}（{w['kind']}{'・Copilot使用' if w['uses_copilot'] else ''}{'・テスト実行' if w['runs_tests'] else ''}）" for w in inv.workflows]
    out += inv_lines or ["- （ハーネス関連ファイルなし）"]
    if inv.warnings:
        out += ["", "注意点:"] + [f"- [{dimension_name(cfg, w['dimension'])}] {w['message']}" for w in inv.warnings]

    out += [
        "",
        "## 効果の確かめ方",
        "",
        "- 提案を取り込んだら、Claude Code または Copilot で作業した後に `tsumugi run` を再実行し、同じシグナルの回数が減ったかを確認します（シグナルIDが同じなら同じ問題）。",
        "- 指示ファイルで直らない指摘は、hook（決定的に強制）やCI（必ず実行）に寄せると確実です。",
        "- 生成物はすべて下書きです。人がレビューしてからマージしてください。",
        "",
    ]
    return "\n".join(out)
