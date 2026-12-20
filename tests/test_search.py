from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import stat
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from whyweft import api, common, layout, search, store


TODAY = "2026-12-13"
LEGACY_V1_SCHEMA = """
CREATE TABLE cards (
  id TEXT PRIMARY KEY, scope TEXT, pending INTEGER, rev INTEGER,
  subject TEXT, created TEXT, conflict INTEGER, expires TEXT, data TEXT
);
CREATE INDEX recent ON cards(scope,pending,conflict DESC,created DESC,id);
CREATE INDEX subjects ON cards(scope,pending,subject);
CREATE VIRTUAL TABLE terms USING fts5(
  text, tokenize='trigram case_sensitive 1', content=''
);
"""


def build_legacy_v1(db, docs):
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.executescript(LEGACY_V1_SCHEMA)
        for doc in docs:
            created = doc.get("created_at") or ""
            pending = bool(doc.get("pending"))
            cursor = conn.execute(
                "INSERT INTO cards VALUES (?,?,?,?,?,?,?,?,?)", (
                    doc["id"], doc["scope"], pending, doc["revision"],
                    search._norm(doc.get("subject", "")), doc.get("recorded_at", created),
                    bool(doc.get("conflict")), "9999-12-31",
                    json.dumps(doc, ensure_ascii=False, separators=(",", ":"))))
            conn.execute("INSERT INTO terms(rowid,text) VALUES (?,?)",
                         (cursor.lastrowid, search._index_text(doc)))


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

    def test_category_column_indexes_and_scoped_queries(self):
        search.rebuild(self.db, [
            card("a03", scope="alpha", category="03"),
            card("a21", scope="alpha", category="21"),
            card("a21p", scope="alpha", category="21", pending=True),
            card("b21", scope="beta", category="21"),
            card("g05", scope="global", category="05"),
            card("g21", scope="global", category="21"),
        ])
        self.assertTrue(search.compatible(self.db))
        with closing(sqlite3.connect(self.db)) as conn:
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], search.SCHEMA_VERSION)
            cols = {row[1] for row in conn.execute("PRAGMA table_info(cards)")}
            self.assertIn("category", cols)
            idxs = {row[1] for row in conn.execute("PRAGMA index_list(cards)")}
            self.assertTrue({"recent", "recent_category", "subjects"} <= idxs)
            plan = " ".join(
                row[3] for row in conn.execute(
                    "EXPLAIN QUERY PLAN SELECT data FROM cards "
                    "WHERE cards.scope=? AND cards.pending=? AND cards.expires>? "
                    "AND cards.category=? ORDER BY conflict DESC,created DESC,id",
                    ("alpha", 0, TODAY, "21")))
            self.assertIn("recent_category", plan)
            self.assertNotIn("TEMP B-TREE", plan)
        self.assertEqual(self.ids(briefing=True, category="21"), ["a21", "g21"])
        self.assertEqual(self.ids("回滚", category="21"), ["a21", "g21"])
        self.assertEqual(self.ids("回滚", scope="global", category="21"), ["g21"])
        self.assertEqual(self.ids("", scope="global", category="05"), ["g05"])
        self.assertEqual(self.ids("", category="21", pending=True), ["a21p"])

    def test_legacy_schema_auto_rebuilds_atomically_and_preserves_usage(self):
        docs = [card("old03", category="03"), card("old21", category="21"),
                card("g05", scope="global", category="05")]
        build_legacy_v1(self.db, docs)
        self.assertFalse(search.compatible(self.db))
        # Seed a citation on the legacy index, which also verifies get/mark work seamlessly.
        self.assertTrue(search.mark(self.db, "alpha", "old21", 1, "task1", today=TODAY))
        self.assertTrue(search.compatible(self.db))
        self.assertEqual(search.counts(self.db, today=TODAY), {"old21": 1})

        # Re-create legacy v1 DB (preserving the existing .usage file) and open via query().
        self.db.unlink()
        build_legacy_v1(self.db, docs)
        self.assertFalse(search.compatible(self.db))
        self.assertEqual(self.ids("回滚", category="21"), ["old21"])
        self.assertEqual(self.ids("", scope="global", category="05"), ["g05"])
        self.assertTrue(search.compatible(self.db))
        self.assertEqual(stat.S_IMODE(self.db.stat().st_mode), 0o600)
        self.assertEqual(search.counts(self.db, today=TODAY), {"old21": 1})

        # Failed update on a legacy DB must leave the existing snapshot intact.
        self.db.unlink()
        build_legacy_v1(self.db, [card("x", category="03")])
        self.assertFalse(search.compatible(self.db))
        with self.assertRaises(sqlite3.IntegrityError):
            search.update(self.db, [card("x", body="不要保存"), card("x")])
        self.assertFalse(search.compatible(self.db))
        self.assertEqual(self.ids("回滚", category="03"), ["x"])
        self.assertEqual(self.ids("不要保存"), [])

        # Valid update on a legacy DB upgrades atomically and applies the change.
        self.db.unlink()
        build_legacy_v1(self.db, [card("x", category="03")])
        search.update(self.db, [card("y", category="21")])
        self.assertTrue(search.compatible(self.db))
        self.assertEqual(self.ids("", category="03"), ["x"])
        self.assertEqual(self.ids("", category="21"), ["y"])

    def test_failed_legacy_rebuild_leaves_snapshot_untouched(self):
        build_legacy_v1(self.db, [card("ok", category="03")])
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute("UPDATE cards SET data='{bad json' WHERE id='ok'")
        before = self.db.read_bytes()
        with self.assertRaises(json.JSONDecodeError):
            self.ids("回滚", category="03")
        self.assertEqual(self.db.read_bytes(), before)

    def test_dense_invalid_dependencies_with_category_filter(self):
        docs = [
            card("stale_root", revision=2, category="03", created_at="2026-12-09", body="已升级"),
            card("valid_21", category="21", created_at="2026-12-10"),
            card("valid_03", category="03", created_at="2026-12-10"),
            card("global_05", scope="global", category="05", created_at="2026-12-10"),
        ]
        for i in range(120):
            dep = "stale_root@1" if i < 100 else f"missing_{i}@1"
            docs.append(card(f"bad_{i}", category="03", created_at=TODAY, depends_on=[dep]))
        search.rebuild(self.db, docs)

        # Filtering by category 21 skips all 120 invalid category-03 rows before dependency checks.
        for kw in ({"text": ""}, {"text": "回滚"}, {"symbol": "validate_cache"}):
            with self.subTest(target="21", kw=kw):
                st = {}
                rows = search.query(self.db, "alpha", kw.get("text", ""),
                                    symbol=kw.get("symbol"), category="21", today=TODAY, stats=st)
                self.assertEqual([r["id"] for r in rows], ["valid_21"])
                self.assertEqual(st["rows_checked"], 1)
                self.assertEqual(st["invalid_skipped"], 0)
                self.assertEqual(st["dep_lookups"], 0)

        # Same-category dense invalidation recovers valid_03 and caches shared stale_root@1 lookup.
        for kw in ({"text": ""}, {"text": "回滚"}, {"symbol": "validate_cache"}):
            with self.subTest(target="03", kw=kw):
                st = {}
                rows = search.query(self.db, "alpha", kw.get("text", ""),
                                    symbol=kw.get("symbol"), category="03", today=TODAY, stats=st)
                self.assertIn("valid_03", [r["id"] for r in rows])
                self.assertTrue(all(r["category"] == "03" for r in rows))
                self.assertEqual(st["invalid_skipped"], 120)
                self.assertEqual(st["dep_lookups"], 21)

        # global_only + category isolates shared records from project invalid noise.
        st = {}
        rows = search.query(self.db, "global", "", category="05", today=TODAY, stats=st)
        self.assertEqual([r["id"] for r in rows], ["global_05"])
        self.assertEqual(st["rows_checked"], 1)
        self.assertEqual(st["invalid_skipped"], 0)

    def test_store_database_rebuilds_legacy_index_and_api_category_queries(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            key = root / "owner"
            home = root / "vault"
            subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key)], check=True)
            with patch.dict(os.environ, WHYWEFT_OWNER_KEY=str(key)):
                layout.initialize(home, key, "mac")
                store.owner_change(home, "create", "p03", dict(
                    scope="orders", subject="ord/dec", title="订单决策回滚",
                    body="项目决策回滚记录", category="03"))
                store.owner_change(home, "create", "p21", dict(
                    scope="orders", subject="ord/tech", title="订单技术回滚",
                    body="项目技术回滚方案", category="21"))
                store.owner_change(home, "create", "g21", dict(
                    scope="global", subject="pub/tech", title="通用技术回滚",
                    body="全局技术回滚方案", category="21"))
                store.owner_change(home, "create", "g05", dict(
                    scope="global", subject="pub/rule", title="通用规范回滚",
                    body="全局规范回滚准则", category="05"))

                opened = api.call(home, "claude", "orders", "open", {"category": "21"})
                self.assertEqual({r["id"] for r in opened["approved"]}, {"p21", "g21"})
                searched = api.call(home, "claude", "orders", "search",
                                    {"text": "回滚", "category": "21"})
                self.assertEqual({r["id"] for r in searched["approved"]}, {"p21", "g21"})
                shared = api.call(home, "claude", "orders", "search",
                                  {"text": "回滚", "category": "21", "global_only": True})
                self.assertEqual([r["id"] for r in shared["approved"]], ["g21"])
                shared_open = api.call(home, "claude", "orders", "open",
                                       {"category": "05", "global_only": True})
                self.assertEqual([r["id"] for r in shared_open["approved"]], ["g05"])

                # Replace the live cache with a legacy v1 SQLite file while keeping search.json intact.
                db = home / "Workspace/search.sqlite"
                cards = store.records(home)[0]
                db.unlink()
                build_legacy_v1(db, [c for c in cards.values() if c["category"] != "01"])
                self.assertFalse(search.compatible(db))

                rebuilt = api.call(home, "claude", "orders", "search",
                                   {"text": "回滚", "category": "21"})
                self.assertEqual({r["id"] for r in rebuilt["approved"]}, {"p21", "g21"})
                self.assertTrue(search.compatible(db))

                # Corrupted cache file is also safely rebuilt from authoritative Markdown cards.
                db.write_bytes(b"not a valid sqlite database")
                self.assertFalse(search.compatible(db))
                self.assertFalse(search.integrity_ok(db))
                recovered = api.call(home, "claude", "orders", "open",
                                     {"category": "05", "global_only": True})
                self.assertEqual([r["id"] for r in recovered["approved"]], ["g05"])
                self.assertTrue(search.compatible(db))
                self.assertTrue(search.integrity_ok(db))

                # Corrupted disposable metadata caches (search.json / search.hashes) self-heal.
                (home / "Workspace/search.json").write_text("{truncated", encoding="utf-8")
                self.assertIsNone(store.database_if_ready(home))
                healed = api.call(home, "claude", "orders", "search", {"text": "回滚", "category": "21"})
                self.assertEqual({r["id"] for r in healed["approved"]}, {"p21", "g21"})
                (home / "Workspace/search.hashes").write_bytes(b"\xff\xfe{bad")
                store.database(home)
                self.assertTrue(search.integrity_ok(db))

                # Subtle interior-page corruption (page 1 schema header intact!) self-heals on read.
                raw = bytearray(db.read_bytes())
                page_size = int.from_bytes(raw[16:18], "big")
                self.assertGreater(len(raw), page_size)
                raw[page_size:] = b"\xff" * (len(raw) - page_size)
                db.write_bytes(bytes(raw))
                self.assertTrue(search.compatible(db))
                self.assertFalse(search.integrity_ok(db))
                healed_read = api.call(home, "claude", "orders", "search",
                                       {"text": "回滚", "category": "21"})
                self.assertEqual({r["id"] for r in healed_read["approved"]}, {"p21", "g21"})
                self.assertTrue(search.integrity_ok(db))

                # Incremental update hitting sqlite3.DatabaseError falls back cleanly to full rebuild.
                store.owner_change(home, "create", "p21b", dict(
                    scope="orders", subject="ord/tech2", title="订单技术回滚扩展",
                    body="增量更新自愈验证", category="21"))
                with patch.object(search, "update", side_effect=sqlite3.DatabaseError("malformed")):
                    store.database(home)
                self.assertTrue(search.integrity_ok(db))
                after_inc = api.call(home, "claude", "orders", "search", {"text": "自愈验证"})
                self.assertEqual([r["id"] for r in after_inc["approved"]], ["p21b"])

    def test_open_reader_reuses_connection_with_usage_and_concurrent_marks(self):
        search.rebuild(self.db, [
            card("a", title="缓存 迁移", category="21"),
            card("b", title="缓存 回滚", category="03"),
            card("g", scope="global", title="全局 规范", category="05"),
        ])
        self.assertTrue(search.integrity_ok(self.db))
        with ThreadPoolExecutor(max_workers=4) as pool:
            futs = [pool.submit(search.mark, self.db, "alpha", "a", 1, f"task_{i}", TODAY)
                    for i in range(12)]
            # Interleave queries concurrently while marks write to .usage.
            q_futs = [pool.submit(search.query, self.db, "alpha", "缓存", today=TODAY)
                      for _ in range(8)]
            results = [f.result() for f in futs]
            for qf in q_futs:
                self.assertTrue(qf.result())
        self.assertTrue(all(results))
        self.assertEqual(search.counts(self.db, today=TODAY), {"a": 12})

        # Multiple queries + get inside one open_reader session reuse ATTACH history idempotently.
        standalone = search.query(self.db, "alpha", "缓存", today=TODAY)
        with search.open_reader(self.db) as conn:
            r1 = search.query(self.db, "alpha", "缓存", today=TODAY, conn=conn)
            r2 = search.query(self.db, "global", "", today=TODAY, conn=conn)
            got = search.get(self.db, "alpha", "a", 1, today=TODAY, conn=conn)
        self.assertEqual([(r["id"], r["score"]) for r in r1],
                         [(r["id"], r["score"]) for r in standalone])
        self.assertEqual([r["id"] for r in r2], ["g"])
        self.assertEqual(got["id"], "a")

    def test_atomic_temp_cleanup_and_read_cache_resilience(self):
        target = self.db.parent / "cache.json"
        common.atomic(target, '{"ok":1}')
        self.assertEqual(common.read_cache(target), {"ok": 1})
        self.assertFalse(list(self.db.parent.glob(".whyweft-tmp-*")))
        target.write_text("{corrupt", encoding="utf-8")
        self.assertEqual(common.read_cache(target, {"fallback": True}), {"fallback": True})
        target.write_bytes(b"\xff\xfe")
        self.assertIsNone(common.read_cache(target))
        link = self.db.parent / "link.json"
        link.symlink_to(target)
        with self.assertRaises(ValueError):
            common.read_cache(link)

    def test_norm_and_secret_edge_cases(self):
        docs = [
            card("u1", title="ＡＢＣ ﬁle", subject="Sub/ß", body="def foo_1(): 中文回滚測試", tags=["热", "Ａ"]),
            card("u2", title="Pure ASCII", subject="ascii/key", body="def bar_2(): x y1", tags=["ab"]),
        ]
        search.rebuild(self.db, docs)
        self.assertTrue(search.integrity_ok(self.db))
        self.assertEqual(self.ids("abc"), ["u1"])
        self.assertEqual(self.ids("file"), ["u1"])
        self.assertEqual(self.ids("回滚"), ["u1"])
        self.assertEqual(self.ids(symbol="foo_1"), ["u1"])
        self.assertEqual(self.ids(symbol="bar_2"), ["u2"])
        for bad in ("sk-12345678abcd", "password: secret123", "密码：abc123", "C:\\temp\\a", "13812345678"):
            with self.assertRaises(ValueError):
                common.safe(bad)
        self.assertEqual(common.safe("正常技术说明 handle_event_123"), "正常技术说明 handle_event_123")

    def test_queue_only_incremental_sync_matches_full_rebuild_and_fallbacks(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            key = root / "owner"
            home = root / "vault"
            subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key)], check=True)
            with patch.dict(os.environ, WHYWEFT_OWNER_KEY=str(key)):
                layout.initialize(home, key, "mac")
                store.owner_change(home, "profile", "intro", "简短风格")
                store.owner_change(home, "create", "base_card", dict(
                    scope="orders", subject="ord/policy", title="订单基础策略",
                    body="正式卡内容 base_token", category="03"))
                store.owner_change(home, "create", "global_rule", dict(
                    scope="global", subject="pub/rule", title="全局规范",
                    body="通用规则说明", category="05"))
                # Create one approved event and one rejected event on agent branch for derived_from / denied tests.
                ok_sub = store.submit(home, "codex", "orders", dict(
                    task="t0", stage="decision", event_key="ok0",
                    title="前置决定", subject="ord/parent", body="前置依据内容"))
                bad_sub = store.submit(home, "codex", "orders", dict(
                    task="t0", stage="decision", event_key="bad0",
                    title="被拒主题", subject="ord/denied", body="被拒内容"))
                store.decide(home, ok_sub["id"], "approve")
                store.decide(home, bad_sub["id"], "reject")

                db = store.database(home)

                def snapshot_index_state():
                    with closing(sqlite3.connect(db)) as conn:
                        rows = conn.execute(
                            "SELECT id,scope,pending,rev,category,subject,conflict,expires,data "
                            "FROM cards ORDER BY id"
                        ).fetchall()
                    hashes = json.loads((home / "Workspace/search.hashes").read_text(encoding="utf-8"))
                    marker = json.loads((home / "Workspace/search.json").read_text(encoding="utf-8"))
                    return rows, hashes, sorted(marker["conflicts"])

                # 1. Queue-only ADD (normal, conflict, target update, derived_from approved, held denied/missing)
                with patch.object(store, "records", side_effect=AssertionError("must not scan Brain")):
                    p_norm = store.submit(home, "codex", "orders", dict(
                        task="t1", stage="test", event_key="k1",
                        title="普通队列提案", body="增量新增测试 inc_alpha_1"))["id"]
                    p_conf = store.submit(home, "codex", "orders", dict(
                        task="t2", stage="test", event_key="k2",
                        title="冲突主题提案", subject="ord/policy", body="冲突内容 inc_conf_2"))["id"]
                    p_targ = store.submit(home, "codex", "orders", dict(
                        task="t3", stage="decision", event_key="k3",
                        title="目标修订提案", subject="ord/target_update", body="修订内容 inc_targ_3",
                        target="base_card", base=1))["id"]
                    p_derv = store.submit(home, "codex", "orders", dict(
                        task="t4", stage="delivery", event_key="k4",
                        title="派生提案", body="派生内容 inc_derv_4", derived_from=[ok_sub["id"]]))["id"]
                    p_held = store.submit(home, "codex", "orders", dict(
                        task="t5", stage="test", event_key="k5",
                        title="隔离提案", subject="ord/denied", body="不应进入索引 inc_held_5"))["id"]

                    res = api.call(home, "codex", "orders", "search", {"text": "inc_alpha_1"})
                    self.assertEqual([r["id"] for r in res["pending"]], [p_norm])
                    self.assertEqual(res["conflicts"], 2)
                    self.assertFalse(api.call(home, "codex", "orders", "search", {"text": "inc_held_5"})["pending"])
                    derv_doc = search.get(db, "orders", p_derv, 1)
                    self.assertTrue(any(ref.endswith("@1") for ref in derv_doc["depends_on"]))

                    # 2. Queue-only UPDATE IN PLACE (same filename, modified content)
                    q_path = home / "Workspace/queue" / f"{p_norm}.json"
                    q_doc = json.loads(q_path.read_text(encoding="utf-8"))
                    q_doc["body"] = "修改后的正文 inc_updated_body"
                    common.atomic(q_path, common.dump(q_doc))
                    self.assertFalse(api.call(home, "codex", "orders", "search", {"text": "inc_alpha_1"})["pending"])
                    upd = api.call(home, "codex", "orders", "search", {"text": "inc_updated_body"})
                    self.assertEqual([r["id"] for r in upd["pending"]], [p_norm])

                    # 3. Queue-only DELETE / retract
                    (home / "Workspace/queue" / f"{p_conf}.json").unlink()
                    after_del = api.call(home, "codex", "orders", "search", {"text": "inc_conf_2"})
                    self.assertFalse(after_del["pending"])
                    self.assertEqual(after_del["conflicts"], 1)

                # Verify 100% equivalence with a forced full rebuild.
                inc_state = snapshot_index_state()
                store.database(home, force=True)
                full_state = snapshot_index_state()
                self.assertEqual(inc_state, full_state)

                # 4. Alias change triggers normal update (not queue-only fast path).
                alias_path = home / "Workspace/search-aliases.json"
                common.atomic(alias_path, common.dump({"pub/rule": ["专属别名词"]}))
                with patch.object(store, "records", wraps=store.records) as rec_spy:
                    aliased = api.call(home, "codex", "orders", "search", {"text": "专属别名词"})
                self.assertEqual(rec_spy.call_count, 1)
                self.assertEqual([r["id"] for r in aliased["approved"]], ["global_rule"])

                # 5. vcs_stamp change triggers normal update.
                store.owner_change(home, "create", "new_card", dict(
                    scope="orders", subject="ord/new", title="主线新增",
                    body="主线变动触发常规刷新 vcs_new_token", category="21"))
                with patch.object(store, "records", wraps=store.records) as rec_spy:
                    got_new = api.call(home, "codex", "orders", "search", {"text": "vcs_new_token"})
                self.assertEqual(rec_spy.call_count, 1)
                self.assertEqual([r["id"] for r in got_new["approved"]], ["new_card"])

                # 6. Corrupted search.base.json or SQLite DatabaseError falls back cleanly to full rebuild.
                (home / "Workspace/search.base.json").write_text("{corrupt", encoding="utf-8")
                p_fb1 = store.submit(home, "codex", "orders", dict(
                    task="t6", stage="test", event_key="k6",
                    title="基座损坏回退", body="基座损坏自愈 fallback_base_1"))["id"]
                fb1 = api.call(home, "codex", "orders", "search", {"text": "fallback_base_1"})
                self.assertEqual([r["id"] for r in fb1["pending"]], [p_fb1])
                self.assertTrue(search.integrity_ok(db))

                p_fb2 = store.submit(home, "codex", "orders", dict(
                    task="t7", stage="test", event_key="k7",
                    title="SQLite错误回退", body="增量写错自愈 fallback_sql_2"))["id"]
                with patch.object(search, "update", side_effect=sqlite3.DatabaseError("malformed")):
                    store.database(home)
                self.assertTrue(search.integrity_ok(db))
                fb2 = api.call(home, "codex", "orders", "search", {"text": "fallback_sql_2"})
                self.assertEqual([r["id"] for r in fb2["pending"]], [p_fb2])

                # 7. SQLite / search.hashes mismatch triggers automatic full rebuild.
                with closing(sqlite3.connect(db)) as conn, conn:
                    conn.execute("DELETE FROM cards WHERE id=?", (p_fb2,))
                p_fb3 = store.submit(home, "codex", "orders", dict(
                    task="t8", stage="test", event_key="k8",
                    title="不一致回退", body="索引漂移自愈 fallback_drift_3"))["id"]
                fb3 = api.call(home, "codex", "orders", "search", {"text": "fallback_drift_3"})
                self.assertEqual([r["id"] for r in fb3["pending"]], [p_fb3])
                self.assertIsNotNone(search.get(db, "orders", p_fb2, 1))
                self.assertTrue(search.integrity_ok(db))


if __name__ == "__main__":
    unittest.main()
