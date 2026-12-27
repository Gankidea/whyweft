import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from whyweft import layout, maintenance, store
from whyweft.__main__ import cli, run


class CardAuditTests(unittest.TestCase):
    def test_groups_are_scoped_and_do_not_disclose_content(self):
        card = dict(category='03', scope='demo', status='active', subject='test/topic',
                    title='内部标题：仅供核查', body='## 结论\n内部内容\n## 依据\n记录\n## 适用边界\n测试')
        cards = dict(a=card, b=dict(card, subject='test/other'),
                     c=dict(card, subject='TEST/topic', body='其他结论'),
                     d=dict(card, scope='global', valid_until='2026-01-01'), e=dict(card, category='01'),
                     f=dict(card, status='superseded'), g=dict(card, status='demoted'),
                     h=dict(card, status='revoked'), i=dict(card, status='archived'))
        with patch.object(store, 'now', return_value='2026-01-01'), \
                patch('whyweft.api.check_read_access', return_value={}), \
                patch.object(store, 'reviewed_records', return_value=(cards, {}, {})):
            result = maintenance.card_audit(Path('unused'))
        self.assertEqual(result['scanned'], 4)
        serialized = json.dumps(result, ensure_ascii=False)
        for secret in ('内部标题', '内部内容', '其他结论', 'test/topic'):
            self.assertNotIn(secret, serialized)
        groups = {r['issue']: r['ids'] for r in result['findings']}
        self.assertEqual(groups['duplicate_body'], ['a', 'b'])
        self.assertEqual(groups['subject_conflict'], ['a', 'c'])
        self.assertEqual(groups['expired'], ['d'])
        self.assertTrue(all(r['suggestion'] for r in result['findings']))

    def test_real_cli_read_only_with_legacy_card(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            home, key = root / 'vault', root / 'owner'
            subprocess.run(['ssh-keygen', '-q', '-t', 'ed25519', '-f', key, '-N', ''], check=True)
            with patch.dict(os.environ, WHYWEFT_OWNER_KEY=str(key)):
                layout.initialize(home, key, 'unit')
                store.owner_change(home, 'create', 'old', dict(scope='demo', category='03',
                                   tier='medium', title='old title', body='old body'))
            args = cli().parse_args(['--home', str(home), 'card-audit'])
            self.assertTrue(args.unlocked)

            def snapshot():
                return {p: p.stat().st_mtime_ns for p in home.rglob('*') if p.is_file()}

            before = snapshot()
            with patch.object(store, 'now', return_value='2100-01-01'):
                result = run(home, args)
            self.assertEqual(before, snapshot())
            self.assertEqual(result['scanned'], 1)
            issues = {r['issue'] for r in result['findings']}
            self.assertTrue({'missing_sections', 'review_due', 'missing_colon_title'} <= issues)

    def test_evidence_and_opposing_rules_are_review_hints_not_decisions(self):
        def card(topic, conclusion, evidence='验收记录', **extra):
            body = f'## 结论\n{conclusion}\n## 依据\n{evidence}\n## 适用边界\n当前版本'
            return dict(dict(category='03', scope='demo', status='active', subject='rule/' + topic,
                             title='访问：范围', body=body), **extra)

        cards = {
            'a': card('one', '默认允许导出附件。', '待补充'),
            'b': card('two', '默认禁止导出附件。', '<!-- 未核实 -->'),
            'c': card('three', '默认禁止导出文档。'),
            'd': card('four', '默认允许导出文档。', scope='global'),
            'e': card('five', '默认允许导出文档。', status='demoted'),
            'f': card('six', '默认允许导出文档。', category='01'),
            'g': card('seven', '默认禁止导出附件。', '另一份证据'),
        }
        with patch('whyweft.api.check_read_access', return_value={}), \
                patch.object(store, 'reviewed_records', return_value=(cards, {}, {})):
            result = maintenance.card_audit(Path('unused'))
        self.assertEqual([r['ids'] for r in result['findings'] if r['issue'] == 'missing_evidence'],
                         [['a'], ['b']])
        self.assertEqual([r['ids'] for r in result['findings'] if r['issue'] == 'opposing_rules'],
                         [['a', 'b', 'g']])
        for value in ('导出', '验收记录', '另一份证据', 'rule/one'):
            self.assertNotIn(value, json.dumps(result, ensure_ascii=False))

    def test_daily_reuses_snapshot_and_does_not_copy_evidence_or_change_main(self):
        from datetime import date
        from whyweft import vcs

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            home, key = root / 'vault', root / 'owner'
            subprocess.run(['ssh-keygen', '-q', '-t', 'ed25519', '-f', key, '-N', ''], check=True)
            with patch.dict(os.environ, WHYWEFT_OWNER_KEY=str(key)):
                layout.initialize(home, key, 'unit')
                for cid in ('first', 'second'):
                    store.owner_change(home, 'create', cid, dict(scope='demo', category='03',
                                       subject='test/' + cid, title='内部标题：' + cid, body='内部原文'))
            original = vcs.head(home)
            with patch.object(store, 'reviewed_records', side_effect=AssertionError('second scan')):
                result = maintenance._daily(home, date.today())
            text = (home / '00_收件箱' / result['report']).read_text()
            self.assertIn('缺少依据', text)
            self.assertIn('重复', text)
            for secret in ('内部标题', '内部原文', 'test/first'):
                self.assertNotIn(secret, text)
            self.assertEqual(vcs.head(home), original)
