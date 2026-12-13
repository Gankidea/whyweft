"""End-to-end tests for the real broker, CLI and MCP stdio client."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest

from whyweft.common import atomic, dump, read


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
        call(w, 'open', fail=True)

    def test_mcp_stdio(self):
        messages = [('initialize', {'protocolVersion': '2025-11-25'}),
                    ('notifications/initialized', {}), ('tools/list', {}),
                    ('tools/call', {'name': 'open', 'arguments': {}}),
                    ('tools/call', {'name': 'submit', 'arguments': self.event}),
                    ('tools/call', {'name': 'open', 'arguments': {'scope': 'a'}})]
        stream = ''.join(dump({'jsonrpc': '2.0', 'method': method, 'params': params,
                               **({} if method.startswith('notifications/') else {'id': i})}) + '\n'
                         for i, (method, params) in enumerate(messages))
        config = self.read_grant['mcpServers']['whyweft']
        proc = subprocess.run([config['command'], *config['args']], cwd=self.reader.parent,
                              env=self.clean | config['env'], text=True, input=stream, capture_output=True, timeout=15)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertNotIn(read(self.reader)['token'], proc.stdout + proc.stderr)
        replies = [json.loads(line) for line in proc.stdout.splitlines()]
        self.assertEqual([r['id'] for r in replies], [0, 2, 3, 4, 5])
        self.assertEqual([s['name'] for s in replies[1]['result']['tools']], ['open', 'search', 'read'])
        self.assertIn('route', replies[2]['result']['content'][0]['text'])
        self.assertIn('error', replies[3])
        self.assertTrue(replies[4]['result']['isError'])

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
