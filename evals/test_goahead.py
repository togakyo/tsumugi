"""goahead-01b on made-up prompts: no real record is read and no label is real."""
import copy
import json
import subprocess
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

import evidence
import goahead
from followups import CASES
from tsumugi.textutil import followup_kind

PLAN = dict(goahead.SETTINGS, **dict.fromkeys(goahead.FILES, 'd'))
BOTH = dict(PLAN, languages=['ja', 'en'])
DAY = datetime(2026, 12, 1).timestamp()


def row(text, n=0, **fields):
    return dict(dict(source='codex', session='s', ts=DAY + n, text=text, context='続けますか？', after='続けます。'), **fields)


def sampled(*texts):
    return goahead.draw(goahead.frame([row(t, n) for n, t in enumerate(texts)], PLAN)[0], PLAN)


def answered(sample, choose):
    return {str(r['id']): choose(r['typed']) for r in sample}


def published(sample, answers):
    return dict({k: PLAN[k] for k in ('run', *goahead.FILES)}, sample=goahead.counts(sample),
                results=goahead.score(PLAN, sample, answers, {}, followup_kind))


class FrameTest(unittest.TestCase):
    def test_what_is_left_out(self):
        late = datetime(2027, 1, 2).timestamp()
        rows = [row('進めて'), row('進めて'), row('進めて', 5), row('/clear', 1), row('あ' * 81, 2), row('👍', 3),
                row('Go ahead', 4), row('進めて', ts=late)]
        kept, out = goahead.frame(rows, BOTH)
        self.assertEqual([(r['typed'], r['language']) for r in kept], [('進めて', 'ja'), ('Go ahead', 'en'), ('進めて', 'ja')])
        self.assertEqual(out, dict(duplicate=1, command=1, long=1, no_language=1, outside_period=1))

    def test_the_editor_context_is_not_what_the_person_typed(self):
        text = '# Context from my IDE setup:\n\n## Open tabs:\n- a.py\n\n## My request for Codex:\n進めて\n'
        kept, _ = goahead.frame([row(text)], PLAN)
        self.assertEqual((kept[0]['typed'], kept[0]['text']), ('進めて', text))

    def test_the_sample_is_capped_repeatable_and_masked(self):
        texts = [f'{n}番を直して' for n in range(300)]
        sample = sampled(*texts)
        self.assertEqual(goahead.counts(sample)['ja']['requests'], PLAN['sample'])
        self.assertEqual(sample, sampled(*texts))
        secret = 'ghp_' + 'a1B2' * 9
        masked = goahead.draw(goahead.frame([row('進めて', context=secret)], PLAN)[0], PLAN)
        self.assertNotIn(secret, json.dumps(masked))


    def test_requests_of_the_first_round_are_left_out(self):
        plan = dict(PLAN, sample=6)
        rows = goahead.frame([row(t, n) for n, t in enumerate(['進めて'] * 4 + [f'{n}番を直して' for n in range(8)])], plan)[0]
        first = [dict(typed=r['typed']) for r in goahead._pick(rows, plan['excludes']['seed'], 6, ['ja', 'en'])]
        rest = goahead.not_drawn(rows, plan, first)
        self.assertEqual(sorted([r['typed'] for r in rest] + [r['typed'] for r in first]), sorted(r['typed'] for r in rows))
        known = {r['typed'] for r in first}
        self.assertTrue(all(r['new'] == (r['typed'] not in known) for r in goahead.draw(rest, plan, first)))
        with self.assertRaises(SystemExit):
            goahead.not_drawn(rows, plan, [dict(typed='別')] * 6)

    def test_the_rules_get_the_message_as_it_is_stored(self):
        sample = goahead.draw(goahead.frame([row('進めて', context='あ' * 2100 + '終')], PLAN)[0], PLAN)
        self.assertEqual(sample[0]['stored'], 'あ' * 2000 + '…[+101 chars]')
        self.assertTrue(sample[0]['context'].endswith('終'))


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
        self.assertEqual([(r['context'], r['after']) for r in rows],
                         [('', ''), ('', '直しました。続けますか？'), ('直しました。続けますか？', '')])
        self.assertEqual(seen, {'c', 'a', 'b'})  # saved events must not bring scripted sessions back


class SuggestTest(unittest.TestCase):
    def test_batches_resume_and_bad_answers_are_dropped(self):
        sample, sent = sampled(*(f'{n}番を直して' for n in range(40))), []

        def call(model, prompt):
            self.assertEqual(model, PLAN['suggest_model'])
            items = json.loads(prompt)
            self.assertEqual(set(items[0]), {'id', 'before', 'request', 'after'})
            sent.append(len(items))
            if len(sent) == 2:
                raise RuntimeError('quota')
            return [dict(id=i['id'], label='other', reason='理由') for i in items[1:]] + [
                dict(id=items[0]['id'], label='made up', reason=''), dict(id=999, label='other', reason='')], 0.1, ['m']
        with tempfile.TemporaryDirectory() as tmp, mock.patch('builtins.print'):
            path = Path(tmp) / 's.json'
            self.assertEqual(len(goahead.suggest(PLAN, sample, path, call, workers=1)['items']), 31)
            data = goahead.suggest(PLAN, sample, path, call, workers=1)
        self.assertEqual(sent, [32, 8, 9])
        self.assertEqual(len(data['items']), 39)
        self.assertNotIn('999', data['items'])

    def test_the_helper_gets_no_tools_settings_or_predictions(self):
        reply = dict(structured_output=dict(items=[]), total_cost_usd=0.1, modelUsage={'m': {}})
        with mock.patch('subprocess.run', return_value=mock.Mock(returncode=0, stdout=json.dumps(reply))) as run:
            self.assertEqual(goahead.claude('m', 'x'), ([], 0.1, ['m']))
        args = run.call_args.args[0]
        self.assertEqual(args[args.index('--tools') + 1], '')
        for flag in ('--strict-mcp-config', '--no-session-persistence', '--disable-slash-commands'):
            self.assertIn(flag, args)
        self.assertNotRegex(goahead.RUBRIC, r'followup_kind|textutil|tsumugi')


class LabelTest(unittest.TestCase):
    def test_context_suggestion_resume_and_going_back(self):
        sample = sampled('進めて', '進めて', 'READMEを直して')
        offered = {str(sample[0]['id']): dict(label='avoidable', reason='確認だけ'), str(sample[1]['id']): dict(label='keep', reason='公開前')}
        shown = []

        def run(path, *keys):
            replies = iter(keys)
            return goahead.label(sample, offered, path, read=lambda _: next(replies), write=shown.append)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'labels.json'
            self.assertFalse(run(path, '', 'b', '6', 'q'))
            self.assertEqual(json.loads(path.read_text()), {str(sample[0]['id']): 'other'})
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertTrue(run(path, '', '', '9', '4'))  # no suggestion for the third: Enter is not an answer
            self.assertEqual([json.loads(path.read_text())[str(r['id'])] for r in sample], ['other', 'keep', 'verify'])
        for part in ('続けますか？', '続けます。', '案: 2', '確認だけ'):
            self.assertIn(part, shown[0])
        self.assertNotRegex('\n'.join(shown), r'followup')


class ScoreTest(unittest.TestCase):
    def test_counts_rates_and_reasons(self):
        rows = [row(t, n, context='READMEの更新に進みますか？') for n, t in enumerate(
            ['進めて', '進めて', 'READMEの更新を進めて', '問題ないので続けて', 'CHANGELOGに進めて', 'READMEを直して', 'はい', 'テストして'])]
        sample = goahead.draw(goahead.frame(rows, PLAN)[0], PLAN, [dict(typed='進めて')])
        answers = answered(sample, {'進めて': 'avoidable', 'READMEの更新を進めて': 'avoidable', '問題ないので続けて': 'keep',
                                    'CHANGELOGに進めて': 'keep', 'READMEを直して': 'other', 'はい': 'unsure', 'テストして': 'verify'}.get)
        offered = {k: dict(label='avoidable', reason='') for k in list(answers)[:7]}
        result = goahead.score(PLAN, sample, answers, offered, followup_kind)['ja']
        rates = {k: (v['labelled'], v['said'], v['real'], v['hit']) for k, v in result['rates'].items()}
        self.assertEqual(rates, dict(requests=(7, 3, 5, 3), new_texts=(5, 1, 3, 1), old_rules=(7, 2, 5, 2)))
        self.assertEqual(result['missed'], dict(refusal_word=1, word_not_in_message=1))
        self.assertEqual(result['split'], dict(keep=2, avoidable=3, unsure=0))
        self.assertEqual(result['suggestions']['accepted'] + result['suggestions']['changed'], 7)
        self.assertEqual(result['suggestions']['without'], 1)
        self.assertEqual(result['decision'], 'pending')

    def test_the_old_rules_come_from_git(self):
        try:
            old = goahead.old_rules(PLAN['old_rules'])
        except subprocess.CalledProcessError:
            self.skipTest('a shallow clone does not hold the old commit')
        self.assertEqual((old('進めて'), old('次進めてください'), followup_kind('次進めてください')), ('continue', '', 'continue'))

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
        answers = answered(sample, lambda t: 'keep')
        answers.popitem()
        with self.assertRaises(SystemExit):
            goahead.score(PLAN, sample, answers, {}, followup_kind)


class EvidenceTest(unittest.TestCase):
    def test_published_counts_are_checked_and_hold_no_text(self):
        truth = {t: kind or 'other' for kind, texts in CASES.items() for t in texts}
        sample = sampled(*(t for t in truth if not t.startswith('/')))
        data = published(sample, answered(sample, lambda t: 'avoidable' if truth[t] == 'continue' else truth[t]))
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
        breaks(lambda d: d['results']['ja']['split'].update(keep=99))
        breaks(lambda d: d['results']['ja']['suggestions'].update(accepted=99))

    def test_the_plan_text_and_settings_agree(self):
        text = (goahead.ROOT / 'docs/goahead-01b.md').read_text(encoding='utf-8')
        for value in ('20270103', '250件', 'claude-opus-5-6', '200件以上', '適合率80%以上', '再現率70%以上', 'b67348b'):
            self.assertIn(value, text)
        if goahead.PLAN.exists():
            plan = json.loads(goahead.PLAN.read_text())
            self.assertEqual({k: plan[k] for k in goahead.SETTINGS}, goahead.SETTINGS)


if __name__ == '__main__':
    unittest.main()
