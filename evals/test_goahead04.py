"""goahead-04 on made-up listings: nothing is fetched or sent."""
import copy
import unittest

import evidence
import goahead04 as g
from test_goahead03 import listed, request

PLAN = g.SETTINGS


class SplitTest(unittest.TestCase):
    rows = [listed(n, languages=dict(JAPANESE=40 - n)) for n in range(9)] + [listed(9), listed(10, 'pilot', dict(JAPANESE=50))]

    def test_a_third_of_the_people_and_never_both_sides(self):
        people = g.split(self.rows, PLAN, {'pilot'})
        self.assertEqual((len(people['dev']), len(people['test'])), (3, 6))
        self.assertEqual(sorted(people['dev'] + people['test']), [f'o{n}' for n in range(9)])
        self.assertEqual([sum(f'o{n}' in people['dev'] for n in range(i, i + 3)) for i in (0, 3, 6)], [1, 1, 1])  # as many busy ones
        self.assertEqual(people, g.split(self.rows[::-1], PLAN, {'pilot'}))

    def test_more_sessions_only_where_requests_are_missing(self):
        found = g.more_japanese(self.rows, PLAN, ['o0', 'o1', 'o2'], dict(o0=30, o1=0, o2=0), {'s2'})
        self.assertEqual([r['session'] for r in found], ['s1'])


class DrawTest(unittest.TestCase):
    def test_labelled_long_and_machine_requests_stay_out(self):
        rows = [request(n=1), request(n=2), request(typed='x' * 81, n=3), request(n=4, machine=True)]
        self.assertEqual([r['key'] for r in g.short(rows, PLAN, {'r-1'})], ['r-2'])

    def test_caps(self):
        pool = [request(n=n) for n in range(40)] + [request('j', n=n, language='ja') for n in range(40)]
        sample = g.draw(pool, PLAN['dev'], 'seed')
        self.assertEqual((sum(r['language'] == 'en' for r in sample), len(sample)), (10, 40))
        self.assertEqual(sample, g.draw(pool[::-1], PLAN['dev'], 'seed'))

    def test_tables(self):
        sample = [dict(request(typed=t), id=n) for n, t in enumerate(['ok', 'add a page', 'hm'])]
        found = g.tables(sample, {'0': 'continue', '1': 'other', '2': 'continue'}, lambda text, before: 'continue' if text == 'ok' else '')
        self.assertEqual((found['en']['rates']['precision'], found['en']['rates']['recall']), (1.0, 0.5))


def labelled(go, rest, lang='en', start=0, **fields):
    rows = [dict(request(f'{lang}{n % 20}', 'ok' if n < go else 'add a page', n + start, language=lang, **fields), id=n + start, use=[lang])
            for n in range(go + rest)]
    return rows, {str(r['id']): dict(label='keep' if r['typed'] == 'ok' else 'other') for r in rows}


class MeasureTest(unittest.TestCase):
    def test_the_people_measured_on_are_new(self):
        rows = [listed(0, 'seen'), listed(1, 'dev'), listed(2, 'new'), listed(3, 'test', dict(JAPANESE=30)), listed(4, 'test', dict(JAPANESE=30))]
        choice = g.choose(rows, PLAN, dict(dev=['dev'], test=['test']), {'seen'}, dict(test=5), {'s3'})
        self.assertEqual(choice, dict(general=[['s2']], reserve=[], ja=['s4']))

    def test_what_each_request_counts_for(self):
        general = [request('a', n=n) for n in range(15)] + [request('b', n=0, language='translated')]
        sample = g.to_label(general, [request('j', n=n, language='ja') for n in range(40)], PLAN)
        counts = {use: sum(use in r['use'] for r in sample) for use in ('share', 'en', 'ja')}
        self.assertEqual((counts, len(sample)), (dict(share=16, en=10, ja=30), 46))

    def test_half_of_the_blind_requests_are_approvals_and_the_label_is_not_shown(self):
        (a, one), (b, two) = labelled(20, 50), labelled(5, 50, 'ja', 100)
        blind = g.pick_blind(a + b, one | two, PLAN)
        go = [r['typed'] == 'ok' for r in blind]
        self.assertEqual((len(blind), sum(go)), (60, 20))  # only five Japanese approvals exist
        reply = lambda model, prompt: ([dict(id=i['id'], before='前', request='訳', after='後') for i in g.json.loads(prompt)], 0.1)
        rows, cost = g.with_japanese(blind, PLAN, reply)
        self.assertEqual({('（訳）訳' in r['typed'], 'en' in r['use']) for r in rows}, {(True, True), (False, False)})
        self.assertNotIn('label', rows[0])
        with self.assertRaises(SystemExit):
            g.with_japanese(blind, PLAN, lambda *_: ([], 0))

    def test_agreement_boundary(self):
        blind, labels = labelled(30, 30)
        answers = {k: v['label'] for k, v in labels.items()}
        for changed, passed in ((6, True), (7, False)):
            mixed = dict(answers, **{str(n): 'other' for n in range(changed)})
            self.assertEqual(g.agreement(blind, labels, mixed, PLAN)['passed'], passed)
        self.assertTrue(g.agreement(blind, labels, dict(answers, **{'0': 'avoidable'}), PLAN)['same'] == 60)  # only approval or not
        unsure = g.agreement(blind, labels, dict(answers, **{str(n): 'unsure' for n in range(11)}), PLAN)
        self.assertEqual((unsure['sure'], unsure['passed']), (49, False))

    def test_accuracy_needs_trusted_labels_and_enough_approvals(self):
        rule = {'new': lambda text, before: 'continue' if text == 'ok' else '', 'old': lambda text, before: ''}
        rules = dict(corrected=rule['new'], before=rule['old'])

        def decision(go, trusted=True):
            rows, labels = labelled(go, 200)
            kinds = {k: 'continue' if v['label'] == 'keep' else 'other' for k, v in labels.items()}
            return g.accuracy(rows, kinds, rules, trusted, dict(PLAN, test=dict(en={})))['en']
        self.assertEqual([decision(30)['decision'], decision(29)['decision'], decision(30, False)['decision']], ['met', 'pending', 'pending'])
        self.assertEqual(decision(30)['before']['rates']['hit'], 0)

    def test_share_by_label_counts_long_requests_as_tasks(self):
        rows = [request('a', n=n) for n in range(20)] + [request('b', n=n) for n in range(19)]
        sample = [dict(r, id=n, use=['share']) for n, r in enumerate(rows[:10])]
        found = g.label_shares(rows, sample, {str(n): 'continue' if n < 4 else 'other' for n in range(10)}, PLAN)
        self.assertEqual(found['pairs'], [[20, 4]])


class PublishedTest(unittest.TestCase):
    def test_published_counts_support_the_decisions(self):
        data = g.json.loads((g.ROOT / 'docs/goahead-04-evidence.json').read_text())
        plan = g.json.loads(g.PLAN.read_text())
        check, accuracy, (main, decision) = evidence.people_share(data, plan)
        self.assertEqual((check['same'], check['sure'], check['passed'], main['units'], decision, {k: v[1] for k, v in accuracy.items()}),
                         (34, 57, False, 42, 'pending', dict(en='pending', ja='pending')))
        for change in (lambda d: d.update(revision='x'), lambda d: d['agreement'].update(passed=True),
                       lambda d: d['agreement']['counts']['ja'].update(both=16), lambda d: d['share'].update(decision='not_met'),
                       lambda d: d['share']['by_label']['pairs'].pop(), lambda d: d['accuracy']['en'].update(decision='not_met'),
                       lambda d: d['accuracy']['ja']['before']['confusion']['continue'].update({'continue': 8})):
            altered = copy.deepcopy(data)
            change(altered)
            with self.assertRaises(ValueError):
                evidence.people_share(altered, plan)


if __name__ == '__main__':
    unittest.main()
