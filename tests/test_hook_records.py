"""Hook events that are not the person's words, and captured events nobody has imported yet."""
import json
import time

from helpers import TsumugiTestCase
from tsumugi import mcp, paths, today
from tsumugi.config import load_config
from tsumugi.ingest import ingest_inbox, waiting
from tsumugi.service import ReadService
from tsumugi.signals import extract_signals
from tsumugi.store import Store
from tsumugi.textutil import command_example, is_verification, shell_head, typed_text
from tsumugi.worklog import lines, recent

NOTICE = ('<task-notification>\n<task-id>{0}</task-id>\n<summary>Monitor event: "chain: always stop on errors"</summary>\n'
          '<event>PRIVATE_EVENT {0}</event>\n</task-notification>')


class HookRecordsTest(TsumugiTestCase):
    def setUp(self):
        super().setUp()
        self.register()
        self.store = Store()
        self.addCleanup(self.store.close)
        self.cfg = load_config(self.repo)
        self.now = time.time()

    def prompt(self, text, age=0, session='s1', cwd=None):
        self.feed([('UserPromptSubmit', dict(hook_event_name='UserPromptSubmit', session_id=session,
                                             cwd=str(cwd or self.repo), prompt=text, timestamp=self.now - age))])

    def events(self):
        return self.store.events(str(self.repo))

    def test_typed_text(self):
        for text, expected in ((NOTICE, ''), ('<agent-message from="a1">done</agent-message>', ''),
                               ('<task-notification>\n<event>long…[+900 chars]', ''),  # cut before storage
                               (NOTICE + '\nREADMEを直して', 'READMEを直して'),
                               ('<ide_opened_file>a.py</ide_opened_file>\n直して', '直して'),
                               ('<task-notification> の扱いを直して',) * 2, ('<div> を直して',) * 2,
                               ('これは何？ ' + NOTICE,) * 2, ('', '')):
            self.assertEqual(typed_text(text), expected, text[:40])

    def test_client_messages_are_not_prompts(self):
        for n in range(4):
            self.prompt(NOTICE.format(n), age=100 - n, session=f's{n % 2}')
        self.prompt(NOTICE.format(9) + '\nREADMEを直して', age=10)
        ingest_inbox(self.store)
        self.assertEqual(self.store.count_events(str(self.repo), 'prompt'), 1)
        self.assertEqual(self.store.count_events(str(self.repo), 'notice'), 4)
        self.assertEqual([e['text'] for e in self.events() if e['event'] == 'prompt'], ['READMEを直して'])
        signals, stats = extract_signals(self.events(), self.cfg)
        self.assertEqual((stats['prompts'], [s.kind for s in signals]), (1, []))

    def test_saved_client_messages_are_reclassified_once(self):
        self.prompt(NOTICE)
        self.prompt('<div> を直して')
        ingest_inbox(self.store)
        self.store.conn.execute("UPDATE events SET event='prompt'")  # as older versions saved them
        self.store.conn.execute("DELETE FROM meta WHERE key='notices-v1'")
        self.store.conn.commit()
        for _ in range(2):
            store = Store()
            self.assertEqual([(e['event'], e['text']) for e in store.events(str(self.repo))],
                             [('notice', NOTICE), ('prompt', '<div> を直して')])
            store.set_meta('offset:' + next(paths.inbox_dir().glob('*.jsonl')).name, '0')
            self.assertEqual(ingest_inbox(store)['inserted'], 0)  # the dedupe key did not change
            store.close()

    def test_waiting_counts_only_this_project_and_only_after_a_while(self):
        self.assertIsNone(waiting(self.store, self.repo))
        self.prompt('PRIVATE_TEXT', age=60)
        self.assertIsNone(waiting(self.store, self.repo))  # a running daemon will import it soon
        self.prompt('PRIVATE_TEXT 2', age=7200)
        other = self.make_repo(self.tmp / 'other')
        self.register(other)
        self.prompt('other', age=7200, cwd=other)
        with next(paths.inbox_dir().glob('*.jsonl')).open('a') as f:
            f.write('broken\n[]\n{"repo": ')  # invalid, not an event, still being written
        found = waiting(self.store, self.repo)
        self.assertEqual(found['events'], 2)
        self.assertAlmostEqual(found['latest'], self.now - 60, places=2)
        self.assertEqual(self.store.count_events(), 0)  # looking does not import
        ingest_inbox(self.store)
        self.assertIsNone(waiting(self.store, self.repo))

    def test_views_of_saved_data_say_so(self):
        service = ReadService(self.repo)
        self.prompt('PRIVATE_TEXT', age=7200)
        overview = service.overview()
        self.assertEqual(overview['health'], '要確認')
        self.assertIn('tsumugi ingest', overview['advice'])
        work = recent(self.store, self.repo, self.cfg, self.now)
        self.assertTrue(lines(work, self.cfg)[0].startswith('- ⚠ 未取り込みの記録が 1 件あります'))
        self.assertIn('1 captured event(s) not imported yet', lines(work, {'general': {'language': 'en'}})[0])
        data = service.today()
        self.assertIn('未取り込みの記録が 1 件', '\n'.join(today.describe(data, self.cfg)))
        merged = today.merge([('a', 'a', data), ('b', 'b', dict(data, waiting=None)), ('c', 'c', data)])
        self.assertEqual(merged['waiting']['events'], 2)
        self.assertIn('未取り込み', mcp.call('get_handoff', {}, self.repo)['summary'][0])
        for name in mcp.FROM_RECORDS:
            result = mcp.call(name, {}, self.repo)
            self.assertEqual(result['not_imported']['events'], 1, name)
            self.assertNotIn('PRIVATE_TEXT', json.dumps(result))
        self.assertNotIn('not_imported', mcp.call('get_approved_rules', {}, self.repo))
        ingest_inbox(self.store)
        self.assertEqual(service.overview()['health'], '受信済み')
        self.assertIsNone(service.today()['waiting'])
        self.assertNotIn('not_imported', mcp.call('get_verification_status', {}, self.repo))

    def test_last_check_shows_what_ran(self):
        self.store.insert_events([dict(repo=str(self.repo), session_id='s', ts=self.now - 60, event='tool_post', source='hook',
                                       tool_name='Bash', tool_result='ok', tool_input=json.dumps(
                                           {'command': f'cd {self.repo}/a/very/long/folder/name && python3 -B test_a.py -v'}))])
        self.assertEqual(recent(self.store, self.repo, self.cfg, self.now)['verification']['command'], 'python3 -B test_a.py -v')

    def test_waiting_is_not_the_work(self):
        patterns = self.cfg['analysis']['verify_patterns']
        self.assertEqual(shell_head('sleep 5; make test'), 'make test')
        self.assertTrue(is_verification('sleep 2m && make test', patterns))
        self.assertEqual(shell_head('until grep -q ok a.log; do sleep 30; done; tail a.log', 1), 'tail')
        self.assertEqual(command_example('until grep -q ok a.log; do sleep 30; done'), '')
        self.assertEqual(shell_head('export A=1 B="x y"; make test'), 'make test')
        self.store.insert_events([dict(repo=str(self.repo), session_id=f's{n % 3}', ts=self.now - n, event='tool_post', source='hook',
                                       tool_name='Bash', tool_input=json.dumps({'command': 'sleep 540'})) for n in range(9)])
        self.assertEqual(extract_signals(self.events(), self.cfg)[0], [])


if __name__ == '__main__':
    import unittest
    unittest.main()
