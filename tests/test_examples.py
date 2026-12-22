import io
import json
from contextlib import redirect_stdout

from helpers import TsumugiTestCase
from tsumugi.actions import perform
from tsumugi.cli import main
from tsumugi.examples import transfer, trend
from tsumugi.pipeline import save_proposals
from tsumugi.proposals import Proposal
from tsumugi.service import ProjectIndex, ReadService


class ExamplesTest(TsumugiTestCase):
    def setUp(self):
        super().setUp()
        self.other = self.make_repo(self.tmp / 'another repo')
        self.register()
        self.register(self.other)
        self.index = ProjectIndex()
        self.source = next(k for k, v in self.index.roots.items() if v == self.repo)
        self.service = ReadService(self.repo)
        self.p = Proposal('instruction', 'Run tests', 'run-tests', '- Run tests <!-- confidential -->',
                          rationale='confidential', evidence=['confidential'], apply_to='src/**')
        save_proposals(self.repo, [self.p], 'heuristic')
        self.rev = self.service.show(self.p.id)['revision']

    def deploy(self):
        perform(self.service, 'accept', self.p.id, self.rev)
        return perform(self.service, 'apply', self.p.id, self.rev)['deployment']

    def preview(self, token=None):
        return transfer(self.index, self.source, self.p.id, self.other, token)

    def cli(self, *args):
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(['examples', '--json', *args]), 0)
        return json.loads(out.getvalue())

    def test_share_pending_only(self):
        self.assertFalse(self.cli())
        self.deploy()
        row, = self.cli()
        self.assertNotIn('confidential', str(row))
        args = [*row['preview'].split()[2:], '--repo', str(self.other)]
        data = self.cli(*args)
        self.assertFalse((self.other / '.tsumugi/proposals.json').exists())
        self.assertNotIn('confidential', str(data))
        self.assertTrue(self.cli(*args, '--add', data['token'])['added'])
        target = ReadService(self.other)
        item, = target.list()
        self.assertEqual(item['review_status'], 'pending')
        self.assertFalse(item['existing'])
        self.assertEqual(item['revision'], self.preview_revision(data))
        with self.assertRaises(ValueError):
            self.preview(data['token'])

    def preview_revision(self, data):
        from tsumugi.lifecycle import revision
        from tsumugi.config import load_config
        return revision(Proposal(**data['proposal']), load_config(self.other))

    def test_stale_and_rollback(self):
        op = self.deploy()
        token = self.preview()['token']
        path = save_proposals(self.other, [Proposal('skill', 'Other', 'other', 'Other task')], 'manual')
        raw = path.read_bytes()
        with self.assertRaises(ValueError):
            self.preview(token)
        self.assertEqual(path.read_bytes(), raw)
        perform(self.service, 'undo', op, '')
        self.assertFalse(self.cli())
        with self.assertRaises(ValueError):
            self.preview(token)

    def test_restrict_scope_and_drift(self):
        self.deploy()
        for repo in [self.repo, self.make_repo(self.tmp / 'outside')]:
            with self.assertRaises(ValueError):
                transfer(self.index, self.source, self.p.id, repo)
        (self.repo / self.preview()['targets'][0]).write_text('manual edit')
        self.assertFalse(self.cli())

    def test_rule_conflict_and_preserve_existing(self):
        self.deploy()
        path = save_proposals(self.other, [Proposal('skill', 'Other', 'other', 'Other task')], 'manual')
        doc = json.loads(path.read_text())
        doc['custom'] = 7
        path.write_text(json.dumps(doc))
        token = self.preview()['token']
        (self.other / 'AGENTS.md').write_text('Never run tests')
        with self.assertRaises(ValueError):
            self.preview(token)
        preview = self.preview()
        self.assertEqual(preview['matches'][0]['kind'], '矛盾候補')
        self.preview(preview['token'])
        updated = json.loads(path.read_text())
        self.assertEqual(updated['custom'], 7)
        self.assertEqual(updated['proposals'][:-1], doc['proposals'])

    def test_batch_not_attributed_to_one_proposal(self):
        from tsumugi.lifecycle import write_batch
        from tsumugi.render import render
        perform(self.service, 'accept', self.p.id, self.rev)
        with self.service.snapshot() as (store, cfg):
            files = render(self.p, cfg)
            owners = {rel: (self.p.fingerprint(), self.rev) for rel in files}
            files['another.md'] = 'other'
            owners['another.md'] = ('other', 'revision')
            write_batch(store, self.repo, files, owners)
            store.upsert_proposal(self.p.fingerprint(), self.p.id, str(self.repo), self.p.kind, self.p.title, 'applied')
        self.assertIn('個別測定なし', self.cli()[0]['trend'])

    def test_trend(self):
        m = dict(before=dict(verified=1, edited=3, failures=2, calls=10),
                 after=dict(verified=2, edited=3, failures=1, calls=10))
        self.assertIn('改善傾向', trend(m))
        m['after']['failures'] = 3
        self.assertIn('改善未確認', trend(m))
        m['after'].update(edited=2, calls=9)
        self.assertIn('データ不足', trend(m))

    def test_trend_prefers_the_proposals_own_recurrence(self):
        from unittest.mock import patch
        self.deploy()
        side = lambda count: dict(count=count, base=10, unit='prompts', sessions=3)
        own = dict(deployment='d', ts=0, seconds=0, proposal=self.p.id, title='', kind='instruction',
                   signal='correction', verdict='improving', before=side(4), after=side(1))
        with patch('tsumugi.recurrence.measure', return_value=[own]):
            row, = self.cli()
        self.assertEqual(row['trend'], '改善傾向 · 同じ指摘 4/10 プロンプト → 1/10 プロンプト')
        self.assertEqual(row['recurrence']['verdict'], 'improving')
        row, = self.cli()  # no signal basis recorded: overall rates around the deployment, as before
        self.assertNotIn('recurrence', row)
        self.assertTrue(row['trend'].startswith('データ不足 · 検証 0/0'))
