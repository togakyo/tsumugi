"""Did a build or test run after the edit, what is known about its result, and which file was edited?"""
import copy
import json
import unittest

from tsumugi.capture import sanitize
from tsumugi.config import DEFAULTS
from tsumugi.redact import Redactor
from tsumugi.service import _priority
from tsumugi.signals import build_sessions, checks, extract_signals, passed_checks
from tsumugi.store import dedupe_key
from tsumugi.textutil import find_check, paths_from_tool_input, shell_steps

PATTERNS = DEFAULTS['analysis']['verify_patterns']
DAY = 86400


def tool(session, ts, name, tool_input, result='ok', event='tool_post'):
    return dict(session_id=session, ts=ts, repo='/w/p', event=event, tool_name=name,
                tool_input=tool_input if isinstance(tool_input, str) else json.dumps(tool_input), tool_result=result)


def bash(session, ts, command, **kw):
    return tool(session, ts, 'Bash', {'command': command}, **kw)


def edit(session, ts, path='/w/p/a.py'):
    return tool(session, ts, 'Edit', {'file_path': path})


class CheckTest(unittest.TestCase):
    def test_steps(self):
        self.assertEqual(shell_steps('a "x; y" && b 2>&1 | c; d &'), [('a "x; y"', '&&'), ('b 2>&1', '|'), ('c', ';'), ('d', '&')])
        self.assertEqual(shell_steps("cat <<'EOF' > f\nmake test; x\nEOF\nls"), [("cat <<'EOF' > f", ';'), ('ls', '')])
        self.assertEqual(shell_steps('echo $(a; b) # make test\nc'), [('echo $(a; b)', ';'), ('c', '')])
        self.assertEqual(shell_steps('a &> f; b'), [('a &> f', ';'), ('b', '')])
        for broken in ('', '"', '$(', '<<EOF', "a 'b", '\\', '&&&', ';;'):
            shell_steps(broken)  # never raises

    def test_outcomes(self):
        for command, ok, expected in (
                ('make test', True, 'passed'), ('make test', False, 'failed'),
                ('cd /w/p && make test 2>&1 | tail -3', True, 'passed'),
                ('grep -r x . ; make local-check > a.log 2>&1', True, 'passed'),
                ('grep x a | wc -l; caffeinate -is make local-check > a.log; echo "exit=$?"', True, 'unknown'),
                ('set -e; make test; echo done', True, 'passed'), ('make test || true', True, 'unknown'),
                ('make lint && make test', True, 'passed'), ('make test &', True, 'unknown'),
                ('L=a.log && { echo a; make -s local-check; echo b; } > $L', True, 'unknown'),
                ('if [ -f a ]; then make test; fi', True, 'unknown'),
                ('ls; make test', False, 'failed'), ('make test; ls', False, 'unknown')):
            self.assertEqual((find_check(command, ok, PATTERNS) or [None] * 2)[1], expected, command)
        for command, ok in (('echo "make test"', True), ('ls && make test', False), ("cat <<EOF\nmake test\nEOF", True),
                            ('git commit -m "a; make test"', True), ('make -n test', True)):
            self.assertIsNone(find_check(command, ok, PATTERNS), command)
        self.assertEqual(find_check('make test', True, PATTERNS, background=True)[1], 'unknown')

    def test_a_check_after_other_commands_is_not_a_gap(self):
        def kinds(command):
            events = [e for n in range(3) for e in (edit(f's{n}', n * 10), bash(f's{n}', n * 10 + 1, command))]
            return [s.kind for s in extract_signals(events, DEFAULTS)[0] if s.kind == 'verification_gap']
        self.assertEqual(kinds('grep -r x .; make local-check > a.log; echo $?'), [])
        self.assertEqual(kinds('grep -r x .'), ['verification_gap'])

    def test_background_result_is_unknown(self):
        events = [tool('s', 1, 'Bash', {'command': 'make test', 'run_in_background': True}),
                  bash('s', 2, 'make test', result='{"backgroundTaskId": "b1"}')]
        self.assertEqual([c[2] for c in checks(build_sessions(events)['s'], PATTERNS)], ['unknown', 'unknown'])

    def test_folder_of_a_check(self):
        events = [bash('s', n, c) for n, c in enumerate(('cd /w/p && make test', 'cd /w/p/sub && ctest', 'cd build && ctest',
                                                         'cd /other && make check', 'cd .. && ninja', 'cd "$X" && pytest'))]
        self.assertEqual(set(passed_checks(build_sessions(events), PATTERNS)), {'make test', 'cd sub && ctest', 'cd build && ctest'})

    def gap(self, checks_at):
        events = [edit(f's{n}', 100 * DAY + n) for n in range(3)] + [bash('old', t, c) for t, c in checks_at]
        [found] = [s for s in extract_signals(events, DEFAULTS)[0] if s.kind == 'verification_gap']
        return found

    def test_recent_checks_come_first(self):
        old = [(80 * DAY + n, 'make kit-check') for n in range(5)]
        both = self.gap(old + [(99 * DAY, 'make unit-test')])
        self.assertEqual((both.data['verify_commands'], both.data.get('verify_stale')), (['make unit-test'], None))
        stale = self.gap(old)
        self.assertEqual((stale.data['verify_commands'], stale.data['verify_stale']), (['make kit-check'], True))
        row = dict(vetoed=False, policy_issue='', deploy_status='none', kind='instruction', targets=['a'], review_status='pending',
                   risk='low', matches=[], existing=False, confidence=.55, evaluation=None)
        for signal, level in ((both, '推奨'), (stale, '要検討')):
            self.assertEqual(_priority(row, {signal.id: signal.to_dict()}, [signal.id])['priority'], level)


class FileNameTest(unittest.TestCase):
    def clean(self, data, limit=1200):
        cfg = copy.deepcopy(DEFAULTS)
        cfg['collect']['max_tool_chars'] = limit
        raw = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, sort_keys=True)
        return raw, sanitize(dict(tool_input=raw), cfg, Redactor(cfg))['tool_input']

    def test_a_long_body_does_not_hide_the_file(self):
        path = '/w/p/src/a.py'
        for data in (dict(content='本文\n"x" ' * 900, file_path=path), dict(file_path=path, new_string='a\n' * 900, old_string='b' * 3000),
                     dict(edits=[dict(old_string='a' * 900, new_string='b' * 900)], file_path=path)):
            raw, saved = self.clean(data)
            self.assertLessEqual(len(saved), 1200)
            self.assertEqual(paths_from_tool_input(saved), [path])
            event = dict(session_id='s', event='tool_post', ts=1, tool_name='Write')
            self.assertEqual(dedupe_key(dict(event, tool_input=saved)), dedupe_key(dict(event, tool_input=raw)))

    def test_other_input_is_cut_as_before(self):
        self.assertEqual(self.clean('x' * 2000)[1], 'x' * 1200 + '…[+800 chars]')
        self.assertEqual(self.clean(dict(content='x' * 90), 40)[1], '{"content": "' + 'x' * 27 + '…[+65 chars]')
        self.assertEqual(self.clean(dict(command='ls'))[1], '{"command": "ls"}')

    def test_older_records_use_the_result(self):
        cut = '{"content": "' + 'x' * 1100 + '…[+80 chars]'
        events = [tool('s', 1, 'Write', cut, 'File created successfully at: /w/p/a.py'), tool('s', 2, 'Write', cut, '{"content": "x')]
        self.assertEqual([p for _, p in build_sessions(events)['s'].edits], ['a.py', ''])


if __name__ == '__main__':
    unittest.main()
