"""Shared read-side application service for CLI and dashboard.

No ingestion, engine invocation or proposal/deployment mutation. Store initialization
may create/migrate the local database; reads are serialized with normal writers.
"""
from contextlib import contextmanager
import difflib
from pathlib import Path

from .agentlogs import EVENT_SOURCE
from . import paths, hooks
from .config import load_config
from .lifecycle import state_for, history
from .pipeline import load_proposals, rejected_signals
from .policy import safe_target, executable_draft_issue, repo_lock
from .render import render
from .store import Store


class UnknownProposal(ValueError):
    pass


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

    def _row(self, store, cfg, p, vetoes):
        state = state_for(store, self.repo, p, cfg)
        issue = executable_draft_issue(p, cfg)
        vetoed = state.get('review_status') == 'rejected' or bool(vetoes.intersection(p.evidence))
        return dict(id=p.id, kind=p.kind, title=p.title, risk=p.risk,
                    review_status=state.get('review_status', 'pending'),
                    deploy_status=state.get('deploy_status', 'none'),
                    revision=state['revision'], policy_issue=issue, vetoed=vetoed)

    def _rows(self, store, cfg):
        vetoes = rejected_signals(store, self.repo)
        return [self._row(store, cfg, p, vetoes) for p in self._proposals(cfg)]

    def list(self):
        with self.snapshot() as (store, cfg):
            return self._rows(store, cfg)

    def show(self, pid):
        with self.snapshot() as (store, cfg):
            p = next((p for p in self._proposals(cfg) if p.id == pid), None)
            if p is None:
                raise UnknownProposal(f'unknown proposal: {pid}')
            row = self._row(store, cfg, p, rejected_signals(store, self.repo))
            diffs, conflicts = {}, []
            for rel, content in ({} if row['policy_issue'] else render(p, cfg)).items():
                target = safe_target(self.repo, rel)
                if target.exists() and (not target.is_file() or target.stat().st_size > 512_000):
                    conflicts.append(rel)
                    diffs[rel] = 'Preview unavailable: not a regular file or larger than 512 KB.'
                    continue
                old = target.read_text(encoding='utf-8', errors='replace') if target.is_file() else ''
                if target.exists() and target.read_bytes() != content.encode('utf-8'):
                    conflicts.append(rel)
                diffs[rel] = ''.join(difflib.unified_diff(old.splitlines(True), content.splitlines(True), fromfile='a/'+rel, tofile='b/'+rel))
            return {**p.to_dict(), **row, 'diffs': diffs, 'conflicts': conflicts}

    def history(self):
        with self.snapshot() as (store, _):
            return history(store, self.repo)

    def _overview(self, store, cfg, rows, h):
        repo = str(self.repo)
        incomplete = [d for d in h['deployments'] if d['status'] in ('writing','undoing','failed')]
        return dict(repo=repo, registered=repo in paths.load_registry(),
                    events=store.count_events(repo), prompts=store.count_events(repo,'prompt'),
                    hook_events=store.count_events(repo, source='hook'),
                    hook_prompts=store.count_events(repo, 'prompt', source='hook'),
                    log_events=sum(store.count_events(repo, source=s) for s in EVENT_SOURCE.values()),
                    last_event=store.last_event_ts(repo), last_run=store.last_run(repo),
                    lookback_days=cfg['analysis']['lookback_days'],
                    proposal_count=len(rows), pending=sum(r['review_status']=='pending' and not r['vetoed'] for r in rows),
                    accepted=sum(r['review_status']=='accepted' and not r['vetoed'] for r in rows),
                    blocked=sum(bool(r['policy_issue'] or r['vetoed']) for r in rows),
                    incomplete=incomplete, hooks=[dict(path=p, installed=i, note=n) for p,i,n in hooks.status(self.repo)])

    def dashboard(self):
        with self.snapshot() as (store, cfg):
            rows = self._rows(store, cfg)
            h = history(store, self.repo)
            return dict(overview=self._overview(store, cfg, rows, h), proposals=rows, history=h)

    def overview(self):
        return self.dashboard()['overview']
