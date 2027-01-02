import time
import unittest

from tsumugi.config import DEFAULTS, load_config
from tsumugi.distill import heuristic_proposal
from tsumugi.mirror import measure
from tsumugi.signals import build_sessions, extract_signals
from tsumugi.textutil import followup_kind

EN = dict(DEFAULTS, general=dict(DEFAULTS['general'], language='en'))
LAZY = ['コミットしてプッシュして、次に進めてください', '進めてください', '続けて', 'OK', 'はい、お願いします',
        'Run the tests and commit the changes', 'テストを実行して結果を確認して']
TASKS = ['ログイン画面のバリデーションを追加して', 'READMEのインストール手順を更新して',
         'APIのタイムアウトを30秒にして', 'CSVの読み込みを高速化して']


def sessions(per_session, count=4):
    now, events = time.time(), []
    for s in range(count):
        for k, text in enumerate(per_session(s)):
            events.append(dict(repo='/r', session_id=f'sess{s}', ts=now - 3600 * (10 - s) + k * 60,
                               event='prompt', text=text, source='hook'))
    return events


class FollowupTest(unittest.TestCase):
    def test_classification(self):
        cases = {
            'OK': 'continue', '進めてください': 'continue', 'はい、お願いします': 'continue', 'Go ahead': 'continue',
            'その方針で進めてください': 'continue', '提案内容の順番ですすめてOKです': 'continue', 'LGTM': 'continue',
            'コミットしてプッシュして、次に進めてください': 'vcs', 'commit and push': 'vcs', 'PRを作って': 'vcs',
            'Run the tests and commit the changes': 'vcs', 'テストを実行して結果を確認して': 'verify',
            'Fix the failing tests': 'verify', 'ビルドして': 'verify',
            'ログイン画面のバリデーションを追加して': '', 'README を更新して': '', 'Fix the bug in the parser': '',
            'OKです。ただしログはLOG_INFOで出して': '', 'printfじゃなくてLOG_INFOを使って': '', '/tsumugi-distill': '',
            '続けて' + 'あ' * 90: '',
        }
        self.assertEqual({text: followup_kind(text) for text in cases}, cases)

    def test_an_approval_may_repeat_what_the_agent_proposed(self):
        asked = 'テストは通りました。次は README の更新と、不要なブランチの削除です。進めますか？'
        cases = {
            'はい、READMEの更新を進めてください': 'continue', 'READMEの更新とブランチの削除を進めて': 'continue',
            'はい、コミットしてブランチを削除してください': 'vcs', '引き続き進めてください': 'continue', '次進めてください': 'continue',
            'READMEを更新して': '',  # no word of approval: it could be a task of its own
            'はい、CHANGELOGの更新も進めて': '', 'READMEの更新を進めてもよいですか': '', 'ブランチの削除は進めないで': '',
        }
        self.assertEqual({text: followup_kind(text, asked) for text in cases}, cases)
        self.assertEqual(followup_kind('はい、READMEの更新を進めてください'), '')
        self.assertEqual(followup_kind('Yes, update the README', 'Shall I update the README?'), 'continue')

    def test_approvals_in_other_words(self):
        for text in ('sure', 'I agree', 'Please move on', 'yes, let’s do it', 'ok go', 'contineu', 'can you continue?', 'はい。お願いします',
                     'じゃあ、そうしよう', '続けてもらえますか？', 'おねがいできますか？？', 'めっちゃいいですね！！', 'OKです！', 'では、次へ'):
            self.assertEqual(followup_kind(text), 'continue', text)
        for text in ('次はどうすればいいんだっけ', 'どこで確認できる？', 'それで？', 'では', 'now', 'ok?', '進めていいの？', 'もういい', 'go back',
                     'go to the docs', 'yes but use sqlite', 'いいけど色が違う', 'good question', '1', '?', '続きは明日'):
            self.assertEqual(followup_kind(text), '', text)

    def test_giving_back_the_one_thing_the_agent_offered(self):
        for text, asked in (('修正してください', '方法Bが適切です。修正しますか？'), ('fix it', "I'd leave it, but happy to fix it if you want."),
                            ('add the tests', 'Done. Should I add the tests?')):
            self.assertEqual((followup_kind(text, asked), followup_kind(text)), ('continue', ''), text)
        for text, asked in (('use brew', 'Should I use brew or npm?'), ('修正してください', '修正しました。'), ('修正しました', '修正しますか？'),
                            ('add the docs', 'Should I add the tests?'), ('修正は必要ですか？', '修正しますか？')):
            self.assertEqual(followup_kind(text, asked), '', text)

    def test_long_repetition_is_quick(self):
        started = time.perf_counter()
        for text in ('いいですね' * 15 + 'x', 'してそれして' * 13 + '色', 'do it so ' * 8 + 'x', '続き続け' * 19 + '色'):
            followup_kind(text[:80])
        self.assertLess(time.perf_counter() - started, 1)

    def test_only_the_message_just_before_a_prompt_counts(self):
        now = time.time()

        def event(age, kind, text):
            return dict(repo='/r', session_id='s', ts=now - age, event=kind, text=text, source='hook')
        found = build_sessions([event(50, 'assistant', 'READMEの更新を進めますか？'), event(40, 'prompt', 'READMEの更新を進めて'),
                                event(30, 'prompt', 'READMEの更新を進めて'), event(20, 'assistant', '済みました')])
        self.assertEqual([kind for _, _, kind in found['s'].followups()], ['continue', ''])
        self.assertEqual(measure(found, now=now)['kinds'], {'continue': 1})

    def test_lazy_prompts_become_one_harness_signal_not_skills(self):
        cfg = load_config(None)
        signals, _ = extract_signals(sessions(lambda s: [TASKS[s]] + LAZY), cfg, None)
        self.assertEqual([s.kind for s in signals], ['routine_followup'])
        sig = signals[0]
        self.assertEqual((sig.count, len(sig.sessions)), (28, 4))
        self.assertEqual({k: sig.data[k] for k in ('continue', 'verify', 'vcs', 'prompts')},
                         {'continue': 16, 'verify': 4, 'vcs': 8, 'prompts': 32})
        self.assertIn('hitl', sig.dimensions)
        proposal = heuristic_proposal(sig, cfg)
        self.assertEqual((proposal.kind, proposal.slug), ('instruction', 'keep-going'))
        self.assertIn('自分で実行', proposal.content)
        self.assertIn('コミットまで進めて', proposal.content)
        english = heuristic_proposal(extract_signals(sessions(lambda s: [TASKS[s]] + LAZY), EN, None)[0][0], EN)
        self.assertEqual(english.title, 'Keep going without asking at each step')
        self.assertIn('commit without asking', english.content)

    def test_real_repeated_requests_still_become_skills(self):
        cfg = load_config(None)
        repeated = 'ログイン画面のバリデーションを追加して、エラーメッセージを日本語で表示して'
        kinds = [s.kind for s in extract_signals(sessions(lambda s: [repeated] + LAZY), cfg, None)[0]]
        self.assertIn('recurring_prompt', kinds)
        self.assertIn('routine_followup', kinds)

    def test_occasional_followups_are_not_a_signal(self):
        cfg = load_config(None)
        busy = [f'{task}（{n}回目の調整）' for task in TASKS for n in range(6)]
        signals, _ = extract_signals(sessions(lambda s: busy + ['OK', '進めて']), cfg, None)
        self.assertNotIn('routine_followup', [s.kind for s in signals])  # 8 of 104 prompts: under 10%
