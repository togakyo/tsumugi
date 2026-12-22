import io
import json
from contextlib import redirect_stdout
from pathlib import Path

from helpers import TsumugiTestCase
from tsumugi import blocks
from tsumugi.actions import perform
from tsumugi.cli import main
from tsumugi.config import load_config
from tsumugi.examples import intact
from tsumugi.lifecycle import history, undo
from tsumugi.pipeline import analyze, apply, save_proposals
from tsumugi.proposals import Proposal
from tsumugi.render import render, target_paths
from tsumugi.service import ReadService
from tsumugi.store import Store

AGENTS = '# Agents\n\n- Keep commits small.\n'


class OutputTargetsTest(TsumugiTestCase):
    def setUp(self):
        super().setUp()
        self.repo = self.make_repo(self.tmp / 'project', {'AGENTS.md': AGENTS, 'README.md': '# p\n'})
        self.register(self.repo)
        self.store = Store()
        self.addCleanup(self.store.close)
        self.rule = Proposal('instruction', 'Use LOG_INFO', 'log-info', '- Use LOG_INFO instead of printf.', apply_to='src/**/*.cpp')
        self.always = Proposal('instruction', 'No push', 'no-push', '- Never run `git push`.')
        self.skill = Proposal('skill', 'Build', 'build', '1. Run the build.')
        save_proposals(self.repo, [self.rule, self.always, self.skill], 'heuristic')
        self.service = ReadService(self.repo)

    def agents(self, *names):
        work = self.repo / '.tsumugi'
        work.mkdir(exist_ok=True)
        (work / 'config.toml').write_text('[outputs]\nagents = [%s]\n' % ', '.join(f'"{n}"' for n in names))
        return load_config(self.repo)

    def paths(self, cfg):
        return {p.title: target_paths(p, cfg) for p in (self.rule, self.always, self.skill)}

    def approve_and_write(self, p):
        rev = self.service.show(p.id)['revision']
        perform(self.service, 'accept', p.id, rev)
        return perform(self.service, 'apply', p.id, rev)['deployment']

    def test_targets_follow_the_chosen_agents(self):
        cfg = load_config(self.repo)
        self.assertEqual(cfg['outputs']['agents'], ['copilot'])  # unchanged unless chosen
        self.assertEqual(self.paths(cfg), {'Use LOG_INFO': ['.github/instructions/log-info.instructions.md'],
                                           'No push': ['.github/instructions/no-push.instructions.md'],
                                           'Build': ['.github/skills/build/SKILL.md']})
        self.assertEqual(self.paths(self.agents('claude', 'codex')),
                         {'Use LOG_INFO': ['.claude/rules/log-info.md', 'AGENTS.md'], 'No push': ['.claude/rules/no-push.md', 'AGENTS.md'],
                          'Build': ['.claude/skills/build/SKILL.md', '.agents/skills/build/SKILL.md']})
        # Copilot reads AGENTS.md and .claude/skills too: no second copy just for it.
        self.assertEqual(self.paths(self.agents('copilot', 'codex'))['No push'], ['AGENTS.md'])
        self.assertEqual(self.paths(self.agents('copilot', 'claude')),
                         {'Use LOG_INFO': ['.github/instructions/log-info.instructions.md', '.claude/rules/log-info.md'],
                          'No push': ['.github/instructions/no-push.instructions.md', '.claude/rules/no-push.md'],
                          'Build': ['.claude/skills/build/SKILL.md']})
        for bad in ('[]', '["gemini"]', '["claude", "claude"]'):
            (self.repo / '.tsumugi' / 'config.toml').write_text(f'[outputs]\nagents = {bad}\n')
            with self.assertRaisesRegex(ValueError, 'outputs.agents'):
                load_config(self.repo)

    def test_rendered_files_for_claude_code_and_codex(self):
        files = render(self.rule, self.agents('claude', 'codex'), '2026-12-22')
        self.assertTrue(files['.claude/rules/log-info.md'].startswith('---\npaths:\n  - "src/**/*.cpp"\n---\n<!-- tsumugi 2026-12-22:'))
        block = files['AGENTS.md']
        self.assertTrue(block.startswith(f'<!-- tsumugi:begin {self.rule.id} -->\n'))
        self.assertTrue(block.endswith(f'- Use LOG_INFO instead of printf.\n<!-- tsumugi:end {self.rule.id} -->\n'))
        self.assertIn('対象のファイル: `src/**/*.cpp`', block)  # AGENTS.md has no applyTo
        rule = render(self.always, self.agents('claude'), '2026-12-22')['.claude/rules/no-push.md']
        self.assertTrue(rule.startswith('<!-- tsumugi 2026-12-22:'))  # no paths: loads in every session

    def test_appending_to_agents_md_and_undoing_only_the_block(self):
        self.agents('codex')
        detail = self.service.show(self.always.id)
        self.assertEqual(detail['targets'], ['AGENTS.md'])
        self.assertFalse(detail['existing'])
        diff = detail['diffs']['AGENTS.md']
        self.assertEqual([l for l in diff.splitlines() if l.startswith('-') and not l.startswith('---')], [])
        self.assertIn(f'+<!-- tsumugi:begin {self.always.id} -->', diff)
        op = self.approve_and_write(self.always)
        text = (self.repo / 'AGENTS.md').read_text()
        self.assertTrue(text.startswith(AGENTS + '\n<!-- tsumugi:begin'))
        entry = history(self.store, self.repo)['deployments'][0]['manifest']['AGENTS.md']
        self.assertEqual((entry['block'], entry['separator'], entry['created']), (self.always.id, '\n', False))
        self.assertTrue(intact(self.repo, 'AGENTS.md', entry, entry['proposal']))
        self.assertEqual(self.service.show(self.always.id)['deploy_status'], 'applied')
        # The user keeps editing AGENTS.md: undo still takes out only tsumugi's block.
        (self.repo / 'AGENTS.md').write_text(text + '\n- Added by hand later.\n')
        self.assertEqual(undo(self.store, self.repo, op), ['AGENTS.md'])
        self.assertEqual((self.repo / 'AGENTS.md').read_text(), AGENTS + '\n- Added by hand later.\n')

    def test_an_edited_or_committed_block_is_left_alone(self):
        self.agents('codex')
        op = self.approve_and_write(self.always)
        written = (self.repo / 'AGENTS.md').read_text()
        (self.repo / 'AGENTS.md').write_text(written.replace('Never run', 'Do not run'))
        with self.assertRaisesRegex(ValueError, 'rollback conflict: AGENTS.md'):
            undo(self.store, self.repo, op)
        (self.repo / 'AGENTS.md').write_text(written)
        self.git(self.repo, 'add', 'AGENTS.md')
        with self.assertRaisesRegex(ValueError, 'staged or committed; use git'):
            undo(self.store, self.repo, op)
        self.assertEqual((self.repo / 'AGENTS.md').read_text(), written)

    def test_a_new_agents_md_is_removed_again(self):
        self.git(self.repo, 'rm', '-q', 'AGENTS.md')
        self.git(self.repo, '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', 'commit', '-qm', 'drop')
        self.agents('codex')
        op = self.approve_and_write(self.always)
        self.assertTrue((self.repo / 'AGENTS.md').read_text().startswith('<!-- tsumugi:begin'))
        undo(self.store, self.repo, op)
        self.assertFalse((self.repo / 'AGENTS.md').exists())

    def test_several_blocks_in_one_run(self):
        cfg = self.agents('codex')
        analysis = analyze(self.repo, self.store, cfg)
        both = [self.rule, self.always]
        staged = apply(analysis, self.store, both, 'test', 'stage', require_approval=False)
        draft = Path(staged['dir']) / 'AGENTS.md.tsumugi-append.md'  # never a file that could replace AGENTS.md
        self.assertFalse((Path(staged['dir']) / 'AGENTS.md').exists())
        self.assertEqual(draft.read_text().count('<!-- tsumugi:begin'), 2)
        with self.assertRaisesRegex(ValueError, '1 件ずつ'):
            apply(analysis, self.store, both, 'test', 'write', require_approval=False)
        self.assertEqual((self.repo / 'AGENTS.md').read_text(), AGENTS)
        pr = apply(analysis, self.store, both, 'test', 'pr', require_approval=False)
        on_branch = self.git(self.repo, 'show', f"{pr['branch']}:AGENTS.md")
        self.assertTrue(on_branch.startswith(AGENTS.rstrip('\n')))
        self.assertEqual(on_branch.count('<!-- tsumugi:begin'), 2)
        self.assertEqual((self.repo / 'AGENTS.md').read_text(), AGENTS)  # the working tree is untouched

    def test_another_version_of_the_block_is_a_conflict(self):
        self.agents('codex')
        stale = blocks.wrap(self.always.id, '- An older wording.')
        (self.repo / 'AGENTS.md').write_text(AGENTS + '\n' + stale)
        detail = self.service.show(self.always.id)
        self.assertEqual((detail['existing'], detail['conflicts']), (True, ['AGENTS.md']))
        with self.assertRaisesRegex(ValueError, 'no new target'):
            perform(self.service, 'accept', self.always.id, detail['revision'])

    def test_pre_evaluation_follows_the_outputs(self):
        (self.repo / '.tsumugi' / 'signals.json').write_text(json.dumps({'signals': [
            dict(id='s-push', kind='permission_friction', count=3, sessions=['c1', 'c2'], data={'key': 'git push'})]}))
        push = Proposal('instruction', 'Ask before push', 'ask-push', '- Ask a person to push.', evidence=['s-push'])
        save_proposals(self.repo, [self.rule, self.always, self.skill, push], 'heuristic')
        self.store.insert_events([dict(repo=str(self.repo), session_id=s, ts=1e9 + n, event='prompt', text='続けて',
                                       source='codex-log') for n, s in enumerate(('c1', 'c2'))])
        row = lambda: next(r for r in self.service.list() if r['id'] == push.id)['evaluation']['checks'][0]
        self.assertEqual((row()['level'], row()['add']), ('low', ['codex']))
        with redirect_stdout(io.StringIO()) as out:
            main(['show', push.id, '--repo', str(self.repo)])
        self.assertIn('出力先は .tsumugi/config.toml の [outputs] agents で選べます（"codex" を追加）。', out.getvalue())
        self.agents('codex')
        self.assertEqual((row()['level'], row()['readers']), ('ok', ['codex', 'copilot']))
