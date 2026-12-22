import io
import json
import os
import threading
import urllib.request
from contextlib import redirect_stdout
from pathlib import Path

from helpers import TsumugiTestCase
from tsumugi import common, paths
from tsumugi.cli import main
from tsumugi.pipeline import save_proposals
from tsumugi.proposals import Proposal
from tsumugi.service import ProjectIndex, ReadService

SIGNALS = {'s-push': 'permission_friction', 's-gap': 'verification_gap', 's-log': 'correction',
           's-fail': 'tool_failure', 's-mine': 'correction', 's-unneeded': 'correction'}


def proposal(title, content, sid, apply_to='**'):
    return Proposal('instruction', title, title.lower().replace(' ', '-'), content, apply_to=apply_to,
                    evidence=[sid], confidence=.8)


class CommonTest(TsumugiTestCase):
    def setUp(self):
        super().setUp()
        self.other = self.make_repo(self.tmp / 'webconsole', {'README.md': '# w\n', 'docs/setup.md': '# setup\n'})
        rules = {
            self.repo: '# Notes\n- Answer in Japanese.\n- Keep commits small.\n- See `docs/setup.md` before building.\n',
            self.other: '# Notes\n- Answer in Japanese.\n- Keep commits small.\n- See `docs/setup.md` before building.\n'
                        '- Deploy webconsole with care.\n',
        }
        agents = {self.repo: '- Always run the linter.\n- Deploy webconsole with care.\n', self.other: '- Never run the linter.\n'}
        shared = [proposal('No push', '- Do not run `git push`; ask a person.', 's-push'),
                  proposal('Verify', '- After editing, run `make test` and check the result.', 's-gap'),
                  proposal('Log macro', '- Use LOG_INFO instead of printf.', 's-log', 'src/**/*.cpp'),
                  proposal('Use ctest', '- Use ctest instead of make test.', 's-fail'),
                  proposal('Unneeded', '- Write a changelog entry.', 's-unneeded')]
        for repo in (self.repo, self.other):
            self.register(repo)
            (repo / 'CLAUDE.md').write_text(rules[repo])
            (repo / 'AGENTS.md').write_text(agents[repo])
            extra = [proposal('Mine only', '- Prefer small functions.', 's-mine')] if repo == self.repo else []
            save_proposals(repo, shared + extra, 'heuristic')
            (paths.repo_work_dir(repo) / 'signals.json').write_text(json.dumps({'signals': [
                {'id': sid, 'kind': kind, 'count': 3, 'sessions': ['a', 'b']} for sid, kind in SIGNALS.items()]}))
        unneeded = next(p for p in shared if p.title == 'Unneeded')
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main(['reject', unneeded.id, '--reason', 'unneeded', '--repo', str(self.other)]), 0)
        self.ids = {p.title: p.id for p in shared}

    def by_title(self, result):
        return {c['title']: c for c in result['candidates']}

    def test_shared_guidance_excludes_project_specific_text(self):
        result = ProjectIndex().common()
        self.assertEqual(result['projects'], 2)
        found = self.by_title(result)
        # Plain candidates first (more projects first), then items already kept at user level.
        self.assertEqual(list(found), ['Answer in Japanese.', 'Keep commits small.', 'No push', 'Verify'])
        self.assertEqual([(p['name'], p['rules']) for p in found['Keep commits small.']['places']],
                         [('repo', ['CLAUDE.md:3']), ('webconsole', ['CLAUDE.md:3'])])
        self.assertEqual([p['proposal'] for p in found['No push']['places']],
                         [dict(id=self.ids['No push'], status='pending')] * 2)
        # Build and test commands differ between projects: kept, with a note to generalise them.
        self.assertEqual((found['Verify']['notes'], found['Verify']['commands']), (['commands'], ['make test']))
        excluded = {c['title']: c['reasons'] for c in result['excluded']}
        self.assertEqual(excluded, {'See `docs/setup.md` before building.': ['path'], 'Log macro': ['scope'],
                                    'Use ctest': ['environment'], 'Always run the linter.': ['differs'],
                                    'Deploy webconsole with care.': ['name']})
        # Shared by one project only, rejected in the other, or naming a project: never a candidate.
        self.assertNotIn('Mine only', found)
        self.assertNotIn('Unneeded', found)
        self.assertNotIn('Unneeded', excluded)
        self.assertEqual([d['agent'] for d in result['destinations']], ['claude', 'codex', 'copilot'])
        self.assertTrue(result['destinations'][0]['paths'][0].endswith('claude/CLAUDE.md'))

    def push_row(self):
        return next(r for r in ReadService(self.repo).list() if r['id'] == self.ids['No push'])

    def test_user_level_rules_turn_into_cleanup(self):
        self.assertEqual((self.push_row()['priority'], self.push_row()['matches']), ('推奨', []))
        claude = Path(os.environ['CLAUDE_CONFIG_DIR'])
        claude.mkdir(parents=True)
        (claude / 'CLAUDE.md').write_text('- Answer in Japanese.\n')
        copilot = Path(os.environ['COPILOT_HOME'])
        (copilot / 'instructions').mkdir(parents=True)
        (copilot / 'instructions' / 'git.instructions.md').write_text('---\napplyTo: "**"\n---\n- Do not run `git push`; ask a person.\n')
        # A proposal user-level instructions already cover is no longer recommended as new (as on Today's list).
        row = self.push_row()
        self.assertEqual((row['priority'], [Path(m['path']).name for m in row['matches']]), ('要検討', ['git.instructions.md']))
        found = self.by_title(ProjectIndex().common())
        answer = found['Answer in Japanese.']
        self.assertEqual([(p['agent'], Path(p['path']).name) for p in answer['promoted']], [('claude', 'CLAUDE.md')])
        self.assertEqual([(r['name'], r['place']) for r in answer['redundant']], [('repo', 'CLAUDE.md:2'), ('webconsole', 'CLAUDE.md:2')])
        self.assertEqual(answer['covered'], [])
        push = found['No push']
        self.assertEqual([p['agent'] for p in push['promoted']], ['copilot'])
        self.assertEqual([(c['name'], c['id'], c['repo']) for c in push['covered']],
                         [('repo', self.ids['No push'], str(self.repo)), ('webconsole', self.ids['No push'], str(self.other))])
        self.assertEqual(list(found)[-2:], ['Answer in Japanese.', 'No push'])

        # Once nothing is left in the projects, the item disappears.
        for repo in (self.repo, self.other):
            (repo / 'CLAUDE.md').write_text('- Keep commits small.\n')
        self.assertNotIn('Answer in Japanese.', self.by_title(ProjectIndex().common()))

        # Codex reads AGENTS.override.md in its home folder instead of AGENTS.md when it has content.
        codex = Path(os.environ['CODEX_HOME'])
        codex.mkdir(parents=True)
        (codex / 'AGENTS.override.md').write_text('- Keep commits small.\n')
        keep = self.by_title(ProjectIndex().common())['Keep commits small.']
        self.assertEqual([(p['agent'], Path(p['path']).name) for p in keep['promoted']], [('codex', 'AGENTS.override.md')])
        self.assertEqual(keep['redundant'], [])  # CLAUDE.md is not read by Codex: nothing to remove

    def test_cli_overview_and_dashboard(self):
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(main(['common']), 0)
        text = out.getvalue()
        self.assertIn('プロジェクト共通の候補（登録 2 プロジェクト・保存済みデータ）', text)
        self.assertIn('2. Keep commits small.\n   2/2 プロジェクト: repo（CLAUDE.md:3）, webconsole（CLAUDE.md:3）', text)
        self.assertNotIn('   - Keep commits small.', text)  # a single rule line is not repeated under its title
        self.assertIn(f'repo（提案 {self.ids["No push"]}・未承認）', text)
        self.assertIn('⚠ ビルド・テストのコマンドを含みます（`make test`）', text)
        self.assertIn('プロジェクト固有の内容を含むため除外: 5 件', text)
        self.assertIn('tsumugi はこれらのファイルもプロジェクトのルールファイルも変更しません', text)
        out = io.StringIO()
        with redirect_stdout(out):
            main(['common', '--lang', 'en'])
        self.assertIn('2 of 2 projects: repo (CLAUDE.md:3), webconsole (CLAUDE.md:3)', out.getvalue())
        out = io.StringIO()
        with redirect_stdout(out):
            main(['common', '--json'])
        self.assertEqual(json.loads(out.getvalue()), ProjectIndex().overview()['common'])

        from tsumugi.dashboard import create_server
        server, token = create_server(None, all_projects=True)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        request = urllib.request.Request(f'http://127.0.0.1:{server.server_port}/api/projects',
                                         headers={'Authorization': 'Bearer ' + token})
        with urllib.request.urlopen(request) as response:
            data = json.load(response)
        self.assertEqual(data['common']['candidates'][0]['title'], 'Answer in Japanese.')
        self.assertNotIn('"a"', json.dumps(data['common']))  # no session IDs

    def test_same_signal_with_different_wording(self):
        save_proposals(self.other, [proposal('Verify', '- After editing, run `npm test` before you finish.', 's-gap')], 'heuristic')
        verify = self.by_title(ProjectIndex().common())['Verify']
        self.assertEqual((verify['notes'], verify['source']), (['varies', 'commands'], 'repo'))
        self.assertEqual(verify['lines'], ['After editing, run `make test` and check the result.'])
        self.assertEqual(verify['commands'], ['make test', 'npm test'])
        text = '\n'.join(common.describe(ProjectIndex().common()))
        self.assertIn('⚠ 文面はプロジェクトごとに異なります（上は repo の文面）。', text)

    def test_one_project_has_nothing_to_compare(self):
        result = common.merge([], 1, user={})
        self.assertEqual(result['candidates'], [])
        self.assertEqual(common.describe(result)[1].strip(), '登録プロジェクトが2件以上になると、共通する指示や提案を表示します。')
