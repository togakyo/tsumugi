"""Replay routine follow-ups offline. Only aggregate counts leave the in-memory copy."""
import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

from tsumugi import paths
from tsumugi.config import DEFAULTS
from tsumugi.distill import heuristic_proposal
from tsumugi.mirror import measure
from tsumugi.signals import build_sessions, followup_signals
from tsumugi.store import Store
from tsumugi.textutil import followup_kind

# Synthetic regression cases, not a random sample of user requests.
CASES = {
    'continue': ['進めてください', 'はい', 'お願いします', 'そのまま続けて', 'OK', 'Go ahead', 'Yes', 'Please proceed'],
    'verify': ['テストを実行して', 'ビルドして', 'Run the tests', 'Check the build'],
    'vcs': ['コミットして', 'プッシュして', 'Commit the changes', 'Create a PR'],
    '': ['いいえ', 'やめて', '進めないでください', '承認しません', 'テストしないで', 'コミットしないでください',
         'プッシュは禁止です', 'まだマージしないで', 'Stop', 'No', 'Do not commit', "Don't push", 'Never merge',
         'Do not run the tests', 'なぜ？', 'エラーを修正して', 'READMEを更新して', 'Fix the parser', '/test', '?'],
}


def scores():
    return {label or 'other': [sum(followup_kind(t) == label for t in texts), len(texts)]
            for label, texts in CASES.items()}


def replay(events):
    sessions = build_sessions(events)
    counts = measure(sessions)
    signals = followup_signals(sessions, DEFAULTS)
    proposal = heuristic_proposal(signals[0], DEFAULTS) if signals else None
    return dict(prompts=counts['prompts'], sessions=counts['sessions'], kinds=counts['kinds'],
                keep_going=bool(proposal and proposal.slug == 'keep-going'))


def saved(path, repos):
    with closing(Store(Path(':memory:'))) as copy:
        with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)) as source:
            source.backup(copy.conn)
        copy._migrate_notices()
        return [replay(copy.events(repo)) for repo in repos]


if __name__ == '__main__':
    if sys.argv[1:2] == ['goahead']:  # labelled sample: see docs/goahead-01.md
        import goahead
        sys.exit(goahead.main(sys.argv[2] if len(sys.argv) == 3 else ''))
    print(json.dumps(dict(synthetic=scores(), saved=saved(paths.registry_path().with_name('tsumugi.db'),
                                                        paths.load_registry())), indent=2))
