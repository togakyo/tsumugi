"""goahead-01 on made-up prompts: no real record is read and no label is real."""
import copy
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

import evidence
import goahead
from followups import CASES

PLAN = dict(goahead.SETTINGS, detector_sha256='d', runner_sha256='r', plan_sha256='p')
DAY = datetime(2026, 12, 1).timestamp()


def row(text, n=0, **fields):
    return dict(dict(source='codex', session='s', ts=DAY + n, text=text, context='続けますか？'), **fields)


def sampled(*texts):
    return goahead.draw(goahead.frame([row(t, n) for n, t in enumerate(texts)], PLAN)[0], PLAN)


def labelled(sample, kind, split='avoidable'):
    kinds = {k: kind(rows[0]['typed']) for k, rows in goahead.groups(sample).items()}
    return dict(kinds=kinds, split={str(i): split for i in goahead.split_ids(sample, kinds, PLAN)})


def published(sample, labels):
    return dict({k: PLAN[k] for k in ('run', *goahead.FILES)}, sample=goahead.counts(sample),
                results=goahead.score(PLAN, sample, labels))


class FrameTest(unittest.TestCase):
    def test_what_is_left_out(self):
        late = datetime(2027, 1, 2).timestamp()
        rows = [row('進めて'), row('進めて'), row('進めて', 5), row('/clear', 1), row('あ' * 81, 2), row('👍', 3),
                row('Go ahead', 4), row('進めて', ts=late)]
        kept, out = goahead.frame(rows, PLAN)
        self.assertEqual([(r['typed'], r['language']) for r in kept], [('進めて', 'ja'), ('Go ahead', 'en'), ('進めて', 'ja')])
        self.assertEqual(out, dict(duplicate=1, command=1, long=1, no_language=1, outside_period=1))

    def test_the_editor_context_is_not_what_the_person_typed(self):
        text = '# Context from my IDE setup:\n\n## Open tabs:\n- a.py\n\n## My request for Codex:\n進めて\n'
        kept, _ = goahead.frame([row(text)], PLAN)
        self.assertEqual((kept[0]['typed'], kept[0]['text']), ('進めて', text))

    def test_the_sample_is_capped_repeatable_and_masked(self):
        texts = [f'{n}番を直して' for n in range(300)] + ['Go ahead']
        sample = sampled(*texts)
        self.assertEqual(goahead.counts(sample)['ja']['requests'], PLAN['sample'])
        self.assertEqual(goahead.counts(sample)['en']['requests'], 1)
        self.assertEqual(sample, sampled(*texts))
        secret = 'ghp_' + 'a1B2' * 9
        masked = goahead.draw(goahead.frame([row('進めて', context=secret)], PLAN)[0], PLAN)
        self.assertNotIn(secret, json.dumps(masked))


class ReadTest(unittest.TestCase):
    def write(self, path, *records):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('\n'.join(json.dumps(r) for r in records))

    def test_prompts_a_script_sent_are_left_out(self):
        def user(text, entry, second):
            return dict(type='user', sessionId='c', entrypoint=entry, promptSource='sdk', cwd='/x',
                        timestamp=f'2026-12-01T00:00:0{second}Z', message=dict(role='user', content=text))

        def item(role, text, second):
            return dict(type='response_item', timestamp=f'2026-12-01T00:00:0{second}Z',
                        payload=dict(type='message', role=role, content=[dict(type='input_text', text=text)]))
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            self.write(home / 'claude/projects/p/c.jsonl', user('進めて', 'claude-vscode', 1), user('自動', 'sdk-ts', 2))
            self.write(home / 'codex/sessions/a.jsonl', dict(type='session_meta', payload=dict(id='a', source='vscode')),
                       item('user', '直して', 1), item('assistant', '直しました。続けますか？', 2), item('user', '続けて', 3))
            self.write(home / 'codex/sessions/b.jsonl', dict(type='session_meta', payload=dict(id='b', source='exec')),
                       item('user', '試行', 1))
            seen = set()
            env = dict(CLAUDE_CONFIG_DIR=str(home / 'claude'), CODEX_HOME=str(home / 'codex'))
            with mock.patch.dict('os.environ', env):
                rows = list(goahead._logs(seen))
        self.assertEqual([r['text'] for r in rows], ['進めて', '直して', '続けて'])
        self.assertEqual(rows[-1]['context'], '直しました。続けますか？')
        self.assertEqual(seen, {'c', 'a', 'b'})  # saved events must not bring scripted sessions back


class LabelTest(unittest.TestCase):
    def test_labels_resume_go_back_and_never_show_the_prediction(self):
        sample = sampled('進めて', '進めて', 'テストして', 'READMEを直して')
        shown = []

        def run(path, *keys):
            replies = iter(keys)
            return goahead.label(PLAN, sample, path, read=lambda _: next(replies), write=shown.append)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'labels.json'
            self.assertFalse(run(path, '4', 'x', 'b', '1', 'q'))
            self.assertEqual(list(json.loads(path.read_text())['kinds'].values()), ['continue'])
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertFalse(run(path, 'c', '1', '1', 'q'))  # three distinct texts, then one approval at a time
            self.assertTrue(run(path, *'1' * 4))
            data = json.loads(path.read_text())
        self.assertEqual(len(data['kinds']), 3)
        self.assertEqual(set(data['split'].values()), {'keep'})
        self.assertEqual(len(data['split']), 4)
        self.assertNotRegex('\n'.join(shown), r'continue|verify|vcs|followup')


class ScoreTest(unittest.TestCase):
    def test_counts_rates_and_reasons(self):
        sample = sampled('進めて', '進めて', '問題ないので続けて', 'READMEを直して', 'はい', 'テストして')
        approvals = ('進めて', '問題ないので続けて')
        labels = labelled(sample, lambda t: 'continue' if t in approvals else 'unsure' if t == 'はい'
                          else 'verify' if t == 'テストして' else 'other')
        result = goahead.score(PLAN, sample, labels)['ja']
        self.assertEqual(result['rates']['requests'], dict(labelled=5, said=2, real=3, hit=2, precision=1.0, recall=0.667))
        self.assertEqual(result['rates']['texts'], dict(labelled=4, said=1, real=2, hit=1, precision=1.0, recall=0.5))
        self.assertEqual(result['missed'], dict(refusal_word=1))
        self.assertEqual(result['split'], dict(keep=0, avoidable=3, unsure=0))
        self.assertEqual(result['decision'], 'pending')

    def test_decision_boundaries(self):
        def decide(labelled, said, real, hit):
            return goahead.decide(dict(labelled=labelled, said=said, real=real, hit=hit, precision=0, recall=0), PLAN)
        self.assertEqual(decide(200, 100, 100, 80), 'met')
        self.assertEqual(decide(200, 100, 100, 79), 'not_met')  # precision
        self.assertEqual(decide(200, 70, 100, 70), 'met')
        self.assertEqual(decide(200, 69, 100, 69), 'not_met')  # recall
        self.assertEqual(decide(199, 100, 100, 100), 'pending')

    def test_unfinished_labels_are_refused(self):
        sample = sampled('進めて', 'READMEを直して')
        labels = labelled(sample, lambda t: 'continue')
        for part in ('kinds', 'split'):
            broken = copy.deepcopy(labels)
            broken[part].popitem()
            with self.assertRaises(SystemExit):
                goahead.score(PLAN, sample, broken)


class EvidenceTest(unittest.TestCase):
    def test_published_counts_are_checked_and_hold_no_text(self):
        truth = {t: kind or 'other' for kind, texts in CASES.items() for t in texts}
        sample = sampled(*(t for t in truth if not t.startswith('/')))
        data = published(sample, labelled(sample, truth.get))
        self.assertEqual(evidence.goahead(data, PLAN)['ja'][1], 'pending')
        self.assertNotIn('進めて', json.dumps(data, ensure_ascii=False))

        def breaks(change):
            broken = copy.deepcopy(data)
            change(broken)
            with self.assertRaises(ValueError):
                evidence.goahead(broken, PLAN)
        breaks(lambda d: d.update(detector_sha256='other'))
        breaks(lambda d: d['results']['ja'].update(decision='met'))
        breaks(lambda d: d['results']['ja']['rates']['requests'].update(precision=0.5))
        breaks(lambda d: d['results']['ja']['confusion']['requests']['other'].update(other=0))
        breaks(lambda d: d['results']['ja']['missed'].update(length=1))

    def test_the_plan_text_and_settings_agree(self):
        text = (goahead.ROOT / 'docs/goahead-01.md').read_text(encoding='utf-8')
        for value in ('20270102', '最大250件', '最大60件', '200件以上', '適合率80%以上', '再現率70%以上', '80文字以下'):
            self.assertIn(value, text)
        if goahead.PLAN.exists():
            plan = json.loads(goahead.PLAN.read_text())
            self.assertEqual({k: plan[k] for k in goahead.SETTINGS}, goahead.SETTINGS)


if __name__ == '__main__':
    unittest.main()
