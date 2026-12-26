"""Receipts bind returned projections, not query intent or the truth of a claim."""
from collections import OrderedDict
import secrets
import threading
import time

from .common import artifact_digest, dump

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


def attach(result, action, data, scope, head, watermark, day, grant_id):
    receipt = dict(version=1, action=action, scope=scope, day=day, head=head,
                   watermark=watermark, global_only=data.get('global_only') is True)
    if action == 'read':
        receipt['offset'] = int(data.get('offset', 0))
        rows = [result] if result['status'] == '已审核' and result['body'] else []
    else:
        rows = [row for row in result['approved'] if row.get('status', '已审核') == '已审核']
    refs = frozenset((row['id'], row['revision']) for row in rows)
    if grant_id and refs:
        receipt['id'] = secrets.token_hex(16)
    receipt['digest'] = '0' * 64
    result['receipt'] = receipt
    if action == 'open':
        while len(dump(result).encode()) > 6144:
            if result.get('project_index'):
                result['project_index'].pop()
                result['project_index_truncated'] = True
            elif result.get('subjects'):
                result['subjects'].pop()
                result['subjects_truncated'] = True
            elif result.get('global_index'):
                result['global_index'].pop()
                result['global_index_truncated'] = True
            else:
                raise ValueError('Receipt exceeds briefing budget')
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
