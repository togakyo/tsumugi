import io
import json
import re
import time
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from subprocess import CompletedProcess
from unittest.mock import Mock, patch

from helpers import TsumugiTestCase
from tsumugi.cli import main
from tsumugi.config import load_config
from tsumugi.distill import cache_summary, quota_warning
from tsumugi.engines import CopilotCliEngine
from tsumugi.language import generation_summary
from tsumugi.llmcache import QUOTA_KEY, next_quota_reset
from tsumugi.pipeline import analyze, propose
from tsumugi.signals import Signal
from tsumugi.store import Store

EN = {'general': {'language': 'en'}}


def answer(title):
    return json.dumps(dict(kind='instruction', title=title, content='- ' + title))


def echo(system, user):
    """A deterministic model: one instruction named after the signal title in the prompt."""
    return answer(re.search(r'(?:タイトル|Title): (.*)', user).group(1))


class LLMCacheTest(TsumugiTestCase):
    def setUp(self):
        super().setUp()
        self.store = Store()
        self.addCleanup(self.store.close)
        self.analysis = analyze(self.repo, self.store)
        self.analysis.signals = [
            Signal(f's-{n:08x}', 'correction', title, f'Repeated {n + 3} times', n + 3, ['a', 'b'], [])
            for n, title in enumerate(['Run tests', 'Build docs', 'Check formatting'])
        ]
        self.engine = Mock(label='openai:test')
        self.engine.name = 'openai'
        self.engine.complete.side_effect = echo
        self.repo_key = str(self.repo)

    def cycle(self, **kw):
        with patch('tsumugi.pipeline.make_engine', return_value=(self.engine, 'openai')):
            return propose(self.analysis, self.store, **kw)

    def test_growing_counts_reuse_answers(self):
        _, log, _ = self.cycle()
        self.assertEqual(self.engine.complete.call_count, 3)
        self.assertEqual([e['cache'] for e in log], ['new'] * 3)
        for sig in self.analysis.signals:  # the next day: more occurrences, same request
            sig.count += 5
            sig.summary = f'Repeated {sig.count} times'
            sig.sessions.append('c')
        proposals, log, label = self.cycle()
        self.assertEqual(self.engine.complete.call_count, 3)
        self.assertEqual([e['cache'] for e in log], ['hit'] * 3)
        self.assertEqual(label, 'openai:test')
        self.assertEqual(sorted(p.title for p in proposals), ['Build docs', 'Check formatting', 'Run tests'])
        saved = self.store.last_generation(self.repo_key)
        self.assertEqual((saved['openai'], saved['reused']), (3, 3))
        self.assertIn('うち前回の LLM 結果を再利用 3 件', generation_summary(saved))
        self.assertIn('3 reused from earlier LLM answers', generation_summary(saved, EN))
        self.assertEqual(cache_summary(log), 'LLM 呼び出し 0 回 · 再利用 3 件')

    def test_changed_wording_expiry_and_force(self):
        self.cycle()
        self.analysis.signals[0].title = 'Run all tests'
        _, log, _ = self.cycle()
        self.assertEqual([e['cache'] for e in log], ['changed', 'hit', 'hit'])
        self.assertEqual(self.engine.complete.call_count, 4)
        prefix = f'llm-cache:{self.repo_key}:'
        for key, raw in self.store.meta_prefix(prefix).items():
            self.store.set_meta(key, json.dumps(dict(json.loads(raw), ts=time.time() - 31 * 86400)))
        _, log, _ = self.cycle()
        self.assertEqual([e['cache'] for e in log], ['changed'] * 3)
        _, log, _ = self.cycle(force=True)
        self.assertEqual([e['cache'] for e in log], ['forced'] * 3)
        self.assertEqual(self.engine.complete.call_count, 10)
        self.assertIn('LLM requests 3 · forced 3', cache_summary(log, EN))

    def test_disabled_cache_keeps_nothing(self):
        self.cycle()
        self.analysis.cfg['engine']['cache_days'] = 0
        _, log, _ = self.cycle()
        self.assertEqual(self.engine.complete.call_count, 6)
        self.assertFalse(any('cache' in e for e in log))
        self.assertEqual(self.store.meta_prefix(f'llm-cache:{self.repo_key}:'), {})

    def test_request_limit_converges_over_cycles(self):
        self.analysis.cfg['engine']['max_requests'] = 1
        proposals, log, _ = self.cycle()
        self.assertEqual(self.engine.complete.call_count, 1)
        self.assertEqual([e.get('fallback_reason') for e in log], [None, 'request_limit', 'request_limit'])
        self.assertEqual([p.engine for p in proposals], ['openai:test', 'heuristic', 'heuristic'])
        self.assertEqual(self.store.last_generation(self.repo_key)['limit'], 2)
        self.assertIn('呼び出し上限で規則ベース 2 件', cache_summary(log))
        self.assertIn('呼び出し上限でシグナル 2 件', generation_summary(self.store.last_generation(self.repo_key)))
        _, log, _ = self.cycle()
        self.assertEqual(self.engine.complete.call_count, 2)
        self.assertEqual([e['cache'] for e in log], ['hit', 'new', 'new'])
        self.assertEqual([e.get('fallback_reason') for e in log], [None, None, 'request_limit'])

    def test_quota_pause_carries_to_next_run_until_forced(self):
        engine = CopilotCliEngine({'allow_external': True})
        quota = CompletedProcess([], 1, '', 'You have exceeded your monthly quota')
        ok = [CompletedProcess([], 0, answer(t), '') for t in ('Run tests', 'Build docs', 'Check formatting')]

        def run(side_effect, **kw):
            with patch('tsumugi.pipeline.make_engine', return_value=(engine, 'copilot-cli')), \
                 patch('tsumugi.engines.shutil.which', return_value='copilot'), \
                 patch('tsumugi.engines.subprocess.run', side_effect=side_effect) as call:
                result = propose(self.analysis, self.store, **kw)
            return result, call.call_count

        expected = next_quota_reset(time.time())
        (_, log, _), calls = run([ok[0], quota])
        self.assertEqual(calls, 2)
        self.assertEqual(float(self.store.get_meta(QUOTA_KEY)), expected)
        self.assertIn('--force', quota_warning(log))
        self.assertIn('use --force to retry now', quota_warning(log, EN))
        (proposals, log, _), calls = run(AssertionError('Copilot must not be called while paused'))
        self.assertEqual(calls, 0)
        self.assertEqual([p.engine for p in proposals], ['copilot-cli', 'heuristic', 'heuristic'])
        self.assertEqual([e.get('retry_after') for e in log], [None, expected, expected])
        self.assertIn('LLM 呼び出し 0 回 · 再利用 1 件 · 新規 2 件', cache_summary(log))
        (proposals, log, _), calls = run([quota], force=True)  # still exhausted: keep the earlier answer
        self.assertEqual(calls, 1)
        self.assertEqual([p.engine for p in proposals], ['copilot-cli', 'heuristic', 'heuristic'])
        self.assertEqual([e['cache'] for e in log], ['hit', 'forced', 'forced'])
        self.assertIn('シグナル 2 件', quota_warning(log))
        saved = self.store.last_generation(self.repo_key)
        self.assertEqual((saved['copilot'], saved['reused'], saved['quota'], saved['errors']), (1, 1, 2, 0))
        (_, log, _), calls = run(ok, force=True)
        self.assertEqual(calls, 3)
        self.assertEqual(self.store.get_meta(QUOTA_KEY), '')
        self.assertFalse(quota_warning(log))

    def test_quota_resets_on_the_first_of_next_month_utc(self):
        stamp = lambda *d: datetime(*d, tzinfo=timezone.utc).timestamp()
        self.assertEqual(next_quota_reset(stamp(2026, 12, 22, 15)), stamp(2027, 1, 1))
        self.assertEqual(next_quota_reset(stamp(2027, 1, 31, 23, 59)), stamp(2027, 2, 1))

    def test_cli_force_and_reuse_output(self):
        def distill(*extra):
            with patch('tsumugi.cli.analyze', return_value=self.analysis), \
                 patch('tsumugi.pipeline.make_engine', return_value=(self.engine, 'openai')), \
                 redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()):
                self.assertEqual(main(['distill', '--repo', str(self.repo), *extra]), 0)
            return out.getvalue()

        self.assertIn('LLM 呼び出し 3 回 · 新規 3 件', distill())
        text = distill()
        self.assertIn('LLM 呼び出し 0 回 · 再利用 3 件', text)
        self.assertEqual(text.count('（前回の結果を再利用）'), 3)
        self.assertIn('LLM 呼び出し 3 回 · --force 指定 3 件', distill('--force'))

    def test_settings_are_validated(self):
        for line in ('cache_days = 400', 'max_requests = -1', 'cache_days = "30"'):
            (self.repo / '.tsumugi').mkdir(exist_ok=True)
            (self.repo / '.tsumugi/config.toml').write_text(f'[engine]\n{line}\n')
            with self.assertRaisesRegex(ValueError, r'engine\.(cache_days|max_requests)'):
                load_config(self.repo)
