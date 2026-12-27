"""Independent owner recovery using only throwaway identities."""
import os
import subprocess
from unittest.mock import patch

from tests.test_end_to_end import WorkflowCase
from whyweft import recovery, store, vcs
from types import SimpleNamespace


class Recovery(WorkflowCase):
    def setUp(self):
        super().setUp()
        self.new = self.root / 'new'
        self.dest = self.root / 'restored'
        subprocess.run(['ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-f', self.new], check=True)

    def recover(self, *args, fail=False):
        return self.cli('recover-owner', str(self.dest), '--device', 'fresh',
                        '--new-key', str(self.new), *args, fail=fail)

    def test_fork_preserves_proofs_without_the_old_key(self):
        pid = self.call('submit', **self.work)['id']
        store.synchronize(self.home)
        store.decide(self.home, pid, 'approve')
        before = vcs._heads(self.home)
        cards = store.snapshot(self.home)[0]
        self.key.rename(self.root / 'offline')
        plan = self.recover()
        self.assertFalse(self.dest.exists())
        result = self.recover('--apply', plan['review'])
        self.assertTrue(result['applied'])
        self.assertEqual(vcs._heads(self.home), before)
        self.assertEqual(store.snapshot(self.dest)[0], cards)
        self.assertNotIn('url', vcs._state(self.dest))
        self.assertIn('cut', vcs._trust(self.dest)['devices']['mac'])
        vcs.check_writer(self.dest, 'claude')
        self.assertEqual(vcs.changed_paths(self.dest, before['main'], result['main']), [('M', vcs.TRUST)])
        with patch.dict(os.environ, WHYWEFT_OWNER_KEY=str(self.new)):
            self.assertEqual(vcs.require_owner(self.dest), self.new)
            vcs.append(self.dest, {'tool':'claude', 'id':'after'})
            self.assertEqual(len(list(vcs.events(self.dest))), 2)
        with self.assertRaisesRegex(ValueError, 'recovery'):
            vcs._sync_main(self.dest, vcs._state(self.dest), before)

    def test_stale_review_unflushed_and_nonempty_target(self):
        plan = self.recover()
        self.create()
        self.recover('--apply', plan['review'], fail=True)
        self.assertFalse(self.dest.exists())
        self.call('submit', **dict(self.work, subject='other/topic'))
        self.recover(fail=True)
        store.synchronize(self.home)
        self.dest.mkdir()
        self.recover(fail=True)
        self.assertFalse(list(self.dest.iterdir()))

    def test_key_and_destination_boundaries(self):
        self.dest = self.home / 'nested'
        self.recover(fail=True)
        self.dest = self.root / 'new-home'
        self.new = self.key
        self.recover(fail=True)
        self.new = vcs._dir(self.home) / 'device'
        self.recover(fail=True)
        self.assertFalse(self.dest.exists())

    def test_rejoin_checks_both_signatures_and_preserves_remote_isolation(self):
        result = self.recover('--apply', self.recover()['review'])
        remote = self.root / 'empty.git'
        subprocess.run(['git', 'init', '-q', '--bare', remote], check=True)
        peer = self.root / 'peer'
        device = vcs._device_key(peer, 'peer')
        with patch.dict(os.environ, WHYWEFT_OWNER_KEY=str(self.new)):
            vcs._change(self.dest, SimpleNamespace(vcs_op='trust', name='peer',
                        pubkey=device['public_key'], tools=['codex']))
            vcs._remote(self.dest, SimpleNamespace(url=str(remote)))
            vcs.sync(self.dest)
        args = SimpleNamespace(url=str(remote), owner_pubkey=str(self.new)+'.pub',
                               pin=vcs.head(self.dest), recovered=False)
        with self.assertRaises(ValueError):
            vcs._join(peer, args)
        args.recovered = True
        args.owner_pubkey = str(self.key)+'.pub'
        with self.assertRaises(ValueError):
            vcs._join(peer, args)
        args.owner_pubkey = str(self.new)+'.pub'
        vcs._join(peer, args)
        self.assertEqual(vcs.head(peer), args.pin)
        self.assertTrue(vcs._ancestor(peer, result['main'], args.pin))

    def test_failure_never_replaces_source(self):
        before = vcs.head(self.home)
        args = SimpleNamespace(new_key=self.new, destination=self.dest, device='fresh',
                               apply=self.recover()['review'])
        with patch.object(vcs, '_sign_commit', side_effect=ValueError('cancelled')):
            with self.assertRaisesRegex(ValueError, 'cancelled'):
                recovery.recover(self.home, args)
        self.assertFalse(self.dest.exists())
        self.assertEqual(vcs.head(self.home), before)
        vcs.verify(self.home)
