"""goahead-03 on made-up sessions: nothing is fetched or sent."""
import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import evidence
import goahead03 as g

PLAN = g.SETTINGS


def listed(n, owner=None, languages=None, **fields):
    return dict(session=f's{n}', repo=f'r{n}', owner=owner or f'o{n}', user='u', agent='Claude Code', kind='', fork=False,
                path=f'transcripts/{n}.jsonl', size=1000, prompts=languages or dict(ENGLISH=30), **fields)


def request(repo='r', typed='ok', n=0, **fields):
    return dict(dict(key=f'{repo}-{n}', repo=repo, owner=repo, user='u', source='codex', groups=['general'], language='en', typed=typed,
                     text=typed, stored='', context='', after='', machine=False), **fields)


class ChoiceTest(unittest.TestCase):
    def test_only_readable_sessions_of_people(self):
        rows = [listed(0), dict(listed(1), fork=True), dict(listed(2), kind='agent_review'), dict(listed(3), agent='Cursor'),
                dict(listed(4), size=PLAN['max_file'] + 1), dict(listed(5), size=0), dict(listed(6), kind='imported')]
        self.assertEqual([r['session'] for r in g.usable(rows, PLAN)], ['s0', 's6'])

    def test_one_repository_per_owner_and_none_from_the_pilot(self):
        rows = [listed(0, 'pilot'), listed(1, 'pilot'), listed(2, 'a'), listed(3, 'a'), listed(4, 'b', dict(JAPANESE=30)),
                listed(5, 'c', dict(KOREAN=5, ENGLISH=1))]
        choice = g.choose(rows, PLAN, {'r0': []})
        self.assertEqual(len(choice['general']), 2)  # a and b; c has too few prompts
        self.assertEqual((choice['ja'], choice['other'], choice['reserve']), ([['s4']], [['s5']], []))
        self.assertEqual(choice, g.choose(rows[::-1], PLAN, {'r0': []}))


class FetchTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patch = mock.patch.object(g, 'OUT', Path(folder.name))
        patch.start()
        self.addCleanup(patch.stop)
        g._save(g.OUT / 'budget.json', dict(bytes=PLAN['limit_bytes'] - 2000))

    def test_the_limit_holds_before_anything_is_fetched(self):
        get = mock.Mock(return_value=b'x' * 1000)
        with self.assertRaises(SystemExit):
            g.fetch([listed(n) for n in range(3)], PLAN, get)
        get.assert_not_called()
        self.assertEqual(g.fetch([listed(0), listed(1)], PLAN, get)['used'], PLAN['limit_bytes'])
        self.assertEqual(g.fetch([listed(0)], PLAN, get)['files'], 0)  # already here
        self.assertEqual(g.local(listed(0)).stat().st_mode & 0o777, 0o600)

    def test_reading_leaves_out_commands_repeats_and_machine_text(self):
        def line(kind, text, n, **fields):
            return json.dumps(dict(type=kind, sessionId='s', cwd='/w', timestamp=f'2026-05-01T00:00:{n:02}Z',
                                   message=dict(role=kind, content=[dict(type='text', text=text)]), **fields))
        template = 'Review the following change and answer with a list of findings. ' * 2
        log = [line('user', 'fix it', 1), line('assistant', 'Shall I update the README?', 2), line('user', 'yes', 3),
               line('user', 'yes', 3), line('user', '/clear', 4), line('user', 'run', 5, entrypoint='sdk-py'),
               line('user', '[dispatch 3] work', 6), line('user', '[Image #1] wrong colour', 7), line('user', '[docs](x) are old', 8),
               *(line('user', template + str(n), 10 + n) for n in range(3))]
        g.fetch([listed(0)], PLAN, lambda *_: '\n'.join(log).encode())
        rows, out = g.read([listed(0)], dict(s0=['general']))
        self.assertEqual([r['typed'] for r in rows if not r['machine']],
                         ['fix it', 'yes', '[Image #1] wrong colour', '[docs](x) are old'])
        self.assertEqual(out, dict(command=1, duplicate=1, machine=4, scripted=1))
        self.assertEqual(rows[1]['stored'], 'Shall I update the README?')

    def test_codex_sessions_of_a_person_and_of_a_script(self):
        def log(origin):
            said = dict(type='response_item', timestamp='2026-05-01T00:00:01Z', payload=dict(
                type='message', role='user', content=[dict(type='input_text', text='go ahead')]))
            return '\n'.join(map(json.dumps, [dict(type='session_meta', payload=dict(id='s', source=origin)), said])).encode()
        row = dict(listed(0), agent='Codex')
        for origin, want in (('cli', 1), ('exec', 0)):
            g._save(g.OUT / 'budget.json', dict(bytes=0))
            g.local(row).unlink(missing_ok=True)
            g.fetch([row], PLAN, lambda *_: log(origin))
            self.assertEqual(len(g.read([row], dict(s0=['general']))[0]), want)


class LanguageTest(unittest.TestCase):
    def test_spoken(self):
        for text, marks, want in (('進めて', {}, 'ja'), ('承認', dict(JAPANESE=3), 'ja'), ('继续', dict(CHINESE=3), 'other'),
                                  ('承認', dict(JAPANESE=3, CHINESE=1), 'other'), ('계속', {}, 'other'), ('да', {}, 'other'),
                                  ('pode continuar', dict(PORTUGUESE=2), 'other'), ('go ahead', dict(ENGLISH=2), 'en'), ('1', {}, 'none')):
            self.assertEqual(g.spoken(text, marks), want, text)

    def test_translation_is_used_and_resumed(self):
        rows = [request(typed='继续', language='other', n=n) for n in range(20)] + [request(typed='长' * 81, language='other', n=99)]
        reply = lambda model, prompt: ([dict(id=i['id'], language='zh', before='Shall I go on?', request='Continue', after='')
                                        for i in json.loads(prompt)], 0.5)
        calls = mock.Mock(side_effect=[RuntimeError(), reply(None, json.dumps([dict(id=n) for n in range(4)]))])
        with tempfile.TemporaryDirectory() as folder, mock.patch('builtins.print'):
            path = Path(folder) / 't.json'
            self.assertEqual(len(g.translate(rows, PLAN, path, calls, workers=1)['items']), 4)
            data = g.translate(rows, PLAN, path, reply)
        self.assertEqual((len(data['items']), data['cost']), (20, 1.0))  # the long one is never sent
        done = g.in_english(rows, data['items'])
        self.assertEqual((done[0]['text'], done[0]['stored'], done[0]['language'], done[-1]['language']),
                         ('Continue', 'Shall I go on?', 'translated', 'other'))
        kept = g.in_english(rows[:1], {rows[0]['key']: dict(language='en', before='', request='changed', after='')})[0]
        self.assertEqual((kept['typed'], kept['language']), ('继续', 'en'))


class ShareTest(unittest.TestCase):
    def rows(self, repos, go, n=20):
        return [request(f'r{r}', 'ok' if i < go else 'add a login page', i) for r in range(repos) for i in range(n)]

    def decision(self, rows, translated=()):
        return g.share_report(rows, dict(translated), PLAN)['decision']

    def test_boundaries(self):
        self.assertEqual(self.decision(self.rows(30, 2)), 'met')
        self.assertEqual(self.decision(self.rows(30, 1)), 'not_met')
        self.assertEqual(self.decision(self.rows(29, 2)), 'pending')
        self.assertEqual(self.decision(self.rows(30, 2, 19)), 'pending')

    def test_waits_for_translations_and_ignores_other_groups(self):
        rows = self.rows(30, 2)
        extra = request('r0', '继续', 50, language='other')
        self.assertEqual(self.decision([*rows, extra]), 'pending')
        done = {extra['key']: dict(language='zh', before='', request='Continue', after='')}
        report = g.share_report([*rows, extra], done, PLAN)
        self.assertEqual((report['decision'], report['repositories']['pairs'][-1]), ('met', [21, 3]))
        self.assertEqual(self.decision([*rows, *(dict(r, groups=['ja'], repo='x' + r['repo']) for r in self.rows(40, 0))]), 'met')

    def test_interval(self):
        found = g.summary([[100, n] for n in range(1, 31)], PLAN)
        self.assertEqual((found['median'], found['interval']), (0.155, [0.1, 0.21]))  # ranks 10 and 21 of 30


class LabelTest(unittest.TestCase):
    def test_draw_caps_owners_and_takes_english_from_the_general_sample(self):
        rows = [request('a', 'ok', n) for n in range(50)] + [request('b', 'ok', n, groups=['ja']) for n in range(5)] \
            + [request('c', '進めて', n, language='ja', groups=['ja']) for n in range(30)] + [request('d', 'x' * 81)]
        sample = g.draw(rows, {}, PLAN)
        self.assertEqual(sorted((r['owner'], r['language']) for r in sample), [('a', 'en')] * 10 + [('c', 'ja')] * 20)
        self.assertEqual(sample, g.draw(rows[::-1], {}, PLAN))

    def test_translated_requests_have_no_verdict(self):
        sample = [dict(request(typed='ok', language=lang), id=n) for n, lang in enumerate(['en'] * 200 + ['translated'] * 2)]
        answers = {str(r['id']): 'keep' for r in sample}
        found = g.score(sample, answers, {'0': dict(label='other')}, PLAN)
        self.assertEqual({k: v['decision'] for k, v in found.items()}, dict(en='met', ja='pending', translated='descriptive'))
        self.assertEqual((found['en']['rates']['hit'], found['en']['suggestions_changed']), (200, 1))


class PublishedTest(unittest.TestCase):
    def test_published_counts_support_the_decisions(self):
        data = json.loads((g.ROOT / 'docs/goahead-03-evidence.json').read_text())
        plan = json.loads(g.PLAN.read_text())
        main, decision, labels = evidence.public_share(data, plan)
        self.assertEqual((main['units'], decision, {k: v[1] for k, v in labels.items()}),
                         (33, 'not_met', dict(en='not_met', ja='not_met', translated='descriptive')))
        for change in (lambda d: d.update(revision='x'), lambda d: d['share'].update(decision='met'),
                       lambda d: d['share']['repositories']['pairs'].pop(), lambda d: d['labels']['en'].update(decision='met'),
                       lambda d: d['labels']['ja']['confusion']['continue'].update({'continue': 8})):
            altered = copy.deepcopy(data)
            change(altered)
            with self.assertRaises(ValueError):
                evidence.public_share(altered, plan)


if __name__ == '__main__':
    unittest.main()
