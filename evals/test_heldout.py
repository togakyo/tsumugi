"""Offline checks for history-02: frozen inputs, graders, schedule and the run/report pipeline without a model."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent / 'replay'))
import heldout
from agent import digest
from heldout_checks import equality, media_row
from sources import CACHE, SOURCES

CACHED = all((CACHE / SOURCES[c][i]).exists() for c in heldout.CASES for i in (2, 3))

MEDIA = """    @ExperimentalCarApi
    @RequiresCarApi(8)
    @RequiresPermission(MEDIA_TEMPLATES)
    public static final int TYPE_MEDIA_PLAYBACK = 6 | TYPE_STANDARD;
...
    public static final @NonNull Action APP_ICON = new Action(TYPE_APP_ICON);
...
    public static final @NonNull Action PAN = new Action(TYPE_PAN);

    /** A standard action to show the media playback button. */
    @RequiresCarApi(8)
    @RequiresPermission(MEDIA_TEMPLATES)
    public static final @NonNull Action MEDIA_PLAYBACK = new Action(TYPE_MEDIA_PLAYBACK);
...
            if (mType == TYPE_MEDIA_PLAYBACK) {
                if (mIcon != null || (mTitle != null && !TextUtils.isEmpty(mTitle.toString()))) {
                    throw new IllegalStateException("MEDIA_PLAYBACK actions cannot have icons or titles");
                }
            }

            return new Action(this);"""

FACTORY = """
    @RequiresPermission(MEDIA_TEMPLATES)
    public static Action.@NonNull Builder createMediaPlaybackActionBuilder() {
        return new Builder(MEDIA_PLAYBACK);
    }"""

LISTENER = """            if (mType == TYPE_MEDIA_PLAYBACK) {
                if (mOnClickDelegate == null) {
                    throw new IllegalStateException("listener required");
                }"""

EQUALS = """    @Override
    public int hashCode() {
        return Objects.hash(mTitle, mType, mOnClickDelegate == null, mIcon, mBackgroundColor, mFlags, mIsEnabled);
    }

    @Override
    public boolean equals(@Nullable Object other) {
        Action otherAction = (Action) other;
        return Objects.equals(mTitle, otherAction.mTitle)
                && Objects.equals(mIcon, otherAction.mIcon)
                && Objects.equals(mOnClickDelegate == null, otherAction.mOnClickDelegate == null)
                && Objects.equals(mBackgroundColor, otherAction.mBackgroundColor)
                && Objects.equals(mFlags, otherAction.mFlags);
    }"""


class GraderTest(unittest.TestCase):
    def test_media_row_scores_each_part(self):
        self.assertTrue(all(media_row(MEDIA).values()))
        kept = media_row(MEDIA + FACTORY)
        self.assertFalse(kept['factory_removed'])
        self.assertTrue(kept['permission'])
        self.assertFalse(media_row(MEDIA.replace('if (mType == TYPE_MEDIA_PLAYBACK) {', LISTENER))['listener_optional'])
        partial = media_row(MEDIA.replace('    public static final @NonNull Action PAN = new Action(TYPE_PAN);\n', ''))
        self.assertFalse(partial['complete'])
        self.assertFalse(partial['factory_removed'])  # a member left out of a partial answer is not a removal
        other = media_row(MEDIA.replace('@RequiresPermission(MEDIA_TEMPLATES)\n    public static final @NonNull',
                                        '@RequiresPermission(Car.PERMISSION_MEDIA_TEMPLATES)\n    public static final @NonNull'))
        self.assertFalse(other['permission'])
        self.assertTrue(other['car_api'])
        commented = media_row(MEDIA.replace('    public static final @NonNull Action MEDIA_PLAYBACK',
                                            '    // public static final @NonNull Action MEDIA_PLAYBACK'))
        self.assertFalse(commented['constant'])
        self.assertFalse(commented['permission'])

    def test_equality_control(self):
        self.assertTrue(all(equality(EQUALS).values()))
        self.assertFalse(equality(EQUALS.replace('mIcon, mBackgroundColor', 'mIcon == null, mBackgroundColor'))['hash_icon'])
        self.assertFalse(equality(EQUALS.replace(', mFlags, mIsEnabled', ', mIsEnabled'))['hash_flags'])
        self.assertFalse(equality(EQUALS.replace('Objects.equals(mBackgroundColor, otherAction.mBackgroundColor)',
                                                 'true'))['equals_color'])
        self.assertFalse(equality(EQUALS.replace('mOnClickDelegate == null, mIcon', 'mOnClickDelegate, mIcon'))['listener_presence'])
        same = '(mOnClickDelegate == null) == (otherAction.mOnClickDelegate == null)'  # grader v2: an equivalent form
        self.assertTrue(equality(EQUALS.replace('Objects.equals(mOnClickDelegate == null, otherAction.mOnClickDelegate == null)',
                                                same))['listener_presence'])
        self.assertFalse(equality(EQUALS.replace('Objects.equals(mOnClickDelegate == null, otherAction.mOnClickDelegate == null)',
                                                 'Objects.equals(mOnClickDelegate, otherAction.mOnClickDelegate)'))['listener_presence'])
        leaked = equality('@RequiresPermission(MEDIA_TEMPLATES)\n' + EQUALS)
        self.assertFalse(leaked['scope'])
        self.assertTrue(leaked['hash_icon'])
        self.assertFalse(any(v for k, v in equality('not java').items() if k != 'scope'))

    def test_regression_is_per_check(self):
        self.assertEqual(heldout.compare({'a': 0, 'b': 3}, {'a': 3, 'b': 2}), 'regression')
        self.assertEqual(heldout.compare({'a': 1}, {'a': 1}), 'unchanged')
        self.assertEqual(heldout.compare({'a': 1}, {'a': 2}), 'improved')


class PlanTest(unittest.TestCase):
    def test_guidance_is_the_published_history01_draft(self):
        text = heldout.guidance()
        published = json.loads((heldout.ROOT / 'docs' / 'history-evidence.json').read_text())
        refine = [t['rule'] for t in published['car']['trials'] if t['phase'] == 'refine']
        self.assertEqual(text['tsumugi'], refine[0])
        self.assertEqual(text['none'], '')
        comments = text['review'].splitlines()
        self.assertEqual(len(comments), 5)
        for line in comments:  # the same reviewer comments, without the draft around them
            self.assertIn(line, text['tsumugi'])
        self.assertNotIn('<!--', text['review'])

    def test_schedule_rotates_conditions(self):
        cells = heldout.schedule()
        self.assertEqual(len(cells), heldout.TRIALS * len(heldout.CASES) * len(heldout.CONDITIONS))
        for case in heldout.CASES:
            orders = [[c for k, c, t in cells if k == case and t == trial] for trial in range(1, heldout.TRIALS + 1)]
            for place in range(len(heldout.CONDITIONS)):
                self.assertCountEqual([o[place] for o in orders], heldout.CONDITIONS)

    def test_prompt_reads_parent_only_and_differs_only_in_guidance(self):
        parent = '\n'.join(f'parent {i}' for i in range(1, 700))
        with patch('heldout.read', return_value=parent) as read:
            for case in heldout.CASES:
                base = heldout.prompt(case, 'none')
                for condition in ('review', 'tsumugi'):
                    rule = heldout.guidance()[condition]
                    self.assertEqual(heldout.prompt(case, condition).replace(f'Local instructions:\n{rule}\n', ''), base)
            self.assertEqual({c.args for c in read.call_args_list}, {(case, 0) for case in heldout.CASES})

    def test_frozen_fixture_matches_inputs_that_need_no_network(self):
        fixture = json.loads(heldout.FIXTURE.read_text())
        self.assertEqual(fixture['grader_sha256'], digest((heldout.HERE / 'heldout_checks.py').read_text()))
        self.assertEqual(fixture['guidance'], heldout.guidance())
        self.assertEqual(fixture['schedule'], heldout.schedule())
        for case, spec in fixture['cases'].items():
            self.assertEqual(spec['task'], heldout.CASES[case]['task'])
            self.assertEqual([tuple(s) for s in spec['spans']], heldout.CASES[case]['spans'])
            self.assertTrue(all(spec['target'].values()))
            self.assertFalse(all(spec['parent'].values()))  # the grader can tell the change apart

    def test_published_history02(self):
        from evidence import published_heldout
        self.assertCountEqual(published_heldout(), [
            ('media_row', 'none', 20, 21), ('media_row', 'review', 15, 21), ('media_row', 'tsumugi', 18, 21),
            ('equality', 'none', 18, 18), ('equality', 'review', 18, 18), ('equality', 'tsumugi', 18, 18),
        ])
        published = json.loads((heldout.ROOT / 'docs' / 'history-02-evidence.json').read_text())
        self.assertEqual(published['superseded']['grader_sha256'], heldout.GRADER_V1)
        self.assertEqual(published['superseded']['summary']['equality']['counts']['none']['listener_presence'], 0)
        self.assertFalse(any('answer' in trial for trial in published['trials']))  # digests only, never the text

    def test_freeze_never_rewrites(self):
        with self.assertRaises(FileExistsError):
            heldout.freeze()


@unittest.skipUnless(CACHED, 'pinned sources not fetched: make replay-fetch')
class OfflineRunTest(unittest.TestCase):
    def test_fixture_is_current(self):
        heldout.frozen()

    def answers(self, prompt_digest, fixture):
        for case, spec in fixture['cases'].items():
            for condition, request in spec['requests'].items():
                if request == prompt_digest:
                    if case == 'equality':
                        return EQUALS
                    return MEDIA if condition == 'none' else MEDIA + FACTORY
        raise AssertionError('unknown request')

    def test_run_then_report_without_a_model(self):
        fixture = heldout.frozen()

        def fake(request, model, timeout, name='claude-sonnet-test'):
            self.assertEqual(timeout, fixture['timeout_seconds'])
            answer = self.answers(digest(request), fixture)
            return dict(request=digest(request), answer=answer, response=digest(answer),
                        models=[name, 'claude-haiku-helper'], cost=0.01)

        with tempfile.TemporaryDirectory() as tmp, patch('heldout.RESULTS', Path(tmp)):
            heldout.run('offline', ask=fake)
            with self.assertRaises(FileExistsError):
                heldout.run('offline', ask=fake)  # never mix attempts in one folder
            evidence = heldout.score('offline')
            media = evidence['summary']['media_row']
            self.assertEqual(media['counts']['none']['factory_removed'], 3)
            self.assertEqual(media['counts']['tsumugi']['factory_removed'], 0)
            self.assertEqual(media['versus_none'], {'review': 'regression', 'tsumugi': 'regression'})
            self.assertEqual(evidence['summary']['equality']['versus_none'], {'review': 'unchanged', 'tsumugi': 'unchanged'})
            self.assertEqual(evidence['models'], ['claude-sonnet-test'])
            self.assertNotIn('answer', evidence['trials'][0])

            path = Path(tmp) / 'offline' / 'equality-none-2.json'
            row = json.loads(path.read_text())
            path.write_text(json.dumps(dict(row, answer=row['answer'] + ' ')))
            with self.assertRaisesRegex(ValueError, 'provenance'):
                heldout.score('offline')
            path.write_text(json.dumps(dict(row, models=['claude-sonnet-other'])))
            with self.assertRaisesRegex(ValueError, 'Model changed'):
                heldout.score('offline')
            path.unlink()
            with self.assertRaisesRegex(ValueError, 'Incomplete'):
                heldout.score('offline')

    def test_changed_inputs_stop_the_run(self):
        with patch.dict(heldout.CASES['equality'], task='A different task.'):
            with self.assertRaisesRegex(ValueError, 'cases'):
                heldout.frozen()


class FollowupTest(unittest.TestCase):
    def test_conflicts_on_published_tasks(self):
        from tsumugi.preflight import conflicts
        previous = json.loads(heldout.FIXTURE.read_text())
        plan = json.loads((heldout.HERE / 'history-03.json').read_text())
        self.assertEqual(plan['previous'], digest(heldout.FIXTURE.read_text()))
        for case, spec in previous['cases'].items():
            self.assertEqual(conflicts(spec['task'], previous['guidance']['tsumugi']),
                             plan['cases'][case]['hits'])

    def test_public_counts(self):
        import evidence
        self.assertEqual(list(evidence.preflight_results()), [('media_row', 21, 21)])
        self.assertEqual(list(evidence.coverage_results()), [('regression', 16, 17), ('stale-02', 5, 5)])


if __name__ == '__main__':
    unittest.main()
