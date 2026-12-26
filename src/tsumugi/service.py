"""Shared read-side application service for CLI and dashboard.

No ingestion, engine invocation or proposal/deployment mutation. Store initialization
may create/migrate the local database; reads are serialized with normal writers.
"""
from contextlib import contextmanager
import difflib
import hashlib
import json
import sqlite3
import time
from pathlib import Path

from .agentlogs import EVENT_SOURCE
from .ingest import waiting
from . import blocks, decisions, evaluate, paths, hooks, insights, state, today as daily
from .config import load_config
from .lifecycle import state_for, history
from .pipeline import load_proposals, rejected_signals
from .policy import safe_target, executable_draft_issue, repo_lock
from .render import render, target_paths
from .store import Store


class UnknownProposal(ValueError):
    pass


def _signals(repo):
    """Only use aggregate evidence, never return recorded prompts or session IDs."""
    file = repo / '.tsumugi' / 'signals.json'
    if not file.is_file():
        return {}
    data = json.loads(file.read_text(encoding='utf-8'))
    if not isinstance(data, dict) or not isinstance(data.get('signals'), list):
        raise ValueError('invalid signals.json')
    return {s['id']: s for s in data['signals'] if isinstance(s, dict) and isinstance(s.get('id'), str)}


def _priority(row, signals, evidence, recent=frozenset()):
    matched = [signals[k] for k in set(evidence) if k in signals]
    # Different signals can describe the same events. Use the largest count, not a sum.
    count = max((s['count'] for s in matched if type(s.get('count')) is int), default=0)
    sessions = {sid for s in matched if isinstance(s.get('sessions'), list)
                for sid in s['sessions'] if isinstance(sid, str)}
    level = '参考情報'
    if row['vetoed'] or row['policy_issue']:
        reason = '却下・抑止または実行制限あり'
    elif row.get('snoozed_until'):
        reason = '保留中'
    elif row['deploy_status'] == 'applied':
        reason = '適用済み'
    elif row['kind'] == 'harness' or not row['targets']:
        reason = '観測結果のみ'
    elif row['review_status'] == 'accepted':
        level, reason = '要検討', '承認済み。適用状況を確認'
    elif row['risk'] != 'low' or row['kind'] in ('hook', 'workflow'):
        level, reason = '要検討', '影響範囲と権限を確認'
    elif evaluate.flagged(row, 'reach'):
        level, reason = '要検討', '記録のあるエージェントは出力先を読まない'
    elif evaluate.flagged(row, 'recent'):
        level, reason = '要検討', '最近のセッションでは発生していない'
    elif any((s.get('data') or {}).get('verify_stale') for s in matched):
        level, reason = '要検討', '勧めるコマンドが最近使われていない'
    elif row['matches']:
        level, reason = '要検討', '既存ルールと照合し、適用範囲を確認'
    elif row['existing']:
        level, reason = '要検討', '対象ファイルが存在。差分を確認'
    elif len(sessions) >= 2 and count >= 3 and row['confidence'] >= 0.5:
        level, reason = '推奨', '複数のセッションで繰り返し発生し、リスクが低い'
    else:
        level, reason = '要検討', '頻度または確信度の根拠が限られる'
    return dict(priority=level, reason=reason, occurrences=count, session_count=len(sessions),
                recent_sessions=len(sessions & recent))


def _occupied(repo, rel, pid):
    """A new file must not exist yet; for AGENTS.md, this proposal's block must not be there yet."""
    target = safe_target(repo, rel)
    if not blocks.is_block(rel):
        return target.exists()
    try:
        return blocks.markers(pid)[0] in (blocks.read(target) or b'')
    except (ValueError, OSError):
        return True  # not a regular file, unreadable, or too large to append to


def priority_key(row):
    # Within a priority, signals seen in sessions from the last seven days come first.
    return (('推奨', '要検討', '参考情報').index(row['priority']), -row.get('recent_sessions', 0),
            -row['session_count'], -row['occurrences'], -row['confidence'], row['id'])


def diagnose(o):
    """A quiet project does not prove that collection has stopped."""
    if o['incomplete']:
        return '要確認', '未完了の適用があります。履歴と実ファイルを確認してください。'
    if any(h['installed'] and h['note'] != 'OK' for h in o['hooks']):
        return '要確認', '収集設定に警告があります。tsumugi doctor で確認してください。'
    if not o['registered']:
        return '未登録', 'tsumugi setup で収集先を設定してください。'
    if o.get('waiting') and time.time() - (o['last_prompt'] or 0) > 7 * 86400:
        return '要確認', '未取り込みの記録があります。tsumugi ingest で取り込んでください。'
    if not o['last_prompt']:
        return '未確認', '入力の受信実績がありません。tsumugi doctor --self-test で収集経路を確認できます。'
    if time.time() - o['last_prompt'] > 7 * 86400:
        return '最近の記録なし', '7日以上入力の記録がありません。作業していた場合は tsumugi doctor を実行してください。'
    return '受信済み', '過去7日間に入力の記録があります。'


class ReadService:
    def __init__(self, repo):
        self.repo = Path(repo).resolve()

    @contextmanager
    def snapshot(self):
        with repo_lock(self.repo):
            paths.repo_work_dir(self.repo)
            cfg = load_config(self.repo)
            store = Store()
            try:
                yield store, cfg
            finally:
                store.close()

    def _proposals(self, cfg):
        if not (paths.repo_work_dir(self.repo) / 'proposals.json').exists():
            return []
        proposals, errors, _ = load_proposals(self.repo, cfg)
        if errors:
            raise ValueError('; '.join(errors))
        if len({p.id for p in proposals}) != len(proposals):
            raise ValueError('duplicate proposal IDs')
        return proposals

    def _context(self, store, cfg):
        """What every proposal's pre-evaluation shares: one pass over the saved sessions."""
        now = time.time()
        return dict(sessions=evaluate.sessions(store, self.repo), generated=evaluate.generated(self.repo), now=now,
                    since=now - cfg['analysis']['lookback_days'] * 86400)

    def _row(self, store, cfg, p, vetoes, signals, rules, snoozed=({}, {}), recent=frozenset(), context=None):
        state = state_for(store, self.repo, p, cfg)
        issue = executable_draft_issue(p, cfg)
        vetoed = state.get('review_status') == 'rejected' or bool(vetoes.intersection(p.evidence))
        targets = target_paths(p, cfg) if not issue else []
        existing = any(_occupied(self.repo, rel, p.id) for rel in targets)
        row = dict(id=p.id, kind=p.kind, title=p.title, risk=p.risk, confidence=p.confidence,
                    existing=existing, targets=targets, matches=insights.matches(p, rules),
                    review_status=state.get('review_status', 'pending'),
                    deploy_status=state.get('deploy_status', 'none'),
                    revision=state['revision'], policy_issue=issue, vetoed=vetoed)
        by_fp, by_signal = snoozed
        row['snoozed_until'] = None if vetoed else max(
            [by_fp.get(p.fingerprint(), 0)] + [by_signal.get(sid, 0) for sid in p.evidence]) or None
        row['evaluation'] = evaluate.quick(p, row, signals, context)
        return {**row, **_priority(row, signals, p.evidence, recent)}

    def _rows(self, store, cfg):
        vetoes = rejected_signals(store, self.repo)
        signals = _signals(self.repo)
        rules = insights.rule_index(self.repo)
        snoozed = decisions.snoozes(store, self.repo)
        recent = daily.recent_sessions(store, self.repo)
        context = self._context(store, cfg)
        return sorted((self._row(store, cfg, p, vetoes, signals, rules, snoozed, recent, context)
                       for p in self._proposals(cfg)), key=priority_key)

    def list(self):
        with self.snapshot() as (store, cfg):
            return self._rows(store, cfg)

    def show(self, pid):
        with self.snapshot() as (store, cfg):
            p = next((p for p in self._proposals(cfg) if p.id == pid), None)
            if p is None:
                raise UnknownProposal(f'unknown proposal: {pid}')
            signals = _signals(self.repo)
            row = self._row(store, cfg, p, rejected_signals(store, self.repo), signals,
                            insights.rule_index(self.repo), decisions.snoozes(store, self.repo),
                            daily.recent_sessions(store, self.repo), self._context(store, cfg))
            row['evaluation'] = evaluate.full(store, self.repo, cfg, p, row, signals)
            diffs, conflicts = {}, []
            for rel, content in ({} if row['policy_issue'] else render(p, cfg)).items():
                target = safe_target(self.repo, rel)
                if target.exists() and (not target.is_file() or target.stat().st_size > 512_000):
                    conflicts.append(rel)
                    diffs[rel] = 'Preview unavailable: not a regular file or larger than 512 KB.'
                    continue
                old = target.read_text(encoding='utf-8', errors='replace') if target.is_file() else ''
                if blocks.is_block(rel):
                    # Appended to the existing file: the diff shows only the added block.
                    before = target.read_bytes() if target.is_file() else None
                    if blocks.state(before, content) == 'stale':
                        conflicts.append(rel)
                    content = blocks.appended(before, content).decode('utf-8', errors='replace')
                elif target.exists() and target.read_bytes() != content.encode('utf-8'):
                    conflicts.append(rel)
                diffs[rel] = ''.join(difflib.unified_diff(old.splitlines(True), content.splitlines(True), fromfile='a/'+rel, tofile='b/'+rel))
            return {**p.to_dict(), **row, 'diffs': diffs, 'conflicts': conflicts}

    def effects(self):
        with self.snapshot() as (store, cfg):
            return insights.measurements(store, self.repo, cfg, history(store, self.repo)['deployments'])

    def audit(self):
        """Rule health check of the existing harness files (read-only)."""
        from .audit import run
        return run(self.repo)

    def _health(self, cache):
        # Filesystem and Git scans must not block proposal approvals or the daemon.
        try:
            return cache.get(self.repo) if cache else self.audit()
        except (OSError, ValueError):
            return None

    def today(self, cache=None):
        """Today's improvements: seven-day activity, a few next actions and recent results."""
        audit = self._health(cache)
        with self.snapshot() as (store, cfg):
            return self.today_locked(store, cfg, self._rows(store, cfg), audit=audit)

    def today_locked(self, store, cfg, rows, *, audit, now=None, recurrence=None):
        from .recurrence import measure
        now = time.time() if now is None else now
        if recurrence is None:
            recurrence = measure(store, self.repo, cfg, now)
        result = daily.build(rows, daily.activity(store, self.repo, cfg, now), recurrence, audit,
                             waiting=waiting(store, self.repo, now))
        if not result["actions"]:
            result["state"] = state.of(store, self.repo)
        return result

    def agents(self, days=None):
        """Tendencies by agent over the analysis window (counts only)."""
        from .agentstats import compare
        with self.snapshot() as (store, cfg):
            return compare(store, self.repo, cfg, days)

    def recent_work(self):
        """What the last session did, as the handoff will show it (metadata only)."""
        from .worklog import recent
        with self.snapshot() as (store, cfg):
            return recent(store, self.repo, cfg)

    def decisions(self):
        """Rejections with their reasons and active snoozes, including proposals no longer listed."""
        with self.snapshot() as (store, _):
            return decisions.records(store, self.repo)

    def recurrence(self):
        """Per deployed proposal: how often its signal occurred before and after (aggregates only)."""
        from .recurrence import measure
        with self.snapshot() as (store, cfg):
            return measure(store, self.repo, cfg)

    def history(self):
        with self.snapshot() as (store, _):
            return history(store, self.repo)

    def _overview(self, store, cfg, rows, h):
        repo = str(self.repo)
        incomplete = [d for d in h['deployments'] if d['status'] in ('writing','undoing','failed')]
        last_prompt = store.conn.execute("SELECT MAX(ts) FROM events WHERE repo=? AND event='prompt' AND "
                                         "source IN (?,?,?)", (repo, 'hook', *EVENT_SOURCE.values())).fetchone()[0]
        overview = dict(repo=repo, registered=repo in paths.load_registry(), last_prompt=last_prompt,
                    events=store.count_events(repo), prompts=store.count_events(repo,'prompt'),
                    hook_events=store.count_events(repo, source='hook'),
                    hook_prompts=store.count_events(repo, 'prompt', source='hook'),
                    log_events=sum(store.count_events(repo, source=s) for s in EVENT_SOURCE.values()),
                    last_event=store.last_event_ts(repo), last_run=store.last_run(repo),
                    last_generation=store.last_generation(repo),
                    lookback_days=cfg['analysis']['lookback_days'],
                    proposal_count=len(rows),
                    pending=sum(r['review_status']=='pending' and not r['vetoed'] and not r['snoozed_until'] for r in rows),
                    accepted=sum(r['review_status']=='accepted' and not r['vetoed'] for r in rows),
                    blocked=sum(bool(r['policy_issue'] or r['vetoed']) for r in rows),
                    incomplete=incomplete, waiting=waiting(store, self.repo), hooks=[dict(path=p, installed=i, note=n) for p,i,n in hooks.status(self.repo)])
        overview['health'], overview['advice'] = diagnose(overview)
        overview['handoff_auto'] = store.get_meta('handoff-auto:' + repo) == 'on'
        return overview

    def dashboard_locked(self, store, cfg):
        rows = self._rows(store, cfg)
        h = history(store, self.repo)
        return dict(overview=self._overview(store, cfg, rows, h), proposals=rows, history=h)

    def dashboard(self):
        with self.snapshot() as (store, cfg):
            return self.dashboard_locked(store, cfg)

    def overview(self):
        return self.dashboard()['overview']


class ProjectIndex:
    """Freeze the permitted roots at startup. Never interpret a client value as a path."""
    def __init__(self):
        self.roots = {hashlib.sha256(p.encode()).hexdigest()[:24]: Path(p) for p in paths.load_registry()}

    def service(self, key):
        repo = self.roots.get(key)
        if (not repo or str(repo) not in paths.load_registry() or not repo.is_absolute() or
                repo.resolve() != repo or not repo.is_dir() or not paths.git_root(repo)):
            raise ValueError('Project unavailable')
        return ReadService(repo)

    def _shared(self, key, service, store, cfg, rows):
        from . import common
        return dict(key=key, name=service.repo.name, repo=str(service.repo),
                    **common.gather(service.repo, cfg, service._proposals(cfg), rows, _signals(service.repo)))

    def common(self):
        """Guidance that several registered projects share (read-only)."""
        from . import common
        shared = []
        for key in self.roots:
            try:
                service = self.service(key)
                with service.snapshot() as (store, cfg):
                    shared.append(self._shared(key, service, store, cfg, service._rows(store, cfg)))
            except (ValueError, OSError, RuntimeError, sqlite3.Error, TypeError, KeyError):
                continue  # an unreadable project only drops out of the comparison
        return common.merge(shared, len(self.roots))

    def agents(self, days=None):
        """Tendencies by agent, counts added across registered projects."""
        from .agentstats import counts, merge, reached
        parts, window = [], days
        for key in self.roots:
            try:
                service = self.service(key)
                with service.snapshot() as (store, cfg):
                    window = window or cfg['analysis']['lookback_days']
                    parts.append((counts(store, service.repo, cfg, window), reached(cfg)))
            except (ValueError, OSError, RuntimeError, sqlite3.Error, TypeError, KeyError):
                continue  # an unreadable project only drops out of the totals
        return merge(parts, window or 30)

    def overview(self, cache=None):
        from . import common
        from .examples import summaries
        from .recurrence import measure
        projects, picks, review, examples, todays, shared = [], [], [], [], [], []
        for key, repo in self.roots.items():
            project = dict(key=key, name=repo.name, repo=str(repo))
            try:
                service = self.service(key)
                health = service._health(cache)
                with service.snapshot() as (store, cfg):
                    snapshot = service.dashboard_locked(store, cfg)
                    recurrence = ()
                    try:
                        recurrence = measure(store, repo, cfg)
                        todays.append((key, repo.name, service.today_locked(store, cfg, snapshot['proposals'],
                                                                            recurrence=recurrence, audit=health)))
                    except (ValueError, OSError, RuntimeError, sqlite3.Error, TypeError, KeyError):
                        pass  # the project stays listed; only its actions and per-proposal trends are missing
                    examples.extend(summaries(service, key, store, cfg, snapshot['history']['deployments'], recurrence))
                    try:
                        shared.append(self._shared(key, service, store, cfg, snapshot['proposals']))
                    except (ValueError, OSError, RuntimeError, TypeError, KeyError):
                        pass  # the project stays listed; it only drops out of the comparison
                overview = snapshot['overview']
                project.update({k: overview[k] for k in ('health', 'advice', 'pending', 'proposal_count',
                                                          'last_event', 'last_prompt', 'events', 'last_generation')})
                project['available'] = True
                for row in snapshot['proposals']:
                    if row['priority'] == '推奨':
                        picks.append(dict(row, project=key, name=repo.name))
                    elif row['priority'] == '要検討' and row['session_count'] and row['review_status'] == 'pending':
                        review.append(dict(row, project=key, name=repo.name))
            except (ValueError, OSError, RuntimeError, sqlite3.Error, TypeError, KeyError):
                project.update(available=False, health='要確認', advice='登録先と設定、保存データを確認してください。')
            projects.append(project)
        projects.sort(key=lambda p: (p['health'] == '受信済み', p['name']))
        return dict(projects=projects, examples=examples, recommended=sorted(picks, key=priority_key)[:5],
                    review=sorted(review, key=priority_key)[:5], today=daily.merge(todays),
                    common=common.merge(shared, len(self.roots)))
