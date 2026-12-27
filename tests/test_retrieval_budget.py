"""Known queries and aliases. API size limits are exercised in test_end_to_end."""
from pathlib import Path
import tempfile
import unittest

from whyweft import search

TODAY = "2026-12-14"

GLOBAL_CARDS = [
    ("g_lang", "简体中文沟通与技术术语", "默认简体中文沟通，技术术语保留英文"),
    ("g_cont", "长任务的进度与续接", "长任务保留已完成步骤与恢复位置"),
    ("g_plan", "复杂方案先检验再实施", "复杂系统先定目标与验收条件再迭代"),
    ("g_roll", "变更前保留可恢复的基线", "迁移或修改前保留备份与回滚路径"),
    ("g_pub", "GitHub 展示内容的发布验收", "整备项目展示后真实浏览器复验"),
    ("g_auto", "已授权任务的自主推进", "目标明确后自行处理可逆小问题"),
]
PROJECT_CARDS = [
    ("p_hand", "保存交接的三个时机", "确认决策测试完成阶段交付时交接"),
    ("p_review", "分层复核周期、可解释排序与依赖失效传播", "短中长期分层复核"),
]


ALIASES = {"g_lang": ["语言偏好", "沟通偏好"], "g_plan": ["方案审核", "方案评审"]}


def card(key, title, body, scope):
    return dict(id=key, revision=1, pending=False, created_at=TODAY, scope=scope,
                title=title, subject=title, category="05", body=body, tier="long",
                tags=ALIASES.get(key, []))


class RetrievalBudget(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name)/"index.sqlite3"
        cards = [card(k, t, b, "global") for k, t, b in GLOBAL_CARDS]
        cards += [card(k, t, b, "whyweft") for k, t, b in PROJECT_CARDS]
        search.rebuild(self.db, cards)

    def top(self, text, scope="global", **kw):
        rows = search.query(self.db, scope, text, today=TODAY, **kw)
        return rows[0]["id"] if rows else None

    def test_global_top1_precision(self):
        cases = {"语言偏好": "g_lang", "任务续接": "g_cont", "方案审核": "g_plan",
                 "回滚": "g_roll", "GitHub 展示": "g_pub", "自主推进": "g_auto"}
        for query, expected in cases.items():
            self.assertEqual(self.top(query), expected, query)

    def test_project_top1_precision(self):
        self.assertEqual(self.top("交接时机", "whyweft"), "p_hand")
        self.assertEqual(self.top("分层复核", "whyweft"), "p_review")

    def test_global_only_excludes_project(self):
        rows = search.query(self.db, "global", "交接时机", today=TODAY)
        self.assertEqual(rows, [])

    def test_exact_subject_surfaces_local_exception_before_shared_default(self):
        shared = card("a", "复核通则", "默认每月", "global")
        local = card("z", "复核例外", "本项目每周", "whyweft")
        shared["subject"] = local["subject"] = "review/cycle"
        search.rebuild(self.db, [shared, local])
        rows = search.query(self.db, "whyweft", "review/cycle", today=TODAY)
        self.assertEqual([row["scope"] for row in rows], ["whyweft", "global"])

    def test_identity_is_not_searchable_even_in_a_stale_index(self):
        identity = card("profile", "身份", "仅限本人", "global")
        identity["category"] = "01"
        search.rebuild(self.db, [identity])
        for text in ("", "身份"):
            self.assertIsNone(self.top(text, "whyweft"))
            self.assertIsNone(self.top(text, include_demoted=True))

    def test_no_false_positive_symbol(self):
        self.assertIsNone(self.top("sp_compose", symbol="sp_compose"))

if __name__ == "__main__":
    unittest.main()
