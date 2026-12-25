"""Scoped projections for assistants. Never expose source paths or whole records."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sqlite3
from . import normalize, retrieval, search, store, vcs
from .common import dump, slug, read, read_cache, safe, atomic
from .layout import CATS, GROUP_BY_CODE, GROUPS, display_title, ensure_private_sub


STALE_SYNC_ERROR = 'Sync the vault to refresh expired authorization'
_STATUS_LABELS = {
    'active': '已审核',
    'demoted': '已降级',
    'superseded': '已被替代',
    'archived': '已归档',
}


def clip(value, size):
    return value.encode()[:size].decode('utf-8', errors='ignore')


def _check_access(home, *, require_fresh=True):
    state = vcs._state(home)
    trust = vcs._trust(home, state=state)
    if 'cut' in trust['devices'].get(state['device'], {'cut': {}}):
        raise ValueError('Revoked device')
    last = read(home / 'Workspace/last-sync.json', {})
    at = last.get('at')
    stale = bool(state.get('url')) and (not at or
        datetime.now(timezone.utc) - datetime.fromisoformat(at) >= timedelta(hours=24))
    if require_fresh and stale:
        raise ValueError(STALE_SYNC_ERROR)
    return {
        'home': Path(home).resolve(),
        'state': state,
        'trust': trust,
        'last': last,
        'stale': stale,
        'verified': False,
        'head': None,
        'heads': None,
        'vcs_stamp': None,
    }


def check_read_access(home):
    return _check_access(home, require_fresh=True)


def call(home, tool, scope, action, data, profile=(), *, db=None, ctx=None, grant_id=None,
         expiring=False, scope_source=None):
    slug(scope)
    slug(tool)
    home_resolved = Path(home).resolve()
    if ctx is not None and ctx.get('home') == home_resolved:
        active_ctx = ctx
    else:
        active_ctx = _check_access(home, require_fresh=False)
    last = active_ctx['last']
    if action == 'submit':
        return store.submit(home, tool, scope, data,
                            state=active_ctx['state'], trust=active_ctx['trust'], db=db)
    if action == 'suggest':
        text = safe(data['text'])
        if len(text.encode()) > 2048:
            raise ValueError('Suggestion too large')
        inbox = ensure_private_sub(home, 'Workspace/身份建议')
        atomic(inbox / (store.digest([tool, text]) + '.md'), text)
        return {'status': '仅本人可见'}
    if active_ctx['stale']:
        raise ValueError(STALE_SYNC_ERROR)
    vault_db = home / 'Workspace/search.sqlite'
    db = db or store.database(home, ctx=active_ctx)

    def _execute(active_db, req_ctx):
        if action == 'mark':
            cid, rev = slug(data['id']), int(data['revision'])
            digest = None
            if 'receipt_id' in data:
                digest = retrieval.citation(slug(data['receipt_id']), grant_id, scope, cid, rev)
            return {'counted': search.mark(active_db, scope, cid, rev, slug(data['task']),
                                           receipt_digest=digest)}
        day = datetime.now(timezone.utc).date().isoformat()

        def finish(result):
            if data.get('receipt') is not True:
                return result
            return retrieval.attach(result, action, data, scope, req_ctx.get('head') or vcs.head(home),
                                    req_ctx.get('vcs_stamp') or vcs.stamp(home), day, grant_id)

        if action == 'read':
            item = search.get(active_db, scope, slug(data['id']), int(data['revision']), today=day,
                              include_evidence=data.get('evidence') is True)
            if not item:
                raise ValueError('No available version')
            start = int(data.get('offset', 0))
            if start < 0:
                raise ValueError('Invalid offset')
            piece = clip(item['body'][start:], 2048)
            status_label = ('未核实' if item.get('pending')
                            else _STATUS_LABELS.get(item.get('status', 'active'), '已审核'))
            result = dict(id=item['id'], scope=item['scope'], revision=item['revision'], body=piece,
                          title=display_title(item), subject=item['subject'],
                          status=status_label,
                          tool=item.get('tool'), sources=item.get('sources', [])[:2],
                          next=start+len(piece) if start+len(piece)<len(item['body']) else None)
            if not item.get('pending') and item.get('status', 'active') != 'active':
                for extra in ('demote_reason', 'demoted_at', 'superseded_by'):
                    if item.get(extra):
                        result[extra] = item[extra]
            if data.get('evidence') is True:
                result['evidence'] = item['evidence']
            return finish(result)
        if action not in ('open', 'search'):
            raise ValueError('Unsupported action')
        text = data.get('text', '')
        head_oid = req_ctx['head'] if req_ctx.get('head') else vcs.head(home)
        watermark = req_ctx['vcs_stamp'] if req_ctx.get('vcs_stamp') else vcs.stamp(home)
        result = {'head': head_oid, 'approved': [], 'pending': [],
                  'last_sync': req_ctx['last'].get('at'), 'watermark': watermark}
        if action == 'open':
            if expiring:
                result['grant_warning'] = 'expires_within_24h'
            route = (home / 'Brain/agent.md').read_text()
            if len(route.encode()) > 1024:
                raise ValueError('Oversize route')
            result['route'] = route
            result['profile'] = {}
            if profile and not data.get('global_only'):
                cards = store.records(home)[0]
                for i in profile:
                    c = cards.get(i)
                    if c and c['category'] == '01' and c['status'] == 'active':
                        result['profile'][i] = clip(c['body'], 240)
                        if len(dump([route, result['profile']]).encode()) > 1024:
                            del result['profile'][i]
                            break
        category = data.get('category')
        if category and category not in GROUPS and (category not in CATS or category in ('01','99')):
            raise ValueError('Invalid category')
        shared_only = data.get('global_only') is True
        include_demoted = action == 'search' and data.get('include_demoted') is True
        index_only = action == 'search' and data.get('index_only') is True
        with search.open_reader(active_db) as reader_conn:
            if index_only:
                offset = int(data.get('offset', 0))
                if offset < 0:
                    raise ValueError('Invalid offset')
                truncated = False
                if offset < 500:
                    query_limit = min(500, offset + 120)
                    docs = search.query(
                        active_db, 'global' if shared_only else scope, text, pending=False,
                        limit=query_limit, briefing=False, today=day,
                        symbol=data.get('symbol'), category=category,
                        include_demoted=include_demoted, conn=reader_conn,
                    )
                    seen = set()
                    deduped = []
                    for c in docs:
                        if c['id'] not in seen:
                            seen.add(c['id'])
                            deduped.append(c)
                    page = deduped[offset:]
                    for idx, c in enumerate(page):
                        clean_title, _ = normalize.strip_display_prefix(c['title'])
                        row = {
                            'id': c['id'],
                            'revision': c['revision'],
                            'group': GROUP_BY_CODE.get(c['category'], '其他'),
                            'subject': c.get('subject', ''),
                            'title': clean_title or c['title'].strip(),
                            'status': _STATUS_LABELS.get(c.get('status', 'active'), c.get('status', 'active')),
                        }
                        if len(dump([row]).encode()) > 512:
                            row['title'] = clip(row['title'], 96)
                            row['subject'] = clip(row['subject'], 64)
                        if len(dump(result['approved'] + [row]).encode()) <= 4096:
                            result['approved'].append(row)
                        else:
                            truncated = True
                            break
                    if not truncated and len(docs) == query_limit and query_limit < 500:
                        truncated = True
                result['index_only'] = True
                result['truncated'] = truncated
                result['next_offset'] = (offset + len(result['approved'])) if truncated else None
            else:
                for channel, budget in [('pending', 1024), ('approved', 2048)]:
                    pending = channel == 'pending'
                    if shared_only and pending:
                        continue
                    seen = set()
                    for c in search.query(active_db, 'global' if shared_only else scope, text, pending=pending,
                                          limit=24, briefing=action == 'open', today=day,
                                          symbol=data.get('symbol'), category=category,
                                          include_demoted=(not pending and include_demoted), conn=reader_conn):
                        group = (c.get('task'), c['subject']) if pending else c['id']
                        if group in seen:
                            continue
                        seen.add(group)
                        row = {k: c[k] for k in ('id', 'scope', 'category', 'revision', 'reason', 'created_at')}
                        row['title'] = display_title(c)
                        row['summary'] = normalize.extract_summary(c['body'], 180)
                        row['sources'] = c.get('sources', [])[:1]
                        if pending:
                            row.update(status='未核实', tool=c['tool'], conflict=c['conflict'],
                                       target=c.get('target'), base=c.get('base'))
                        elif c.get('status', 'active') != 'active':
                            row['status'] = _STATUS_LABELS.get(c['status'], c['status'])
                            for extra in ('demote_reason', 'demoted_at', 'superseded_by'):
                                if c.get(extra):
                                    row[extra] = c[extra]
                        if len(dump([row]).encode()) > 1024:
                            row['summary'] = ''
                            row['title'] = clip(row['title'], 96)
                            row['sources'] = ['详见原文']
                        if len(dump(result[channel]+[row]).encode()) <= budget:
                            result[channel].append(row)
                        if len(result[channel]) == (3 if pending else 5):
                            break
            if not result['approved']:
                result['notice'] = '暂无有效结论'
            marker_doc = read_cache(active_db.with_name('search.json'), {})
            conflict_rows = marker_doc.get('conflicts', ()) if isinstance(marker_doc, dict) else ()
            result['conflicts'] = 0 if shared_only else sum(
                s == scope for s, _, _ in conflict_rows)
            if action == 'open':
                result['project_scope'] = scope
                result['scope_source'] = scope_source or 'default'
                result['global_index'] = []
                result['global_index_truncated'] = False
                include_project_overview = scope != 'global' and not shared_only
                if include_project_overview:
                    result['subjects'] = []
                    result['subjects_truncated'] = False
                    result['project_index'] = []
                    result['project_index_truncated'] = False
                # Make shared knowledge discoverable without sending full bodies or any drafts.
                for doc in search.query(active_db, 'global', '', limit=25, conn=reader_conn, today=day):
                    entry = dict(id=doc['id'], title=display_title(doc), revision=doc['revision'])
                    result['global_index'].append(entry)
                    if len(result['global_index']) > 24 or len(dump(result).encode()) > 6144:
                        result['global_index'].pop()
                        result['global_index_truncated'] = True
                        break
                if include_project_overview:
                    proj_docs = search.scope_active(active_db, scope, today=day, limit=None, conn=reader_conn)
                    all_subjects = sorted({
                        doc.get('subject', '').strip()
                        for doc in proj_docs
                        if doc.get('subject', '').strip()
                    })
                    if len(all_subjects) > 48:
                        result['subjects_truncated'] = True
                    for subj in all_subjects[:48]:
                        result['subjects'].append(subj)
                        if len(dump(result).encode()) > 6144:
                            result['subjects'].pop()
                            result['subjects_truncated'] = True
                            break
                    if len(proj_docs) > 32:
                        result['project_index_truncated'] = True
                    for doc in proj_docs[:32]:
                        clean_title, _ = normalize.strip_display_prefix(doc['title'])
                        entry = {
                            'id': doc['id'],
                            'revision': doc['revision'],
                            'group': GROUP_BY_CODE.get(doc['category'], '其他'),
                            'subject': doc.get('subject', ''),
                            'title': clean_title or doc['title'].strip(),
                        }
                        result['project_index'].append(entry)
                        if len(dump(result).encode()) > 6144:
                            result['project_index'].pop()
                            result['project_index_truncated'] = True
                            break
        return finish(result)

    try:
        return _execute(db, active_ctx)
    except sqlite3.DatabaseError:
        if db != vault_db:
            raise
        recovery_ctx = _check_access(home, require_fresh=True)
        return _execute(store.database(home, force=True, ctx=recovery_ctx), recovery_ctx)
