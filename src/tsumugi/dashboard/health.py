"""Per-dashboard summary cache. Full diagnostics and CLI always run fresh."""
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Lock

from .. import audit


class HealthCache:
    def __init__(self):
        self.executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="rule-health")
        self.entries = {}
        self.lock = Lock()

    @staticmethod
    def _summary(repo):
        result = audit.run(repo)
        # Keep counts and finding types, never the rule bodies.
        result['findings'] = [{k: f[k] for k in ('kind', 'cross_agent') if k in f}
                              for f in result['findings']]
        return time.monotonic(), result

    def get(self, repo):
        with self.lock:
            future = self.entries.get(repo)
            if future and future.done():
                if future.exception():
                    del self.entries[repo]
                    return None
                finished, result = future.result()
                if time.monotonic() - finished < 60:
                    return result
                future = None
            if not future:
                self.entries[repo] = self.executor.submit(self._summary, repo)
        return audit.run(repo, quick=True)

    def close(self):
        self.executor.shutdown(wait=False, cancel_futures=True)
