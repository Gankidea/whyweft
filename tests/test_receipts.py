"""Mobile inbox/outbox with a disposable owner, repository and signer."""
import subprocess
from unittest.mock import Mock

from tests import test_end_to_end
from whyweft import receipts, store
from whyweft.common import dump, read


class MobileReview(test_end_to_end.WorkflowCase):
    def request(self, name, action, ids):
        inbox = self.root / 'inbox'
        inbox.mkdir(exist_ok=True)
        (inbox / (name + '.json')).write_text(dump(dict(action=action, ids=ids)))

    def result(self, name):
        return read(self.root / 'outbox' / (name + '.json'))

    def test_verified_receipt_after_lost_ack_and_duplicate_commands(self):
        pid = self.call('submit', **self.work)['id']
        self.request('a', 'approve', [pid, pid])
        self.request('b', 'approve', [pid])

        def lost_ack(ids):
            self.assertEqual(ids, [pid])
            store.decide(self.home, pid, 'approve')
            raise subprocess.TimeoutExpired('review', 300)

        approve = Mock(side_effect=lost_ack)
        receipts.process(self.home, self.root, approve)
        approve.assert_called_once_with([pid])
        self.assertEqual(read(self.root / 'queue.json')['pending'], [])
        self.assertFalse((self.root / 'proposals' / (pid + '.json')).exists())
        before = self.result('a')
        self.assertFalse(before['results'][0]['already_approved'])
        self.assertTrue(self.result('b')['results'][0]['already_approved'])
        for name in ('a', 'b'):
            result = self.result(name)
            self.assertEqual((result['status'], result['remaining']), ('approved', 0))
            row, = result['results']
            self.assertEqual((row['id'], row['effective'], row['revision']), (pid, True, 1))
            self.assertEqual(self.call('read', id=row['card_id'], revision=1)['body'], self.work['body'])
            self.assertNotIn(self.work['body'], dump(result))
        # Remote push lost the acknowledgment, but the signed decision survives.
        (self.root / 'outbox/a.json').unlink()
        self.request('c', 'approve', [pid])
        receipts.process(self.home, self.root, approve)
        approve.assert_called_once()
        self.assertTrue(self.result('a')['results'][0]['already_approved'])
        self.assertEqual(self.result('c')['status'], before['status'])

    def test_read_only_and_mixed_batch(self):
        rejected = self.call('submit', **self.work)['id']
        store.decide(self.home, rejected, 'reject')
        held = self.call('submit', **(self.work | {'task':'late'}))['id']
        pending = self.call('submit', **(self.work | {'subject':'other'}))['id']
        ids = [rejected, held, 'p_'+'0'*32, pending]
        self.request('check', 'status', ids)
        self.request('.draft', 'approve', [pending])
        self.request('bad', 'approve', [pending, 'p_'+'/'*32])
        self.request('bad2', 'reject', [pending])
        approve = Mock()
        receipts.process(self.home, self.root, approve)
        approve.assert_not_called()
        self.assertEqual([r['status'] for r in self.result('check')['results']],
                         ['rejected', 'held', 'unknown', 'pending'])
        self.assertEqual(self.result('bad')['status'], 'error')
        self.assertEqual(self.result('bad2')['status'], 'error')
        self.assertEqual(read(self.root / 'queue.json')['pending'][0]['id'], pending)
        self.assertTrue((self.root / 'proposals' / (pending+'.json')).exists())
        self.request('mixed', 'approve', ids)
        receipts.process(self.home, self.root, approve)
        approve.assert_not_called()
        self.assertFalse((self.root/'outbox/.draft.json').exists())
        self.assertEqual(self.result('mixed')['results'][-1]['status'], 'pending')
        self.assertIn('未执行', self.result('mixed')['results'][-1]['detail'])
        self.request('selected', 'approve', [pending])
        approve.side_effect = lambda batch: store.decide(self.home, batch[0], 'approve')
        receipts.process(self.home, self.root, approve)
        approve.assert_called_once_with([pending])
        self.assertEqual(self.result('mixed')['status'], 'partial')
        self.assertEqual(self.result('selected')['status'], 'approved')
        self.assertEqual(self.result('check')['results'][-1]['status'], 'pending')
        self.assertFalse((self.root / 'proposals' / (pending+'.json')).exists())

    def test_competing_revisions_and_later_edit(self):
        self.create()
        ids = [self.call('submit', **dict(self.work, task=t, target='d17', base=1))['id']
               for t in ('a', 'b')]
        self.request('a', 'approve', ids)
        def partial(batch):
            store.decide(self.home, batch[0], 'approve')
            raise subprocess.CalledProcessError(1, 'review', stderr='private message')
        receipts.process(self.home, self.root, partial)
        result = self.result('a')
        self.assertNotIn('private message', dump(result))
        first, second = result['results']
        self.assertEqual((first['status'], first['card_id'], first['revision']), ('approved','d17',2))
        self.assertEqual(second['status'], 'held')
        store.owner_change(self.home, 'edit', 'd17', {'body':'更新'})
        self.request('b', 'approve', ids)
        receipts.process(self.home, self.root, self.fail)
        self.assertEqual(self.result('b')['results'][0]['status'], 'superseded')

    def test_remote_signature_before_sync_and_later_dependency_loss(self):
        remote = self.root/'remote.git'
        subprocess.run(['git','init','-q','--bare',str(remote)], check=True)
        self.create()
        self.cli('remote', str(remote))
        self.cli('sync')
        pid = self.call('submit', **dict(self.work, depends_on=['d17@1']))['id']
        self.cli('sync')
        self.request('first', 'approve', [pid])
        receipts.process(self.home, self.root, lambda ids: store.decide(self.home, ids[0], 'approve'))
        first = self.result('first')['results'][0]
        self.assertEqual(first['status'], 'sync_pending')
        self.assertIsNone(first['effective'])
        self.cli('sync')
        self.request('second', 'status', [pid])
        receipts.process(self.home, self.root, self.fail)
        self.assertTrue(self.result('second')['results'][0]['effective'])
        store.owner_change(self.home, 'withdraw', 'd17')
        self.cli('sync')
        self.request('third', 'approve', [pid])
        receipts.process(self.home, self.root, self.fail)
        last = self.result('third')['results'][0]
        self.assertEqual((last['status'], last['effective']), ('inactive', False))

    def test_failed_attempt_does_not_get_replayed_or_claim_success(self):
        pid = self.call('submit', **self.work)['id']
        self.request('one', 'approve', [pid])
        self.request('two', 'approve', [pid])
        approve = Mock(side_effect=subprocess.TimeoutExpired('review', 300))
        receipts.process(self.home, self.root, approve)
        receipts.process(self.home, self.root, approve)
        approve.assert_called_once_with([pid])
        self.assertEqual(self.result('one')['status'], 'pending')
        self.assertEqual(self.result('two')['remaining'], 1)
        self.assertFalse(self.result('two')['results'][0]['effective'])

    def test_approved_is_not_effective_after_withdrawal_or_expiry(self):
        first = self.call('submit', **self.work)['id']
        second = self.call('submit', **dict(self.work, task='expired', valid_until='2021-01-01'))['id']
        cid = store.decide(self.home, first, 'approve')['ids'][0]
        store.decide(self.home, second, 'approve')
        store.owner_change(self.home, 'withdraw', cid)
        self.request('later', 'approve', [first, second])
        receipts.process(self.home, self.root, self.fail)
        rows = self.result('later')['results']
        self.assertEqual([r['status'] for r in rows], ['revoked', 'inactive'])
        self.assertTrue(all(r['decision']=='approve' and not r['effective'] for r in rows))
