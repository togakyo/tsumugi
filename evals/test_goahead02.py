"""goahead-02 on made-up logs: no real record is read."""
import copy
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

import evidence
import goahead02 as ab

PLAN = dict(ab.SETTINGS, runner_sha256='r', plan_sha256='p')
DAYS = dict(A='2027-01-04', B='2027-01-18')


def rows(project, day, count, approvals=0, stops=0, model='m', started=None):
    ts = ab.midnight(day) + 3600
    return [dict(project=project, ts=ts + n, started=ab.midnight(started) if started else ts, source='codex', model=model,
                 kind='continue' if n < approvals else 'task', stop=n >= count - stops) for n in range(count)]


def both(after_a=10, after_b=10, **fields):
    return (rows('A', '2026-12-20', 40, 20) + rows('A', '2027-01-10', 40, after_a, **fields)
            + rows('B', '2027-01-05', 40, 20) + rows('B', '2027-01-25', 40, after_b))


class CompareTest(unittest.TestCase):
    def decision(self, before, after):
        keys = ('requests', 'continue', 'overreach')
        return ab.decide(dict(zip(keys, before)), dict(zip(keys, after)), PLAN)

    def test_boundaries(self):
        self.assertEqual(self.decision((30, 15, 0), (30, 10, 0)), 'met')  # exactly one third fewer
        self.assertEqual(self.decision((30, 15, 0), (30, 11, 0)), 'not_met')
        self.assertEqual(self.decision((30, 15, 1), (60, 10, 2)), 'met')  # the same rate of overreach
        self.assertEqual(self.decision((30, 15, 0), (30, 5, 1)), 'not_met')
        self.assertEqual(self.decision((29, 15, 0), (30, 5, 0)), 'pending')
        self.assertEqual(self.decision((30, 0, 0), (30, 0, 0)), 'pending')

    def test_both_projects_decide_together(self):
        self.assertEqual(ab.compare(both(), DAYS, PLAN)['decision'], 'met')
        self.assertEqual(ab.compare(both(after_b=20), DAYS, PLAN)['decision'], 'mixed')
        self.assertEqual(ab.compare(both(20, 20), DAYS, PLAN)['decision'], 'not_met')
        self.assertEqual(ab.compare(both()[:120], DAYS, PLAN)['decision'], 'pending')

    def test_a_change_of_model_is_not_taken_for_an_effect(self):
        result = ab.compare(both(model='newer'), DAYS, PLAN)['projects']['A']
        self.assertEqual((result['all']['after']['requests'], result['common_models'], result['decision']), (40, [], 'pending'))

    def test_periods(self):
        found = rows('A', '2026-12-06', 1) + rows('A', '2026-12-07', 1) + rows('A', '2027-01-03', 1) + rows('A', '2027-01-04', 1) \
            + rows('A', '2027-01-04', 2, started='2027-01-03') + rows('A', '2027-01-31', 1) + rows('A', '2027-02-01', 1)
        cut = ab.periods(found, '2027-01-04', PLAN)
        self.assertEqual((cut['days'], len(cut['before']), len(cut['after'])), (28, 2, 2))
        self.assertEqual(ab.periods(found, '2027-01-25', PLAN)['days'], 21)  # late: shorter on both sides

    def test_the_second_project_is_the_control_until_its_turn(self):
        control = ab.compare(both(), DAYS, PLAN)['control']
        self.assertEqual((control['B']['days'], control['B']['before']['requests'], control['B']['after']['requests']), (14, 0, 40))


class ReadTest(unittest.TestCase):
    def test_fields_without_text(self):
        def claude(kind, second, text, **fields):
            content = text if kind == 'user' else [dict(type='text', text=text)]
            return dict(dict(type=kind, sessionId='c', entrypoint='claude-vscode', cwd='/work/a/sub',
                             timestamp=f'2027-01-05T00:00:{second:02}Z', message=dict(role=kind, content=content)), **fields)

        def codex(kind, second, **payload):
            return dict(type=kind, timestamp=f'2027-01-05T01:00:{second:02}Z', payload=payload)

        def item(role, second, text):
            return codex('response_item', second, type='message', role=role, content=[dict(type='input_text', text=text)])
        answer = claude('assistant', 2, '直しました。READMEの更新に進みますか？')
        answer['message']['model'] = 'opus'
        logs = {
            'claude/projects/p/c.jsonl': [claude('user', 1, '秘密の機能を直して'), answer, claude('user', 3, 'READMEの更新を進めて'),
                                          claude('user', 4, '[Request interrupted by user]'), claude('user', 5, '元に戻して'),
                                          claude('user', 6, '/clear'), claude('user', 7, '自動', entrypoint='sdk-cli'),
                                          claude('user', 8, 'ほかの作業', cwd='/work/other')],
            'codex/sessions/x.jsonl': [codex('session_meta', 0, id='x', cwd='/work/b', source='vscode'),
                                       codex('turn_context', 1, cwd='/work/b', model='gpt'), item('user', 2, '進めて'),
                                       codex('event_msg', 3, type='turn_aborted', reason='interrupted')],
        }
        with tempfile.TemporaryDirectory() as tmp:
            for name, records in logs.items():
                path = Path(tmp) / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('\n'.join(map(json.dumps, records)))
            with mock.patch.dict('os.environ', CLAUDE_CONFIG_DIR=f'{tmp}/claude', CODEX_HOME=f'{tmp}/codex'):
                found = ab.read(dict(A='/work/a', B='/work/b'))
        kept = sorted(found.values(), key=lambda r: r['ts'])
        self.assertEqual([(r['project'], r['kind'], r['stop'], r['model']) for r in kept],
                         [('A', 'task', False, 'opus'), ('A', 'continue', False, 'opus'), ('A', 'interrupt', False, 'opus'),
                          ('A', 'task', True, 'opus'), ('B', 'continue', False, 'gpt'), ('B', 'interrupt', False, 'gpt')])
        self.assertEqual(ab.tally([r for r in kept if r['project'] == 'A']), dict(requests=3, **{'continue': 1}, verify=0, vcs=0, overreach=2))
        self.assertNotRegex(json.dumps(found, ensure_ascii=False), '秘密|進めて|/work')
        self.assertEqual(len({r['started'] for r in kept}), 2)

    def test_kept_rows_survive_lost_logs_and_kinds_stay_hidden(self):
        old = {'1': rows('A', '2026-12-20', 1, 1)[0]}
        merged = ab.merge(old, {'1': dict(old['1'], kind='task'), '2': rows('A', '2027-01-05', 1)[0]})
        self.assertEqual((merged['1']['kind'], len(merged), ab.merge(merged, {})), ('continue', 2, merged))
        self.assertEqual(ab.totals(merged.values()), {'A': {'2026-12-14': 1, '2027-01-04': 1}})


class StepTest(unittest.TestCase):
    def test_no_result_before_the_end(self):
        class Early(ab.date):
            @classmethod
            def today(cls):
                return cls(2027, 2, 14)
        with tempfile.TemporaryDirectory() as tmp, mock.patch.multiple(ab, OUT=Path(tmp), frozen=lambda: PLAN, date=Early):
            ab._save(Path(tmp) / 'projects.json', dict(A=dict(path='/a', applied='2027-01-04')))
            with self.assertRaisesRegex(SystemExit, 'opens after'):
                ab.main('score')

    def test_the_plan_text_and_settings_agree(self):
        text = (ab.ROOT / 'docs/goahead-02.md').read_text(encoding='utf-8')
        for value in (*ab.SETTINGS['planned'].values(), ab.SETTINGS['last'], ab.SETTINGS['rules'], '最長28日', '30件未満', '10件以上'):
            self.assertIn(value, text)
        if ab.PLAN.exists():
            plan = json.loads(ab.PLAN.read_text())
            self.assertEqual({k: plan[k] for k in ab.SETTINGS}, ab.SETTINGS)

    def test_published_counts_are_checked(self):
        data = json.loads(json.dumps(dict({k: PLAN[k] for k in ('run', *ab.FILES)}, exports=[], **ab.compare(both(), DAYS, PLAN))))
        self.assertEqual(evidence.before_after(data, PLAN), 'met')
        for change in (lambda d: d.update(decision='mixed'), lambda d: d.update(plan_sha256='x'),
                       lambda d: d['projects']['A'].update(decision='pending'),
                       lambda d: d['projects']['A']['same_models']['after'].update({'continue': 1}),
                       lambda d: d['projects']['B']['models']['m']['before'].update(requests=99)):
            broken = copy.deepcopy(data)
            change(broken)
            with self.assertRaises(ValueError):
                evidence.before_after(broken, PLAN)


if __name__ == '__main__':
    unittest.main()
