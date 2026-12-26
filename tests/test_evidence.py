import sqlite3
import unittest

from tests.test_search import TODAY, card
from whyweft import search
from whyweft.common import dump


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.addCleanup(self.conn.close)
        self.conn.executescript(search._SCHEMA)

    def insert(self, root, *others):
        for doc in (root, *others):
            search._insert(self.conn, doc)

    def collect(self, root, *others):
        self.insert(root, *others)
        doc = search.get(None, "alpha", root["id"], 1, today=TODAY, conn=self.conn, include_evidence=True)
        return doc["evidence"] if doc else None

    def test_diamond(self):
        root = card("root", depends_on=["z@1", "a@1"])
        self.insert(root, card("z", depends_on=["base@2"]),
                     card("a", depends_on=["base@2"]), card("base", scope="global", revision=2))
        queries = []
        self.conn.set_trace_callback(queries.append)
        result = search.get(None, "alpha", "root", 1, today=TODAY, conn=self.conn,
                            include_evidence=True)["evidence"]
        self.assertEqual(result, dict(status="complete", covered=3, required=3, references=[
            dict(id="a", revision=1, scope="alpha"),
            dict(id="base", revision=2, scope="global"),
            dict(id="z", revision=1, scope="alpha"),
        ]))
        self.assertLessEqual(len(queries), 4)

    def test_unavailable_edges_reveal_nothing(self):
        for attrs in (None, dict(scope="beta"), dict(revision=2), dict(pending=True),
                      dict(review_due=TODAY), dict(status="revoked"), dict(category="01"),
                      dict(depends_on=["root@1"])):
            with self.subTest(attrs=attrs):
                self.conn.rollback()
                others = [card("hidden", **attrs)] if attrs else []
                result = self.collect(card("root", depends_on=["ok@1", "hidden@1"]),
                                      card("ok"), *others)
                self.assertIsNone(result)

    def test_leaf(self):
        self.assertEqual(self.collect(card("root", sources=["hidden@1"])),
                         dict(status="complete", references=[], covered=0, required=0))

    def test_shared_revision_must_match(self):
        result = self.collect(card("root", depends_on=["a@1", "a@2"]), card("a"))
        self.assertIsNone(result)

    def test_global_cannot_link_back_to_project(self):
        result = self.collect(card("root", depends_on=["hidden@1", "public@1"]),
                              card("public", scope="global", depends_on=["hidden@1"]), card("hidden"))
        self.assertIsNone(result)

    def test_output_budget(self):
        leaves = [card(str(i).zfill(80)) for i in range(40)]
        result = self.collect(card("root", depends_on=[d["id"] + "@1" for d in reversed(leaves)]),
                              *leaves)
        self.assertEqual(result["status"], "gap")
        self.assertEqual(result["required"], 40)
        self.assertEqual(result["covered"], len(result["references"]))
        self.assertEqual(result["references"][0]["id"], leaves[0]["id"])
        self.assertLessEqual(len(dump(result).encode()), 4096)

    def test_compact_wire_budget(self):
        nodes = [card(str(i).zfill(80)) for i in range(33)]
        result = self.collect(card("root", depends_on=[n["id"] + "@1" for n in nodes]), *nodes)
        self.assertEqual(result["status"], "complete")
        self.assertLessEqual(len(dump(result).encode()), 4096)

    def test_edge_budget(self):
        nodes = [card(str(i), depends_on=["leaf@1"] * 40) for i in range(26)]
        result = self.collect(card("root", depends_on=[d["id"] + "@1" for d in nodes]),
                              *nodes, card("leaf"))
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(result["references"], [])

    def test_traversal_budget(self):
        chain = [card(str(i), depends_on=[f"{i+1}@1"]) for i in range(257)]
        result = self.collect(*chain, card("257"))
        self.assertEqual(result, dict(status="blocked", references=[], covered=0, required=None))

    def test_same_subject_and_pending_conflicts_require_explicit_depends_on(self):
        root = card("main", subject="payment/dedup", body="按订单号去重")
        sibling = card("qual", subject="payment/dedup", body="限定条件：仅限单次付款")
        pending_rev = card("p_rev", subject="payment/dedup", pending=True, conflict=True,
                           target="main", base=1, tool="codex", body="分批付款改按事件 ID 去重")
        pending_sub = card("p_sub", subject="payment/dedup", pending=True, conflict=True,
                           tool="claude", body="同主题冲突提案")
        self.insert(root, sibling, pending_rev, pending_sub)
        approved = search.get(None, "alpha", "main", 1, today=TODAY, conn=self.conn, include_evidence=True)
        self.assertEqual(approved["evidence"], dict(status="complete", references=[], covered=0, required=0))
        pending_doc = search.get(None, "alpha", "p_rev", 1, today=TODAY, conn=self.conn, include_evidence=True)
        self.assertEqual(pending_doc["evidence"], dict(status="blocked", references=[], covered=0, required=None))
        approved_hits = [d["id"] for d in search.query(None, "alpha", "payment/dedup", limit=10, today=TODAY, conn=self.conn)]
        pending_hits = [d["id"] for d in search.query(None, "alpha", "payment/dedup", limit=10, pending=True, today=TODAY, conn=self.conn)]
        self.assertEqual(set(approved_hits), {"main", "qual"})
        self.assertEqual(set(pending_hits), {"p_rev", "p_sub"})
