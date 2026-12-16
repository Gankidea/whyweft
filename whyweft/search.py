"""Disposable, scoped SQLite search index. Only explicit uses affect ranking."""
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
import hashlib
from itertools import islice
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile
import unicodedata


_HALF_LIFE = {"short": 3, "medium": 21, "long": 120}
_HAN = r"[\u3400-\u9fff\U00020000-\U0003134f]"
_TERMS = re.compile(_HAN + r"+|[\w]+(?:[./:-][\w]+)*")
_SHORT = re.compile(r"(?<!\w)[a-z0-9_]{1,2}(?!\w)")
SCHEMA_VERSION = 2
_CARD_COLUMNS = frozenset({
    "id", "scope", "pending", "rev", "category",
    "subject", "created", "conflict", "expires", "data",
})
_CARD_INDEXES = frozenset({"recent", "recent_category", "subjects"})
_SCHEMA = f"""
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
PRAGMA user_version = {SCHEMA_VERSION};
"""


def _day(today):
    return date.fromisoformat(today) if today else datetime.now(timezone.utc).date()


def _date(value):
    return date.fromisoformat(value[:10])


def _norm(s):
    return unicodedata.normalize("NFKC", s).casefold()


def _fields(doc):
    return (_norm(doc["title"] + "\n" + doc.get("subject", "")),
            _norm(" ".join(doc.get("tags", ()))), _norm(doc["body"]))


def _channel(scope, pending):
    # A single trigram narrows posting lists. SQL still checks the exact scope.
    h = hashlib.sha256(scope.encode()).digest()
    return chr(0xE000 + int(pending)) + chr(0xE100 + h[0]) + chr(0xE100 + h[1])


def _index_text(doc):
    title, tags, body = _fields(doc)
    text = "\n".join((title, tags, body))
    # Trigram FTS alone cannot retrieve two-character Chinese queries. Add
    # explicit padded bigrams, short identifiers and title/tag unigrams.
    short = set(_SHORT.findall(text))
    for run in re.findall(_HAN + "+", text):
        short.update(run[i:i+2] for i in range(len(run)-1))
    short.update(re.findall(_HAN, title + tags))
    # Delimit identifiers so a common prefix cannot fill the candidate window
    # before an exact match (e.g. handle_3 vs handle_30000).
    symbols = set(re.findall(r"[a-z0-9_]+", text))
    return "\n".join((_channel(doc["scope"], doc.get("pending", False)), text,
                      " ".join("!" + word + "!" for word in sorted(symbols)),
                      " ".join(term.rjust(3, "~") for term in sorted(short))))


def _insert(conn, doc):
    created = doc.get("created_at") or ""
    pending = bool(doc.get("pending"))
    deadlines = [x[:10] for x in (doc.get("review_due"), doc.get("valid_until")) if x]
    if pending:
        deadlines.append((_date(created) + timedelta(days=7)).isoformat() if created else "")
    if doc.get("status", "active") != "active":
        deadlines.append("")
    cursor = conn.execute(
        "INSERT INTO cards (id,scope,pending,rev,category,subject,created,conflict,expires,data) "
        "VALUES (?,?,?,?,?,?,?,?,?,?)", (
            doc["id"], doc["scope"], pending, doc["revision"], doc.get("category") or "",
            _norm(doc.get("subject", "")), doc.get("recorded_at", created),
            bool(doc.get("conflict")), min(deadlines, default="9999-12-31"),
            json.dumps(doc, ensure_ascii=False, separators=(",", ":"))))
    conn.execute("INSERT INTO terms(rowid,text) VALUES (?,?)",
                 (cursor.lastrowid, _index_text(doc)))


def _schema_ok(conn):
    if conn.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION:
        return False
    cols = {row[1] for row in conn.execute("PRAGMA table_info(cards)")}
    if not _CARD_COLUMNS <= cols:
        return False
    idxs = {row[1] for row in conn.execute("PRAGMA index_list(cards)")}
    return _CARD_INDEXES <= idxs and bool(
        conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='terms'").fetchone()
    )


def compatible(db):
    """Return True if db exists and matches the current search index schema."""
    db = Path(db)
    if not db.is_file():
        return False
    try:
        with closing(sqlite3.connect(db)) as conn:
            return _schema_ok(conn)
    except sqlite3.DatabaseError:
        return False


def _rebuild_from_existing(db, docs=(), remove=()):
    """Atomically rebuild an outdated index from its stored card JSON payloads."""
    db = Path(db)
    docs = list(docs)
    replaced = set(remove).union(d["id"] for d in docs)
    db.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=db.parent) as tmp:
        path = Path(tmp) / "index"
        with closing(sqlite3.connect(db)) as src:
            src.execute("BEGIN")
            cols = {row[1] for row in src.execute("PRAGMA table_info(cards)")}
            if "data" not in cols:
                raise sqlite3.OperationalError("Incompatible search index missing cards.data")
            with closing(sqlite3.connect(path)) as dst, dst:
                dst.executescript(_SCHEMA)
                for (data,) in src.execute("SELECT data FROM cards ORDER BY rowid"):
                    item = json.loads(data)
                    if item["id"] not in replaced:
                        _insert(dst, item)
                for doc in docs:
                    _insert(dst, doc)
        path.chmod(0o600)
        os.replace(path, db)


def _open_for_read(db, *, begin=True):
    db = Path(db)
    if not db.is_file():
        raise sqlite3.OperationalError("Search index does not exist")
    conn = sqlite3.connect(db)
    try:
        if begin:
            conn.execute("BEGIN")
        if _schema_ok(conn):
            return conn
    except Exception:
        conn.close()
        raise
    conn.close()
    _rebuild_from_existing(db)
    conn = sqlite3.connect(db)
    try:
        if begin:
            conn.execute("BEGIN")
    except Exception:
        conn.close()
        raise
    return conn


def rebuild(db, docs):
    """Replace a fully-built index in one rename. The caller serializes writers."""
    db = Path(db)
    db.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=db.parent) as tmp:
        path = Path(tmp) / "index"
        with closing(sqlite3.connect(path)) as conn, conn:
            conn.executescript(_SCHEMA)
            for doc in docs:
                _insert(conn, doc)
        path.chmod(0o600)
        os.replace(path, db)


def update(db, docs, remove=()):
    """Incrementally replace only the specified IDs. Roll back on any error."""
    docs = list(docs)
    db = Path(db)
    if not db.is_file():
        raise sqlite3.OperationalError("Search index does not exist")
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        if _schema_ok(conn):
            for key in set(remove).union(d["id"] for d in docs):
                old = conn.execute("SELECT rowid,data FROM cards WHERE id=?", (key,)).fetchone()
                if old:
                    conn.execute("INSERT INTO terms(terms,rowid,text) VALUES ('delete',?,?)",
                                 (old[0], _index_text(json.loads(old[1]))))
                    conn.execute("DELETE FROM cards WHERE id=?", (key,))
            for doc in docs:
                _insert(conn, doc)
            return
    _rebuild_from_existing(db, docs, remove)


def _valid(conn, doc, day, memo, refs=None, stats=None):
    # Iterative DFS: an edge to an in-progress ancestor is an invalid cycle.
    stack = [(doc, False)]
    while stack:
        node, exiting = stack.pop()
        key = node["id"]
        if exiting:
            memo[key] = True
            continue
        if key in memo:
            if not memo[key]:
                return False
            continue
        memo[key] = False
        stack.append((node, True))
        for ref in node.get("depends_on", ()):
            parent, _, version = ref.rpartition("@")
            if not parent or not version.isdecimal():
                return False
            cache_key = (parent, version, node["scope"])
            if refs is not None and cache_key in refs:
                parent_doc = refs[cache_key]
            else:
                if stats is not None:
                    stats["dep_lookups"] = stats.get("dep_lookups", 0) + 1
                row = conn.execute("""
                    SELECT data FROM cards WHERE id=? AND rev=? AND pending=0
                    AND scope IN (?, 'global') AND expires>?
                """, (parent, version, node["scope"], day)).fetchone()
                parent_doc = json.loads(row[0]) if row else None
                if refs is not None:
                    refs[cache_key] = parent_doc
            if parent_doc is None:
                return False
            stack.append((parent_doc, False))
    return True


def _usage_path(db):
    return Path(str(db) + ".usage")


def get(db, scope, id, revision, *, today=None):
    """Read exactly one visible version, never silently returning its replacement."""
    day = _day(today).isoformat()
    with closing(_open_for_read(db)) as conn:
        row = conn.execute("""
            SELECT data FROM cards WHERE id=? AND rev=? AND expires>?
              AND (scope=? OR (pending=0 AND scope='global'))
        """, (id, revision, day, scope)).fetchone()
        if row:
            doc = json.loads(row[0])
            if _valid(conn, doc, day, {}, {}):
                return doc
    return None


def mark(db, scope, id, revision, task, today=None):
    """Accept a useful citation at most once per task and official version."""
    day = _day(today).isoformat()
    if not task or not task.strip():
        return False
    doc = get(db, scope, id, revision, today=day)
    if not doc or doc.get("pending"):
        return False
    with closing(sqlite3.connect(_usage_path(db))) as conn, conn:
        _usage_path(db).chmod(0o600)
        conn.execute("""CREATE TABLE IF NOT EXISTS uses (
            id TEXT, rev INTEGER, task TEXT, day TEXT, PRIMARY KEY(id,rev,task)
        ) WITHOUT ROWID""")
        return conn.execute("INSERT OR IGNORE INTO uses VALUES (?,?,?,?)",
                            (id, revision, hashlib.sha256(task.encode()).digest(), day)).rowcount == 1


def _counts(conn, db, today, keys=None):
    if not _usage_path(db).exists():
        return {}
    conn.execute("ATTACH DATABASE ? AS history", (str(_usage_path(db)),))
    if not conn.execute("SELECT 1 FROM history.sqlite_master WHERE name='uses'").fetchone():
        return {}
    sql = """SELECT u.id, COUNT(*) FROM history.uses u
             JOIN cards c ON c.id=u.id AND c.rev=u.rev
             WHERE u.day BETWEEN ? AND ? AND c.pending=0"""
    args = [(today-timedelta(days=29)).isoformat(), today.isoformat()]
    if keys:
        sql += " AND u.id IN (" + ",".join("?" for _ in keys) + ")"
        args.extend(keys)
    return dict(conn.execute(sql + " GROUP BY u.id", args))


def counts(db, today=None):
    with closing(_open_for_read(db, begin=False)) as conn:
        return _counts(conn, db, _day(today))


def _quoted(s):
    return '"' + s.replace('"', '""') + '"'


def _candidates(conn, scopes, pending, day, units, subject, bound, exact, category, stats=None):
    memo: dict[str, bool] = {}
    refs: dict[tuple[str, str, str], dict | None] = {}

    def visible(rows):
        for (data,) in rows:
            if stats is not None:
                stats["rows_checked"] = stats.get("rows_checked", 0) + 1
            doc = json.loads(data)
            if exact:
                fields = (doc["title"], doc.get("subject", ""), *doc.get("tags", []), doc["body"])
                if not exact.search("\n".join(fields)):
                    continue
            if _valid(conn, doc, day, memo, refs, stats):
                yield doc["id"], doc
            elif stats is not None:
                stats["invalid_skipped"] = stats.get("invalid_skipped", 0) + 1

    # Limit each ordered stream after dependency checks so stale hits cost no slots.
    base = "cards.scope=? AND cards.pending=? AND cards.expires>?"
    if category:
        base += " AND cards.category=?"
    for scope in scopes:
        params = (scope, pending, day) + ((category,) if category else ())
        if not units:
            rows = conn.execute(
                f"SELECT data FROM cards WHERE {base} ORDER BY conflict DESC,created DESC,id", params)
            yield from islice(visible(rows), bound)
            continue
        rows = conn.execute(f"SELECT data FROM cards WHERE {base} AND subject=?", (*params, subject))
        yield from islice(visible(rows), bound)
        words = [_quoted(w.rjust(3, "~")) for w in units]
        if exact and re.fullmatch("[a-z0-9_]+", subject):
            words = [_quoted("!" + subject + "!")]
        for op in ([" AND ", " OR "] if len(words) > 1 else [" AND "]):
            match = _quoted(_channel(scope, pending)) + " AND (" + op.join(words) + ")"
            rows = conn.execute(f"""
                SELECT data FROM terms CROSS JOIN cards ON cards.rowid=terms.rowid
                WHERE terms MATCH ? AND {base} ORDER BY terms.rowid DESC
            """, (match, *params))
            yield from islice(visible(rows), bound)


def query(db, scope, text, *, limit=5, pending=False, today=None, symbol=None, category=None, briefing=False, stats=None):
    """Return bounded candidates with authority checked before scoring."""
    if not 1 <= limit <= 100:
        raise ValueError("limit must be between 1 and 100")
    if len(text) > 512 or (symbol is not None and not 0 < len(symbol) <= 128):
        raise ValueError("query or symbol length out of range")
    if stats is not None:
        stats.update(rows_checked=0, invalid_skipped=0, dep_lookups=0, returned=0)
    now = _day(today)
    day = now.isoformat()
    subject = _norm((symbol or text).strip())
    units = [subject] if symbol else list(dict.fromkeys(_TERMS.findall(subject)))[:12]
    if subject and not units:
        return []
    exact = re.compile(r"(?<!\w)" + re.escape(symbol) + r"(?!\w)") if symbol else None
    scopes = [scope] if pending or scope == "global" else [scope, "global"]
    fallback = False
    with closing(_open_for_read(db)) as conn:
        bound = max(80, limit*2) if units or len(scopes) > 1 else limit
        candidates = dict(_candidates(conn, scopes, pending, day, units, subject, bound, exact, category, stats))
        # A single unsegmented Chinese phrase may span separate words in a title.
        # Only retry failed full phrases. Keep all SQL and dependency checks in force.
        if (not candidates and not symbol and 4 <= len(subject) <= 24
                and re.fullmatch(_HAN + "+", subject)):
            fallback = True
            units = list(dict.fromkeys(subject[i:i+2] for i in range(len(subject)-1)))
            candidates = dict(_candidates(conn, scopes, pending, day, units, subject, bound, None, category, stats))
        uses = _counts(conn, db, now, list(candidates)) if candidates else {}

    ranked = []
    for key, doc in candidates.items():
        title, tags, body = _fields(doc) if units else ("", "", "")
        weights = [3 if exact or w in title else 2 if w in tags else
                   1 if len(w) >= 2 and w in body else 0 for w in units]
        hits = sum(bool(w) for w in weights)
        if units and not hits:
            continue
        if fallback:
            matched = {w for w, weight in zip(units, weights) if weight}
            offsets = [i for i in range(len(subject)-1) if subject[i:i+2] in matched]
            covered = set(offsets) | {i+1 for i in offsets}
            if hits < 2 or len(covered) < max(4, (len(subject)+1)//2):
                continue
        verified = doc.get("verified_at") or doc.get("created_at")
        age = max(0, (now - _date(verified)).days) if verified else 99999
        similarity = sum(weights) / (3 * len(units)) if units else 0
        freshness = 2 ** (-age / _HALF_LIFE[doc["tier"]])
        used = min(uses.get(key, 0), 5) / 5
        score = .60 * similarity + .25 * freshness + .15 * used
        doc["score"] = round(score, 6)
        order: tuple[int, int, float, str] | tuple[int, tuple[int, ...], str]
        if units:
            match = subject == _norm(doc.get("subject", ""))
            doc["reason"] = f"命中 {hits}/{len(units)}，距核验或记录 {age} 天，近期引用 {uses.get(key, 0)} 次"
            if fallback:
                doc["reason"] = "中文分词匹配，" + doc["reason"]
            order = (-match, -hits, -score, key)
        else:
            doc["reason"] = "未决冲突" if doc.get("conflict") else "最近记录"
            recorded = doc.get("recorded_at", doc["created_at"])
            order = (-bool(doc.get("conflict")), tuple(-ord(ch) for ch in recorded), key)
        ranked.append((order, doc))
    ranked.sort(key=lambda p: p[0])
    if briefing and not units and not pending and scope != "global":
        # Reserve space before truncation so a busy project cannot hide all shared guidance.
        shared = [r for r in ranked if r[1]["scope"] == "global"]
        local = [r for r in ranked if r[1]["scope"] == scope]
        shared.sort(key=lambda r: r[1]["category"] != "05")
        ranked = local[:1] + shared[:1] + local[1:2] + shared[1:2] + local[2:] + shared[2:]
    result = [doc for _, doc in ranked[:limit]]
    if stats is not None:
        stats["returned"] = len(result)
    return result
