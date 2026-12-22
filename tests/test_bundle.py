"""Synthetic owner and signed main, no host vault."""
import argparse
import os
from unittest.mock import patch

from tests.test_end_to_end import WorkflowCase
from whyweft import bundle, store, vcs
from whyweft.common import artifact_digest, artifact_loads, dump


class Bundle(WorkflowCase):
    def setUp(self):
        super().setUp()
        self.parser = argparse.ArgumentParser()
        bundle.commands(self.parser.add_subparsers())
        self.selection = self.root / 'selection'
        self.out = self.root / 'bundle'
        self.item = dict(id='d17', revision=1)

    def export(self, *items, scope='orders'):
        self.selection.write_text(dump(items))
        args = self.parser.parse_args(['export-bundle', '--scope', scope,
                                       '--selection', str(self.selection), '--out', str(self.out)])
        return args.handler(self.home, args)

    def verify(self, *options):
        args = self.parser.parse_args(['verify-bundle', str(self.out), *options])
        self.assertTrue(args.unlocked)
        return args.handler(None, args)

    def test_cli_external_digest_and_no_vault(self):
        self.create()
        self.selection.write_text(dump([self.item]))
        result = self.cli('export-bundle', '--scope', 'orders', '--selection', self.selection,
                          '--out', self.out)
        self.assertEqual(self.out.stat().st_mode & 0o777, 0o600)
        self.home = self.root / 'absent'
        with patch.dict(os.environ, WHYWEFT_OWNER_KEY=''):
            self.assertTrue(self.cli('verify-bundle', self.out, '--expected', result['digest'])['matched'])
            self.cli('verify-bundle', self.out, '--expected', 'f' * 64, fail=True)
            self.assertFalse(self.home.exists())

    def test_stale_remote_and_withdrawn_card(self):
        self.create()
        state = vcs._state(self.home)
        with patch.object(vcs, '_state', return_value=dict(state, url='unavailable')):
            with self.assertRaises(ValueError):
                self.export(self.item)
        self.assertFalse(self.out.exists())
        store.owner_change(self.home, 'withdraw', 'd17')
        with self.assertRaises(ValueError):
            self.export(dict(self.item, revision=2))

    def test_minimal_pinned_export_and_offline_verification(self):
        self.create()
        self.create('other')
        item = self.item | dict(summary='已核对')
        with patch.object(store, 'records', side_effect=AssertionError), \
                patch.object(store, 'snapshot', side_effect=AssertionError), \
                patch.object(vcs, 'read_blobs_at', wraps=vcs.read_blobs_at) as reads:
            digest = self.export(item)['digest']
            paths = [p for call in reads.call_args_list for p in call.args[2]]
            self.assertEqual(len(paths), 1)
            self.assertTrue(paths[0].endswith('__d17.md'))
        body = dict(version=1, scope='orders', items=[item])
        self.assertEqual(digest, artifact_digest('bundle', body))
        raw = self.out.read_text()
        self.assertEqual(artifact_loads(raw), dict(body, digest=digest))
        with patch.dict(os.environ, WHYWEFT_OWNER_KEY=''):
            self.assertIsNone(self.verify()['matched'])
            self.assertTrue(self.verify('--expected', digest)['matched'])
            with self.assertRaises(ValueError):
                self.verify('--expected', '0' * 64)
            with self.assertRaises(ValueError):
                self.export(item)
        with self.assertRaises(FileExistsError):
            self.export(item)
        self.assertEqual(self.out.read_text(), raw)

    def test_filename_delimiters_and_tamper(self):
        self.create('a__b', title='test__title_')
        self.create('b', title='another')
        self.export(dict(id='a__b', revision=1), dict(id='b', revision=1))
        raw = self.out.read_text()
        for changed in (raw.replace('orders', 'other'),
                        raw.replace('"version":1', '"version":1,"version":1'),
                        raw.replace('"version":1', '"version":true'),
                        raw.replace('"version":1', '"version":1,"extra":true'),
                        raw + ' ' * 65536):
            self.out.write_text(changed)
            with self.assertRaises(ValueError):
                self.verify()

    def test_interrupted_publication_leaves_no_file(self):
        self.create()
        with patch.object(os, 'link', side_effect=OSError), self.assertRaises(OSError):
            self.export(self.item)
        self.assertFalse(self.out.exists())
        self.assertFalse(list(self.root.glob('.whyweft-bundle-*')))

    def test_scope_dependency_expiry_and_pending(self):
        self.create()
        self.create('child', depends_on=['d17@1'])
        self.create('expired', valid_until=store.now())
        pending = self.call('submit', **self.work)['id']
        store.owner_change(self.home, 'edit', 'd17', dict(title='updated'))
        for cid in ('d17', 'child', 'expired', pending, 'absent'):
            with self.subTest(cid=cid), self.assertRaises(ValueError):
                self.export(dict(id=cid, revision=1))
        with self.assertRaises(ValueError):
            self.export(dict(id='d17', revision=2), scope='global')
        self.assertFalse(self.out.exists())

    def test_approved_proposal_requires_live_evidence(self):
        pid = self.call('submit', **self.work)['id']
        cid, = store.decide(self.home, pid, 'approve')['ids']
        item = dict(id=cid, revision=1)
        with patch.object(vcs, '_heads', return_value={}), self.assertRaises(ValueError):
            self.export(item)
        self.export(item)
        self.assertNotIn(self.work['body'], self.out.read_text())

    def test_reject_even_redigested_invalid_schema(self):
        a = self.item
        for items in ([], [a, a], [a, dict(a, id='a')], [dict(a, revision=True)],
                      [dict(a, body='no')], [dict(a, summary='password=example')],
                      [dict(a, summary='x' * 241)], [dict(a, id=str(i).zfill(3)) for i in range(101)]):
            body = dict(version=1, scope='orders', items=items)
            self.out.write_text(dump(dict(body, digest=artifact_digest('bundle', body))))
            with self.subTest(n=len(items)), self.assertRaises(ValueError):
                self.verify()
        for raw in ('{"a":1,"a":2}', ' ' * 65537, '{"version":1.0}'):
            self.out.write_text(raw)
            with self.assertRaises(ValueError):
                self.verify()

    def test_links_and_internal_paths(self):
        self.create()
        self.out.symlink_to(self.root / 'missing')
        with self.assertRaises((ValueError, OSError)):
            self.export(self.item)
        self.assertFalse(self.out.exists())
        self.out.unlink()
        self.export(self.item)
        link = self.root / 'link'
        link.symlink_to(self.out)
        self.out = link
        with self.assertRaises((ValueError, OSError)):
            self.verify()
        parent = self.root / 'parent'
        parent.symlink_to(self.root)
        self.out = parent / 'bundle'
        with self.assertRaises((ValueError, OSError)):
            self.verify()
        self.out = self.home / 'inside'
        with self.assertRaises(ValueError):
            self.export(self.item)
