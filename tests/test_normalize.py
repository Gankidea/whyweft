"""Isolated unit tests for Batch R2: card structure validation, smart summary, and ww normalize-cards."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from whyweft import __main__ as cli_main
from whyweft import api, bridge, layout, normalize, receipts, store, vcs


CANONICAL_BODY = (
    '## 结论\n'
    '公开源码与个人记忆库物理分离，仅白名单文件可进入公开仓库。\n\n'
    '## 依据\n'
    '- 避免记忆原件与本机宿主配置外泄。\n'
    '- 同步前校验私有仓库可见性与仓库 ID。\n\n'
    '## 适用边界\n'
    '- 适用条件：公开代码仓与私有记忆库并行维护阶段。\n'
    '- 复核触发：白名单规则或同步协议变更时复核。'
)


class NormalizeHelpersTest(unittest.TestCase):
    def test_subject_canonical_validation(self):
        # Valid canonical domain/topic subjects.
        self.assertTrue(normalize.is_canonical_subject('arch/broker-over-files', 'whyweft'))
        self.assertTrue(normalize.is_canonical_subject('mcp/contract-v2', 'global'))
        self.assertTrue(normalize.is_canonical_subject('a' * 31 + '/' + 'b' * 32, 'whyweft'))
        # Redundant scope prefix rejected.
        self.assertFalse(normalize.is_canonical_subject('whyweft/mcp-contract', 'whyweft'))
        self.assertFalse(normalize.is_canonical_subject('global/coding-style', 'global'))
        # Non-redundant prefix that merely starts with scope letters is allowed.
        self.assertTrue(normalize.is_canonical_subject('whyweft-v2/mcp', 'whyweft'))
        # Invalid forms: Chinese, uppercase, no slash, >2 segments, >64 chars, bad hyphens.
        for bad in (
            '中文主题/测试',
            'Arch/Broker',
            'single-segment',
            'a/b/c',
            'a' * 32 + '/' + 'b' * 32,
            '-lead/topic',
            'domain/trail-',
            'domain/double--dash',
            '',
        ):
            with self.subTest(subject=bad):
                self.assertFalse(normalize.is_canonical_subject(bad, 'whyweft'))

    def test_title_display_prefix_stripping_and_colon_check(self):
        # Exact 【scope·group】 prefix stripped (including accidental duplicates).
        self.assertEqual(
            normalize.strip_display_prefix('【whyweft·记录】发版基线：v1.6.0 已发布'),
            ('发版基线：v1.6.0 已发布', True),
        )
        self.assertEqual(
            normalize.strip_display_prefix('【global·方法】【global·方法】 临时授权：缺权只报缺口'),
            ('临时授权：缺权只报缺口', True),
        )
        # Ordinary brackets without middle dot `·` are NOT falsely stripped.
        self.assertEqual(
            normalize.strip_display_prefix('【重要】架构约束：禁止第三方依赖'),
            ('【重要】架构约束：禁止第三方依赖', False),
        )
        # Empty after stripping prefix.
        self.assertEqual(normalize.strip_display_prefix('【whyweft·记录】   '), ('', True))
        # Colon paradigm check (both full-width and ASCII colons, non-empty sides).
        self.assertTrue(normalize.has_colon_title('临时授权：缺权只报缺口'))
        self.assertTrue(normalize.has_colon_title('Cache policy: rebuild from markdown'))
        self.assertFalse(normalize.has_colon_title('临时授权边界'))
        self.assertFalse(normalize.has_colon_title('临时授权：'))
        self.assertFalse(normalize.has_colon_title('：仅结论'))

    def test_skeleton_detection_and_legacy_single_line_lossless_split(self):
        self.assertEqual(normalize.missing_sections(CANONICAL_BODY), [])
        # Headings inside fenced code blocks must not satisfy section requirements.
        fenced_only = '普通正文\n```markdown\n## 结论\n假结论\n\n## 适用边界\n假边界\n```'
        self.assertEqual(normalize.missing_sections(fenced_only), ['结论', '依据', '适用边界'])

        legacy = (
            '核心结论：程序源码与公开文档发布在公开仓库并通过白名单忽略规则屏蔽本机配置，'
            '个人记忆库独立存放在库外专用目录并绑定独立私有 Git 远端。'
            '背景与理由：防止个人记忆、授权凭证和宿主本机配置随公开代码外泄；'
            'GitHub 同步前通过 gh 校验仓库私有可见性与首次记录的仓库 ID，验证失败即中止传输。'
            '适用条件：源码公开发布与个人数据私有同步并行阶段。'
            '复核条件：公开仓库跟踪清单、同步策略或远端托管平台变化时复核。'
        )
        split_body, was_split = normalize.split_legacy_body(legacy)
        self.assertTrue(was_split)
        self.assertEqual(normalize.missing_sections(split_body), [])
        sections = normalize.extract_sections(split_body)
        self.assertIn('程序源码与公开文档发布在公开仓库', sections['结论'])
        self.assertIn('防止个人记忆、授权凭证和宿主本机配置随公开代码外泄', sections['依据'])
        self.assertIn('GitHub 同步前通过 gh 校验仓库私有可见性与首次记录的仓库 ID', sections['依据'])
        self.assertIn('适用条件：源码公开发布与个人数据私有同步并行阶段', sections['适用边界'])
        self.assertIn('复核触发：公开仓库跟踪清单、同步策略或远端托管平台变化时复核', sections['适用边界'])
        # Already structured 3+1 body is untouched.
        unchanged, did_split = normalize.split_legacy_body(CANONICAL_BODY)
        self.assertFalse(did_split)
        self.assertEqual(unchanged, CANONICAL_BODY)
        # Unstructured prose without labels is untouched.
        plain = '这是一段普通说明，只提过一次结论：暂时观察。'
        self.assertEqual(normalize.split_legacy_body(plain), (plain, False))

    def test_unfinished_sections_and_protected_markdown(self):
        self.assertEqual(normalize.missing_sections(layout.CARD_BODY_TEMPLATE), ['结论', '依据', '适用边界'])
        body = '## 结论\n使用本地索引。\n## 依据\n- 待补充\n## 适用边界\n- 项目内'
        self.assertEqual(normalize.missing_sections(body), ['依据'])
        for original in ('```\n结论：示例。依据：示例。\n```',
                         '## 依据\n结论：示例。依据：示例。',
                         '以下为示例。结论：示例。依据：演示。',
                         '尚无决定。依据：初步调查。适用条件：限定阶段。',
                         '结论：有效结论。依据：'):
            self.assertEqual(normalize.split_legacy_body(original), (original, False))
        self.assertEqual(normalize.extract_summary(layout.CARD_BODY_TEMPLATE), '')
        reversed_body = '## 依据\n复查。\n## 结论\n保持。\n## 适用边界\n本项目。'
        self.assertEqual(normalize.format_warnings(dict(
            title='策略：保持', subject='cache/strategy', body=reversed_body)), ['section_order'])

    def test_smart_summary_prefers_conclusion_and_falls_back_for_legacy(self):
        md_body = (
            '## 结论\n'
            '- **核心策略**：通过 `project_scope` 与 `depends_on` 保障检索隔离。\n'
            '- 保留 [原件约定](https://example.invalid/doc) 并限制 *单次预算*。\n\n'
            '## 依据\n'
            '- 实测 226 项零跳过。\n\n'
            '## 适用边界\n'
            '- 适用条件：全版本生效。'
        )
        summary = normalize.extract_summary(md_body, 180)
        self.assertLessEqual(len(summary.encode('utf-8')), 180)
        self.assertIn('核心策略：通过 project_scope 与 depends_on 保障检索隔离。', summary)
        self.assertNotIn('**', summary)
        self.assertNotIn('`', summary)
        self.assertNotIn('https://example.invalid/doc', summary)
        self.assertNotIn('实测 226 项', summary)

        # Sentence-boundary clipping when ## 结论 exceeds 180 UTF-8 bytes.
        long_conclusion = (
            '## 结论\n'
            '第一句完整核心结论明确说明了存储架构选型与只读代理边界。'
            '第二句继续补充非常冗长的实现细节和额外背景信息，使得整段结论远超过一百八十字节的摘要预算上限，必须按句边界优雅截断。\n\n'
            '## 适用边界\n'
            '- 适用条件：长期有效。'
        )
        clipped = normalize.extract_summary(long_conclusion, 180)
        self.assertLessEqual(len(clipped.encode('utf-8')), 180)
        self.assertTrue(clipped.endswith('。'))
        self.assertIn('第一句完整核心结论', clipped)
        self.assertNotIn('必须按句边界优雅截断', clipped)

        # Legacy card without ## 结论 falls back identically to raw prefix clip.
        legacy_raw = '旧卡片第一段正文，没有结论标题，应当与原有 clip(body, 180) 行为完全一致。' * 4
        self.assertEqual(normalize.extract_summary(legacy_raw, 180), api.clip(legacy_raw, 180))


class NormalizeWorkflowTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.owner = self.root / 'owner'
        subprocess.run(['ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-f', str(self.owner)], check=True)
        self.enterContext(patch.dict(os.environ, WHYWEFT_OWNER_KEY=str(self.owner)))
        self.home = self.root / 'vault'
        layout.initialize(self.home, self.owner, 'dev_a')

    def _run_cli(self, *args: str):
        parsed = cli_main.cli().parse_args(['--home', str(self.home), *args])
        return cli_main.run(self.home, parsed)

    def _git_commit_count(self) -> int:
        out = subprocess.check_output(
            ['git', '-C', str(self.home / 'Brain'), 'rev-list', '--count', 'main'],
            text=True,
        ).strip()
        return int(out)

    def test_init_writes_unified_card_template_and_preserves_legacy_templates(self):
        tpl_dir = self.home / 'Brain/99_系统/文件模板'
        card_tpl = tpl_dir / '卡片模板.md'
        self.assertTrue(card_tpl.is_file())
        content = card_tpl.read_text(encoding='utf-8')
        for heading in ('## 结论', '## 依据', '## 适用边界', '## 关联与演进'):
            self.assertIn(heading, content)
        self.assertTrue((tpl_dir / '决定.md').is_file())
        self.assertTrue((tpl_dir / '技术.md').is_file())

    def test_draft_validation_and_template_rejection_before_writes(self):
        path = self.root / 'draft.json'
        draft = self._run_cli('create', 'draft', '--template')['draft']
        path.write_text(json.dumps(draft))
        result = self._run_cli('normalize-cards', '--check-draft', str(path))
        self.assertFalse(result['valid'])
        self.assertEqual(result['missing_sections'], ['结论', '依据', '适用边界'])
        head = vcs.head(self.home)
        for body in (draft['body'], '## 结论\n\n## 依据\n正文', '## 结论\n- 待补充'):
            with self.subTest(body=body):
                with self.assertRaisesRegex(ValueError, 'unfinished'):
                    store.owner_change(self.home, 'create', 'unfinished', dict(draft, body=body))
                payload = dict(task='fix', stage='decision', title='对象：未完成', body=body)
                with self.assertRaisesRegex(ValueError, 'unfinished'):
                    store.submit(self.home, 'codex', 'alpha', payload)
        self.assertEqual(vcs.head(self.home), head)
        self.assertFalse(list(store.queue(self.home).glob('*.json')))
        draft.update(title='记录策略：保留依据', subject='policy/evidence', body=CANONICAL_BODY)
        path.write_text(json.dumps(draft))
        self.assertTrue(self._run_cli('normalize-cards', '--check-draft', str(path))['valid'])
        with self.assertRaises(ValueError):
            self._run_cli('normalize-cards', '--check-draft', str(path), '--scope', 'other')
        with self.assertRaises(ValueError):
            self._run_cli('normalize-cards', '--check-draft', str(path), '--apply', head)
        with self.assertRaises(ValueError):
            self._run_cli('normalize-cards', '--check-draft', str(self.home / 'Brain/README.md'))

    def test_legacy_proposals_are_idempotent_and_unstructured_text_is_preserved(self):
        original = '核心结论：缓存按需重建。依据：索引源于原件。适用条件：主仓。'
        store.owner_change(self.home, 'create', 'legacy', dict(
            scope='alpha', category='03', subject='cache-policy', title='索引', body=original))
        path = self.root / 'review.json'
        head = normalize.export_plan(self.home, path)['base_head']
        item = json.loads(path.read_text())['items'][0]
        self.assertEqual(item['proposed']['title'], '索引：缓存按需重建')
        self.assertEqual(item['missing_sections'], [])
        self.assertEqual(item['current']['body'], original)
        draft = self._run_cli('edit', 'legacy', '--template')['draft']
        self.assertEqual(draft['title'], item['proposed']['title'])
        self.assertEqual(draft['body'], item['proposed']['body'])
        normalize.apply_plan(self.home, path, apply=head)
        self.assertEqual(normalize.export_plan(self.home, path)['summary']['needs_normalization'], 0)
        legacy = '一段尚无明确依据或结论的记录。'
        raw = store.owner_change(self.home, 'create', 'raw', dict(
            scope='alpha', category='03', subject='cache/note', title='草稿', body=legacy))
        self.assertIn('missing_sections', raw['warnings'])
        normalize.export_plan(self.home, path)
        item = json.loads(path.read_text())['items'][0]
        self.assertEqual(item['proposed']['body'], legacy)
        self.assertEqual(item['missing_sections'], ['结论', '依据', '适用边界'])

    def test_submit_soft_validation_prefix_stripping_idempotency_and_review_warnings(self):
        # Prefix-only title rejected.
        with self.assertRaises(ValueError):
            store.submit(self.home, 'codex', 'alpha', dict(
                task='t_empty', stage='decision', title='【alpha·决策】   ', body='有效依据内容',
            ))

        # Prefixed + non-canonical subject + missing colon + missing sections: queued with warnings, prefix stripped.
        payload = dict(
            task='t_soft', stage='delivery', event_key='ev_soft_1',
            title='【alpha·记录】发版进度更新',
            subject='alpha/release-notes',
            body='完成了阶段测试与文档同步，等待核验。',
        )
        res = store.submit(self.home, 'codex', 'alpha', payload)
        self.assertTrue(res['queued'])
        self.assertEqual(
            res['warnings'],
            ['stripped_display_prefix', 'non_canonical_subject', 'missing_colon_title', 'missing_sections'],
        )
        pid = res['id']
        queued_doc = json.loads((store.queue(self.home) / f'{pid}.json').read_text(encoding='utf-8'))
        self.assertEqual(queued_doc['title'], '发版进度更新')
        self.assertEqual(res['missing_sections'], ['结论', '依据', '适用边界'])

        # Retrying same payload preserves exact duplicate contract without crashing or altering event_key.
        dup = store.submit(self.home, 'codex', 'alpha', payload)
        self.assertEqual(dup, {'id': pid, 'duplicate': True})

        # Review and review-queue surface format_warnings for non-canonical proposals.
        cards, _, decisions, events, pending, held = store.snapshot(self.home)
        review_rows = store.review_items(cards, decisions, events, pending, held)
        expanded = store.review_items(cards, decisions, events, pending, held, show=True)[0]
        self.assertEqual(expanded['suggested_edit'], {'subject': 'release/notes'})
        self.assertEqual(expanded['missing_sections'], res['missing_sections'])
        self.assertEqual(expanded['body'], payload['body'])
        row_by_id = {r['id']: r for r in review_rows}
        self.assertEqual(
            row_by_id[pid]['format_warnings'],
            ['non_canonical_subject', 'missing_colon_title', 'missing_sections'],
        )
        queue_rows = receipts.pending_rows(pending)
        self.assertEqual(
            queue_rows[0]['format_warnings'],
            ['non_canonical_subject', 'missing_colon_title', 'missing_sections'],
        )

        # Clean canonical submission produces zero warnings (no warnings key).
        clean = store.submit(self.home, 'codex', 'alpha', dict(
            task='t_clean', stage='decision',
            subject='storage/separation',
            title='存储架构：源码仓与记忆库物理分离',
            body=CANONICAL_BODY,
        ))
        self.assertTrue(clean['queued'])
        self.assertNotIn('warnings', clean)
        _, _, _, _, pending2, held2 = store.snapshot(self.home)
        clean_review = {r['id']: r for r in store.review_items(cards, decisions, events, pending2, held2)}[clean['id']]
        self.assertNotIn('format_warnings', clean_review)

        # Ordinary bracket title without middle dot `·` is not falsely stripped.
        bracket_res = store.submit(self.home, 'codex', 'alpha', dict(
            task='t_bracket', stage='decision',
            subject='policy/brackets',
            title='【安全】密钥约束：严禁入库',
            body=CANONICAL_BODY,
        ))
        self.assertTrue(bracket_res['queued'])
        self.assertNotIn('warnings', bracket_res)
        saved = json.loads((store.queue(self.home) / f"{bracket_res['id']}.json").read_text(encoding='utf-8'))
        self.assertEqual(saved['title'], '【安全】密钥约束：严禁入库')

    def test_api_search_uses_smart_summary_for_structured_and_legacy_cards(self):
        store.owner_change(self.home, 'create', 'c_struct', dict(
            scope='alpha', category='03', subject='arch/split',
            title='架构选型：原件与索引分离',
            body=CANONICAL_BODY,
        ))
        store.owner_change(self.home, 'create', 'c_legacy', dict(
            scope='alpha', category='21', subject='legacy/note',
            title='旧版说明',
            body='旧卡片正文不含二级结论段落，直接从首部截断。',
        ))
        res = api.call(self.home, 'codex', 'alpha', 'search', {})
        by_id = {r['id']: r for r in res['approved']}
        self.assertEqual(
            by_id['c_struct']['summary'],
            '公开源码与个人记忆库物理分离，仅白名单文件可进入公开仓库。',
        )
        self.assertEqual(
            by_id['c_legacy']['summary'],
            '旧卡片正文不含二级结论段落，直接从首部截断。',
        )

    def test_create_and_edit_template_cli_helpers(self):
        # create --template to stdout.
        out = self._run_cli('create', 'c_new', '--template')
        self.assertEqual(out['mode'], 'create')
        self.assertIn('## 结论', out['draft']['body'])
        self.assertIn('## 适用边界', out['draft']['body'])

        # create --template to external file, and reject vault-internal target.
        ext = self.root / 'create_draft.json'
        written = self._run_cli('create', 'c_new', '--template', str(ext))
        self.assertEqual(Path(written['template']), ext)
        self.assertTrue(ext.is_file())
        with self.assertRaises(ValueError):
            self._run_cli('create', 'c_new', '--template', str(self.home / 'Brain/bad.json'))

        # edit --template to external .md round-trips via `ww edit --file`.
        store.owner_change(self.home, 'create', 'c_old', dict(
            scope='alpha', category='03', subject='arch/old',
            title='旧架构：单行描述',
            body='核心结论：保持简洁。背景与理由：便于维护。适用条件：V1。复核条件：重构时。',
        ))
        md_draft = self.root / 'c_old_edit.md'
        edit_out = self._run_cli('edit', 'c_old', '--template', str(md_draft))
        self.assertEqual(edit_out['mode'], 'edit')
        raw_md = md_draft.read_text(encoding='utf-8')
        self.assertIn('## 结论', raw_md)
        self.assertIn('## 适用边界', raw_md)
        applied = self._run_cli('edit', 'c_old', '--file', str(md_draft))
        self.assertEqual(applied['ids'], ['c_old'])
        self.assertEqual(store.records(self.home)[0]['c_old']['revision'], 2)

    def test_export_plan_is_read_only_and_rejects_vault_or_symlink_targets(self):
        store.owner_change(self.home, 'create', 'c_leg', dict(
            scope='alpha', category='40', subject='alpha/old-card',
            title='【alpha·记录】单行旧卡',
            body='核心结论：结论甲。背景与理由：依据一；依据二。适用条件：条件甲。复核条件：触发甲。',
        ))
        store.owner_change(self.home, 'create', 'c_ok', dict(
            scope='global', category='05', subject='style/stdlib',
            title='依赖约束：坚持纯标准库',
            body=CANONICAL_BODY,
        ))
        head_before = vcs.head(self.home)
        commits_before = self._git_commit_count()
        before_files = sorted(str(p.relative_to(self.home)) for p in self.home.rglob('*'))

        # Reject writing inside Brain/, Private/, Workspace/, or via symlink.
        for bad in (
            self.home / 'Brain/plan.json',
            self.home / 'Private/plan.json',
            self.home / 'Workspace/plan.json',
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    normalize.export_plan(self.home, bad)

        outside_target = self.root / 'real_plan.json'
        outside_link = self.root / 'link_plan.json'
        outside_link.symlink_to(outside_target)
        with self.assertRaises(ValueError):
            normalize.export_plan(self.home, outside_link)

        dir_link = self.root / 'link_to_brain'
        dir_link.symlink_to(self.home / 'Brain')
        with self.assertRaises(ValueError):
            normalize.export_plan(self.home, dir_link / 'plan.json')

        # Valid external export with --scope filter.
        plan_path = self.root / 'norm-plan.json'
        rep = self._run_cli('normalize-cards', '--export-plan', str(plan_path), '--scope', 'alpha')
        self.assertEqual(rep['base_head'], head_before)
        self.assertEqual(rep['summary']['scanned'], 1)
        self.assertEqual(rep['summary']['needs_normalization'], 1)

        # Vault strictly untouched (zero writes, zero commits).
        self.assertEqual(vcs.head(self.home), head_before)
        self.assertEqual(self._git_commit_count(), commits_before)
        after_files = sorted(str(p.relative_to(self.home)) for p in self.home.rglob('*'))
        self.assertEqual(after_files, before_files)

        plan = json.loads(plan_path.read_text(encoding='utf-8'))
        self.assertEqual(plan['base_head'], head_before)
        self.assertEqual(len(plan['items']), 1)
        item = plan['items'][0]
        self.assertEqual(item['id'], 'c_leg')
        self.assertEqual(item['base_revision'], 1)
        self.assertIn('redundant_display_prefix', item['issues'])
        self.assertIn('single_line_legacy_body', item['issues'])
        self.assertEqual(item['proposed']['title'], '单行旧卡：结论甲')
        self.assertEqual(item['proposed']['subject'], 'old/card')
        self.assertIn('## 结论\n结论甲。', item['proposed']['body'])
        self.assertIn('## 适用边界', item['proposed']['body'])

    def test_plan_preview_read_only_and_validation_guards(self):
        store.owner_change(self.home, 'create', 'c_one', dict(
            scope='alpha', category='40', subject='alpha/one',
            title='【alpha·记录】卡片一', body='旧内容一',
        ))
        store.owner_change(self.home, 'create', 'c_two', dict(
            scope='alpha', category='03', subject='arch/existing',
            title='既有主题：保留原样', body=CANONICAL_BODY,
        ))
        head = vcs.head(self.home)
        commits_before = self._git_commit_count()

        # 1. Valid preview is strictly read-only.
        good_plan = self.root / 'good.json'
        good_plan.write_text(json.dumps({
            'base_head': head,
            'items': [{
                'id': 'c_one', 'base_revision': 1, 'scope': 'alpha',
                'proposed': {
                    'category': '03',
                    'subject': 'arch/new-one',
                    'title': '卡片一：转为正式决策',
                    'body': CANONICAL_BODY,
                },
            }],
        }, ensure_ascii=False), encoding='utf-8')
        preview = self._run_cli('normalize-cards', '--plan', str(good_plan))
        self.assertFalse(preview['applied'])
        self.assertEqual(preview['total_writes'], 1)
        self.assertEqual(len(preview['changes']), 1)
        self.assertTrue(preview['changes'][0]['path_changed'])
        self.assertEqual(vcs.head(self.home), head)
        self.assertEqual(self._git_commit_count(), commits_before)

        # 2. Secret content in proposed body/title is rejected.
        secret_plan = self.root / 'secret.json'
        secret_plan.write_text(json.dumps({
            'base_head': head,
            'items': [{
                'id': 'c_one', 'base_revision': 1,
                'proposed': {'body': 'api_key=sk-1234567890abcdef'},
            }],
        }, ensure_ascii=False), encoding='utf-8')
        with self.assertRaises(ValueError):
            normalize.apply_plan(self.home, secret_plan)

        # 3. Same-scope subject collision is rejected.
        dup_plan = self.root / 'dup_subject.json'
        dup_plan.write_text(json.dumps({
            'base_head': head,
            'items': [{
                'id': 'c_one', 'base_revision': 1,
                'proposed': {
                    'subject': 'arch/existing',
                    'title': '卡片一：冲突测试',
                    'body': CANONICAL_BODY,
                },
            }],
        }, ensure_ascii=False), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'Duplicate subject'):
            normalize.apply_plan(self.home, dup_plan)

        # 4. Stale base_revision is rejected.
        stale_rev_plan = self.root / 'stale_rev.json'
        stale_rev_plan.write_text(json.dumps({
            'base_head': head,
            'items': [{
                'id': 'c_one', 'base_revision': 99,
                'proposed': {'title': '卡片一：新标题'},
            }],
        }, ensure_ascii=False), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'Stale base_revision'):
            normalize.apply_plan(self.home, stale_rev_plan)

        # 5. Stale base_head is rejected.
        stale_head_plan = self.root / 'stale_head.json'
        stale_head_plan.write_text(json.dumps({
            'base_head': '0' * 40,
            'items': [{
                'id': 'c_one', 'base_revision': 1,
                'proposed': {'title': '卡片一：新标题'},
            }],
        }, ensure_ascii=False), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'base_head'):
            normalize.apply_plan(self.home, stale_head_plan)

        # 6. Proposed title still containing 【scope·group】 prefix is rejected.
        prefix_plan = self.root / 'prefix.json'
        prefix_plan.write_text(json.dumps({
            'base_head': head,
            'items': [{
                'id': 'c_one', 'base_revision': 1,
                'proposed': {'title': '【alpha·记录】卡片一：仍带前缀'},
            }],
        }, ensure_ascii=False), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'display prefix'):
            normalize.apply_plan(self.home, prefix_plan)

    def test_apply_rejects_short_or_stale_head_and_dirty_tree_then_commits_atomically(self):
        store.owner_change(self.home, 'create', 'c_a', dict(
            scope='alpha', category='40', subject='alpha/a',
            title='卡片甲', body='旧正文甲',
        ))
        store.owner_change(self.home, 'create', 'c_b', dict(
            scope='global', category='22', subject='global/b',
            title='卡片乙', body='旧正文乙',
        ))
        head = vcs.head(self.home)
        commits_before = self._git_commit_count()
        plan_path = self.root / 'apply.json'
        plan_path.write_text(json.dumps({
            'base_head': head,
            'items': [
                {
                    'id': 'c_a', 'base_revision': 1, 'scope': 'alpha',
                    'proposed': {
                        'category': '03',
                        'subject': 'arch/card-a',
                        'title': '卡片甲：迁移到决策组',
                        'body': CANONICAL_BODY,
                    },
                },
                {
                    'id': 'c_b', 'base_revision': 1, 'scope': 'global',
                    'proposed': {
                        'category': '05',
                        'subject': 'policy/card-b',
                        'title': '卡片乙：统一方法规范',
                        'body': CANONICAL_BODY,
                    },
                },
            ],
        }, ensure_ascii=False), encoding='utf-8')

        # Reject short HEAD and wrong 40-hex HEAD.
        with self.assertRaises(ValueError):
            normalize.apply_plan(self.home, plan_path, apply=head[:12])
        with self.assertRaises(ValueError):
            normalize.apply_plan(self.home, plan_path, apply='f' * 40)

        # Reject dirty working tree in Brain/.
        stray = self.home / 'Brain/untracked_dirty.txt'
        stray.write_text('dirty', encoding='utf-8')
        try:
            with self.assertRaisesRegex(ValueError, 'Uncommitted Brain changes'):
                normalize.apply_plan(self.home, plan_path, apply=head)
        finally:
            stray.unlink()

        # Apply with exact REVIEWED_HEAD -> single atomic owner-signed commit.
        res = self._run_cli('normalize-cards', '--plan', str(plan_path), '--apply', head)
        self.assertTrue(res['applied'])
        self.assertEqual(set(res['ids']), {'c_a', 'c_b'})
        self.assertEqual(self._git_commit_count(), commits_before + 1)

        # Category change moved c_a from projects/alpha/05_记录 to projects/alpha/01_决策 and pruned old empty dir.
        cards, paths, _ = store.records(self.home)
        self.assertEqual(cards['c_a']['revision'], 2)
        self.assertEqual(cards['c_a']['supersedes'], 'c_a@1')
        self.assertEqual(cards['c_b']['revision'], 2)
        brain = self.home / 'Brain'
        self.assertEqual(paths['c_a'].relative_to(brain).parts[:3], ('projects', 'alpha', '01_决策'))
        self.assertFalse((brain / 'projects/alpha/05_记录').exists())

        # Audit record recorded under 99_系统/审核记录 with action='normalize'.
        audit_logs = list((brain / store.REVIEWS).glob('*.md'))
        self.assertTrue(any('"action":"normalize"' in p.read_text(encoding='utf-8') for p in audit_logs))

        # Re-applying old plan after main advanced is rejected.
        with self.assertRaises(ValueError):
            normalize.apply_plan(self.home, plan_path, apply=head)

    def test_dependency_cascade_preview_atomic_sync_and_read_evidence_validity(self):
        # 3-level chain: c_base <- c_mid <- c_leaf (all active).
        store.owner_change(self.home, 'create', 'c_base', dict(
            scope='global', category='05', subject='global/base-rule',
            title='基础规范', body='旧基础规范正文',
        ))
        store.owner_change(self.home, 'create', 'c_mid', dict(
            scope='alpha', category='03', subject='arch/mid-decision',
            title='中层决策：依赖基础规范', body=CANONICAL_BODY,
            depends_on=['c_base@1'],
        ))
        store.owner_change(self.home, 'create', 'c_leaf', dict(
            scope='alpha', category='21', subject='impl/leaf-check',
            title='叶节点验证：依赖中层决策', body=CANONICAL_BODY,
            depends_on=['c_mid@1'],
        ))
        head = vcs.head(self.home)
        commits_before = self._git_commit_count()

        plan_path = self.root / 'cascade.json'
        plan_path.write_text(json.dumps({
            'base_head': head,
            'items': [{
                'id': 'c_base', 'base_revision': 1, 'scope': 'global',
                'proposed': {
                    'subject': 'policy/base-rule',
                    'title': '基础规范：统一标准骨架',
                    'body': CANONICAL_BODY,
                },
            }],
        }, ensure_ascii=False), encoding='utf-8')

        # Preview without --cascade-deps reports affected dependent without cascading it.
        preview_no_cascade = normalize.apply_plan(self.home, plan_path, cascade_deps=False)
        self.assertEqual([d['id'] for d in preview_no_cascade['affected_dependents']], ['c_mid'])
        self.assertFalse(preview_no_cascade['affected_dependents'][0]['cascaded'])
        self.assertEqual(preview_no_cascade['cascaded'], [])

        # Preview with --cascade-deps detects transitive cascade c_mid -> c_leaf.
        preview_cascade = normalize.apply_plan(self.home, plan_path, cascade_deps=True)
        self.assertEqual([d['id'] for d in preview_cascade['affected_dependents']], ['c_leaf', 'c_mid'])
        self.assertTrue(all(d['cascaded'] for d in preview_cascade['affected_dependents']))
        self.assertEqual(preview_cascade['total_writes'], 3)

        # Apply with --cascade-deps in a SINGLE signed commit.
        applied = self._run_cli(
            'normalize-cards', '--plan', str(plan_path), '--apply', head, '--cascade-deps',
        )
        self.assertTrue(applied['applied'])
        self.assertEqual(set(applied['ids']), {'c_base', 'c_mid', 'c_leaf'})
        self.assertEqual(self._git_commit_count(), commits_before + 1)

        cards = store.records(self.home)[0]
        self.assertEqual(cards['c_base']['revision'], 2)
        self.assertEqual(cards['c_mid']['revision'], 2)
        self.assertEqual(cards['c_mid']['depends_on'], ['c_base@2'])
        self.assertEqual(cards['c_leaf']['revision'], 2)
        self.assertEqual(cards['c_leaf']['depends_on'], ['c_mid@2'])

        # Downstream cards remain 100% valid in search and read(evidence=True)!
        searched = api.call(self.home, 'codex', 'alpha', 'search', {'text': '叶节点验证'})
        self.assertIn('c_leaf', [r['id'] for r in searched['approved']])
        leaf_doc = api.call(self.home, 'codex', 'alpha', 'read', {'id': 'c_leaf', 'revision': 2, 'evidence': True})
        self.assertEqual(leaf_doc['status'], '已审核')
        self.assertEqual(leaf_doc['revision'], 2)
        self.assertEqual(leaf_doc['evidence'], {
            'status': 'complete',
            'covered': 2,
            'required': 2,
            'references': [
                {'id': 'c_base', 'revision': 2, 'scope': 'global'},
                {'id': 'c_mid', 'revision': 2, 'scope': 'alpha'},
            ],
        })

        mid_doc = api.call(self.home, 'codex', 'alpha', 'read', {'id': 'c_mid', 'revision': 2, 'evidence': True})
        self.assertEqual(mid_doc['evidence'], {
            'status': 'complete',
            'covered': 1,
            'required': 1,
            'references': [{'id': 'c_base', 'revision': 2, 'scope': 'global'}],
        })

    def test_apply_rollback_leaves_vault_clean_on_commit_failure(self):
        store.owner_change(self.home, 'create', 'c_rb', dict(
            scope='alpha', category='40', subject='alpha/rb',
            title='回滚验证', body='原始内容',
        ))
        head = vcs.head(self.home)
        old_path = store.records(self.home)[1]['c_rb']
        old_text = old_path.read_text(encoding='utf-8')
        plan_path = self.root / 'rb.json'
        plan_path.write_text(json.dumps({
            'base_head': head,
            'items': [{
                'id': 'c_rb', 'base_revision': 1, 'scope': 'alpha',
                'proposed': {
                    'category': '03',
                    'subject': 'arch/rb-test',
                    'title': '回滚验证：异常时完全恢复',
                    'body': CANONICAL_BODY,
                },
            }],
        }, ensure_ascii=False), encoding='utf-8')

        with patch.object(vcs, 'commit', side_effect=RuntimeError('simulated signing failure')):
            with self.assertRaises(RuntimeError):
                normalize.apply_plan(self.home, plan_path, apply=head)

        # Vault is cleanly rolled back: original card restored, new dir pruned, vcs.verify passes.
        self.assertEqual(vcs.head(self.home), head)
        self.assertTrue(old_path.is_file())
        self.assertEqual(old_path.read_text(encoding='utf-8'), old_text)
        self.assertFalse((self.home / 'Brain/projects/alpha/01_决策').exists())
        vcs.verify(self.home)

    def test_cli_flag_validation_and_noop_plan(self):
        with self.assertRaises(ValueError):
            self._run_cli('normalize-cards')
        with self.assertRaises(ValueError):
            self._run_cli('normalize-cards', '--export-plan', str(self.root / 'a.json'), '--plan', str(self.root / 'b.json'))
        with self.assertRaises(ValueError):
            self._run_cli('normalize-cards', '--export-plan', str(self.root / 'a.json'), '--cascade-deps')
        with self.assertRaises(ValueError):
            self._run_cli('normalize-cards', '--plan', str(self.root / 'b.json'), '--scope', 'alpha')

        # No-op plan (proposed == current) makes zero commits even with --apply.
        store.owner_change(self.home, 'create', 'c_same', dict(
            scope='global', category='05', subject='style/same',
            title='无变更：保持原样', body=CANONICAL_BODY,
        ))
        head = vcs.head(self.home)
        commits_before = self._git_commit_count()
        noop_plan = self.root / 'noop.json'
        noop_plan.write_text(json.dumps({
            'base_head': head,
            'items': [{
                'id': 'c_same', 'base_revision': 1,
                'proposed': {'title': '无变更：保持原样'},
            }],
        }, ensure_ascii=False), encoding='utf-8')
        res = self._run_cli('normalize-cards', '--plan', str(noop_plan), '--apply', head)
        self.assertFalse(res['applied'])
        self.assertEqual(res['unchanged'], ['c_same'])
        self.assertEqual(res['total_writes'], 0)
        self.assertEqual(self._git_commit_count(), commits_before)

    def test_plan_rejects_identity_inactive_and_vault_or_symlink_plan_paths(self):
        store.owner_change(self.home, 'profile', 'intro', '个人简介')
        store.owner_change(self.home, 'create', 'c_act', dict(
            scope='alpha', category='03', subject='arch/act',
            title='活跃卡片', body='内容',
        ))
        store.owner_change(self.home, 'create', 'c_rev', dict(
            scope='alpha', category='03', subject='arch/rev',
            title='已撤回卡片', body='内容',
        ))
        store.owner_change(self.home, 'withdraw', 'c_rev')
        head = vcs.head(self.home)

        # Reject plan file inside vault or via symlink.
        in_vault = self.home / 'Workspace/in_vault_plan.json'
        in_vault.write_text(json.dumps({'base_head': head, 'items': []}), encoding='utf-8')
        try:
            with self.assertRaises(ValueError):
                normalize.apply_plan(self.home, in_vault)
        finally:
            in_vault.unlink()

        real_plan = self.root / 'real.json'
        real_plan.write_text(json.dumps({'base_head': head, 'items': []}), encoding='utf-8')
        sym_plan = self.root / 'sym.json'
        sym_plan.symlink_to(real_plan)
        with self.assertRaises(ValueError):
            normalize.apply_plan(self.home, sym_plan)

        # Reject normalizing identity card, promoting to category 01, or normalizing revoked card.
        for bad_item in (
            {'id': 'intro', 'base_revision': 1, 'proposed': {'title': '改画像：禁止'}},
            {'id': 'c_act', 'base_revision': 1, 'proposed': {'category': '01'}},
            {'id': 'c_rev', 'base_revision': 2, 'proposed': {'title': '撤回卡：禁止'}},
        ):
            p = self.root / f"bad_{bad_item['id']}.json"
            p.write_text(json.dumps({'base_head': head, 'items': [bad_item]}, ensure_ascii=False), encoding='utf-8')
            with self.subTest(bad_item=bad_item):
                with self.assertRaises(ValueError):
                    normalize.apply_plan(self.home, p)

    def test_both_upstream_and_downstream_in_same_plan_with_and_without_cascade(self):
        store.owner_change(self.home, 'create', 'c_up', dict(
            scope='alpha', category='03', subject='alpha/up',
            title='上游旧卡', body='旧上游',
        ))
        store.owner_change(self.home, 'create', 'c_down', dict(
            scope='alpha', category='21', subject='alpha/down',
            title='下游旧卡', body='旧下游', depends_on=['c_up@1'],
        ))
        head = vcs.head(self.home)
        commits_before = self._git_commit_count()
        plan_path = self.root / 'both.json'
        plan_path.write_text(json.dumps({
            'base_head': head,
            'items': [
                {
                    'id': 'c_up', 'base_revision': 1, 'scope': 'alpha',
                    'proposed': {
                        'subject': 'arch/up-clean',
                        'title': '上游决策：完成规范化',
                        'body': CANONICAL_BODY,
                    },
                },
                {
                    'id': 'c_down', 'base_revision': 1, 'scope': 'alpha',
                    'proposed': {
                        'subject': 'impl/down-clean',
                        'title': '下游实现：同步规范化',
                        'body': CANONICAL_BODY,
                    },
                },
            ],
        }, ensure_ascii=False), encoding='utf-8')

        # Without --cascade-deps, c_down still points to stale c_up@1 -> rejected cleanly.
        with self.assertRaisesRegex(ValueError, 'stale dependency'):
            normalize.apply_plan(self.home, plan_path, cascade_deps=False)

        # With --cascade-deps, both cards update once (rev 1 -> 2) in a single signed commit.
        res = normalize.apply_plan(self.home, plan_path, apply=head, cascade_deps=True)
        self.assertTrue(res['applied'])
        self.assertEqual(set(res['ids']), {'c_up', 'c_down'})
        self.assertEqual(self._git_commit_count(), commits_before + 1)
        cards = store.records(self.home)[0]
        self.assertEqual(cards['c_up']['revision'], 2)
        self.assertEqual(cards['c_down']['revision'], 2)
        self.assertEqual(cards['c_down']['depends_on'], ['c_up@2'])

    def test_suggest_subject_and_export_plan_filters_clean_identity_and_inactive(self):
        self.assertEqual(normalize.suggest_subject({'scope': 'whyweft', 'subject': 'whyweft/mcp-contract'}), 'mcp/contract')
        self.assertEqual(normalize.suggest_subject({'scope': 'whyweft', 'subject': 'Arch/Broker_V2'}), 'arch/broker-v2')
        self.assertEqual(normalize.suggest_subject({'scope': 'whyweft', 'subject': '中文原主题'}), '中文原主题')

        store.owner_change(self.home, 'profile', 'bio', '个人背景')
        store.owner_change(self.home, 'create', 'c_clean', dict(
            scope='global', category='05', subject='style/clean',
            title='规范卡片：无需调整', body=CANONICAL_BODY,
        ))
        store.owner_change(self.home, 'create', 'c_arch', dict(
            scope='global', category='90', subject='旧归档',
            title='历史归档', body='无结构旧归档',
        ))
        store.owner_change(self.home, 'create', 'c_dirty', dict(
            scope='global', category='22', subject='旧方法',
            title='缺少冒号的方法卡', body='缺少结论与边界段落',
        ))
        out_path = self.root / 'filtered.json'
        rep = normalize.export_plan(self.home, out_path)
        # Only active non-01 cards are scanned (c_clean + c_dirty = 2); only c_dirty needs normalization.
        self.assertEqual(rep['summary']['scanned'], 2)
        self.assertEqual(rep['summary']['needs_normalization'], 1)
        self.assertEqual(rep['summary']['issue_counts'], {
            'missing_colon_title': 1,
            'missing_sections': 1,
            'non_canonical_subject': 1,
        })
        plan = json.loads(out_path.read_text(encoding='utf-8'))
        self.assertEqual([i['id'] for i in plan['items']], ['c_dirty'])

    def test_bridge_submit_soft_validation_preserves_schema_and_expected_scope(self):
        schema = bridge._schema('submit')
        self.assertEqual(schema['inputSchema']['required'], ['task', 'stage', 'title', 'body'])
        self.assertIn('domain/topic', schema['description'])

        cred = self.root / 'writer.key'
        project_dir = self.root / 'proj_alpha'
        project_dir.mkdir(mode=0o700)
        bridge._project(self.home, type('A', (), {'action': 'add', 'scope': 'alpha', 'directory': str(project_dir)})())
        granted = bridge._grant(self.home, type('A', (), {
            'tool': 'codex', 'scope': 'alpha', 'profile': [], 'write': True, 'hours': 24,
            'credential': cred, 'socket': None, 'global_access': True, 'scopes': [],
        })())
        token = json.loads(cred.read_text(encoding='utf-8'))['token']
        req = {
            'id': granted['id'],
            'token': token,
            'action': 'submit',
            'cwd': str(project_dir),
            'data': {
                'task': 't_mcp',
                'stage': 'delivery',
                'expected_scope': 'alpha',
                'title': '【alpha·记录】桥接规范：软校验测试',
                'subject': 'bridge/soft-check',
                'body': CANONICAL_BODY,
            },
        }
        res = bridge._dispatch(self.home, req)
        self.assertTrue(res['queued'])
        self.assertEqual(res['warnings'], ['stripped_display_prefix'])
        saved = json.loads((store.queue(self.home) / f"{res['id']}.json").read_text(encoding='utf-8'))
        self.assertEqual(saved['title'], '桥接规范：软校验测试')
        self.assertNotIn('expected_scope', saved)

    def test_submit_rejects_secret_inside_display_prefix_and_cascade_excludes_unchanged(self):
        # Secrets or local paths hidden inside a strippable 【...·...】 prefix must still be blocked by safe().
        for bad_title in (
            '【sk-1234567890abcdef·决策】对象：正常结论',
            '【/Users/alice·记录】对象：正常结论',
        ):
            with self.subTest(bad_title=bad_title):
                with self.assertRaisesRegex(ValueError, 'Possible secret'):
                    store.submit(self.home, 'codex', 'alpha', dict(
                        task='t_sec', stage='decision',
                        subject='sec/prefix-bypass',
                        title=bad_title,
                        body=CANONICAL_BODY,
                    ))

        # A plan item with no direct edits that gets cascaded via --cascade-deps must not also appear in unchanged.
        store.owner_change(self.home, 'create', 'u_up', dict(
            scope='alpha', category='03', subject='arch/u-up',
            title='上游旧标题', body='旧上游内容',
        ))
        store.owner_change(self.home, 'create', 'u_down', dict(
            scope='alpha', category='21', subject='arch/u-down',
            title='下游规范：无直接修改', body=CANONICAL_BODY,
            depends_on=['u_up@1'],
        ))
        head = vcs.head(self.home)
        plan_path = self.root / 'cascade_unchanged.json'
        plan_path.write_text(json.dumps({
            'base_head': head,
            'items': [
                {
                    'id': 'u_up', 'base_revision': 1, 'scope': 'alpha',
                    'proposed': {'title': '上游规范：已整理', 'body': CANONICAL_BODY},
                },
                {
                    'id': 'u_down', 'base_revision': 1, 'scope': 'alpha',
                    'proposed': {'title': '下游规范：无直接修改'},
                },
            ],
        }, ensure_ascii=False), encoding='utf-8')
        prev = normalize.apply_plan(self.home, plan_path, cascade_deps=True)
        self.assertEqual([c['id'] for c in prev['cascaded']], ['u_down'])
        self.assertNotIn('u_down', prev['unchanged'])


if __name__ == '__main__':
    unittest.main()
