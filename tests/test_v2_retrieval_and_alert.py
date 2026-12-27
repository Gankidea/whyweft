"""Batch R4 tests: retrieval overview (project_index/subjects/index_only),
whitelist explicit project switching (Option 3A), local count-only alerts, and protocol 1.6.0."""
from datetime import date, timedelta
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import MagicMock, patch

from tests.test_end_to_end import WorkflowCase
from whyweft import activity, api, bridge, doctor, hosts, layout, maintenance, retrieval, search, store
from whyweft.common import atomic, dump, read


class OpenOverviewAndIndexOnlyTests(WorkflowCase):
    def test_open_includes_project_index_subjects_and_scope_source(self):
        self.create('c1', subject='arch/broker', title='代理架构：受限投影', category='03',
                    body='## 结论\n代理仅投影受限视图。\n\n## 依据\n- 测试。\n\n## 适用边界\n- 长期。')
        self.create('c2', subject='mcp/contract', title='【orders·知识】契约：六动作', category='21',
                    body='## 结论\n六个动作固定。\n\n## 依据\n- 规范。\n\n## 适用边界\n- V2。')
        self.create('c3', subject='arch/broker', title='代理细节：同主题补充', category='21',
                    body='补充说明。')
        self.create('g1', scope='global', subject='comm/lang', title='沟通语言：默认简体中文', category='05',
                    body='简体中文沟通。')

        opened = self.call('open')
        self.assertLessEqual(len(dump(opened).encode()), 6144)
        self.assertEqual(opened['project_scope'], 'orders')
        self.assertEqual(opened['scope_source'], 'default')
        self.assertEqual(opened['subjects'], ['arch/broker', 'mcp/contract'])
        self.assertFalse(opened['subjects_truncated'])
        self.assertFalse(opened['project_index_truncated'])
        self.assertEqual(len(opened['project_index']), 3)
        by_id = {row['id']: row for row in opened['project_index']}
        self.assertEqual(set(by_id['c1'].keys()), {'id', 'revision', 'group', 'subject', 'title'})
        self.assertEqual(by_id['c1']['group'], '决策')
        self.assertEqual(by_id['c1']['subject'], 'arch/broker')
        self.assertEqual(by_id['c1']['title'], '代理架构：受限投影')
        # Display prefix must not be duplicated in project_index titles.
        self.assertEqual(by_id['c2']['title'], '契约：六动作')
        self.assertNotIn('【orders·知识】', by_id['c2']['title'])
        # global_index preserves legacy structure {id, revision, title}.
        self.assertEqual([g['id'] for g in opened['global_index']], ['g1'])
        self.assertEqual(set(opened['global_index'][0].keys()), {'id', 'revision', 'title'})

        # global_only=True and scope='global' must omit project overview fields.
        g_only = self.call('open', global_only=True)
        self.assertNotIn('project_index', g_only)
        self.assertNotIn('subjects', g_only)
        g_scope = api.call(self.home, 'codex', 'global', 'open', {})
        self.assertNotIn('project_index', g_scope)
        self.assertNotIn('subjects', g_scope)

    def test_open_excludes_demoted_superseded_revoked_and_invalid_dep_from_overview(self):
        self.create('live', subject='sys/live', title='活跃基线：有效')
        self.create('dep_parent', subject='sys/parent', title='父依赖：将降级')
        self.create('dep_child', subject='sys/child', title='子卡片：依赖父卡', depends_on=['dep_parent@1'])
        self.create('old_card', subject='sys/old', title='旧方案：将被替代')
        self.create('gone_card', subject='sys/gone', title='误建：将撤回')
        store.demote(self.home, 'dep_parent', reason='过时')
        head = store.vcs.head(self.home)
        store.supersede(self.home, ['old_card'], 'live', reason='合入新卡', apply=head)
        store.owner_change(self.home, 'withdraw', 'gone_card')

        opened = self.call('open')
        self.assertEqual([r['id'] for r in opened['project_index']], ['live'])
        self.assertEqual(opened['subjects'], ['sys/live'])

    def test_open_covers_both_directories_with_long_titles_and_receipt(self):
        db = self.root / 'briefing.sqlite'
        docs = [
            dict(id=f'c_{prefix}{i:027x}', scope=scope, revision=1, category='03',
                 subject=f'policy/{prefix}-review-schedule-{i:02d}', tier='long',
                 created_at=store.now(), title=f'复核{i:02d}：' + '按适用范围定期核对。' * 6,
                 body='## 结论\n' + '定期核对变更依据与适用范围。' * 5)
            for scope, prefix, count in [('orders', 'a', 18), ('global', 'b', 15)]
            for i in range(count)
        ]
        search.rebuild(db, docs)
        for receipt in (False, True):
            result = api.call(self.home, 'codex', 'orders', 'open', {'receipt': receipt},
                              db=db, grant_id='demo', expiring=True, scope_source='cwd')
            self.assertLessEqual(len(dump(result).encode()), 6144)
            self.assertEqual(result['grant_warning'], 'expires_within_24h')
            for key, scope in [('project_index', 'orders'), ('global_index', 'global')]:
                self.assertFalse(result[key + '_truncated'])
                self.assertEqual({(row['id'], row['revision']) for row in result[key]},
                                 {(doc['id'], 1) for doc in docs if doc['scope'] == scope})
                self.assertTrue(all(row['title'].startswith('复核') for row in result[key]))
            self.assertTrue(result['approved'])
            if receipt:
                self.assertTrue(retrieval.verify(result))
                row = result['approved'][0]
                self.assertEqual(retrieval.citation(result['receipt']['id'], 'demo', 'orders',
                                                    row['id'], 1), result['receipt']['digest'])
                hidden = next(d for d in docs if d['id'] not in {r['id'] for r in result['approved']})
                with self.assertRaises(ValueError):
                    retrieval.citation(result['receipt']['id'], 'demo', 'orders', hidden['id'], 1)

    def test_directories_survive_two_pending_revisions(self):
        def row(i, pending=False):
            return dict(id=('p_' + str(i).zfill(32) if pending else 'c_' + str(i).zfill(28)),
                        scope='example', revision=2, title='接续记录：' + '核实范围和版本' * 5,
                        summary='实际验证结果' * 6, category='40', sources=['public-source-' * 2],
                        reason='recent', created_at='2026-01-01')
        pending = [dict(row(i, True), tool='codex', conflict=True, base=2,
                        target=row(i)['id'], status='未核实') for i in range(2)]
        result = dict(head='a'*40, watermark='b'*64, route='规'*218, profile={},
                      last_sync='2026-01-01T00:00:00+00:00', conflicts=2,
                      project_scope='example', scope_source='cwd', pending=pending,
                      approved=[row(0), dict(row(1), scope='global')],
                      project_index=[dict(id=row(i)['id'], revision=2, group='记录',
                                          subject=f'example-topic/detail-{i:02d}', title='项目标题'*10)
                                     for i in range(18)],
                      global_index=[dict(id=row(i+18)['id'], revision=2, title='共享标题'*10)
                                    for i in range(15)], subjects=[], subjects_truncated=True,
                      project_index_truncated=False, global_index_truncated=False)
        retrieval.attach(result, 'open', {}, 'example', result['head'], result['watermark'],
                         '2026-01-01', 'demo')
        self.assertTrue(retrieval.verify(result))
        self.assertLessEqual(len(dump(result).encode()), 6144)
        self.assertEqual((len(result['project_index']), len(result['global_index'])), (18, 15))
        self.assertEqual([p['status'] for p in result['pending']], ['未核实'] * 2)
        self.assertTrue(all(p['conflict'] and p['target'] and p['summary'] for p in result['pending']))

    def test_matching_subject_is_a_scope_hint_not_a_pending_conflict(self):
        self.create('local', subject='review/cycle')
        self.create('shared', scope='global', subject='review/cycle')
        self.create('other', scope='elsewhere', subject='review/cycle')
        opened = self.call('open')
        self.assertTrue(opened['project_index'][0]['also_global'])
        self.assertEqual(opened['conflicts'], 0)
        self.assertNotIn('also_global', dump(self.call('open', global_only=True)))
        page = self.call('search', index_only=True)
        self.assertEqual({row['id']: row['scope'] for row in page['approved']},
                         {'local': 'orders', 'shared': 'global'})
        store.demote(self.home, 'shared', reason='低频')
        self.assertNotIn('also_global', self.call('open')['project_index'][0])

    def test_open_respects_6144_budget_under_heavy_project_and_global_load(self):
        for i in range(18):
            self.create(f'g{i:02d}', scope='global', subject=f'shared/rule-{i:02d}',
                        title=f'通用规范{i:02d}：' + '共享规则说明' * 8, category='05',
                        body='共享规范正文。')
        for i in range(36):
            self.create(f'p{i:02d}', subject=f'domain/topic-{i:02d}-extra-long-slug',
                        title=f'项目决策{i:02d}：' + '详细背景结论描述' * 8, category='21',
                        body='项目正文内容。')

        opened = self.call('open')
        self.assertLessEqual(len(dump(opened).encode()), 6144)
        self.assertTrue(opened['global_index'])
        self.assertTrue(opened['project_index_truncated'])

        with_receipt = api.call(self.home, 'codex', 'orders', 'open', {'receipt': True}, grant_id='g1')
        self.assertLessEqual(len(dump(with_receipt).encode()), 6144)
        self.assertTrue(retrieval.verify(with_receipt))

    def test_open_extreme_pressure_chinese_approved_pending_profile_warning_and_receipt_within_6144(self):
        # Maximize every slot simultaneously: route + profile + 5 Chinese approved + 3 Chinese pending
        # + 24 global_index + 48 long subjects + 32 project_index + grant_warning + receipt.
        store.owner_change(self.home, 'profile', 'intro', '本人身份简介：' + '偏好说明' * 40)
        for i in range(24):
            self.create(f'gx{i:02d}', scope='global', subject=f'shared/rule-{i:02d}',
                        title=f'全局规则{i:02d}：' + '多字节中文共享规则描述' * 4, category='05',
                        body='## 结论\n' + '共享规则核心结论多字节中文描述。' * 5 + '\n\n## 适用边界\n- 长期。')
        for i in range(50):
            self.create(f'px{i:02d}', subject=f'domain-{i:02d}/topic-long-name-{i:02d}-abcd',
                        title=f'项目决策{i:02d}：' + '多字节中文项目标题说明' * 4, category='21',
                        body='## 结论\n' + '项目核心结论多字节中文摘要内容。' * 5 + '\n\n## 适用边界\n- 当前。')
        for i in range(4):
            self.call('submit', task=f'tp{i}', stage='delivery',
                      subject=f'pending/topic-{i:02d}',
                      title=f'待审进展{i:02d}：' + '多字节中文待审摘要说明' * 3,
                      body='## 结论\n' + '待审提案核心多字节中文正文。' * 5 + '\n\n## 适用边界\n- 待审。')

        res = api.call(
            self.home, 'codex', 'orders', 'open', {'receipt': True},
            profile=['intro'], grant_id='g_extreme', expiring=True, scope_source='explicit',
        )
        self.assertLessEqual(len(dump(res).encode()), 6144)
        self.assertTrue(retrieval.verify(res))
        self.assertEqual(res['grant_warning'], 'expires_within_24h')
        self.assertEqual(res['scope_source'], 'explicit')

    def test_open_subjects_capped_at_48_and_project_index_capped_at_32(self):
        for i in range(52):
            self.create(f'c{i:02d}', subject=f's/{i:02d}', title=f'卡{i:02d}', body='短')
        opened = self.call('open')
        self.assertLessEqual(len(dump(opened).encode()), 6144)
        self.assertLessEqual(len(opened['subjects']), 48)
        self.assertTrue(opened['subjects_truncated'])
        self.assertLessEqual(len(opened['project_index']), 32)
        self.assertTrue(opened['project_index_truncated'])

    def test_retrieval_attach_shortens_titles_before_evicting_either_directory(self):
        # Case 1: Shortening the directory titles is sufficient for both scopes.
        res1 = dict(
            approved=[dict(id='a', revision=1)], pending=[], head='h', watermark='w',
            global_index=[dict(id=f'g{i}', revision=1, title='全局' * 15) for i in range(10)],
            global_index_truncated=False,
            subjects=[f'dom/s{i:02d}' for i in range(10)],
            subjects_truncated=False,
            project_index=[dict(id=f'p{i}', revision=1, group='知识', subject=f'dom/s{i:02d}',
                                title='项目' * 35) for i in range(30)],
            project_index_truncated=False,
        )
        retrieval.attach(res1, 'open', {}, 'orders', 'h', 'w', '2026-12-26', 'g')
        self.assertLessEqual(len(dump(res1).encode()), 6144)
        self.assertFalse(res1['project_index_truncated'])
        self.assertEqual(len(res1['project_index']), 30)
        self.assertTrue(res1['project_index'][0]['title'].endswith('…'))
        self.assertFalse(res1['subjects_truncated'])
        self.assertFalse(res1['global_index_truncated'])
        self.assertTrue(retrieval.verify(res1))

        # Case 2: A large shared directory must not crowd out the only project row.
        res2 = dict(
            approved=[dict(id='a', revision=1)], pending=[], head='h', watermark='w',
            global_index=[dict(id=f'g{i}', revision=1, title='全局' * 35) for i in range(20)],
            global_index_truncated=False,
            subjects=[f'domain-long/subject-name-{i:02d}-padding-text' for i in range(48)],
            subjects_truncated=False,
            project_index=[dict(id='p0', revision=1, group='知识', subject='a/b', title='项' * 40)],
            project_index_truncated=False,
        )
        retrieval.attach(res2, 'open', {}, 'orders', 'h', 'w', '2026-12-26', 'g')
        self.assertLessEqual(len(dump(res2).encode()), 6144)
        self.assertEqual([row['id'] for row in res2['project_index']], ['p0'])
        self.assertFalse(res2['project_index_truncated'])
        self.assertFalse(res2['subjects_truncated'])
        self.assertFalse(res2['global_index_truncated'])
        self.assertTrue(retrieval.verify(res2))

    def test_search_index_only_paginates_compact_entries_within_4096_budget(self):
        for i in range(45):
            self.create(f'k{i:02d}', subject=f'm/i{i:02d}',
                        title=f'条目{i:02d}', category='21',
                        body=f'SECRET_BODY_TEXT_{i:02d} 不应出现在 index_only 中',
                        sources=[f'src/file_{i:02d}.py'])

        page1 = self.call('search', index_only=True, offset=0, receipt=True)
        self.assertTrue(page1['index_only'])
        self.assertGreaterEqual(len(page1['approved']), 30)
        self.assertLessEqual(len(dump(page1['approved']).encode()), 4096)
        self.assertTrue(page1['truncated'])
        self.assertEqual(page1['next_offset'], len(page1['approved']))
        self.assertTrue(retrieval.verify(page1))
        self.assertNotIn('SECRET_BODY_TEXT_', dump(page1))
        for row in page1['approved']:
            self.assertEqual(set(row.keys()), {'id', 'revision', 'scope', 'group', 'subject', 'title', 'status'})
            self.assertNotIn('body', row)
            self.assertNotIn('summary', row)
            self.assertNotIn('sources', row)

        page2 = self.call('search', index_only=True, offset=page1['next_offset'])
        self.assertFalse(page2['truncated'])
        self.assertIsNone(page2['next_offset'])
        all_ids = [r['id'] for r in page1['approved']] + [r['id'] for r in page2['approved']]
        self.assertEqual(len(all_ids), 45)
        self.assertEqual(len(set(all_ids)), 45)

    def test_search_index_only_respects_include_demoted_and_excludes_revoked(self):
        self.create('active_c', subject='s/active', title='活跃：保留')
        self.create('demoted_c', subject='s/demoted', title='历史：降级')
        self.create('superseded_c', subject='s/super', title='旧版：替代')
        self.create('revoked_c', subject='s/revoked', title='撤回：不可见')
        store.demote(self.home, 'demoted_c', reason='低频')
        head = store.vcs.head(self.home)
        store.supersede(self.home, ['superseded_c'], 'active_c', reason='合并', apply=head)
        store.owner_change(self.home, 'withdraw', 'revoked_c')

        default_res = self.call('search', index_only=True)
        self.assertEqual([r['id'] for r in default_res['approved']], ['active_c'])

        hist_res = self.call('search', index_only=True, include_demoted=True)
        statuses = {r['id']: r['status'] for r in hist_res['approved']}
        self.assertEqual(statuses, {'active_c': '已审核', 'demoted_c': '已降级', 'superseded_c': '已被替代'})
        self.assertNotIn('revoked_c', statuses)


class ExplicitProjectSwitchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.home = self.root / 'vault'
        self.sock = self.root / 'b.sock'
        self.clean = os.environ.copy()
        self.clean.pop('WHYWEFT_OWNER_KEY', None)
        self.owner = dict(self.clean, WHYWEFT_OWNER_KEY=str(self.root / 'key'))
        subprocess.run(['ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-f', self.root / 'key'], check=True)
        self.command = [sys.executable, '-m', 'whyweft', '--home', str(self.home)]
        self.cli('init', '--device', 'test', owner=True)
        self.proj_alpha = self.root / 'alpha_dir'
        self.proj_alpha.mkdir()
        self.proj_beta = self.root / 'beta_dir'
        self.proj_beta.mkdir()
        self.unregistered = self.root / 'outside'
        self.unregistered.mkdir()
        self.cli('project', 'add', 'alpha', str(self.proj_alpha), owner=True)
        self.cli('project', 'add', 'beta', str(self.proj_beta), owner=True)

        self.default_grant = self.cli(
            'grant', 'codex', 'alpha', '--scopes', 'beta', '--global', '--write',
            '--credential', str(self.root / 'default.key'), '--socket', str(self.sock), owner=True,
        )
        self.explicit_grant = self.cli(
            'grant', 'antigravity', 'alpha', '--scopes', 'beta', '--global', '--write',
            '--allow-project-select',
            '--credential', str(self.root / 'explicit.key'), '--socket', str(self.sock), owner=True,
        )
        self.readonly_explicit = self.cli(
            'grant', 'deepseek-harness', 'alpha', '--scopes', 'beta', '--global',
            '--allow-project-select',
            '--credential', str(self.root / 'ro_explicit.key'), '--socket', str(self.sock), owner=True,
        )
        self.legacy_grant = self.cli(
            'grant', 'claude', 'alpha',
            '--credential', str(self.root / 'legacy.key'), '--socket', str(self.sock), owner=True,
        )

        self.server = subprocess.Popen(
            [*self.command, 'serve', '--socket', str(self.sock)],
            stderr=subprocess.PIPE, env=self.clean,
        )
        self.addCleanup(self.server.communicate, timeout=5)
        self.addCleanup(self.server.terminate)
        for _ in range(200):
            if self.server.poll() is not None:
                self.fail(self.server.stderr.read().decode())
            if self.sock.is_socket():
                break
            time.sleep(0.025)

        card = self.root / 'card.json'
        for cid, scope, subj, title in [
            ('card_alpha', 'alpha', 'arch/local', 'Alpha 架构：独立隔离'),
            ('card_beta', 'beta', 'arch/local', 'Beta 架构：独立隔离'),
            ('card_gamma', 'gamma', 'arch/restricted', 'Gamma 机密：未授权不可见'),
            ('card_global', 'global', 'policy/shared', '全局规则：通用约束'),
        ]:
            body = f'## 结论\n{title}。\n\n## 依据\n- 合成授权测试。\n\n## 适用边界\n- 当前范围。'
            atomic(card, dump(dict(title=title, subject=subj, category='05', scope=scope, body=body)))
            self.cli('create', cid, '--file', str(card), owner=True)

    def cli(self, *args, owner=False, fail=False, cwd=None):
        proc = subprocess.run(
            [*self.command, *args], capture_output=True, text=True,
            env=self.owner if owner else self.clean, timeout=30,
            cwd=cwd or self.root,
        )
        if fail:
            self.assertNotEqual(proc.returncode, 0)
            return proc.stderr
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def call(self, key, action, data=None, cwd=None, fail=False):
        return self.cli(
            'client', '--credential', str(self.root / key), action, dump(data or {}),
            cwd=cwd or self.unregistered, fail=fail,
        )

    def test_grant_and_grant_policy_persist_allow_explicit_project(self):
        self.assertFalse(self.default_grant['allow_explicit_project'])
        self.assertTrue(self.explicit_grant['allow_explicit_project'])
        stored = read(self.home / 'Workspace/grants' / (self.explicit_grant['id'] + '.json'))
        self.assertTrue(stored['allow_explicit_project'])

        updated = self.cli('grant-policy', self.default_grant['id'], '--project-select', 'on', owner=True)
        self.assertTrue(updated['allow_explicit_project'])
        self.assertEqual(updated['scopes'], ['beta'])
        self.assertTrue(updated['global_access'])

        reverted = self.cli('grant-policy', self.default_grant['id'], '--project-select', 'off', owner=True)
        self.assertFalse(reverted['allow_explicit_project'])

    def test_explicit_project_denied_by_default_and_never_leaks_whitelist(self):
        # Default grant has allow_explicit_project=False -> denied even for whitelisted alpha.
        err1 = self.call('default.key', 'open', {'project': 'alpha'}, fail=True)
        self.assertNotIn('alpha', err1)
        self.assertNotIn('beta', err1)

        # Direct _resolve_scope check: error must be generic Access denied with zero whitelist leakage.
        default_rule = read(self.home / 'Workspace/grants' / (self.default_grant['id'] + '.json'))
        with self.assertRaises(ValueError) as ctx1:
            bridge._resolve_scope(self.home, default_rule, str(self.unregistered), explicit_project='alpha')
        self.assertEqual(str(ctx1.exception), 'Access denied')

        explicit_rule = read(self.home / 'Workspace/grants' / (self.explicit_grant['id'] + '.json'))
        for bad in ('gamma', 'nonexistent', '../escape', ''):
            with self.assertRaises(ValueError) as ctx2:
                bridge._resolve_scope(self.home, explicit_rule, str(self.unregistered), explicit_project=bad)
            self.assertEqual(str(ctx2.exception), 'Access denied')
            self.assertNotIn('alpha', str(ctx2.exception))
            self.assertNotIn('beta', str(ctx2.exception))

        # End-to-end broker rejects unwhitelisted gamma across all read/write actions without leaking whitelist.
        for action, payload in [
            ('open', {'project': 'gamma'}),
            ('search', {'project': 'gamma', 'text': '机密'}),
            ('read', {'project': 'gamma', 'id': 'card_gamma', 'revision': 1}),
            ('submit', {'project': 'gamma', 'expected_scope': 'gamma', 'task': 't', 'stage': 'test',
                        'title': 't', 'body': 'b'}),
        ]:
            err = self.call('explicit.key', action, payload, fail=True)
            self.assertNotIn('alpha', err)
            self.assertNotIn('beta', err)
            self.assertNotIn('gamma', err)

    def test_explicit_project_reads_within_whitelist_and_reports_scope_source(self):
        # Without project in unregistered dir -> global_fallback.
        fallback = self.call('explicit.key', 'open', {}, cwd=self.unregistered)
        self.assertEqual((fallback['project_scope'], fallback['scope_source']), ('global', 'global_fallback'))

        # Without project in registered dir -> cwd.
        by_cwd = self.call('explicit.key', 'open', {}, cwd=self.proj_alpha)
        self.assertEqual((by_cwd['project_scope'], by_cwd['scope_source']), ('alpha', 'cwd'))

        # Legacy grant without --global in unregistered dir -> default.
        by_def = self.call('legacy.key', 'open', {}, cwd=self.unregistered)
        self.assertEqual((by_def['project_scope'], by_def['scope_source']), ('alpha', 'default'))

        # Explicit project from unregistered dir hits alpha & beta cleanly with isolation.
        exp_a = self.call('explicit.key', 'open', {'project': 'alpha'}, cwd=self.unregistered)
        self.assertEqual((exp_a['project_scope'], exp_a['scope_source']), ('alpha', 'explicit'))
        self.assertEqual([r['id'] for r in exp_a['project_index']], ['card_alpha'])
        self.assertEqual(exp_a['subjects'], ['arch/local'])

        exp_b = self.call('explicit.key', 'open', {'project': 'beta'}, cwd=self.unregistered)
        self.assertEqual((exp_b['project_scope'], exp_b['scope_source']), ('beta', 'explicit'))
        self.assertEqual([r['id'] for r in exp_b['project_index']], ['card_beta'])

        # Explicit search, read, and mark work on beta while isolating alpha.
        found_b = self.call('explicit.key', 'search', {'project': 'beta', 'text': 'Beta'}, cwd=self.unregistered)
        self.assertEqual([r['id'] for r in found_b['approved']], ['card_beta'])
        read_b = self.call('explicit.key', 'read', {'project': 'beta', 'id': 'card_beta', 'revision': 1},
                           cwd=self.unregistered)
        self.assertEqual(read_b['scope'], 'beta')
        self.call('explicit.key', 'read', {'project': 'beta', 'id': 'card_alpha', 'revision': 1},
                  cwd=self.unregistered, fail=True)
        marked = self.call('explicit.key', 'mark',
                           {'project': 'beta', 'id': 'card_beta', 'revision': 1, 'task': 't_mark'},
                           cwd=self.unregistered)
        self.assertTrue(marked['counted'])

        # Explicit global is also selectable when global_access=True.
        exp_g = self.call('explicit.key', 'open', {'project': 'global'}, cwd=self.proj_alpha)
        self.assertEqual((exp_g['project_scope'], exp_g['scope_source']), ('global', 'explicit'))
        self.assertNotIn('project_index', exp_g)

    def test_explicit_project_submit_double_lock_and_idempotency_cleanliness(self):
        base_event = dict(
            task='r4_task', stage='delivery', title='显式切项目：交付验收通过',
            subject='bridge/explicit-select',
            body='## 结论\n白名单切项目写入锁定通过。\n\n## 依据\n- 双重校验。\n\n## 适用边界\n- 仅限白名单。',
            event_key='k_r4',
        )
        # Missing expected_scope -> rejected.
        self.call('explicit.key', 'submit', dict(base_event, project='alpha'), fail=True)
        # expected_scope != project -> rejected.
        self.call('explicit.key', 'submit', dict(base_event, project='alpha', expected_scope='beta'), fail=True)
        # project == 'global' -> rejected even when expected_scope == 'global'.
        self.call('explicit.key', 'submit', dict(base_event, project='global', expected_scope='global'), fail=True)
        # Read-only grant with allow_explicit_project -> rejected.
        self.call('ro_explicit.key', 'submit', dict(base_event, project='alpha', expected_scope='alpha'), fail=True)
        self.assertEqual(self.cli('review-queue', owner=True)['pending'], [])

        # Valid writable grant with project == expected_scope succeeds and tracks milestone.
        opened = self.call('explicit.key', 'open',
                           {'project': 'alpha', 'task': 'r4_task', 'expect_stage': 'delivery'})
        self.assertEqual(opened['scope_source'], 'explicit')
        self.assertEqual(self.cli('doctor', '--agents')['agents']['antigravity']['outstanding'], 1)

        first = self.call('explicit.key', 'submit',
                          dict(base_event, project='alpha', expected_scope='alpha'))
        self.assertTrue(first['queued'])
        self.assertEqual(self.cli('doctor', '--agents')['agents']['antigravity']['outstanding'], 0)

        # Retrying from the project cwd WITHOUT project/expected_scope must hit exact same idempotent ID!
        retry = self.call('explicit.key', 'submit', base_event, cwd=self.proj_alpha)
        self.assertEqual(retry, {'id': first['id'], 'duplicate': True})

    def test_explicit_project_activity_and_doctor_reporting_redacted(self):
        self.call('explicit.key', 'open', {'project': 'alpha'}, cwd=self.unregistered)
        agents = self.cli('doctor', '--agents')
        self.assertEqual(agents['agents']['antigravity']['last_scope_source'], 'explicit')
        self.assertEqual(agents['agents']['antigravity']['explicit_project'], 1)
        self.assertEqual(agents['agents']['deepseek-harness']['explicit_project'], 1)
        self.assertEqual(agents['agents']['codex']['explicit_project'], 0)
        self.assertEqual(sorted(agents['summary']['explicit_project_tools']),
                         ['antigravity', 'deepseek-harness'])

        doc = self.cli('doctor')
        grants_item = next(c for c in doc['checks'] if c['name'] == 'grants')
        self.assertEqual(grants_item['details']['explicit_project_active'], 2)
        serialized = dump(agents) + dump(doc)
        self.assertNotIn(self.explicit_grant['id'], serialized)
        self.assertNotIn('card_gamma', serialized)
        self.assertNotIn('alpha_dir', serialized)


class LocalAlertTests(WorkflowCase):
    def test_alert_zero_counts_is_silent_and_does_not_create_state_file(self):
        res = maintenance.alert(self.home, now_ts=1_700_000_000)
        self.assertEqual(res, {
            'alert': False,
            'notified': False,
            'suppressed': False,
            'counts': {
                'grants_expiring_24h': 0,
                'milestones_overdue': 0,
                'pending_conflicts': 0,
                'cards_due_review': 0,
            },
        })
        self.assertFalse((self.home / 'Workspace/alert-state.json').exists())

    def test_alert_aggregates_four_integer_counts_without_leaking_content(self):
        now_ts = 1_800_000_000
        # 1. Expiring grant (<24h) + non-expiring grant (>24h).
        grants_dir = self.home / 'Workspace/grants'
        grants_dir.mkdir(mode=0o700, exist_ok=True)
        atomic(grants_dir / 'secret_grant_id_expiring.json', dump({
            'tool': 'codex', 'scope': 'orders', 'write': True,
            'expires': now_ts + 3600, 'hash': 'h_secret_1',
        }))
        atomic(grants_dir / 'long_grant.json', dump({
            'tool': 'claude', 'scope': 'orders', 'write': False,
            'expires': now_ts + 86400 * 5, 'hash': 'h_secret_2',
        }))
        # 2. Overdue milestone (>900s).
        activity.record(self.home, 'codex', 'orders', 'open',
                        {'task': 'secret_task_name', 'expect_stage': 'test'}, {}, now=now_ts - 1000)
        # 3. Card due for review (valid_until in past) + 4. Pending conflict proposal.
        self.create('due_card', subject='sec/due', title='SECRET_TITLE_DO_NOT_LEAK',
                    body='SECRET_BODY_DO_NOT_LEAK', valid_until='2020-01-01')
        self.create('live_card', subject='sec/live', title='ANOTHER_SECRET_TITLE',
                    body='ANOTHER_SECRET_BODY')
        self.call('submit', task='t_conf', stage='decision', title='CONFLICT_SECRET_TITLE',
                  body='CONFLICT_SECRET_BODY', target='live_card', base=1)
        # Ensure SQLite index is populated.
        store.database(self.home, force=True)

        res = maintenance.alert(self.home, now_ts=now_ts)
        self.assertTrue(res['alert'])
        self.assertFalse(res['notified'])
        self.assertFalse(res['suppressed'])
        self.assertEqual(res['counts'], {
            'grants_expiring_24h': 1,
            'milestones_overdue': 1,
            'pending_conflicts': 1,
            'cards_due_review': 1,
        })
        self.assertIn('1 项待审冲突', res['message'])
        self.assertIn('1 份授权 24h 内到期', res['message'])
        self.assertIn('1 项逾期未提里程碑', res['message'])
        self.assertIn('1 张卡片待复核', res['message'])

        state_text = (self.home / 'Workspace/alert-state.json').read_text(encoding='utf-8')
        combined = dump(res) + state_text
        for secret in (
            'SECRET_TITLE_DO_NOT_LEAK', 'SECRET_BODY_DO_NOT_LEAK',
            'CONFLICT_SECRET_TITLE', 'CONFLICT_SECRET_BODY',
            'secret_grant_id_expiring', 'secret_task_name', str(self.home),
        ):
            self.assertNotIn(secret, combined)

    def test_alert_cooldown_suppresses_duplicates_and_retriggers_on_change_or_expiry(self):
        now_ts = 1_800_000_000
        grants_dir = self.home / 'Workspace/grants'
        grants_dir.mkdir(mode=0o700, exist_ok=True)
        g1 = grants_dir / 'g1.json'
        atomic(g1, dump({'tool': 'codex', 'scope': 'orders', 'write': False,
                         'expires': now_ts + 20000, 'hash': 'h1'}))

        # First call triggers alert.
        first = maintenance.alert(self.home, cooldown_hours=4, now_ts=now_ts)
        self.assertTrue(first['alert'])
        self.assertFalse(first['suppressed'])

        # Same fingerprint within 4h -> suppressed.
        second = maintenance.alert(self.home, cooldown_hours=4, now_ts=now_ts + 3600)
        self.assertFalse(second['alert'])
        self.assertTrue(second['suppressed'])

        # Fingerprint changes (add second expiring grant) -> immediately retriggers.
        g2 = grants_dir / 'g2.json'
        atomic(g2, dump({'tool': 'claude', 'scope': 'orders', 'write': False,
                         'expires': now_ts + 20000, 'hash': 'h2'}))
        third = maintenance.alert(self.home, cooldown_hours=4, now_ts=now_ts + 3700)
        self.assertTrue(third['alert'])
        self.assertEqual(third['counts']['grants_expiring_24h'], 2)

        # Past cooldown window (>= 4h after third) -> retriggers even with same fingerprint.
        fourth = maintenance.alert(self.home, cooldown_hours=4, now_ts=now_ts + 3700 + 4 * 3600 + 1)
        self.assertTrue(fourth['alert'])

        # Clearing counts resets state so reappearance triggers immediately.
        g1.unlink()
        g2.unlink()
        cleared = maintenance.alert(self.home, cooldown_hours=4, now_ts=now_ts + 3700 + 4 * 3600 + 10)
        self.assertFalse(cleared['alert'])
        atomic(g1, dump({'tool': 'codex', 'scope': 'orders', 'write': False,
                         'expires': now_ts + 50000, 'hash': 'h1'}))
        reappeared = maintenance.alert(self.home, cooldown_hours=4, now_ts=now_ts + 3700 + 4 * 3600 + 20)
        self.assertTrue(reappeared['alert'])

    def test_alert_notify_uses_parameterized_osascript_argv_without_injection(self):
        now_ts = 1_800_000_000
        grants_dir = self.home / 'Workspace/grants'
        grants_dir.mkdir(mode=0o700, exist_ok=True)
        atomic(grants_dir / 'g1.json', dump({
            'tool': 'codex', 'scope': 'orders', 'write': False,
            'expires': now_ts + 7200, 'hash': 'h1',
        }))
        store.database(self.home, force=True)
        fake_osascript = self.root / 'fake_osascript'
        fake_osascript.write_text('#!/bin/sh\nexit 0\n', encoding='utf-8')

        fake_proc = MagicMock(returncode=0)
        with patch.object(maintenance.sys, 'platform', 'darwin'), \
             patch.object(maintenance, '_OSASCRIPT', fake_osascript), \
             patch.object(maintenance.subprocess, 'run', return_value=fake_proc) as mock_run:
            # First run with notify=True invokes osascript with parameterized argv.
            res = maintenance.alert(self.home, notify=True, cooldown_hours=4, now_ts=now_ts)
            self.assertTrue(res['alert'])
            self.assertTrue(res['notified'])
            mock_run.assert_called_once()
            cmd = mock_run.call_args[0][0]
            self.assertEqual(cmd[0], str(fake_osascript))
            self.assertEqual(cmd[1], '-e')
            self.assertIn('on run argv', cmd[2])
            self.assertIn('item 1 of argv', cmd[2])
            # Script itself must never interpolate the dynamic message text.
            self.assertNotIn(res['message'], cmd[2])
            self.assertEqual(cmd[3], res['message'])

            # Suppressed run within cooldown must NOT invoke osascript again.
            mock_run.reset_mock()
            sup = maintenance.alert(self.home, notify=True, cooldown_hours=4, now_ts=now_ts + 60)
            self.assertTrue(sup['suppressed'])
            self.assertFalse(sup['notified'])
            mock_run.assert_not_called()

        # Non-darwin platform returns notified=False without calling subprocess.
        with patch.object(maintenance.sys, 'platform', 'linux'), \
             patch.object(maintenance, '_OSASCRIPT', fake_osascript), \
             patch.object(maintenance.subprocess, 'run') as mock_run:
            res_linux = maintenance.alert(self.home, notify=True, cooldown_hours=0, now_ts=now_ts + 120)
            self.assertTrue(res_linux['alert'])
            self.assertFalse(res_linux['notified'])
            mock_run.assert_not_called()

        # Custom notifier callback works cross-platform.
        seen: list[str] = []
        res_cb = maintenance.alert(
            self.home, notify=True, cooldown_hours=0, now_ts=now_ts + 240,
            notifier=lambda msg: (seen.append(msg), True)[1],
        )
        self.assertTrue(res_cb['notified'])
        self.assertEqual(seen, [res_cb['message']])

    def test_tick_with_notify_and_schedule_flag(self):
        with patch.object(maintenance, 'alert', return_value={'alert': False, 'notified': False, 'counts': {}}) as m:
            res_default = self.cli('tick')
            self.assertNotIn('alert', res_default)
            m.assert_not_called()

        # Verify tick --notify triggers alert(notify=True) in-process.
        import argparse
        with patch.object(maintenance, 'alert', return_value={'alert': True, 'notified': True, 'counts': {}}) as m:
            out = maintenance._tick(self.home, argparse.Namespace(leader=False, recipient=None, notify=True))
            m.assert_called_once_with(self.home, notify=True)
            self.assertEqual(out['alert']['notified'], True)

        plist_res = self.cli('schedule', '--notify')
        plist_text = Path(plist_res['plist']).read_text(encoding='utf-8')
        self.assertIn('<string>--notify</string>', plist_text)

    def test_alert_cli_readonly_sqlite_corrupt_oversize_future_clock_and_symlink_guards(self):
        # 1. End-to-end CLI invocation of `ww alert --cooldown-hours 4` on clean vault.
        cli_clean = self.cli('alert', '--cooldown-hours', '4')
        self.assertFalse(cli_clean['alert'])
        self.assertFalse(cli_clean['suppressed'])

        # 2. Strict read-only SQLite access: 0o400 search.sqlite is read without error or mtime mutation.
        self.create('due_ro', subject='sec/due-ro', title='到期卡片：只读核验', valid_until='2020-01-01')
        db = store.database(self.home, force=True)
        before_mtime = db.lstat().st_mtime_ns
        os.chmod(db, 0o400)
        try:
            cli_hit = self.cli('alert', '--cooldown-hours', '4')
            self.assertTrue(cli_hit['alert'])
            self.assertEqual(cli_hit['counts']['cards_due_review'], 1)
            self.assertEqual(db.lstat().st_mtime_ns, before_mtime)
        finally:
            os.chmod(db, 0o600)

        # 3. Corrupted, oversized, and future-timestamp alert-state.json never crash or permanently suppress.
        state_path = self.home / 'Workspace/alert-state.json'
        state_path.write_text('{corrupt-json', encoding='utf-8')
        recovered = maintenance.alert(self.home, cooldown_hours=4, now_ts=1_800_000_000)
        self.assertTrue(recovered['alert'])

        state_path.write_text(' ' * 70000, encoding='utf-8')
        recovered_big = maintenance.alert(self.home, cooldown_hours=4, now_ts=1_800_000_010)
        self.assertTrue(recovered_big['alert'])

        # Future alerted_at (clock rollback) must not suppress forever.
        prev = read(state_path)
        prev['alerted_at'] = 1_900_000_000
        atomic(state_path, dump(prev))
        not_sup = maintenance.alert(self.home, cooldown_hours=4, now_ts=1_800_000_020)
        self.assertTrue(not_sup['alert'])
        self.assertFalse(not_sup['suppressed'])

        # 4. Symlinked or directory alert-state.json is strictly rejected.
        outside = self.root / 'outside_alert.json'
        outside.write_text('{}', encoding='utf-8')
        state_path.unlink()
        state_path.symlink_to(outside)
        try:
            with self.assertRaisesRegex(ValueError, 'Unsafe alert state path'):
                maintenance.alert(self.home, now_ts=1_800_000_030)
        finally:
            state_path.unlink()

        state_path.mkdir(mode=0o700)
        try:
            with self.assertRaisesRegex(ValueError, 'Unsafe alert state path'):
                maintenance.alert(self.home, now_ts=1_800_000_040)
        finally:
            state_path.rmdir()


class ProtocolV160Tests(unittest.TestCase):
    def test_protocol_v160_constants_and_route_budget(self):
        self.assertEqual(layout.PROTOCOL_VERSION, '1.6.0')
        self.assertLessEqual(len(layout.ROUTE.encode('utf-8')), 1024)
        for token in ('project_index', 'subjects', 'index_only', 'include_demoted', 'project', 'expected_scope'):
            self.assertIn(token, layout.PROTOCOL)
        for section in ('## 结论', '## 依据', '## 适用边界', 'domain/topic'):
            self.assertIn(section, layout.MEMORY_RULES)
        self.assertIn('project', bridge._schema('open')['inputSchema']['properties'])
        self.assertIn('index_only', bridge._schema('search')['inputSchema']['properties'])
        self.assertIn('offset', bridge._schema('search')['inputSchema']['properties'])
        self.assertIn('project', bridge._schema('submit')['inputSchema']['properties'])

    def test_upgrade_hosts_dry_run_detects_v141_managed_block_for_upgrade(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            run_dir = root / '.whyweft-run'
            codex_dir = root / '.codex'
            codex_dir.mkdir(parents=True)
            agents_md = codex_dir / 'AGENTS.md'
            old_block = (
                f'# Custom Header\n\n{hosts.START}\n'
                '## Whyweft 长期记忆（系统托管 v1.4.1，勿手改）\n旧版 1.4.1 协议内容\n'
                f'{hosts.END}\n'
            )
            agents_md.write_text(old_block, encoding='utf-8')
            key_file = run_dir / 'codex' / 'whyweft.key'
            key_file.parent.mkdir(parents=True, exist_ok=True)
            key_file.touch()

            with patch.multiple(hosts, HOME=root, RUN=run_dir):
                dry = hosts.upgrade_hosts(root, ['codex'], dry_run=True)
                self.assertEqual(dry['protocol_version'], '1.6.0')
                self.assertTrue(dry['dry_run'])
                self.assertIsNone(dry['backup'])
                self.assertEqual(dry['hosts']['codex'], ['instruction'])
                self.assertEqual(dry['diagnostics']['codex']['status'], 'would-change')
                self.assertEqual(dry['diagnostics']['codex']['instruction']['status'], 'would-update')
                # Dry run must not touch file on disk.
                self.assertEqual(agents_md.read_text(encoding='utf-8'), old_block)

                applied = hosts.upgrade_hosts(root, ['codex'], dry_run=False)
                self.assertEqual(applied['hosts']['codex'], ['instruction'])
                self.assertEqual(applied['diagnostics']['codex']['instruction']['status'], 'updated')
                new_text = agents_md.read_text(encoding='utf-8')
                self.assertIn('v1.6.0', new_text)
                self.assertIn('project_index', new_text)
                self.assertIn('# Custom Header', new_text)
                # Repeating upgrade is idempotent.
                again = hosts.upgrade_hosts(root, ['codex'], dry_run=False)
                self.assertEqual(again['hosts']['codex'], 'unchanged')
                self.assertEqual(again['diagnostics']['codex']['instruction']['status'], 'unchanged')


if __name__ == '__main__':
    unittest.main()
