"""Reproducible synthetic benchmark. No real profiles, projects or agent sessions."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import math
from pathlib import Path
import platform
import random
import resource
import sqlite3
import subprocess
import sys
import tempfile
from time import perf_counter

from whyweft import search

DAY = "2026-12-13"
TOPICS = ["回滚", "审核", "同步", "画像", "模型", "安全", "归档", "索引", "重试", "队列"]
MATERIAL = [
    "来源与证据需要独立核验，合并后保留变更依据。", "接口变更涉及版本和兼容性，重放时必须保留原件。",
    "Each reviewed milestone retains a link to its immutable source.",
    "The event ID and the authorized project are checked at the transaction boundary.",
    "受限项目应通过明确的权限验证，找不到可用的结论时返回空结果。",
]


def cards(n, skew, seed):
    rng = random.Random(seed)
    for i in range(n):
        project = 0 if skew and i % 5 else rng.randrange(20)
        topic = rng.choice(TOPICS)
        size = 32500 if i % 500 == 0 else rng.randint(1000, 2500)
        filler = " ".join(rng.choices(MATERIAL, k=12))
        body = (f"def handle_event_{i}():\n" + filler * (size//len(filler) + 1))
        yield dict(id=f"id{i}", scope=f"p{project}", title=f"{topic}与权限 {i}",
                   body=body.encode()[:size].decode(errors="ignore"),
                   subject=f"topic/{i}", revision=1, tier="long", category="03",
                   pending=rng.random() < .20, created_at=DAY, tags=[topic])


def distribution(seconds):
    values = sorted(seconds)
    return {f"p{p}": round(1000 * values[math.ceil(p*len(values)/100) - 1], 2)
            for p in (50, 95, 99)}


def dense_invalid_cards(stale_invalid, seed):
    rng = random.Random(seed)
    filler = " ".join(rng.choices(MATERIAL, k=10))
    yield dict(id="stale_root", scope="p0", pending=False, revision=2, created_at="2026-12-09",
               title="根基决定", subject="dense/root", category="03",
               body="基线版本已升级至 v2。", tier="long", tags=["基线"])
    for i in range(5):
        yield dict(id=f"valid_21_{i}", scope="p0", pending=False, revision=1,
                   created_at="2026-12-10", title=f"技术回滚方案 {i}",
                   subject=f"dense/tech/{i}", category="21",
                   body=f"def target_tech_{i}():\n回滚流程与验证。\n" + filler,
                   tier="long", tags=["回滚"])
        yield dict(id=f"valid_03_{i}", scope="p0", pending=False, revision=1,
                   created_at="2026-12-10", title=f"决策回滚记录 {i}",
                   subject=f"dense/dec/{i}", category="03",
                   body=f"def target_dec_{i}():\n回滚决策依据。\n" + filler,
                   tier="long", tags=["回滚"])
    for i in range(stale_invalid):
        dep = "stale_root@1" if i % 5 else f"missing_parent_{i}@1"
        yield dict(id=f"bad_03_{i}", scope="p0", pending=False, revision=1,
                   created_at=DAY, title=f"失效决策回滚 {i}",
                   subject=f"dense/bad/{i}", category="03",
                   body="def target_dec_0():\n失效候选回滚记录。\n" + filler,
                   tier="long", tags=["回滚"], depends_on=[dep])
    other_cats = ("05", "22", "40", "60")
    for i in range(stale_invalid):
        yield dict(id=f"other_{i}", scope="p0", pending=False, revision=1,
                   created_at=DAY, title=f"其他分类回滚 {i}",
                   subject=f"dense/other/{i}", category=other_cats[i % len(other_cats)],
                   body="其他分类回滚参考。\n" + filler, tier="long", tags=["回滚"])


def run_dense_invalid(tmp, stale_invalid, samples, seed):
    db = Path(tmp) / "dense-invalid.sqlite"
    search.rebuild(db, dense_invalid_cards(stale_invalid, seed))
    valid_21 = {f"valid_21_{i}" for i in range(5)}
    valid_03 = {f"valid_03_{i}" for i in range(5)} | {"stale_root"}
    scenarios = [
        ("dense_category_recent", "", None, "21", valid_21, 5),
        ("dense_category_fts", "回滚", None, "21", valid_21, 5),
        ("dense_invalid_recent", "", None, "03", valid_03, 5),
        ("dense_invalid_fts", "回滚", None, "03", {f"valid_03_{i}" for i in range(5)}, 5),
        ("dense_invalid_symbol", "", "target_dec_0", "03", {"valid_03_0"}, 1),
    ]
    for name, text, symbol, category, expected, want in scenarios:
        def execute():
            st = {}
            begin = perf_counter()
            rows = search.query(db, "p0", text, symbol=symbol, category=category,
                                limit=5, today=DAY, stats=st)
            elapsed = perf_counter() - begin
            ids = [r["id"] for r in rows]
            assert len(rows) == want, (name, ids)
            assert all(r["category"] == category and r["id"] in expected for r in rows), (name, ids)
            return elapsed, st

        for _ in range(3):
            execute()
        timings, stats_list = [], []
        for _ in range(samples):
            elapsed, st = execute()
            timings.append(elapsed)
            stats_list.append(st)
        inspection = dict(
            avg_rows_checked=round(sum(s["rows_checked"] for s in stats_list) / samples, 2),
            max_rows_checked=max(s["rows_checked"] for s in stats_list),
            avg_invalid_skipped=round(sum(s["invalid_skipped"] for s in stats_list) / samples, 2),
            avg_dep_lookups=round(sum(s["dep_lookups"] for s in stats_list) / samples, 2),
            avg_returned=round(sum(s["returned"] for s in stats_list) / samples, 2),
        )
        print(json.dumps(dict(scenario=name, stale_invalid=stale_invalid, samples=samples,
                              ms=distribution(timings), inspection=inspection)), flush=True)


def run(args):
    with tempfile.TemporaryDirectory(prefix="whyweft-search-") as tmp:
        db = Path(tmp) / "index"
        sample = []
        def stream():
            for item in cards(args.size, args.skew, args.seed):
                if len(sample) < max(20, args.queries):
                    sample.append(item)
                yield item

        begin = perf_counter()
        search.rebuild(db, stream())
        print(json.dumps(dict(size=args.size, skew=args.skew, seed=args.seed,
                              sqlite=sqlite3.sqlite_version, os=platform.platform(),
                              arch=platform.machine(), python=platform.python_version(),
                              build_s=round(perf_counter()-begin, 2),
                              index_MiB=round(db.stat().st_size/2**20, 2))), flush=True)

        def lookup(i):
            doc = sample[i % len(sample)]
            keyword = [doc["tags"][0], "来源与证据", "不存在的结论", "", "权限 " + doc["tags"][0]][i%5]
            symbol = f"handle_event_{i % len(sample)}" if i % 5 == 3 else None
            begin = perf_counter()
            result = search.query(db, doc["scope"], keyword, pending=doc["pending"],
                                  symbol=symbol, today=DAY)
            elapsed = perf_counter() - begin
            assert all(row["scope"] == doc["scope"] and row["pending"] == doc["pending"]
                       for row in result)
            if symbol:
                assert [r["id"] for r in result] == [doc["id"]]
            elif i % 5 == 2:
                assert not result
            else:
                assert result
            return elapsed

        for i in range(20):
            lookup(i)
        for threads in (1, 4):
            with ThreadPoolExecutor(threads) as pool:
                stats = distribution(pool.map(lookup, range(args.queries)))
            print(json.dumps(dict(readers=threads, samples=args.queries, ms=stats)), flush=True)

        updates = []
        for doc in sample[:30]:
            begin = perf_counter()
            search.update(db, [dict(doc, revision=2)])
            hit = search.query(db, doc["scope"], doc["subject"], pending=doc["pending"], today=DAY)
            assert hit[0]["revision"] == 2
            updates.append(perf_counter()-begin)
        print(json.dumps(dict(write_read_ms=distribution(updates))), flush=True)
        if args.restarts:
            cold = []
            for _ in range(args.restarts):
                begin = perf_counter()
                subprocess.run([sys.executable, "-B", "-c",
                                "from whyweft import search; import sys; "
                                "assert search.query(sys.argv[1],sys.argv[2],'',today='2026-12-13')",
                                str(db), sample[0]["scope"]], check=True,
                               cwd=Path(__file__).resolve().parent)
                cold.append(perf_counter()-begin)
            print(json.dumps(dict(restarts=args.restarts, first_ms=distribution(cold))), flush=True)
        if args.stale_invalid > 0:
            samples = args.stale_queries or max(1, min(args.queries, 100))
            run_dense_invalid(tmp, args.stale_invalid, samples, args.seed)
        unit = 2**20 if sys.platform == "darwin" else 2**10
        print(json.dumps(dict(peak_MiB=round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/unit, 1))))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--size", type=int, default=100000)
    parser.add_argument("--queries", type=int, default=500)
    parser.add_argument("--restarts", type=int, default=30)
    parser.add_argument("--seed", type=int, default=20261213)
    parser.add_argument("--skew", action="store_true")
    parser.add_argument("--stale-invalid", type=int, default=500)
    parser.add_argument("--stale-queries", type=int, default=0)
    run(parser.parse_args())
