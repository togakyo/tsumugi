"""history-02's stale guidance, replayed offline: does the rule health check flag a rule once upstream removes
the code it names, and only then? Uses the pinned AndroidX files; skipped when they are not cached."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / 'replay'))
import heldout
from sources import CACHE, SOURCES, read
from tsumugi.audit import run

PATH = SOURCES['media_row'][1]
# Action.java in upstream order: before the factory (history-01's parent), with it, without it (da8af548),
# then the equality change (history-02's control).
TIMELINE = [('car', 0), ('car', 1), ('media_row', 1), ('equality', 0), ('equality', 1)]
CACHED = all((CACHE / SOURCES[case][index + 2]).exists() for case, index in TIMELINE)


def git(repo, *args):
    return subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', *args], cwd=repo,
                          check=True, capture_output=True, text=True).stdout.strip()


@unittest.skipUnless(CACHED, 'pinned sources are not cached; run python evals/replay/sources.py')
class StaleGuidanceReplay(unittest.TestCase):
    def test_flagged_from_the_removal_on_and_nothing_else(self):
        guidance = heldout.guidance()
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            git(repo, 'init', '-q', '-b', 'main')
            (repo / PATH).parent.mkdir(parents=True)
            (repo / '.claude/rules').mkdir(parents=True)
            seen = []
            for step, (case, index) in enumerate(TIMELINE):
                (repo / PATH).write_text(read(case, index))
                if step == 0:  # history-01 gave the rules for the task that adds the factory
                    (repo / '.claude/rules/tsumugi-car.md').write_text(guidance['tsumugi'])
                    (repo / 'AGENTS.md').write_text(guidance['review'] + '\n')
                git(repo, 'add', '-A')
                git(repo, 'commit', '-qm', SOURCES[case][index + 2])
                found = [f for f in run(repo)['findings'] if f['kind'] == 'stale_name']
                seen.append([(f['name'], f['places'], git(repo, 'log', '-1', '--format=%s', f['removed_in']))
                             for f in found])
        removal = ('create<Name>ActionBuilder', ['AGENTS.md:1', '.claude/rules/tsumugi-car.md:5'],
                   SOURCES['media_row'][3])
        self.assertEqual(seen, [[], [], [removal], [removal], [removal]])


if __name__ == '__main__':
    unittest.main()
