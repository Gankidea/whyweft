"""Disposable, scoped SQLite search index. Only explicit uses affect ranking."""
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
import hashlib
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
_SCHEMA = """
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
    cursor = conn.execute("INSERT INTO cards VALUES (?,?,?,?,?,?,?,?,?)", (
        doc["id"], doc["scope"], pending, doc["revision"], _norm(doc.get("subject", "")),
        doc.get("recorded_at", created), bool(doc.get("conflict")), min(deadlines, default="9999-12-31"),
        json.dumps(doc, ensure_ascii=False, separators=(",", ":"))))
    conn.execute("INSERT INTO terms(rowid,text) VALUES (?,?)",
                 (cursor.lastrowid, _index_text(doc)))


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
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        for key in set(remove).union(d["id"] for d in docs):
            old = conn.execute("SELECT rowid,data FROM cards WHERE id=?", (key,)).fetchone()
            if old:
                conn.execute("INSERT INTO terms(terms,rowid,text) VALUES ('delete',?,?)",
                             (old[0], _index_text(json.loads(old[1]))))
                conn.execute("DELETE FROM cards WHERE id=?", (key,))
        for doc in docs:
            _insert(conn, doc)


def _valid(conn, doc, day, memo):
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
            row = conn.execute("""
                SELECT data FROM cards WHERE id=? AND rev=? AND pending=0
                AND scope IN (?, 'global') AND expires>?
            """, (parent, version, node["scope"], day)).fetchone()
            if not row:
                return False
            stack.append((json.loads(row[0]), False))
    return True


def _usage_path(db):
    return Path(str(db) + ".usage")


def get(db, scope, id, revision, *, today=None):
    """Read exactly one visible version, never silently returning its replacement."""
    day = _day(today).isoformat()
    with closing(sqlite3.connect(db)) as conn:
        conn.execute("BEGIN")
        row = conn.execute("""
            SELECT data FROM cards WHERE id=? AND rev=? AND expires>?
              AND (scope=? OR (pending=0 AND scope='global'))
        """, (id, revision, day, scope)).fetchone()
        if row:
            doc = json.loads(row[0])
            if _valid(conn, doc, day, {}):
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
    with closing(sqlite3.connect(db)) as conn:
        return _counts(conn, db, _day(today))


def _quoted(s):
    return '"' + s.replace('"', '""') + '"'


def _candidates(conn, scopes, pending, day, units, subject, bound, exact, category):
    base = "cards.scope=? AND cards.pending=? AND cards.expires>?"
    if category:
        base += " AND json_extract(cards.data, '$.category')=?"
    for scope in scopes:
        params = (scope, pending, day) + ((category,) if category else ())
        if not units:
            yield from conn.execute(
                f"SELECT data FROM cards WHERE {base} ORDER BY conflict DESC,created DESC,id LIMIT ?",
                (*params, bound))
            continue
        condition = " AND exact_symbol(cards.data)" if exact else ""
        yield from conn.execute(f"SELECT data FROM cards WHERE {base} AND subject=?{condition} LIMIT ?",
                                (*params, subject, bound))
        words = [_quoted(w.rjust(3, "~")) for w in units]
        if exact and re.fullmatch("[a-z0-9_]+", subject):
            words = [_quoted("!" + subject + "!")]
        for op in ([" AND ", " OR "] if len(words) > 1 else [" AND "]):
            match = _quoted(_channel(scope, pending)) + " AND (" + op.join(words) + ")"
            yield from conn.execute(f"""
                SELECT data FROM terms CROSS JOIN cards ON cards.rowid=terms.rowid
                WHERE terms MATCH ? AND {base}{condition} ORDER BY terms.rowid DESC LIMIT ?
            """, (match, *params, bound))


def query(db, scope, text, *, limit=5, pending=False, today=None, symbol=None, category=None, briefing=False):
    """Return bounded candidates with authority checked before scoring."""
    if not 1 <= limit <= 100:
        raise ValueError("limit must be between 1 and 100")
    if len(text) > 512 or (symbol is not None and not 0 < len(symbol) <= 128):
        raise ValueError("query or symbol length out of range")
    now = _day(today)
    day = now.isoformat()
    subject = _norm((symbol or text).strip())
    units = [subject] if symbol else list(dict.fromkeys(_TERMS.findall(subject)))[:12]
    if subject and not units:
        return []
    exact = re.compile(r"(?<!\w)" + re.escape(symbol) + r"(?!\w)") if symbol else None
    scopes = [scope] if pending or scope == "global" else [scope, "global"]
    candidates, memo = {}, {}
    fallback = False
    with closing(sqlite3.connect(db)) as conn:
        conn.execute("BEGIN")
        if exact:
            def exact_symbol(raw):
                doc = json.loads(raw)
                fields = (doc["title"], doc.get("subject", ""), *doc.get("tags", []), doc["body"])
                return bool(exact.search("\n".join(fields)))
            conn.create_function("exact_symbol", 1, exact_symbol)
        for (data,) in _candidates(conn, scopes, pending, day, units, subject,
                                   max(80, limit*2), exact, category):
            doc = json.loads(data)
            if doc["id"] in candidates:
                continue
            if _valid(conn, doc, day, memo):
                candidates[doc["id"]] = doc
        # A single unsegmented Chinese phrase may span separate words in a title.
        # Only retry failed full phrases. Keep all SQL and dependency checks in force.
        if (not candidates and not symbol and 4 <= len(subject) <= 24
                and re.fullmatch(_HAN + "+", subject)):
            fallback = True
            units = list(dict.fromkeys(subject[i:i+2] for i in range(len(subject)-1)))
            for (data,) in _candidates(conn, scopes, pending, day, units, subject,
                                       max(80, limit*2), None, category):
                doc = json.loads(data)
                if doc["id"] not in candidates and _valid(conn, doc, day, memo):
                    candidates[doc["id"]] = doc
        uses = _counts(conn, db, now, list(candidates)) if candidates else {}

    ranked = []
    for key, doc in candidates.items():
        title, tags, body = _fields(doc)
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
    return [doc for _, doc in ranked[:limit]]
