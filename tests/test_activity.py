"""Owner diagnostics use synthetic, bounded, content-free observations."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import MagicMock, patch

from whyweft import activity, bridge, doctor
from whyweft.common import dump


class ActivityTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.workspace = self.home / 'Workspace'
        self.workspace.mkdir(mode=0o700)
        self.file = self.workspace / 'agent-activity.json'
        self.pid = 'p_' + 'a' * 32

    def report(self, at=1000, proposal=None):
        return activity.report(self.home, proposal, now=at)

    def record(self, action, data, result, *, at=10, tool='codex', scope='hidden'):
        activity.record(self.home, tool, scope, action, data, result, now=at)

    def test_only_explicit_work_becomes_overdue_and_matching_success_closes_it(self):
        self.record('open', {}, {})
        self.assertEqual(self.report()['agents']['codex']['overdue'], 0)
        self.record('open', dict(task='sensitive', expect_stage='test'), {})
        self.record('open', dict(task='sensitive', expect_stage='test'), {}, at=500)
        event = dict(task='sensitive', stage='test', body='never-record-this')
        self.record('submit', event, None, at=20)
        self.record('submit', event, dict(id=self.pid), scope='other', at=30)
        self.record('submit', dict(event, stage='delivery'), dict(id=self.pid), at=31)
        self.record('submit', event, dict(id=self.pid), tool='claude', at=32)
        self.assertEqual(self.report(909)['agents']['codex']['overdue'], 0)
        row = self.report(910)['agents']['codex']
        self.assertEqual((row['overdue'], row['last_failure']), (1, 20))
        self.record('submit', event, dict(id=self.pid, duplicate=True), at=911)
        self.assertEqual(self.report()['agents']['codex']['outstanding'], 0)
        self.assertNotIn('sensitive', self.file.read_text())
        self.assertNotIn('never-record', self.file.read_text())
        self.assertNotIn('hidden', self.file.read_text())

    def test_filtered_work_is_not_a_successful_submission(self):
        self.record('open', dict(task='check', expect_stage='test'), {})
        self.record('submit', dict(task='check', stage='test'), dict(skipped='no_signal'))
        row = self.report()['agents']['codex']
        self.assertEqual((row['outstanding'], row['last_skipped']), (0, 10))
        self.assertNotIn('last_submit', row)

    def test_cross_agent_exact_pending_reads_only(self):
        item = dict(status='未核实', tool='claude', id=self.pid, body='sensitive',
                    revision=1, next=10)
        self.record('read', {}, item, tool='claude')
        self.record('read', {}, dict(item, status='已审核'))
        self.record('read', {}, dict(item, body=''))
        self.assertFalse(self.report(proposal=self.pid)['deliveries'])
        self.record('read', {}, item)
        self.assertEqual(self.report(proposal=self.pid)['deliveries'][0]['coverage'], 'partial')
        self.record('read', {}, dict(item, next=None), at=12)
        self.record('read', {'offset': 5}, dict(item, next=None), at=13)
        delivery, = self.report(proposal=self.pid)['deliveries']
        self.assertEqual((delivery['reader'], delivery['sender'], delivery['revision'],
                          delivery['coverage']), ('codex', 'claude', 1, 'full'))
        self.assertFalse(self.report(proposal='p_' + 'b' * 32)['deliveries'])
        for value in ('sensitive', self.pid, 'hidden'):
            self.assertNotIn(value, self.file.read_text())

    def test_missing_corrupt_and_symlink_cache(self):
        self.assertEqual(self.report()['status'], 'empty')
        self.assertFalse(self.file.exists())
        self.file.write_text('{"agents":"malformed-sensitive"}')
        self.assertEqual(self.report()['status'], 'invalid')
        self.assertNotIn('sensitive', dump(self.report()))
        self.file.unlink()
        other = self.home / 'other'
        other.write_text('private')
        self.file.symlink_to(other)
        with patch('sys.stderr') as log:
            self.record('search', {}, {})
            log.write.assert_any_call('Whyweft: agent activity unavailable')
        self.assertEqual(other.read_text(), 'private')
        self.assertEqual(self.report()['status'], 'invalid')

    def test_failed_send_does_not_create_a_delivery(self):
        def dispatch(home, req, lock, *, observed):
            observed.update(tool='codex', scope='hidden')
            return dict(status='未核实', tool='claude', id=self.pid, revision=1, body='abc', next=None)

        conn = MagicMock()
        conn.sendall.side_effect = BrokenPipeError()
        with patch.object(bridge, '_dispatch', side_effect=dispatch), patch.object(
                bridge, '_line', return_value=dict(action='read', data={})):
            bridge._handle_conn(self.home, conn, threading.Semaphore(0), None)
        self.assertFalse(self.report()['deliveries'])
        self.assertEqual(self.report()['agents']['codex']['failed_action'], 'read')

    def test_bounded_concurrent_updates(self):
        def expect(i):
            self.record('open', dict(task=str(i), expect_stage='test'), {}, at=i)
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(expect, range(40)))
        self.assertEqual(self.report()['agents']['codex']['outstanding'], 40)
        for i in range(40, activity.LIMIT + 2):
            expect(i)
        self.assertEqual(self.report()['agents']['codex']['outstanding'], activity.LIMIT)
        self.assertEqual(self.file.stat().st_mode & 0o077, 0)

    def test_serial_closed_tasks_do_not_evict_early_open_expectations(self):
        for i in range(5):
            self.record('open', dict(task=f'early-{i}', expect_stage='delivery'), {}, at=10 + i)
        for i in range(activity.LIMIT + 22):
            t = 100 + i * 2
            self.record('open', dict(task=f'closed-{i}', expect_stage='test'), {}, at=t)
            self.record('submit', dict(task=f'closed-{i}', stage='test'), dict(id=self.pid), at=t + 1)
        row = self.report(1000)['agents']['codex']
        self.assertEqual((row['outstanding'], row['overdue']), (5, 5))

    def test_burst_fresh_tasks_do_not_evict_overdue_expectations(self):
        for i in range(5):
            self.record('open', dict(task=f'early-{i}', expect_stage='delivery'), {}, at=10 + i)
        for i in range(activity.LIMIT + 2):
            tool = 'claude' if i % 2 else 'codex'
            self.record('open', dict(task=f'burst-{i}', expect_stage='test'), {}, at=1000 + i, tool=tool)
        peak = self.report(1200)['agents']
        self.assertEqual(sum(row['outstanding'] for row in peak.values()), activity.LIMIT)
        self.assertEqual(peak['codex']['overdue'], 5)
        for i in range(activity.LIMIT + 2):
            tool = 'claude' if i % 2 else 'codex'
            self.record('submit', dict(task=f'burst-{i}', stage='test'), dict(id=self.pid),
                        at=1300 + i, tool=tool)
        after = self.report(1500)['agents']
        self.assertEqual((after['codex']['outstanding'], after['codex']['overdue']), (5, 5))
        self.assertEqual(after['claude']['outstanding'], 0)

    def test_overdue_reserve_prevents_zombie_starvation_of_fresh_tasks(self):
        for i in range(activity.LIMIT):
            self.record('open', dict(task=f'zombie-{i}', expect_stage='test'), {}, at=10 + i)
        self.record('open', dict(task='fresh-now', expect_stage='delivery'), {}, at=2000)
        row = self.report(2000)['agents']['codex']
        self.assertEqual(row['outstanding'], activity.LIMIT)
        self.assertEqual(row['overdue'], activity.LIMIT - 1)
        self.record('submit', dict(task='fresh-now', stage='delivery'), dict(id=self.pid), at=2001)
        after = self.report(2001)['agents']['codex']
        self.assertEqual((after['outstanding'], after['overdue']), (activity.LIMIT - 1, activity.LIMIT - 1))

    def test_grant_warnings_and_no_raw_details(self):
        grants = self.workspace / 'grants'
        grants.mkdir(mode=0o700)
        for i, exp in enumerate((100, 101, 86500, 86501)):
            (grants / f'{i}.json').write_text(json.dumps(dict(
                expires=exp, tool='claude', scope='hidden', hash='sensitive', write=True)))
        result = doctor._check_grants(self.home, now_ts=100)
        self.assertEqual(result['details']['expiring_24h'], 2)
        self.assertNotIn('sensitive', dump(result))
        self.assertNotIn('hidden', dump(result))
        self.assertTrue(any('24' in tip for tip in result['suggestions']))

    def test_malformed_timestamps_self_delivery_unknown_fields_and_proposal_filter(self):
        # 1. Valid cross-agent delivery vs unmatched proposal filter metadata.
        item = dict(status='未核实', tool='claude', id=self.pid, body='secret-body', revision=1, next=None)
        self.record('read', {}, item, tool='codex', at=100)
        matched = self.report(at=200, proposal=self.pid)
        self.assertEqual(matched['status'], 'ok')
        self.assertEqual(matched['proposal_filter']['matched'], True)
        self.assertEqual(matched['proposal_filter']['count'], 1)
        unmatched = self.report(at=200, proposal='p_' + 'b' * 32)
        self.assertEqual(unmatched['deliveries'], [])
        self.assertEqual(unmatched['proposal_filter']['matched'], False)
        self.assertEqual(unmatched['proposal_filter']['count'], 0)
        self.assertIn('未找到', unmatched['proposal_filter']['detail'])
        self.assertNotIn('secret-body', dump(matched))

        # 2. Tampered cache with self-delivery (sender == reader), bad revision, and negative timestamp is filtered.
        raw = json.loads(self.file.read_text())
        raw['deliveries']['self_read'] = {
            'proposal': raw['deliveries'][next(iter(raw['deliveries']))]['proposal'],
            'revision': 1, 'sender': 'codex', 'reader': 'codex', 'at': 150, 'coverage': 'full',
        }
        raw['deliveries']['bad_rev'] = {
            'proposal': raw['deliveries'][next(iter(raw['deliveries']))]['proposal'],
            'revision': 0, 'sender': 'claude', 'reader': 'codex', 'at': 160, 'coverage': 'full',
        }
        raw['deliveries']['bool_ts'] = {
            'proposal': raw['deliveries'][next(iter(raw['deliveries']))]['proposal'],
            'revision': 1, 'sender': 'claude', 'reader': 'codex', 'at': True, 'coverage': 'full',
        }
        raw['agents']['unknown_tool'] = {'last_open': 123, 'extra': 'ignored'}
        self.file.write_text(dump(raw))
        sanitized = self.report(at=200, proposal=self.pid)
        self.assertEqual(sanitized['status'], 'ok')
        self.assertEqual(len(sanitized['deliveries']), 1)
        self.assertEqual(sanitized['deliveries'][0]['sender'], 'claude')
        self.assertEqual(sanitized['deliveries'][0]['reader'], 'codex')
        self.assertNotIn('unknown_tool', sanitized['agents'])

        # 3. Unknown-only agents without real activity report empty instead of ok.
        self.file.write_text(dump({'agents': {'mystery': {'last_open': 10}}, 'expected': {}, 'deliveries': {}}))
        self.assertEqual(self.report(at=200)['status'], 'empty')

        # 4. Bool/negative/string expected timestamp or truncated JSON reports invalid cleanly.
        for bad_payload in (
            dump({'agents': {}, 'expected': {'k': {'tool': 'codex', 'at': True}}, 'deliveries': {}}),
            dump({'agents': {}, 'expected': {'k': {'tool': 'codex', 'at': -1}}, 'deliveries': {}}),
            dump({'agents': {}, 'expected': {'k': {'tool': 'codex', 'at': '2026-01-01'}}, 'deliveries': {}}),
            '{"agents": {"codex": {"last_open":',
            '',
        ):
            self.file.write_text(bad_payload)
            bad_rep = self.report(at=200, proposal=self.pid)
            self.assertEqual(bad_rep['status'], 'invalid')
            self.assertEqual(bad_rep['deliveries'], [])
            self.assertFalse(bad_rep['proposal_filter']['matched'])
            self.assertIn('损坏', bad_rep['proposal_filter']['detail'])
