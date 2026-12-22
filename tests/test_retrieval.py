"""Opt-in result receipts and grant-bound useful citations."""
from contextlib import closing
import sqlite3
from unittest.mock import patch

from tests.test_end_to_end import WorkflowCase
from whyweft import api, bridge, store
from whyweft.common import dump


class Retrieval(WorkflowCase):
    def test_receipt_binds_visible_dependencies(self):
        from whyweft import retrieval
        self.create()
        self.create('child', depends_on=['d17@1'])
        ref = dict(id='child', revision=1)
        self.assertNotIn('evidence', self.call('read', **ref))
        bridge._validate('read', dict(ref, evidence=True, receipt=True))
        result = self.call('read', **ref, evidence=True, receipt=True)
        self.assertTrue(retrieval.verify(result))
        self.assertEqual(result['evidence']['references'], [dict(id='d17', revision=1, scope='orders')])
        result['evidence']['references'].clear()
        self.assertFalse(retrieval.verify(result))
        store.owner_change(self.home, 'withdraw', 'd17')
        with self.assertRaisesRegex(ValueError, 'No available version'):
            self.call('read', **ref, evidence=True)

    def test_receipt_covers_actual_order_and_page_without_retaining_content(self):
        from whyweft import retrieval
        self.create(body='订单' * 1200)
        self.create('other', subject='other')
        page = dict(id='d17', revision=1)
        self.assertNotIn('receipt', self.call('read', **page))
        for action, args in [('open', {}), ('search', {'text': '订单'}),
                             ('search', {'global_only': True}), ('read', page)]:
            first = self.call(action, receipt=True, **args)
            again = self.call(action, receipt=True, **args)
            self.assertEqual(first['receipt']['digest'], again['receipt']['digest'])
            self.assertNotIn('订单', dump(first['receipt']))
            self.assertTrue(retrieval.verify(first))
            if action == 'open':
                checked = self.cli('verify-retrieval', '--expected', first['receipt']['digest'], stdin=first)
                self.assertEqual(checked['status'], 'matched')
            if action == 'read':
                following = self.call(action, receipt=True, offset=first['next'], **page)
                self.assertNotEqual(first['receipt']['digest'], following['receipt']['digest'])
                first['body'] += 'changed'
            elif first['approved']:
                self.assertEqual(len(first['approved']), 2)
                first['approved'].reverse()
            else:
                first['receipt']['scope'] = 'other'
            self.assertFalse(retrieval.verify(first))
            self.cli('verify-retrieval', stdin=first, fail=True)

    def test_grant_bound_mark_and_expiry(self):
        self.create()
        ref = dict(id='d17', revision=1)
        def broker(action, grant='g', **data):
            return api.call(self.home, 'codex', 'orders', action, data, grant_id=grant)
        with patch('whyweft.retrieval.time.monotonic', return_value=10):
            proof = broker('search', receipt=True)['receipt']
        mark = dict(**ref, task='first', receipt_id=proof['id'])
        with patch('whyweft.retrieval.time.monotonic', return_value=11):
            for invalid in [dict(grant='other'), dict(id='other'), dict(receipt_id='bad')]:
                with self.assertRaises(ValueError):
                    broker('mark', **(mark | invalid))
            self.assertTrue(broker('mark', **mark)['counted'])
            self.assertFalse(broker('mark', **mark)['counted'])
            self.assertFalse(self.call('mark', **ref, task='first')['counted'])
        with patch('whyweft.retrieval.time.monotonic', return_value=4000), self.assertRaises(ValueError):
            broker('mark', **(mark | dict(task='second')))
        with closing(sqlite3.connect(self.home/'Workspace/search.sqlite.usage')) as conn:
            self.assertEqual(conn.execute('SELECT digest FROM citations').fetchall(), [(proof['digest'],)])

    def test_directory_budget_and_cache_eviction(self):
        from whyweft import retrieval
        result = dict(approved=[dict(id='a', revision=1)], pending=[], head='h', watermark='w',
                      global_index=[dict(id=str(i), title='字' * 80) for i in range(24)],
                      global_index_truncated=False)
        with patch.object(retrieval, '_LIMIT', 1), patch.object(retrieval, '_recent', retrieval.OrderedDict()):
            def issue():
                return retrieval.attach(result, 'open', {}, 'a', 'h', 'w', '2026-12-22', 'g')['receipt']
            first = issue()
            self.assertLessEqual(len(dump(result).encode()), 6144)
            self.assertTrue(result['global_index_truncated'])
            self.assertTrue(retrieval.verify(result))
            self.assertEqual(first['digest'], issue()['digest'])
            with self.assertRaises(ValueError):
                retrieval.citation(first['id'], 'g', 'a', 'a', 1)

    def test_legacy_use_can_gain_one_receipt_without_another_count(self):
        self.create()
        ref = dict(id='d17', revision=1)
        def call(scope, action, **data):
            return api.call(self.home, 'codex', scope, action, data, grant_id='same')
        self.assertNotIn('id', call('orders', 'read', receipt=True, offset=999, **ref)['receipt'])
        self.assertTrue(self.call('mark', task='once', **ref)['counted'])
        proof = call('orders', 'read', receipt=True, **ref)['receipt']
        mark = dict(ref, task='once', receipt_id=proof['id'])
        with self.assertRaises(ValueError):
            call('other', 'mark', **mark)
        self.assertFalse(call('orders', 'mark', **mark)['counted'])
        second = call('orders', 'search', receipt=True)['receipt']
        self.assertFalse(call('orders', 'mark', **dict(mark, receipt_id=second['id']))['counted'])
        with closing(sqlite3.connect(self.home/'Workspace/search.sqlite.usage')) as conn:
            self.assertEqual(conn.execute('SELECT digest FROM citations').fetchall(), [(proof['digest'],)])
        store.owner_change(self.home, 'edit', 'd17', dict(body='新版'))
        self.assertFalse(call('orders', 'mark', **dict(mark, task='new'))['counted'])

    def test_directory_alone_does_not_issue_a_handle(self):
        self.create(scope='global')
        result = api.call(self.home, 'codex', 'orders', 'open',
                          dict(text='nonmatching', receipt=True), grant_id='g')
        self.assertTrue(result['global_index'])
        self.assertFalse(result['approved'])
        self.assertNotIn('id', result['receipt'])

    def test_pending_and_replaced_not_counted(self):
        self.create()
        pid = self.call('submit', **self.work)['id']
        def call(action, **data):
            return api.call(self.home, 'codex', 'orders', action, data, grant_id='g')
        result = call('open', receipt=True)
        mark = dict(revision=1, task='use', receipt_id=result['receipt']['id'])
        with self.assertRaises(ValueError):
            call('mark', id=pid, **mark)
        store.owner_change(self.home, 'withdraw', 'd17')
        self.assertFalse(call('mark', id='d17', **mark)['counted'])

    def test_opt_in_schema(self):
        for name in bridge.READ:
            args = dict(id='a', revision=1) if name == 'read' else {}
            bridge._validate(name, dict(args, receipt=True))
            with self.assertRaises(ValueError):
                bridge._validate(name, dict(args, receipt=1))
        bridge._validate('mark', dict(id='a', revision=1, task='t', receipt_id='sample'))
