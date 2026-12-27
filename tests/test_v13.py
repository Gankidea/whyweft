"""V1.3 universal access: directory-bound scopes, global fallback, policy updates."""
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


def structured(title):
    return f'## 结论\n{title}正文\n## 依据\n双域回归样本\n## 适用边界\n仅用于隔离测试'


class UniversalAccess(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.home = self.root/'w'
        self.sock = self.root/'s'
        self.clean = os.environ.copy()
        self.clean.pop('WHYWEFT_OWNER_KEY', None)
        self.owner = dict(self.clean, WHYWEFT_OWNER_KEY=str(self.root/'key'))
        subprocess.run(['ssh-keygen','-q','-t','ed25519','-N','','-f',self.root/'key'],check=True)
        with socket.socket(socket.AF_UNIX) as probe:
            try:
                probe.bind(str(self.root/'probe'))
            except PermissionError:
                self.skipTest('Unix sockets disallowed here; run outside the sandbox')
        self.command = [sys.executable,'-m','whyweft','--home',self.home]
        self.cli('init','--device','test',owner=True)
        self.project = self.root/'proj'
        self.project.mkdir()
        self.other = self.root/'other'
        self.other.mkdir()
        self.cli('project','add','alpha',str(self.project),owner=True)
        self.grant = self.cli('grant','muse','alpha','--write','--global',
                              '--credential',self.root/'muse.key','--socket',self.sock,owner=True)
        self.legacy = self.cli('grant','codex','alpha',
                               '--credential',self.root/'legacy.key','--socket',self.sock,owner=True)
        self.server = subprocess.Popen([*self.command,'serve','--socket',self.sock],
                                       stderr=subprocess.PIPE,env=self.clean)
        self.addCleanup(self.server.communicate,timeout=5)
        self.addCleanup(self.server.terminate)
        for _ in range(200):
            if self.server.poll() is not None:
                self.fail(self.server.stderr.read().decode())
            if self.sock.is_socket():
                break
            time.sleep(.025)
        card = self.root/'card.json'
        for scope, title in [('alpha','项目决策'), ('global','通用偏好')]:
            atomic(card, dump(dict(title=title+'：按范围读取', subject='rules/demo', category='05',
                                   scope=scope, body=structured(title))))
            self.cli('create','card_'+scope,'--file',card,owner=True)

    def cli(self,*args,owner=False,fail=False,cwd=None):
        proc = subprocess.run([*self.command,*args],capture_output=True,text=True,
                              env=self.owner if owner else self.clean,timeout=30,
                              cwd=cwd or self.root)
        if fail:
            self.assertNotEqual(proc.returncode,0)
            return proc.stderr
        self.assertEqual(proc.returncode,0,proc.stderr)
        return json.loads(proc.stdout)

    def call(self, key, action, data=None, cwd=None, fail=False):
        return self.cli('client','--credential',self.root/key,action,dump(data or {}),
                        cwd=cwd or self.root, fail=fail)

    def test_directory_binding_and_global_fallback(self):
        inside = self.call('muse.key','open',cwd=self.project)
        self.assertEqual(inside['project_scope'],'alpha')
        outside = self.call('muse.key','open',cwd=self.other)
        self.assertEqual(outside['project_scope'],'global')
        self.assertEqual({r['scope'] for r in outside['approved']},{'global'})
        self.assertEqual(outside['pending'],[])
        nested = self.project/'sub'
        nested.mkdir()
        self.assertEqual(self.call('muse.key','open',cwd=nested)['project_scope'],'alpha')

    def test_global_fallback_is_approved_only_even_for_writers(self):
        event = dict(task='t1',stage='decision',title='通用结论',body='跨项目适用的结论')
        self.call('muse.key','submit',event,cwd=self.other,fail=True)
        self.call('legacy.key','submit',event,cwd=self.other,fail=True)
        self.assertFalse(self.cli('review-queue',owner=True)['pending'])
        draft = self.root / 'draft.json'
        atomic(draft, dump(event))
        pid = self.cli('call','muse','global','submit','--file',draft,owner=True)['id']
        for action in ('open', 'search'):
            view = self.call('muse.key', action, {'global_only': False}, cwd=self.other)
            self.assertEqual(view['pending'], [])
            self.assertNotIn(pid, dump(view))
        self.call('muse.key','read',dict(id=pid,revision=1),cwd=self.other,fail=True)
        self.assertFalse(self.call('muse.key','open',cwd=self.project)['pending'])

    def test_ungranted_project_denied_and_policy_update(self):
        self.cli('project','add','beta',str(self.other),owner=True)
        fallback = self.call('muse.key','open',cwd=self.other)
        self.assertEqual(fallback['project_scope'],'global')
        self.assertEqual({r['scope'] for r in fallback['approved']},{'global'})
        self.cli('grant-policy',self.grant['id'],'--scopes','alpha','beta',owner=True)
        self.assertEqual(self.call('muse.key','open',cwd=self.other)['project_scope'],'beta')
        self.cli('grant-policy',self.grant['id'],'--global','off',owner=True)
        self.cli('project','remove','beta',str(self.other),owner=True)
        self.assertEqual(self.call('muse.key','open',cwd=self.other)['project_scope'],'alpha')

    def test_legacy_grant_unchanged_and_check_reports_scope(self):
        self.assertEqual(self.call('legacy.key','open',cwd=self.other)['project_scope'],'alpha')
        report = self.call('muse.key','check',cwd=self.other)
        self.assertEqual(report['project_scope'],'global')
        self.assertTrue(report['global_read'])
        self.assertEqual(self.call('muse.key','check',cwd=self.project)['project_scope'],'alpha')

    def test_check_expected_scope_and_project_read(self):
        args = ('client', '--credential', self.root/'muse.key', 'check', '--expect-scope')
        report = self.cli(*args, 'alpha', cwd=self.project)
        self.assertEqual(report, dict(status='ok', project_scope='alpha', global_index_size=1,
                                      truncated=False, global_read=True, project_read=True))
        self.assertIn('scope mismatch', self.cli(*args, 'alpha', cwd=self.other, fail=True))
        self.assertTrue(self.cli(*args, 'global', cwd=self.other)['global_read'])
        self.cli('project', 'add', 'beta', self.other, owner=True)
        self.cli('grant-policy', self.grant['id'], '--scopes', 'beta', owner=True)
        empty = self.cli(*args, 'beta', cwd=self.other)
        self.assertFalse(empty['project_read'])
        self.assertEqual(empty['status'], 'no_project_sample')

    def test_submit_expected_scope_never_routes_or_changes_identity(self):
        event = dict(task='guard', stage='test', title='测试', body='仅限项目')
        guarded = dict(event, expected_scope='alpha')
        err = self.cli('client', '--credential', self.root/'muse.key', 'submit', dump(event),
                       '--expect-scope', 'alpha', cwd=self.other, fail=True)
        self.assertIn('only for check', err)
        self.call('muse.key', 'submit', guarded, cwd=self.other, fail=True)
        self.call('muse.key', 'submit', dict(event, expected_scope='global'), cwd=self.project, fail=True)
        self.call('muse.key', 'submit', dict(event, expected_scope='global'), cwd=self.other, fail=True)
        self.assertFalse(self.cli('review-queue', owner=True)['pending'])
        pid = self.call('muse.key', 'submit', guarded, cwd=self.project)['id']
        self.assertEqual(self.call('muse.key', 'submit', event, cwd=self.project),
                         dict(id=pid, duplicate=True))

    def test_guarded_submission_requires_real_delta_and_current_revision(self):
        event = dict(task='verify', stage='decision', title='核对规则变更', subject='rules/demo',
                     body='同一订单只处理一次回调。', expected_scope='alpha')
        def submit(**changes):
            return self.call('muse.key', 'submit', dict(event, **changes), cwd=self.project)
        self.assertEqual(submit()['skipped'], 'read_before_update')
        card = self.call('muse.key', 'read', dict(id='card_alpha', revision=1), cwd=self.project)
        self.assertEqual(card['subject'], event['subject'])
        self.assertEqual(submit(target='card_global', base=1)['skipped'], 'check_target')
        self.assertEqual(submit(target='card_alpha', base=2)['skipped'], 'check_target')
        self.assertEqual(submit(target='card_alpha', base=1, body=structured('项目决策'))['skipped'], 'no_change')
        self.assertFalse(self.cli('review-queue', owner=True)['pending'])
        self.assertTrue(submit(target='card_alpha', base=1)['queued'])
        self.assertTrue(submit(target='card_alpha', base=1)['duplicate'])
        self.assertEqual(submit(target='card_alpha', base=1, task='again')['skipped'], 'already_pending')
        self.assertEqual(len(self.cli('review-queue', owner=True)['pending']), 1)

    def test_six_independent_mcp_clients_relay_unverified_milestones(self):
        def session(config, *calls):
            messages = [('initialize', {'protocolVersion': '2025-11-25'}),
                        ('notifications/initialized', {}), ('tools/list', {})]
            messages.extend(('tools/call', dict(name=name, arguments=data)) for name, data in calls)
            stream = ''.join(dump(dict(jsonrpc='2.0', method=method, params=params,
                                       **({} if i == 1 else {'id': i}))) + '\n'
                             for i, (method, params) in enumerate(messages))
            proc = subprocess.run([config['command'], *config['args']], cwd=self.project,
                                  env=self.clean | config['env'], input=stream,
                                  text=True, capture_output=True, timeout=30)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            results = [json.loads(line)['result'] for line in proc.stdout.splitlines()]
            self.assertIn('submit', results[0]['instructions'])
            tools = {t['name']: t for t in results[1]['tools']}
            self.assertEqual(set(tools), {'open', 'search', 'read', 'submit', 'mark', 'suggest'})
            self.assertIn('expected_scope', tools['submit']['inputSchema']['properties'])
            return [json.loads(r['content'][0]['text']) for r in results[2:]]

        hosts = ('codex', 'claude', 'gemini', 'antigravity', 'deepseek-harness', 'workbuddy')
        clients, proposals = [], []
        for tool in hosts:
            grant = self.cli('grant', tool, 'alpha', '--write', '--global',
                             '--credential', self.root/tool, '--socket', self.sock, owner=True)
            config = grant['mcpServers']['whyweft']
            clients.append(config)
            event = dict(task='relay', stage='test', title='交接 '+tool, body='已验证 '+tool,
                         event_key='round1', expected_scope='alpha')
            brief, result, card, first, retry = session(
                config, ('open', dict(task='relay', expect_stage='test')), ('search', dict(text='项目决策')),
                ('read', dict(id='card_alpha', revision=1)), ('submit', event), ('submit', event))
            self.assertEqual(brief['project_scope'], 'alpha')
            self.assertEqual(brief['grant_warning'], 'expires_within_24h')
            self.assertEqual(result['approved'][0]['id'], 'card_alpha')
            self.assertEqual((card['status'], card['body']), ('已审核', structured('项目决策')))
            self.assertTrue(first['queued'])
            self.assertEqual(retry, dict(id=first['id'], duplicate=True))
            proposals.append(first['id'])
        self.assertEqual(len(set(proposals)), len(hosts))
        for tool, pid, next_client in zip(hosts, proposals, clients[1:] + clients[:1]):
            ref = dict(id=pid, revision=1)
            brief, found, card = session(next_client, ('open', {}), ('search', dict(text=tool)), ('read', ref))
            self.assertEqual(brief['project_scope'], 'alpha')
            self.assertIn(pid, [p['id'] for p in found['pending']])
            self.assertFalse(found['approved'])
            self.assertEqual((card['tool'], card['status'], card['body']),
                             (tool, '未核实', '已验证 '+tool))
            self.call('muse.key', 'read', ref, cwd=self.other, fail=True)
        health = self.cli('doctor', '--agents')
        self.assertEqual(len(health['deliveries']), 6)
        self.assertNotIn('已验证', dump(health))
        for tool in hosts:
            row = health['agents'][tool]
            self.assertEqual(row['outstanding'], 0)
            # setUp also grants the legacy Codex reader.
            self.assertEqual(row['expiring_24h'], 2 if tool == 'codex' else 1)
            self.assertEqual(row['writable'], 1)
            for action in ('open', 'search', 'read', 'submit'):
                self.assertGreater(row['last_' + action], 0)
        receipt, = self.cli('doctor', '--agents', '--proposal', proposals[0])['deliveries']
        self.assertEqual((receipt['sender'], receipt['reader'], receipt['coverage']),
                         ('codex', 'claude', 'full'))

    def test_expectation_requires_project_writer_and_matching_stage(self):
        expect = dict(task='review', expect_stage='delivery')
        self.call('legacy.key', 'open', expect, cwd=self.project, fail=True)
        self.call('muse.key', 'open', expect, cwd=self.other, fail=True)
        self.cli('grant', 'claude', 'alpha', '--write', '--global', '--hours', '48',
                 '--credential', self.root/'new', '--socket', self.sock)
        for invalid in (dict(task='alone'), dict(expect_stage='test'), dict(expect, global_only=True),
                        dict(expect, expect_stage='other')):
            self.call('new', 'open', invalid, cwd=self.project, fail=True)
        def row():
            return self.cli('doctor', '--agents')['agents']['claude']
        self.assertEqual(row()['outstanding'], 0)
        self.assertEqual(row()['failed_action'], 'open')
        brief = self.call('new', 'open', expect, cwd=self.project)
        self.assertNotIn('grant_warning', brief)
        self.assertEqual(row()['outstanding'], 1)
        event = dict(task='review', stage='delivery', title='summary', body='alpha 范围核验通过')
        self.call('new', 'submit', dict(event, expected_scope='beta'), cwd=self.project, fail=True)
        self.assertEqual(row()['outstanding'], 1)
        self.call('new', 'submit', dict(event, expected_scope='alpha'), cwd=self.project)
        self.assertEqual(row()['outstanding'], 0)

    def test_project_registry_validation(self):
        self.cli('project','add','alpha',str(self.other),owner=True,fail=True)
        nested = self.project/'child'
        nested.mkdir()
        self.cli('project','add','gamma',str(nested),owner=True,fail=True)
        self.cli('project','add','gamma',str(self.root/'missing'),owner=True,fail=True)


if __name__ == '__main__':
    unittest.main()
