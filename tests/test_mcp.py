import io
import json
import os
import subprocess
import sys
import time
from contextlib import redirect_stdout
from pathlib import Path

from helpers import TsumugiTestCase
from tsumugi import mcp, paths
from tsumugi.actions import perform
from tsumugi.cli import main
from tsumugi.handoff import live
from tsumugi.pipeline import save_proposals
from tsumugi.proposals import Proposal
from tsumugi.service import ReadService
from tsumugi.store import Store

SECRET_PROMPT = 'PRIVATE_PROMPT 秘密の相談'
SRC = Path(__file__).resolve().parents[1] / 'src'


def request(mid, method, params=None, version=None):
    message = dict(jsonrpc='2.0', id=mid, method=method, params=dict(params or {}))
    if version:
        message['params']['_meta'] = {mcp.VERSION_KEY: version}
    return message


class McpTest(TsumugiTestCase):
    def setUp(self):
        super().setUp()
        self.register()
        self.store = Store()
        self.addCleanup(self.store.close)
        now = time.time() - 3600
        self.store.insert_events([
            dict(repo=str(self.repo), session_id='s1', ts=now, event='prompt', source='claude-code-log', text=SECRET_PROMPT),
            dict(repo=str(self.repo), session_id='s1', ts=now + 1, event='tool_post', source='claude-code-log', tool_name='Edit',
                 tool_input=json.dumps({'file_path': str(self.repo / 'src/a.py')}), tool_result='ok'),
            dict(repo=str(self.repo), session_id='s1', ts=now + 2, event='tool_post', source='claude-code-log', tool_name='Bash',
                 tool_input=json.dumps({'command': 'make test'}), tool_result='ok')])
        (paths.repo_work_dir(self.repo) / 'signals.json').write_text(json.dumps({'signals': [
            dict(id='s-fail', kind='tool_failure', count=3, sessions=['s1'], title='make check failed: SECRET_ERROR',
                 data=dict(tool='Bash', command_head='make check', error_sample='SECRET_ERROR', recovered_with='make test')),
            dict(id='s-push', kind='permission_friction', count=4, sessions=['s1'], data=dict(key='git push', risky=True)),
            dict(id='s-said', kind='correction', count=3, sessions=['s1'], title=SECRET_PROMPT, data=dict(rule=SECRET_PROMPT))]}))
        self.approved = Proposal('instruction', 'Use make test', 'use-make-test', '- Run `make test` after editing.', evidence=['s-fail'])
        self.pending = Proposal('instruction', 'PENDING_TITLE', 'pending', '- PENDING_CONTENT', evidence=['s-said'])
        save_proposals(self.repo, [self.approved, self.pending], 'heuristic')
        service = ReadService(self.repo)
        perform(service, 'accept', self.approved.id, service.show(self.approved.id)['revision'])

    def call(self, name, start=None, **arguments):
        response = mcp.handle(request(9, 'tools/call', dict(name=name, arguments=arguments)), start or self.repo)
        return response['result']

    def test_both_protocol_eras_and_errors(self):
        found = mcp.handle(request(1, 'server/discover', version='2026-07-28'), self.repo)['result']
        self.assertEqual((found['resultType'], found['supportedVersions'][0], found['capabilities']), ('complete', '2026-07-28', {'tools': {}}))
        self.assertEqual(found['_meta']['io.modelcontextprotocol/serverInfo']['name'], 'tsumugi')
        old = mcp.handle(request(2, 'initialize', dict(protocolVersion='2025-06-18')), self.repo)['result']
        self.assertEqual((old['protocolVersion'], old['serverInfo']['name']), ('2025-06-18', 'tsumugi'))
        self.assertEqual(mcp.handle(request(2, 'initialize', dict(protocolVersion='2099-01-01')), self.repo)['result']['protocolVersion'], '2025-11-25')
        self.assertIsNone(mcp.handle(dict(jsonrpc='2.0', method='notifications/initialized'), self.repo))
        wrong = mcp.handle(request(3, 'tools/list', version='1900-01-01'), self.repo)['error']
        self.assertEqual((wrong['code'], wrong['data']['requested']), (-32022, '1900-01-01'))
        tools = mcp.handle(request(4, 'tools/list'), self.repo)['result']['tools']
        self.assertEqual([t['name'] for t in tools], ['get_project_context', 'get_handoff', 'get_verification_status',
                                                     'get_common_mistakes', 'get_approved_rules', 'check_task_conflicts'])
        self.assertTrue(all(t['annotations']['readOnlyHint'] and not t['annotations']['destructiveHint'] for t in tools))
        self.assertEqual(mcp.handle(request(5, 'resources/list'), self.repo)['error']['code'], -32601)
        self.assertEqual(mcp.handle(request(6, 'tools/call', dict(name='delete_everything')), self.repo)['error']['code'], -32602)
        self.assertEqual(mcp.handle(['batch'], self.repo)['error']['code'], -32600)

    def test_only_aggregates_and_approved_guidance(self):
        results = {name: self.call(name, task='Remove PRIVATE_PROMPT') if name == 'check_task_conflicts'
                   else self.call(name) for name in mcp.TOOLS}
        for name, result in results.items():
            self.assertFalse(result['isError'], name)
            self.assertEqual(json.loads(result['content'][0]['text']), result['structuredContent'])
            text = result['content'][0]['text']
            for private in ('PRIVATE_PROMPT', '秘密', 'SECRET_ERROR', 'PENDING', '"s1"'):
                self.assertNotIn(private, text, name)
        context = results['get_project_context']['structuredContent']
        self.assertEqual((context['project'], context['proposals']['accepted'], context['outputs_reach']), ('repo', 1, ['copilot']))
        mistakes = results['get_common_mistakes']['structuredContent']
        self.assertEqual(mistakes['failing_commands'], [dict(command='make check', failures=3, sessions=1, worked_instead='make test')])
        self.assertEqual(mistakes['approval_requests'], [dict(command='git push', requests=4, risky=True)])
        self.assertEqual(mistakes['repeated_corrections_or_requests'], 1)
        rules = results['get_approved_rules']['structuredContent']['rules']
        self.assertEqual([(r['id'], r['status'], r['content']) for r in rules], [(self.approved.id, 'approved', '- Run `make test` after editing.')])
        check = results['get_verification_status']['structuredContent']
        self.assertEqual((check['checks_that_passed'], check['last_check']['status']), ([dict(command='make test', runs=1)], 'passed'))
        work = results['get_handoff']['structuredContent']
        self.assertEqual((work['notes'], work['recent_work']['files']), (None, [dict(path='src/a.py', count=1)]))
        live(self.repo, enable=True, goal='Finish the parser')  # the user's own notes are meant for the next agent
        self.assertIn('Finish the parser', self.call('get_handoff')['structuredContent']['notes'])

    def test_task_conflicts(self):
        p = Proposal('instruction', 'Rule', 'factory', 'Always call oldFactory()')
        save_proposals(self.repo, [p, self.pending], 'heuristic')
        task = 'Replace oldFactory with newFactory. SECRET'
        self.assertFalse(self.call('check_task_conflicts', task=task)['structuredContent']['conflicts'])
        service = ReadService(self.repo)
        perform(service, 'accept', p.id, service.show(p.id)['revision'])
        result = self.call('check_task_conflicts', task=task)
        self.assertEqual(result['structuredContent']['conflicts'], [dict(id=p.id, line=1, change='retire')])
        self.assertNotIn('SECRET', str(result))
        self.assertNotIn('oldFactory', str(result))
        self.assertTrue(self.call('check_task_conflicts')['isError'])
        self.assertTrue(self.call('check_task_conflicts', task='a'*4097)['isError'])

    def test_projects_are_chosen_by_name_or_start_folder_only(self):
        other = self.make_repo(self.tmp / 'other')
        self.register(other)
        inside = self.repo / 'src' / 'deep'
        inside.mkdir(parents=True)
        self.assertEqual(self.call('get_project_context', start=inside)['structuredContent']['project'], 'repo')
        self.assertEqual(self.call('get_project_context', start=self.tmp, project='other')['structuredContent']['project'], 'other')
        outside = self.call('get_project_context', start=self.tmp)
        self.assertTrue(outside['isError'])
        self.assertIn('Pass project, one of: other, repo', outside['content'][0]['text'])
        for bad in ('../repo', str(self.repo), 'missing'):
            self.assertTrue(self.call('get_project_context', start=self.tmp, project=bad)['isError'], bad)
        self.assertTrue(self.call('get_project_context', path='/etc')['isError'])

    def test_stdio_server_and_client_settings(self):
        lines = [json.dumps(request(1, 'initialize', dict(protocolVersion='2025-11-25'))),
                 json.dumps(dict(jsonrpc='2.0', method='notifications/initialized')), '',
                 json.dumps(request(2, 'tools/call', dict(name='get_project_context', arguments={}))), '{broken']
        env = dict(os.environ, PYTHONPATH=str(SRC))
        proc = subprocess.run([sys.executable, '-m', 'tsumugi', 'mcp'], input='\n'.join(lines) + '\n', text=True,
                              capture_output=True, cwd=self.repo, env=env, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = [json.loads(line) for line in proc.stdout.splitlines()]  # nothing but JSON-RPC on stdout
        self.assertEqual([m['id'] for m in out], [1, 2, None])
        self.assertEqual(out[1]['result']['structuredContent']['project'], 'repo')
        self.assertEqual(out[2]['error']['code'], -32700)
        with redirect_stdout(io.StringIO()) as shown:
            self.assertEqual(main(['mcp', '--show-config', '--lang', 'en']), 0)
        text = shown.getvalue()
        self.assertIn('claude mcp add tsumugi --scope user', text)  # the name before --env, which is variadic
        self.assertIn('[mcp_servers.tsumugi]', text)
        self.assertIn('"type": "local"', text)
        self.assertIn('-m tsumugi mcp', text)
