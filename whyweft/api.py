"""Scoped projections for assistants. Never expose source paths or whole records."""
from datetime import datetime, timedelta, timezone
from . import search, store, vcs
from .common import dump, slug, read, safe, atomic
from .layout import CATS


def clip(value, size):
    return value.encode()[:size].decode('utf-8', errors='ignore')


def call(home, tool, scope, action, data, profile=()):
    slug(scope)
    slug(tool)
    state = vcs._state(home)
    if 'cut' in vcs._trust(home)['devices'].get(state['device'], {'cut': {}}):
        raise ValueError('Revoked device')
    last = read(home / 'Workspace/last-sync.json', {})
    stale = state.get('url') and (not last or
        datetime.now(timezone.utc) - datetime.fromisoformat(last['at']) >= timedelta(hours=24))
    if action == 'submit':
        return store.submit(home, tool, scope, data)
    if action == 'suggest':
        text = safe(data['text'])
        if len(text.encode()) > 2048:
            raise ValueError('Suggestion too large')
        atomic(home / 'Workspace/身份建议' / (store.digest([tool, text]) + '.md'), text)
        return {'status': '仅本人可见'}
    if stale:
        raise ValueError('Sync the vault to refresh expired authorization')
    db = store.database(home)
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
        return dict(id=item['id'], revision=item['revision'], body=piece,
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
        if profile:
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
    for channel, budget in [('pending', 1024), ('approved', 2048)]:
        pending = channel == 'pending'
        if action != "open" and not pending and not text and not data.get('symbol') and not category:
            continue
        seen = set()
        for c in search.query(db, scope, text, pending=pending, limit=24,
                              symbol=data.get('symbol'), category=category):
            group = (c.get('task'), c['subject']) if pending else c['id']
            if group in seen:
                continue
            seen.add(group)
            row = {k: c[k] for k in ('id', 'category', 'revision', 'title', 'reason', 'created_at')}
            row['summary'] = clip(c['body'], 180)
            row['sources'] = c.get('sources', [])[:1]
            if pending:
                row.update(status='未核实', tool=c['tool'], conflict=c['conflict'],
                           target=c.get('target'), base=c.get('base'))
            if pending and len(dump([row]).encode()) > budget:
                row['summary'] = ''
                row['title'] = clip(row['title'], 96)
                row['sources'] = ['详见原提案']
            if len(dump(result[channel]+[row]).encode()) <= budget:
                result[channel].append(row)
            if len(result[channel]) == (3 if pending else 5):
                break
    if not result['approved']:
        result['notice'] = '暂无有效结论'
    result['conflicts'] = sum(s == scope for s, _, _ in read(db.with_name('search.json'))['conflicts'])
    return result
