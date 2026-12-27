"""Owner-only promotion and explicit, category-bound personal memory access."""
import json
import os
import socket
import subprocess
from unittest.mock import patch

from tests.test_end_to_end import WorkflowCase
from whyweft import bridge, library, policy, store, vcs
from whyweft.common import dump, read


NOTE = dict(subject='writing/summary', title='摘要：先给结论',
            body='## 结论\n先给结论。\n## 依据\n本人确认。\n## 适用边界\n仅适用于周报。')


class OwnerPolicy(WorkflowCase):
    def test_upgrade_is_reviewed_and_preserves_legacy_history(self):
        self.create()
        state = self.cli('enforce-format')
        self.assertEqual(state['mode'], 'legacy')
        self.assertEqual(state['head'], vcs.head(self.home))
        self.cli('enforce-format', '--apply', '0'*40, fail=True)
        self.assertEqual(self.cli('enforce-format')['mode'], 'legacy')
        result = self.cli('enforce-format', '--apply', state['head'])
        self.assertTrue(result['applied'])
        self.assertEqual(self.cli('show', 'd17')['revision'], 1)
        self.assertFalse(self.cli('enforce-format', '--apply', result['head'])['applied'])
        with self.assertRaisesRegex(ValueError, 'format'):
            self.create('invalid')
        pid = self.call('submit', **self.work)['id']
        with self.assertRaisesRegex(ValueError, 'format'):
            store.decide(self.home, pid, 'approve')
        self.assertEqual(vcs.head(self.home), result['head'])
        store.decide(self.home, pid, 'approve', dict(NOTE, subject='payment/events'))
        vcs.verify(self.home)

    def test_review_does_not_repopulate_verification_cache(self):
        pid = self.call('submit', **dict(self.work, **NOTE))['id']
        store.decide(self.home, pid, 'approve')
        cache = self.home / 'Workspace/vcs/checked.json'
        cache.unlink(missing_ok=True)
        plan = self.root / 'review.json'
        self.cli('normalize-cards', '--export-plan', plan)
        self.assertFalse(cache.exists())
        self.cli('normalize-cards', '--plan', plan)
        self.assertFalse(cache.exists())
        branch = list(vcs._heads(self.home))
        self.assertIn('agent/claude', branch)
        with patch.object(vcs, 'envelopes', return_value=[]):
            self.assertEqual(library.inspect(self.home)['cards'], 0)

    def test_withdrawal_preview_and_idempotent_delete(self):
        self.create()
        self.create('dependent', subject='orders/other', depends_on=['d17@1'])
        self.create('nested', subject='billing/other', depends_on=['dependent@1'])
        plan = self.cli('withdraw', 'd17', '--preview')
        self.assertEqual([r['id'] for r in plan['affected_dependents']], ['dependent', 'nested'])
        self.assertEqual(vcs.head(self.home), plan['head'])
        self.cli('withdraw', 'd17', '--apply', '0'*40, fail=True)
        self.cli('withdraw', 'd17', '--apply', plan['head'], '--reason', '前提失效')
        after = vcs.head(self.home)
        self.assertEqual(self.cli('withdraw', 'd17')['already_withdrawn'], 'd17')
        self.assertEqual(vcs.head(self.home), after)
        self.assertEqual(self.cli('show', 'd17')['supersedes'], 'd17@1')
        self.assertEqual(self.call('search', include_demoted=True)['approved'], [])


class PersonalVault(WorkflowCase):
    def setUp(self):
        super().setUp()
        self.shared = self.home
        self.home = self.root / 'personal'
        self.cli('init', '--personal', '--device', 'local')
        self.assertEqual(policy.mode(self.home), 'personal')
        self.sock = self.root / 'endpoint'
        self.note = dict(NOTE, area='preferences', stage='decision', task='week')

    def issue(self, access, area='preferences'):
        path = self.root / (area + '-' + access)
        grant = self.cli('grant', 'codex', area, '--personal', access, '--hours', '1',
                         '--socket', self.sock, '--credential', path)
        return read(path), grant

    def ask(self, cred, action, **data):
        return bridge._dispatch(self.home, dict(id=cred['id'], token=cred['token'],
                                               cwd=str(self.shared), action=action, data=data))

    def test_personal_template_requires_explicit_area(self):
        draft = self.cli('create', 'draft', '--template')['draft']
        self.assertEqual(draft['scope'], '')
        draft.update(NOTE)
        path = self.root / 'note.json'
        path.write_text(dump(draft))
        self.cli('create', 'draft', '--file', path, fail=True)
        path.write_text(dump(dict(draft, scope='ideas')))
        self.assertEqual(self.cli('create', 'draft', '--file', path)['ids'], ['draft'])

    def test_independent_vault_and_grant_policy(self):
        path = self.root / 'credential'
        self.cli('grant', 'codex', 'preferences', '--credential', path, fail=True)
        self.cli('grant', 'codex', 'global', '--personal', 'read', '--credential', path, fail=True)
        self.cli('grant', 'codex', 'health', '--personal', 'read', '--global', '--credential', path, fail=True)
        self.cli('remote', str(self.root / 'remote'), fail=True)
        self.cli('call', 'codex', 'preferences', 'open', fail=True)
        self.cli('profile', 'bio', '--file', path, fail=True)
        with self.assertRaisesRegex(ValueError, 'personal area'):
            self.create('g', scope='global', **NOTE)
        cred, grant = self.issue('both')
        self.cli('grant-policy', grant['id'], '--global', 'on', fail=True)
        for action in bridge.READ + bridge.WRITE:
            with self.assertRaises(ValueError):
                self.ask(cred, action)
        self.home = self.shared
        self.cli('grant', 'codex', 'preferences', '--personal', 'read', '--credential', path, fail=True)
        self.assertFalse(path.exists())
        with self.assertRaises(ValueError):
            self.ask(cred, 'personal_search', area='preferences', text='摘要')

    def test_proposals_require_signature_area_and_current_access(self):
        writer, _ = self.issue('propose')
        reader, grant = self.issue('read')
        both, _ = self.issue('both')
        other, _ = self.issue('read', 'health')
        query = dict(area='preferences', text='摘要')
        for cred, action, payload in [
            (reader, 'personal_propose', self.note),
            (writer, 'personal_search', query),
            (writer, 'personal_propose', dict(self.note, target='a', base=1)),
            (both, 'personal_propose', dict(self.note, body='密码：abc')),
            (both, 'personal_propose', dict(self.note, body=NOTE['body']+'\n密码：abc')),
            (both, 'personal_search', dict(query, text='  ')),
            (both, 'personal_search', dict(query, global_only=True)),
            (other, 'personal_search', query),
        ]:
            with self.assertRaises(ValueError):
                self.ask(cred, action, **payload)
        pid = self.ask(writer, 'personal_propose', **self.note)['id']
        self.assertFalse(self.ask(reader, 'personal_search', **query)['approved'])
        with self.assertRaises(ValueError):
            self.ask(reader, 'personal_read', area='preferences', id=pid, revision=1)
        with patch.dict(os.environ, WHYWEFT_OWNER_KEY=''):
            with self.assertRaises(ValueError):
                store.decide(self.home, pid, 'approve')
        card = store.decide(self.home, pid, 'approve')['ids'][0]
        self.assertEqual(self.ask(reader, 'personal_search', **query)['approved'][0]['id'], card)
        ref = dict(area='preferences', id=card, revision=1)
        self.assertEqual(self.ask(reader, 'personal_read', **ref)['body'], NOTE['body'])
        with self.assertRaises(ValueError):
            self.ask(other, 'personal_read', **dict(ref, area='health'))
        self.assertFalse(self.ask(other, 'personal_search', area='health', text='摘要')['approved'])
        self.cli('revoke-grant', grant['id'])
        with self.assertRaises(ValueError):
            self.ask(reader, 'personal_read', **ref)
        store.demote(self.home, card, reason='已过期')
        with self.assertRaises(ValueError):
            self.ask(both, 'personal_read', **ref)

    def test_mcp_advertises_only_granted_personal_actions(self):
        with socket.socket(socket.AF_UNIX) as listener:
            try:
                listener.bind(str(self.sock))
            except PermissionError:
                self.skipTest('Unix sockets disallowed here; run outside the sandbox')
            self.sock.chmod(0o600)
            _, grant = self.issue('read')
            config = grant['mcpServers']['whyweft-personal']
            messages = [dict(id=1, method='initialize', params=dict(protocolVersion=bridge.VERSIONS[0])),
                        dict(method='notifications/initialized'), dict(id=2, method='tools/list')]
            raw = ''.join(dump(dict(m, jsonrpc='2.0'))+'\n' for m in messages)
            result = subprocess.run([config['command'], *config['args']], input=raw, text=True,
                                    capture_output=True, check=True, env=os.environ | config['env'])
            init, tools = [json.loads(line)['result'] for line in result.stdout.splitlines()]
            self.assertEqual(init['serverInfo']['name'], 'whyweft-personal')
            self.assertEqual([t['name'] for t in tools['tools']], list(bridge.PERSONAL_READ))
