"""Owner-side mobile receipts. Only the host supplies the existing approval command."""
from datetime import datetime, timezone
from pathlib import Path
import re
import subprocess

from . import api, store, vcs
from .common import atomic, dump, locked, read


def pending_rows(pending):
    fields = ('id', 'tool', 'scope', 'stage', 'title', 'created_at', 'category', 'tier',
              'subject', 'body', 'sources', 'conflict', 'target', 'base', 'depends_on', 'derived_from')
    rows = sorted(pending.values(), key=lambda e: e['created_at'])
    return [{'sources': [], 'derived_from': []} | {k: e[k] for k in fields if k in e} for e in rows]


def _publish(root, pending):
    index = []
    for row in pending_rows(pending):
        body = row['body']
        item = {k: row[k] for k in ('id', 'tool', 'scope', 'stage', 'title', 'created_at', 'conflict')}
        item['summary'] = body[:200] + ('…' if len(body) > 200 else '')
        index.append(item)
        atomic(root / 'proposals' / (row['id'] + '.json'), dump(row))
    for old in (root / 'proposals').glob('*.json'):
        if old.stem not in pending:
            old.unlink()
    atomic(root / 'queue.json', dump(dict(pending=index,
           status_query='查结果用新请求名，action 填 status，ids 填原提案 ID。逐项核对 results，勿重发批准。')))


def _result(home, pid, snapshot, synced, attempted):
    cards, _, decisions, events, pending, held = snapshot
    row = {'id': pid}

    def result(status, effective, detail):
        return dict(row, status=status, effective=effective, detail=detail)

    if pid in pending:
        return result('pending', False, '仍待审，未确认签署。请先查状态，勿重复批准' if attempted else '待审')
    if pid in held:
        return result('held', False, '已隔离，需本人复核')
    action = decisions.get(pid, {}).get('action')
    if action == 'reject':
        return result('rejected', False, '已驳回')
    if action != 'approve':
        return result('unknown', None, '未找到审核记录，不能判断是否生效')

    row.update(decision='approve', already_approved=not attempted)
    event = events.get(pid)
    if not event:
        return result('unverified', None, '已批准，原提案暂不可核验')
    target = event.get('target')
    cid = target or 'c_' + store.digest(pid)[:28]
    revision = event['base'] + 1 if target else 1
    row.update(card_id=cid, revision=revision)
    card = cards.get(cid)
    if not card or card['status'] == 'missing':
        return result('unverified', None, '已批准，正式记录暂不可核验')
    if card['status'] == 'revoked':
        return result('revoked', False, '已批准，后被撤回')
    if card['status'] == 'archived':
        return result('archived', False, '已归档，不参与检索')
    if card['revision'] != revision or card.get('source_event') != pid:
        return result('superseded', False, '曾批准，已由其他版本取代')
    if not synced:
        return result('sync_pending', None, '已批准，当前主线同步尚未确认。只查状态，勿重复批准')
    try:
        # Use the same version, expiry, device and dependency checks as an assistant.
        doc = api.call(home, event['tool'], event['scope'], 'read', dict(id=cid, revision=revision))
    except ValueError as exc:
        if str(exc) == 'No available version':
            return result('inactive', False, '已批准，当前版本因期限或依赖失效不可用')
        return result('unverified', None, '已批准，暂时无法确认可读性')
    if doc['status'] != '已审核':
        return result('unverified', None, '未确认正式版本')
    return result('approved', True, '已批准并生效' if attempted else '此前已批准，当前仍生效')


def _requests(root):
    for path in sorted((root / 'inbox').glob('*.json')):
        out = root / 'outbox' / path.name
        if path.name.startswith('.') or out.exists():
            continue
        try:
            cmd = read(path)
        except ValueError:
            cmd = None
        ids = cmd.get('ids') if isinstance(cmd, dict) else None
        if (not isinstance(ids, list) or not ids or cmd.get('action') not in ('approve', 'status')
                or not all(isinstance(i, str) and re.fullmatch('p_[0-9a-f]{32}', i) for i in ids)):
            atomic(out, dump(dict(status='error', detail='请求需要 approve 或 status 和完整提案 ID')))
            continue
        yield out, cmd['action'], list(dict.fromkeys(ids))


def process(home, root, approve):
    """Run one bridge checkout. Existing receipts never authorize another signature."""
    for name in ('inbox', 'outbox', 'proposals'):
        folder = root / name
        if folder.is_symlink():
            raise ValueError('Unexpected bridge directory link')
        folder.mkdir(exist_ok=True)
    requests = list(_requests(root))
    attempted: dict[str, Path] = {}
    blocked = set()
    for out, action, ids in requests:
        if action != 'approve':
            continue
        with locked(home):
            _, _, decisions, _, pending, _ = store.snapshot(home)
        # Only earlier approvals may be skipped when resuming a batch.
        if any(i not in pending and decisions.get(i, {}).get('action') != 'approve' for i in ids):
            blocked.add(out)
            continue
        batch = [i for i in ids if i in pending and i not in attempted]
        if batch:
            attempted.update(dict.fromkeys(batch, out))
            try:
                approve(batch)
            except (OSError, subprocess.SubprocessError):
                # The helper may have signed only a prefix or lost its response.
                pass

    with locked(home):
        snapshot = store.snapshot(home)
        pending = snapshot[4]
        _publish(root, pending)
        if not requests:
            return
        last = read(home / 'Workspace/last-sync.json', {})
        synced = not vcs._state(home).get('url') or last.get('main') == vcs.head(home)
        checked = datetime.now(timezone.utc).isoformat()
        for out, action, ids in requests:
            rows = [_result(home, i, snapshot, synced, attempted.get(i) == out) for i in ids]
            if out in blocked:
                for row in rows:
                    if row['status'] == 'pending':
                        row['detail'] = '同批存在无法批准的提案，本请求未执行。请单独复核待审项'
            states = {r['status'] for r in rows}
            status = states.pop() if len(states) == 1 else 'partial'
            atomic(out, dump(dict(status=status, action=action, ids=ids, results=rows,
                                  remaining=len(pending), checked_at=checked,
                                  detail='；'.join(r['id'] + ' ' + r['detail'] for r in rows))))
