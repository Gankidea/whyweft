"""Isolated tests for Batch R3: 4-state lifecycle, SQLite Schema v3, and read-only audit-purge."""
from __future__ import annotations

import argparse
from contextlib import closing
from datetime import date, timedelta
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from tests.test_search import TODAY, card
from whyweft import (
    __main__ as cli_main,
    api,
    bridge,
    bundle,
    doctor,
    layout,
    maintenance,
    normalize,
    receipts,
    retrieval,
    search,
    store,
    vcs,
)
from whyweft.common import dump, read


LEGACY_V2_SCHEMA = """
CREATE TABLE cards (
  id TEXT PRIMARY KEY, scope TEXT, pending INTEGER, rev INTEGER,
  category TEXT, subject TEXT, created TEXT, conflict INTEGER, expires TEXT, data TEXT
);
CREATE INDEX recent ON cards(scope,pending,conflict DESC,created DESC,id,expires);
CREATE INDEX recent_category ON cards(scope,pending,category,conflict DESC,created DESC,id,expires);
CREATE INDEX subjects ON cards(scope,pending,subject,category,expires);
CREATE VIRTUAL TABLE terms USING fts5(
  text, tokenize='trigram case_sensitive 1', content=''
);
PRAGMA user_version = 2;
"""


def build_legacy_v2(db: Path, docs):
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.executescript(LEGACY_V2_SCHEMA)
        for doc in docs:
            created = doc.get('created_at') or ''
            pending = bool(doc.get('pending'))
            deadlines = [x[:10] for x in (doc.get('review_due'), doc.get('valid_until')) if x]
            if pending:
                deadlines.append((date.fromisoformat(created[:10]) + timedelta(days=7)).isoformat() if created else '')
            if doc.get('status', 'active') != 'active':
                deadlines.append('')
            cursor = conn.execute(
                'INSERT INTO cards VALUES (?,?,?,?,?,?,?,?,?,?)',
                (
                    doc['id'], doc['scope'], pending, doc['revision'],
                    doc.get('category') or '', search._norm(doc.get('subject', '')),
                    doc.get('recorded_at', created), bool(doc.get('conflict')),
                    min(deadlines, default='9999-12-31'),
                    json.dumps(doc, ensure_ascii=False, separators=(',', ':')),
                ),
            )
            conn.execute(
                'INSERT INTO terms(rowid,text) VALUES (?,?)',
                (cursor.lastrowid, search._index_text(doc)),
            )


class LifecycleSearchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / 'index.sqlite3'

    def test_schema_v2_to_v3_auto_atomic_rebuild_and_expires_decoupling(self):
        docs = [
            card('c_act', title='活跃策略', body='统一回滚机制', review_due='2027-03-01'),
            card('c_dem', title='历史降级策略', body='统一回滚机制', status='demoted',
                 demoted_at=TODAY, demote_reason='方案已过时', review_due='2027-02-01'),
            card('c_sup', title='旧版替代策略', body='统一回滚机制', status='superseded',
                 superseded_by='c_act@1', demoted_at=TODAY, demote_reason='已并入 c_act@1',
                 review_due='2027-02-15'),
            card('c_rev', title='已撤回策略', body='统一回滚机制', status='revoked',
                 review_due='2027-02-20'),
        ]
        build_legacy_v2(self.db, docs)
        self.assertFalse(search.compatible(self.db))

        # Seed usage via mark (triggers automatic v2 -> v3 atomic rebuild).
        self.assertTrue(search.mark(self.db, 'alpha', 'c_act', 1, 'task_v2', today=TODAY))
        self.assertTrue(search.compatible(self.db))
        self.assertTrue(search.integrity_ok(self.db))
        self.assertEqual(stat.S_IMODE(self.db.stat().st_mode), 0o600)
        self.assertEqual(search.counts(self.db, today=TODAY), {'c_act': 1})

        # Verify v3 schema column, user_version=3, and pure time semantics on expires.
        with closing(sqlite3.connect(self.db)) as conn:
            self.assertEqual(conn.execute('PRAGMA user_version').fetchone()[0], 3)
            rows = {
                cid: (st, exp)
                for cid, st, exp in conn.execute('SELECT id, status, expires FROM cards')
            }
        self.assertEqual(rows['c_act'], ('active', '2027-03-01'))
        self.assertEqual(rows['c_dem'], ('demoted', '2027-02-01'))
        self.assertEqual(rows['c_sup'], ('superseded', '2027-02-15'))
        self.assertEqual(rows['c_rev'], ('revoked', '2027-02-20'))

        # Re-create v2 DB keeping .usage and trigger auto-rebuild via query(include_demoted=True).
        self.db.unlink()
        build_legacy_v2(self.db, docs)
        self.assertFalse(search.compatible(self.db))
        hits = search.query(self.db, 'alpha', '回滚', limit=10, include_demoted=True, today=TODAY)
        self.assertEqual([h['id'] for h in hits], ['c_act', 'c_dem', 'c_sup'])
        self.assertTrue(search.compatible(self.db))
        self.assertEqual(search.counts(self.db, today=TODAY), {'c_act': 1})

    def test_include_demoted_score_weighting_and_active_priority(self):
        # Equal relevance and age: verify exact 1.0 / 0.35 / 0.25 score ratios.
        search.rebuild(self.db, [
            card('a1', title='缓存回滚', subject='cache/a', body='统一回滚策略', created_at=TODAY),
            card('d1', title='缓存回滚', subject='cache/d', body='统一回滚策略', created_at=TODAY,
                 status='demoted', demoted_at=TODAY, demote_reason='已过时'),
            card('ar1', title='缓存回滚', subject='cache/ar', body='统一回滚策略', created_at=TODAY,
                 category='90', status='archived'),
            card('s1', title='缓存回滚', subject='cache/s', body='统一回滚策略', created_at=TODAY,
                 status='superseded', superseded_by='a1@1', demoted_at=TODAY, demote_reason='已替代'),
            card('r1', title='缓存回滚', subject='cache/r', body='统一回滚策略', created_at=TODAY,
                 status='revoked'),
            card('m1', title='缓存回滚', subject='cache/m', body='统一回滚策略', created_at=TODAY,
                 status='missing'),
        ])
        default_hits = search.query(self.db, 'alpha', '缓存回滚', limit=10, today=TODAY)
        self.assertEqual([h['id'] for h in default_hits], ['a1'])

        all_hits = search.query(self.db, 'alpha', '缓存回滚', limit=10, include_demoted=True, today=TODAY)
        self.assertEqual([h['id'] for h in all_hits], ['a1', 'ar1', 'd1', 's1'])
        by_id = {h['id']: h for h in all_hits}
        self.assertAlmostEqual(by_id['d1']['score'], round(by_id['a1']['score'] * 0.35, 6), places=5)
        self.assertAlmostEqual(by_id['ar1']['score'], round(by_id['a1']['score'] * 0.35, 6), places=5)
        self.assertAlmostEqual(by_id['s1']['score'], round(by_id['a1']['score'] * 0.25, 6), places=5)
        self.assertTrue(by_id['d1']['reason'].startswith('已降级，'))
        self.assertTrue(by_id['s1']['reason'].startswith('已被替代，'))
        self.assertTrue(by_id['ar1']['reason'].startswith('已归档，'))

        # Even if a demoted card has exact subject match, active card still ranks ahead of it.
        search.rebuild(self.db, [
            card('act_weak', title='说明', subject='other/topic', body='包含回滚细节', created_at='2026-10-01'),
            card('dem_exact', title='回滚', subject='回滚', body='回滚核心', created_at=TODAY,
                 status='demoted', demoted_at=TODAY, demote_reason='已降级'),
        ])
        ordered = search.query(self.db, 'alpha', '回滚', limit=10, include_demoted=True, today=TODAY)
        self.assertEqual([h['id'] for h in ordered], ['act_weak', 'dem_exact'])

        # pending=True + include_demoted=True is explicitly rejected.
        with self.assertRaises(ValueError):
            search.query(self.db, 'alpha', '回滚', pending=True, include_demoted=True, today=TODAY)

    def test_historical_get_bypasses_expiry_and_deps_while_revoked_and_evidence_guarded(self):
        search.rebuild(self.db, [
            card('c_dem_exp', status='demoted', demoted_at=TODAY, demote_reason='已归档',
                 review_due='2020-01-01', depends_on=['missing_parent@1']),
            card('c_sup_exp', status='superseded', superseded_by='c_new@2', demoted_at=TODAY,
                 demote_reason='已被替代', valid_until='2020-01-01', depends_on=['missing_parent@1']),
            card('c_rev', status='revoked'),
            card('c_mis', status='missing'),
        ])
        d_doc = search.get(self.db, 'alpha', 'c_dem_exp', 1, today=TODAY, include_evidence=True)
        self.assertIsNotNone(d_doc)
        self.assertEqual(d_doc['status'], 'demoted')
        self.assertEqual(d_doc['evidence']['status'], 'blocked')

        s_doc = search.get(self.db, 'alpha', 'c_sup_exp', 1, today=TODAY, include_evidence=True)
        self.assertIsNotNone(s_doc)
        self.assertEqual(s_doc['status'], 'superseded')
        self.assertEqual(s_doc['superseded_by'], 'c_new@2')
        self.assertEqual(s_doc['evidence']['status'], 'blocked')

        self.assertIsNone(search.get(self.db, 'alpha', 'c_rev', 1, today=TODAY))
        self.assertIsNone(search.get(self.db, 'alpha', 'c_mis', 1, today=TODAY))

        # Both historical cards are traceable in include_demoted search despite old review_due / missing dep.
        found = [h['id'] for h in search.query(self.db, 'alpha', '回滚', limit=10, include_demoted=True, today=TODAY)]
        self.assertEqual(set(found), {'c_dem_exp', 'c_sup_exp'})


class LifecycleWorkflowTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.owner = self.root / 'owner'
        subprocess.run(['ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-f', str(self.owner)], check=True)
        self.enterContext(patch.dict(os.environ, WHYWEFT_OWNER_KEY=str(self.owner)))
        self.home = self.root / 'vault'
        layout.initialize(self.home, self.owner, 'mac')

    def _cli(self, *args: str, fail: bool = False):
        p = subprocess.run(
            [sys.executable, '-m', 'whyweft', '--home', str(self.home), *args],
            text=True, capture_output=True,
        )
        self.assertEqual(p.returncode, int(fail), (p.stderr, p.stdout))
        return json.loads(p.stderr if fail else p.stdout)

    def _create(self, cid: str, **extra):
        data = {
            'scope': 'orders',
            'category': '03',
            'subject': f'topic/{cid}',
            'title': f'决策对象：卡片 {cid}',
            'body': f'## 结论\n卡片 {cid} 核心结论 tok_common。\n\n## 适用边界\n- 适用条件：测试。',
        } | extra
        return store.owner_change(self.home, 'create', cid, data)

    def _commit_count(self) -> int:
        out = subprocess.check_output(
            ['git', '-C', str(self.home / 'Brain'), 'rev-list', '--count', 'main'],
            text=True,
        ).strip()
        return int(out)

    def _vault_snapshot(self) -> dict[str, tuple[int, int, str]]:
        snap: dict[str, tuple[int, int, str]] = {}
        for root, dirs, files in os.walk(self.home, followlinks=False):
            dirs.sort()
            rp = Path(root)
            for name in sorted(files):
                fp = rp / name
                rel = fp.relative_to(self.home).as_posix()
                st = fp.lstat()
                digest = hashlib.sha256(fp.read_bytes()).hexdigest() if stat.S_ISREG(st.st_mode) else 'nonreg'
                snap[rel] = (st.st_size, st.st_mtime_ns, digest)
        return snap

    def test_four_state_api_visibility_read_mark_and_receipt(self):
        self._create('c_act', title='活跃基线：当前生效结论')
        self._create('c_dem', title='历史降级：旧版方案')
        self._create('c_sup', title='旧卡替代：待替代记录')
        self._create('c_arc', category='90', title='旧归档：分类九十记录')
        self._create('c_rev', title='错误撤回：逻辑删除记录')
        self._create('g_dem', scope='global', category='05', title='全局降级：旧规范')

        store.demote(self.home, 'c_dem', reason='阶段方案已过时')
        store.demote(self.home, 'g_dem', reason='全局规则已下线')
        head = vcs.head(self.home)
        store.supersede(self.home, ['c_sup'], 'c_act', reason='已并入活跃基线', apply=head)
        store.owner_change(self.home, 'withdraw', 'c_rev', '错误结论撤回')

        # open & global_index only surface active cards.
        brief = api.call(self.home, 'codex', 'orders', 'open', {})
        self.assertEqual([r['id'] for r in brief['approved']], ['c_act'])
        self.assertEqual(brief['global_index'], [])

        # Regular search only returns active card.
        reg = api.call(self.home, 'codex', 'orders', 'search', {'text': 'tok_common'})
        self.assertEqual([r['id'] for r in reg['approved']], ['c_act'])

        # search(include_demoted=True) returns active first, then demoted/archived/superseded, NEVER revoked.
        hist = api.call(self.home, 'codex', 'orders', 'search',
                        {'text': 'tok_common', 'include_demoted': True, 'receipt': True}, grant_id='g1')
        ids = [r['id'] for r in hist['approved']]
        self.assertEqual(ids[0], 'c_act')
        self.assertIn('c_dem', ids)
        self.assertIn('c_sup', ids)
        self.assertIn('c_arc', ids)
        self.assertNotIn('c_rev', ids)
        by_id = {r['id']: r for r in hist['approved']}
        self.assertEqual(by_id['c_dem']['status'], '已降级')
        self.assertEqual(by_id['c_dem']['demote_reason'], '阶段方案已过时')
        self.assertEqual(by_id['c_sup']['status'], '已被替代')
        self.assertEqual(by_id['c_sup']['superseded_by'], 'c_act@2')
        self.assertEqual(by_id['c_arc']['status'], '已归档')
        self.assertTrue(retrieval.verify(hist))

        # Explicit read: demoted/superseded/archived readable with metadata & blocked evidence; revoked rejected.
        rd_dem = api.call(self.home, 'codex', 'orders', 'read',
                          {'id': 'c_dem', 'revision': 2, 'evidence': True, 'receipt': True}, grant_id='g1')
        self.assertEqual(rd_dem['status'], '已降级')
        self.assertEqual(rd_dem['demote_reason'], '阶段方案已过时')
        self.assertEqual(rd_dem['evidence']['status'], 'blocked')
        self.assertNotIn('id', rd_dem['receipt'])
        self.assertTrue(retrieval.verify(rd_dem))

        rd_sup = api.call(self.home, 'codex', 'orders', 'read',
                          {'id': 'c_sup', 'revision': 2, 'evidence': True})
        self.assertEqual(rd_sup['status'], '已被替代')
        self.assertEqual(rd_sup['superseded_by'], 'c_act@2')
        self.assertEqual(rd_sup['evidence']['status'], 'blocked')

        rd_arc = api.call(self.home, 'codex', 'orders', 'read',
                          {'id': 'c_arc', 'revision': 1, 'evidence': True})
        self.assertEqual(rd_arc['status'], '已归档')
        self.assertEqual(rd_arc['evidence']['status'], 'blocked')

        with self.assertRaisesRegex(ValueError, 'No available version'):
            api.call(self.home, 'codex', 'orders', 'read', {'id': 'c_rev', 'revision': 2})

        # mark strictly rejects demoted, superseded, archived, and revoked.
        for cid, rev in (('c_dem', 2), ('c_sup', 2), ('c_arc', 1), ('c_rev', 2)):
            with self.subTest(cid=cid):
                res = api.call(self.home, 'codex', 'orders', 'mark',
                               {'id': cid, 'revision': rev, 'task': 't_mark'})
                self.assertEqual(res, {'counted': False})
        # Active card still counts normally.
        self.assertEqual(
            api.call(self.home, 'codex', 'orders', 'mark', {'id': 'c_act', 'revision': 2, 'task': 't_mark'}),
            {'counted': True},
        )

    def test_upstream_demote_and_supersede_block_downstream_active_cards(self):
        self._create('up1')
        self._create('mid1', depends_on=['up1@1'])
        self._create('leaf1', depends_on=['mid1@1'])
        self._create('up2')
        self._create('child2', depends_on=['up2@1'])
        self._create('rep2')

        # All active initially.
        self.assertEqual(
            api.call(self.home, 'codex', 'orders', 'read', {'id': 'leaf1', 'revision': 1})['status'],
            '已审核',
        )

        # Demote up1 -> blocks mid1 and leaf1 across search, read, and mark.
        store.demote(self.home, 'up1', reason='前提已失效')
        for blocked_id in ('mid1', 'leaf1'):
            with self.assertRaisesRegex(ValueError, 'No available version'):
                api.call(self.home, 'codex', 'orders', 'read', {'id': blocked_id, 'revision': 1})
            self.assertEqual(
                api.call(self.home, 'codex', 'orders', 'mark', {'id': blocked_id, 'revision': 1, 'task': 't1'}),
                {'counted': False},
            )
        # Even include_demoted=True must NOT expose broken active downstream cards.
        hist_ids = {r['id'] for r in api.call(self.home, 'codex', 'orders', 'search',
                                              {'text': 'tok_common', 'include_demoted': True})['approved']}
        self.assertNotIn('mid1', hist_ids)
        self.assertNotIn('leaf1', hist_ids)

        # Supersede up2 by rep2 -> blocks child2.
        store.supersede(self.home, ['up2'], 'rep2', reason='已由 rep2 替代', apply=vcs.head(self.home))
        with self.assertRaisesRegex(ValueError, 'No available version'):
            api.call(self.home, 'codex', 'orders', 'read', {'id': 'child2', 'revision': 1})
        self.assertEqual(
            api.call(self.home, 'codex', 'orders', 'mark', {'id': 'child2', 'revision': 1, 'task': 't2'}),
            {'counted': False},
        )

    def test_export_bundle_rejects_demoted_superseded_revoked_and_broken_dependents(self):
        self._create('b_ok')
        self._create('b_dem')
        self._create('b_sup')
        self._create('b_rev')
        self._create('b_child_dem', depends_on=['b_dem@1'])
        self._create('b_child_sup', depends_on=['b_sup@1'])

        store.demote(self.home, 'b_dem', reason='降级')
        store.supersede(self.home, ['b_sup'], 'b_ok', apply=vcs.head(self.home))
        store.owner_change(self.home, 'withdraw', 'b_rev', '撤回')

        parser = argparse.ArgumentParser()
        bundle.commands(parser.add_subparsers())
        sel = self.root / 'sel.json'
        out = self.root / 'out.bundle'

        for cid, rev in (('b_dem', 2), ('b_sup', 2), ('b_rev', 2), ('b_child_dem', 1), ('b_child_sup', 1)):
            with self.subTest(cid=cid):
                sel.write_text(dump([{'id': cid, 'revision': rev}]), encoding='utf-8')
                args = parser.parse_args(['export-bundle', '--scope', 'orders',
                                          '--selection', str(sel), '--out', str(out)])
                with self.assertRaises(ValueError):
                    args.handler(self.home, args)
                self.assertFalse(out.exists())

        # Active replacement card b_ok@2 still exports cleanly.
        sel.write_text(dump([{'id': 'b_ok', 'revision': 2}]), encoding='utf-8')
        args = parser.parse_args(['export-bundle', '--scope', 'orders',
                                  '--selection', str(sel), '--out', str(out)])
        res = args.handler(self.home, args)
        self.assertEqual(res['count'], 1)
        self.assertTrue(out.is_file())

    def test_demote_single_cli_preview_and_sign_moves_to_archive_and_prunes_dir(self):
        self._create('solo_dec', category='03')
        self._create('child_tech', category='21', depends_on=['solo_dec@1'])
        commits_before = self._commit_count()

        # Preview works without owner key and writes nothing.
        with patch.dict(os.environ, WHYWEFT_OWNER_KEY=''):
            prev = self._cli('demote', 'solo_dec', '--reason', '不再适用', '--preview')
        self.assertFalse(prev['applied'])
        self.assertEqual(prev['to_revision'], 2)
        self.assertIn('/_archive/', prev['to_path'])
        self.assertEqual([d['id'] for d in prev['affected_dependents']], ['child_tech'])
        self.assertEqual(self._commit_count(), commits_before)

        # Missing --reason rejected.
        self._cli('demote', 'solo_dec', fail=True)

        # Execute demote: 1 commit, moves to _archive/, prunes now-empty 01_决策 directory.
        done = self._cli('demote', 'solo_dec', '--reason', '不再适用')
        self.assertTrue(done['applied'])
        self.assertEqual(self._commit_count(), commits_before + 1)
        self.assertFalse((self.home / 'Brain/projects/orders/01_决策').exists())
        archived = list((self.home / 'Brain/projects/orders/_archive').glob('*__solo_dec.md'))
        self.assertEqual(len(archived), 1)
        card_doc = self._cli('show', 'solo_dec')
        self.assertEqual(card_doc['status'], 'demoted')
        self.assertEqual(card_doc['demote_reason'], '不再适用')
        self.assertEqual(card_doc['revision'], 2)
        self.assertTrue(card_doc['demoted_at'])

        # Cannot demote already-demoted card.
        self._cli('demote', 'solo_dec', '--reason', '重复降级', fail=True)

    def test_demote_expired_preview_grace_days_and_atomic_apply(self):
        base_day = date.fromisoformat(store.now())
        old_20 = (base_day - timedelta(days=20)).isoformat()
        old_5 = (base_day - timedelta(days=5)).isoformat()
        future_30 = (base_day + timedelta(days=30)).isoformat()

        self._create('exp_vu', valid_until=old_20)
        self._create('exp_rd', tier='short')
        self._create('in_grace', valid_until=old_5)
        self._create('fresh', valid_until=future_30)
        self._create('dep_on_exp', depends_on=['exp_vu@1'])

        # Force exp_rd's review_due to old_20 via signed commit so we test review_due expiry too.
        cards, paths = store.records(self.home)[:2]
        rd_card = dict(cards['exp_rd'], review_due=old_20)
        paths['exp_rd'].write_text(store.card_text(rd_card), encoding='utf-8')
        vcs.commit(self.home, 'backdate review_due for test', paths=[paths['exp_rd']])

        head = vcs.head(self.home)
        commits_before = self._commit_count()

        # Default --expired preview (grace_days=14): read-only, selects exp_vu & exp_rd only.
        prev = self._cli('demote', '--expired')
        self.assertFalse(prev['applied'])
        self.assertEqual(prev['count'], 2)
        self.assertEqual({c['id'] for c in prev['candidates']}, {'exp_vu', 'exp_rd'})
        self.assertEqual([d['id'] for d in prev['affected_dependents']], ['dep_on_exp'])
        self.assertEqual(self._commit_count(), commits_before)

        # Stale REVIEWED_HEAD rejected.
        self._cli('demote', '--expired', '--apply', '0' * 40, fail=True)
        self.assertEqual(self._commit_count(), commits_before)

        # Apply against current REVIEWED_HEAD in a single atomic signed commit.
        applied = self._cli('demote', '--expired', '--apply', head)
        self.assertTrue(applied['applied'])
        self.assertEqual(set(applied['ids']), {'exp_vu', 'exp_rd'})
        self.assertEqual(self._commit_count(), commits_before + 1)

        # grace_days=0 now surfaces in_grace.
        prev0 = self._cli('demote', '--expired', '--grace-days', '0')
        self.assertEqual([c['id'] for c in prev0['candidates']], ['in_grace'])

    def test_supersede_preview_and_atomic_apply_with_bidirectional_pointers(self):
        self._create('old_a')
        self._create('old_b')
        self._create('new_base')
        self._create('dep_a', depends_on=['old_a@1'])

        head = vcs.head(self.home)
        commits_before = self._commit_count()

        # Default CLI call is strictly read-only preview.
        with patch.dict(os.environ, WHYWEFT_OWNER_KEY=''):
            prev = self._cli('supersede', 'old_a', 'old_b', '--by', 'new_base', '--reason', '合并历史批次')
        self.assertFalse(prev['applied'])
        self.assertEqual(prev['replacement']['to_revision'], 2)
        self.assertEqual([s['id'] for s in prev['superseded']], ['old_a', 'old_b'])
        self.assertEqual([d['id'] for d in prev['affected_dependents']], ['dep_a'])
        self.assertEqual(self._commit_count(), commits_before)

        # Stale REVIEWED_HEAD rejected.
        self._cli('supersede', 'old_a', 'old_b', '--by', 'new_base', '--apply', 'a' * 40, fail=True)

        # Single atomic commit updates new_base + both old cards.
        done = self._cli('supersede', 'old_a', 'old_b', '--by', 'new_base',
                         '--reason', '合并历史批次', '--apply', head)
        self.assertTrue(done['applied'])
        self.assertEqual(self._commit_count(), commits_before + 1)

        new_doc = self._cli('show', 'new_base')
        self.assertEqual(new_doc['revision'], 2)
        self.assertEqual(new_doc['supersedes_cards'], ['old_a@2', 'old_b@2'])

        for oid in ('old_a', 'old_b'):
            old_doc = self._cli('show', oid)
            self.assertEqual(old_doc['status'], 'superseded')
            self.assertEqual(old_doc['revision'], 2)
            self.assertEqual(old_doc['superseded_by'], 'new_base@2')
            self.assertEqual(old_doc['demote_reason'], '合并历史批次')
            self.assertTrue(list((self.home / 'Brain/projects/orders/_archive').glob(f'*__{oid}.md')))

        # Follow superseded_by pointer from old card to active replacement via API read.
        rd_old = api.call(self.home, 'codex', 'orders', 'read', {'id': 'old_a', 'revision': 2})
        self.assertEqual(rd_old['status'], '已被替代')
        rep_id, rep_rev = rd_old['superseded_by'].split('@')
        rd_new = api.call(self.home, 'codex', 'orders', 'read', {'id': rep_id, 'revision': int(rep_rev)})
        self.assertEqual((rd_new['id'], rd_new['revision'], rd_new['status']), ('new_base', 2, '已审核'))

    def test_supersede_guards_block_self_cross_scope_inactive_and_self_dependency(self):
        self._create('ord_1', scope='orders')
        self._create('ord_2', scope='orders', depends_on=['ord_1@1'])
        self._create('glob_1', scope='global', category='05')
        self._create('dem_1', scope='orders')
        store.demote(self.home, 'dem_1', reason='已降级')
        head = vcs.head(self.home)

        # Self-supersede rejected.
        with self.assertRaisesRegex(ValueError, 'itself'):
            store.supersede(self.home, ['ord_1'], 'ord_1', apply=head)
        # Cross-scope supersede rejected.
        with self.assertRaisesRegex(ValueError, 'different scopes'):
            store.supersede(self.home, ['ord_1'], 'glob_1', apply=head)
        # Inactive replacement rejected.
        with self.assertRaisesRegex(ValueError, 'must be active'):
            store.supersede(self.home, ['ord_1'], 'dem_1', apply=head)
        # Inactive old card rejected.
        with self.assertRaisesRegex(ValueError, 'not active'):
            store.supersede(self.home, ['dem_1'], 'ord_1', apply=head)
        # Replacement depending on the card it supersedes is blocked by validate_links.
        with self.assertRaisesRegex(ValueError, 'dependency'):
            store.supersede(self.home, ['ord_1'], 'ord_2', apply=head)

    def test_create_and_approve_with_supersedes_are_atomic(self):
        self._create('old_c1')
        self._create('old_c2')
        self._create('old_a1')

        draft = self.root / 'new_create.json'
        draft.write_text(dump({
            'scope': 'orders', 'category': '40', 'subject': 'release/current',
            'title': '发版基线：v2 汇总', 'body': '## 结论\n合并旧记录。\n\n## 适用边界\n- 适用条件：当前。',
        }), encoding='utf-8')
        c_before = self._commit_count()
        res_c = self._cli('create', 'rel_v2', '--file', str(draft), '--supersedes', 'old_c1', 'old_c2')
        self.assertEqual(self._commit_count(), c_before + 1)
        self.assertEqual(res_c['superseded'], ['old_c1', 'old_c2'])
        self.assertEqual(self._cli('show', 'rel_v2')['supersedes_cards'], ['old_c1@2', 'old_c2@2'])
        self.assertEqual(self._cli('show', 'old_c1')['superseded_by'], 'rel_v2@1')
        self.assertEqual(self._cli('show', 'old_c2')['superseded_by'], 'rel_v2@1')

        # Approve with --supersedes in a single signed commit.
        pid = api.call(self.home, 'codex', 'orders', 'submit', {
            'task': 't_sup', 'stage': 'delivery', 'subject': 'handoff/status',
            'title': '交接基线：新阶段交付',
            'body': '## 结论\n替代旧交接记录。\n\n## 适用边界\n- 适用条件：当前。',
        })['id']
        a_before = self._commit_count()
        res_a = self._cli('approve', pid, '--supersedes', 'old_a1')
        self.assertEqual(self._commit_count(), a_before + 1)
        new_cid = res_a['ids'][0]
        self.assertEqual(res_a['superseded'], ['old_a1'])
        self.assertEqual(self._cli('show', new_cid)['supersedes_cards'], ['old_a1@2'])
        self.assertEqual(self._cli('show', 'old_a1')['superseded_by'], f'{new_cid}@1')

    def test_withdraw_reason_and_restore_with_and_without_commit(self):
        init_commit = self._create('c_dem', category='03')['commit']
        self._create('c_sup', category='21')
        self._create('c_rep', category='21')
        self._create('c_wd', category='40')

        store.demote(self.home, 'c_dem', reason='临时降级')
        store.supersede(self.home, ['c_sup'], 'c_rep', apply=vcs.head(self.home))
        self._cli('withdraw', 'c_wd', '--reason', '错误结论撤回')
        self.assertEqual(self._cli('show', 'c_wd')['revoke_reason'], '错误结论撤回')
        self.assertEqual(self._cli('show', 'c_wd')['supersedes'], 'c_wd@1')
        self.assertTrue(self._cli('show', 'c_wd')['revoked_at'])

        # edit cannot implicitly reactivate demoted/superseded/revoked cards.
        for cid in ('c_dem', 'c_sup', 'c_wd'):
            with self.assertRaisesRegex(ValueError, 'reactivate'):
                store.owner_change(self.home, 'edit', cid, {'title': '偷偷恢复'})

        # Convenient restore WITHOUT <commit> reactivates demoted/superseded/revoked and moves back from _archive/.
        for cid, expected_folder in (('c_dem', '01_决策'), ('c_sup', '04_知识'), ('c_wd', '05_记录')):
            self._cli('restore', cid)
            doc = self._cli('show', cid)
            self.assertEqual(doc['status'], 'active')
            self.assertEqual(doc['revision'], 3)
            for cleared in ('demoted_at', 'demote_reason', 'superseded_by', 'revoked_at', 'revoke_reason'):
                self.assertNotIn(cleared, doc)
            self.assertTrue(list((self.home / 'Brain/projects/orders' / expected_folder).glob(f'*__{cid}.md')))
            self.assertEqual(
                api.call(self.home, 'codex', 'orders', 'read', {'id': cid, 'revision': 3})['status'],
                '已审核',
            )
        self.assertFalse((self.home / 'Brain/projects/orders/_archive').exists())

        # Restoring an already-active card without commit fails.
        self._cli('restore', 'c_dem', fail=True)

        # Legacy restore WITH 40-hex <commit> still restores historical ancestor content.
        store.owner_change(self.home, 'edit', 'c_dem', {'body': '修改后的正文'})
        self._cli('restore', 'c_dem', init_commit)
        restored = self._cli('show', 'c_dem')
        self.assertIn('核心结论 tok_common', restored['body'])
        self.assertEqual(restored['revision'], 5)

    def test_history_format_audit_is_separate_from_approved_changes(self):
        self._create('historical')
        self._create('hidden')
        self._create('unrelated', scope='other')
        self._create('live')
        store.demote(self.home, 'historical', reason='旧版本')
        store.demote(self.home, 'unrelated', reason='旧版本')
        store.owner_change(self.home, 'withdraw', 'hidden')
        plan_path = self.root / 'audit.json'
        before = self._vault_snapshot()
        report = self._cli('normalize-cards', '--export-plan', str(plan_path),
                           '--scope', 'orders', '--include-history')
        self.assertEqual(report['summary']['history_scanned'], 1)
        plan = json.loads(plan_path.read_text())
        self.assertEqual([r['id'] for r in plan['items']], ['live'])
        self.assertEqual([r['id'] for r in plan['history_read_only']], ['historical'])
        self.assertEqual(plan['history_read_only'][0]['missing_sections'], ['依据'])
        self.assertNotIn('body', plan['history_read_only'][0])
        self.assertNotIn('hidden', plan_path.read_text())
        self.assertEqual(self._vault_snapshot(), before)
        plan['scope'] = 'other'
        plan_path.write_text(dump(plan))
        with self.assertRaisesRegex(ValueError, 'Scope mismatch'):
            normalize.apply_plan(self.home, plan_path)

    def test_normalization_cannot_renew_overdue_cards_or_their_dependents(self):
        with patch.object(store, 'now', return_value='2020-01-01'):
            self._create('expired')
            self._create('dependent', depends_on=['expired@1'])
        self._create('other')
        head = vcs.head(self.home)
        before = store.records(self.home)[0]
        plan = self.root / 'dates.json'
        plan.write_text(dump({'base_head': head, 'items': [{
            'id': 'other', 'base_revision': 1,
            'proposed': {'status': 'superseded', 'superseded_by': 'expired'},
        }]}))
        with self.assertRaisesRegex(ValueError, 'expired'):
            normalize.apply_plan(self.home, plan)
        with self.assertRaisesRegex(ValueError, 'expired'):
            store.supersede(self.home, ['other'], 'expired')
        plan.write_text(dump({'base_head': head, 'items': [{
            'id': 'expired', 'base_revision': 1,
            'proposed': {'title': '旧卡：更改标题不更新依据'},
        }]}))
        normalize.apply_plan(self.home, plan, apply=head, cascade_deps=True)
        after = store.records(self.home)[0]
        for cid in ('expired', 'dependent'):
            self.assertEqual(after[cid]['revision'], 2)
            self.assertEqual(after[cid]['verified_at'], before[cid]['verified_at'])
            self.assertEqual(after[cid]['review_due'], before[cid]['review_due'])
            with self.assertRaisesRegex(ValueError, 'No available version'):
                api.call(self.home, 'codex', 'orders', 'read', {'id': cid, 'revision': 2})

    def test_normalize_cards_combined_plan_with_demote_and_supersede(self):
        self._create('keep_base', category='40', subject='orders/release-v1', title='旧标题无冒号',
                     body='核心结论：当前基线已发布。适用条件：全环境。')
        self._create('old_batch', category='40', subject='batch-e1', title='历史批次一')
        self._create('old_note', category='03', subject='old-plan', title='已完成旧规划')
        self._create('dep_on_note', category='21', depends_on=['old_note@1'])

        head = vcs.head(self.home)
        plan_file = self.root / 'norm-r3.json'
        plan = {
            'base_head': head,
            'scope': 'orders',
            'items': [
                {
                    'id': 'keep_base',
                    'base_revision': 1,
                    'scope': 'orders',
                    'proposed': {
                        'subject': 'release/current',
                        'title': '发版基线：v1.6.0 已发布',
                        'body': '## 结论\n当前基线已发布。\n\n## 适用边界\n- 适用条件：全环境。',
                    },
                },
                {
                    'id': 'old_batch',
                    'base_revision': 1,
                    'scope': 'orders',
                    'proposed': {
                        'status': 'superseded',
                        'superseded_by': 'keep_base',
                        'demote_reason': '已并入发版基线',
                    },
                },
                {
                    'id': 'old_note',
                    'base_revision': 1,
                    'scope': 'orders',
                    'proposed': {
                        'status': 'demoted',
                        'demote_reason': '规划已全部交付',
                    },
                },
            ],
        }
        plan_file.write_text(dump(plan), encoding='utf-8')
        commits_before = self._commit_count()

        # Preview is read-only, resolves plain ID keep_base -> keep_base@2, flags broken downstream ref.
        preview = normalize.apply_plan(self.home, plan_file)
        self.assertFalse(preview['applied'])
        self.assertEqual(self._commit_count(), commits_before)
        changes_by_id = {c['id']: c for c in preview['changes']}
        self.assertEqual(changes_by_id['old_batch']['superseded_by'], 'keep_base@2')
        self.assertIn('/_archive/', changes_by_id['old_batch']['to_path'])
        self.assertEqual(changes_by_id['old_note']['status'], {'from': 'active', 'to': 'demoted'})
        self.assertEqual(preview['affected_dependents'][0]['id'], 'dep_on_note')
        self.assertEqual(preview['affected_dependents'][0]['broken_refs'], ['old_note@1'])

        # Apply in ONE atomic owner-signed commit.
        applied = normalize.apply_plan(self.home, plan_file, apply=head)
        self.assertTrue(applied['applied'])
        self.assertEqual(self._commit_count(), commits_before + 1)

        cards = store.records(self.home)[0]
        self.assertEqual(cards['keep_base']['revision'], 2)
        self.assertEqual(cards['keep_base']['supersedes_cards'], ['old_batch@2'])
        self.assertEqual(cards['old_batch']['status'], 'superseded')
        self.assertEqual(cards['old_batch']['superseded_by'], 'keep_base@2')
        self.assertEqual(cards['old_note']['status'], 'demoted')
        self.assertEqual(cards['old_note']['demote_reason'], '规划已全部交付')

        # Guard: cannot supersede by a card that is also demoted in the same plan.
        bad_plan = self.root / 'norm-bad.json'
        self._create('x1')
        self._create('x2')
        bad_plan.write_text(dump({
            'base_head': vcs.head(self.home),
            'items': [
                {'id': 'x1', 'base_revision': 1, 'proposed': {'status': 'demoted', 'demote_reason': '降级'}},
                {'id': 'x2', 'base_revision': 1, 'proposed': {'status': 'superseded', 'superseded_by': 'x1'}},
            ],
        }), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'must be an active card'):
            normalize.apply_plan(self.home, bad_plan)

    def test_receipts_report_demoted_and_cross_card_superseded_without_effective_true(self):
        p_dem = api.call(self.home, 'codex', 'orders', 'submit', {
            'task': 't_r1', 'stage': 'decision', 'subject': 'rec/dem',
            'title': '回执降级：待降级卡', 'body': '回执降级测试内容。',
        })['id']
        p_sup = api.call(self.home, 'codex', 'orders', 'submit', {
            'task': 't_r2', 'stage': 'decision', 'subject': 'rec/sup',
            'title': '回执替代：待替代卡', 'body': '回执替代测试内容。',
        })['id']
        c_dem = store.decide(self.home, p_dem, 'approve')['ids'][0]
        c_sup = store.decide(self.home, p_sup, 'approve')['ids'][0]
        self._create('c_rep')

        store.demote(self.home, c_dem, reason='结论已降级')
        store.supersede(self.home, [c_sup], 'c_rep', apply=vcs.head(self.home))

        bridge_dir = self.root / 'bridge'
        inbox = bridge_dir / 'inbox'
        inbox.mkdir(parents=True)
        (inbox / 'check.json').write_text(dump({'action': 'status', 'ids': [p_dem, p_sup]}), encoding='utf-8')
        receipts.process(self.home, bridge_dir)

        out = read(bridge_dir / 'outbox/check.json')
        row_dem, row_sup = out['results']
        self.assertEqual((row_dem['status'], row_dem['effective']), ('demoted', False))
        self.assertEqual(row_dem['demote_reason'], '结论已降级')
        self.assertEqual((row_sup['status'], row_sup['effective']), ('superseded', False))
        self.assertEqual(row_sup['superseded_by'], 'c_rep@2')

    def test_bridge_schema_and_dispatch_include_demoted(self):
        schema = bridge._schema('search')['inputSchema']
        self.assertEqual(schema['properties']['include_demoted'], {'type': 'boolean'})
        bridge._validate('search', {'text': 'tok', 'include_demoted': True})
        with self.assertRaises(ValueError):
            bridge._validate('search', {'include_demoted': 'yes'})
        with self.assertRaises(ValueError):
            bridge._validate('open', {'include_demoted': True})

        self._create('b_act')
        self._create('b_dem')
        self._create('b_rev')
        store.demote(self.home, 'b_dem', reason='降级')
        store.owner_change(self.home, 'withdraw', 'b_rev')

        cred_path = self.root / 'cred.json'
        sock_path = self.root / 'broker.sock'
        grant = bridge._grant(
            self.home,
            argparse.Namespace(
                tool='codex', scope='orders', profile=[], write=False, hours=1,
                credential=cred_path, socket=sock_path, global_access=False, scopes=[],
            ),
        )
        cred = read(cred_path)
        req_default = {'id': cred['id'], 'token': cred['token'], 'action': 'search',
                       'data': {'text': 'tok_common'}, 'cwd': ''}
        res_default = bridge._dispatch(self.home, req_default)
        self.assertEqual([r['id'] for r in res_default['approved']], ['b_act'])

        req_hist = {'id': cred['id'], 'token': cred['token'], 'action': 'search',
                    'data': {'text': 'tok_common', 'include_demoted': True}, 'cwd': ''}
        res_hist = bridge._dispatch(self.home, req_hist)
        self.assertEqual([r['id'] for r in res_hist['approved']], ['b_act', 'b_dem'])
        self.assertEqual(grant['tool'], 'codex')

    def test_submission_check_allows_new_proposal_after_demote_and_blocks_targeting_demoted(self):
        self._create('old_sub', subject='deploy/policy', title='部署规范：旧版')
        db = store.database(self.home)
        # While active, same-subject new submission is skipped with read_before_update.
        blocked = api.call(self.home, 'codex', 'orders', 'submit', {
            'task': 't_sub1', 'stage': 'decision', 'subject': 'deploy/policy',
            'title': '部署规范：新版', 'body': '新版部署约束与回滚流程。',
        }, db=db)
        self.assertEqual(blocked, {'skipped': 'read_before_update'})

        # Demote old_sub -> new proposal on same subject is allowed; targeting demoted card is rejected.
        store.demote(self.home, 'old_sub', reason='旧规范下线')
        db = store.database(self.home)
        bad_target = api.call(self.home, 'codex', 'orders', 'submit', {
            'task': 't_sub2', 'stage': 'decision', 'subject': 'deploy/policy',
            'title': '部署规范：修订降级卡', 'body': '尝试修订降级卡正文。',
            'target': 'old_sub', 'base': 2,
        }, db=db)
        self.assertEqual(bad_target, {'skipped': 'check_target'})

        ok_new = api.call(self.home, 'codex', 'orders', 'submit', {
            'task': 't_sub3', 'stage': 'decision', 'subject': 'deploy/policy',
            'title': '部署规范：重启新版', 'body': '重新制定的新版部署规范正文。',
        }, db=db)
        self.assertTrue(ok_new['queued'])

    def test_main_incremental_sync_for_demote_supersede_and_restore(self):
        p_src = api.call(self.home, 'codex', 'orders', 'submit', {
            'task': 't_inc', 'stage': 'decision', 'subject': 'inc/src',
            'title': '增量来源：原始结论', 'body': '增量同步来源卡 inc_src_tok。',
        })['id']
        p_derv = api.call(self.home, 'codex', 'orders', 'submit', {
            'task': 't_inc2', 'stage': 'delivery', 'subject': 'inc/derv',
            'title': '增量派生：子提案', 'body': '派生子提案 inc_derv_tok。',
            'derived_from': [p_src],
        })['id']
        src_cid = store.decide(self.home, p_src, 'approve')['ids'][0]
        self._create('inc_rep', body='替代增量卡 inc_rep_tok')
        db = store.database(self.home)

        def snap_db():
            with closing(sqlite3.connect(db)) as conn:
                return conn.execute(
                    'SELECT id,scope,pending,rev,status,category,subject,created,conflict,expires,data '
                    'FROM cards ORDER BY id'
                ).fetchall()

        # 1. Demote via incremental sync (zero store.records scan); derived pending becomes held.
        store.demote(self.home, src_cid, reason='增量降级验证')
        with patch.object(store, 'records', side_effect=AssertionError('must not scan Brain')):
            self.assertFalse(api.call(self.home, 'codex', 'orders', 'search', {'text': 'inc_src_tok'})['approved'])
            self.assertFalse(api.call(self.home, 'codex', 'orders', 'search', {'text': 'inc_derv_tok'})['pending'])
            hist = api.call(self.home, 'codex', 'orders', 'search',
                            {'text': 'inc_src_tok', 'include_demoted': True})
            self.assertEqual([r['id'] for r in hist['approved']], [src_cid])
        inc_rows = snap_db()
        store.database(self.home, force=True)
        self.assertEqual(inc_rows, snap_db())

        # 2. Restore without commit via incremental sync; derived pending re-enters with @3.
        store.owner_change(self.home, 'restore', src_cid)
        with patch.object(store, 'records', side_effect=AssertionError('must not scan Brain')):
            got = api.call(self.home, 'codex', 'orders', 'search', {'text': 'inc_src_tok'})
            self.assertEqual([(r['id'], r['revision']) for r in got['approved']], [(src_cid, 3)])
            derv = search.get(db, 'orders', p_derv, 1)
            self.assertIsNotNone(derv)
            self.assertIn(f'{src_cid}@3', derv['depends_on'])
        inc_rows = snap_db()
        store.database(self.home, force=True)
        self.assertEqual(inc_rows, snap_db())

        # 3. Supersede via incremental sync.
        store.supersede(self.home, [src_cid], 'inc_rep', apply=vcs.head(self.home))
        with patch.object(store, 'records', side_effect=AssertionError('must not scan Brain')):
            self.assertFalse(api.call(self.home, 'codex', 'orders', 'search', {'text': 'inc_src_tok'})['approved'])
            self.assertFalse(api.call(self.home, 'codex', 'orders', 'search', {'text': 'inc_derv_tok'})['pending'])
            hist2 = api.call(self.home, 'codex', 'orders', 'search',
                             {'text': 'inc_src_tok', 'include_demoted': True})
            self.assertEqual(hist2['approved'][0]['superseded_by'], 'inc_rep@2')
        inc_rows = snap_db()
        store.database(self.home, force=True)
        self.assertEqual(inc_rows, snap_db())

    def test_doctor_validates_schema_v3_and_flags_v2(self):
        self._create('doc_c1')
        db = store.database(self.home)
        idx_ok = doctor._check_index(self.home)
        self.assertEqual(idx_ok['status'], 'ok')
        self.assertEqual(idx_ok['details']['schema_version'], 3)
        self.assertEqual(idx_ok['details']['expected_schema'], 3)
        self.assertTrue(idx_ok['details']['schema_match'])
        self.assertTrue(idx_ok['details']['integrity_ok'])

        # Downgrade SQLite file to v2 -> doctor flags schema mismatch cleanly in read-only mode.
        cards = store.records(self.home)[0]
        db.unlink()
        build_legacy_v2(db, [c for c in cards.values() if c['category'] != '01'])
        idx_bad = doctor._check_index(self.home)
        self.assertEqual(idx_bad['status'], 'error')
        self.assertEqual(idx_bad['details']['schema_version'], 2)
        self.assertEqual(idx_bad['details']['expected_schema'], 3)
        self.assertFalse(idx_bad['details']['schema_match'])

    def test_audit_purge_strictly_read_only_enumerates_all_locations_without_leaking_body(self):
        needle = 'LEAK_MARKER_XYZ99'
        secret_body = 'SENSITIVE_BODY_NEVER_PRINT_887766'
        priv_secret = 'PRIVATE_FILE_NEVER_SCAN_991122'

        # Populate Private/ (must never be touched or leaked).
        priv_file = self.home / 'Private/personal.txt'
        priv_file.write_text(f'{needle} {priv_secret}\n', encoding='utf-8')

        # Submit & approve a proposal containing the marker (populates agent branch, receipts, Brain, review log).
        pid = api.call(self.home, 'codex', 'orders', 'submit', {
            'task': 't_leak', 'stage': 'decision', 'subject': 'audit/leak',
            'title': '敏感排查：模拟泄露记录',
            'body': f'## 结论\n包含标记 {needle} 与 {secret_body}。\n\n## 适用边界\n- 适用条件：测试。',
        })['id']
        cid = store.decide(self.home, pid, 'approve')['ids'][0]

        # Also queue a second pending proposal with the marker.
        q_pid = api.call(self.home, 'codex', 'orders', 'submit', {
            'task': 't_leak_q', 'stage': 'test', 'subject': 'audit/queued',
            'title': '敏感排查：队列中提案',
            'body': f'队列暂存标记 {needle} 与 {secret_body}。',
        })['id']

        # Build search index, add usage entry, build reading copies, and drop synthetic backup file.
        api.call(self.home, 'codex', 'orders', 'mark', {'id': cid, 'revision': 1, 'task': 't_use'})
        old_copies = layout.ensure_private_sub(self.home, '记忆/projects/orders/01_决策')
        (old_copies / f'2026-01-01_old__{cid}.md').write_text(f'{needle} {secret_body}')
        backups_dir = layout.ensure_private_sub(self.home, 'Backups')
        backup_name = '20261226T010203000000.bundle.cms'
        (backups_dir / backup_name).write_bytes(b'opaque-cms-ciphertext')

        # Capture exact vault snapshot BEFORE audit-purge.
        before_snap = self._vault_snapshot()

        # Run audit-purge WITHOUT owner key for keyword AND for card ID AND for dash-prefixed target.
        with patch.dict(os.environ, WHYWEFT_OWNER_KEY=''):
            kw_report = self._cli('audit-purge', needle)
            id_report = self._cli('audit-purge', cid)
            dash_report = self._cli('audit-purge', '--', '-dash-nonexistent')

        # Strictly zero disk writes (not even mtime or lock file changes).
        self.assertEqual(self._vault_snapshot(), before_snap)

        # Verify keyword report covers every affected layer.
        self.assertTrue(kw_report['read_only'])
        self.assertTrue(kw_report['any_match'])
        self.assertTrue(any(p.endswith(f'__{cid}.md') for p in kw_report['brain_paths']))
        self.assertGreaterEqual(kw_report['git_main']['commit_count'], 1)
        self.assertIsNotNone(kw_report['git_main']['oldest_commit'])
        self.assertIsNotNone(kw_report['git_main']['newest_commit'])
        self.assertTrue(any(b['branch'] == 'agent/codex' and f'proposals/{pid}.json' in b['matched_paths']
                            for b in kw_report['agent_branches']))
        self.assertIn(f'{q_pid}.json', kw_report['workspace']['queue'])
        self.assertIn(f'{pid}.json', kw_report['workspace']['receipts'])
        self.assertIn(cid, kw_report['workspace']['search_sqlite']['matched_ids'])
        self.assertIn(q_pid, kw_report['workspace']['search_sqlite']['matched_ids'])
        self.assertTrue(any(p.endswith(f'__{cid}.md') for p in kw_report['workspace']['reading_copies']))
        self.assertEqual(kw_report['workspace']['backups'], [backup_name])
        self.assertGreaterEqual(len(kw_report['remediation_steps']), 4)

        # Card ID report also locates the review log and .usage citation count.
        self.assertTrue(id_report['review_logs'])
        self.assertEqual(id_report['workspace']['search_sqlite']['usage_matches'], 1)

        # Dash-prefixed target does not confuse git flag parsing.
        self.assertFalse(dash_report['any_match'])

        # Zero leakage of sensitive body, private file contents, or raw keyword string.
        for serialized in (dump(kw_report), dump(id_report)):
            self.assertNotIn(secret_body, serialized)
            self.assertNotIn(priv_secret, serialized)
            self.assertNotIn(needle, serialized)
            self.assertNotIn('Private', serialized)

    def test_audit_purge_fresh_vault_zero_writes_and_invalid_targets(self):
        before = self._vault_snapshot()
        with patch.dict(os.environ, WHYWEFT_OWNER_KEY=''):
            report = self._cli('audit-purge', 'nonexistent_marker_404')
        self.assertEqual(self._vault_snapshot(), before)
        self.assertFalse(report['any_match'])
        self.assertFalse(report['workspace']['search_sqlite']['exists'])
        self.assertEqual(report['workspace']['backups'], [])
        self.assertIsNone(report['workspace']['backups_note'])

        for bad in ('', '   ', 'a\nb', 'x' * 241):
            with self.assertRaises(ValueError):
                maintenance.audit_purge(self.home, bad)

    def test_daily_review_skips_demoted_superseded_and_flags_broken_dependents(self):
        self._create('d_up', valid_until='2020-01-01')
        self._create('d_sup', valid_until='2020-01-01')
        self._create('d_rep')
        self._create('d_child', depends_on=['d_up@1'])

        store.demote(self.home, 'd_up', reason='历史降级')
        store.supersede(self.home, ['d_sup'], 'd_rep', apply=vcs.head(self.home))

        cards, _, _, _, pending, held = store.snapshot(self.home)
        urgent, routine, _ = maintenance._review(
            cards, pending, held, date.fromisoformat(store.now()), {}, False, {},
        )
        urgent_ids = {r['id'] for r in urgent}
        routine_ids = {r['id'] for r in routine}
        self.assertNotIn('d_up', urgent_ids | routine_ids)
        self.assertNotIn('d_sup', urgent_ids | routine_ids)
        self.assertIn('d_child', urgent_ids)

    def test_supersede_rejects_expired_replacement_demote_mutual_exclusion_and_audit_symlink_guards(self):
        self._create('act_old', scope='orders')
        self._create('exp_rep', scope='orders', valid_until='2020-01-01')
        head = vcs.head(self.home)

        # Direct supersede rejects an already-expired replacement card.
        with self.assertRaisesRegex(ValueError, 'expired'):
            store.supersede(self.home, ['act_old'], 'exp_rep', apply=head)

        # normalize-cards plan also rejects superseding by an already-expired replacement card.
        plan_file = self.root / 'exp_sup.json'
        plan_file.write_text(dump({
            'base_head': head,
            'items': [{
                'id': 'act_old', 'base_revision': 1, 'scope': 'orders',
                'proposed': {'status': 'superseded', 'superseded_by': 'exp_rep'},
            }],
        }), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'expired'):
            normalize.apply_plan(self.home, plan_file)

        # demote --expired rejects combining --preview and --apply.
        with self.assertRaisesRegex(ValueError, 'preview or --apply'):
            store.demote(self.home, expired=True, preview=True, apply=head)

        # audit_purge rejects symlinked vault root and skips symlinked Workspace without traversing outside.
        sym_home = self.root / 'sym_vault'
        sym_home.symlink_to(self.home)
        with self.assertRaisesRegex(ValueError, 'Unsafe local directory'):
            maintenance.audit_purge(sym_home, 'act_old')

        ext_ws = self.root / 'ext_ws'
        (ext_ws / 'queue').mkdir(parents=True)
        (ext_ws / 'queue/leak.json').write_text('EXT_SYMLINK_LEAK_TOKEN', encoding='utf-8')
        alt_vault = self.root / 'alt_vault'
        alt_vault.mkdir(mode=0o700)
        (alt_vault / 'Workspace').symlink_to(ext_ws)
        rep = maintenance.audit_purge(alt_vault, 'EXT_SYMLINK_LEAK_TOKEN')
        self.assertFalse(rep['any_match'])
        self.assertEqual(rep['workspace']['queue'], [])


if __name__ == '__main__':
    unittest.main()
