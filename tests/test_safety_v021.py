import json
import time
from unittest.mock import patch

from helpers import TsumugiTestCase
from tsumugi import hooks, paths
from tsumugi.cli import main
from tsumugi.config import load_config
from tsumugi.lifecycle import history, state_for, sync, undo
from tsumugi.pipeline import analyze, apply, save_proposals, load_proposals
from tsumugi.proposals import Proposal
from tsumugi.store import Store


class SafetyV021(TsumugiTestCase):
    def setUp(self):
        super().setUp()
        self.register()
        self.store = Store()
        self.p = Proposal('instruction','logging','logging','- use LOG_INFO')
        self.q = Proposal('skill','review','review','- review')
        self.save(self.p, self.q)

    def save(self, *proposals):
        save_proposals(self.repo, list(proposals), 'heuristic')

    def cli(self, *args):
        return main([*args, '--repo', str(self.repo)])

    def test_changed_revision_requires_reapproval(self):
        self.assertEqual(self.cli('accept',self.p.id),0)
        self.p.content = '- use another logger'
        self.save(self.p)
        self.assertEqual(self.cli('apply','--mode','write','--id',self.p.id),1)
        self.assertFalse((self.repo/'.github').exists())
        self.assertEqual(self.cli('accept',self.p.id),0)
        self.assertEqual(self.cli('apply','--mode','write','--id',self.p.id),0)
        self.assertIn('another logger',(self.repo/'.github/instructions/logging.instructions.md').read_text())

    def test_render_config_change_invalidates_review(self):
        self.cli('accept',self.p.id)
        (self.repo/'.tsumugi/config.toml').write_text('[outputs]\ninstructions=false\n')
        self.assertEqual(self.cli('apply','--mode','write','--id',self.p.id),1)

    def test_legacy_unbound_approval_not_valid(self):
        self.store.upsert_proposal(self.p.fingerprint(),self.p.id,str(self.repo),self.p.kind,self.p.title,'proposed')
        self.store.set_status_by_id(self.p.id,'accepted',str(self.repo))
        self.assertEqual(self.cli('apply','--mode','write','--id',self.p.id),1)

    def apply_local(self, *proposals):
        return apply(analyze(self.repo,self.store),self.store,list(proposals),'heuristic','write', require_approval=False)

    def test_undo_preserves_existing_identical_file(self):
        from tsumugi.render import render
        cfg = load_config(self.repo)
        rel, content = next(iter(render(self.p,cfg).items()))
        target = self.repo/rel
        target.parent.mkdir(parents=True)
        target.write_text(content)
        r = self.apply_local(self.p,self.q)
        self.assertEqual(len(r['created']),1)
        undo(self.store,self.repo,r['deployment_id'])
        self.assertTrue(target.exists())
        self.assertFalse((self.repo/r['created'][0]).exists())
        self.assertEqual(history(self.store,self.repo)['deployments'][0]['status'],'rolled_back')

    def test_undo_refuses_modified_batch(self):
        r = self.apply_local(self.p,self.q)
        (self.repo/r['created'][0]).write_text('human edit')
        with self.assertRaisesRegex(ValueError,'rollback conflict'):
            undo(self.store,self.repo,r['deployment_id'])
        self.assertTrue((self.repo/r['created'][1]).exists())

    def test_undo_refuses_git_tracked(self):
        r = self.apply_local(self.p)
        self.git(self.repo,'add',r['created'][0])
        with self.assertRaisesRegex(ValueError,'tracked file'):
            undo(self.store,self.repo,r['deployment_id'])
        self.assertTrue((self.repo/r['created'][0]).exists())

    def test_conflict_preflight_no_partial_write(self):
        target = self.repo/'.github/instructions/logging.instructions.md'
        target.parent.mkdir(parents=True)
        target.write_text('human')
        r = self.apply_local(self.q,self.p)
        self.assertFalse(r['written'])
        self.assertFalse((self.repo/'.github/skills/review/SKILL.md').exists())

    def test_retention_preview_and_reimport_cutoff(self):
        old = {'repo':str(self.repo),'ts':time.time()-100*86400,'session_id':'old','event':'prompt','text':'old'}
        new = dict(old,ts=time.time(),session_id='new')
        self.store.insert_events([old,new])
        cutoff = time.time()-90*86400
        self.assertEqual(self.store.prune_events(str(self.repo),cutoff),1)
        self.assertEqual(self.store.count_events(str(self.repo)),2)
        self.assertEqual(self.store.prune_events(str(self.repo),cutoff,execute=True),1)
        self.assertEqual(self.store.insert_events([old]),0)
        self.assertEqual(self.store.count_events(str(self.repo)),1)

    def test_repository_cannot_grant_external_or_commands(self):
        (self.repo/'.tsumugi/config.toml').write_text('[engine]\nkind="openai"\nbase_url="https://example.invalid/v1"\nallow_external=true\napi_key_env="SECRET"\ncopilot_binary="evil"\n[policy]\nallowed_commands=["make test"]\n')
        c = load_config(self.repo)
        self.assertFalse(c['engine']['allow_external'])
        self.assertEqual(c['engine']['api_key_env'],'')
        self.assertEqual(c['engine']['copilot_binary'],'copilot')
        self.assertEqual(c['policy']['allowed_commands'],[])

    def test_global_external_endpoint_cannot_be_redirected(self):
        paths.config_dir().mkdir(parents=True)
        (paths.config_dir()/'config.toml').write_text('[engine]\nkind="openai"\nbase_url="https://example.invalid/v1"\nallow_external=true\napi_key_env="TOKEN"\n')
        self.assertTrue(load_config(self.repo)['engine']['allow_external'])
        (self.repo/'.tsumugi/config.toml').write_text('[engine]\nbase_url="http://localhost:9999/v1"\n')
        c = load_config(self.repo)['engine']
        self.assertFalse(c['allow_external'])
        self.assertEqual(c['api_key_env'],'')

    def test_hook_shell_syntax_never_allowed(self):
        p = Proposal('hook','fmt','fmt',hook={'event':'agentStop','command':'make fmt; echo bad'})
        a = analyze(self.repo,self.store)
        a.cfg['policy']['allowed_commands'] = [p.hook['command']]
        r = apply(a,self.store,[p],'heuristic','stage')
        self.assertIn(p.id,r['blocked'])
        self.assertFalse(r['files'])

    def test_hook_install_uninstall_protect_edit(self):
        hooks.install_workspace(self.repo)
        target = self.repo/'.github/hooks/tsumugi-capture.json'
        target.write_text('human edit')
        with self.assertRaises(ValueError):
            hooks.install_workspace(self.repo)
        with self.assertRaises(ValueError):
            hooks.uninstall(self.repo,'workspace')
        self.assertEqual(target.read_text(),'human edit')

    def test_approval_batch_is_all_or_nothing(self):
        self.cli('accept',self.p.id)
        self.assertEqual(self.cli('apply','--mode','write','--all'),1)
        self.assertFalse((self.repo/'.github').exists())

    def test_stale_revision_review_is_refused(self):
        cfg = load_config(self.repo)
        ps, errors, _ = load_proposals(self.repo,cfg)
        self.assertFalse(errors)
        revision = state_for(self.store,self.repo,ps[0],cfg)['revision']
        self.p.content = '- changed'
        self.save(self.p)
        self.assertEqual(self.cli('accept',self.p.id,'--revision',revision),1)

    def test_rollback_other_repo_refused(self):
        r = self.apply_local(self.p)
        other = self.make_repo(self.tmp/'other')
        with self.assertRaises(ValueError):
            undo(self.store,other,r['deployment_id'])
        self.assertTrue((self.repo/r['created'][0]).exists())
