"""Disposable, scoped SQLite search index. Only explicit uses affect ranking."""
from contextlib import closing, contextmanager
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
import hashlib
from itertools import islice
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile
import unicodedata
from urllib.parse import quote

from .common import dump, fsync_dir
from .layout import GROUPS


_HALF_LIFE = {"short": 3, "medium": 21, "long": 120}
_HAN = r"[\u3400-\u9fff\U00020000-\U0003134f]"
_TERMS = re.compile(_HAN + r"+|[\w]+(?:[./:-][\w]+)*")
_HAN_RUN = re.compile(_HAN + "+")
_HAN_CHAR = re.compile(_HAN)
_IDENT = re.compile(r"[a-z0-9_]+")
_SHORT = re.compile(r"\b[a-z0-9_]{1,2}\b")
_JSON_ENCODE = json.JSONEncoder(ensure_ascii=False, separators=(",", ":")).encode
_BULK_BATCH = 500
_BUSY_TIMEOUT_MS = 5000
SCHEMA_VERSION = 3
_HISTORICAL_STATUSES = frozenset({"demoted", "superseded", "archived"})
_STATUS_WEIGHT = {"active": 1.0, "demoted": 0.35, "archived": 0.35, "superseded": 0.25}
_STATUS_LABEL = {"demoted": "已降级", "superseded": "已被替代", "archived": "已归档"}
_CARD_COLUMNS = frozenset({
    "id", "scope", "pending", "rev", "status", "category",
    "subject", "created", "conflict", "expires", "data",
})
_CARD_INDEXES = frozenset({"recent", "recent_category", "subjects"})
_TABLES_SCHEMA = """
CREATE TABLE cards (
  id TEXT PRIMARY KEY, scope TEXT, pending INTEGER, rev INTEGER,
  status TEXT, category TEXT, subject TEXT, created TEXT, conflict INTEGER, expires TEXT, data TEXT
);
CREATE VIRTUAL TABLE terms USING fts5(
  text, tokenize='trigram case_sensitive 1', content=''
);
"""
_INDEXES_SCHEMA = f"""
CREATE INDEX recent ON cards(scope,pending,status,conflict DESC,created DESC,id,expires);
CREATE INDEX recent_category ON cards(scope,pending,status,category,conflict DESC,created DESC,id,expires);
CREATE INDEX subjects ON cards(scope,pending,status,subject,category,expires);
PRAGMA user_version = {SCHEMA_VERSION};
"""
_SCHEMA = _TABLES_SCHEMA + _INDEXES_SCHEMA


def _day(today):
    return date.fromisoformat(today) if today else datetime.now(timezone.utc).date()


def _date(value):
    return date.fromisoformat(value[:10])


def _norm(s):
    if s.isascii():
        return s.lower()
    return unicodedata.normalize("NFKC", s).casefold()


def _fields(doc):
    return (_norm(doc["title"] + "\n" + doc.get("subject", "")),
            _norm(" ".join(doc.get("tags", ()))), _norm(doc["body"]))


@lru_cache(maxsize=256)
def _channel(scope, pending):
    # A single trigram narrows posting lists. SQL still checks the exact scope.
    h = hashlib.sha256(scope.encode()).digest()
    return chr(0xE000 + int(pending)) + chr(0xE100 + h[0]) + chr(0xE100 + h[1])


def _build_index_text(scope, pending, title, tags, body):
    text = "\n".join((title, tags, body))
    # Trigram FTS alone cannot retrieve two-character Chinese queries. Add
    # explicit padded bigrams, short identifiers and title/tag unigrams.
    short = set(_SHORT.findall(text))
    for run in set(_HAN_RUN.findall(text)):
        if len(run) > 1:
            short.update(map(str.__add__, run, run[1:]))
    short.update(_HAN_CHAR.findall(title + tags))
    # Delimit identifiers so a common prefix cannot fill the candidate window
    # before an exact match (e.g. handle_3 vs handle_30000).
    symbols = set(_IDENT.findall(text))
    return "\n".join((_channel(scope, bool(pending)), text,
                      " ".join("!" + word + "!" for word in sorted(symbols)),
                      " ".join(term.rjust(3, "~") for term in sorted(short))))


def _index_text(doc):
    title, tags, body = _fields(doc)
    return _build_index_text(doc["scope"], doc.get("pending", False), title, tags, body)


def _prepare_row(doc):
    created = doc.get("created_at") or ""
    pending = bool(doc.get("pending"))
    status = doc.get("status") or "active"
    deadlines = [x[:10] for x in (doc.get("review_due"), doc.get("valid_until")) if x]
    if pending:
        deadlines.append((_date(created) + timedelta(days=7)).isoformat() if created else "")
    subject = _norm(doc.get("subject", ""))
    title = _norm(doc["title"]) + "\n" + subject
    tags = _norm(" ".join(doc.get("tags", ())))
    body = _norm(doc["body"])
    card_row = (
        doc["id"], doc["scope"], pending, doc["revision"], status, doc.get("category") or "",
        subject, doc.get("recorded_at", created),
        bool(doc.get("conflict")), min(deadlines, default="9999-12-31"),
        _JSON_ENCODE(doc),
    )
    term_text = _build_index_text(doc["scope"], pending, title, tags, body)
    return card_row, term_text


def _insert(conn, doc):
    card_row, term_text = _prepare_row(doc)
    cursor = conn.execute(
        "INSERT INTO cards (id,scope,pending,rev,status,category,subject,created,conflict,expires,data) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?)", card_row)
    conn.execute("INSERT INTO terms(rowid,text) VALUES (?,?)",
                 (cursor.lastrowid, term_text))


def _connect(path, *, read_only=False):
    if read_only:
        uri = "file:" + quote(str(Path(path).absolute()), safe="/:") + "?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=_BUSY_TIMEOUT_MS / 1000)
    else:
        conn = sqlite3.connect(path, timeout=_BUSY_TIMEOUT_MS / 1000)
    try:
        conn.execute(f"PRAGMA busy_timeout = {_BUSY_TIMEOUT_MS}")
    except Exception:
        conn.close()
        raise
    return conn


def _fsync_file(path: Path):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _build_bulk(path: Path, docs):
    """Build a fresh index file with bulk PRAGMAs and deferred secondary indexes."""
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("PRAGMA journal_mode = OFF")
        conn.execute("PRAGMA synchronous = OFF")
        conn.execute("PRAGMA temp_store = MEMORY")
        conn.execute("PRAGMA cache_size = -65536")
        conn.execute("PRAGMA locking_mode = EXCLUSIVE")
        conn.executescript(_TABLES_SCHEMA)
        card_batch = []
        term_batch = []
        rowid = 0
        with conn:
            for doc in docs:
                rowid += 1
                card_row, term_text = _prepare_row(doc)
                card_batch.append((rowid, *card_row))
                term_batch.append((rowid, term_text))
                if len(card_batch) >= _BULK_BATCH:
                    conn.executemany(
                        "INSERT INTO cards (rowid,id,scope,pending,rev,status,category,subject,"
                        "created,conflict,expires,data) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                        card_batch,
                    )
                    conn.executemany("INSERT INTO terms(rowid,text) VALUES (?,?)", term_batch)
                    card_batch.clear()
                    term_batch.clear()
            if card_batch:
                conn.executemany(
                    "INSERT INTO cards (rowid,id,scope,pending,rev,status,category,subject,"
                    "created,conflict,expires,data) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    card_batch,
                )
                conn.executemany("INSERT INTO terms(rowid,text) VALUES (?,?)", term_batch)
        conn.executescript(_INDEXES_SCHEMA)
    path.chmod(0o600)
    _fsync_file(path)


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
        with closing(_connect(db, read_only=True)) as conn:
            return _schema_ok(conn)
    except sqlite3.DatabaseError:
        return False


def integrity_ok(db):
    """Return True if db matches schema and passes SQLite quick_check in read-only mode."""
    db = Path(db)
    if not db.is_file():
        return False
    try:
        with closing(_connect(db, read_only=True)) as conn:
            if not _schema_ok(conn):
                return False
            row = conn.execute("PRAGMA quick_check(1)").fetchone()
            return bool(row and row[0] == "ok")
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
        with closing(_connect(db)) as src:
            src.execute("BEGIN")
            cols = {row[1] for row in src.execute("PRAGMA table_info(cards)")}
            if "data" not in cols:
                raise sqlite3.OperationalError("Incompatible search index missing cards.data")

            def stream():
                for (data,) in src.execute("SELECT data FROM cards ORDER BY rowid"):
                    item = json.loads(data)
                    if item["id"] not in replaced:
                        yield item
                yield from docs

            _build_bulk(path, stream())
        os.replace(path, db)
        fsync_dir(db.parent)


def _open_for_read(db, *, begin=True):
    db = Path(db)
    if not db.is_file():
        raise sqlite3.OperationalError("Search index does not exist")
    conn = _connect(db)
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
    conn = _connect(db)
    try:
        if begin:
            conn.execute("BEGIN")
    except Exception:
        conn.close()
        raise
    return conn


@contextmanager
def open_reader(db, *, begin=True):
    """Open one reusable read connection (with schema check) for batched queries."""
    conn = _open_for_read(db, begin=begin)
    try:
        yield conn
    finally:
        conn.close()


def approved_card(conn, card_id):
    """Return the stored approved (pending=0) card JSON for card_id, or None."""
    row = conn.execute(
        "SELECT data FROM cards WHERE id=? AND pending=0", (card_id,)
    ).fetchone()
    return json.loads(row[0]) if row else None


def approved_subject_exists(conn, scope, subject, *, exclude_ids=None):
    """Return True if any approved card in scope has matching casefolded subject."""
    folded = subject.casefold()
    rows = conn.execute(
        "SELECT id, data FROM cards WHERE scope=? AND pending=0 AND subject=?",
        (scope, _norm(subject)),
    )
    if exclude_ids:
        return any(
            row[0] not in exclude_ids and json.loads(row[1])["subject"].casefold() == folded
            for row in rows
        )
    return any(json.loads(row[1])["subject"].casefold() == folded for row in rows)


def index_summary(conn):
    """Return (approved_count, pending_ids) from the current index."""
    approved_count = conn.execute(
        "SELECT COUNT(*) FROM cards WHERE pending=0"
    ).fetchone()[0]
    pending_ids = {
        row[0] for row in conn.execute("SELECT id FROM cards WHERE pending=1")
    }
    return approved_count, pending_ids


def rebuild(db, docs):
    """Replace a fully-built index in one rename. The caller serializes writers."""
    db = Path(db)
    db.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=db.parent) as tmp:
        path = Path(tmp) / "index"
        _build_bulk(path, docs)
        os.replace(path, db)
        fsync_dir(db.parent)


def update(db, docs, remove=()):
    """Incrementally replace only the specified IDs. Roll back on any error."""
    docs = list(docs)
    db = Path(db)
    if not db.is_file():
        raise sqlite3.OperationalError("Search index does not exist")
    with closing(_connect(db)) as conn, conn:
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
                    SELECT data FROM cards WHERE id=? AND rev=? AND pending=0 AND status='active'
                    AND category!='01' AND scope IN (?, 'global') AND expires>?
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


def _evidence(doc, refs):
    """Project the validated dependency closure without additional lookups."""
    blocked = dict(status="blocked", references=[], covered=0, required=None)
    if doc.get("pending") or doc.get("status", "active") != "active" or len(refs) > 1024:
        return blocked
    parents = {p["id"]: p for p in refs.values()}
    if len(parents) > 256 or sum(len(p.get("depends_on", ())) for p in [doc, *parents.values()]) > 1024:
        return blocked
    result = dict(status="complete", references=[], covered=len(parents), required=len(parents))
    remaining = 4096 - len(dump(result).encode())
    for key in sorted(parents):
        ref = {k: parents[key][k] for k in ("id", "revision", "scope")}
        remaining -= len(dump(ref).encode()) + bool(result["references"])
        if remaining < 0:
            result.update(status="gap", covered=len(result["references"]))
            break
        result["references"].append(ref)
    return result


def get(db, scope, id, revision, *, today=None, conn=None, include_evidence=False, validity=None):
    """Read exactly one visible version, never silently returning its replacement."""
    day = _day(today).isoformat()
    def _lookup(c):
        row = c.execute("""
            SELECT status, expires, pending, data FROM cards WHERE id=? AND rev=? AND category!='01'
              AND (scope=? OR (pending=0 AND scope='global'))
        """, (id, revision, scope)).fetchone()
        if not row:
            return None
        status, expires, is_pending, raw = row
        if status in ("revoked", "missing"):
            return None
        doc = json.loads(raw)
        if status == "active":
            if not expires or expires <= day:
                return None
            refs = {}
            if _valid(c, doc, day, {} if validity is None else validity, refs):
                if include_evidence:
                    doc["evidence"] = _evidence(doc, refs)
                return doc
            return None
        if not is_pending and status in _HISTORICAL_STATUSES:
            if include_evidence:
                doc["evidence"] = _evidence(doc, {})
            return doc
        return None
    if conn is not None:
        return _lookup(conn)
    with closing(_open_for_read(db)) as c:
        return _lookup(c)


def mark(db, scope, id, revision, task, today=None, *, receipt_digest=None):
    """Accept a useful citation at most once per task and official version."""
    day = _day(today).isoformat()
    if not task or not task.strip():
        return False
    doc = get(db, scope, id, revision, today=day)
    if not doc or doc.get("pending") or doc.get("status", "active") != "active":
        return False
    with closing(_connect(_usage_path(db))) as conn, conn:
        _usage_path(db).chmod(0o600)
        conn.execute("""CREATE TABLE IF NOT EXISTS uses (
            id TEXT, rev INTEGER, task TEXT, day TEXT, PRIMARY KEY(id,rev,task)
        ) WITHOUT ROWID""")
        key = (id, revision, hashlib.sha256(task.encode()).digest())
        counted = conn.execute("INSERT OR IGNORE INTO uses VALUES (?,?,?,?)", (*key, day)).rowcount == 1
        if receipt_digest:
            conn.execute("""CREATE TABLE IF NOT EXISTS citations (
                id TEXT, rev INTEGER, task TEXT, digest TEXT, PRIMARY KEY(id,rev,task)
            ) WITHOUT ROWID""")
            conn.execute("INSERT OR IGNORE INTO citations VALUES (?,?,?,?)", (*key, receipt_digest))
        return counted


def _counts(conn, db, today, keys=None):
    if not _usage_path(db).exists():
        return {}
    if not any(row[1] == "history" for row in conn.execute("PRAGMA database_list")):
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


def _candidates(conn, scopes, pending, day, units, subject, bound, exact, category,
                *, include_demoted=False, stats=None):
    memo: dict[str, bool] = {}
    refs: dict[tuple[str, str, str], dict | None] = {}
    allow_historical = bool(include_demoted and not pending)

    def visible(rows):
        for (data,) in rows:
            if stats is not None:
                stats["rows_checked"] = stats.get("rows_checked", 0) + 1
            doc = json.loads(data)
            if exact:
                fields = (doc["title"], doc.get("subject", ""), *doc.get("tags", []), doc["body"])
                if not exact.search("\n".join(fields)):
                    continue
            status = doc.get("status", "active")
            if status == "active":
                if _valid(conn, doc, day, memo, refs, stats):
                    yield doc["id"], doc
                elif stats is not None:
                    stats["invalid_skipped"] = stats.get("invalid_skipped", 0) + 1
            elif allow_historical and status in _HISTORICAL_STATUSES:
                yield doc["id"], doc
            elif stats is not None:
                stats["invalid_skipped"] = stats.get("invalid_skipped", 0) + 1

    # Limit each ordered stream after dependency checks so stale hits cost no slots.
    if allow_historical:
        base = ("cards.scope=? AND cards.pending=? AND "
                "((cards.status='active' AND cards.expires>?) OR "
                "cards.status IN ('demoted','superseded','archived'))")
        order_clause = "CASE WHEN cards.status='active' THEN 0 ELSE 1 END,conflict DESC,created DESC,id"
    else:
        base = "cards.scope=? AND cards.pending=? AND cards.status='active' AND cards.expires>?"
        order_clause = "conflict DESC,created DESC,id"
    base += " AND cards.category!='01'"
    categories = GROUPS.get(category, (category,)) if category else ()
    if categories:
        base += " AND cards.category IN (" + ",".join("?" for _ in categories) + ")"
    for scope in scopes:
        params = (scope, pending, day, *categories)
        if not units:
            rows = conn.execute(
                f"SELECT data FROM cards WHERE {base} ORDER BY {order_clause}", params)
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


def scope_active(db, scope, *, today=None, limit=None, conn=None):
    """Return active, dependency-valid cards for a single scope in recency order."""
    day = _day(today).isoformat()
    if limit is not None and not 1 <= limit <= 500:
        raise ValueError("limit must be between 1 and 500")

    def _run_read(c):
        memo: dict[str, bool] = {}
        refs: dict[tuple[str, str, str], dict | None] = {}
        rows = c.execute(
            "SELECT data FROM cards WHERE scope=? AND pending=0 AND status='active' AND category!='01' AND expires>? "
            "ORDER BY conflict DESC, created DESC, id",
            (scope, day),
        )
        items = []
        for (data,) in rows:
            doc = json.loads(data)
            if _valid(c, doc, day, memo, refs):
                items.append(doc)
                if limit is not None and len(items) >= limit:
                    break
        return items

    if conn is not None:
        return _run_read(conn)
    with closing(_open_for_read(db)) as c:
        return _run_read(c)


def query(db, scope, text, *, limit=5, pending=False, today=None, symbol=None, category=None,
          briefing=False, include_demoted=False, stats=None, conn=None):
    """Return bounded candidates with authority checked before scoring."""
    if not 1 <= limit <= 500:
        raise ValueError("limit must be between 1 and 500")
    if pending and include_demoted:
        raise ValueError("include_demoted is only valid when pending=False")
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

    def _run_read(c):
        nonlocal fallback, units
        bound = max(80, limit*2) if units or len(scopes) > 1 or include_demoted else limit
        candidates = dict(_candidates(
            c, scopes, pending, day, units, subject, bound, exact, category,
            include_demoted=include_demoted, stats=stats))
        # A single unsegmented Chinese phrase may span separate words in a title.
        # Only retry failed full phrases. Keep all SQL and dependency checks in force.
        if (not candidates and not symbol and 4 <= len(subject) <= 24
                and re.fullmatch(_HAN + "+", subject)):
            fallback = True
            units = list(dict.fromkeys(subject[i:i+2] for i in range(len(subject)-1)))
            candidates = dict(_candidates(
                c, scopes, pending, day, units, subject, bound, None, category,
                include_demoted=include_demoted, stats=stats))
        uses = _counts(c, db, now, list(candidates)) if candidates else {}
        return candidates, uses

    if conn is not None:
        candidates, uses = _run_read(conn)
    else:
        with closing(_open_for_read(db)) as c:
            candidates, uses = _run_read(c)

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
        status = doc.get("status", "active")
        verified = doc.get("verified_at") or doc.get("created_at")
        age = max(0, (now - _date(verified)).days) if verified else 99999
        similarity = sum(weights) / (3 * len(units)) if units else 0
        freshness = 2 ** (-age / _HALF_LIFE[doc["tier"]])
        used = min(uses.get(key, 0), 5) / 5
        score = (.60 * similarity + .25 * freshness + .15 * used) * _STATUS_WEIGHT.get(status, 1.0)
        doc["score"] = round(score, 6)
        inactive = 0 if status == "active" else 1
        order: tuple[int, int, int, int, float, str] | tuple[int, int, tuple[int, ...], str]
        if units:
            match = subject == _norm(doc.get("subject", ""))
            doc["reason"] = f"命中 {hits}/{len(units)}，距核验或记录 {age} 天，近期引用 {uses.get(key, 0)} 次"
            if fallback:
                doc["reason"] = "中文分词匹配，" + doc["reason"]
            if status in _STATUS_LABEL:
                doc["reason"] = _STATUS_LABEL[status] + "，" + doc["reason"]
            local_match = match and doc["scope"] == scope
            order = (inactive, -match, -local_match, -hits, -score, key)
        else:
            if status in _STATUS_LABEL:
                doc["reason"] = _STATUS_LABEL[status]
            else:
                doc["reason"] = "未决冲突" if doc.get("conflict") else "最近记录"
            recorded = doc.get("recorded_at", doc["created_at"])
            order = (inactive, -bool(doc.get("conflict")), tuple(-ord(ch) for ch in recorded), key)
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
