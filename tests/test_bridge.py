"""End-to-end tests for the real broker, CLI and MCP stdio client."""
import argparse
import concurrent.futures
import errno
import fcntl
import io
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from whyweft import __version__, api, bridge, layout, search, store, vcs
from whyweft.common import atomic, dump, locked, read


class BridgeTest(unittest.TestCase):
    def cli(self, *args, data='', fail=False, owner=False):
        proc = subprocess.run([*self.command, *args], input=data, capture_output=True,
                              text=True, env=self.owner if owner else self.clean, timeout=30)
        if fail:
            self.assertNotEqual(proc.returncode, 0)
            self.assertNotIn('Traceback', proc.stderr)
            return proc.stderr
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.home, self.writer, self.reader = root / 'w', root / 'write', root / 'read'
        self.sock = root / 's'
        self.clean = os.environ.copy()
        self.clean.pop('WHYWEFT_OWNER_KEY', None)
        self.owner = dict(self.clean, WHYWEFT_OWNER_KEY=str(root / 'key'))
        subprocess.run(['ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-f', root / 'key'], check=True)
        with socket.socket(socket.AF_UNIX) as probe:
            try:
                probe.bind(str(root / 'probe'))
            except PermissionError:
                self.skipTest('Unix sockets disallowed here; run outside the sandbox')
        self.command = [sys.executable, '-m', 'whyweft', '--home', self.home]
        self.cli('init', '--device', 'test', owner=True)
        (root / 'intro.md').write_text('I like short replies.')
        self.cli('profile', 'intro', '--file', root / 'intro.md', owner=True)
        self.grant = self.cli('grant', 'codex', 'a', '--profile', 'intro', '--write',
                              '--credential', self.writer, '--socket', self.sock)
        self.read_grant = self.cli('grant', 'workbuddy', 'b', '--credential', self.reader, '--socket', self.sock)
        server = subprocess.Popen([*self.command, 'serve', '--socket', self.sock],
                                  stderr=subprocess.PIPE, env=self.clean)
        self.addCleanup(server.communicate, timeout=5)
        self.addCleanup(server.terminate)
        for _ in range(200):
            if server.poll() is not None:
                self.fail(server.stderr.read().decode())
            if self.sock.exists():
                break
            time.sleep(.025)
        self.assertTrue(self.sock.is_socket())
        self.event = {'task': 't1', 'stage': 'test', 'title': 'result', 'body': 'A-only'}

    def test_isolation(self):
        def call(key, action, args=None, fail=False):
            return self.cli('client', '--credential', key, action, '-', data=dump(args or {}), fail=fail)
        w, r = self.writer, self.reader
        self.assertEqual(self.grant['scope'], 'a')
        self.assertNotIn('token', self.grant)
        self.assertNotIn(read(w)['token'], (self.home / 'Workspace/grants' /
                                           (self.grant['id'] + '.json')).read_text())
        self.assertEqual(call(r, 'check')['status'], 'no_visible_global')
        self.assertIn('credential', self.cli('client', '--credential', self.reader.parent / 'missing',
                                             'check', fail=True))
        call(r, 'submit', self.event, fail=True)
        call(w, 'open', {'scope': 'b'}, fail=True)
        call(w, 'submit', {**self.event, 'tool': 'claude'}, fail=True)
        eid = call(w, 'submit', self.event)['id']
        briefing = call(w, 'open')
        self.assertEqual(briefing['profile'], {'intro': 'I like short replies.'})
        self.assertEqual(briefing['pending'][0]['status'], '未核实')
        other = call(r, 'open')
        self.assertEqual((other['profile'], other['pending']), ({}, []))
        call(r, 'read', {'id': eid, 'revision': 1}, fail=True)
        call(w, 'read', {'id': eid, 'revision': 1})
        self.cli('revoke-grant', self.grant['id'])
        self.assertIn('denied', call(w, 'check', fail=True))
        call(w, 'open', fail=True)

    def test_broker_citation_requires_original_grant_and_live_version(self):
        card = self.writer.parent / 'card.json'
        atomic(card, dump(dict(title='Sample: Shared', subject='sample/record', category='05', scope='global', body='## 结论\nShared\n## 依据\nSample\n## 适用边界\nTest')))
        self.cli('create', 'shared', '--file', card, owner=True)
        other = self.writer.parent / 'other'
        self.cli('grant', 'codex', 'a', '--write', '--credential', other, '--socket', self.sock)

        def call(key, name, data, fail=False):
            return self.cli('client', '--credential', key, name, '-', data=dump(data), fail=fail)

        page = dict(id='shared', revision=1)
        receipt = call(self.writer, 'read', dict(page, receipt=True))['receipt']
        mark = dict(page, task='citation', receipt_id=receipt['id'])
        call(other, 'mark', mark, fail=True)
        self.assertTrue(call(self.writer, 'mark', mark)['counted'])
        self.assertFalse(call(self.writer, 'mark', mark)['counted'])
        self.cli('revoke-grant', self.grant['id'])
        call(self.writer, 'mark', dict(mark, task='another'), fail=True)

    def test_mcp_stdio(self):
        messages = [('initialize', {'protocolVersion': '2025-11-25'}),
                    ('notifications/initialized', {}), ('tools/list', {}),
                    ('tools/call', {'name': 'open', 'arguments': {}}),
                    ('tools/call', {'name': 'submit', 'arguments': self.event}),
                    ('tools/call', {'name': 'open', 'arguments': {'scope': 'a'}})]
        for args in ({'claude_session':'one'}, {'claude_session':'one'}, {'claude_session':'two'},
                     {'claude_session':'three','scope':'global'}, {}, {'claude_session':None}):
            messages.append(('tools/call', {'name':'open', 'arguments':args}))
        stream = ''.join(dump({'jsonrpc': '2.0', 'method': method, 'params': params,
                               **({} if method.startswith('notifications/') else {'id': i})}) + '\n'
                         for i, (method, params) in enumerate(messages))
        config = self.read_grant['mcpServers']['whyweft']
        proc = subprocess.run([config['command'], *config['args']], cwd=self.reader.parent,
                              env=self.clean | config['env'], text=True, input=stream, capture_output=True, timeout=15)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertNotIn(read(self.reader)['token'], proc.stdout + proc.stderr)
        replies = [json.loads(line) for line in proc.stdout.splitlines()]
        self.assertEqual([r['id'] for r in replies], [0, *range(2, len(messages))])
        self.assertEqual([s['name'] for s in replies[1]['result']['tools']], ['open', 'search', 'read'])
        self.assertIn('route', replies[2]['result']['content'][0]['text'])
        self.assertIn('error', replies[3])
        self.assertTrue(replies[4]['result']['isError'])
        version = subprocess.check_output([*self.command, '--version'], text=True, env=self.clean)
        self.assertEqual(version.strip(), 'whyweft ' + __version__)
        self.assertEqual(replies[0]['result']['serverInfo']['version'], __version__)
        self.assertEqual(replies[0]['result']['instructions'], layout.PROTOCOL)
        tools = replies[1]['result']['tools']
        self.assertEqual([t['name'] for t in tools if t.get('_meta', {}).get('anthropic/alwaysLoad')], ['open'])
        def output(i):
            return json.loads(replies[i]['result']['content'][0]['text'])
        for i in (5, 7):
            hook = output(i)['hookSpecificOutput']
            self.assertEqual(hook['hookEventName'], 'UserPromptSubmit')
            self.assertIn('global_index', hook['additionalContext'])
            self.assertNotIn('profile', hook['additionalContext'])
        self.assertEqual(output(6), {})
        self.assertTrue(replies[8]['result']['isError'])
        self.assertIn('route', output(9))
        self.assertTrue(replies[10]['result']['isError'])
        self.cli('client', '--credential', self.reader, 'open', dump({'claude_session':'one'}), fail=True)

    def test_expiry_and_paths(self):
        self.cli('grant', 'codex', 'a', '--hours', '0', '--credential', self.reader.parent / 'zero', fail=True)
        self.cli('grant', 'codex', 'a', '--credential', self.home / 'Brain' / 'leak', fail=True)
        self.cli('grant', 'codex', 'a', '--credential', self.reader, fail=True)
        path = self.home / 'Workspace/grants' / (self.grant['id'] + '.json')
        atomic(path, dump({**read(path), 'expires': 0}))
        self.cli('client', '--credential', self.writer, 'open', fail=True)
        forged = dict(read(self.reader), token='forged', write=True)
        atomic(self.reader, dump(forged))
        self.cli('client', '--credential', self.reader, 'submit', dump(self.event), fail=True)
        self.reader.chmod(0o644)
        self.assertIn('private', self.cli('client', '--credential', self.reader, 'open', fail=True))

    def test_global_approved_visible_without_cross_project_or_draft_leakage(self):
        draft = self.writer.parent / 'card.json'
        for scope in ('global', 'a', 'b'):
            atomic(draft, dump(dict(title='Scope: '+scope, subject='sample/record', category='05', scope=scope, body='## 结论\nnotes-'+scope+'\n## 依据\nSample\n## 适用边界\nTest')))
            self.cli('create','card_'+scope,'--file',draft,owner=True)
        self.cli('call','codex','global','submit',data=dump(self.event))
        self.cli('client','--credential',self.writer,'submit',dump(self.event))
        for credential, scope in [(self.writer, 'a'), (self.reader, 'b')]:
            report = self.cli('client','--credential',credential,'check')
            self.assertEqual(report, dict(status='ok', project_scope=scope, global_index_size=1,
                                          truncated=False, global_read=True))
            opened = self.cli('client','--credential',credential,'open')
            self.assertEqual([r['id'] for r in opened['global_index']], ['card_global'])
            self.assertEqual(opened['project_scope'], scope)
            self.assertFalse(opened['global_index_truncated'])
            self.assertEqual({r['scope'] for r in opened['approved']}, {scope, 'global'})
            self.assertLessEqual(len(dump(opened).encode()),6144)
            results = self.cli('client','--credential',credential,'search',dump({'global_only': True}))
            self.assertEqual([r['id'] for r in results['approved']], ['card_global'])
            self.assertEqual(results['pending'], [])
            self.assertEqual(results['conflicts'], 0)
            shared = self.cli('client','--credential',credential,'read',dump(dict(id='card_global',revision=1)))
            self.assertEqual(shared['scope'],'global')
            self.cli('client','--credential',credential,'search',dump({'global_only': 'false'}),fail=True)
            self.cli('client','--credential',credential,'search',dump({'scope':'global'}),fail=True)

    def test_local_search_aliases_are_global_only_and_refresh(self):
        draft = self.writer.parent / 'card.json'
        for scope in ('global', 'a'):
            atomic(draft, dump(dict(title='Scope: '+scope, subject='plan/review', category='05',
                                    scope=scope, body='## 结论\n复查方案\n## 依据\nSample\n## 适用边界\nTest')))
            self.cli('create','plan_'+scope,'--file',draft,owner=True)
        def lookup():
            return self.cli('client', '--credential', self.writer, 'search',
                            dump({'text':'方案审核'}))['approved']
        self.assertFalse(lookup())
        aliases = self.home / 'Workspace/search-aliases.json'
        atomic(aliases, dump({'plan/review':['方案审核']}))
        self.assertEqual([r['id'] for r in lookup()], ['plan_global'])
        aliases.unlink()
        self.assertFalse(lookup())


class BridgeConcurrencyTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.root = root
        self.home = root / 'v'
        self.key = root / 'key'
        self.writer = root / 'w.json'
        self.reader = root / 'r.json'
        self.sock = root / 'b.sock'
        with socket.socket(socket.AF_UNIX) as probe:
            try:
                probe.bind(str(root / 'probe'))
            except PermissionError:
                self.skipTest('Unix sockets disallowed here; run outside the sandbox')
        subprocess.run(['ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-f', str(self.key)], check=True)
        prev_umask = os.umask(0o077)
        try:
            layout.initialize(self.home, self.key, 'test')
            with patch.dict(os.environ, WHYWEFT_OWNER_KEY=str(self.key)):
                store.owner_change(self.home, 'create', 'seed_card', dict(
                    scope='a', subject='seed/topic', title='基础缓存策略',
                    body='包含 validate_cache 回滚步骤', category='21'))
            self.grant = bridge._grant(self.home, argparse.Namespace(
                tool='codex', scope='a', profile=[], write=True, hours=24,
                credential=self.writer, socket=self.sock, global_access=False, scopes=[]))
            self.read_grant = bridge._grant(self.home, argparse.Namespace(
                tool='workbuddy', scope='a', profile=[], write=False, hours=24,
                credential=self.reader, socket=self.sock, global_access=False, scopes=[]))
        finally:
            os.umask(prev_umask)
        self.listener = socket.socket(socket.AF_UNIX)
        self.listener.bind(str(self.sock))
        self.sock.chmod(0o600)
        self.listener.listen()
        self.stop_event = threading.Event()
        self.addCleanup(self._stop_server)
        self.server_thread = threading.Thread(
            target=self._run_server, daemon=True)
        self.server_thread.start()

    def _run_server(self):
        try:
            bridge._serve_loop(self.home, self.listener, stop_event=self.stop_event, drain_timeout=3.0)
        except OSError:
            pass

    def _stop_server(self):
        self.stop_event.set()
        self.server_thread.join(timeout=5.0)
        try:
            self.listener.close()
        finally:
            self.sock.unlink(missing_ok=True)

    def _req(self, cred_path, action, data=None, timeout=10.0):
        obj = read(cred_path)
        payload = dump(dict(id=obj['id'], token=obj['token'], action=action,
                            data=data or {}, cwd=str(self.root))) + '\n'
        with socket.socket(socket.AF_UNIX) as conn:
            conn.settimeout(timeout)
            conn.connect(obj['socket'])
            conn.sendall(payload.encode())
            resp = bridge._line(conn)
        if 'error' in resp:
            raise ValueError(resp['error'])
        return resp['result']

    def _drop_index(self):
        for name in ('search.sqlite', 'search.json', 'search.hashes'):
            (self.home / 'Workspace' / name).unlink(missing_ok=True)

    def test_slow_cold_rebuild_does_not_hold_vault_lock_or_block_submit_and_coalesces_reads(self):
        self._drop_index()
        real_rebuild = search.rebuild
        started = threading.Event()
        release = threading.Event()
        calls = 0
        calls_lock = threading.Lock()

        def slow_rebuild(db, docs):
            nonlocal calls
            with calls_lock:
                calls += 1
            started.set()
            self.assertTrue(release.wait(timeout=5))
            return real_rebuild(db, docs)

        with patch.object(search, 'rebuild', side_effect=slow_rebuild):
            with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
                first_open = ex.submit(self._req, self.reader, 'open', {})
                self.assertTrue(started.wait(timeout=5))

                # Vault file lock must NOT be held while the slow cold rebuild is in flight.
                fd = os.open(self.home, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    fcntl.flock(fd, fcntl.LOCK_UN)
                finally:
                    os.close(fd)

                # submit must complete immediately without waiting for the cold rebuild.
                submitted = self._req(self.writer, 'submit', {
                    'task': 'mid_build', 'stage': 'test', 'event_key': 'k1',
                    'title': '重建期间并发提交', 'body': '冷重建期间写入的新提案回滚说明',
                }, timeout=3.0)
                self.assertTrue(submitted['queued'])

                # A second concurrent read coalesces behind the single-flight rebuild.
                second_search = ex.submit(self._req, self.reader, 'search', {'text': '回滚'})
                time.sleep(0.1)
                self.assertEqual(calls, 1)

                release.set()
                opened = first_open.result(timeout=5)
                searched = second_search.result(timeout=5)

        self.assertEqual(calls, 1)
        self.assertEqual([r['id'] for r in opened['approved']], ['seed_card'])
        self.assertEqual([r['id'] for r in searched['approved']], ['seed_card'])
        self.assertIn(submitted['id'], [r['id'] for r in searched['pending']])
        self.assertTrue(search.compatible(self.home / 'Workspace/search.sqlite'))

    def test_slow_silent_client_does_not_block_fast_requests(self):
        # Warm index first.
        self._req(self.reader, 'open', {})
        silent = socket.socket(socket.AF_UNIX)
        self.addCleanup(silent.close)
        silent.connect(str(self.sock))
        t0 = time.perf_counter()
        result = self._req(self.reader, 'search', {'text': '回滚'}, timeout=3.0)
        elapsed = time.perf_counter() - t0
        self.assertEqual([r['id'] for r in result['approved']], ['seed_card'])
        self.assertLess(elapsed, 2.0)

    def test_owner_commit_during_unlocked_rebuild_discards_stale_snapshot(self):
        self._drop_index()
        real_rebuild = search.rebuild
        started = threading.Event()
        release = threading.Event()
        calls = 0

        def slow_first_rebuild(db, docs):
            nonlocal calls
            calls += 1
            if calls == 1:
                started.set()
                self.assertTrue(release.wait(timeout=5))
            return real_rebuild(db, docs)

        with patch.object(search, 'rebuild', side_effect=slow_first_rebuild):
            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
                fut = ex.submit(self._req, self.reader, 'search', {'text': '新提交'})
                self.assertTrue(started.wait(timeout=5))
                with patch.dict(os.environ, WHYWEFT_OWNER_KEY=str(self.key)):
                    with locked(self.home):
                        store.owner_change(self.home, 'create', 'mid_card', dict(
                            scope='a', subject='mid/topic', title='新提交卡片',
                            body='在冷重建期间由所有者签署的新提交内容', category='21'))
                release.set()
                result = fut.result(timeout=5)

        self.assertEqual([r['id'] for r in result['approved']], ['mid_card'])
        self.assertTrue(search.compatible(self.home / 'Workspace/search.sqlite'))

    def test_revoked_grant_during_unlocked_rebuild_is_still_denied(self):
        self._drop_index()
        real_rebuild = search.rebuild
        started = threading.Event()
        release = threading.Event()

        def slow_rebuild(db, docs):
            started.set()
            self.assertTrue(release.wait(timeout=5))
            return real_rebuild(db, docs)

        with patch.object(search, 'rebuild', side_effect=slow_rebuild):
            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
                fut = ex.submit(self._req, self.writer, 'open', {})
                self.assertTrue(started.wait(timeout=5))
                with locked(self.home):
                    (self.home / 'Workspace/grants' / (self.grant['id'] + '.json')).unlink()
                release.set()
                with self.assertRaises(ValueError):
                    fut.result(timeout=5)

        # Other valid grants remain unaffected and can use the freshly built index.
        opened = self._req(self.reader, 'open', {})
        self.assertEqual([r['id'] for r in opened['approved']], ['seed_card'])

    def test_hot_read_deduplicates_git_calls_and_enforces_revocation_and_stale_sync(self):
        cred = read(self.reader)

        def make_req(action, data):
            return {'id': cred['id'], 'token': cred['token'], 'action': action,
                    'data': data, 'cwd': str(self.root)}

        # Warm index and immutable trust cache.
        warm = bridge._dispatch(self.home, make_req('open', {}))
        self.assertEqual(warm['head'], vcs.head(self.home))
        self.assertEqual(warm['watermark'], vcs.stamp(self.home))

        real_run = vcs._run
        for action, data in (
            ('open', {}),
            ('search', {'text': '回滚'}),
            ('read', {'id': 'seed_card', 'revision': 1}),
        ):
            git_ops = []

            def counting_run(args, *a, **kw):
                if args and args[0] == 'git':
                    op = next((x for x in args[1:] if not x.startswith('-')
                               and x != str(self.home / 'Brain') and '=' not in x), 'git')
                    git_ops.append(op)
                return real_run(args, *a, **kw)

            with patch.object(vcs, '_run', side_effect=counting_run):
                res = bridge._dispatch(self.home, make_req(action, data))
            self.assertLessEqual(len(git_ops), 2, (action, git_ops))
            self.assertNotIn('show', git_ops)
            if action in ('open', 'search'):
                self.assertEqual(res['head'], warm['head'])
                self.assertEqual(res['watermark'], warm['watermark'])

        # 24h stale-sync enforcement still triggers immediately with zero stale caching.
        state_path = self.home / 'Workspace/vcs/state.json'
        orig_state = read(state_path)
        atomic(state_path, dump({**orig_state, 'url': str(self.root / 'remote.git')}))
        atomic(self.home / 'Workspace/last-sync.json', dump({'at': '2020-01-01T00:00:00+00:00'}))
        with self.assertRaisesRegex(ValueError, api.STALE_SYNC_ERROR):
            bridge._dispatch(self.home, make_req('open', {}))
        atomic(state_path, dump(orig_state))
        (self.home / 'Workspace/last-sync.json').unlink(missing_ok=True)
        self.assertEqual(bridge._dispatch(self.home, make_req('read', {'id': 'seed_card', 'revision': 1}))['id'], 'seed_card')

        # Device revocation immediately blocks reads (trust cache invalidates on new main OID).
        with patch.dict(os.environ, WHYWEFT_OWNER_KEY=str(self.key)):
            vcs._change(self.home, argparse.Namespace(vcs_op='revoke', name='test'))
        for action, data in (('open', {}), ('search', {'text': '回滚'}),
                             ('read', {'id': 'seed_card', 'revision': 1})):
            with self.assertRaisesRegex(ValueError, 'Revoked device'):
                bridge._dispatch(self.home, make_req(action, data))

    def test_post_submit_uses_queue_incremental_sync_without_brain_scan(self):
        wcred = read(self.writer)
        rcred = read(self.reader)

        def req(cred, action, data):
            return {'id': cred['id'], 'token': cred['token'], 'action': action,
                    'data': data, 'cwd': str(self.root)}

        bridge._dispatch(self.home, req(rcred, 'open', {}))

        with patch.object(store, 'records', side_effect=AssertionError('Brain scan must be skipped')):
            sub = bridge._dispatch(self.home, req(wcred, 'submit', {
                'task': 'inc_t1', 'stage': 'test', 'event_key': 'ek1',
                'title': '热队列增量', 'body': '验证 submit 后跳过全库扫描 unique_queue_term',
            }))
            self.assertTrue(sub['queued'])
            searched = bridge._dispatch(self.home, req(rcred, 'search', {'text': 'unique_queue_term'}))
            opened = bridge._dispatch(self.home, req(rcred, 'open', {}))
        self.assertEqual([r['id'] for r in searched['pending']], [sub['id']])
        self.assertIn(sub['id'], [r['id'] for r in opened['pending']])

    def test_slowloris_drip_hits_whole_frame_deadline_and_recovers_pool(self):
        # Direct _line unit checks on socketpair: slow drip timeout and oversized rejection.
        s_srv, s_cli = socket.socketpair(socket.AF_UNIX)
        self.addCleanup(s_srv.close)
        self.addCleanup(s_cli.close)
        drip_done = threading.Event()

        def drip():
            try:
                for ch in b'{"slow":true}\n':
                    s_cli.sendall(bytes([ch]))
                    time.sleep(0.03)
            except OSError:
                pass
            finally:
                drip_done.set()

        t = threading.Thread(target=drip, daemon=True)
        t.start()
        t0 = time.monotonic()
        with self.assertRaises(TimeoutError):
            bridge._line(s_srv, timeout=0.12)
        self.assertLess(time.monotonic() - t0, 1.0)
        s_srv.close()
        drip_done.wait(timeout=2)

        o_srv, o_cli = socket.socketpair(socket.AF_UNIX)
        self.addCleanup(o_srv.close)
        self.addCleanup(o_cli.close)
        threading.Thread(target=lambda: o_cli.sendall(b'x' * (bridge.LIMIT + 16) + b'\n'),
                         daemon=True).start()
        with self.assertRaises(ValueError):
            bridge._line(o_srv, timeout=2.0)

        # Live pool exhaustion test: 2 slowloris clients occupy all 2 workers, must be evicted promptly.
        sock = self.root / 'slow.sock'
        listener = socket.socket(socket.AF_UNIX)
        listener.bind(str(sock))
        sock.chmod(0o600)
        listener.listen(bridge._LISTEN_BACKLOG)
        stop = threading.Event()

        def stop_local():
            stop.set()
            try:
                listener.close()
            finally:
                sock.unlink(missing_ok=True)

        self.addCleanup(stop_local)
        with patch.object(bridge, '_MAX_WORKERS', 2), patch.object(bridge, '_REQUEST_TIMEOUT', 0.25):
            srv_thread = threading.Thread(
                target=bridge._serve_loop, args=(self.home, listener, stop, 2.0), daemon=True)
            srv_thread.start()
            slow_conns = []
            for _ in range(2):
                c = socket.socket(socket.AF_UNIX)
                self.addCleanup(c.close)
                c.connect(str(sock))
                slow_conns.append(c)

            def drip_conn(c):
                for ch in b'{"id":"x","token":"y","action":"open","data":{}}\n':
                    try:
                        c.sendall(bytes([ch]))
                    except OSError:
                        return
                    time.sleep(0.04)

            drippers = [threading.Thread(target=drip_conn, args=(c,), daemon=True) for c in slow_conns]
            for d in drippers:
                d.start()

            # Legitimate request must succeed right after slowloris workers hit the 0.25s total deadline.
            obj = read(self.reader)
            payload = dump(dict(id=obj['id'], token=obj['token'], action='open',
                                data={}, cwd=str(self.root))) + '\n'
            t0 = time.monotonic()
            with socket.socket(socket.AF_UNIX) as fast:
                fast.settimeout(3.0)
                fast.connect(str(sock))
                fast.sendall(payload.encode())
                resp = bridge._line(fast, timeout=3.0)
            elapsed = time.monotonic() - t0
            self.assertIn('result', resp)
            self.assertEqual([r['id'] for r in resp['result']['approved']], ['seed_card'])
            self.assertLess(elapsed, 2.0)

            for c in slow_conns:
                c.settimeout(1.0)
                try:
                    raw = c.recv(4096)
                    if raw:
                        self.assertIn('error', json.loads(raw.decode()))
                except OSError:
                    pass
            stop.set()
            srv_thread.join(timeout=3.0)
            self.assertFalse(srv_thread.is_alive())

    def test_serve_graceful_shutdown_drains_inflight_and_preserves_replaced_socket(self):
        # 1. Real subprocess SIGTERM exits cleanly (rc=0) and removes its socket file.
        proc_sock = self.root / 'sigterm.sock'
        cmd = [sys.executable, '-m', 'whyweft', '--home', str(self.home),
               'serve', '--socket', str(proc_sock)]
        proc = subprocess.Popen(cmd, stderr=subprocess.PIPE)
        self.addCleanup(lambda: proc.kill() if proc.poll() is None else None)
        for _ in range(100):
            if proc.poll() is not None:
                self.fail(proc.stderr.read().decode())
            if proc_sock.exists():
                break
            time.sleep(0.025)
        self.assertTrue(proc_sock.is_socket())
        proc.send_signal(signal.SIGTERM)
        _, stderr = proc.communicate(timeout=5)
        self.assertEqual(proc.returncode, 0, stderr.decode())
        self.assertFalse(proc_sock.exists())

        # 2. Non-main-thread _serve drains in-flight request before returning and cleans socket.
        drain_sock = self.root / 'drain.sock'
        stop = threading.Event()
        entered = threading.Event()
        release = threading.Event()
        real_dispatch = bridge._dispatch

        def slow_dispatch(home, req, rebuild_lock=None, **kwargs):
            entered.set()
            self.assertTrue(release.wait(timeout=5))
            return real_dispatch(home, req, rebuild_lock, **kwargs)

        srv_errors = []

        def run_serve():
            try:
                bridge._serve(self.home, argparse.Namespace(socket=drain_sock),
                              stop_event=stop, drain_timeout=3.0)
            except BaseException as exc:
                srv_errors.append(exc)

        with patch.object(bridge, '_dispatch', side_effect=slow_dispatch):
            t = threading.Thread(target=run_serve, daemon=True)
            t.start()
            for _ in range(100):
                if drain_sock.exists():
                    break
                time.sleep(0.02)
            self.assertTrue(drain_sock.is_socket())

            obj = read(self.reader)
            payload = dump(dict(id=obj['id'], token=obj['token'], action='open',
                                data={}, cwd=str(self.root))) + '\n'

            def send_one():
                with socket.socket(socket.AF_UNIX) as conn:
                    conn.settimeout(5.0)
                    conn.connect(str(drain_sock))
                    conn.sendall(payload.encode())
                    return bridge._line(conn, timeout=5.0)

            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as ex:
                fut = ex.submit(send_one)
                self.assertTrue(entered.wait(timeout=3.0))
                stop.set()
                # Listener must stop accepting new connections before drain finishes.
                deadline = time.monotonic() + 2.0
                rejected = False
                while time.monotonic() < deadline:
                    try:
                        with socket.socket(socket.AF_UNIX) as probe:
                            probe.settimeout(0.2)
                            probe.connect(str(drain_sock))
                    except OSError:
                        rejected = True
                        break
                    time.sleep(0.03)
                self.assertTrue(rejected)
                release.set()
                resp = fut.result(timeout=5.0)

            t.join(timeout=3.0)
            self.assertFalse(t.is_alive())
            self.assertEqual(srv_errors, [])
            self.assertIn('result', resp)
            self.assertEqual([r['id'] for r in resp['result']['approved']], ['seed_card'])
            self.assertFalse(drain_sock.exists())

        # 3. _unlink_owned_socket never removes a socket overwritten by another process.
        owned = self.root / 'owned.sock'
        s1 = socket.socket(socket.AF_UNIX)
        self.addCleanup(s1.close)
        s1.bind(str(owned))
        id1 = (owned.lstat().st_dev, owned.lstat().st_ino)
        # Keep s1 open while replacing the path so ext4 cannot immediately reuse its inode.
        owned.unlink()
        s2 = socket.socket(socket.AF_UNIX)
        self.addCleanup(s2.close)
        s2.bind(str(owned))
        id2 = (owned.lstat().st_dev, owned.lstat().st_ino)
        s1.close()
        self.assertNotEqual(id1, id2)
        bridge._unlink_owned_socket(owned, id1)
        self.assertTrue(owned.is_socket())
        bridge._unlink_owned_socket(owned, id2)
        self.assertFalse(owned.exists())

    def test_serve_loop_tolerates_transient_accept_errors_and_uses_backlog_64(self):
        self.assertEqual(bridge._LISTEN_BACKLOG, 64)
        sock = self.root / 'accept.sock'
        real_listener = socket.socket(socket.AF_UNIX)
        real_listener.bind(str(sock))
        sock.chmod(0o600)
        real_listener.listen(bridge._LISTEN_BACKLOG)
        stop = threading.Event()
        errors = [
            ConnectionAbortedError(errno.ECONNABORTED, 'aborted'),
            OSError(errno.EMFILE, 'too many open files'),
        ]

        class FlakyListener:
            def settimeout(self, t):
                return real_listener.settimeout(t)

            def accept(self):
                if errors:
                    raise errors.pop(0)
                return real_listener.accept()

            def close(self):
                return real_listener.close()

        self.addCleanup(lambda: (stop.set(), real_listener.close(), sock.unlink(missing_ok=True)))
        with patch.object(bridge, '_ACCEPT_BACKOFF', 0.01):
            t = threading.Thread(
                target=bridge._serve_loop, args=(self.home, FlakyListener(), stop, 2.0), daemon=True)
            t.start()
            obj = read(self.reader)
            payload = dump(dict(id=obj['id'], token=obj['token'], action='open',
                                data={}, cwd=str(self.root))) + '\n'
            with socket.socket(socket.AF_UNIX) as conn:
                conn.settimeout(3.0)
                conn.connect(str(sock))
                conn.sendall(payload.encode())
                resp = bridge._line(conn, timeout=3.0)
            self.assertEqual([r['id'] for r in resp['result']['approved']], ['seed_card'])
            self.assertEqual(errors, [])
            stop.set()
            t.join(timeout=3.0)
            self.assertFalse(t.is_alive())

    def test_mcp_handles_null_params_malformed_json_and_oversized_frames(self):
        frames = [
            dump({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize',
                  'params': {'protocolVersion': '2025-11-25'}}).encode() + b'\n',
            dump({'jsonrpc': '2.0', 'method': 'notifications/initialized',
                  'params': None}).encode() + b'\n',
            dump({'jsonrpc': '2.0', 'id': 2, 'method': 'ping', 'params': None}).encode() + b'\n',
            dump({'jsonrpc': '2.0', 'id': 3, 'method': 'tools/list', 'params': None}).encode() + b'\n',
            dump({'jsonrpc': '2.0', 'id': 4, 'method': 'tools/call',
                  'params': {'name': 'open', 'arguments': None}}).encode() + b'\n',
            dump({'jsonrpc': '2.0', 'id': 5, 'method': 'tools/call', 'params': None}).encode() + b'\n',
            dump({'jsonrpc': '2.0', 'id': 6, 'method': 'tools/list', 'params': [1, 2]}).encode() + b'\n',
            b'{malformed json\n',
            b'\xff\xfe\x80\n',
            b'{"jsonrpc":"2.0","id":7,"method":"ping","pad":"' + b'a' * (bridge.LIMIT + 2048) + b'"}\n',
            dump({'jsonrpc': '2.0', 'id': 99, 'method': 'ping', 'params': None}).encode() + b'\n',
        ]
        fake_stdin = type('FakeStdin', (), {'buffer': io.BytesIO(b''.join(frames))})()
        fake_stdout = io.StringIO()
        with patch.object(sys, 'stdin', fake_stdin), patch.object(sys, 'stdout', fake_stdout):
            bridge._mcp(self.home, argparse.Namespace(credential=self.reader))
        replies = [json.loads(line) for line in fake_stdout.getvalue().splitlines()]
        self.assertEqual(len(replies), 10)
        # id 1: initialize
        self.assertEqual(replies[0]['id'], 1)
        self.assertEqual(replies[0]['result']['protocolVersion'], '2025-11-25')
        # id 2: ping with params: null
        self.assertEqual((replies[1]['id'], replies[1]['result']), (2, {}))
        # id 3: tools/list with params: null
        self.assertEqual(replies[2]['id'], 3)
        self.assertEqual([t['name'] for t in replies[2]['result']['tools']], ['open', 'search', 'read'])
        # id 4: tools/call open with arguments: null
        self.assertEqual(replies[3]['id'], 4)
        self.assertFalse(replies[3]['result'].get('isError', False))
        self.assertIn('seed_card', replies[3]['result']['content'][0]['text'])
        # id 5: tools/call with params: null -> -32602
        self.assertEqual((replies[4]['id'], replies[4]['error']['code']), (5, -32602))
        # id 6: tools/list with non-dict params -> -32602
        self.assertEqual((replies[5]['id'], replies[5]['error']['code']), (6, -32602))
        # malformed JSON & non-UTF-8 -> -32700
        self.assertEqual((replies[6]['id'], replies[6]['error']['code']), (None, -32700))
        self.assertEqual((replies[7]['id'], replies[7]['error']['code']), (None, -32700))
        # oversized frame -> -32600 without killing server or corrupting framing
        self.assertEqual((replies[8]['id'], replies[8]['error']['code']), (None, -32600))
        # id 99: subsequent valid frame succeeds cleanly
        self.assertEqual((replies[9]['id'], replies[9]['result']), (99, {}))
