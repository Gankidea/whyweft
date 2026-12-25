"""Mobile inbox/outbox with a disposable owner, repository and signer."""
import os
import subprocess
from unittest.mock import Mock, patch

from tests import test_end_to_end
from whyweft import receipts, store, vcs
from whyweft.common import dump, read


class MobileReview(test_end_to_end.WorkflowCase):
    def request(self, name, action, ids, root=None):
        inbox = (root or self.root) / 'inbox'
        inbox.mkdir(parents=True, exist_ok=True)
        (inbox / (name + '.json')).write_text(dump(dict(action=action, ids=ids)))

    def result(self, name, root=None):
        return read((root or self.root) / 'outbox' / (name + '.json'))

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

    def test_stale_sync_status_and_recovery_after_refresh(self):
        remote = self.root / 'remote-stale.git'
        subprocess.run(['git', 'init', '-q', '--bare', str(remote)], check=True)
        self.cli('remote', str(remote))
        self.cli('sync')
        pid = self.call('submit', **self.work)['id']
        self.cli('sync')
        self.cli('approve', pid)
        self.cli('sync')
        head = vcs.head(self.home)
        marker = self.home / 'Workspace/last-sync.json'
        # Remote head matches, but last sync is older than 24 hours.
        marker.write_text(dump({'at': '2022-01-01T00:00:00+00:00', 'main': head}))
        self.request('check-stale', 'status', [pid])
        self.request('repeat-approve', 'approve', [pid])
        receipts.process(self.home, self.root, self.fail)
        for name in ('check-stale', 'repeat-approve'):
            row, = self.result(name)['results']
            self.assertEqual(row['status'], 'stale_sync')
            self.assertIsNone(row['effective'])
            self.assertEqual(row['decision'], 'approve')
            self.assertTrue(row['already_approved'])
            self.assertIn('24 小时', row['detail'])
            self.assertIn('status', row['detail'])
        # Missing timestamp on matching main is also treated as stale_sync.
        marker.write_text(dump({'main': head}))
        self.request('check-missing-at', 'status', [pid])
        receipts.process(self.home, self.root, self.fail)
        missing_row, = self.result('check-missing-at')['results']
        self.assertEqual(missing_row['status'], 'stale_sync')
        self.assertIsNone(missing_row['effective'])
        # Refreshing sync restores approved / effective=True.
        self.cli('sync')
        self.request('check-fresh', 'status', [pid])
        receipts.process(self.home, self.root, self.fail)
        fresh, = self.result('check-fresh')['results']
        self.assertEqual((fresh['status'], fresh['effective']), ('approved', True))

    def test_controlled_reject_idempotency_queue_and_mixed_batch_guards(self):
        approved = self.call('submit', **(self.work | {'subject': 'keep/approved'}))['id']
        store.decide(self.home, approved, 'approve')
        base_rej = self.call('submit', **(self.work | {'subject': 'topic/base'}))['id']
        derived = self.call('submit', **(self.work | {'subject': 'topic/derived', 'derived_from': [base_rej]}))['id']
        unrelated = self.call('submit', **(self.work | {'subject': 'topic/unrelated'}))['id']
        extra = self.call('submit', **(self.work | {'subject': 'topic/extra'}))['id']

        # Default process without reject handler refuses reject requests.
        self.request('disabled-rej', 'reject', [base_rej])
        approve_mock = Mock()
        summary = receipts.process(self.home, self.root, approve_mock)
        approve_mock.assert_not_called()
        self.assertEqual(self.result('disabled-rej')['status'], 'error')
        self.assertEqual(summary['errors'], ['disabled-rej.json'])

        # Reject-only handler refuses approve requests and handles duplicate/lost-ack reject idempotently.
        self.request('disabled-app', 'approve', [unrelated])
        self.request('rej-a', 'reject', [base_rej, base_rej])
        self.request('rej-b', 'reject', [base_rej])

        def lost_reject_ack(ids):
            self.assertEqual(ids, [base_rej])
            store.decide(self.home, base_rej, 'reject')
            raise subprocess.TimeoutExpired('reject', 300)

        reject_mock = Mock(side_effect=lost_reject_ack)
        receipts.process(self.home, self.root, approve=None, reject=reject_mock)
        reject_mock.assert_called_once_with([base_rej])
        self.assertEqual(self.result('disabled-app')['status'], 'error')
        row_a, = self.result('rej-a')['results']
        row_b, = self.result('rej-b')['results']
        self.assertEqual((row_a['status'], row_a['effective'], row_a['decision'], row_a['already_rejected']),
                         ('rejected', False, 'reject', False))
        self.assertEqual((row_b['status'], row_b['effective'], row_b['decision'], row_b['already_rejected']),
                         ('rejected', False, 'reject', True))
        # Derived proposal moved to held; neither base_rej nor derived remains in published queue.
        queue_ids = [item['id'] for item in read(self.root / 'queue.json')['pending']]
        self.assertEqual(set(queue_ids), {unrelated, extra})
        self.assertFalse((self.root / 'proposals' / (base_rej + '.json')).exists())
        self.assertFalse((self.root / 'proposals' / (derived + '.json')).exists())

        # Lost outbox & duplicate reject do not invoke reject callback again.
        (self.root / 'outbox/rej-a.json').unlink()
        self.request('rej-c', 'reject', [base_rej])
        receipts.process(self.home, self.root, approve=None, reject=reject_mock)
        reject_mock.assert_called_once()
        self.assertTrue(self.result('rej-a')['results'][0]['already_rejected'])
        self.assertTrue(self.result('rej-c')['results'][0]['already_rejected'])

        # Mixed reject batches containing approved, held, or unknown IDs are blocked without side effects.
        for name, bad_id in (('mix-approved', approved), ('mix-held', derived), ('mix-unknown', 'p_' + '0' * 32)):
            self.request(name, 'reject', [bad_id, unrelated])
        guard_reject = Mock()
        receipts.process(self.home, self.root, approve=None, reject=guard_reject)
        guard_reject.assert_not_called()
        self.assertEqual(self.result('mix-approved')['results'][0]['status'], 'approved')
        self.assertEqual(self.result('mix-held')['results'][0]['status'], 'held')
        self.assertEqual(self.result('mix-unknown')['results'][0]['status'], 'unknown')
        for name in ('mix-approved', 'mix-held', 'mix-unknown'):
            pending_row = self.result(name)['results'][1]
            self.assertEqual(pending_row['status'], 'pending')
            self.assertIn('未执行', pending_row['detail'])

        # Resuming a reject batch with an earlier rejected item skips the rejected one and rejects only pending.
        self.request('resume-rej', 'reject', [base_rej, unrelated])
        resume_mock = Mock(side_effect=lambda ids: [store.decide(self.home, i, 'reject') for i in ids])
        receipts.process(self.home, self.root, approve=None, reject=resume_mock)
        resume_mock.assert_called_once_with([unrelated])
        rows = self.result('resume-rej')['results']
        self.assertEqual([(r['status'], r['already_rejected']) for r in rows],
                         [('rejected', True), ('rejected', False)])

        # Status check confirms final states across all items.
        self.request('final-status', 'status', [approved, base_rej, derived, unrelated, extra])
        receipts.process(self.home, self.root, approve=None, reject=None)
        self.assertEqual([r['status'] for r in self.result('final-status')['results']],
                         ['approved', 'rejected', 'held', 'rejected', 'pending'])

    def test_remote_reject_sync_pending_and_failed_conflict_guards(self):
        remote = self.root / 'remote-rej.git'
        subprocess.run(['git', 'init', '-q', '--bare', str(remote)], check=True)
        self.cli('remote', str(remote))
        self.cli('sync')
        pid = self.call('submit', **(self.work | {'subject': 'remote/rej'}))['id']
        conflict_pid = self.call('submit', **(self.work | {'subject': 'remote/conflict'}))['id']
        self.cli('sync')

        # Remote reject before sync reports sync_pending, then rejected after sync.
        self.request('rem-rej', 'reject', [pid])
        receipts.process(self.home, self.root, approve=None,
                         reject=lambda ids: store.decide(self.home, ids[0], 'reject'))
        first, = self.result('rem-rej')['results']
        self.assertEqual((first['status'], first['effective'], first['decision'], first['already_rejected']),
                         ('sync_pending', None, 'reject', False))
        self.cli('sync')
        self.request('rem-status', 'status', [pid])
        receipts.process(self.home, self.root, approve=None, reject=None)
        after, = self.result('rem-status')['results']
        self.assertEqual((after['status'], after['effective'], after['decision'], after['already_rejected']),
                         ('rejected', False, 'reject', True))

        # Failed approve attempt and conflicting reject in same round do not double-run.
        self.request('z1-app', 'approve', [conflict_pid])
        self.request('z2-rej', 'reject', [conflict_pid])
        fail_app = Mock(side_effect=subprocess.TimeoutExpired('approve', 10))
        fail_rej = Mock()
        receipts.process(self.home, self.root, approve=fail_app, reject=fail_rej)
        fail_app.assert_called_once_with([conflict_pid])
        fail_rej.assert_not_called()
        self.assertEqual(self.result('z1-app')['status'], 'pending')
        self.assertIn('未执行', self.result('z2-rej')['results'][0]['detail'])

    def test_review_bridge_cli_read_only_guards_and_opt_in_apply(self):
        remote = self.root / 'remote-cli.git'
        subprocess.run(['git', 'init', '-q', '--bare', str(remote)], check=True)
        self.create()
        self.cli('remote', str(remote))
        self.cli('sync')
        p_ok = self.call('submit', **(self.work | {'subject': 'cli/approve'}))['id']
        p_rej = self.call('submit', **(self.work | {'subject': 'cli/reject'}))['id']
        p_c1 = self.call('submit', **dict(self.work, task='c1', subject='cli/comp1', target='d17', base=1))['id']
        p_c2 = self.call('submit', **dict(self.work, task='c2', subject='cli/comp2', target='d17', base=1))['id']
        self.cli('sync')

        bridge = self.root / 'bridge-cli'
        # Bridge directory inside the vault or via symlink must be rejected.
        self.cli('review-bridge', str(self.home / 'bridge-inside'), fail=True)
        self.cli('review-bridge', str(self.home), fail=True)
        link = self.root / 'bridge-link'
        link.symlink_to(bridge)
        self.cli('review-bridge', str(link), fail=True)

        self.request('s1', 'status', [p_ok, p_rej], root=bridge)
        self.request('a1', 'approve', [p_ok], root=bridge)
        self.request('r1', 'reject', [p_rej], root=bridge)
        self.request('bad', 'unknown', [p_ok], root=bridge)

        # Default CLI mode is strictly read-only, works without owner key, and defers write requests.
        with patch.dict(os.environ, WHYWEFT_OWNER_KEY=''):
            ro = self.cli('review-bridge', str(bridge))
            self.assertEqual(ro['mode'], 'read-only')
            self.assertEqual(ro['pending'], 4)
            self.assertEqual([x['file'] for x in ro['processed']], ['s1.json'])
            self.assertEqual([x['file'] for x in ro['deferred']], ['a1.json', 'r1.json'])
            self.assertEqual(ro['errors'], ['bad.json'])
            self.assertFalse((bridge / 'outbox/a1.json').exists())
            self.assertFalse((bridge / 'outbox/r1.json').exists())
            self.assertEqual(len(read(bridge / 'queue.json')['pending']), 4)
            # Opt-in --apply without owner key must fail cleanly without consuming deferred requests.
            self.cli('review-bridge', str(bridge), '--apply', 'reject', fail=True)
            self.assertFalse((bridge / 'outbox/r1.json').exists())

        # Opt-in --apply reject only signs reject and rejects unenabled approve cleanly.
        res_rej = self.cli('review-bridge', str(bridge), '--apply', 'reject')
        self.assertEqual(res_rej['mode'], 'reject')
        self.assertEqual(self.result('r1', root=bridge)['status'], 'rejected')
        self.assertFalse(self.result('r1', root=bridge)['results'][0]['effective'])
        self.assertEqual(self.result('a1', root=bridge)['status'], 'error')
        self.assertIn('未启用 approve', self.result('a1', root=bridge)['detail'])

        # Opt-in --apply approve handles normal + competing revisions and syncs between signings.
        self.request('a2', 'approve', [p_ok], root=bridge)
        self.request('comp', 'approve', [p_c1, p_c2], root=bridge)
        res_app = self.cli('review-bridge', str(bridge), '--apply', 'approve')
        self.assertEqual(res_app['mode'], 'approve')
        self.assertEqual(res_app['pending'], 0)
        ok_row, = self.result('a2', root=bridge)['results']
        self.assertEqual((ok_row['status'], ok_row['effective']), ('approved', True))
        comp_rows = self.result('comp', root=bridge)['results']
        self.assertEqual((comp_rows[0]['status'], comp_rows[0]['effective'], comp_rows[0]['revision']),
                         ('approved', True, 2))
        self.assertEqual((comp_rows[1]['status'], comp_rows[1]['effective']), ('held', False))
        self.assertEqual(read(bridge / 'queue.json')['pending'], [])

    def test_bad_inbox_files_isolated_without_blocking_valid_requests(self):
        pid = self.call('submit', **(self.work | {'subject': 'iso/ok'}))['id']
        inbox = self.root / 'inbox'
        inbox.mkdir(parents=True, exist_ok=True)
        (inbox / '01_non_utf8.json').write_bytes(b'\xff\xfe\x80\x81')
        (inbox / '02_broken.json').write_text('{"action":"approve",')
        (inbox / '03_dir.json').mkdir()
        unreadable = inbox / '04_unreadable.json'
        unreadable.write_text(dump(dict(action='status', ids=[pid])))
        os.chmod(unreadable, 0o000)
        self.addCleanup(lambda: os.chmod(unreadable, 0o600) if unreadable.exists() else None)
        target = self.root / 'ext_req.json'
        target.write_text(dump(dict(action='status', ids=[pid])))
        (inbox / '05_link.json').symlink_to(target)
        self.request('06_valid_status', 'status', [pid])
        self.request('07_valid_approve', 'approve', [pid])

        approve = Mock(side_effect=lambda ids: [store.decide(self.home, i, 'approve') for i in ids])
        summary = receipts.process(self.home, self.root, approve=approve)
        approve.assert_called_once_with([pid])

        expected_bad = ['01_non_utf8.json', '02_broken.json', '03_dir.json', '05_link.json']
        if os.geteuid() != 0:
            expected_bad.append('04_unreadable.json')
        for fname in expected_bad:
            self.assertIn(fname, summary['errors'])
            self.assertEqual(read(self.root / 'outbox' / fname)['status'], 'error')

        self.assertEqual(self.result('06_valid_status')['results'][0]['status'], 'approved')
        self.assertEqual(self.result('07_valid_approve')['status'], 'approved')
        self.assertTrue(self.result('07_valid_approve')['results'][0]['effective'])
        self.assertEqual(read(self.root / 'queue.json')['pending'], [])

    def test_partial_signed_prefix_receipts_and_queue_persisted_on_callback_exception(self):
        p1 = self.call('submit', **(self.work | {'subject': 'exc/a1'}))['id']
        p2 = self.call('submit', **(self.work | {'subject': 'exc/a2'}))['id']
        p3 = self.call('submit', **(self.work | {'subject': 'exc/a3'}))['id']
        self.request('a_batch', 'approve', [p1, p2])
        self.request('b_later', 'approve', [p3])

        def partial_approve(ids):
            self.assertEqual(ids, [p1, p2])
            store.decide(self.home, ids[0], 'approve')
            raise RuntimeError('internal signer failure on second item')

        with self.assertRaisesRegex(RuntimeError, 'internal signer failure'):
            receipts.process(self.home, self.root, approve=partial_approve)

        # Signed prefix and failed item receipt must be persisted, and queue refreshed accurately.
        res_a = self.result('a_batch')
        self.assertNotIn('internal signer failure', dump(res_a))
        self.assertEqual((res_a['status'], res_a['remaining']), ('partial', 2))
        row1, row2 = res_a['results']
        self.assertEqual((row1['id'], row1['status'], row1['effective'], row1['already_approved']),
                         (p1, 'approved', True, False))
        self.assertEqual((row2['id'], row2['status'], row2['effective']),
                         (p2, 'pending', False))
        self.assertEqual({item['id'] for item in read(self.root / 'queue.json')['pending']}, {p2, p3})
        self.assertFalse((self.root / 'proposals' / (p1 + '.json')).exists())
        self.assertTrue((self.root / 'proposals' / (p2 + '.json')).exists())
        # Unreached second request remains pending in inbox for the next checkout.
        self.assertFalse((self.root / 'outbox/b_later.json').exists())

        follow_approve = Mock(side_effect=lambda ids: [store.decide(self.home, i, 'approve') for i in ids])
        receipts.process(self.home, self.root, approve=follow_approve)
        follow_approve.assert_called_once_with([p3])
        self.assertEqual(self.result('b_later')['status'], 'approved')

        # Symmetric partial-prefix protection for reject callbacks throwing non-subprocess exceptions.
        r1 = self.call('submit', **(self.work | {'subject': 'exc/r1'}))['id']
        r2 = self.call('submit', **(self.work | {'subject': 'exc/r2'}))['id']
        self.request('r_batch', 'reject', [r1, r2])

        def partial_reject(ids):
            self.assertEqual(ids, [r1, r2])
            store.decide(self.home, ids[0], 'reject')
            raise ValueError('reject callback crashed mid-batch')

        with self.assertRaisesRegex(ValueError, 'reject callback crashed'):
            receipts.process(self.home, self.root, reject=partial_reject)

        res_r = self.result('r_batch')
        self.assertNotIn('reject callback crashed', dump(res_r))
        self.assertEqual(res_r['status'], 'partial')
        rr1, rr2 = res_r['results']
        self.assertEqual((rr1['id'], rr1['status'], rr1['effective'], rr1['already_rejected']),
                         (r1, 'rejected', False, False))
        self.assertEqual((rr2['id'], rr2['status'], rr2['effective']),
                         (r2, 'pending', False))
        self.assertEqual({item['id'] for item in read(self.root / 'queue.json')['pending']}, {p2, r2})
        self.assertFalse((self.root / 'proposals' / (r1 + '.json')).exists())

        # Retrying a new request with [r1, r2] skips already-rejected r1 and only signs r2.
        self.request('r_retry', 'reject', [r1, r2])
        retry_reject = Mock(side_effect=lambda ids: [store.decide(self.home, i, 'reject') for i in ids])
        receipts.process(self.home, self.root, reject=retry_reject)
        retry_reject.assert_called_once_with([r2])
        self.assertEqual([(r['status'], r['already_rejected']) for r in self.result('r_retry')['results']],
                         [('rejected', True), ('rejected', False)])

    def test_conflict_revision_queue_export_held_reason_reject_and_corrupt_last_sync(self):
        remote = self.root / 'remote-conflict-rev.git'
        subprocess.run(['git', 'init', '-q', '--bare', str(remote)], check=True)
        self.create()
        self.cli('remote', str(remote))
        self.cli('sync')

        # Two competing conflict=true revision proposals targeting d17@1 plus one to reject.
        p_rev1 = self.call('submit', **dict(self.work, task='rev1', subject='rev/conflict', target='d17', base=1))['id']
        p_rev2 = self.call('submit', **dict(self.work, task='rev2', subject='rev/conflict', target='d17', base=1))['id']
        p_rej = self.call('submit', **dict(self.work, task='rev3', subject='rev/reject', target='d17', base=1))['id']
        self.cli('sync')

        bridge = self.root / 'bridge-conflict'
        # A stray directory named *.json inside proposals/ must not crash cleanup.
        (bridge / 'proposals/stray.json').mkdir(parents=True)

        # Read-only preview exports target/base/conflict in queue.json consistently with proposals/*.json.
        ro = self.cli('review-bridge', str(bridge))
        self.assertEqual(ro['mode'], 'read-only')
        queue = read(bridge / 'queue.json')['pending']
        by_id = {item['id']: item for item in queue}
        self.assertEqual(set(by_id), {p_rev1, p_rev2, p_rej})
        for pid in (p_rev1, p_rev2, p_rej):
            self.assertTrue(by_id[pid]['conflict'])
            self.assertEqual(by_id[pid]['target'], 'd17')
            self.assertEqual(by_id[pid]['base'], 1)
            prop = read(bridge / 'proposals' / (pid + '.json'))
            self.assertEqual((prop['conflict'], prop['target'], prop['base']), (True, 'd17', 1))

        # Reject one conflict revision cleanly and verify status receipt.
        self.request('rej_rev', 'reject', [p_rej], root=bridge)
        self.cli('review-bridge', str(bridge), '--apply', 'reject')
        rej_row, = self.result('rej_rev', root=bridge)['results']
        self.assertEqual((rej_row['status'], rej_row['effective'], rej_row['decision']),
                         ('rejected', False, 'reject'))

        # Competing approval batch: first succeeds (v2), second becomes held with explicit stale target metadata.
        self.request('comp_rev', 'approve', [p_rev1, p_rev2], root=bridge)
        self.cli('review-bridge', str(bridge), '--apply', 'approve')
        comp_res = self.result('comp_rev', root=bridge)
        self.assertEqual(comp_res['status'], 'partial')
        first, second = comp_res['results']
        self.assertEqual((first['status'], first['effective'], first['card_id'], first['revision']),
                         ('approved', True, 'd17', 2))
        self.assertEqual((second['status'], second['effective'], second['hold'], second['target'], second['base']),
                         ('held', False, 'stale target', 'd17', 1))
        self.assertIn('基线过期', second['detail'])

        # Corrupted Workspace/last-sync.json must never crash finalize; reports sync_pending until re-synced.
        (self.home / 'Workspace/last-sync.json').write_text('{corrupt')
        self.request('status_corrupt_sync', 'status', [p_rev1, p_rev2, p_rej], root=bridge)
        self.cli('review-bridge', str(bridge))
        rows = self.result('status_corrupt_sync', root=bridge)['results']
        self.assertEqual([(r['status'], r['effective']) for r in rows],
                         [('sync_pending', None), ('held', False), ('sync_pending', None)])

        # After re-syncing, status reports exact final states across all three proposals.
        self.cli('sync')
        self.request('status_after_sync', 'status', [p_rev1, p_rev2, p_rej], root=bridge)
        self.cli('review-bridge', str(bridge))
        rows_after = self.result('status_after_sync', root=bridge)['results']
        self.assertEqual([(r['status'], r['effective']) for r in rows_after],
                         [('approved', True), ('held', False), ('rejected', False)])
