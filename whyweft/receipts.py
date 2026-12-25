"""Owner-side mobile receipts. Only the host supplies the existing approval/rejection command."""
from datetime import datetime, timezone
import os
from pathlib import Path
import re
import subprocess

from . import api, normalize, store, vcs
from .common import atomic, dump, locked, read, read_cache

_MAX_INBOX_BYTES = 1_048_576


def pending_rows(pending):
    fields = ('id', 'tool', 'scope', 'stage', 'title', 'created_at', 'category', 'tier',
              'subject', 'body', 'sources', 'conflict', 'target', 'base', 'depends_on', 'derived_from')
    rows = sorted(pending.values(), key=lambda e: e['created_at'])
    out = []
    for e in rows:
        row = {'sources': [], 'derived_from': []} | {k: e[k] for k in fields if k in e}
        fw = normalize.format_warnings(e)
        if fw:
            row['format_warnings'] = fw
        out.append(row)
    return out


def _publish(root, pending):
    index = []
    for row in pending_rows(pending):
        body = row['body']
        item = {k: row[k] for k in ('id', 'tool', 'scope', 'stage', 'title', 'created_at', 'conflict')}
        for extra in ('target', 'base', 'format_warnings'):
            if extra in row:
                item[extra] = row[extra]
        item['summary'] = body[:200] + ('…' if len(body) > 200 else '')
        index.append(item)
        atomic(root / 'proposals' / (row['id'] + '.json'), dump(row))
    for old in (root / 'proposals').glob('*.json'):
        if old.stem not in pending and (old.is_symlink() or old.is_file()):
            old.unlink()
    atomic(root / 'queue.json', dump(dict(pending=index,
           status_query='查结果用新请求名，action 填 status，ids 填原提案 ID。逐项核对 results，勿重发批准或驳回。')))


def _validate_root(home, root):
    home_dir = Path(home).expanduser().resolve()
    bridge_dir = Path(root).expanduser()
    if bridge_dir.is_symlink():
        raise ValueError('Unexpected bridge directory link')
    resolved = bridge_dir.resolve()
    if resolved == home_dir or resolved.is_relative_to(home_dir):
        raise ValueError('Use an external bridge directory outside the vault')
    bridge_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    for name in ('inbox', 'outbox', 'proposals'):
        folder = bridge_dir / name
        if folder.is_symlink():
            raise ValueError('Unexpected bridge directory link')
        folder.mkdir(exist_ok=True, mode=0o700)
    return bridge_dir


def _result(home, pid, snapshot, synced, attempted_action=None, *, db=None):
    cards, _, decisions, events, pending, held = snapshot
    row = {'id': pid}

    def result(status, effective, detail):
        return dict(row, status=status, effective=effective, detail=detail)

    if pid in pending:
        if attempted_action == 'approve':
            detail = '仍待审，未确认签署。请先查状态，勿重复批准'
        elif attempted_action == 'reject':
            detail = '仍待审，未确认驳回签署。请先查状态，勿重复驳回'
        else:
            detail = '待审'
        return result('pending', False, detail)
    if pid in held:
        held_event = held[pid]
        reason = held_event.get('hold')
        if reason:
            row['hold'] = reason
        for extra in ('target', 'base'):
            if extra in held_event:
                row[extra] = held_event[extra]
        if reason == 'stale target':
            detail = '已隔离（目标版本已变化，原修订基线过期），需本人复核'
        else:
            detail = '已隔离，需本人复核'
        return result('held', False, detail)
    action = decisions.get(pid, {}).get('action')
    if action == 'reject':
        row.update(decision='reject', already_rejected=attempted_action != 'reject')
        if not synced:
            return result('sync_pending', None, '已驳回，当前主线同步尚未确认。只查状态，勿重复驳回')
        return result('rejected', False, '已驳回' if attempted_action == 'reject' else '此前已驳回')
    if action != 'approve':
        return result('unknown', None, '未找到审核记录，不能判断是否生效')

    row.update(decision='approve', already_approved=attempted_action != 'approve')
    event = events.get(pid)
    if not event:
        return result('unverified', None, '已批准，原提案暂不可核验')
    target = event.get('target')
    cid = target or 'c_' + store.digest(pid)[:28]
    if target:
        base = event.get('base')
        if type(base) is not int or base < 1:
            return result('unverified', None, '已批准，原修订基线版本暂不可核验')
        revision = base + 1
    else:
        revision = 1
    row.update(card_id=cid, revision=revision)
    card = cards.get(cid)
    if not card or card['status'] == 'missing':
        return result('unverified', None, '已批准，正式记录暂不可核验')
    if card['status'] == 'revoked':
        return result('revoked', False, '已批准，后被撤回')
    if card['status'] == 'demoted':
        if card.get('demote_reason'):
            row['demote_reason'] = card['demote_reason']
        return result('demoted', False, '已降级，不再参与常规检索')
    if card['status'] == 'superseded':
        if card.get('superseded_by'):
            row['superseded_by'] = card['superseded_by']
        detail = (f"已被新卡 {card['superseded_by']} 替代"
                  if card.get('superseded_by') else '已被其他卡片替代')
        return result('superseded', False, detail)
    if card['status'] == 'archived':
        return result('archived', False, '已归档，不参与检索')
    if card['revision'] != revision or card.get('source_event') != pid:
        return result('superseded', False, '曾批准，已由其他版本取代')
    if not synced:
        return result('sync_pending', None, '已批准，当前主线同步尚未确认。只查状态，勿重复批准')
    try:
        # Use the same version, expiry, device and dependency checks as an assistant.
        doc = api.call(home, event['tool'], event['scope'], 'read', dict(id=cid, revision=revision), db=db)
    except ValueError as exc:
        if str(exc) == 'No available version':
            return result('inactive', False, '已批准，当前版本因期限或依赖失效不可用')
        if str(exc) == api.STALE_SYNC_ERROR:
            return result('stale_sync', None,
                          '已批准，但远端同步已超过 24 小时，授权需刷新。请先同步后再用 status 查证，勿重复批准')
        return result('unverified', None, '已批准，暂时无法确认可读性')
    if doc['status'] != '已审核':
        return result('unverified', None, '未确认正式版本')
    return result('approved', True, '已批准并生效' if attempted_action == 'approve' else '此前已批准，当前仍生效')


def _requests(root, enabled, read_only):
    requests, deferred, errors = [], [], []
    for path in sorted((root / 'inbox').glob('*.json')):
        out = root / 'outbox' / path.name
        if path.name.startswith('.') or out.exists() or out.is_symlink():
            continue
        if path.is_symlink() or not path.is_file():
            atomic(out, dump(dict(status='error', detail='入箱请求文件类型无效，需为普通 UTF-8 JSON 文件')))
            errors.append(path.name)
            continue
        try:
            if path.stat().st_size > _MAX_INBOX_BYTES:
                raise ValueError('Inbox request too large')
            cmd = read(path)
        except (UnicodeDecodeError, ValueError, OSError, RecursionError):
            atomic(out, dump(dict(status='error', detail='入箱请求文件不可读、非 UTF-8 编码或 JSON 格式无效')))
            errors.append(path.name)
            continue
        ids = cmd.get('ids') if isinstance(cmd, dict) else None
        action = cmd.get('action') if isinstance(cmd, dict) else None
        if (not isinstance(ids, list) or not ids or action not in ('approve', 'reject', 'status')
                or not all(isinstance(i, str) and re.fullmatch('p_[0-9a-f]{32}', i) for i in ids)):
            atomic(out, dump(dict(status='error', detail='请求需要 approve、reject 或 status 和完整提案 ID')))
            errors.append(path.name)
            continue
        unique = list(dict.fromkeys(ids))
        if action in ('approve', 'reject') and not enabled[action]:
            if read_only:
                deferred.append(dict(file=path.name, action=action, ids=unique))
            else:
                atomic(out, dump(dict(status='error', action=action, ids=unique,
                                      detail=f'当前审核桥未启用 {action} 动作')))
                errors.append(path.name)
            continue
        requests.append((out, action, unique))
    return requests, deferred, errors


def _finalize(home, root, emittable, attempted, blocked):
    processed = []
    with locked(home):
        snapshot = store.snapshot(home)
        pending = snapshot[4]
        _publish(root, pending)
        if emittable:
            try:
                last = read_cache(home / 'Workspace/last-sync.json', {})
            except (ValueError, OSError):
                last = {}
            if not isinstance(last, dict):
                last = {}
            synced = not vcs._state(home).get('url') or last.get('main') == vcs.head(home)
            db = None
            if synced:
                try:
                    db = store.database(home)
                except ValueError:
                    db = None
            checked = datetime.now(timezone.utc).isoformat()
            for out, action, ids in emittable:
                rows = [
                    _result(
                        home, i, snapshot, synced,
                        attempted[i][0] if i in attempted and attempted[i][1] == out else None,
                        db=db,
                    )
                    for i in ids
                ]
                if out in blocked:
                    label = '驳回' if action == 'reject' else '批准'
                    for row in rows:
                        if row['status'] == 'pending':
                            row['detail'] = f'同批存在无法{label}的提案，本请求未执行。请单独复核待审项'
                states = {r['status'] for r in rows}
                status = states.pop() if len(states) == 1 else 'partial'
                atomic(out, dump(dict(status=status, action=action, ids=ids, results=rows,
                                      remaining=len(pending), checked_at=checked,
                                      detail='；'.join(r['id'] + ' ' + r['detail'] for r in rows))))
                processed.append(dict(file=out.name, action=action, status=status))
    return len(pending), processed


def process(home, root, approve=None, reject=None):
    """Run one bridge checkout. Existing receipts never authorize another signature."""
    for handler in (approve, reject):
        if handler is not None and not callable(handler):
            raise ValueError('Bridge action handler must be callable')
    root = _validate_root(home, root)
    handlers = {'approve': approve, 'reject': reject}
    enabled = {k: v is not None for k, v in handlers.items()}
    read_only = not any(enabled.values())
    requests, deferred, errors = _requests(root, enabled, read_only)
    emittable: list[tuple[Path, str, list[str]]] = []
    attempted: dict[str, tuple[str, Path]] = {}
    blocked: set[Path] = set()
    try:
        for out, action, ids in requests:
            emittable.append((out, action, ids))
            if action == 'status':
                continue
            with locked(home):
                _, _, decisions, _, pending, _ = store.snapshot(home)
            # Only earlier decisions of the same action may be skipped when resuming a batch.
            if any(i not in pending and decisions.get(i, {}).get('action') != action for i in ids):
                blocked.add(out)
                continue
            if any(i in attempted and attempted[i][0] != action for i in ids):
                blocked.add(out)
                continue
            batch = [i for i in ids if i in pending and i not in attempted]
            if batch:
                for i in batch:
                    attempted[i] = (action, out)
                try:
                    handlers[action](batch)
                except (OSError, subprocess.SubprocessError):
                    # The helper may have signed only a prefix or lost its response.
                    pass
    except BaseException as exc:
        try:
            _finalize(home, root, emittable, attempted, blocked)
        except Exception as fin_exc:
            exc.add_note('receipt finalize failed: ' + type(fin_exc).__name__)
        raise

    pending_count, processed = _finalize(home, root, emittable, attempted, blocked)
    mode = 'read-only' if read_only else '+'.join(k for k in ('approve', 'reject') if enabled[k])
    return dict(mode=mode, pending=pending_count, processed=processed, deferred=deferred, errors=errors)


def _owner_apply(home, action):
    def apply_batch(ids):
        for pid in ids:
            try:
                with locked(home):
                    store.decide(home, pid, action)
                    if vcs._state(home).get('url'):
                        store.synchronize(home)
            except (ValueError, OSError, subprocess.SubprocessError):
                break
    return apply_batch


def _bridge_cli(home, args):
    applied = set(args.apply or ())
    if applied:
        key = os.environ.get('WHYWEFT_OWNER_KEY')
        if not key or Path(key).is_symlink() or not Path(key).is_file():
            raise ValueError('Owner key required')
        with locked(home):
            vcs.require_owner(home)
    return process(
        home,
        args.root,
        approve=_owner_apply(home, 'approve') if 'approve' in applied else None,
        reject=_owner_apply(home, 'reject') if 'reject' in applied else None,
    )


def commands(subparsers):
    p = subparsers.add_parser(
        'review-bridge',
        help='Owner-only review bridge: read-only queue/status by default; opt-in --apply to sign',
    )
    p.add_argument('root', type=Path, help='External bridge directory outside the vault')
    p.add_argument('--apply', nargs='+', choices=('approve', 'reject'),
                   help='Explicitly enable owner-signed approve and/or reject for verified inbox requests')
    p.set_defaults(handler=_bridge_cli, unlocked=True)
