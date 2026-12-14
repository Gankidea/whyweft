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

from whyweft import __version__, layout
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
            atomic(draft, dump(dict(title=scope, category='05', scope=scope, body='notes-'+scope)))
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
            atomic(draft, dump(dict(title=scope, subject='plan/review', category='05',
                                    scope=scope, body='复查方案')))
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
