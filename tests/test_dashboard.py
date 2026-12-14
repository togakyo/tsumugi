import http.client
import json
import threading
from unittest.mock import patch

from helpers import TsumugiTestCase
from tsumugi.dashboard import create_server
from tsumugi.pipeline import save_proposals
from tsumugi.proposals import Proposal
from tsumugi.service import ReadService
from tsumugi.store import Store
from tsumugi.cli import main


class DashboardTest(TsumugiTestCase):
    def setUp(self):
        super().setUp()
        self.register()
        self.p = Proposal('instruction', 'logging <img src=x onerror=alert(1)>', 'logging', '- LOG_INFO')
        self.q = Proposal('hook', 'format', 'format', hook={'event':'Stop','command':'make fmt'})
        save_proposals(self.repo, [self.p,self.q], 'heuristic')
        self.server, self.token = create_server(self.repo)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.stop()
        super().tearDown()

    def stop(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)

    def request(self, path, *, auth=True, method='GET', headers=None, body=None):
        h = {'Authorization':'Bearer '+self.token} if auth else {}
        h.update(headers or {})
        conn = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=4)
        try:
            conn.request(method, path, headers=h, body=body)
            r = conn.getresponse()
            return r.status, dict(r.getheaders()), r.read()
        finally:
            conn.close()

    def data(self, path):
        status, _, body = self.request(path)
        self.assertEqual(status,200,body)
        return json.loads(body)

    def test_assets_and_headers(self):
        status, h, body = self.request('/',auth=False)
        self.assertEqual(status,200)
        self.assertIn(b'tsumugi',body)
        self.assertEqual(h['Cache-Control'],'no-store')
        self.assertIn("frame-ancestors 'none'",h['Content-Security-Policy'])
        self.assertIn(b'<html lang="ja">', body)
        self.assertIn(b'id="language"', body)
        for path in ['/app.js','/language.js','/style.css']:
            self.assertEqual(self.request(path,auth=False)[0],200)
        self.assertEqual(self.server.server_address[0],'127.0.0.1')

    def test_english_display_from_repository(self):
        self.stop()
        (self.repo / '.tsumugi/config.toml').write_text('[general]\nlanguage = "en"\n')
        self.server, self.token = create_server(self.repo)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.assertIn(b'<html lang="en">', self.request('/', auth=False)[2])
        self.assertEqual(self.request('/api/dashboard', auth=False)[0], 401)

    def test_registered_subproject_has_its_own_dashboard(self):
        sub = self.repo / "comp"
        sub.mkdir()
        with self.assertRaisesRegex(ValueError, "registered"):
            create_server(sub)
        self.register(sub)
        self.stop()
        self.server, self.token = create_server(sub)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.assertEqual(self.request('/api/dashboard', auth=False)[0], 401)
        data = self.data('/api/dashboard')
        self.assertEqual(data['overview']['repo'], str(sub))
        self.assertTrue(data['overview']['registered'])
        self.assertEqual(data['overview']['hook_events'], 0)
        self.assertEqual(data['proposals'], [])

    def test_api_authentication(self):
        for route in ['/api/projects','/api/dashboard','/api/overview','/api/proposals','/api/history','/api/proposal?id='+self.p.id]:
            self.assertEqual(self.request(route,auth=False)[0],401)
            self.assertEqual(self.request(route,headers={'Authorization':'Bearer wrong'})[0],401)

    def test_actions_require_opt_in_origin_token_csrf_and_confirmation(self):
        self.assertEqual(self.request('/api/action',method='POST')[0],405)
        self.stop()
        self.server, self.token = create_server(self.repo,allow_write=True)
        self.thread = threading.Thread(target=self.server.serve_forever,daemon=True)
        self.thread.start()
        headers = {'Origin':f'http://127.0.0.1:{self.server.server_port}', 'Content-Type':'application/json',
                   'X-CSRF-Token':self.data('/api/projects')['csrf']}
        revision = self.data('/api/proposal?id='+self.p.id)['revision']
        def post(overrides=None,auth=True,**kwargs):
            body = dict(project='',action='accept',id=self.p.id,revision=revision,confirm=True)
            return self.request('/api/action',method='POST',auth=auth,headers={**headers,**(overrides or {})},
                                body=json.dumps({**body,**kwargs}))[0]
        self.assertEqual(post(auth=False),403)
        self.assertEqual(post({'Origin':'https://example.invalid'}),403)
        self.assertEqual(post({'X-CSRF-Token':'bad'}),403)
        self.assertEqual(post(confirm=False),409)
        self.assertEqual(post(project='/tmp'),409)
        self.assertEqual(post(action='apply'),409)
        from tsumugi.handoff import live
        location = live(self.repo, enable=True, goal='retain this')
        self.assertEqual(post(),200)
        self.assertIn('未承認 1 件', location.read_text())
        self.assertEqual(post(action='apply'),200)
        self.assertIn('適用済み 1 件', location.read_text())
        self.assertEqual(post(action='apply'),409)
        self.assertEqual(self.data('/api/effects')['before']['calls'],0)
        op = self.data('/api/history')['deployments'][0]['id']
        self.assertEqual(post(action='undo',id=op,revision=''),200)
        self.assertIn('適用済み 0 件', location.read_text())
        self.assertIn('retain this', location.read_text())

    def test_project_switching_is_opt_in_and_scoped(self):
        from tsumugi import paths
        other = self.make_repo(self.tmp / 'second')
        self.register(other)
        self.assertEqual(self.data('/api/projects'), {'single': True})
        self.assertEqual(self.request('/api/dashboard?project=other')[0], 404)
        self.stop()
        self.server, self.token = create_server(None, all_projects=True)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.assertEqual(self.request('/api/projects', auth=False)[0], 401)
        projects = self.data('/api/projects')['projects']
        keys = {p['repo']: p['key'] for p in projects}
        self.assertEqual(set(keys), {str(self.repo), str(other)})
        first, second = keys[str(self.repo)], keys[str(other)]
        self.assertEqual(self.data('/api/dashboard?project=' + first)['overview']['proposal_count'], 2)
        self.assertEqual(self.data('/api/proposals?project=' + second), [])
        self.assertEqual(self.request('/api/proposal?id='+self.p.id+'&project='+second)[0], 404)
        for query in ('', '?project=../../', '?project=' + str(other), '?project='+first+'&project='+second):
            self.assertEqual(self.request('/api/dashboard' + query)[0], 404)
        paths.unregister_repo(other)
        self.assertNotEqual(self.request('/api/dashboard?project='+second)[0], 200)

    def test_cross_origin_and_host_rejected(self):
        for headers in [{'Host':'evil.invalid'}, {'Origin':'https://evil.invalid'}, {'Sec-Fetch-Site':'cross-site'}]:
            self.assertEqual(self.request('/api/proposals',headers=headers)[0],403)

    def test_no_mutating_routes_or_arbitrary_file_access(self):
        for method in ['POST','PUT','PATCH','DELETE']:
            self.assertEqual(self.request('/api/proposal?id='+self.p.id,method=method)[0],405)
        for route in ['/../../README.md','/api/proposal?id=../../README.md','/api/history?repo=/tmp']:
            self.assertEqual(self.request(route)[0],404)

    def test_overview_list_detail_and_history(self):
        self.assertEqual(self.data('/api/overview')['proposal_count'],2)
        combined=self.data('/api/dashboard')
        self.assertEqual(combined['overview']['proposal_count'],len(combined['proposals']))
        rows=self.data('/api/proposals')
        self.assertEqual(rows,ReadService(self.repo).list())
        data=self.data('/api/proposal?id='+self.p.id)
        self.assertEqual(data['id'],self.p.id)
        self.assertIn('LOG_INFO',next(iter(data['diffs'].values())))
        self.assertTrue(self.data('/api/proposal?id='+self.q.id)['policy_issue'])
        self.assertEqual(self.data('/api/history')['deployments'],[])
        self.assertFalse((self.repo/'.github').exists())
        self.assertEqual(Store().proposals(str(self.repo)),[])

    def test_cli_approval_visible_and_revision_change(self):
        revision=self.data('/api/proposal?id='+self.p.id)['revision']
        self.assertEqual(main(['accept',self.p.id,'--revision',revision,'--repo',str(self.repo)]),0)
        self.assertEqual(self.data('/api/proposal?id='+self.p.id)['review_status'],'accepted')
        self.p.content='changed';save_proposals(self.repo,[self.p],'heuristic')
        self.assertEqual(self.data('/api/proposal?id='+self.p.id)['review_status'],'pending')

    def test_conflict_preview_and_interrupted_journal(self):
        target=self.repo/'.github/instructions/logging.instructions.md'
        target.parent.mkdir(parents=True);target.write_text('human')
        data=self.data('/api/proposal?id='+self.p.id)
        self.assertIn('.github/instructions/logging.instructions.md',data['conflicts'])
        store=Store()
        with store.conn:
            store.conn.execute('INSERT INTO deployments VALUES (?,?,?,?,?)',('test',str(self.repo),1,'writing','{}'))
        store.close()
        self.assertEqual(self.data('/api/overview')['incomplete'][0]['id'],'test')

    def test_missing_proposals_is_empty_and_malformed_is_error(self):
        file=self.repo/'.tsumugi/proposals.json';file.unlink()
        self.assertEqual(self.data('/api/proposals'),[])
        file.write_text('invalid')
        self.assertEqual(self.request('/api/proposals')[0],409)
