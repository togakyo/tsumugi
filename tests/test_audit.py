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
        from tsumugi.audit_reviews import review
        key = next(f['review_ids']['CLAUDE.md:5'] for f in run(self.repo)['findings'] if f.get('moved_to'))
        self.assertIn('- docs/old.md\n+ docs/new.md', review(self.repo, key, 'preview'))
        self.assertEqual(run(self.repo)['reviewed'], [])
        self.assertEqual(dead, {'docs/design.md': '', 'docs/old.md': 'docs/new.md', 'scripts/gone.sh': ''})
        with redirect_stdout(io.StringIO()) as out:
            main(['audit', '--repo', str(self.repo)])
        self.assertIn('CLAUDE.md:5 → docs/old.md（docs/new.md に移動）', out.getvalue())

    def test_project_review_preview_restore_and_changed_line(self):
        from tsumugi.audit_reviews import review
        key = self.kinds(run(self.repo))['dead_path'][0]['review_ids']['AGENTS.md:5']
        with redirect_stdout(io.StringIO()) as out:
            for action in ('preview', 'keep'):
                self.assertEqual(main(['audit-review', key, action, '--repo', str(self.repo)]), 0)
            main(['audit', '--reviewed', '--repo', str(self.repo)])
        self.assertIn('未適用', out.getvalue())
        self.assertIn(f'audit-review {key} restore', out.getvalue())
        self.assertNotIn('dead_path', self.kinds(run(self.repo)))
        self.assertEqual(run(self.repo)['reviewed'][0]['action'], 'keep')
        other = self.make_repo(self.tmp / 'other', FILES)
        self.assertIn('dead_path', self.kinds(run(other)))
        with self.assertRaises(ValueError):
            review(other, key, 'mute')
        review(self.repo, key, 'restore')
        self.assertIn('dead_path', self.kinds(run(self.repo)))
        review(self.repo, key, 'mute')
        self.assertEqual((self.repo / 'AGENTS.md').read_text(), FILES['AGENTS.md'])
        (self.repo / 'AGENTS.md').write_text(FILES['AGENTS.md'].replace('詳しくは', '必ず'))
        self.assertIn('dead_path', self.kinds(run(self.repo)))
        with self.assertRaises(ValueError):
            review(self.repo, key, 'keep')

    def test_review_tracks_line_shifts_but_stops_at_changed_context(self):
        from tsumugi.audit_reviews import review
        src = self.repo / 'AGENTS.md'
        key = self.kinds(run(self.repo))['dead_path'][0]['review_ids']['AGENTS.md:5']
        review(self.repo, key, 'keep')
        original = src.read_text()
        src.write_text('Intro\n\n' + original)
        saved, = run(self.repo)['reviewed']
        self.assertEqual(saved['review_ids'], {'AGENTS.md:7': key})
        for changed in (original.replace('# Agents', '# Examples'), original.replace('git push', 'git pull'),
                        original + original.splitlines()[4] + '\n'):
            src.write_text(changed)
            self.assertFalse(run(self.repo)['reviewed'])
        src.write_text('Intro\n\n' + original)
        review(self.repo, key, 'restore')
        self.assertIn('dead_path', self.kinds(run(self.repo)))

    def test_legacy_decision_is_read_and_reversible(self):
        from tsumugi import audit_reviews as reviews
        place = 'AGENTS.md:5'
        evidence = dict(kind='dead_path', ref='docs/design.md', moved_to='')
        key = reviews._digest([str(self.repo.resolve()), place, FILES['AGENTS.md'].splitlines()[4], evidence])[:16]
        path = reviews._path(self.repo.resolve())
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({key: dict(action='mute', time=1)}))
        self.assertEqual(run(self.repo)['reviewed'][0]['review_ids'], {place: key})
        reviews.review(self.repo, key, 'restore')
        self.assertIn('dead_path', self.kinds(run(self.repo)))

    def test_review_anchor_distinguishes_scope_and_identical_copies(self):
        from tsumugi.audit_reviews import anchors
        def scope(pattern):
            return anchors(['---', 'applyTo: ' + pattern, '---', '# Guide', 'Use oldCall()'])[-1]
        self.assertNotEqual(scope('src/**'), scope('tests/**'))
        a, b, c = anchors(['same'] * 3)
        self.assertNotEqual(b, c)

    def test_deferred_command_returns_after_a_week(self):
        from unittest.mock import patch
        from tsumugi.audit_reviews import review, WEEK
        key = self.kinds(run(self.repo))['stale_command'][0]['review_ids']['AGENTS.md:6']
        review(self.repo, key, 'later')
        result = run(self.repo)
        self.assertEqual([f['command'] for f in self.kinds(result)['stale_command']], ['npm run lint'])
        with patch('tsumugi.audit_reviews.time.time', return_value=result['reviewed'][0]['time'] + WEEK):
            self.assertEqual(len(self.kinds(run(self.repo))['stale_command']), 2)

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
        self.assertIn('Commands to review 2', out.getvalue())
        with redirect_stdout(io.StringIO()) as out:
            main(['audit', '--json', '--repo', str(self.repo)])
        self.assertEqual(len(json.loads(out.getvalue())['findings']), 10)
        self.assertEqual(before, {rel: (self.repo / rel).read_bytes() for rel in FILES})

    def test_report_section_and_a_clean_repository(self):
        section = '\n'.join(_audit_section(scan(self.repo), {'general': {'language': 'ja'}}))
        self.assertIn('### ルールの健康診断', section)
        self.assertIn('要確認のコマンド: 2', section)
        clean = self.make_repo(self.tmp / 'clean', {'AGENTS.md': '- 必ずテストを実行する\n'})
        with redirect_stdout(io.StringIO()) as out:
            main(['audit', '--repo', str(clean)])
        self.assertIn('✓ 問題は見つかりませんでした。', out.getvalue())
        self.assertNotIn('手で直して', out.getvalue())

    def test_table_rows_are_not_rules(self):
        from tsumugi.insights import rule_lines
        table = '| 項目 | 内容 |\n|---|---|\n| テスト | 必ず実行する |\n'
        self.assertEqual(list(rule_lines(table)), [])


ACTION = '''package demo;

public final class Action {
    public static final int TYPE_APP_ICON = 1;
    @RequiresPermission(MEDIA_TEMPLATES)
    public static final int TYPE_MEDIA_PLAYBACK = 2;
%s
    public static final class Builder {
        Builder(Action action) {}
    }
}
'''
FACTORY = '''
    @RequiresPermission(MEDIA_TEMPLATES)
    public static Builder createMediaPlaybackActionBuilder() {
        return new Builder(new Action(TYPE_MEDIA_PLAYBACK));
    }
'''
# The guidance history-01 rendered from review comments (docs/history-evidence.json), as a Claude rule.
MEDIA_RULES = ('# Media actions\n\n'
               '- Always use the create<Name>ActionBuilder naming pattern and wrap the typed Action in Builder\n'
               '- Always declare MEDIA_TEMPLATES permission on both media action constants and factories\n'
               '- The factory must take no arguments and use the existing Builder(Action) constructor'
               ' because Builder has no setType method\n')


# Shortened from the misses in stale-03 (nekename/OpenDeck) and stale-01 (xxraincandyxx/Amadeus).
CODE_BLOCKS = """# Agents

```rust
let mut locks = acquire_locks_mut().await;
save_profile(&device.id, &mut locks).await?;
```

## Layout

```
src/
  lib.rs           # Fast entry point, much like a leaf crate
  core/            # Core primitives (state, branch)
  concurrency/     # Lock and transaction management
  storage/         # File-based persistence
```
"""
BLOCK_CODE = """pub mod state;
pub mod concurrency;
pub fn acquire_locks_mut() {}
"""
BLOCK_REMOVED = """// Fast path, much simpler than a leaf node
pub mod branch;
pub mod transaction;
pub mod storage;
pub fn save_profile() {}
"""


class CodeBlockTest(TsumugiTestCase):
    """Sample code and the folders of directory maps are read. Words in comments are not: they look like prose."""

    def removed(self, rules):
        """The audit after the code and the folder the rules name are removed; nothing may be flagged before."""
        repo = self.make_repo(self.tmp / 'blocks', {'AGENTS.md': rules, 'src/lib.rs': BLOCK_CODE + BLOCK_REMOVED,
                                                    'src/core/mod.rs': '', 'src/concurrency/mod.rs': '',
                                                    'src/storage/mod.rs': 'pub struct Files;\n'})
        found = lambda: {(f.get('name') or f['ref'], place) for f in run(repo)['findings']
                         if f['kind'] in ('stale_name', 'dead_path') for place in f['places']}
        self.assertEqual(found(), set())
        (repo / 'src/lib.rs').write_text(BLOCK_CODE + 'pub fn save_profile_now() {}\n')
        (repo / 'src/storage/mod.rs').unlink()
        (repo / 'src/storage').rmdir()
        self.git(repo, '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', 'commit', '-qam', 'remove')
        return found()

    def test_a_call_and_a_folder_are_flagged_and_comment_words_are_not(self):
        # branch and transaction, both in stale-01's misses, stay unread on purpose, like Fast, much and leaf.
        self.assertEqual(self.removed(CODE_BLOCKS), {('save_profile', 'AGENTS.md:5'), ('src/storage/', 'AGENTS.md:15')})

    def test_the_same_names_are_flagged_outside_a_block(self):
        names = ('save_profile', 'branch', 'transaction')
        rules = '# Agents\n\n' + ''.join(f'- Always use `{name}` here\n' for name in names)
        self.assertEqual(self.removed(rules), {(name, f'AGENTS.md:{n}') for n, name in enumerate(names, 3)})

    def test_a_map_drawn_with_lines_under_the_project_folder(self):
        rules = '```\nblocks-app/\n├── src/\n│   ├── core/\n│   ├── storage/   # Files\n│   │   └── disk/\n│   └── planned/\n```\n'
        self.assertEqual(self.removed(rules), {('src/storage/', 'AGENTS.md:5')})  # not disk/ again, nor planned/

    def test_bad_examples_comments_diffs_and_commands_are_not_read(self):
        for n, rules in enumerate(('```rust\n// Bad\nsave_profile(&id);\n// Good\nsave_profile_now(&id);\n```\n',
                                   'Do not save directly:\n\n```rust\nsave_profile(&id);\n```\n',
                                   '```rust\nsave_profile_now(&id); // was save_profile(&id)\n```\n',
                                   '```bash\ncargo run save_profile\n```\n', '```\n$ cargo run save_profile\n```\n',
                                   '```diff\n-save_profile(&id);\n+save_profile_now(&id);\n```\n')):
            with self.subTest(n):
                self.tmp = self.tmp / str(n)
                self.assertEqual(self.removed(rules), set())

    def test_a_failed_search_for_sample_code_keeps_the_findings_of_rules(self):
        from unittest.mock import patch
        from tsumugi import audit
        real = audit._removed
        with patch.object(audit, '_removed', side_effect=lambda repo, group: None if 'save_profile' in group else real(repo, group)):
            self.assertEqual(self.removed('```rust\nsave_profile(&id);\n```\n\n- Always use `transaction` here\n'),
                             {('transaction', 'AGENTS.md:5')})
            check = run(self.tmp / 'blocks')['name_check']
        self.assertEqual((check['status'], check['reasons'], check['unchecked']), ('partial', ['history'], 1))

    def test_sample_code_does_not_displace_rules_at_the_limit(self):
        from unittest.mock import patch
        from tsumugi import audit
        with patch.object(audit, 'NAME_LIMIT', 1):
            self.assertEqual(self.removed('```rust\nacquire_locks_mut();\n```\n\n- Always call `save_profile` here\n'),
                             {('save_profile', 'AGENTS.md:5')})


class StaleNameTest(TsumugiTestCase):
    """A rule that names code stays in force after the code is gone (history-02, AndroidX da8af548)."""

    def setUp(self):
        super().setUp()
        self.repo = self.make_repo(self.tmp / 'car', {'src/Action.java': ACTION % FACTORY,
                                                      '.claude/rules/media.md': MEDIA_RULES})

    def commit(self, message):
        self.git(self.repo, 'add', '-A')
        self.git(self.repo, '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', 'commit', '-qm', message)
        return self.git(self.repo, 'log', '-1', '--format=%h %cd', '--date=short').split()

    def stale(self):
        return [f for f in run(self.repo)['findings'] if f['kind'] == 'stale_name']

    def test_a_rule_naming_removed_code_is_flagged(self):
        self.assertEqual(self.stale(), [])  # every name the rules use still exists
        (self.repo / 'src/Action.java').write_text(ACTION % '')
        (self.repo / 'CHANGELOG.md').write_text('- Removed createMediaPlaybackActionBuilder\n')  # docs are not code
        commit, date = self.commit('Make MEDIA_PLAYBACK a row action')
        finding, = self.stale()
        self.assertEqual(list(finding.pop('review_ids')), finding['places'])
        self.assertEqual(finding, dict(kind='stale_name', name='create<Name>ActionBuilder',
                                       places=['.claude/rules/media.md:3'], removed_in=commit, date=date))
        with redirect_stdout(io.StringIO()) as out:
            main(['audit', '--repo', str(self.repo)])
        self.assertIn(f'.claude/rules/media.md:3 → create<Name>ActionBuilder（{commit} · {date} で削除）', out.getvalue())
        self.assertIn('規約そのものが撤回された', out.getvalue())
        with redirect_stdout(io.StringIO()) as out:
            main(['audit', '--lang', 'en', '--repo', str(self.repo)])
        self.assertIn(f'create<Name>ActionBuilder (removed in {commit} · {date})', out.getvalue())

    def test_decisions_are_per_occurrence_and_removal(self):
        from tsumugi.audit_reviews import review
        (self.repo / 'AGENTS.md').write_text(MEDIA_RULES)
        (self.repo / 'src/Action.java').write_text(ACTION % '')
        finding, = self.stale()
        key = finding['review_ids']['AGENTS.md:3']
        review(self.repo, key, 'mute')
        self.assertEqual(self.stale()[0]['places'], ['.claude/rules/media.md:3'])
        self.commit('remove factory')
        self.assertIn('AGENTS.md:3', self.stale()[0]['places'])

    def test_uncommitted_removal_and_code_moved_elsewhere(self):
        (self.repo / 'src/Action.java').write_text(ACTION % '')
        finding, = self.stale()
        self.assertEqual((finding['removed_in'], finding['date']), ('', ''))
        (self.repo / 'src/Factories.java').write_text('class Factories {' + FACTORY + '}\n')
        self.assertEqual(self.stale(), [])  # moved, not removed

    def test_prohibited_replaced_and_never_written_names_are_not_judged(self):
        (self.repo / 'src/Old.java').write_text('class Old { void legacyStart() {} void oldLoad() {} void plainStop() {} }\n')
        self.commit('old api')
        with open(self.repo / '.claude/rules/media.md', 'a') as f:
            f.write('- Never call `legacyStart` from row actions\n'
                    '- Use `loadAsync` instead of `oldLoad`\n'
                    '- `plainStop` ではなく `stopNow` を使う\n'
                    '- New helpers follow `makeWidgetHelper`\n'
                    '- See [notes](https://example.invalid/plainStop) and `src/plainStop/README`\n')
        (self.repo / 'src/Old.java').unlink()
        self.commit('drop old api')
        self.assertEqual(self.stale(), [])

    def test_names_in_the_rule_text_are_extracted_by_shape(self):
        from tsumugi.audit import names
        line = ('- Always use the create<Name>ActionBuilder naming pattern, `pytest`, Builder(Action), '
                'MEDIA_TEMPLATES, extract_signals and OnClickListener; no setType, not the Builder or Action words')
        self.assertEqual([n for n, _ in names(line)],
                         ['create<Name>ActionBuilder', 'pytest', 'Builder', 'MEDIA_TEMPLATES', 'extract_signals', 'OnClickListener'])
        self.assertEqual([n for n, _ in names('- `foo_bar` を使い、`old_thing` は使わない')], ['foo_bar'])

    def test_removals_before_the_searched_history_are_not_judged(self):
        from unittest.mock import patch
        from tsumugi import audit
        (self.repo / 'src/Action.java').write_text(ACTION % '')
        self.commit('withdraw the factory')
        for i in range(3):
            (self.repo / 'src/Other.java').write_text(f'class Other{i} {{}}\n')
            self.commit(f'other {i}')
        with patch.object(audit, 'NAME_HISTORY', 2):
            self.assertEqual(self.stale(), [])
        self.assertEqual([f['name'] for f in self.stale()], ['create<Name>ActionBuilder'])

    def test_a_folder_without_git_has_no_name_findings(self):
        plain = self.tmp / 'plain'
        (plain / '.claude/rules').mkdir(parents=True)
        (plain / '.claude/rules/media.md').write_text(MEDIA_RULES)
        self.assertEqual([f for f in run(plain)['findings'] if f['kind'] == 'stale_name'], [])

    def test_incomplete_scan_does_not_claim_success(self):
        from unittest.mock import patch
        from tsumugi import audit
        for func in ('_present', '_removed'):
            with patch.object(audit, func, return_value=None):
                result = run(self.repo)
            self.assertEqual(result['name_check']['status'], 'partial')
            self.assertNotIn('問題は見つかりませんでした', '\n'.join(audit.describe(result)))
        with patch.object(audit, 'NAME_LIMIT', 1):
            result = run(self.repo)
            self.assertEqual(result['name_check']['checked'], 1)
            self.assertGreater(result['name_check']['total'], 1)
            self.assertIn('limit', result['name_check']['reasons'])

    def test_long_rule_and_symlink(self):
        (self.repo / 'AGENTS.md').write_text('- Always use ' + 'example ' * 70 + 'createMediaPlaybackActionBuilder()\n')
        (self.repo / 'src/Action.java').write_text(ACTION % '')
        target = self.tmp / 'outside'
        target.write_text(FACTORY)
        (self.repo / 'link.java').symlink_to(target)
        self.assertIn('createMediaPlaybackActionBuilder', {f['name'] for f in self.stale()})

    def test_chunk_boundary_and_excluded_files(self):
        from tsumugi.audit import _present
        (self.repo / 'boundary').write_bytes(b' ' * (256*1024-5) + b'alpha_beta')
        (self.repo / 'binary').write_bytes(b'\0secret_value')
        (self.repo / 'docs.md').write_text('docs_word')
        (self.repo / 'trailing').write_bytes(b' ' * (256*1024-9) + b'at_theend')
        names = ('alpha', 'alpha_beta', 'secret_value', 'docs_word', 'at_theend')
        self.assertEqual(_present(self.repo, {n: n for n in names}), {'alpha_beta', 'at_theend'})

    def test_background_health(self):
        from threading import Event
        from unittest.mock import patch
        from tsumugi.dashboard.health import HealthCache
        from tsumugi.service import ReadService
        ready = Event()
        finish = Event()
        cache = HealthCache()
        self.addCleanup(cache.close)
        def slow(repo):
            ready.set()
            finish.wait(5)
            return run(repo)
        service = ReadService(self.repo)
        with patch.object(cache, '_summary', side_effect=lambda repo: (0, slow(repo))) as worker:
            try:
                self.assertEqual(service.today(cache)['audit_pending'], 1)
                self.assertTrue(ready.wait(1))
                self.assertEqual(service.today(cache)['audit_pending'], 1)
                worker.assert_called_once()
            finally:
                finish.set()
            cache.entries[self.repo].result(timeout=10)
