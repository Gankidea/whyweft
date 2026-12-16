"""Scoped projections for assistants. Never expose source paths or whole records."""
from datetime import datetime, timedelta, timezone
from . import search, store, vcs
from .common import dump, slug, read, safe, atomic
from .layout import CATS


STALE_SYNC_ERROR = 'Sync the vault to refresh expired authorization'


def clip(value, size):
    return value.encode()[:size].decode('utf-8', errors='ignore')


def check_read_access(home):
    state = vcs._state(home)
    if 'cut' in vcs._trust(home)['devices'].get(state['device'], {'cut': {}}):
        raise ValueError('Revoked device')
    last = read(home / 'Workspace/last-sync.json', {})
    at = last.get('at')
    stale = bool(state.get('url')) and (not at or
        datetime.now(timezone.utc) - datetime.fromisoformat(at) >= timedelta(hours=24))
    if stale:
        raise ValueError(STALE_SYNC_ERROR)
    return last


def call(home, tool, scope, action, data, profile=(), *, db=None):
    slug(scope)
    slug(tool)
    state = vcs._state(home)
    if 'cut' in vcs._trust(home)['devices'].get(state['device'], {'cut': {}}):
        raise ValueError('Revoked device')
    last = read(home / 'Workspace/last-sync.json', {})
    at = last.get('at')
    stale = bool(state.get('url')) and (not at or
        datetime.now(timezone.utc) - datetime.fromisoformat(at) >= timedelta(hours=24))
    if action == 'submit':
        return store.submit(home, tool, scope, data)
    if action == 'suggest':
        text = safe(data['text'])
        if len(text.encode()) > 2048:
            raise ValueError('Suggestion too large')
        atomic(home / 'Workspace/身份建议' / (store.digest([tool, text]) + '.md'), text)
        return {'status': '仅本人可见'}
    if stale:
        raise ValueError(STALE_SYNC_ERROR)
    db = db or store.database(home)
    if action == 'mark':
        return {'counted': search.mark(db, scope, slug(data['id']), int(data['revision']),
                                       slug(data['task']))}
    if action == 'read':
        item = search.get(db, scope, slug(data['id']), int(data['revision']))
        if not item:
            raise ValueError('No available version')
        start = int(data.get('offset', 0))
        if start < 0:
            raise ValueError('Invalid offset')
        piece = clip(item['body'][start:], 2048)
        return dict(id=item['id'], scope=item['scope'], revision=item['revision'], body=piece,
                    status='未核实' if item.get('pending') else '已审核',
                    tool=item.get('tool'), sources=item.get('sources', [])[:2],
                    next=start+len(piece) if start+len(piece)<len(item['body']) else None)
    if action not in ('open', 'search'):
        raise ValueError('Unsupported action')
    text = data.get('text', '')
    result = {'head': vcs.head(home), 'approved': [], 'pending': [],
              'last_sync': last.get('at'), 'watermark': vcs.stamp(home)}
    if action == 'open':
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
    if category and (category not in CATS or category in ('01','99')):
        raise ValueError('Invalid category')
    shared_only = data.get('global_only') is True
    for channel, budget in [('pending', 1024), ('approved', 2048)]:
        pending = channel == 'pending'
        if shared_only and pending:
            continue
        seen = set()
        for c in search.query(db, 'global' if shared_only else scope, text, pending=pending,
                              limit=24, briefing=action == 'open',
                              symbol=data.get('symbol'), category=category):
            group = (c.get('task'), c['subject']) if pending else c['id']
            if group in seen:
                continue
            seen.add(group)
            row = {k: c[k] for k in ('id', 'scope', 'category', 'revision', 'title', 'reason', 'created_at')}
            row['summary'] = clip(c['body'], 180)
            row['sources'] = c.get('sources', [])[:1]
            if pending:
                row.update(status='未核实', tool=c['tool'], conflict=c['conflict'],
                           target=c.get('target'), base=c.get('base'))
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
    result['conflicts'] = 0 if shared_only else sum(
        s == scope for s, _, _ in read(db.with_name('search.json'))['conflicts'])
    if action == 'open':
        result['project_scope'] = scope
        result['global_index'] = []
        result['global_index_truncated'] = False
        # Make shared knowledge discoverable without sending full bodies or any drafts.
        for doc in search.query(db, 'global', '', limit=25):
            entry = {k: doc[k] for k in ('id', 'title', 'revision')}
            result['global_index'].append(entry)
            if len(result['global_index']) > 24 or len(dump(result).encode()) > 6144:
                result['global_index'].pop()
                result['global_index_truncated'] = True
                break
    return result
