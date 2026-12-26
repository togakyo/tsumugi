"""Local reuse of reviewed, still-intact deployment examples."""
from contextlib import ExitStack
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

from .language import local, tr
from . import insights, paths
from .lifecycle import digest, history, revision, state_for
from .pipeline import rejected_signals
from .policy import safe_target
from .proposals import from_dict
from .redact import Redactor
from .render import target_paths
from .textutil import norm


def _copy(p, cfg=None):
    content = re.sub(r'<!--.*?-->', '', p.content, flags=re.S).strip()
    fields = dict(kind=p.kind, title=p.title, slug=p.slug, content=content, apply_to=p.apply_to)
    if not content or any(re.search(r'://|<!--|[\x00-\x08\x0b-\x1f\x7f]|(?:/Users/|/home/)', v)
                          for v in fields.values()):
        raise ValueError(tr('共有できない内容が含まれています。', 'Content is not suitable for sharing.'))
    result = from_dict(dict(fields, language=p.language, title_is_example=p.title_is_example, risk='medium', rationale=tr(
        '他プロジェクトの適用例。対象範囲と手順を再確認してください。',
        'Example from another project. Check scope and procedures.',
    )),
                       engine='shared', redactor=Redactor(cfg))
    if result.apply_to != p.apply_to or result.slug != p.slug:
        raise ValueError(tr('共有先で対象範囲またはファイル名が変わります。', 'The destination changes the scope or file name.'))
    return result


def intact(repo, rel, entry, owner):
    if not entry or entry.get('proposal') != owner:
        return False
    target = safe_target(repo, rel)
    if entry.get('block'):
        from .lifecycle import block_intact
        return block_intact(target, entry)
    return (target.is_file() and target.stat().st_size <= 512_000
            and digest(target.read_bytes()) == entry['sha256'])


def candidates(service, store, cfg, deployments, proposals=None):
    if not deployments:
        return
    repo = service.repo
    vetoes = rejected_signals(store, repo)
    if proposals is None:
        proposals = service._proposals(cfg)
    for p in proposals:
        if p.kind not in ('instruction', 'skill', 'prompt') or p.risk != 'low' or vetoes.intersection(p.evidence):
            continue
        state = state_for(store, repo, p, cfg)
        if state.get('review_status') != 'accepted' or state.get('deploy_status') != 'applied':
            continue
        owner = [p.fingerprint(), state['revision']]
        targets = target_paths(p, cfg)
        try:
            copy = _copy(p)
            for op in deployments:
                manifest = op['manifest']
                if op['status'] == 'applied' and targets and all(
                        intact(repo, rel, manifest.get(rel), owner) for rel in targets):
                    yield p, copy, op, owner
                    break
        except (ValueError, OSError):
            continue


def improved(m):
    if not m:
        return None
    a, b = m['before'], m['after']
    changes = []
    for num, den, minimum, sign in [('verified', 'edited', 3, 1), ('failures', 'calls', 10, -1)]:
        if min(a[den], b[den]) >= minimum:
            changes.append(sign * (b[num] * a[den] - a[num] * b[den]))
    return (min(changes) >= 0 and max(changes) > 0) if changes else None


def trend(m, cfg=None):
    if not m:
        return local(cfg, '適用済み・個別測定なし', 'Applied · No individual measurement')
    label = {None: local(
        cfg,
        'データ不足',
        'Insufficient data',
    ), True: local(cfg, '改善傾向', 'Improving'), False: local(cfg, '改善未確認', 'No clear improvement')}[improved(m)]
    a, b = m['before'], m['after']
    counts = [f"{name} {a[num]}/{a[den]} → {b[num]}/{b[den]}"
              for name, num, den in [(local(cfg, '検証', 'Verified'), 'verified', 'edited'), (local(cfg, '失敗', 'Failed'), 'failures', 'calls')]]
    return label + ' · ' + ' / '.join(counts)


def recurrence_trend(item, cfg=None):
    from .recurrence import METRICS, UNITS, VERDICTS
    a, b = item['before'], item['after']
    unit = local(cfg, *UNITS[a['unit']])
    return (f"{local(cfg, *VERDICTS[item['verdict']])[2:]} · {local(cfg, *METRICS[item['signal']])} "
            f"{a['count']}/{a['base']} {unit} → {b['count']}/{b['base']} {unit}")


def summaries(service, key, store, cfg, deployments, recurrence=()):
    """Prefer the proposal's own signal before and after deployment (the same figures as 'recent
    results'); fall back to overall rates around the latest deployment."""
    measured = {r['proposal']: r for r in recurrence if r['proposal'] and 'before' in r}
    rows = []
    for p, copy, op, owner in candidates(service, store, cfg, deployments):
        pid = p.id
        row = dict(project=key, name=service.repo.name, id=pid, title=copy.title, kind=copy.kind,
                   preview=f'tsumugi examples --from {key} --id {pid}')
        if own := measured.get(pid):
            row.update(trend=recurrence_trend(own, cfg), recurrence={k: own[k] for k in ('verdict', 'signal', 'before', 'after')})
        else:
            measurement = None
            if op is deployments[0] and all(e['proposal'] == owner for e in op['manifest'].values()):
                measurement = insights.measurements(store, service.repo, cfg, deployments)
            row['trend'] = trend(measurement)
        rows.append(row)
    return rows


def _append(path, raw, proposal):
    doc = json.loads(raw) if raw else {'engine': 'shared', 'proposals': []}
    rows = doc.get('proposals') if isinstance(doc, dict) else doc
    if not isinstance(rows, list):
        raise ValueError(tr('提案の保存形式を確認してください。', 'Check the proposal file format.'))
    rows.append(dict(proposal.to_dict(), fingerprint=proposal.fingerprint()))
    f = NamedTemporaryFile(dir=path.parent, mode='w', encoding='utf-8', delete=False)
    temp = Path(f.name)
    try:
        with f:
            json.dump(doc, f, ensure_ascii=False, indent=2)
        if (path.read_bytes() if path.exists() else None) != raw:
            raise ValueError(tr('提案が変更されました。再確認してください。', 'Proposals changed. Preview again.'))
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def transfer(index, source, pid, repo, token=None):
    key = next((k for k, root in index.roots.items() if root == repo), None)
    if not key or key == source:
        raise ValueError(tr('取り込み先には別の登録済みプロジェクトを指定してください。', 'Choose a different registered project as the destination.'))
    with ExitStack() as stack:
        services = {k: index.service(k) for k in sorted([source, key])}
        locks = {k: stack.enter_context(s.snapshot()) for k, s in services.items()}
        store, cfg = locks[source]
        deployments = history(store, services[source].repo)['deployments']
        found = next((item for item in candidates(services[source], store, cfg, deployments) if item[0].id == pid), None)
        if not found:
            raise ValueError(tr('共有可能な適用例がありません。一覧を再確認してください。', 'No eligible example. Refresh the list.'))
        _, copy, op, owner = found
        store, cfg = locks[key]
        p = _copy(copy, cfg)
        path = paths.repo_work_dir(repo) / 'proposals.json'
        raw = path.read_bytes() if path.exists() else None
        targets = target_paths(p, cfg)
        if not targets or any(safe_target(repo, rel).exists() or rel == cfg['outputs']['report_path'] for rel in targets):
            raise ValueError(tr('出力先が無効または既存ファイルと重複しています。', 'Invalid or occupied output path.'))
        if store.proposal_status(p.fingerprint(), str(repo)) or any(
                q.id == p.id or norm(q.content) == norm(p.content) or set(targets).intersection(target_paths(q, cfg))
                for q in services[key]._proposals(cfg)):
            raise ValueError(tr('既存の提案または審査履歴と重複しています。', 'Duplicate proposal or review record.'))
        matches = insights.matches(p, insights.rule_index(repo))
        data = [source, owner, op['id'], key, revision(p, cfg), digest(raw or b''), matches]
        expected = digest(json.dumps(data, sort_keys=True).encode())[:24]
        if token is not None:
            if token != expected:
                raise ValueError(tr('確認コードが一致しません。再度プレビューしてください。', 'Confirmation code mismatch. Preview again.'))
            _append(path, raw, p)
        return dict(repo=str(repo), proposal=p.to_dict(), targets=targets, matches=matches,
                    token=expected, added=token is not None)
