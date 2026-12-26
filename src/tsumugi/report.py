"""Harness design report: dimension scorecard, findings, proposals and inventory."""
from __future__ import annotations

import time
from typing import Any

from .language import english, local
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


STATUS_EN = dict(good="Good", warn="Caution", bad="Action needed", unknown="Not assessed")
KIND_EN = dict(correction="Repeated feedback", recurring_prompt="Repeated request", tool_failure="Tool failure",
               permission_friction="Permissions", verification_gap="Verification gap", context_pressure="Context pressure",
               command_recurrence="Repeated command", review_feedback="Review feedback", secret_exposure="Secrets")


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
        notes = [f"{(KIND_EN if english(cfg) else KIND_LABEL).get(k, k)}×{n}" for k, n in list(per_kind.items())[:3]]
        if dim_id == "context":
            if not (inv.copilot_instructions or inv.instructions or inv.agents_md):
                score += 4
                notes.append(local(cfg, '指示ファイルなし', 'No instruction file'))
            if any(s.data.get("covered_by") for s in sigs):
                score += 3
                notes.append(local(cfg, '既存の指示が守られていない', 'Existing instructions are not being followed'))
        elif dim_id == "verification":
            if not any(w.get("runs_tests") for w in inv.workflows):
                score += 2
                notes.append(local(cfg, 'CIでのビルド/テストが見当たらない', 'No CI build or test found'))
        elif dim_id == "observability":
            if not any(not h.get("tsumugi") for h in inv.hooks):
                score += 1
                notes.append(local(cfg, '共有hooksなし', 'No shared hooks'))
            if inv.has_capture_hooks:
                notes.append(local(cfg, 'tsumugi収集hooks設定あり', 'tsumugi collection hooks configured'))
            notes.append(local(cfg, '期間内のhookイベント {0} 件', 'Hook events in period: {0}').format(stats.get('hook_events', 0)))
            if stats.get("log_events"):
                notes.append(local(cfg, '会話記録からの取り込み {0} 件', 'Imported log events: {0}').format(stats['log_events']))
        elif dim_id == "cost":
            if any(w.get("dimension") == "cost" for w in inv.warnings):
                score += 1
                notes.append(local(cfg, 'timeoutのないCopilotワークフロー', 'Copilot workflow without a timeout'))
        elif dim_id == "hitl":
            if cfg.get("outputs", {}).get("mode") == "pr":
                notes.append(local(cfg, '提案はドラフトPRで人がレビュー', 'Human review in a draft PR'))
        status = "bad" if score >= 8 else ("warn" if score > 0 else "good")
        if status == "good" and (not stats.get("activity_events") or
                                 (dim_id == "observability" and not stats.get("hook_events")
                                  and not stats.get("log_events"))):
            status = "unknown"
        nxt = next((p for p in proposals if dim_id in p.dimensions), None)
        rows.append([
            dimension_name(cfg, dim_id), (STATUS_EN if english(cfg) else STATUS)[status], " / ".join(notes) or "—",
            f"{nxt.title}（{nxt.id}）" if nxt else "—",
        ])
    return rows


def _table(header: list[str], rows: list[list[str]]) -> str:
    esc = lambda s: str(s).replace("|", "\\|").replace("\n", " ")  # noqa: E731
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(esc(c) for c in row) + " |" for row in rows]
    return "\n".join(lines)


def _audit_section(inv: Inventory, cfg: dict[str, Any]) -> list[str]:
    from pathlib import Path
    from .audit import TITLES, coverage, run
    try:
        result = run(Path(inv.repo))
    except (OSError, ValueError):
        return []
    counts: dict[str, int] = {}
    for f in result["findings"]:
        counts[f["kind"]] = counts.get(f["kind"], 0) + 1
    lines = ["", local(cfg, '### ルールの健康診断', '### Rule health check'), "",
             local(cfg, '- 推定トークン数 {0:,}（常に読み込まれる分 {1:,}）', '- Estimated tokens {0:,} ({1:,} always loaded)').format(
                 result["tokens"], result["always_tokens"])]
    lines += [f"- {local(cfg, *TITLES[k])}: {v}" for k, v in counts.items()]
    if result.get("reviewed"):
        lines.append(local(cfg, '- 判定済み・保留中の参照は `tsumugi audit --reviewed` で確認できます。',
                           '- See `tsumugi audit --reviewed` for reviewed or deferred references.'))
    if result["savings"]:
        lines.append(local(cfg, '- 重複をまとめると約 {0:,} トークン減らせます', '- Merging duplicates saves about {0:,} tokens').format(result["savings"]))
    if message := coverage(result, cfg):
        lines.append("- " + message)
    lines.append(local(cfg, '- 場所と行は `tsumugi audit` で確認できます。', '- Run `tsumugi audit` for files and line numbers.') if counts or message or result["over_budget"] or result.get("reviewed")
                 else local(cfg, '- 問題は見つかりませんでした。', '- No problems found.'))
    return lines


def build_report(repo_name: str, cfg: dict[str, Any], inv: Inventory, signals: list[Signal], stats: dict[str, Any],
                 proposals: list[Proposal], engine_label: str, previous: dict[str, int] | None = None) -> str:
    proposal_labels = {} if english(cfg) else PROPOSAL_LABEL
    by_signal = {e: p for p in proposals for e in p.evidence}
    period = f"{stats['since']} 〜 {stats['until']}" if stats.get("since") and stats.get("until") else local(cfg, '記録なし', 'No records')
    out = [
        local(cfg, '# ハーネス設計レポート（tsumugi）', '# Harness design report (tsumugi)'),
        "",
        local(cfg, '- リポジトリ: {0}', '- Repository: {0}').format(repo_name),
        local(cfg, '- 期間: {0}', '- Period: {0}').format(period),
        local(cfg, '- 生成: {0} / エンジン: {1}', '- Generated: {0} / Engine: {1}').format(time.strftime('%Y-%m-%d %H:%M'), engine_label),
        local(
            cfg,
            '- データ: セッション {0} / プロンプト {1} / ツール実行 {2} / 失敗 {3} / 承認要求 {4} / 圧縮 {5} / マスク {6} 件',
            '- Sessions {0} / Prompts {1} / Tool calls {2} / Failures {3} / Permission requests {4} / Compactions {5} / Masked values {6}',
        ).format(stats.get('sessions', 0), stats.get('prompts', 0), stats.get('tool_calls', 0), stats.get('failures', 0), stats.get('permissions', 0), stats.get('compacts', 0), stats.get('redactions', 0)),
        "",
        local(cfg, '> 会話ログそのものは手元のPCから出ていません。以下の抜粋は秘密情報をマスクしたものです。', '> Raw logs remain local. The excerpts below are masked.'),
        "",
        local(cfg, '## 観点別スコアカード', '## Scorecard'),
        "",
        _table([local(
            cfg,
            '観点',
            'Dimension',
        ), local(cfg, '状態', 'Status'), local(cfg, '根拠', 'Evidence'), local(cfg, '次の一手', 'Next step')], _dimension_rows(cfg, signals, inv, proposals, stats)),
        "",
        local(cfg, '## 主な所見', '## Key findings'),
    ]
    if not stats.get("events"):
        out += ["", local(cfg, '分析期間内のイベントは0件です。ファイルから確認できる注意点だけを示しています。', 'No events in the analysis period. Findings are based on files only.'),
                local(
                    cfg,
                    '収集を確認するには `tsumugi doctor --self-test` を実行し、Claude Code または Copilot を使った後に `tsumugi doctor` で受信件数を確認してください。',
                    'Run `tsumugi doctor --self-test`, use Claude Code or Copilot, then check event counts with `tsumugi doctor`.',
                )]
    elif not stats.get("activity_events"):
        out += ["", local(
            cfg,
            '記録はセッションの開始・終了のみです。プロンプトやツール実行が届いてから再分析してください。',
            'Only session boundaries were recorded. Analyze again after receiving prompts or tool calls.',
        )]
    elif not signals:
        out += ["", local(cfg, '分析期間内に設定した検出条件を満たすシグナルはありませんでした。', 'No signals met the configured thresholds during this period.')]
    for i, sig in enumerate(signals, 1):
        dims = local(cfg, "、", ", ").join(dimension_name(cfg, d) for d in sig.dimensions)
        trend = ""
        if previous is not None:
            before = previous.get(sig.id)
            trend = local(cfg, '（新規）', ' (new)') if before is None else local(cfg, '（前回 {0} → 今回 {1}）', ' (previous {0} → current {1})').format(before, sig.count)
        out += ["", f"### {i}. [{(KIND_EN if english(cfg) else KIND_LABEL).get(sig.kind, sig.kind)}] {sig.title} {trend}".rstrip(), "", f"{sig.summary}", "", local(
            cfg,
            '- 観点: {0}',
            '- Dimensions: {0}',
        ).format(dims)]
        for ev in sig.evidence[:3]:
            after = local(cfg, '（直前の応答: {0}）', ' (preceding response: {0})').format(ev['after']) if ev.get("after") else ""
            out.append(local(cfg, '- 証拠 {0}: {1}{2}', '- Evidence {0}: {1}{2}').format(ev.get('time', ''), ev.get('text', ''), after))
        prop = by_signal.get(sig.id)
        if prop:
            where = ", ".join(target_paths(prop, cfg)) or local(cfg, 'このレポートのみ', 'This report only')
            out.append(local(cfg, '- 提案: {0}（{1} → {2}）', '- Proposal: {0} ({1} → {2})').format(prop.id, proposal_labels.get(prop.kind, prop.kind), where))
    if previous and stats.get("activity_events"):
        resolved = [sid for sid in previous if sid not in {s.id for s in signals}]
        if resolved:
            out += ["", local(
                cfg,
                '前回あったシグナルのうち {0} 件は今回見られませんでした（改善した可能性があります）。',
                '{0} previous signals were absent this time. This may indicate improvement.',
            ).format(len(resolved))]

    out += ["", local(cfg, '## 提案一覧', '## Proposals'), ""]
    if proposals:
        if not signals:
            out += [local(cfg, '以下は保存済みの提案です。今回の分析では新しいシグナルを検出していません。', 'These are saved proposals. No new signals were detected.'), ""]
        rows = []
        for p in proposals:
            rows.append([p.id, proposal_labels.get(p.kind, p.kind), ", ".join(target_paths(p, cfg)) or local(cfg, '（レポートのみ）', '(report only)'),
                         p.risk, f"{p.confidence:.2f}", p.engine, p.title])
        out.append(_table(["ID", local(
            cfg,
            '種類',
            'Type',
        ), local(cfg, '出力先', 'Output'), local(cfg, 'リスク', 'Risk'), local(cfg, '確度', 'Confidence'), local(cfg, 'エンジン', 'Engine'), local(cfg, 'タイトル', 'Title')], rows))
        out += ["", local(cfg, '不要な提案は `tsumugi reject <ID>` で却下すると、次回以降は出なくなります。', 'Suppress unwanted proposals with `tsumugi reject <ID>`.')]
    else:
        out.append(local(cfg, '提案はありません。', 'No proposals.'))

    out += ["", local(cfg, '## 既存ハーネスの棚卸し', '## Existing harness inventory'), ""]
    inv_lines = []
    if inv.copilot_instructions:
        ci = inv.copilot_instructions
        inv_lines.append(local(cfg, '- {0}（{1}行 / {2}文字）', '- {0} ({1} lines / {2} characters)').format(ci['path'], ci['lines'], ci['chars']))
    inv_lines += [f"- {n}" for n in inv.agents_md]
    inv_lines += [local(cfg, '- {0}（applyTo: {1}）', '- {0} (applyTo: {1})').format(i['path'], i['apply_to'] or local(cfg, 'なし', 'none')) for i in inv.instructions]
    inv_lines += [f"- skill: {s['path']}" for s in inv.skills]
    inv_lines += [f"- hook: {h['path']}（{', '.join(h['events'])}）" + (local(
        cfg,
        '［tsumugi収集用］',
        ' [tsumugi collection]',
    ) if h.get("tsumugi") else "") for h in inv.hooks]
    inv_lines += [local(
        cfg,
        '- workflow: {0}（{1}{2}{3}）',
        '- workflow: {0} ({1}{2}{3})',
    ).format(w['path'], w['kind'], local(cfg, '・Copilot使用', ', Copilot') if w['uses_copilot'] else '', local(cfg, '・テスト実行', ', tests') if w['runs_tests'] else '') for w in inv.workflows]
    out += inv_lines or [local(cfg, '- （ハーネス関連ファイルなし）', '- No harness files found')]
    if inv.warnings:
        out += ["", local(cfg, '注意点:', 'Warnings')] + [f"- [{dimension_name(cfg, w['dimension'])}] {w['message']}" for w in inv.warnings]
    out += _audit_section(inv, cfg)

    out += [
        "",
        local(cfg, '## 効果の確かめ方', '## Checking results'),
        "",
        local(
            cfg,
            '- 提案を取り込んだら、Claude Code または Copilot で作業した後に `tsumugi run` を再実行し、同じシグナルの回数が減ったかを確認します（シグナルIDが同じなら同じ問題）。',
            '- After applying a proposal and working with Claude Code or Copilot, rerun `tsumugi run` and compare counts for the same signal ID.',
        ),
        local(cfg, '- 指示ファイルで直らない指摘は、hook（決定的に強制）やCI（必ず実行）に寄せると確実です。', '- If instructions alone do not resolve an issue, consider a hook or CI check.'),
        local(cfg, '- 生成物はすべて下書きです。人がレビューしてからマージしてください。', '- All outputs are drafts. Review before merging.'),
        "",
    ]
    return "\n".join(out)
