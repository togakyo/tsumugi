from helpers import TsumugiTestCase
from tsumugi import paths
from tsumugi.cli import main
from tsumugi.config import load_config
from tsumugi.pipeline import save_proposals
from tsumugi.proposals import Proposal
from tsumugi.service import ReadService


class ConfigV03(TsumugiTestCase):
    def config(self, text):
        (paths.repo_work_dir(self.repo)/'config.toml').write_text(text)

    def test_config_rejects_malformed_toml(self):
        self.config('[engine\nkind="auto"')
        with self.assertRaisesRegex(ValueError,'読めません'):
            load_config(self.repo)

    def test_config_rejects_bad_types_and_values(self):
        for text in ['engine="auto"','[analysis]\nlookback_days="30"','[analysis]\nlookback_days=0','[analysis]\nsimilarity=1.1','[engine]\nallow_external="true"','[outputs]\nmode="invalid"','[outputs]\nhook_style="cursor"','[redact]\nextra_patterns=["["]','[daemon]\ncycle_hours=0','[collect]\nstore_tool_results="all"']:
            with self.subTest(text=text):
                self.config(text)
                with self.assertRaises(ValueError):
                    load_config(self.repo)

    def test_config_check_cli(self):
        self.assertEqual(main(['config-check','--repo',str(self.repo)]),0)
        self.config('[engine]\ntimeout_sec=-1')
        self.assertEqual(main(['config-check','--repo',str(self.repo)]),1)

    def test_bad_global_config_fails_closed(self):
        paths.config_dir().mkdir(parents=True)
        (paths.config_dir()/'config.toml').write_text('[engine]\nallow_external=1')
        with self.assertRaisesRegex(ValueError,'engine.allow_external'):
            load_config(self.repo)

    def test_revoke_preserves_files_and_prevents_new_write(self):
        p=Proposal('instruction','logging','logging','- LOG_INFO')
        save_proposals(self.repo,[p],'heuristic')
        def cli(*args): return main([*args,'--repo',str(self.repo)])
        rev=ReadService(self.repo).show(p.id)['revision']
        self.assertEqual(cli('accept',p.id,'--revision',rev),0)
        self.assertEqual(cli('apply','--id',p.id,'--mode','write'),0)
        target=self.repo/'.github/instructions/logging.instructions.md'
        original=target.read_bytes()
        self.assertEqual(cli('revoke',p.id,'--revision',rev),0)
        self.assertEqual(ReadService(self.repo).show(p.id)['review_status'],'pending')
        self.assertEqual(cli('apply','--id',p.id,'--mode','write'),1)
        self.assertEqual(target.read_bytes(),original)
        self.assertEqual(cli('reject',p.id),0)
        self.assertEqual(cli('revoke',p.id),1)
        self.assertEqual(ReadService(self.repo).show(p.id)['review_status'],'rejected')
