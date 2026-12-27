"""Receipts bind returned projections, not query intent or the truth of a claim."""
from collections import OrderedDict
import secrets
import threading
import time

from .common import artifact_digest, dump
from .normalize import strip_display_prefix

# Process-local references only. Never cache queries, text, profiles or credentials.
_recent = OrderedDict()
_lock = threading.Lock()
_TTL = 900
_LIMIT = 512


def _digest(result, receipt):
    header = {k: v for k, v in receipt.items() if k not in ('digest', 'id')}
    view = {k: v for k, v in result.items()
            if k not in ('receipt', 'profile', 'route', 'last_sync')}
    return artifact_digest('retrieval', [header, view])


def verify(result):
    """Check a returned projection. A matching hash alone cannot authenticate a broker."""
    receipt = result['receipt']
    action = receipt['action']
    fields = {'version', 'action', 'scope', 'day', 'head', 'watermark', 'global_only', 'digest'}
    if action == 'read':
        fields.add('offset')
        if not {'body', 'id', 'revision', 'status', 'next', 'scope'} <= result.keys():
            return False
    elif action in ('open', 'search'):
        if (not {'approved', 'pending'} <= result.keys() or result['head'] != receipt['head']
                or result['watermark'] != receipt['watermark']):
            return False
    else:
        return False
    return (receipt.keys() - {'id'} == fields and type(receipt['version']) is int
            and receipt['version'] == 1 and receipt['digest'] == _digest(result, receipt))


def _shorten(value, limit):
    raw = value.encode()
    if len(raw) <= limit:
        return value
    return raw[:limit - 3].decode('utf-8', errors='ignore') + '…'


def fit_open(result):
    """Fit the actual wire projection, including any receipt, before binding citations."""
    def fits():
        return len(dump(result).encode()) <= 6144

    if fits():
        return
    project = result.get('project_index', [])
    shared = result.get('global_index', [])
    if project:
        # The first two unfiltered summaries normally cover both scopes.
        del result['approved'][2:]
        for row in result['approved']:
            for key in ('title', 'summary'):
                if key in row:
                    row[key] = _shorten(row[key], 60)
        for row in shared:
            row['title'] = strip_display_prefix(row['title'])[0] or row['title']
        # Subjects are already available per project row. Keep exact IDs, revisions
        # and subjects ahead of repeated text, including for multi-byte titles.
        for limit in (72, 48, 36, 24, 18):
            if fits():
                return
            if limit == 24 and result.get('subjects'):
                result['subjects'].clear()
                result['subjects_truncated'] = True
            for row in project + shared:
                row['title'] = _shorten(row['title'], limit)
        if not fits() and result.get('pending'):
            # Leave revision targets and review status intact. Full metadata is
            # available via search/read, even when both summary slots are busy.
            for row in result['approved'] + result['pending']:
                for field in ('sources', 'reason', 'created_at'):
                    row.pop(field, None)
                if 'title' in row:
                    title = strip_display_prefix(row['title'])[0] or row['title']
                    row['title'] = _shorten(title, 30)
                if 'summary' in row:
                    row['summary'] = _shorten(row['summary'], 36)
            if not fits():
                for row in project + shared:
                    row['title'] = _shorten(row['title'], 15)
    while not fits():
        if result.get('subjects'):
            key = 'subjects'
        # When both lists overflow, reserve roughly four project rows per three
        # shared rows (the directory limits are 32 and 24). Never starve a scope.
        elif shared and (not project or (len(shared) > 1 and 4 * len(shared) >= 3 * len(project))):
            key = 'global_index'
        elif project:
            key = 'project_index'
        else:
            raise ValueError('Briefing exceeds budget')
        result[key].pop()
        result[key + '_truncated'] = True


def attach(result, action, data, scope, head, watermark, day, grant_id):
    receipt = dict(version=1, action=action, scope=scope, day=day, head=head,
                   watermark=watermark, global_only=data.get('global_only') is True)
    if action == 'read':
        receipt['offset'] = int(data.get('offset', 0))
        rows = [result] if result['status'] == '已审核' and result['body'] else []
    else:
        rows = [row for row in result['approved'] if row.get('status', '已审核') == '已审核']
    if grant_id and rows:
        receipt['id'] = secrets.token_hex(16)
    receipt['digest'] = '0' * 64
    result['receipt'] = receipt
    if action == 'open':
        fit_open(result)
        rows = [row for row in rows if row in result['approved']]
    refs = frozenset((row['id'], row['revision']) for row in rows)
    receipt['digest'] = _digest(result, receipt)
    if 'id' in receipt:
        with _lock:
            now = time.monotonic()
            while _recent and (len(_recent) >= _LIMIT or next(iter(_recent.values()))[0] <= now):
                _recent.popitem(last=False)
            _recent[receipt['id']] = (now + _TTL, grant_id, scope, refs, receipt['digest'])
    return result


def citation(handle, grant_id, scope, card_id, revision):
    with _lock:
        entry = _recent.get(handle)
    if (not entry or entry[0] <= time.monotonic() or entry[1:3] != (grant_id, scope)
            or (card_id, revision) not in entry[3]):
        raise ValueError('Unavailable retrieval receipt')
    return entry[4]
