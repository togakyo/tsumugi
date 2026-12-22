import io
import json
from contextlib import redirect_stdout

from helpers import TsumugiTestCase
from tsumugi.audit import run, tokens
from tsumugi.cli import main
from tsumugi.inventory import scan
from tsumugi.report import _audit_section

LONG = ''.join(f'- 規約 {i}: 関数名はスネークケースで書き、型ヒントを付け、docstring を残す。例外はログへ出す。\n' for i in range(60))
FILES = {
    'AGENTS.md': '# Agents\n\n- 必ずテストを実行する\n- git push しないこと\n- 詳しくは [設計](docs/design.md) を参照する\n'
                 '- 確認は `make check` で行う\n- lint は `npm run lint` を使う\n- ソースは `src/main.py` にある\n'
                 '- `owner/repo` や `origin/main` はパスではない\n- 設定は `.tsumugi/config.toml` に書く\n'
                 '- テストは `make test PY=python3.12  # 20秒` と `make test && make build` で回す\n',
    'CLAUDE.md': '# Claude\n\n- 必ずテストを実行する\n- git push する\n',
    '.github/copilot-instructions.md': '# Copilot\n\n- 必ずテストを実行する\n' + LONG,
    '.github/instructions/legacy.instructions.md': '---\napplyTo: "legacy/**"\n---\n- 古いコードは触らない\n',
    '.github/instructions/python.instructions.md': '---\napplyTo: "src/**/*.py"\n---\n- Always add type hints\n',
    '.github/instructions/misc.instructions.md': '- その他の注意\n',
    '.claude/skills/foo/SKILL.md': '---\nname: foo\n---\n# Foo\n',
    '.claude/rules/style.md': '- Do not add type hints\n',  # Claude Code only; Copilot never reads it
    '.github/skills/tsumugi-distill/SKILL.md': '---\nname: tsumugi-distill\n---\n- 必ずテストを実行する\n',
    'Makefile': 'test:\n\tpython -m unittest\nbuild:\n\techo build\n',
    'package.json': '{"scripts": {"test": "jest"}}\n',
    'src/main.py': '', '.gitignore': '.tsumugi/\n',
}


class AuditTest(TsumugiTestCase):
    def setUp(self):
        super().setUp()
        self.repo = self.make_repo(self.tmp / 'rules', FILES)

    def kinds(self, result):
        out = {}
        for f in result['findings']:
            out.setdefault(f['kind'], []).append(f)
        return out

    def test_finds_each_kind_without_the_usual_false_alarms(self):
        result = run(self.repo)
        found = self.kinds(result)
        # Copilot CLI reads AGENTS.md and CLAUDE.md, so it sees both sides; nobody reads both of the second pair.
        self.assertEqual([(c['places'], c['cross_agent']) for c in found['conflict']],
                         [(['AGENTS.md:4', 'CLAUDE.md:4'], False),
                          (['.github/instructions/python.instructions.md:4', '.claude/rules/style.md:1'], True)])
        duplicate, = found['duplicate']
        self.assertEqual(duplicate['places'], ['AGENTS.md:3', 'CLAUDE.md:3', '.github/copilot-instructions.md:3'])
        self.assertFalse(duplicate['cross_agent'])  # Copilot reads all three
        self.assertEqual(result['savings'], 2 * tokens('必ずテストを実行する'))  # the copies Copilot reads again
        self.assertEqual([f['ref'] for f in found['dead_path']], ['docs/design.md'])
        self.assertEqual([f['pattern'] for f in found['dead_scope']], ['legacy/**'])
        self.assertEqual([f['command'] for f in found['stale_command']], ['make check', 'npm run lint'])
        self.assertEqual([f['places'] for f in found['long']], [['.github/copilot-instructions.md']])
        self.assertEqual([f['places'] for f in found['no_scope']], [['.github/instructions/misc.instructions.md']])
        self.assertEqual([f['places'] for f in found['no_description']], [['.claude/skills/foo/SKILL.md']])
        self.assertNotIn('.github/skills/tsumugi-distill/SKILL.md', [f['path'] for f in result['files']])
        self.assertEqual(sorted(result['always']), ['.claude/rules/style.md', '.github/copilot-instructions.md', 'AGENTS.md', 'CLAUDE.md'])
        self.assertTrue(result['always_tokens'] > 2000)

    def test_deleted_and_moved_files_are_found_from_history(self):
        (self.repo / 'docs').mkdir()
        (self.repo / 'docs/old.md').write_text('old')
        (self.repo / 'scripts').mkdir()
        (self.repo / 'scripts/gone.sh').write_text('echo')
        self.git(self.repo, 'add', '.')
        self.git(self.repo, '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', 'commit', '-qm', 'add')
        self.git(self.repo, 'mv', 'docs/old.md', 'docs/new.md')
        self.git(self.repo, 'rm', '-q', 'scripts/gone.sh')
        self.git(self.repo, '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', 'commit', '-qm', 'move')
        with open(self.repo / 'CLAUDE.md', 'a') as f:
            f.write('- 手順は `docs/old.md` を読む\n- `scripts/gone.sh` で初期化する\n- 結果は `outputs/summary.md` に書く\n')
        dead = {f['ref']: f['moved_to'] for f in run(self.repo)['findings'] if f['kind'] == 'dead_path'}
        self.assertEqual(dead, {'docs/design.md': '', 'docs/old.md': 'docs/new.md', 'scripts/gone.sh': ''})
        with redirect_stdout(io.StringIO()) as out:
            main(['audit', '--repo', str(self.repo)])
        self.assertIn('CLAUDE.md:5 → docs/old.md（docs/new.md に移動）', out.getvalue())

    def test_git_ignored_files_still_match_a_scope(self):
        (self.repo / '.gitignore').write_text('.tsumugi/\nlegacy/\n')
        (self.repo / 'legacy').mkdir()
        (self.repo / 'legacy/old.c').write_text('')
        self.assertNotIn('dead_scope', [f['kind'] for f in run(self.repo)['findings']])

    def test_unknown_makefile_targets_are_not_judged(self):
        (self.repo / 'Makefile').write_text('include common.mk\ntest:\n\ttrue\n')
        commands = [f['command'] for f in run(self.repo)['findings'] if f['kind'] == 'stale_command']
        self.assertEqual(commands, ['npm run lint'])

    def test_cli_is_read_only_and_reports_in_both_languages(self):
        before = {rel: (self.repo / rel).read_bytes() for rel in FILES}
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(['audit', '--repo', str(self.repo)]), 0)
        text = out.getvalue()
        for item in ('ルール健康診断', '矛盾候補 2 件', 'AGENTS.md:5 → docs/design.md', '`make check`',
                     '別のエージェント向けのファイル間', '約 ', 'tsumugi はルールファイルを変更しません'):
            self.assertIn(item, text)
        with redirect_stdout(io.StringIO()) as out:
            main(['audit', '--lang', 'en', '--repo', str(self.repo)])
        self.assertIn('Outdated commands 2', out.getvalue())
        with redirect_stdout(io.StringIO()) as out:
            main(['audit', '--json', '--repo', str(self.repo)])
        self.assertEqual(len(json.loads(out.getvalue())['findings']), 10)
        self.assertEqual(before, {rel: (self.repo / rel).read_bytes() for rel in FILES})

    def test_report_section_and_a_clean_repository(self):
        section = '\n'.join(_audit_section(scan(self.repo), {'general': {'language': 'ja'}}))
        self.assertIn('### ルールの健康診断', section)
        self.assertIn('古いコマンドの参照: 2', section)
        clean = self.make_repo(self.tmp / 'clean', {'AGENTS.md': '- 必ずテストを実行する\n'})
        with redirect_stdout(io.StringIO()) as out:
            main(['audit', '--repo', str(clean)])
        self.assertIn('✓ 問題は見つかりませんでした。', out.getvalue())
        self.assertNotIn('手で直して', out.getvalue())

    def test_table_rows_are_not_rules(self):
        from tsumugi.insights import rule_lines
        table = '| 項目 | 内容 |\n|---|---|\n| テスト | 必ず実行する |\n'
        self.assertEqual(list(rule_lines(table)), [])
