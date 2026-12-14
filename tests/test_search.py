from pathlib import Path
import sqlite3
import tempfile
import unittest

from whyweft import search


TODAY = "2026-12-13"


def card(key, **kwargs):
    default = dict(id=key, revision=1, pending=False, created_at=TODAY,
                   scope="alpha", title="项目说明", subject="data/cache", category="03",
                   body="方法 validate_cache() 处理回滚请求", tier="medium")
    return {**default, **kwargs}


class SearchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "index.sqlite3"

    def ids(self, text="", scope="alpha", **kwargs):
        return [r["id"] for r in search.query(self.db, scope, text, today=TODAY, **kwargs)]

    def test_scoped_pending_channels_and_exact_read(self):
        search.rebuild(self.db, [card("a"), card("b", scope="beta"),
                                 card("g", scope="global"), card("p", pending=True),
                                 card("q", pending=True, scope="global")])
        for text in ("", "回滚"):
            self.assertEqual(self.ids(text), ["a", "g"])
            self.assertEqual(self.ids(text, "global"), ["g"])
            self.assertEqual(self.ids(text, pending=True), ["p"])
        self.assertIsNone(search.get(self.db, "alpha", "q", 1, today=TODAY))
        self.assertIsNone(search.get(self.db, "alpha", "b", 1, today=TODAY))
        self.assertIsNone(search.get(self.db, "alpha", "a", 2, today=TODAY))
        self.assertEqual(search.get(self.db, "alpha", "p", 1, today=TODAY)["id"], "p")

    def test_category_is_applied_before_limit(self):
        search.rebuild(self.db, [card('rare', category='21')] +
                       [card(f'common_{n}') for n in range(100)])
        self.assertEqual(self.ids('回滚', category='21'), ['rare'])
        self.assertFalse(self.ids(category='60'))

    def test_invalid_dependencies_do_not_fill_the_candidate_window(self):
        search.rebuild(self.db, [card("old", created_at="2026-12-12")] +
                       [card(f"new{i}", depends_on=["missing@1"]) for i in range(100)])
        self.assertIsNotNone(search.get(self.db, "alpha", "old", 1, today=TODAY))
        for query in ({}, {"text": "回滚"}, {"symbol": "validate_cache"}):
            with self.subTest(query=query):
                self.assertEqual(self.ids(**query), ["old"])

    def test_deadlines_pending_and_status(self):
        search.rebuild(self.db, [card("archived", status="archived"),
                                 card("removed", status="revoked"),
                                 card("old", review_due=TODAY), card("expired", valid_until=TODAY),
                                 card("new", review_due="2026-12-14"),
                                 card("p", pending=True, created_at="2026-12-06"),
                                 card("q", pending=True, created_at="2026-12-07")])
        self.assertEqual(self.ids("回滚"), ["new"])
        self.assertEqual(self.ids(pending=True), ["q"])
        self.assertIsNone(search.get(self.db, "alpha", "old", 1, today=TODAY))

    def test_dependencies_cycle_scope_revision_and_expiry(self):
        search.rebuild(self.db, [
            card("A", review_due="2026-12-14"), card("B", depends_on=["A@1"]),
            card("C", depends_on=["B@1"]), card("D", depends_on=["D@1"]),
            card("E", depends_on=["F@1"]), card("F", depends_on=["E@1"]),
            card("missing", depends_on=["G@2"]), card("other", scope="beta"),
            card("bad", depends_on=["other@1"]), card("pub", scope="global", depends_on=["A@1"]),
            card("guess", pending=True), card("confirmed", depends_on=["guess@1"])])
        self.assertEqual(self.ids(), ["A", "B", "C"])
        self.assertIsNone(search.get(self.db, "alpha", "C", 1, today="2026-12-14"))
        search.update(self.db, [card("A", revision=2)])
        self.assertEqual(self.ids(), ["A"])
        self.assertFalse(search.mark(self.db, "alpha", "C", 1, "t", today=TODAY))
        search.update(self.db, [], remove=["A"])
        self.assertEqual(self.ids("回滚"), [])

    def test_chinese_short_queries_and_symbol_boundaries(self):
        search.rebuild(self.db, [
            card("x", body="一个回滚功能用于\nvalidate_cache()"),
            card("y", title="缓存", body="Validate_Cache()", tags=["热"]),
            *(card(f"n{i}", body=f"validate_cache{i}()") for i in range(180))])
        self.assertEqual(self.ids("回滚"), ["x"])
        self.assertEqual(self.ids("回滚功能"), ["x"])
        self.assertEqual(self.ids("滚"), [])
        self.assertEqual(self.ids("热"), ["y"])
        self.assertEqual(self.ids(symbol="validate_cache"), ["x"])
        self.assertEqual(self.ids(symbol="Validate_Cache"), ["y"])
        self.assertEqual(self.ids("缓存", symbol="validate"), [])
        self.assertEqual(self.ids('"""'), [])
        with self.assertRaises(ValueError):
            self.ids("a"*513)

    def test_separated_chinese_words_and_no_partial_single_pair_guess(self):
        search.rebuild(self.db, [
            card("resume", title="长任务的进度与续接", body="使用检查点", scope="global"),
            card("plan", title="方案风险审核", body="流程分段"),
            card("other", title="任务续接", scope="private"),
            card("expired", title="任务续接", review_due=TODAY),
            card("wrong", title="任务", body="不相关")])
        self.assertEqual(self.ids("任务续接"), ["resume"])
        self.assertEqual(self.ids("方案审核"), ["plan"])
        self.assertEqual(self.ids("任务缴费"), [])
        self.assertEqual(self.ids(symbol="任务续接"), [])
        self.assertEqual(self.ids("任务续接", category="05"), [])

    def test_rank_complete_before_frequent_partial_and_no_guess(self):
        search.rebuild(self.db, [card("full", title="缓存 迁移", verified_at="2026-11-01"),
                                 card("partial", title="缓存")])
        for i in range(8):
            self.assertTrue(search.mark(self.db, "alpha", "partial", 1, f"t{i}", today=TODAY))
        rows = search.query(self.db, "alpha", "缓存 迁移", today=TODAY)
        self.assertEqual([r["id"] for r in rows], ["full", "partial"])
        self.assertAlmostEqual(rows[1]["score"], 0.7)
        self.assertEqual(self.ids("不存在的记忆"), [])

    def test_use_dedup_and_rebuild(self):
        search.rebuild(self.db, [card("x"), card("p", pending=True)])
        self.assertFalse(search.mark(self.db, "beta", "x", 1, "T", today=TODAY))
        self.assertFalse(search.mark(self.db, "alpha", "p", 1, "T", today=TODAY))
        self.assertTrue(search.mark(self.db, "alpha", "x", 1, "T", today=TODAY))
        self.assertFalse(search.mark(self.db, "alpha", "x", 1, "T", today=TODAY))
        self.assertEqual(search.counts(self.db, today="2027-01-12"), {})
        self.db.unlink()
        search.rebuild(self.db, [card("x")])
        self.assertEqual(search.counts(self.db, today=TODAY), {"x": 1})
        search.update(self.db, [card("x", revision=2)])
        self.assertEqual(search.counts(self.db, today=TODAY), {})

    def test_failed_rebuild_and_update_leave_snapshot(self):
        search.rebuild(self.db, [card("x")])
        for writer in (search.update, search.rebuild):
            with self.assertRaises(sqlite3.IntegrityError):
                writer(self.db, [card("x", body="不要保存"), card("x")])
            self.assertEqual(self.ids("回滚"), ["x"])
            self.assertEqual(self.ids("不要保存"), [])

    def test_synthetic_retrieval_set(self):
        # Fixed fixtures, not a substitute for a user-labelled retrieval set.
        topics = ("回滚 缓存 论文 合并 设备 同步 版本 影像 内容 隐私 "
                  "密文 证据 失效 标记 迁移 去重 合规 授权 审核 权限 "
                  "冲突 主题 索引 归档 备份 复核 交接 提醒 定时 文件 "
                  "文档 编程 数据 脚本 原型 模型 工作 课程 分类 时区").split()
        docs = [card(f"c{i}", title=word, body="背景材料") for i, word in enumerate(topics)]
        docs += [card(f"s{i}", body=f"def sync_record_{i}(): pass") for i in range(30)]
        docs += [card(f"d{i}", title="选择依据", body=f"关于{word}的架构选择")
                 for i, word in enumerate(topics[:30])]
        docs += [card(f"n{i}", title="选择依据", body="热度示例") for i in range(20)]
        search.rebuild(self.db, docs)
        for i, word in enumerate(topics):
            self.assertIn(f"c{i}", self.ids(word))
        for i, word in enumerate(topics[:30]):
            self.assertIn(f"s{i}", self.ids(symbol=f"sync_record_{i}"))
            self.assertIn(f"d{i}", self.ids(f"{word} 架构选择"))
        for i in range(20):
            self.assertEqual(self.ids("选择依据", symbol=f"missing_symbol_{i}"), [])

    def test_last_conflict_first(self):
        search.rebuild(self.db, [card("a", pending=True), card("b", pending=True,
                                  created_at="2026-12-12", conflict=True)])
        self.assertEqual(self.ids(pending=True, limit=1), ["b"])

    def test_briefing_reserves_both_scopes_before_limit(self):
        docs = [card(f"new{i}") for i in range(40)] + [
            card("shared", scope="global", created_at="2026-12-01", category="05"),
            card("draft", scope="global", pending=True)]
        search.rebuild(self.db, docs)
        result = self.ids(briefing=True, limit=2)
        self.assertIn("shared", result)
        self.assertIn("new0", result)
        self.assertEqual(self.ids("回滚", limit=2), ["new0", "new1"])


if __name__ == "__main__":
    unittest.main()
