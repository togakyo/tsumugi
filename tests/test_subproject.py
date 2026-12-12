import io
import os
import subprocess
from contextlib import redirect_stdout

from helpers import TsumugiTestCase


class SubprojectTest(TsumugiTestCase):
    """A project that is a subdirectory of a git repository (one folder per competition in a monorepo)."""

    def setUp(self) -> None:
        super().setUp()
        self.sub = self.repo / "004_comp"
        (self.sub / "src").mkdir(parents=True)
        (self.sub / "src" / "a.py").write_text("x = 1\n", encoding="utf-8")

    def ignored(self, rel: str) -> bool:
        # The machine's global excludes (~/.config/git/ignore) must not decide the result
        env = {**os.environ, "HOME": str(self.tmp), "XDG_CONFIG_HOME": str(self.tmp / "xdg"), "GIT_CONFIG_NOSYSTEM": "1"}
        return subprocess.run(["git", "check-ignore", "-q", rel], cwd=self.repo, env=env).returncode == 0

    def run_cli(self, *args: str) -> str:
        from tsumugi.cli import main

        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(list(args)), 0)
        return out.getvalue()

    def test_find_repo_root_prefers_a_registered_subproject(self) -> None:
        from tsumugi import paths

        self.assertEqual(paths.find_repo_root(self.sub / "src"), self.repo)
        paths.register_repo(self.sub)
        self.assertEqual(paths.find_repo_root(self.sub / "src"), self.sub.resolve())
        self.assertEqual(paths.find_repo_root(self.repo), self.repo)
        self.assertEqual(paths.git_root(self.sub / "src"), self.repo)
        self.assertEqual(paths.project_prefix(self.sub), "004_comp")
        self.assertEqual(paths.project_prefix(self.repo), "")

    def test_init_excludes_at_the_git_root_without_a_fake_git_dir(self) -> None:
        from tsumugi import paths

        self.run_cli("init", "--claude", "--repo", str(self.sub))
        self.assertFalse((self.sub / ".git").exists(), "サブフォルダに偽の .git を作らない")
        for rel in ("004_comp/.tsumugi/config.toml", "004_comp/.claude/settings.local.json",
                    "004_comp/.github/hooks/tsumugi-capture.json", "004_comp/.github/skills/tsumugi-distill/SKILL.md"):
            self.assertTrue(self.ignored(rel), rel)
        self.assertFalse(self.ignored("other/.claude/settings.local.json"), "このプロジェクトに限って除外する")
        exclude = (self.repo / ".git" / "info" / "exclude").read_text(encoding="utf-8")
        self.assertIn("/004_comp/.tsumugi/", exclude)
        self.assertIn(str(self.sub.resolve()), paths.load_registry())
        self.assertEqual(subprocess.run(["git", "status", "--porcelain"], cwd=self.repo, capture_output=True,
                                        text=True).stdout.strip(), "?? 004_comp/", "src/ 以外は除外されている")

    def test_root_project_keeps_its_unanchored_excludes(self) -> None:
        from tsumugi import hooks

        hooks.ensure_excludes(self.repo)
        exclude = (self.repo / ".git" / "info" / "exclude").read_text(encoding="utf-8")
        self.assertIn("\n.tsumugi/\n", exclude)

    def test_no_git_repository_means_no_excludes_and_no_git_dir(self) -> None:
        from tsumugi import hooks

        plain = self.tmp / "plain"
        plain.mkdir()
        hooks.ensure_excludes(plain)
        self.assertFalse((plain / ".git").exists())

    def test_capture_inside_the_subproject_is_filed_under_it(self) -> None:
        from tsumugi import paths
        from tsumugi.ingest import ingest_all
        from tsumugi.store import Store

        paths.register_repo(self.repo)
        paths.register_repo(self.sub)
        self.feed([("UserPromptSubmit", {"hook_event_name": "UserPromptSubmit", "session_id": "s1",
                                         "cwd": str(self.sub / "src"), "prompt": "サブフォルダで作業"})])
        store = Store()
        ingest_all(store)
        self.assertEqual(store.count_events(str(self.sub.resolve())), 1)
        self.assertEqual(store.count_events(str(self.repo)), 0)

    def test_doctor_accepts_a_subproject(self) -> None:
        self.run_cli("init", "--no-hooks", "--repo", str(self.sub))
        out = self.run_cli("doctor", "--repo", str(self.sub))
        self.assertIn("[PASS] Git:", out)
        self.assertIn("004_comp", out)
        self.assertIn("[PASS] 一時環境", self.run_cli("doctor", "--self-test", "--repo", str(self.sub)))

    def test_excludes_literal_project_name_and_linked_worktree(self) -> None:
        linked = self.tmp / "linked"
        self.git(self.repo, "worktree", "add", "--detach", str(linked))
        sub = linked / "comp[1]"
        sub.mkdir()
        self.run_cli("init", "--claude", "--repo", str(sub))
        self.assertTrue(self.ignored("comp[1]/.tsumugi/config.toml"))
        self.assertTrue(self.ignored("comp[1]/.github/hooks/tsumugi-capture.json"))
        self.assertFalse(self.ignored("comp1/.tsumugi/config.toml"))
        self.assertEqual(self.git(linked, "status", "--porcelain"), "")

    def test_pr_base_cannot_redirect_project_directory(self) -> None:
        from tsumugi.gitops import open_proposal_pr

        outside = self.tmp / "outside"
        outside.mkdir()
        link = self.repo / "other"
        link.symlink_to(outside, target_is_directory=True)
        self.git(self.repo, "add", "other")
        self.git(self.repo, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-m", "base")
        link.unlink()
        link.mkdir()
        with self.assertRaisesRegex(ValueError, "symlink"):
            open_proposal_pr(link, {".github/instructions/x.instructions.md": "hi\n"}, "t", "b")
        self.assertFalse((outside / ".github").exists())
        self.assertEqual(self.git(self.repo, "worktree", "list").count("\n"), 0)

    def test_pr_branch_puts_files_under_the_subproject(self) -> None:
        from tsumugi.gitops import open_proposal_pr

        result = open_proposal_pr(self.sub, {".github/instructions/x.instructions.md": "hi\n"}, "t", "b")
        names = subprocess.run(["git", "show", "--name-only", "--format=", result["branch"]], cwd=self.repo,
                               capture_output=True, text=True, check=True).stdout.split()
        self.assertEqual(names, ["004_comp/.github/instructions/x.instructions.md"])
