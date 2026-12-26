"""Isolated unit tests for Batch R1: zero-empty-dir lazy layout, 3-gen paths, compact-layout, and reading mirror."""
from datetime import date
import os
from pathlib import Path
import stat
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from whyweft import api, bundle, doctor, layout, library, maintenance, store, vcs, weave
from whyweft.common import atomic


class LayoutV2Test(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.owner = self.root / 'owner'
        subprocess.run(['ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-f', str(self.owner)], check=True)
        self.enterContext(patch.dict(os.environ, WHYWEFT_OWNER_KEY=str(self.owner)))
        self.home = self.root / 'vault'
        layout.initialize(self.home, self.owner, 'dev_a')

    def _pair(self):
        remote = self.root / 'remote.git'
        subprocess.run(['git', 'init', '--bare', '-q', '--object-format=sha1', str(remote)], check=True)
        peer = self.root / 'peer'
        vcs._remote(self.home, type('A', (), {'url': str(remote)})())
        pub = vcs._device_key(peer, 'dev_b')['public_key']
        vcs._change(self.home, type('A', (), {'vcs_op': 'trust', 'name': 'dev_b',
                                              'pubkey': Path(pub), 'tools': []})())
        store.synchronize(self.home)
        vcs._join(peer, type('A', (), {'url': str(remote), 'owner_pubkey': Path(str(self.owner) + '.pub'),
                                       'pin': vcs.head(self.home)})())
        return peer

    def test_init_zero_empty_dirs_lazy_creation_and_doctor_compat(self):
        # Top-level vault has only minimal required directories + README.md.
        top_dirs = sorted(p.name for p in self.home.iterdir() if p.is_dir())
        self.assertEqual(top_dirs, ['Brain', 'Private', 'Workspace'])
        # Private/ has zero pre-created subdirectories.
        self.assertEqual(list((self.home / 'Private').iterdir()), [])
        # Workspace/ has only vcs/ on fresh init.
        ws_entries = sorted(p.name for p in (self.home / 'Workspace').iterdir())
        self.assertEqual(ws_entries, ['vcs'])
        # Brain/ has no pre-created category/scope/identity folders.
        brain_dirs = sorted(p.name for p in (self.home / 'Brain').iterdir() if p.is_dir())
        self.assertEqual(brain_dirs, ['.git', '99_系统'])
        self.assertTrue((self.home / 'Brain/README.md').read_text().startswith(layout.LAYOUT_V2_MARKER))

        # Doctor reports directories=ok on fresh lazy vault (zero false errors).
        with patch.dict(os.environ, HOME=str(self.root)):
            checks = {c['name']: c for c in doctor.run(self.home)['checks']}
        self.assertEqual(checks['directories']['status'], 'ok')
        self.assertFalse(checks['directories']['details']['entries']['00_收件箱']['exists'])
        self.assertFalse(checks['directories']['details']['entries']['Workspace/queue']['exists'])

        # Lazy creation on first actual writes, each strictly 0o700.
        res = store.submit(self.home, 'codex', 'alpha', dict(
            task='t1', stage='decision', title='决策标题', body='详细依据与结论'))
        self.assertTrue(res['queued'])
        self.assertEqual(stat.S_IMODE((self.home / 'Workspace/queue').lstat().st_mode), 0o700)
        self.assertFalse((self.home / 'Workspace/receipts').exists())

        store.flush(self.home)
        self.assertEqual(stat.S_IMODE((self.home / 'Workspace/receipts').lstat().st_mode), 0o700)

        api.call(self.home, 'codex', 'alpha', 'suggest', {'text': '补充偏好建议'})
        self.assertEqual(stat.S_IMODE((self.home / 'Workspace/身份建议').lstat().st_mode), 0o700)

        weave._save(self.home, dict(batch='b1', state='open', scope='alpha', inputs={}))
        self.assertEqual(stat.S_IMODE((self.home / 'Workspace/First-Weave').lstat().st_mode), 0o700)

        maintenance._daily(self.home, date.today())
        self.assertEqual(stat.S_IMODE((self.home / '00_收件箱').lstat().st_mode), 0o700)

        # Once created, wide perms or symlink on any lazy dir triggers doctor directories=error.
        os.chmod(self.home / 'Workspace/queue', 0o755)
        try:
            with patch.dict(os.environ, HOME=str(self.root)):
                bad = {c['name']: c for c in doctor.run(self.home)['checks']}
            self.assertEqual(bad['directories']['status'], 'error')
            self.assertFalse(bad['directories']['details']['entries']['Workspace/queue']['permissions_ok'])
        finally:
            os.chmod(self.home / 'Workspace/queue', 0o700)

        outside = self.root / 'outside'
        outside.mkdir(mode=0o700)
        (self.home / 'Backups').symlink_to(outside)
        try:
            with patch.dict(os.environ, HOME=str(self.root)):
                sym_rep = {c['name']: c for c in doctor.run(self.home)['checks']}
            self.assertEqual(sym_rep['directories']['status'], 'error')
            self.assertTrue(sym_rep['directories']['details']['entries']['Backups']['symlink'])
        finally:
            (self.home / 'Backups').unlink()

    def test_v2_new_card_paths_and_auto_prune_empty_group_dirs(self):
        brain = self.home / 'Brain'
        store.owner_change(self.home, 'create', 'g_rule', dict(
            scope='global', category='05', title='编码规范', body='统一使用纯标准库'))
        self.assertTrue((brain / 'global/03_方法').is_dir())
        self.assertFalse((brain / 'projects').exists())

        c1 = store.owner_change(self.home, 'create', 'p_card', dict(
            scope='alpha', category='21', title='架构说明', body='三代路径兼容'))
        p1 = store.records(self.home)[1]['p_card']
        self.assertEqual(p1.relative_to(brain).parts[:3], ('projects', 'alpha', '04_知识'))

        # Changing category moves the card and auto-prunes the empty old group dir.
        store.owner_change(self.home, 'edit', 'p_card', dict(category='03', title='架构决策'))
        p2 = store.records(self.home)[1]['p_card']
        self.assertEqual(p2.relative_to(brain).parts[:3], ('projects', 'alpha', '01_决策'))
        self.assertFalse((brain / 'projects/alpha/04_知识').exists())

        # Withdrawing moves to projects/alpha/_archive and prunes empty 01_决策.
        store.owner_change(self.home, 'withdraw', 'p_card')
        p3 = store.records(self.home)[1]['p_card']
        self.assertEqual(p3.relative_to(brain).parts[:3], ('projects', 'alpha', '_archive'))
        self.assertFalse((brain / 'projects/alpha/01_决策').exists())

        # Restoring moves back to 04_知识 and prunes empty _archive.
        store.owner_change(self.home, 'restore', 'p_card', c1['commit'])
        p4 = store.records(self.home)[1]['p_card']
        self.assertEqual(p4.relative_to(brain).parts[:3], ('projects', 'alpha', '04_知识'))
        self.assertFalse((brain / 'projects/alpha/_archive').exists())
        self.assertTrue((brain / '99_系统').is_dir())
        vcs.verify(self.home)

    def test_three_generation_paths_coexist_search_sync_and_bundle(self):
        brain = self.home / 'Brain'
        today = store.now()
        future = '2099-01-01'

        def make_card(cid, scope, cat, title, body, status='active'):
            return dict(
                id=cid, revision=1, scope=scope, category=cat, tier='medium',
                title=title, subject=f'{scope}/{cid}', body=body,
                created_at=today, review_due=future, verified_at=today,
                status=status, tags=[], sources=[], depends_on=[],
            )

        v1_card = make_card('c_v1', 'global', '03', '旧一代全局决策', '三代共存第一代卡片 tok_gen_one')
        v16_card = make_card('c_v16', 'alpha', '21', '中一代平铺知识', '三代共存第二代卡片 tok_gen_v16')
        v2_proj = make_card('c_v2p', 'alpha', '03', '新一代项目决策', '三代共存第三代项目 tok_gen_v2p')
        v2_glob = make_card('c_v2g', 'global', '05', '新一代全局方法', '三代共存第三代全局 tok_gen_v2g')
        v2_arch = make_card('c_v2a', 'alpha', '90', '新一代归档卡', '历史归档内容 tok_gen_arch', status='archived')

        paths = [
            (brain / '03_决策' / f'{today}_v1__c_v1.md', v1_card),
            (brain / '04_知识' / f'{today}_alpha_v16__c_v16.md', v16_card),
            (brain / 'projects/alpha/01_决策' / f'{today}_v2p__c_v2p.md', v2_proj),
            (brain / 'global/03_方法' / f'{today}_v2g__c_v2g.md', v2_glob),
            (brain / 'projects/alpha/_archive' / f'{today}_v2a__c_v2a.md', v2_arch),
        ]
        for p, card in paths:
            atomic(p, store.card_text(card))
        vcs.commit(self.home, 'seed three-generation cards', [p for p, _ in paths])

        # Build index, then trigger incremental sync on a new V2 card.
        store.database(self.home, force=True)
        store.owner_change(self.home, 'create', 'c_inc', dict(
            scope='alpha', category='05', title='增量同步验证', body='增量索引令牌 tok_gen_inc'))
        with patch.object(store, 'records', wraps=store.records) as rec_spy:
            res = api.call(self.home, 'codex', 'alpha', 'search', {'text': 'tok_gen_inc'})
        self.assertEqual(rec_spy.call_count, 0)
        self.assertEqual([r['id'] for r in res['approved']], ['c_inc'])

        # Search hits all 3 generations across global and alpha, excluding archived.
        for token, expected_id in [
            ('tok_gen_one', 'c_v1'),
            ('tok_gen_v16', 'c_v16'),
            ('tok_gen_v2p', 'c_v2p'),
            ('tok_gen_v2g', 'c_v2g'),
        ]:
            hit = api.call(self.home, 'codex', 'alpha', 'search', {'text': token})
            self.assertEqual([r['id'] for r in hit['approved']], [expected_id], token)
        self.assertEqual(api.call(self.home, 'codex', 'alpha', 'search', {'text': 'tok_gen_arch'})['approved'], [])

        # Export-bundle verifies cards across all 3 generations.
        bundle._check_versions(self.home, dict(scope='alpha', items=[
            dict(id='c_inc', revision=1),
            dict(id='c_v16', revision=1),
            dict(id='c_v2p', revision=1),
        ]))
        bundle._check_versions(self.home, dict(scope='global', items=[
            dict(id='c_v1', revision=1),
            dict(id='c_v2g', revision=1),
        ]))

        # Cross-device sync validates and mirrors all 3 generations cleanly.
        peer = self._pair()
        peer_cards = store.records(peer)[0]
        self.assertEqual(set(peer_cards), {'c_v1', 'c_v16', 'c_v2p', 'c_v2g', 'c_v2a', 'c_inc'})

    def test_validate_card_path_matrix_and_identity_isolation(self):
        v = layout.validate_card_path
        active_proj = dict(scope='alpha', category='03', status='active')
        active_glob = dict(scope='global', category='05', status='active')
        revoked_proj = dict(scope='alpha', category='03', status='revoked')
        archived_glob = dict(scope='global', category='90', status='archived')
        identity_card = dict(scope='global', category='01', status='active')

        # Valid 3-generation paths.
        self.assertTrue(v(('03_决策', '2026-01-01_a__c1.md'), active_proj))
        self.assertTrue(v(('01_决策', '2026-01-01_a__c1.md'), active_proj))
        self.assertTrue(v(('projects', 'alpha', '01_决策', '2026-01-01_a__c1.md'), active_proj))
        self.assertTrue(v(('global', '03_方法', '2026-01-01_a__c1.md'), active_glob))
        self.assertTrue(v(('projects', 'alpha', '_archive', '2026-01-01_a__c1.md'), revoked_proj))
        self.assertTrue(v(('global', '_archive', '2026-01-01_a__c1.md'), archived_glob))
        self.assertTrue(v(('01_身份', '2026-01-01_intro__intro.md'), identity_card))

        # Invalid paths: scope mismatch, active in _archive, projects/global, system, identity escape.
        self.assertFalse(v(('projects', 'beta', '01_决策', '2026-01-01_a__c1.md'), active_proj))
        self.assertFalse(v(('global', '01_决策', '2026-01-01_a__c1.md'), active_proj))
        self.assertFalse(v(('projects', 'global', '03_方法', '2026-01-01_a__c1.md'), active_glob))
        self.assertFalse(v(('projects', 'alpha', '_archive', '2026-01-01_a__c1.md'), active_proj))
        self.assertFalse(v(('global', '_archive', '2026-01-01_a__c1.md'), active_glob))
        self.assertFalse(v(('global', '01_决策', '2026-01-01_intro__intro.md'), identity_card))
        self.assertFalse(v(('global', '_archive', '2026-01-01_intro__intro.md'), identity_card))
        self.assertFalse(v(('projects', 'alpha', '01_决策', '2026-01-01_intro__intro.md'), identity_card))
        self.assertFalse(v(('01_身份', '2026-01-01_a__c1.md'), active_glob))
        self.assertFalse(v(('99_系统', '2026-01-01_a__c1.md'), active_glob))

        # Owner profile writes lazily to Brain/01_身份 and stays isolated from agents.
        self.assertFalse((self.home / 'Brain/01_身份').exists())
        store.owner_change(self.home, 'profile', 'intro', 'owner_only_secret_bio')
        prof_path = store.records(self.home)[1]['intro']
        self.assertEqual(prof_path.parent.name, '01_身份')
        self.assertEqual(api.call(self.home, 'codex', 'global', 'open', {})['profile'], {})
        self.assertEqual(api.call(self.home, 'codex', 'global', 'search', {'text': 'owner_only_secret_bio'})['approved'], [])
        with self.assertRaises(ValueError):
            api.call(self.home, 'codex', 'global', 'read', {'id': 'intro', 'revision': 1})

    def test_compact_layout_structured_plan_inactive_archive_empty_dirs_and_custom_files(self):
        b = self.home / 'Brain'
        (b / 'README.md').write_text(layout.legacy_navigation())
        for d in ('03_决策', '40_项目', '90_归档', '21_技术知识'):
            (b / d).mkdir()
            (b / d / 'INDEX.md').write_text(layout.legacy_index(d))
        (b / '21_技术知识/note.md').write_text('owner custom note')
        # Empty legacy folder without INDEX.md + nested empty subdir.
        (b / '10_想法/sub_empty').mkdir(parents=True)
        vcs.commit(self.home, 'seed legacy layout')

        # Active V1 project card, revoked V1 global card, archived V1 90 card, V1.6 flat card, and profile card.
        store.owner_change(self.home, 'profile', 'intro', 'owner profile stays in 01_身份')
        store.owner_change(self.home, 'create', 'act_p', dict(
            scope='alpha', category='40', section='问题记录', title='活跃交付', body='活跃正文'))
        store.owner_change(self.home, 'create', 'rev_g', dict(
            scope='global', category='03', title='旧全局决策', body='已撤回正文'))
        store.owner_change(self.home, 'withdraw', 'rev_g')
        store.owner_change(self.home, 'create', 'arc_p', dict(
            scope='alpha', category='90', title='历史归档', body='归档正文'))
        today = store.now()
        v16_card = dict(
            id='flat_p', revision=1, scope='beta', category='40', tier='medium',
            title='平铺旧卡', subject='beta/flat', body='平铺正文',
            created_at=today, review_due='2099-01-01', verified_at=today,
            status='active', tags=[], sources=[], depends_on=[],
        )
        v16_path = b / '05_记录' / f'{today}_beta_flat__flat_p.md'
        atomic(v16_path, store.card_text(v16_card))
        vcs.commit(self.home, 'add v16 flat card', [v16_path])

        head = vcs.head(self.home)
        before_bytes = {cid: p.read_bytes() for cid, p in store.records(self.home)[1].items()}

        preview = layout.compact(self.home)
        self.assertEqual(preview['head'], head)
        self.assertEqual(preview['moves'], 4)
        self.assertEqual(len(preview['plan']), 4)
        self.assertTrue(preview['navigation'])
        self.assertTrue(preview['navigation_change'])
        self.assertEqual(preview['folders'], ['03_决策', '40_项目', '90_归档'])
        self.assertEqual(preview['remove_indexes'], ['03_决策', '40_项目', '90_归档'])
        self.assertIn('10_想法', preview['remove_empty_dirs'])
        self.assertIn('10_想法/sub_empty', preview['remove_empty_dirs'])
        self.assertIn('05_记录', preview['remove_empty_dirs'])
        self.assertEqual(preview['preserved_custom_files'], ['21_技术知识/note.md'])

        plan_by_id = {item['id']: item for item in preview['plan']}
        self.assertEqual(plan_by_id['act_p']['status'], 'active')
        self.assertTrue(plan_by_id['act_p']['to_rel'].startswith('projects/alpha/05_记录/'))
        self.assertEqual(plan_by_id['rev_g']['status'], 'revoked')
        self.assertTrue(plan_by_id['rev_g']['to_rel'].startswith('global/_archive/'))
        self.assertEqual(plan_by_id['arc_p']['status'], 'archived')
        self.assertTrue(plan_by_id['arc_p']['to_rel'].startswith('projects/alpha/_archive/'))
        self.assertEqual(plan_by_id['flat_p']['status'], 'active')
        self.assertTrue(plan_by_id['flat_p']['to_rel'].startswith('projects/beta/05_记录/'))

        # Preview must be strictly read-only.
        self.assertEqual(vcs.head(self.home), head)

        applied = layout.compact(self.home, head)
        self.assertIn('commit', applied)
        after_cards, after_paths, _ = store.records(self.home)
        self.assertEqual(set(after_cards), {'intro', 'act_p', 'rev_g', 'arc_p', 'flat_p'})
        # Every moved blob is byte-for-byte identical.
        for cid, raw in before_bytes.items():
            self.assertEqual(after_paths[cid].read_bytes(), raw)
        self.assertEqual(after_paths['intro'].parent.name, '01_身份')
        self.assertEqual(after_paths['rev_g'].relative_to(b).parts[:2], ('global', '_archive'))
        self.assertEqual(after_paths['arc_p'].relative_to(b).parts[:3], ('projects', 'alpha', '_archive'))

        # All emptied legacy/V1.6 dirs are completely gone; custom dir preserved.
        for gone in ('03_决策', '40_项目', '90_归档', '10_想法', '05_记录'):
            self.assertFalse((b / gone).exists(), gone)
        self.assertEqual((b / '21_技术知识/note.md').read_text(), 'owner custom note')
        self.assertTrue((b / '21_技术知识/INDEX.md').is_file())
        self.assertTrue((b / 'README.md').read_text().startswith(layout.LAYOUT_V2_MARKER))

        # Idempotent second preview reports zero remaining work.
        again = layout.compact(self.home)
        self.assertEqual(again['moves'], 0)
        self.assertEqual(again['plan'], [])
        self.assertEqual(again['folders'], [])
        self.assertEqual(again['remove_empty_dirs'], [])
        self.assertFalse(again['navigation'])
        vcs.verify(self.home)

    def test_compact_layout_v16_nav_upgrade_and_empty_dir_only_cleanup(self):
        b = self.home / 'Brain'
        (b / 'README.md').write_text(layout.v16_navigation())
        vcs.commit(self.home, 'v16 navigation')
        store.owner_change(self.home, 'create', 'm1', dict(
            scope='alpha', category='03', title='平铺升级', body='正文'))
        self.assertEqual(store.records(self.home)[1]['m1'].parent.name, '01_决策')
        self.assertEqual(store.records(self.home)[1]['m1'].relative_to(b).parts[0], '01_决策')

        head = vcs.head(self.home)
        res = layout.compact(self.home, head)
        self.assertEqual(res['moves'], 1)
        self.assertFalse((b / '01_决策').exists())
        self.assertEqual(store.records(self.home)[1]['m1'].relative_to(b).parts[:3], ('projects', 'alpha', '01_决策'))

        # Standalone empty directory cleanup works without creating a redundant empty Git commit.
        (b / '10_想法/empty_leaf').mkdir(parents=True)
        head2 = vcs.head(self.home)
        prev2 = layout.compact(self.home)
        self.assertEqual(prev2['moves'], 0)
        self.assertIn('10_想法', prev2['remove_empty_dirs'])
        res2 = layout.compact(self.home, head2)
        self.assertNotIn('commit', res2)
        self.assertEqual(vcs.head(self.home), head2)
        self.assertFalse((b / '10_想法').exists())
        vcs.verify(self.home)

    def test_compact_layout_path_length_case_collision_and_nested_rollback(self):
        # Portable path length strictly < 240 UTF-8 bytes even for max 80-char scope + 80-char id + Unicode title.
        long_card = dict(
            id='c_' + 'x' * 78,
            scope='p_' + 's' * 78,
            category='03',
            status='active',
            created_at='2026-12-26',
            title='超长中文标题' * 20,
        )
        rel = layout.group_path(long_card)
        self.assertLess(len(rel.as_posix().encode('utf-8')), 240)
        self.assertTrue(rel.as_posix().startswith(f"projects/{long_card['scope']}/01_决策/"))

        # Two cards from distinct legacy subdirs colliding case-insensitively at V2 destination are rejected on all OSes.
        b = self.home / 'Brain'
        (b / 'README.md').write_text(layout.legacy_navigation())
        vcs.commit(self.home, 'legacy nav')
        store.owner_change(self.home, 'create', 'cardA', dict(
            scope='alpha', category='03', section='人生决策', title='SameTitle', body='body 1'))
        store.owner_change(self.home, 'create', 'CARDA', dict(
            scope='alpha', category='03', section='产品决策', title='sametitle', body='body 2'))
        with self.assertRaisesRegex(ValueError, 'Grouped destination collision'):
            layout.compact(self.home)

        # Rollback on commit failure cleans up newly created nested directories and restores original file.
        h2 = self.root / 'vault_rb'
        layout.initialize(h2, self.owner, 'dev_rb')
        b2 = h2 / 'Brain'
        (b2 / 'README.md').write_text(layout.legacy_navigation())
        vcs.commit(h2, 'legacy nav')
        store.owner_change(h2, 'create', 'rb1', dict(
            scope='alpha', category='21', title='回滚测试', body='回滚正文'))
        old_path = store.records(h2)[1]['rb1']
        old_raw = old_path.read_bytes()
        head_rb = vcs.head(h2)
        with patch.object(vcs, 'commit', side_effect=ValueError('boom')):
            with self.assertRaisesRegex(ValueError, 'boom'):
                layout.compact(h2, head_rb)
        self.assertEqual(vcs.head(h2), head_rb)
        self.assertEqual(old_path.read_bytes(), old_raw)
        self.assertFalse((b2 / 'projects').exists())
        vcs.verify(h2)

    def test_library_v2_mirror_v16_cleanup_and_tamper_guard(self):
        store.owner_change(self.home, 'profile', 'intro', 'private profile')
        store.owner_change(self.home, 'create', 'g1', dict(
            scope='global', category='05', title='全局规范', body='全局正文'))
        store.owner_change(self.home, 'create', 'a1', dict(
            scope='alpha', category='03', title='Alpha 决策', body='Alpha 正文'))
        store.owner_change(self.home, 'create', 'b1', dict(
            scope='beta', category='21', title='Beta 知识', body='Beta 正文'))

        # Seed a legacy V1.6 managed reading copy to verify clean upgrade & stale folder removal.
        root = self.home / '记忆'
        root.mkdir(mode=0o700)
        os.chmod(root, 0o700)
        legacy_dir = root / '04_知识'
        legacy_dir.mkdir(mode=0o700)
        os.chmod(legacy_dir, 0o700)
        legacy_page = legacy_dir / '2026-01-01_old__legacy.md'
        atomic(legacy_page, library._managed_v1(legacy_page, '# old\n'))

        res = library.refresh(self.home)
        self.assertEqual(res['cards'], 3)
        self.assertEqual(res['removed'], 1)
        self.assertFalse(legacy_dir.exists())

        # Exact 1:1 mirror with Brain/ for every active non-profile card.
        cards, paths, _ = store.records(self.home)
        for cid in ('g1', 'a1', 'b1'):
            rel = paths[cid].relative_to(self.home / 'Brain')
            self.assertTrue((root / rel).is_file(), str(rel))
        self.assertFalse((root / '01_身份').exists())

        readme_text = (root / 'README.md').read_text()
        plan_text = (root / '原件迁移预览.md').read_text()
        self.assertIn('### 全局共享（global）', readme_text)
        self.assertIn('### 项目 alpha', readme_text)
        self.assertIn('### 项目 beta', readme_text)
        self.assertIn('已归位', readme_text)
        self.assertNotIn('private profile', readme_text + plan_text)

        # Daily catalog links to unified 记忆/README.md.
        maintenance._daily(self.home, date.today())
        self.assertIn('(记忆/README.md)', (self.home / '记忆目录.md').read_text())

        # Tampering with 记忆/README.md is blocked without overwriting owner edits.
        (root / 'README.md').write_text(readme_text + '\nowner manual edit\n')
        with self.assertRaisesRegex(ValueError, 'manual edits'):
            library.refresh(self.home)
        self.assertIn('owner manual edit', (root / 'README.md').read_text())

    def test_symlink_and_customized_nav_safety_guards(self):
        outside = self.root / 'outside_sym'
        outside.mkdir(mode=0o755)
        os.chmod(outside, 0o755)

        # Symlinked lazy dirs are rejected without chmodding symlink targets.
        (self.home / 'Workspace/queue').symlink_to(outside)
        with self.assertRaisesRegex(ValueError, 'Unsafe local directory'):
            store.submit(self.home, 'codex', 'alpha', dict(
                task='t_sym', stage='decision', title='标题', body='详细内容'))
        self.assertEqual(stat.S_IMODE(outside.lstat().st_mode), 0o755)
        (self.home / 'Workspace/queue').unlink()

        (self.home / '00_收件箱').symlink_to(outside)
        with self.assertRaisesRegex(ValueError, 'Unsafe report location'):
            maintenance._daily(self.home, date.today())
        self.assertEqual(stat.S_IMODE(outside.lstat().st_mode), 0o755)
        (self.home / '00_收件箱').unlink()

        # Customized Brain/README.md is preserved by compact-layout.
        b = self.home / 'Brain'
        (b / 'README.md').write_text('# Owner customized navigation\n')
        vcs.commit(self.home, 'custom nav')
        with self.assertRaisesRegex(ValueError, 'Preserve customized navigation'):
            layout.compact(self.home)

        # Nested symlink in reading directory (记忆/projects) is rejected cleanly.
        store.owner_change(self.home, 'create', 'a1', dict(
            scope='alpha', category='03', title='测试', body='正文'))
        root = self.home / '记忆'
        root.mkdir(mode=0o700)
        os.chmod(root, 0o700)
        (root / 'projects').symlink_to(outside)
        with self.assertRaisesRegex(ValueError, 'Unexpected reading directory link'):
            library.refresh(self.home)
        self.assertEqual(list(outside.iterdir()), [])

    def test_ensure_private_sub_rejects_traversal_and_library_uses_conclusion_summary(self):
        # ensure_private_sub rejects absolute paths and '..' traversal before touching parent modes.
        self.root.chmod(0o755)
        for bad_rel in ('../escape', '/tmp/escape', 'Workspace/../Private'):
            with self.subTest(bad_rel=bad_rel):
                with self.assertRaisesRegex(ValueError, 'Unsafe local directory'):
                    layout.ensure_private_sub(self.home, bad_rel)
        self.assertEqual(stat.S_IMODE(self.root.lstat().st_mode), 0o755)

        # library reading copy uses clean ## 结论 summary for V2 structured cards.
        store.owner_change(self.home, 'create', 'struct_1', dict(
            scope='alpha', category='03', subject='arch/mirror',
            title='阅读镜像：优先提取结论摘要',
            body='## 结论\n通过 **1:1 镜像** 保持目录一致。\n\n## 依据\n- 实测。\n\n## 适用边界\n- 适用条件：V2。',
        ))
        library.refresh(self.home)
        page, = (self.home / '记忆/projects/alpha/01_决策').glob('*__struct_1.md')
        text = page.read_text(encoding='utf-8')
        self.assertIn('原文摘录　通过 1:1 镜像 保持目录一致。', text)
        self.assertNotIn('原文摘录　## 结论', text)


if __name__ == '__main__':
    unittest.main()
