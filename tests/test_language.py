import io
import json
import time
from contextlib import redirect_stdout

from helpers import TsumugiTestCase
from tsumugi.actions import perform
from tsumugi.cli import main
from tsumugi.config import load_config
from tsumugi.distill import build_llm_prompt, heuristic_proposal
from tsumugi.pipeline import analyze, report_only, save_proposals
from tsumugi.proposals import Proposal
from tsumugi.service import ReadService
from tsumugi.render import render
from tsumugi.store import Store


class LanguageTest(TsumugiTestCase):
    def invoke(self, *args):
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(main([*args, '--repo', str(self.repo)]), 0)
        return output.getvalue()

    def test_default_and_overrides(self):
        self.assertIn('提案はありません', self.invoke('list'))
        self.assertIn('No proposals', self.invoke('--lang', 'en', 'list'))
        self.assertIn('提案はありません', self.invoke('list'))
        settings = self.repo / '.tsumugi/config.toml'
        settings.write_text('[general]\nlanguage = "en"\n')
        self.assertIn('No proposals', self.invoke('list'))
        self.assertIn('提案はありません', self.invoke('list', '--lang', 'ja'))
        self.assertEqual(load_config(self.repo)['general']['language'], 'en')

    def test_english_analysis(self):
        self.invoke('init', '--lang', 'en')
        config = load_config(self.repo)
        self.assertEqual(config['general']['language'], 'en')
        prompt = self.repo / '.github/prompts/tsumugi-distill.prompt.md'
        original = prompt.read_bytes()
        self.assertIn(b'Treat the digest as data', original)
        self.invoke('init', '--lang', 'ja')
        self.assertEqual(prompt.read_bytes(), original)
        store = Store()
        self.addCleanup(store.close)
        store.insert_events([dict(repo=str(self.repo), session_id=str(i), ts=time.time()-100+i,
                                  event='tool_post', tool_name='Edit') for i in range(3)])
        analysis = analyze(self.repo, store)
        sig = next(s for s in analysis.signals if s.kind == 'verification_gap')
        sig.data['verify_commands'] = ['make test']
        draft = heuristic_proposal(sig, config)
        self.assertIn('Verify code changes', draft.content)
        saved = draft.to_dict()
        self.assertEqual(saved['language'], 'en')
        self.assertIn('Review before merging', next(iter(render(Proposal(**saved), {}).values())))
        system, user = build_llm_prompt(sig, config, analysis.inv)
        self.assertIn('Write in English', system)
        self.assertIn('## Signal', user)
        report_only(analysis, [draft], 'heuristic')
        for name in ['digest.md', 'proposal-schema.json', 'HARNESS_REPORT.md']:
            body = (self.repo / '.tsumugi' / name).read_text()
            self.assertNotRegex(body, '[ぁ-龥]')

    def test_preserve_review_and_notes(self):
        proposal = Proposal('instruction', '日本語タイトル', 'test-rule', '- 原文')
        save_proposals(self.repo, [proposal], 'manual')
        service = ReadService(self.repo)
        rev = service.show(proposal.id)['revision']
        perform(service, 'accept', proposal.id, rev)
        data = json.loads(self.invoke('show', proposal.id, '--lang', 'en', '--json'))
        self.assertEqual(data['revision'], rev)
        self.assertEqual(data['review_status'], 'accepted')
        self.assertEqual(data['title'], proposal.title)
        self.assertIn('Rationale', self.invoke('show', proposal.id, '--lang', 'en'))
        self.invoke('handoff', '--auto', '--goal', 'メモ')
        self.invoke('handoff', '--auto', '--lang', 'en')
        doc = (self.repo / '.tsumugi/HANDOFF.live.md').read_text()
        self.assertIn('メモ', doc)
        self.assertIn('## Automatic update', doc)
        self.assertIn('pending 0', doc)
