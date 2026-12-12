import json
import sqlite3
from pathlib import Path
from unittest.mock import patch

from helpers import TsumugiTestCase
from tsumugi.cli import main
from tsumugi.engines import EngineError, OpenAICompatEngine, make_engine
from tsumugi.pipeline import analyze, apply, save_proposals
from tsumugi.proposals import Proposal, from_dict
from tsumugi.redact import Redactor
from tsumugi.store import Store


class SafetyTest(TsumugiTestCase):
    def prepare(self):
        self.register()
        self.store = Store()
        self.analysis = analyze(self.repo, self.store)
        self.p = Proposal('instruction', 'logging', 'logging', '- use LOG_INFO')
        self.q = Proposal('skill', 'review', 'review', '- review')
        save_proposals(self.repo, [self.p, self.q], 'test')

    def test_repository_scope_and_review_preserved(self):
        self.prepare()
        p = self.p
        other = str(self.tmp / 'other')
        for repo in (str(self.repo), other):
            self.store.upsert_proposal(p.fingerprint(), p.id, repo, p.kind, p.title, 'proposed')
        self.store.set_status_by_id(p.id, 'accepted', str(self.repo))
        self.store.upsert_proposal(p.fingerprint(), p.id, str(self.repo), p.kind, p.title, 'staged')
        self.assertEqual(self.store.proposal_status(p.fingerprint(), str(self.repo)), 'accepted')
        self.assertEqual(self.store.proposal_status(p.fingerprint(), other), 'pending')
        self.assertEqual(self.store.proposals(str(self.repo))[0]['deploy_status'], 'staged')

    def test_migration_preserves_legacy_row(self):
        path = self.tmp / 'legacy.db'
        with sqlite3.connect(path) as conn:
            conn.execute('CREATE TABLE proposals(fingerprint TEXT PRIMARY KEY,id TEXT,repo TEXT,kind TEXT,title TEXT,status TEXT,created REAL,updated REAL)')
            conn.execute("INSERT INTO proposals VALUES('f','p','r','skill','t','rejected',1,2)")
        conn.close()
        store = Store(path)
        self.assertEqual(store.proposal_status('f', 'r'), 'rejected')
        store.upsert_proposal('f', 'p', 'other', 'skill', 't', 'proposed')
        self.assertEqual(store.proposal_status('f', 'other'), 'pending')
        store.close()
        self.assertEqual(Store(path).proposal_status('f', 'r'), 'rejected')

    def test_stale_rejected_proposal_and_individual_selection(self):
        self.prepare()
        self.assertEqual(main(['reject', self.p.id, '--repo', str(self.repo)]), 0)
        r = apply(self.analysis, self.store, [self.p, self.q], 'test', 'stage')
        self.assertIn(self.p.id, r['blocked'])
        self.assertEqual(r['proposals'], [self.q.id])
        self.assertFalse(any('logging' in f for f in r['files']))
        self.assertEqual(self.store.proposal_status(self.p.fingerprint(), str(self.repo)), 'rejected')
        with self.assertRaises(ValueError):
            apply(self.analysis, self.store, [self.q], 'test', 'stage', ids=['missing'])

    def test_staging_preserves_previous_draft(self):
        self.prepare()
        a = apply(self.analysis, self.store, [self.p, self.q], 'test', 'stage', ids=[self.p.id])
        self.assertEqual(a['proposals'], [self.p.id])
        old = Path(a['dir']) / a['files'][0]
        old.write_text('my edit')
        b = apply(self.analysis, self.store, [self.p], 'test', 'stage')
        self.assertNotEqual(a['dir'], b['dir'])
        self.assertEqual(old.read_text(), 'my edit')

    def test_modified_generated_file_not_overwritten(self):
        self.prepare()
        a = apply(self.analysis, self.store, [self.p], 'test', 'write', require_approval=False)
        target = self.repo / a['written'][0]
        target.write_text('tsumugi + human edit')
        b = apply(self.analysis, self.store, [self.p], 'test', 'write', require_approval=False)
        self.assertEqual(b['skipped'], a['written'])
        self.assertEqual(target.read_text(), 'tsumugi + human edit')

    def test_executable_proposals_stage_only(self):
        self.prepare()
        hook = Proposal('hook', 'fmt', 'fmt', hook={'event':'agentStop','command':'make fmt'})
        r = apply(self.analysis, self.store, [hook], 'test', 'write', require_approval=False)
        self.assertIn(hook.id, r['blocked'])
        self.assertFalse(r['written'])
        self.assertIn(hook.id, apply(self.analysis, self.store, [hook], 'test', 'stage')['blocked'])
        self.analysis.cfg['policy']['allowed_commands'] = ['make fmt']
        self.assertTrue(apply(self.analysis, self.store, [hook], 'test', 'stage')['files'])

    def test_claude_code_hook_draft_stays_in_stage_dir(self):
        self.prepare()
        hook = Proposal('hook', 'fmt', 'fmt', hook={'event': 'agentStop', 'command': 'make fmt'})
        self.analysis.cfg['policy']['allowed_commands'] = ['make fmt']
        self.analysis.cfg['outputs']['hook_style'] = 'claude-code'
        r = apply(self.analysis, self.store, [hook], 'test', 'stage')
        self.assertEqual(r['files'], ['.claude/hooks/tsumugi-fmt.hook.md'])
        self.assertTrue((Path(r['dir']) / r['files'][0]).is_file())
        self.assertFalse((self.repo / '.claude').exists(), '作業ツリーにも設定ファイルにも書かない')
        w = apply(self.analysis, self.store, [hook], 'test', 'write', require_approval=False)
        self.assertIn(hook.id, w['blocked'])
        self.assertFalse(w['written'])
        self.assertFalse((self.repo / '.claude').exists())

    def test_conflicting_paths_and_symlink(self):
        self.prepare()
        q = Proposal('instruction', 'different title', 'logging', '- other')
        with self.assertRaisesRegex(ValueError, 'collision'):
            apply(self.analysis, self.store, [self.p,q], 'test', 'write', require_approval=False)
        outside = self.tmp / 'outside'
        outside.mkdir()
        (self.repo / '.github').symlink_to(outside, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, 'symlink'):
            apply(self.analysis, self.store, [self.p], 'test', 'write', require_approval=False)
        self.assertEqual(list(outside.iterdir()), [])

    def test_pr_default_local_and_existing_base_preserved(self):
        self.prepare()
        a = apply(self.analysis, self.store, [self.p], 'test', 'pr', require_approval=False)
        self.assertEqual(a['pushed'], 'no')
        self.assertNotIn('docs/harness/HARNESS_REPORT.md', self.git(self.repo, 'ls-tree','-r','--name-only',a['branch']))
        target = self.repo / a['files'][0]
        target.parent.mkdir(parents=True)
        target.write_text('existing')
        self.git(self.repo,'add','.')
        self.git(self.repo,'-c','user.name=t','-c','user.email=t@example.invalid','commit','-qm','existing')
        with self.assertRaisesRegex(RuntimeError, 'existing output'):
            apply(self.analysis, self.store, [self.p], 'test', 'pr', require_approval=False)
        self.assertEqual(target.read_text(), 'existing')

    def test_report_does_not_stage_or_record_run(self):
        self.prepare()
        self.assertEqual(main(['report','--repo',str(self.repo)]),0)
        self.assertFalse((self.repo/'.tsumugi/out').exists())
        self.assertIsNone(self.store.last_run(str(self.repo)))

    def test_external_engine_default_deny(self):
        cfg = {'model':'m','base_url':'https://example.invalid/v1'}
        with patch('tsumugi.engines.OpenAICompatEngine.ping') as ping:
            self.assertEqual(make_engine(cfg), (None,'heuristic'))
            ping.assert_not_called()
        with self.assertRaises(EngineError):
            OpenAICompatEngine(cfg)
        with self.assertRaises(EngineError):
            make_engine(cfg, 'copilot-cli')
        self.assertEqual(OpenAICompatEngine(dict(cfg,allow_external=True)).base_url,cfg['base_url'])

    def test_mask_executable_fields(self):
        token = 'sk-' + 'x'*30
        p = from_dict({'kind':'hook','title':'fmt','hook':{'command':'echo '+token}}, redactor=Redactor())
        self.assertNotIn(token,p.hook['command'])
        p = from_dict({'kind':'workflow','title':'ci','workflow':{'task':'echo '+token,'bash_allow':['echo '+token]}}, redactor=Redactor())
        self.assertNotIn(token,json.dumps(p.workflow))

    def test_cli_requires_selection_for_write(self):
        self.prepare()
        self.assertEqual(main(['apply','--mode','write','--repo',str(self.repo)]),1)
        self.assertEqual(main(['apply','--mode','write','--id',self.p.id,'--repo',str(self.repo)]),1)
        self.assertEqual(main(['accept',self.p.id,'--repo',str(self.repo)]),0)
        self.assertEqual(main(['apply','--mode','write','--id',self.p.id,'--repo',str(self.repo)]),0)
        self.assertEqual(main(['list','--json','--repo',str(self.repo)]),0)
        self.assertEqual(main(['show',self.p.id,'--repo',str(self.repo)]),0)
