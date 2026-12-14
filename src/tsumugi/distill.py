"""Turn signals into proposals: heuristic drafts, optionally refined one-by-one by an LLM."""
from __future__ import annotations

import json
import re
from typing import Any

from .engines import EngineError, extract_json
from .inventory import Inventory, summary_text
from .proposals import Proposal, from_dict, schema_json
from .redact import Redactor
from .signals import Signal
from .textutil import short, slugify

FORMATTER = re.compile(r"(clang-format|clang-tidy|prettier|black|ruff|gofmt|rustfmt|eslint)", re.IGNORECASE)


def _lang(cfg: dict[str, Any]) -> str:
    return str(cfg.get("general", {}).get("language", "ja"))


def suggest_kind(sig: Signal, cfg: dict[str, Any]) -> str:
    out = cfg.get("outputs", {})
    if sig.kind in ("correction", "review_feedback"):
        if out.get("hooks", True) and FORMATTER.search(sig.data.get("rule", "")):
            return "hook"
        return "instruction"
    if sig.kind == "recurring_prompt":
        if out.get("prompt_files") and not sig.data.get("multi_step"):
            return "prompt"
        return "skill"
    if sig.kind == "tool_failure":
        return "instruction" if sig.data.get("recovered_with") else "harness"
    if sig.kind == "command_recurrence":
        if sig.data.get("report_only") or not sig.data.get("commands"):
            return "harness"
        if sig.data.get("is_verify") and out.get("workflows", True):
            return "workflow"
        return "skill"
    if sig.kind == "verification_gap":
        return "instruction" if sig.data.get("verify_commands") else "harness"
    if sig.kind == "permission_friction":
        return "instruction" if sig.data.get("risky") else "harness"
    return "harness"


def _quote_list(items: list[str]) -> str:
    return "\n".join(f"- 「{short(i, 140)}」" for i in items)


def heuristic_proposal(sig: Signal, cfg: dict[str, Any]) -> Proposal:
    kind = suggest_kind(sig, cfg)
    data = sig.data
    fallback_slug = f"{kind}-{sig.id[2:8]}"
    rationale = sig.summary
    common = {"evidence": [sig.id], "dimensions": list(sig.dimensions), "engine": "heuristic"}

    if kind == "instruction" and sig.kind in ("correction", "review_feedback"):
        rule = data.get("rule", sig.title)
        content = (
            f"# {short(rule, 60)}\n\n"
            f"- {rule}\n\n"
            "<!-- 以下は開発者の実際の言い方です。上の箇条書きを命令形に整えてからマージしてください。\n"
            f"{_quote_list(data.get('variants', []))}\n-->\n"
        )
        if data.get("covered_by"):
            rationale += f" 既存の {data['covered_by']} では効いていないため、対象ファイルを絞った指示として切り出します。"
        return Proposal(kind="instruction", title=short(rule, 60), slug=slugify(rule, fallback_slug), content=content,
                        rationale=rationale, apply_to=(sig.targets or ["**"])[0], confidence=0.45, **common)

    if kind == "hook":
        rule = data.get("rule", sig.title)
        tool = FORMATTER.search(rule).group(1).lower() if FORMATTER.search(rule) else "clang-format"
        exts = r"\.(c|cc|cpp|cxx|h|hh|hpp)$" if tool.startswith("clang") else r"\.[a-z]+$"
        command = (
            "{ git diff --name-only --diff-filter=ACM; git ls-files --others --exclude-standard; } "
            f"| grep -E '{exts}' | xargs -r {tool} -i"
        )
        return Proposal(kind="hook", title=f"編集のたびに {tool} を自動適用", slug=f"auto-{slugify(tool, 'format')}",
                        content=f"開発者から「{short(rule, 80)}」という指摘が {sig.count} 回ありました。指示より確実なhookで強制します。",
                        rationale=rationale + " 指示（確率的）ではなくhook（決定的）で解決できる種類の指摘です。",
                        hook={"event": "postToolUse", "command": command, "timeout": 60}, risk="high", confidence=0.5, **common)

    if kind in ("skill", "prompt") and sig.kind == "recurring_prompt":
        examples = data.get("examples", [])
        slug = slugify(sig.title, f"task-{sig.id[2:8]}")
        content = (
            f"# {sig.title}\n\n"
            "## いつ使うか\n開発者から次のような依頼を受けたとき:\n"
            f"{_quote_list(examples[:4])}\n\n"
            "## 手順\n"
            "1. 対象（差分・ファイル・ログ）を特定する\n"
            "2. リポジトリの指示ファイル（.github/copilot-instructions.md など）の規約を確認する\n"
            "3. 作業を行い、結果を箇条書きで報告する\n"
            "4. 判断に迷う点は推測で進めず、確認事項として列挙する\n\n"
            "## 完了条件\n- 依頼された観点がすべて報告に含まれている\n\n"
            "> tsumugi が依頼の繰り返しから下書きしました。チームのやり方に合わせて具体化してください。\n"
        )
        return Proposal(kind=kind, title=sig.title, slug=slug, content=content, rationale=rationale, confidence=0.4, **common)

    if kind == "instruction" and sig.kind == "tool_failure":
        head, rec = data.get("command_head", ""), data.get("recovered_with", "")
        content = (
            f"# `{head}` ではなく `{rec}` を使う\n\n"
            f"- このリポジトリでは `{head}` は失敗します（例: {data.get('error_sample', '')}）。\n"
            f"- 代わりに `{rec}` を使ってください。\n"
        )
        return Proposal(kind="instruction", title=f"`{head}` ではなく `{rec}` を使う", slug=slugify(f"use {rec}", fallback_slug),
                        content=content, rationale=rationale, apply_to="**", confidence=0.6, **common)

    if kind == "instruction" and sig.kind == "verification_gap":
        cmds = data.get("verify_commands", [])
        content = (
            "# コードを変更したら必ず検証する\n\n"
            f"- ファイルを編集した後、作業を終える前に {', '.join(f'`{c}`' for c in cmds)} を実行して結果を確認してください。\n"
            "- 失敗した場合は原因を直してから終了してください。直せない場合は失敗内容を報告してください。\n"
        )
        return Proposal(kind="instruction", title="変更後は必ずビルド/テストを実行する", slug="verify-after-change",
                        content=content, rationale=rationale, apply_to="**", confidence=0.55, **common)

    if kind == "instruction" and sig.kind == "permission_friction":
        key = data.get("key", "")
        content = (
            f"# `{key}` は実行しない\n\n"
            f"- `{key}` はエージェントが実行せず、必要なら人に依頼してください。\n"
        )
        rationale += f" CLIでは `--deny-tool='shell({key})'` を既定にすると承認待ちで止まらなくなります。"
        return Proposal(kind="instruction", title=f"`{key}` は人が実行する", slug=slugify(f"no {key}", fallback_slug),
                        content=content, rationale=rationale, apply_to="**", confidence=0.6, **common)

    if kind == "workflow":
        cmds = data.get("commands", [])
        task = (
            "このPRの変更をビルド・テストしてください。\n\n"
            f"- 使うコマンド: {', '.join(f'`{c}`' for c in cmds)}\n"
            "- 失敗した場合は、原因と修正案をPRコメントで簡潔に報告してください。\n"
            "- 成功した場合は結果だけを1〜3行で報告してください。\n"
            "- コードは変更しないでください。\n"
        )
        return Proposal(kind="workflow", title="PRごとにCopilotでビルド・テスト結果を報告", slug="pr-build-test-report",
                        content=task, rationale=rationale + " ランナーにビルド環境（コンパイラ・依存関係）が必要です。",
                        workflow={"trigger": "pull_request", "schedule": "daily", "task": task, "bash_allow": cmds, "output": "comment"},
                        risk="medium", confidence=0.5, **common)

    if kind == "skill" and sig.kind == "command_recurrence":
        cmd = (data.get("commands") or [""])[0]
        content = (
            f"# `{cmd}` の実行手順\n\n## いつ使うか\n- `{cmd}` を実行する必要があるとき\n\n"
            f"## 手順\n1. `{cmd}` を実行する\n2. 出力の要点（エラー・警告）を要約して報告する\n"
        )
        return Proposal(kind="skill", title=f"`{cmd}` の実行手順", slug=slugify(cmd, fallback_slug), content=content,
                        rationale=rationale, confidence=0.35, **common)

    # harness finding (report only)
    return Proposal(kind="harness", title=sig.title, slug=slugify(sig.kind, fallback_slug) + f"-{sig.id[2:6]}",
                    content=sig.summary, rationale=rationale, confidence=0.6, **common)


SYSTEM_JA = """あなたはGitHub Copilotのハーネス（指示ファイル・スキル・hooks・CIワークフロー）を設計するアシスタントです。
開発者とCopilotのやり取りから抽出した「シグナル」1件を、ハーネス改善の提案1件に変換します。
規則:
- 出力はJSONオブジェクト1つだけ。前置き・説明・コードフェンスは書かない。
- 証拠にないことを作らない。分からない点は content に「要確認」と書く。
- 秘密情報・個人名・社内URLは書かない。
- instruction は短い命令形の箇条書き（2〜6項目）。理由が分かるよう1行添えてよい。
- skill は「いつ使うか」「手順」「完了条件」の見出しを含める。
- workflow は task に作業指示を書き、bash_allow は必要最小限のコマンドだけ。
- 指示（確率的）より hook や CI（決定的）で確実に解決できるなら、そちらを選ぶ。
- slug は英小文字・数字・ハイフンのみ。
- 日本語で書く。"""

SYSTEM_EN = SYSTEM_JA.replace("- 日本語で書く。", "- Write in English.")


def build_llm_prompt(sig: Signal, cfg: dict[str, Any], inv: Inventory | None, hint: str = "") -> tuple[str, str]:
    system = SYSTEM_EN if _lang(cfg) == "en" else SYSTEM_JA
    evidence = "\n".join(f"- {e.get('text', '')}" + (f"（直前のCopilot: {e['after']}）" if e.get("after") else "") for e in sig.evidence[:5])
    data = {k: v for k, v in sig.data.items() if k not in ("variants", "examples")}
    examples = sig.data.get("variants") or sig.data.get("examples") or []
    user = (
        f"## シグナル\n種類: {sig.kind}\nタイトル: {sig.title}\n要約: {sig.summary}\n"
        f"回数: {sig.count}（{len(sig.sessions)} セッション）\n"
        f"対象ファイル候補: {', '.join(sig.targets) or '不明'}\n"
        f"追加情報: {json.dumps(data, ensure_ascii=False)[:600]}\n"
    )
    if hint:
        user += f"適用履歴（参考）: {hint}\n"
    if examples:
        user += "言い方の例:\n" + "\n".join(f"- {short(x, 140)}" for x in examples[:4]) + "\n"
    user += f"\n## 証拠（マスク済みの抜粋）\n{evidence}\n"
    if inv is not None:
        user += f"\n## 既存のハーネス\n{summary_text(inv, 1200)}\n"
    user += f"\n## 出力形式（JSON）\n{schema_json()}\n\n推奨kind: {suggest_kind(sig, cfg)}\n"
    return system, user[:6000]


def _allowed(kind: str, cfg: dict[str, Any]) -> bool:
    out = cfg.get("outputs", {})
    return {
        "instruction": out.get("instructions", True),
        "skill": out.get("skills", True),
        "prompt": out.get("prompt_files", False),
        "workflow": out.get("workflows", True),
        "hook": out.get("hooks", True),
        "harness": True,
    }.get(kind, False)


def llm_proposal(sig: Signal, engine: Any, cfg: dict[str, Any], inv: Inventory | None, redactor: Redactor,
                 hint: str = "") -> Proposal:
    system, user = build_llm_prompt(sig, cfg, inv, hint)
    raw = engine.complete(system, user)
    data = extract_json(raw)
    if isinstance(data, list) and data:
        data = data[0]
    if not isinstance(data, dict):
        raise EngineError(f"JSONを読めませんでした: {short(raw, 120)}")
    proposal = from_dict(data, engine=engine.label, redactor=redactor)
    if not _allowed(proposal.kind, cfg):
        raise EngineError(f"kind '{proposal.kind}' は設定で無効です")
    proposal.evidence = [sig.id]
    proposal.dimensions = sorted(set(sig.dimensions) | set(d for d in proposal.dimensions if d))
    if proposal.kind == "instruction" and not proposal.apply_to:
        proposal.apply_to = (sig.targets or ["**"])[0]
    return proposal


def distill(signals: list[Signal], cfg: dict[str, Any], inv: Inventory | None, engine: Any | None,
            rejected: set[str] | None = None, progress: Any = None,
            hints: dict[str, str] | None = None) -> tuple[list[Proposal], list[dict[str, Any]]]:
    redactor = Redactor(cfg)
    proposals: list[Proposal] = []
    log: list[dict[str, Any]] = []
    seen: set[str] = set()
    hints = hints or {}
    for sig in sorted(signals, key=lambda s: s.id not in hints):
        proposal: Proposal | None = None
        entry: dict[str, Any] = {"signal": sig.id, "kind": sig.kind}
        if sig.id in hints:
            entry["observation"] = hints[sig.id]
        if engine is not None and not sig.data.get("report_only"):
            try:
                proposal = llm_proposal(sig, engine, cfg, inv, redactor, hints.get(sig.id, ""))
                entry["engine"] = engine.label
            except (EngineError, ValueError) as exc:
                entry["llm_error"] = str(exc)[:200]
        if proposal is None:
            proposal = heuristic_proposal(sig, cfg)
            if not _allowed(proposal.kind, cfg):
                proposal = Proposal(kind="harness", title=sig.title, slug=f"finding-{sig.id[2:8]}", content=sig.summary,
                                    rationale=sig.summary, evidence=[sig.id], dimensions=list(sig.dimensions))
            entry["engine"] = "heuristic"
        proposal = from_dict(proposal.to_dict(), engine=proposal.engine, redactor=redactor)
        fp = proposal.fingerprint()
        if fp in seen or (rejected and fp in rejected):
            entry["skipped"] = "duplicate" if fp in seen else "rejected-before"
            log.append(entry)
            continue
        seen.add(fp)
        entry["proposal"] = proposal.id
        proposals.append(proposal)
        log.append(entry)
        if progress:
            progress(sig, proposal, entry)
    return proposals, log


def build_digest(signals: list[Signal], stats: dict[str, Any], inv: Inventory | None, repo_name: str,
                 cfg: dict[str, Any], max_chars: int = 30000, hints: dict[str, str] | None = None) -> str:
    """Markdown digest used by the VS Code hand-off (/tsumugi-distill) and for humans."""
    lines = [
        f"# tsumugi digest: {repo_name}",
        "",
        f"期間: {stats.get('since', '')} 〜 {stats.get('until', '')} / セッション {stats.get('sessions', 0)} / "
        f"プロンプト {stats.get('prompts', 0)} / ツール実行 {stats.get('tool_calls', 0)} / 失敗 {stats.get('failures', 0)} / "
        f"承認要求 {stats.get('permissions', 0)} / 圧縮 {stats.get('compacts', 0)}",
        "",
        "## 既存のハーネス",
        summary_text(inv, 1500) if inv else "（未スキャン）",
        "",
        "## シグナル（強い順）",
    ]
    for i, sig in enumerate(signals, 1):
        lines += [
            "",
            f"### S{i} `{sig.id}` [{sig.kind}] {sig.title}",
            f"- 要約: {sig.summary}",
            f"- 推奨kind: {suggest_kind(sig, cfg)} / 観点: {', '.join(sig.dimensions)} / 対象: {', '.join(sig.targets) or '-'}",
        ]
        if hints and sig.id in hints:
            lines.append(f"- 適用履歴（参考）: {hints[sig.id]}")
        extra = {k: v for k, v in sig.data.items() if k not in ("variants", "examples")}
        if extra:
            lines.append(f"- データ: {json.dumps(extra, ensure_ascii=False)[:400]}")
        for ev in sig.evidence[:4]:
            lines.append(f"  - 証拠: {ev.get('text', '')}")
    lines += ["", "## 出力形式（proposals.json はこの形のオブジェクトの配列）", "```json", schema_json(), "```"]
    text = "\n".join(lines)
    return text if len(text) <= max_chars else text[:max_chars] + "\n…（省略）"
