"""The audit continuity replay needs no network access in CI."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

import review_continuity as study


class ReviewContinuityTest(unittest.TestCase):
    def test_replay_uses_pinned_blobs_and_excludes_duplicate_lines(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)

            def git(*args):
                return subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=test@example.invalid', *args],
                                      cwd=repo, capture_output=True, check=True, text=True).stdout.strip()

            git('init', '-q')
            text = '# Build\n- Always use oldFactory()\n- Call otherMethod()\n- Call otherMethod()\n'
            for i, version in enumerate((text, 'Intro\n' + text, text.replace('Build', 'Examples'))):
                (repo / 'AGENTS.md').write_text(version)
                git('add', 'AGENTS.md')
                git('commit', '-qm', str(i))
            self.assertEqual(study.replay(repo, 'HEAD^'), dict(edits=1, shared=1, shifted=1, retained=1))
            self.assertEqual(study.replay(repo, 'HEAD'), dict(edits=2, shared=2, shifted=2, retained=1))

    def test_published_sample_and_controls(self):
        rows = json.loads((study.ROOT / 'docs/review-continuity-evidence.json').read_text())
        self.assertEqual([r['repo'] for r in rows], [p.name for p, _, _ in study.sources()])
        self.assertEqual(len({r['repo'] for r in rows}), 82)
        self.assertEqual(sum('audit' in r for r in rows), 22)
        for r in rows:
            h = r['history']
            self.assertLessEqual(h.get('retained', 0), h.get('shifted', 0))
            self.assertLessEqual(h.get('shifted', 0), h.get('shared', 0))
            a = r.get('audit', {})
            self.assertEqual(a.get('wrong', 0), 0)
            self.assertEqual(a.get('wrong_scope', 0), 0)
            self.assertEqual(a.get('preserved', 0), a.get('occurrences', 0))
        self.assertEqual(sum(r.get('audit', {}).get('occurrences', 0) for r in rows), 28)
        self.assertEqual(sum(r.get('audit', {}).get('frontmatter', 0) for r in rows), 9)
