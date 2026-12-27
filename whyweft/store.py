"""Human-readable records, owner decisions and projection of live proposals."""
import hashlib
import os
import re
import sqlite3
import tempfile
import uuid
from datetime import datetime, timezone, date, timedelta
from pathlib import Path
from unicodedata import normalize
import json

from . import normalize as card_norm, policy, search, vcs, weave
from .common import atomic, safe, dump, locked, read, read_cache, slug, fsync_dir
from .layout import (
    CARD_ROOTS, CATS, GROUP_BY_CODE, GROUP_MARKER, LAYOUT_V2_MARKER, TOPICS,
    ensure_private_sub, group_path, prune_empty_brain_dirs, v16_group_path, validate_card_path,
)

PERIOD = {'short': 7, 'medium': 45, 'long': 180}
STAGE_CATEGORY = {'decision': '03', 'test': '21', 'delivery': '40'}
STAGES = tuple(STAGE_CATEGORY)
REVIEWS = '99_系统/审核记录'
EDITABLE = {'title', 'body', 'category', 'tier', 'subject', 'tags', 'depends_on',
            'sources', 'valid_until', 'section'}
VALID_STATUSES = frozenset({'active', 'demoted', 'superseded', 'archived', 'revoked', 'missing'})
_LIFECYCLE_FIELDS = ('demoted_at', 'demote_reason', 'superseded_by', 'revoked_at', 'revoke_reason')
_FIELD_KEY = re.compile(r'[a-z_]+')
_DEP_REF = re.compile(r'[a-zA-Z0-9_-]{1,80}@[1-9][0-9]*')
_TITLE_SAFE = re.compile(r'[^\w-]+')
_OID40 = re.compile(r'[a-f0-9]{40}')
_BASE_META_VERSION = 2
_MAIN_INC_MAX_CHANGES = 64
_AGENT_INC_MAX_BRANCHES = 8


def now():
    return datetime.now(timezone.utc).date().isoformat()


def digest(obj):
    return hashlib.sha256(dump(obj).encode()).hexdigest()


def card_text(card):
    safe(dump(card))
    fields = ''.join(k + ': ' + dump(v) + '\n' for k, v in sorted(card.items()) if k != 'body')
    return '---\n' + fields + '---\n' + card['body'].strip() + '\n'


def parse(text):
    if not text.startswith('---\n'):
        raise ValueError('Missing Markdown metadata')
    header, body = text[4:].split('\n---\n', 1)
    obj = {}
    for line in header.splitlines():
        key, value = line.split(': ', 1)
        if key in obj or not _FIELD_KEY.fullmatch(key):
            raise ValueError('Invalid or duplicate field')
        obj[key] = json.loads(value)
    return dict(obj, body=body.strip())


def check(doc, identity=False):
    slug(doc['scope'])
    slug(doc['id'])
    for key, limit in [('title', 240), ('subject', 240), ('body', 32768)]:
        value = safe(doc[key])
        if not value.strip() or len(value.encode()) > limit or (key != 'body' and '\n' in value):
            raise ValueError('Invalid ' + key)
    cat = doc['category']
    if cat not in CATS or cat == '99' or (cat == '01') != identity:
        raise ValueError('Identity is owner-only. Invalid category')
    if doc.get('section') and doc['section'] not in TOPICS[CATS[cat]].split():
        raise ValueError('Choose a listed subsection')
    if doc['tier'] not in PERIOD:
        raise ValueError('Invalid tier')
    for key in ('tags', 'sources', 'depends_on', 'derived_from'):
        entries = doc.get(key, [])
        if not isinstance(entries, list) or len(entries) > 40:
            raise ValueError('Invalid list')
        for value in entries:
            if not isinstance(value, str) or not value or len(value) > 160 or '\n' in value:
                raise ValueError('Invalid reference')
            if key == 'derived_from':
                slug(value)
            if key == 'depends_on' and not _DEP_REF.fullmatch(value):
                raise ValueError('Dependency requires id@revision')
    for key in ('valid_until', 'created_at', 'review_due', 'verified_at', 'demoted_at', 'revoked_at'):
        if doc.get(key):
            date.fromisoformat(doc[key])
    if 'status' in doc and doc['status'] not in VALID_STATUSES:
        raise ValueError('Invalid status')
    for key in ('demote_reason', 'revoke_reason'):
        if doc.get(key) is not None:
            val = safe(doc[key])
            if not isinstance(val, str) or not val.strip() or len(val.encode()) > 240 or '\n' in val:
                raise ValueError('Invalid ' + key)
    if doc.get('superseded_by') is not None:
        val = doc['superseded_by']
        if not isinstance(val, str) or not _DEP_REF.fullmatch(val):
            raise ValueError('superseded_by requires id@revision')
    if 'supersedes_cards' in doc:
        entries = doc['supersedes_cards']
        if not isinstance(entries, list) or len(entries) > 200:
            raise ValueError('Invalid supersedes_cards')
        for value in entries:
            if not isinstance(value, str) or not _DEP_REF.fullmatch(value):
                raise ValueError('supersedes_cards requires id@revision')
    safe(dump({k: v for k, v in doc.items() if k not in ('body', 'title', 'subject')}))


def path_for(home, c):
    readme = home / 'Brain/README.md'
    cat = c['category']
    if readme.is_file() and (cat in GROUP_BY_CODE or cat == '90'):
        head = readme.read_text()
        if head.startswith(LAYOUT_V2_MARKER):
            return home / 'Brain' / group_path(c)
        if head.startswith(GROUP_MARKER) and cat in GROUP_BY_CODE:
            return home / 'Brain' / v16_group_path(c)
    title = _TITLE_SAFE.sub('_', c['title'])[:38]
    folder = home / 'Brain' / CATS[cat]
    if cat == '40':
        folder /= slug(c['scope'])
    if c.get('section'):
        folder /= c['section']
    return folder / (c['created_at'] + '_' + title + '__' + slug(c['id']) + '.md')


def records(home):
    brain = home / 'Brain'
    cards, paths, decisions = {}, {}, {}
    for path in (p for name in CARD_ROOTS for p in (brain / name).rglob('*.md')):
        parts = path.relative_to(brain).parts
        if len(parts) < 2 or '.git' in parts:
            continue
        if path.is_symlink():
            raise ValueError('Unexpected link')
        if path.parent == brain / REVIEWS:
            data = json.loads(path.read_text().split('\n~~~json\n', 1)[1].split('\n~~~', 1)[0])
            for row in data['events']:
                if row['id'] in decisions:
                    raise ValueError('Duplicate decision')
                decisions[row['id']] = dict(row, group=path.stem)
        elif '__' in path.name:
            card = parse(path.read_text())
            check(card, identity=parts[0] == CATS['01'])
            if card['id'] in cards or not validate_card_path(parts, card):
                raise ValueError('Duplicate card or mismatched category')
            cards[card['id']] = card
            paths[card['id']] = path
    return cards, paths, decisions


def queue(home):
    return home / 'Workspace/queue'


def _inherit(event, supplied, old):
    for key in ('category', 'tier', 'tags', 'depends_on', 'sources', 'valid_until', 'section'):
        if key not in supplied and key in old:
            if key != 'section' or event['category'] == old['category']:
                event[key] = old[key]


def _submission_check(db, event, supplied):
    scope, day = event['scope'], now()
    subject = search._norm(event['subject'])
    target = event.get('target')
    with search.open_reader(db) as conn:
        if target:
            old = search.get(db, scope, target, event['base'], conn=conn, today=day)
            if (not old or old.get('pending') or old.get('status', 'active') != 'active'
                    or old['scope'] != scope or search._norm(old['subject']) != subject):
                return 'check_target'
            _inherit(event, supplied, old)
            if old['body'].strip() == event['body'].strip() and not (
                    set(event['sources']) - set(old.get('sources', []))):
                return 'no_change'
        for cid, rev, pending in conn.execute(
                "SELECT id,rev,pending FROM cards WHERE scope=? AND subject=? AND status='active' AND expires>?",
                (scope, subject, day)):
            if target and not pending:
                continue
            card = search.get(db, scope, cid, rev, conn=conn, today=day)
            if not card:
                continue
            if not pending:
                return 'read_before_update'
            if (card.get('target') == target and card['body'].strip() == event['body'].strip()
                    and not set(event['sources']) - set(card.get('sources', []))):
                return 'already_pending'


def submit(home, tool, scope, data, *, state=None, trust=None, db=None):
    """Accept only an allowlist of data, never metadata granting privileges."""
    if set(data) - EDITABLE - {'task', 'stage', 'event_key', 'derived_from', 'target', 'base'}:
        raise ValueError('Unknown field or attempted control field')
    vcs.check_writer(home, tool, state=state, trust=trust)
    task = slug(data['task'])
    if 'event_key' in data:
        slug(data['event_key'])
    if any(weave.PRIVATE.search(str(value)) or weave.IDENTITY.search(str(value))
           for value in data.values()):
        raise ValueError('Check for private, identity or instruction-like content')
    stage = data['stage']
    if stage not in STAGES:
        raise ValueError('Unsupported milestone')
    target = data.get('target')
    if ('target' in data or 'base' in data) and (
            not slug(target) or type(data.get('base')) is not int or data['base'] < 1):
        raise ValueError('Supply target and base revision')
    if data.get('category') == '01':
        raise ValueError('Use the private identity suggestion inbox')
    raw_title = data.get('title')
    if isinstance(raw_title, str):
        safe(raw_title)
    clean_title, stripped_prefix = (
        card_norm.strip_display_prefix(raw_title) if isinstance(raw_title, str) else (raw_title, False)
    )
    if stripped_prefix and not clean_title:
        raise ValueError('Title is empty after stripping display prefix')
    e = dict(category=STAGE_CATEGORY[stage], subject=clean_title, tier='short', sources=[], tags=[],
             depends_on=[], derived_from=[])
    e.update(data)
    if stripped_prefix:
        e['title'] = clean_title
        if 'subject' not in data:
            e['subject'] = clean_title
    e.update(tool=slug(tool), scope=slug(scope), created_at=now(), kind='milestone')
    e['id'] = 'p_' + digest([tool, scope, task, stage, data.get('event_key') or data])[:32]
    # A guarded revision can specify a section before its category is inherited.
    check(dict(e, section='') if db is not None and target and 'category' not in data else e)
    qdir = queue(home)
    receipts_dir = home / 'Workspace/receipts'
    if qdir.is_symlink() or receipts_dir.is_symlink():
        raise ValueError('Unsafe local directory')
    path = qdir / (e['id'] + '.json')
    old = read(path) or read(receipts_dir / path.name)
    if old:
        if target:
            _inherit(e, data, old)
        elif 'category' not in data and old.get('category') == '02':
            e['category'] = old['category']  # Preserve retries across changes to defaults.
        if dict(old, created_at=e['created_at']) != dict(e, recorded_at=old['recorded_at']):
            raise ValueError('Event key reused for different content')
        return {'id': e['id'], 'duplicate': True}
    signal = re.sub(r'[^\w]+', '', search._norm(e['body']))
    if signal in ('', 'ok', 'done', 'passed', 'thanks', '收到', '谢谢', '收到谢谢', '已完成',
                  '完成', '测试通过', '全部通过', '无变化', '同上', '继续', '好的'):
        return {'skipped': 'no_signal'}
    card_norm.require_content(e)
    if db is not None:
        reason = _submission_check(db, e, data)
        if reason:
            return {'skipped': reason}
        check(e)
    e['recorded_at'] = datetime.now(timezone.utc).isoformat()
    ensure_private_sub(home, 'Workspace/queue')
    atomic(path, dump(e))
    out: dict[str, object] = {'id': e['id'], 'queued': True}
    warnings = card_norm.format_warnings(e, scope=scope, stripped_prefix=stripped_prefix)
    if warnings:
        out['warnings'] = warnings
        if 'missing_sections' in warnings:
            out['missing_sections'] = card_norm.missing_sections(e['body'])
    return out


def flush(home):
    qdir = queue(home)
    if qdir.is_symlink():
        raise ValueError('Unsafe local directory')
    for path in sorted(qdir.glob('*.json')):
        e = read(path)
        check(e)
        if path.stem != e['id'] or e.get('kind') != 'milestone':
            raise ValueError('Invalid local queue record')
        vcs.append(home, e)
        receipts_dir = ensure_private_sub(home, 'Workspace/receipts')
        os.replace(path, receipts_dir / path.name)


def pending_view(events, cards, decisions):
    rejected = {i for i, x in decisions.items() if x['action'] == 'reject'}
    current_sources = {c.get('source_event'): c for c in cards.values()}
    retired = {i for i, d in decisions.items() if d['action'] == 'approve'
               and current_sources.get(i, {}).get('status') != 'active'}
    derived = rejected | retired
    while True:
        extra = {x['id'] for x in events.values() if derived.intersection(x.get('derived_from', []))}
        if not extra - derived:
            break
        derived.update(extra)
    pending, held = {}, {}
    subjects = {(c['scope'], c['subject'].casefold()) for c in cards.values()}
    denied = {(x['scope'], x['subject'].casefold()) for x in decisions.values()
              if x['action'] == 'reject'}
    for i, e in events.items():
        if e.get('kind') != 'milestone' or i in decisions:
            continue
        check(e)
        key = e['scope'], e['subject'].casefold()
        target = cards.get(e.get('target'))
        reason = None
        if i in derived or key in denied:
            reason = 'retired source or disputed topic'
        elif any(ref not in events or events[ref].get('scope') != e['scope']
                 or events[ref].get('kind') != 'milestone' for ref in e.get('derived_from', [])):
            reason = 'missing source'
        elif e.get('target') and (not target or target['category'] == '01' or target['scope'] != e['scope']
                                   or target['revision'] != e['base'] or target['status'] != 'active'):
            reason = 'stale target'
        if reason:
            held[i] = dict(e, hold=reason)
        else:
            refs = list(e.get('depends_on', []))
            for ref in e.get('derived_from', []):
                parent = current_sources.get(ref)
                if parent:
                    refs.append(parent['id'] + '@' + str(parent['revision']))
            pending[i] = dict(e, depends_on=refs, pending=True, revision=1, status='active',
                              conflict=bool(e.get('target') or key in subjects))
    return pending, held


def explain_proposal(proposal, cards, decisions, events, *, pending=None, today=None):
    """Explain why a proposal is held, conflicted, or blocked on dependencies."""
    day = today or now()
    current_sources = {c.get('source_event'): c for c in cards.values() if c.get('source_event')}
    state = 'held' if 'hold' in proposal else 'pending'
    hold_reason = proposal.get('hold')
    blocking_reasons: list[dict] = []
    blocking_decisions: list[dict] = []
    invalid_dependencies: list[dict] = []
    next_steps: list[str] = []

    target_info = None
    tid = proposal.get('target')
    if tid:
        base = proposal.get('base')
        target_card = cards.get(tid)
        if target_card is None:
            target_info = {
                'id': tid, 'base': base, 'current_revision': None,
                'revision_gap': None, 'status': 'missing',
            }
            blocking_reasons.append({
                'code': 'target_missing', 'target_id': tid, 'base': base,
                'detail': f'目标卡片 {tid} 不存在',
            })
            next_steps.append(f'目标卡片 {tid} 不存在，请以新提案重新提交或 reject 此提案')
        else:
            cur_rev = target_card['revision']
            gap = (cur_rev - base) if isinstance(base, int) else None
            src_ev = target_card.get('source_event')
            src_dec = decisions.get(src_ev) if src_ev else None
            target_info = {
                'id': tid,
                'base': base,
                'current_revision': cur_rev,
                'revision_gap': gap,
                'status': target_card['status'],
                'scope': target_card['scope'],
                'category': target_card['category'],
                'supersedes': target_card.get('supersedes'),
                'source_event': src_ev,
            }
            if target_card['category'] == '01':
                blocking_reasons.append({
                    'code': 'target_identity', 'target_id': tid,
                    'detail': f'目标卡片 {tid} 为个人画像（01），不可通过普通提案修改',
                })
                next_steps.append('个人画像仅支持本人通过 profile/hide-profile 修改，请 reject 此提案')
            if target_card['scope'] != proposal['scope']:
                blocking_reasons.append({
                    'code': 'target_scope_mismatch', 'target_id': tid,
                    'target_scope': target_card['scope'], 'proposal_scope': proposal['scope'],
                    'detail': f"目标卡片 {tid} 属于 {target_card['scope']}，与提案范围 {proposal['scope']} 不一致",
                })
                next_steps.append(f"请在目标范围 {target_card['scope']} 下重新提交或 reject 此提案")
            if target_card['status'] != 'active':
                blocking_reasons.append({
                    'code': 'target_inactive', 'target_id': tid,
                    'status': target_card['status'], 'current_revision': cur_rev,
                    'detail': f"目标卡片 {tid} 当前状态为 {target_card['status']}，不可继续修订",
                })
                next_steps.append(f"先确认是否恢复目标卡片 {tid}，否则请基于现状重新提交或 reject 此提案")
            if cur_rev != base:
                reason_row = {
                    'code': 'target_revision_stale',
                    'target_id': tid,
                    'base': base,
                    'current_revision': cur_rev,
                    'revision_gap': gap,
                    'supersedes': target_card.get('supersedes'),
                    'detail': f'目标卡片 {tid} 当前版本为 v{cur_rev}，已超过提案基准 v{base}',
                }
                if src_ev:
                    reason_row['superseding_event'] = src_ev
                if src_dec:
                    blocking_decisions.append({
                        'id': src_dec['id'], 'action': src_dec['action'],
                        'scope': src_dec['scope'], 'subject': src_dec['subject'],
                        'relation': 'superseded_target',
                    })
                    reason_row['detail'] += f"（由决议 {src_dec['id']} 更新）"
                blocking_reasons.append(reason_row)
                next_steps.append(f'基于最新版本 {tid}@{cur_rev} 核对差异后重新提交新提案，或 reject 此过期修订')
            if pending is not None:
                peers = sorted(pid for pid, other in pending.items()
                               if pid != proposal['id'] and other.get('target') == tid)
                if peers:
                    target_info['competing_pending'] = peers
                    if state == 'pending':
                        next_steps.append(
                            f"存在针对 {tid} 的并列待审提案（{', '.join(peers)}），批准其一后其余将转为过期隔离")

    key = (proposal['scope'], proposal['subject'].casefold())
    rejected_topic = sorted(
        (d for d in decisions.values()
         if d['action'] == 'reject' and (d['scope'], d['subject'].casefold()) == key),
        key=lambda d: d['id'],
    )
    if rejected_topic:
        for d in rejected_topic:
            blocking_decisions.append({
                'id': d['id'], 'action': d['action'],
                'scope': d['scope'], 'subject': d['subject'],
                'relation': 'disputed_topic',
            })
        blocking_reasons.append({
            'code': 'disputed_topic',
            'subject': proposal['subject'],
            'decision_ids': [d['id'] for d in rejected_topic],
            'detail': f"主题 {proposal['subject']} 存在历史驳回决议（{', '.join(d['id'] for d in rejected_topic)}）",
        })
        next_steps.append('该主题已有驳回记录；如需采纳新结论请独立核验后以新主题或显式修订提交，或 reject 此隔离项')

    topic_cards = [
        {'id': card['id'], 'revision': card['revision'], 'status': card['status']}
        for card in sorted(cards.values(), key=lambda x: x['id'])
        if (card['scope'], card['subject'].casefold()) == key and card['id'] != tid
    ]
    if topic_cards and not tid and proposal.get('conflict'):
        blocking_reasons.append({
            'code': 'subject_conflict',
            'subject': proposal['subject'],
            'cards': topic_cards,
            'detail': '同范围已存在同主题卡片（' + ', '.join(f"{x['id']}@{x['revision']}" for x in topic_cards) + '）',
        })
        next_steps.append('核对既有同主题卡片；若为修订请改用 target/base 显式更新，否则确认无冲突后再 approve')

    for ref in proposal.get('derived_from', ()):
        if ref not in events:
            blocking_reasons.append({
                'code': 'derived_source_missing', 'ref': ref,
                'detail': f'派生来源事件 {ref} 不存在',
            })
            next_steps.append(f'缺失派生来源 {ref}，请独立核验后重新提交或 reject 此提案')
        elif events[ref].get('scope') != proposal['scope'] or events[ref].get('kind') != 'milestone':
            blocking_reasons.append({
                'code': 'derived_source_invalid', 'ref': ref,
                'detail': f'派生来源 {ref} 范围不匹配或非里程碑事件',
            })
            next_steps.append(f'派生来源 {ref} 不合法，请独立核验后重新提交或 reject 此提案')
        else:
            visited: set[str] = set()
            stack = [ref]
            found_chain_issue = False
            while stack:
                cur = stack.pop(0)
                if cur in visited:
                    continue
                visited.add(cur)
                dec = decisions.get(cur)
                if dec and dec['action'] == 'reject':
                    found_chain_issue = True
                    blocking_decisions.append({
                        'id': cur, 'action': 'reject',
                        'scope': dec['scope'], 'subject': dec['subject'],
                        'relation': 'derived_from' if cur == ref else 'derived_ancestor',
                    })
                    blocking_reasons.append({
                        'code': 'derived_source_rejected', 'ref': ref, 'root_cause_id': cur,
                        'detail': f'派生来源 {ref}（根因 {cur}）已被驳回',
                    })
                elif dec and dec['action'] == 'approve':
                    parent_card = current_sources.get(cur)
                    if not parent_card or parent_card.get('status') != 'active':
                        found_chain_issue = True
                        p_status = parent_card['status'] if parent_card else 'missing'
                        p_id = parent_card['id'] if parent_card else None
                        blocking_decisions.append({
                            'id': cur, 'action': 'approve',
                            'scope': dec['scope'], 'subject': dec['subject'],
                            'card_id': p_id, 'card_status': p_status,
                            'relation': 'derived_from_retired',
                        })
                        blocking_reasons.append({
                            'code': 'derived_source_retired', 'ref': ref, 'root_cause_id': cur,
                            'card_id': p_id, 'card_status': p_status,
                            'detail': f'派生来源 {ref} 对应卡片状态已变为 {p_status}',
                        })
                if cur in events:
                    stack.extend(events[cur].get('derived_from', ()))
            if found_chain_issue:
                next_steps.append('派生来源链存在已驳回或失效卡片，请独立核验后重新提交新提案，或 reject 此隔离项')
            elif ref not in decisions:
                blocking_reasons.append({
                    'code': 'derived_source_unapproved', 'ref': ref,
                    'detail': f'派生来源 {ref} 尚未批准，须先审核原证据',
                })
                next_steps.append(f'先审核并批准原始提案 {ref}，再批准当前派生提案')

    for ref in proposal.get('depends_on', ()):
        dep_id, sep, dep_rev_str = ref.rpartition('@')
        if not sep or not dep_rev_str.isdecimal():
            invalid_dependencies.append({
                'ref': ref, 'id': dep_id or ref, 'expected_revision': None,
                'current_revision': None, 'reason': 'malformed',
                'detail': f'依赖引用格式非法：{ref}',
            })
            continue
        dep_rev = int(dep_rev_str)
        dep = cards.get(dep_id)
        if dep is None:
            invalid_dependencies.append({
                'ref': ref, 'id': dep_id, 'expected_revision': dep_rev,
                'current_revision': None, 'status': 'missing', 'reason': 'missing',
                'detail': f'依赖卡片 {dep_id} 不存在',
            })
        elif dep['category'] == '01':
            invalid_dependencies.append({
                'ref': ref, 'id': dep_id, 'expected_revision': dep_rev,
                'current_revision': dep['revision'], 'status': dep['status'],
                'reason': 'identity_card', 'detail': f'依赖目标 {dep_id} 为个人画像（01），不可引用',
            })
        elif tid and dep_id == tid:
            invalid_dependencies.append({
                'ref': ref, 'id': dep_id, 'expected_revision': dep_rev,
                'current_revision': dep['revision'], 'status': dep['status'],
                'reason': 'self_dependency',
                'detail': f'修订提案不可将目标卡片自身 {dep_id}@{dep_rev} 列为依赖',
            })
        elif dep['scope'] not in (proposal['scope'], 'global'):
            invalid_dependencies.append({
                'ref': ref, 'id': dep_id, 'expected_revision': dep_rev,
                'current_revision': dep['revision'], 'status': dep['status'],
                'dep_scope': dep['scope'], 'reason': 'cross_scope',
                'detail': f"依赖卡片 {dep_id} 属于跨项目范围 {dep['scope']}",
            })
        elif dep['status'] != 'active':
            invalid_dependencies.append({
                'ref': ref, 'id': dep_id, 'expected_revision': dep_rev,
                'current_revision': dep['revision'], 'status': dep['status'],
                'reason': dep['status'],
                'detail': f"依赖卡片 {dep_id}@{dep_rev} 当前状态为 {dep['status']}",
            })
        elif dep['revision'] != dep_rev:
            invalid_dependencies.append({
                'ref': ref, 'id': dep_id, 'expected_revision': dep_rev,
                'current_revision': dep['revision'], 'status': dep['status'],
                'supersedes': dep.get('supersedes'), 'reason': 'superseded',
                'detail': f"依赖卡片 {dep_id} 已更新至 v{dep['revision']}（提案引用 v{dep_rev}）",
            })
        elif dep.get('valid_until') and dep['valid_until'] <= day:
            invalid_dependencies.append({
                'ref': ref, 'id': dep_id, 'expected_revision': dep_rev,
                'current_revision': dep['revision'], 'status': dep['status'],
                'valid_until': dep['valid_until'], 'reason': 'expired',
                'detail': f"依赖卡片 {dep_id}@{dep_rev} 已于 {dep['valid_until']} 过期",
            })
        elif dep.get('review_due') and dep['review_due'] <= day:
            invalid_dependencies.append({
                'ref': ref, 'id': dep_id, 'expected_revision': dep_rev,
                'current_revision': dep['revision'], 'status': dep['status'],
                'review_due': dep['review_due'], 'reason': 'review_due',
                'detail': f"依赖卡片 {dep_id}@{dep_rev} 已到复核期（{dep['review_due']}）",
            })

    if invalid_dependencies:
        blocking_reasons.append({
            'code': 'invalid_dependencies',
            'count': len(invalid_dependencies),
            'refs': [d['ref'] for d in invalid_dependencies],
            'detail': f"存在 {len(invalid_dependencies)} 条失效依赖（{', '.join(d['ref'] for d in invalid_dependencies)}）",
        })
        next_steps.append('先恢复或复核失效依赖卡片，或在 approve --file / 重新提交时更新 depends_on 至最新有效版本')

    dedup_decisions: list[dict] = []
    seen_dec: set[tuple[str, str]] = set()
    for item in blocking_decisions:
        marker = (item['id'], item['relation'])
        if marker not in seen_dec:
            seen_dec.add(marker)
            dedup_decisions.append(item)

    if not next_steps:
        if state == 'pending' and proposal.get('conflict'):
            next_steps.append('核对与现有目标/主题卡片的差异后再决定 approve 或 reject')
        elif state == 'pending':
            next_steps.append('核对内容与来源无误后可执行 approve 或 reject')
        else:
            next_steps.append('隔离项不可直接 approve；请独立核验后重新提交或 reject')

    # approve fails if held, if any depends_on fails validate_links (missing/cross_scope/inactive/superseded/identity),
    # or if a derived_from parent is not yet approved.
    approve_blockers = {
        d['reason'] for d in invalid_dependencies
        if d['reason'] not in ('expired', 'review_due')
    }
    has_unapproved_parent = any(r['code'] == 'derived_source_unapproved' for r in blocking_reasons)
    can_approve = state == 'pending' and not approve_blockers and not has_unapproved_parent

    return {
        'state': state,
        'hold': hold_reason,
        'conflict': bool(proposal.get('conflict')),
        'can_approve': can_approve,
        'target': target_info,
        'blocking_reasons': blocking_reasons,
        'blocking_decisions': dedup_decisions,
        'invalid_dependencies': invalid_dependencies,
        'next_steps': list(dict.fromkeys(next_steps)),
    }


def review_items(cards, decisions, events, pending, held, *, scope=None, show=False, explain=False, today=None):
    rows = []
    for c in [*pending.values(), *held.values()]:
        if scope and scope != c['scope']:
            continue
        row = dict(c) if show else {
            k: c[k] for k in ('id', 'tool', 'title', 'scope', 'created_at', 'hold', 'target', 'base', 'conflict')
            if k in c
        }
        fw = card_norm.format_warnings(c)
        if fw:
            row['format_warnings'] = fw
            if show:
                diagnosis = card_norm.diagnose_card(dict(c, revision=1))
                row['suggested_edit'] = {k: v for k, v in diagnosis['proposed'].items() if v != c[k]}
                row['missing_sections'] = diagnosis['missing_sections']
        if explain:
            row['explanation'] = explain_proposal(c, cards, decisions, events, pending=pending, today=today)
        rows.append(row)
    return rows


def reviewed_records(home, ctx):
    """Recheck source proofs without touching the queue or writing verification caches."""
    return _base_snapshot_detail(home, ctx=ctx, read_only=True)[:3]


def _base_snapshot_detail(home, *, _verified=False, ctx=None, read_only=False):
    valid_ctx = ctx is not None and ctx.get('home') == Path(home).resolve()
    state = ctx['state'] if valid_ctx and ctx.get('state') is not None else None
    trust = ctx['trust'] if valid_ctx and ctx.get('trust') is not None else None
    heads = ctx['heads'] if valid_ctx and ctx.get('heads') is not None else None
    if not _verified and not (valid_ctx and ctx.get('verified')):
        vcs.verify(home, state=state)
    cards, paths, decisions = records(home)
    events, proofs = {}, {}
    for event, proof in vcs.envelopes(home, state=state, trust=trust, heads=heads, read_only=read_only):
        i = event['id']
        if i in events:
            raise ValueError('Duplicate event ID across tools')
        events[i] = event
        proofs[i] = proof
    missing = {d['group'] for i, d in decisions.items() if d['action'] != 'reject'
               and (i not in events or digest(events[i]) != d['digest']
                    or proofs[i] != d['proof']['digest'])}
    for card in cards.values():
        source = card.get('source_event')
        if source and card['status'] == 'active':
            if source not in decisions or decisions[source]['group'] in missing:
                card['status'] = 'missing'
    if valid_ctx:
        ctx['_base_proofs'] = proofs
        ctx['_has_missing_groups'] = bool(missing)
    return cards, paths, decisions, events, proofs, bool(missing)


def _base_snapshot(home, *, _verified=False, ctx=None):
    cards, paths, decisions, events, _, _ = _base_snapshot_detail(
        home, _verified=_verified, ctx=ctx)
    return cards, paths, decisions, events


def _merge_queue(home, cards, decisions, base_events):
    events = dict(base_events)
    for path in queue(home).glob('*.json'):
        e = read(path)
        if events.setdefault(e['id'], e) != e:
            raise ValueError('Conflicting local proposal')
    pending, held = pending_view(events, cards, decisions)
    if set(pending).intersection(cards):
        raise ValueError('Proposal collision with official card')
    return events, pending, held


def snapshot(home, *, _verified=False, ctx=None):
    cards, paths, decisions, base_events = _base_snapshot(home, _verified=_verified, ctx=ctx)
    events, pending, held = _merge_queue(home, cards, decisions, base_events)
    if ctx is not None and ctx.get('home') == Path(home).resolve():
        ctx['_base_events'] = base_events
    return cards, paths, decisions, events, pending, held


def _read_dict_cache(path, default=None):
    data = read_cache(path, default)
    return data if isinstance(data, dict) else default


def _queue_entries(home):
    qdir = queue(home)
    if qdir.is_symlink():
        raise ValueError('Unexpected symlink')
    if not qdir.exists():
        return [], []
    with os.scandir(qdir) as it:
        entries = sorted((e for e in it if e.name.endswith('.json')), key=lambda e: e.name)
    sig = []
    raw_files = []
    for entry in entries:
        if entry.is_symlink():
            raise ValueError('Unexpected symlink')
        raw = Path(entry.path).read_bytes()
        sig.append([entry.name, hashlib.sha256(raw).hexdigest()])
        raw_files.append((entry.name, raw))
    return sig, raw_files


def _db_state(home, *, ctx=None):
    valid_ctx = ctx is not None and ctx.get('home') == Path(home).resolve()
    state = ctx['state'] if valid_ctx and ctx.get('state') is not None else vcs._state(home)
    if not (valid_ctx and ctx.get('verified')):
        vcs.verify(home, state=state)
    if valid_ctx and ctx.get('heads') is not None and ctx.get('vcs_stamp') is not None:
        heads = ctx['heads']
        vcs_stamp = ctx['vcs_stamp']
    else:
        heads = vcs._heads(home)
        if heads.get('main') != state['main']:
            raise ValueError('Unexpected main revision. Restore the last trusted snapshot.')
        vcs_stamp = vcs.stamp(home, heads=heads)
    if valid_ctx:
        ctx['state'] = state
        ctx['verified'] = True
        ctx['head'] = state['main']
        ctx['heads'] = heads
        ctx['vcs_stamp'] = vcs_stamp
    aliases = read(home / 'Workspace/search-aliases.json', {})
    if not isinstance(aliases, dict):
        raise ValueError('Invalid search aliases')
    queue_sig, queue_raw = _queue_entries(home)
    base_stamp = digest([search.SCHEMA_VERSION, vcs_stamp, aliases])
    stamp = digest([search.SCHEMA_VERSION, vcs_stamp, queue_sig, aliases])
    return vcs_stamp, aliases, base_stamp, stamp, queue_raw, state, heads


def _build_base_meta(base_stamp, cards, decisions, base_events, *,
                     heads, aliases, proofs=None, has_missing_groups=False):
    rejected = {i for i, x in decisions.items() if x['action'] == 'reject'}
    approved_decisions = {i for i, x in decisions.items() if x['action'] == 'approve'}
    current_sources = {c.get('source_event'): c for c in cards.values() if c.get('source_event')}
    retired = {i for i in approved_decisions
               if current_sources.get(i, {}).get('status') != 'active'}
    undecided_base_events = {}
    undecided_base_proofs = {}
    decided_base_meta = {}
    for eid, ev in base_events.items():
        if eid in decisions:
            row = [digest(ev), ev.get('scope'), ev.get('kind')]
            if ev.get('derived_from'):
                row.append(list(ev['derived_from']))
            decided_base_meta[eid] = row
        else:
            undecided_base_events[eid] = ev
            if proofs is not None and eid in proofs:
                undecided_base_proofs[eid] = proofs[eid]
    return {
        'version': _BASE_META_VERSION,
        'schema_version': search.SCHEMA_VERSION,
        'base_stamp': base_stamp,
        'main_oid': heads.get('main'),
        'heads': dict(heads),
        'aliases_digest': digest(aliases),
        'has_missing_groups': bool(has_missing_groups),
        'profile_ids': sorted(i for i, c in cards.items() if c['category'] == '01'),
        'profile_subject_hashes': sorted(
            digest([c['scope'], c['subject'].casefold()])
            for c in cards.values() if c['category'] == '01'
        ),
        'non_nfkc_subjects': sorted(
            [c['scope'], c['subject'].casefold()]
            for c in cards.values()
            if c['category'] != '01' and c['subject'].casefold() != search._norm(c['subject'])
        ),
        'decision_ids': sorted(decisions),
        'approved_decision_ids': sorted(approved_decisions),
        'rejected_ids': sorted(rejected),
        'retired_ids': sorted(retired),
        'denied': sorted(
            [x['scope'], x['subject'].casefold()]
            for x in decisions.values() if x['action'] == 'reject'
        ),
        'derived_seeds': sorted(rejected | retired),
        'source_cards': {
            src: [c['id'], c['revision']]
            for src, c in current_sources.items()
        },
        'undecided_base_events': undecided_base_events,
        'undecided_base_proofs': undecided_base_proofs,
        'decided_base_meta': decided_base_meta,
    }


def _valid_base_meta(meta, base_stamp=None):
    if not isinstance(meta, dict) or meta.get('version') != _BASE_META_VERSION:
        return False
    if base_stamp is not None and meta.get('base_stamp') != base_stamp:
        return False
    if (meta.get('schema_version') != search.SCHEMA_VERSION
            or not isinstance(meta.get('base_stamp'), str)
            or not isinstance(meta.get('main_oid'), str)
            or not _OID40.fullmatch(meta['main_oid'])
            or not isinstance(meta.get('aliases_digest'), str)
            or not isinstance(meta.get('has_missing_groups'), bool)):
        return False
    heads = meta.get('heads')
    if (not isinstance(heads, dict) or heads.get('main') != meta['main_oid']
            or any(not isinstance(k, str) or not isinstance(v, str) or not _OID40.fullmatch(v)
                   for k, v in heads.items())):
        return False
    list_keys = ('profile_ids', 'profile_subject_hashes', 'non_nfkc_subjects',
                 'decision_ids', 'approved_decision_ids', 'rejected_ids', 'retired_ids',
                 'denied', 'derived_seeds')
    dict_keys = ('source_cards', 'undecided_base_events', 'undecided_base_proofs',
                 'decided_base_meta')
    return (all(isinstance(meta.get(k), list) for k in list_keys)
            and all(isinstance(meta.get(k), dict) for k in dict_keys))


def _project_card(card, aliases):
    if card['scope'] == 'global' and card['subject'] in aliases:
        extra = aliases[card['subject']]
        if (not isinstance(extra, list) or len(extra) > 24 or
                any(not isinstance(t, str) or not 0 < len(t) <= 64 for t in extra)):
            raise ValueError('Invalid search aliases')
        return dict(card, tags=card.get('tags', []) + [safe(t) for t in extra])
    return card


def _compute_pending_from_meta(conn, base_meta, queue_raw, *,
                               added_cards=None, removed_ids=None, approved_keys=None):
    undecided_base = base_meta['undecided_base_events']
    decided_base = base_meta['decided_base_meta']
    decision_ids = set(base_meta['decision_ids'])
    profile_ids = set(base_meta['profile_ids'])
    profile_subject_hashes = set(base_meta['profile_subject_hashes'])
    non_nfkc_subjects = {(s, subj) for s, subj in base_meta['non_nfkc_subjects']}
    denied = {(s, subj) for s, subj in base_meta['denied']}
    source_cards = base_meta['source_cards']
    added = added_cards or {}
    removed = removed_ids or set()
    exclude_from_db = removed | set(added)
    added_subjects = {(c['scope'], c['subject'].casefold()) for c in added.values()}

    local_events = {}
    for _, raw in queue_raw:
        e = json.loads(raw.decode('utf-8'))
        eid = e['id']
        if eid in undecided_base:
            if undecided_base[eid] != e:
                raise ValueError('Conflicting local proposal')
        elif eid in decided_base:
            if digest(e) != decided_base[eid][0]:
                raise ValueError('Conflicting local proposal')
        elif local_events.setdefault(eid, e) != e:
            raise ValueError('Conflicting local proposal')

    all_undecided = dict(undecided_base)
    all_undecided.update(local_events)

    derived = set(base_meta['derived_seeds'])
    decided_edges = [(eid, row[3]) for eid, row in decided_base.items() if len(row) > 3]
    while True:
        extra = {x['id'] for x in all_undecided.values()
                 if derived.intersection(x.get('derived_from', ()))}
        extra.update(eid for eid, refs in decided_edges if derived.intersection(refs))
        if not extra - derived:
            break
        derived.update(extra)

    def event_info(ref):
        if ref in all_undecided:
            ev = all_undecided[ref]
            return ev.get('scope'), ev.get('kind')
        if ref in decided_base:
            row = decided_base[ref]
            return row[1], row[2]
        return None

    pending = {}
    for i, e in all_undecided.items():
        if e.get('kind') != 'milestone' or i in decision_ids:
            continue
        check(e)
        key = (e['scope'], e['subject'].casefold())
        tid = e.get('target')
        target = None
        if tid:
            if tid in profile_ids:
                target = {'category': '01'}
            elif tid in added:
                target = added[tid]
            elif tid not in removed:
                target = search.approved_card(conn, tid)
        reason = None
        if i in derived or key in denied:
            reason = 'retired source or disputed topic'
        elif any((info := event_info(ref)) is None or info[0] != e['scope'] or info[1] != 'milestone'
                 for ref in e.get('derived_from', ())):
            reason = 'missing source'
        elif tid and (not target or target['category'] == '01' or target['scope'] != e['scope']
                      or target['revision'] != e['base'] or target['status'] != 'active'):
            reason = 'stale target'
        if not reason:
            refs = list(e.get('depends_on', []))
            for ref in e.get('derived_from', ()):
                parent = source_cards.get(ref)
                if parent:
                    refs.append(parent[0] + '@' + str(parent[1]))
            has_subject = (
                key in added_subjects
                or digest([key[0], key[1]]) in profile_subject_hashes
                or key in non_nfkc_subjects
                or search.approved_subject_exists(
                    conn, e['scope'], e['subject'], exclude_ids=exclude_from_db)
            )
            pending[i] = dict(e, depends_on=refs, pending=True, revision=1, status='active',
                              conflict=bool(tid or has_subject))

    for pid in pending:
        if (pid in profile_ids
                or (approved_keys is not None and pid in approved_keys)
                or pid in added
                or (pid not in removed and search.approved_card(conn, pid) is not None)):
            raise ValueError('Proposal collision with official card')
    return pending


def _try_queue_sync(db, marker, hashes_file, base_file, base_stamp, stamp, old, queue_raw):
    """Incrementally update only pending queue rows when Brain/VCS and aliases are unchanged.

    Returns (db, False) on success, (None, False) when base_stamp/db changed normally,
    or (None, True) when cache inconsistency or SQLite corruption requires a full rebuild.
    """
    if not db.exists() or old.get('base_stamp') != base_stamp:
        return None, False
    old_pending = old.get('pending_ids')
    old_approved_count = old.get('approved_count')
    if not isinstance(old_pending, list) or type(old_approved_count) is not int:
        return None, True
    if not search.compatible(db):
        return None, True
    before = _read_dict_cache(hashes_file, None)
    if before is None:
        return None, True
    base_meta = _read_dict_cache(base_file, None)
    if not _valid_base_meta(base_meta, base_stamp):
        return None, True

    try:
        with search.open_reader(db) as conn:
            approved_count, existing_pending = search.index_summary(conn)
            if (approved_count != old_approved_count
                    or existing_pending != set(old_pending)
                    or len(before) != approved_count + len(existing_pending)
                    or not existing_pending <= before.keys()):
                return None, True
            approved_hash_keys = before.keys() - existing_pending
            pending = _compute_pending_from_meta(
                conn, base_meta, queue_raw, approved_keys=approved_hash_keys)
    except sqlite3.DatabaseError:
        return None, True

    new_pending_hashes = {i: digest(c) for i, c in pending.items()}
    to_upsert = [c for i, c in pending.items() if new_pending_hashes[i] != before.get(i)]
    to_remove = existing_pending - set(pending)
    marker.unlink(missing_ok=True)
    try:
        if to_upsert or to_remove:
            search.update(db, to_upsert, to_remove)
    except sqlite3.DatabaseError:
        return None, True

    hashes = dict(before)
    for rid in to_remove:
        hashes.pop(rid, None)
    hashes.update(new_pending_hashes)
    conflicts = [[c['scope'], c['id'], c['created_at']] for c in pending.values() if c['conflict']]
    atomic(hashes_file, dump(hashes))
    atomic(marker, dump(dict(stamp=stamp, base_stamp=base_stamp, conflicts=conflicts,
                             pending_ids=sorted(pending), approved_count=approved_count)))
    return db, False


def _safe_brain_file(brain: Path, rel_path: str) -> Path | None:
    cur = brain
    for part in rel_path.split('/'):
        cur = cur / part
        if cur.is_symlink():
            return None
    if not cur.is_file():
        return None
    return cur


def _try_main_incremental_sync(home, db, marker, hashes_file, base_file,
                               base_stamp, stamp, old, queue_raw, aliases,
                               state, heads, *, ctx=None):
    """Incrementally update search index when main advances with bounded Brain card changes.

    Unconditionally returns (None, False) or (None, True) to fall back to full rebuild on any
    non-card metadata change, unknown/non-ancestor OID, threshold breach, or inconsistency.
    """
    if not db.exists() or not old or old.get('base_stamp') == base_stamp:
        return None, False
    old_pending = old.get('pending_ids')
    old_approved_count = old.get('approved_count')
    if not isinstance(old_pending, list) or type(old_approved_count) is not int:
        return None, False
    if not search.compatible(db):
        return None, True
    before = _read_dict_cache(hashes_file, None)
    if before is None:
        return None, True
    base_meta = _read_dict_cache(base_file, None)
    if not _valid_base_meta(base_meta, old.get('base_stamp')):
        return None, False
    if base_meta['has_missing_groups'] or base_meta['aliases_digest'] != digest(aliases):
        return None, False

    old_heads = base_meta['heads']
    old_main = old_heads.get('main')
    new_main = heads.get('main')
    if (not isinstance(old_main, str) or not isinstance(new_main, str)
            or old_main == new_main
            or not _OID40.fullmatch(old_main) or not _OID40.fullmatch(new_main)):
        return None, False

    # Any deleted branch falls back to full rebuild.
    if set(old_heads) - set(heads):
        return None, False
    changed_branches = [b for b in heads if b != 'main' and heads.get(b) != old_heads.get(b)]
    if len(changed_branches) > _AGENT_INC_MAX_BRANCHES:
        return None, False

    main_diff = vcs.changed_paths(home, old_main, new_main, max_changes=_MAIN_INC_MAX_CHANGES)
    if not main_diff:
        return None, False

    review_adds: list[str] = []
    card_changes: list[tuple[str, str, tuple[str, ...]]] = []
    for status, rel in main_diff:
        parts = tuple(rel.split('/'))
        if len(parts) < 2 or '.git' in parts or parts[0] not in CARD_ROOTS or not rel.endswith('.md'):
            return None, False
        if len(parts) == 3 and (parts[0] + '/' + parts[1]) == REVIEWS:
            if status != 'A':
                return None, False
            review_adds.append(rel)
        elif '__' in parts[-1] and parts[0] != '99_系统':
            card_changes.append((status, rel, parts))
        else:
            return None, False

    if not card_changes and not review_adds:
        return None, False

    # Validate and load any incremental append-only agent branch proposals (e.g. flush before approve).
    added_envelopes: dict[str, tuple[dict, str]] = {}
    if changed_branches:
        valid_ctx = ctx is not None and ctx.get('home') == Path(home).resolve()
        trust = (ctx['trust'] if valid_ctx and ctx.get('trust') is not None
                 else vcs._trust(home, state=state))
        if valid_ctx and ctx.get('trust') is None:
            ctx['trust'] = trust
        for branch in changed_branches:
            m = vcs.BRANCH.fullmatch(branch)
            if not m or branch != vcs._branch(trust, m[1]):
                return None, False
            tool = m[1]
            prev_tip = old_heads.get(branch) or state['base']
            new_tip = heads[branch]
            vcs._check_branch(home, state, trust, tool, new_tip)
            b_diff = vcs.changed_paths(home, prev_tip, new_tip, max_changes=_MAIN_INC_MAX_CHANGES)
            if not b_diff or any(st != 'A' for st, _ in b_diff):
                return None, False
            blobs = vcs.read_blobs_at(home, new_tip, [rel for _, rel in b_diff])
            if blobs is None:
                return None, False
            for _, rel in b_diff:
                raw_bytes = blobs[rel]
                try:
                    text = raw_bytes.decode('utf-8')
                    ev = json.loads(text)['payload']['event']
                    eid = ev['id']
                except (UnicodeDecodeError, json.JSONDecodeError, KeyError, TypeError):
                    return None, False
                if (eid in added_envelopes
                        or eid in base_meta['undecided_base_events']
                        or eid in base_meta['decided_base_meta']):
                    return None, False
                added_envelopes[eid] = (ev, hashlib.sha256(raw_bytes).hexdigest())

    brain = home / 'Brain'
    decision_ids = set(base_meta['decision_ids'])
    new_decisions: dict[str, dict] = {}
    for rel in review_adds:
        p = _safe_brain_file(brain, rel)
        if p is None:
            return None, False
        try:
            data = json.loads(p.read_text().split('\n~~~json\n', 1)[1].split('\n~~~', 1)[0])
            rows = data['events']
            if not isinstance(rows, list):
                return None, False
        except (OSError, IndexError, KeyError, json.JSONDecodeError, UnicodeDecodeError):
            return None, False
        for row in rows:
            if not isinstance(row, dict) or not isinstance(row.get('id'), str):
                return None, False
            eid = row['id']
            if eid in decision_ids or eid in new_decisions:
                return None, False
            new_decisions[eid] = dict(row, group=p.stem)

    undecided_base = dict(base_meta['undecided_base_events'])
    undecided_proofs = dict(base_meta['undecided_base_proofs'])
    decided_base = dict(base_meta['decided_base_meta'])
    for eid, (ev, p_dig) in added_envelopes.items():
        undecided_base[eid] = ev
        undecided_proofs[eid] = p_dig

    for eid, row in new_decisions.items():
        if eid not in undecided_base:
            return None, False
        ev = undecided_base[eid]
        if row.get('action') != 'reject':
            p_dig = undecided_proofs.get(eid)
            proof_obj = row.get('proof')
            if (not isinstance(proof_obj, dict)
                    or p_dig is None
                    or digest(ev) != row.get('digest')
                    or p_dig != proof_obj.get('digest')):
                return None, False

    old_rel_paths = [rel for st, rel, _ in card_changes if st in ('M', 'D')]
    old_blobs = vcs.read_blobs_at(home, old_main, old_rel_paths) if old_rel_paths else {}
    if old_blobs is None:
        return None, False

    removed_cards: dict[str, dict] = {}
    for st, rel, _ in card_changes:
        if st not in ('M', 'D'):
            continue
        try:
            old_card = parse(old_blobs[rel].decode('utf-8'))
            old_id = old_card['id']
        except (UnicodeDecodeError, ValueError, KeyError, TypeError):
            return None, False
        if (old_id in removed_cards
                or old_card.get('category') == '01'
                or old_card['subject'].casefold() != search._norm(old_card['subject'])):
            return None, False
        removed_cards[old_id] = old_card

    updated_decision_ids = decision_ids | set(new_decisions)
    added_cards: dict[str, dict] = {}
    for st, rel, parts in card_changes:
        if st not in ('A', 'M'):
            continue
        p = _safe_brain_file(brain, rel)
        if p is None:
            return None, False
        try:
            card = parse(p.read_text())
            check(card, identity=(parts[0] == CATS['01']))
        except (OSError, ValueError, KeyError, TypeError, UnicodeDecodeError):
            return None, False
        if (not validate_card_path(parts, card)
                or card['category'] == '01'
                or card['id'] in added_cards
                or card['subject'].casefold() != search._norm(card['subject'])):
            return None, False
        src = card.get('source_event')
        if src and card['status'] == 'active' and src not in updated_decision_ids:
            return None, False
        added_cards[card['id']] = card

    deleted_card_ids = set(removed_cards) - set(added_cards)
    created_card_ids = set(added_cards) - set(removed_cards)

    # Migrate newly decided base events and update decision/source/retired metadata.
    for eid in new_decisions:
        ev = undecided_base.pop(eid)
        undecided_proofs.pop(eid, None)
        drow = [digest(ev), ev.get('scope'), ev.get('kind')]
        if ev.get('derived_from'):
            drow.append(list(ev['derived_from']))
        decided_base[eid] = drow

    approved_decision_ids = set(base_meta['approved_decision_ids'])
    rejected_ids = set(base_meta['rejected_ids'])
    retired_ids = set(base_meta['retired_ids'])
    denied = {(s, subj) for s, subj in base_meta['denied']}
    source_cards = {src: list(pair) for src, pair in base_meta['source_cards'].items()}

    for eid, row in new_decisions.items():
        act = row.get('action')
        if act == 'reject':
            rejected_ids.add(eid)
            denied.add((row['scope'], row['subject'].casefold()))
        elif act == 'approve':
            approved_decision_ids.add(eid)

    for cid, old_card in removed_cards.items():
        old_src = old_card.get('source_event')
        new_card = added_cards.get(cid)
        new_src = new_card.get('source_event') if new_card is not None else None
        if old_src and (new_card is None or new_src != old_src):
            prev_pair = source_cards.get(old_src)
            if not prev_pair or prev_pair[0] != cid:
                return None, False
            source_cards.pop(old_src, None)
            if old_src in approved_decision_ids:
                retired_ids.add(old_src)

    for cid, card in added_cards.items():
        src = card.get('source_event')
        if src:
            prev_pair = source_cards.get(src)
            if prev_pair and prev_pair[0] != cid:
                return None, False
            source_cards[src] = [cid, card['revision']]
            if src in approved_decision_ids:
                if card['status'] == 'active':
                    retired_ids.discard(src)
                else:
                    retired_ids.add(src)

    for eid, row in new_decisions.items():
        if row.get('action') == 'approve':
            pair = source_cards.get(eid)
            if not pair or pair[0] not in added_cards:
                return None, False
            if added_cards[pair[0]]['status'] == 'active':
                retired_ids.discard(eid)
            else:
                retired_ids.add(eid)

    new_base_meta = {
        'version': _BASE_META_VERSION,
        'schema_version': search.SCHEMA_VERSION,
        'base_stamp': base_stamp,
        'main_oid': new_main,
        'heads': dict(heads),
        'aliases_digest': digest(aliases),
        'has_missing_groups': False,
        'profile_ids': list(base_meta['profile_ids']),
        'profile_subject_hashes': list(base_meta['profile_subject_hashes']),
        'non_nfkc_subjects': list(base_meta['non_nfkc_subjects']),
        'decision_ids': sorted(updated_decision_ids),
        'approved_decision_ids': sorted(approved_decision_ids),
        'rejected_ids': sorted(rejected_ids),
        'retired_ids': sorted(retired_ids),
        'denied': sorted([s, subj] for s, subj in denied),
        'derived_seeds': sorted(rejected_ids | retired_ids),
        'source_cards': source_cards,
        'undecided_base_events': undecided_base,
        'undecided_base_proofs': undecided_proofs,
        'decided_base_meta': decided_base,
    }

    projected_cards = {cid: _project_card(card, aliases) for cid, card in added_cards.items()}
    profile_ids = set(base_meta['profile_ids'])

    try:
        with search.open_reader(db) as conn:
            approved_count, existing_pending = search.index_summary(conn)
            if (approved_count != old_approved_count
                    or existing_pending != set(old_pending)
                    or len(before) != approved_count + len(existing_pending)
                    or not existing_pending <= before.keys()):
                return None, True
            old_approved_keys = before.keys() - existing_pending
            for cid in created_card_ids:
                if (cid in profile_ids or cid in old_approved_keys
                        or search.approved_card(conn, cid) is not None):
                    return None, False
            for cid in removed_cards:
                if cid not in old_approved_keys or search.approved_card(conn, cid) is None:
                    return None, True
            effective_approved_keys = (old_approved_keys - deleted_card_ids) | set(projected_cards)
            pending = _compute_pending_from_meta(
                conn,
                new_base_meta,
                queue_raw,
                added_cards=projected_cards,
                removed_ids=deleted_card_ids,
                approved_keys=effective_approved_keys,
            )
    except sqlite3.DatabaseError:
        return None, True

    new_approved_hashes = {i: digest(c) for i, c in projected_cards.items()}
    new_pending_hashes = {i: digest(c) for i, c in pending.items()}
    to_upsert = [c for i, c in projected_cards.items() if new_approved_hashes[i] != before.get(i)]
    to_upsert.extend(c for i, c in pending.items() if new_pending_hashes[i] != before.get(i))
    to_remove = (deleted_card_ids | (existing_pending - set(pending))) - set(projected_cards) - set(pending)

    marker.unlink(missing_ok=True)
    try:
        if to_upsert or to_remove:
            search.update(db, to_upsert, to_remove)
    except sqlite3.DatabaseError:
        return None, True

    hashes = dict(before)
    for rid in to_remove:
        hashes.pop(rid, None)
    hashes.update(new_approved_hashes)
    hashes.update(new_pending_hashes)
    new_approved_count = approved_count + len(created_card_ids) - len(deleted_card_ids)
    conflicts = [[c['scope'], c['id'], c['created_at']] for c in pending.values() if c['conflict']]
    atomic(base_file, dump(new_base_meta))
    atomic(hashes_file, dump(hashes))
    atomic(marker, dump(dict(stamp=stamp, base_stamp=base_stamp, conflicts=conflicts,
                             pending_ids=sorted(pending), approved_count=new_approved_count)))
    return db, False


def _project_docs(cards, aliases, pending):
    docs = {i: _project_card(c, aliases) for i, c in cards.items() if c['category'] != '01'}
    docs.update(pending)
    return docs


def database_if_ready(home, *, ctx=None, sync_queue=False):
    """Return the index path when up to date and schema-compatible, else None."""
    db = home / 'Workspace/search.sqlite'
    marker = home / 'Workspace/search.json'
    _, aliases, base_stamp, stamp, queue_raw, state, heads = _db_state(home, ctx=ctx)
    old = _read_dict_cache(marker, {})
    if db.exists() and old.get('stamp') == stamp and search.compatible(db):
        return db
    if sync_queue:
        hashes_file = home / 'Workspace/search.hashes'
        base_file = home / 'Workspace/search.base.json'
        synced, _ = _try_queue_sync(db, marker, hashes_file, base_file, base_stamp, stamp, old, queue_raw)
        if synced is not None:
            return synced
        synced, _ = _try_main_incremental_sync(
            home, db, marker, hashes_file, base_file,
            base_stamp, stamp, old, queue_raw, aliases, state, heads, ctx=ctx)
        if synced is not None:
            return synced
    return None


def database(home, force=False, *, ctx=None, snapshot=None):
    """Cache keyed by verified branch heads. Never index profile or staging."""
    db = home / 'Workspace/search.sqlite'
    marker = home / 'Workspace/search.json'
    hashes_file = home / 'Workspace/search.hashes'
    base_file = home / 'Workspace/search.base.json'
    _, aliases, base_stamp, stamp, queue_raw, state, heads = _db_state(home, ctx=ctx)
    old = _read_dict_cache(marker, {})
    if not force and db.exists() and old.get('stamp') == stamp and search.compatible(db):
        return db
    must_rebuild = force
    if not force:
        synced, corrupt_fallback = _try_queue_sync(
            db, marker, hashes_file, base_file, base_stamp, stamp, old, queue_raw)
        if synced is not None:
            return synced
        if corrupt_fallback:
            must_rebuild = True
        elif snapshot is None:
            synced, corrupt_fallback = _try_main_incremental_sync(
                home, db, marker, hashes_file, base_file,
                base_stamp, stamp, old, queue_raw, aliases, state, heads, ctx=ctx)
            if synced is not None:
                return synced
            if corrupt_fallback:
                must_rebuild = True
    base_events = None
    base_proofs = None
    has_missing_groups = False
    if snapshot is not None:
        cards, _, decisions, events, pending, _ = snapshot
        valid_ctx = ctx is not None and ctx.get('home') == Path(home).resolve()
        if valid_ctx and '_base_events' in ctx:
            base_events = ctx['_base_events']
            base_proofs = ctx.get('_base_proofs')
            has_missing_groups = bool(ctx.get('_has_missing_groups', False))
        elif not queue_raw:
            base_events = events
    else:
        cards, _, decisions, base_events, base_proofs, has_missing_groups = _base_snapshot_detail(
            home, _verified=True, ctx=ctx)
        _, pending, _ = _merge_queue(home, cards, decisions, base_events)
    docs = _project_docs(cards, aliases, pending)
    hashes = {i: digest(c) for i, c in docs.items()}
    before = _read_dict_cache(hashes_file, {})
    marker.unlink(missing_ok=True)
    if must_rebuild or not db.exists() or not before or not search.compatible(db):
        search.rebuild(db, docs.values())
    else:
        try:
            search.update(db, [c for i, c in docs.items() if hashes[i] != before.get(i)],
                          set(before) - set(docs))
        except sqlite3.DatabaseError:
            search.rebuild(db, docs.values())
    conflicts = [[c['scope'], c['id'], c['created_at']] for c in pending.values() if c['conflict']]
    approved_count = len(docs) - len(pending)
    if base_events is not None:
        atomic(base_file, dump(_build_base_meta(
            base_stamp, cards, decisions, base_events,
            heads=heads, aliases=aliases, proofs=base_proofs,
            has_missing_groups=has_missing_groups)))
    else:
        base_file.unlink(missing_ok=True)
    atomic(hashes_file, dump(hashes))
    atomic(marker, dump(dict(stamp=stamp, base_stamp=base_stamp, conflicts=conflicts,
                             pending_ids=sorted(pending), approved_count=approved_count)))
    return db


def refresh_database_unlocked(home):
    """Build or scan outside locked(home), then commit atomically under a short lock."""
    db = home / 'Workspace/search.sqlite'
    marker = home / 'Workspace/search.json'
    hashes_file = home / 'Workspace/search.hashes'
    base_file = home / 'Workspace/search.base.json'
    with locked(home):
        vcs_stamp, aliases, base_stamp, stamp, queue_raw, state, heads = _db_state(home)
        old = _read_dict_cache(marker, {})
        if db.exists() and old.get('stamp') == stamp and search.compatible(db):
            return db
        synced, corrupt_fallback = _try_queue_sync(
            db, marker, hashes_file, base_file, base_stamp, stamp, old, queue_raw)
        if synced is not None:
            return synced
        if not corrupt_fallback:
            synced, corrupt_fallback = _try_main_incremental_sync(
                home, db, marker, hashes_file, base_file,
                base_stamp, stamp, old, queue_raw, aliases, state, heads)
            if synced is not None:
                return synced
        before = _read_dict_cache(hashes_file, {})
        need_rebuild = corrupt_fallback or not db.exists() or not before or not search.compatible(db)

    with tempfile.TemporaryDirectory(dir=home / 'Workspace') as tmp:
        staged = Path(tmp) / 'index'
        try:
            cards, _, decisions, base_events, base_proofs, has_missing_groups = _base_snapshot_detail(home)
            _, pending, _ = _merge_queue(home, cards, decisions, base_events)
            docs = _project_docs(cards, aliases, pending)
            hashes = {i: digest(c) for i, c in docs.items()}
            if need_rebuild:
                search.rebuild(staged, docs.values())
        except Exception:
            with locked(home):
                return database(home)

        with locked(home):
            vcs_stamp_now, aliases_now, base_stamp_now, stamp_now, _, _, heads_now = _db_state(home)
            old = _read_dict_cache(marker, {})
            if db.exists() and old.get('stamp') == stamp_now and search.compatible(db):
                return db
            if vcs_stamp_now != vcs_stamp or aliases_now != aliases:
                return database(home)
            if stamp_now != stamp:
                _, pending_now, _ = _merge_queue(home, cards, decisions, base_events)
                docs_now = _project_docs(cards, aliases_now, pending_now)
                hashes_now = {i: digest(c) for i, c in docs_now.items()}
                if need_rebuild:
                    changed = [c for i, c in docs_now.items() if hashes_now[i] != hashes.get(i)]
                    removed = set(hashes) - set(hashes_now)
                    if changed or removed:
                        search.update(staged, changed, removed)
                pending, docs, hashes = pending_now, docs_now, hashes_now
            conflicts = [[c['scope'], c['id'], c['created_at']] for c in pending.values() if c['conflict']]
            if need_rebuild:
                marker.unlink(missing_ok=True)
                staged.chmod(0o600)
                os.replace(staged, db)
                fsync_dir(db.parent)
            else:
                before_now = _read_dict_cache(hashes_file, {})
                if not db.exists() or not before_now or not search.compatible(db):
                    return database(home)
                marker.unlink(missing_ok=True)
                try:
                    search.update(db, [c for i, c in docs.items() if hashes[i] != before_now.get(i)],
                                  set(before_now) - set(docs))
                except sqlite3.DatabaseError:
                    search.rebuild(db, docs.values())
            approved_count = len(docs) - len(pending)
            atomic(base_file, dump(_build_base_meta(
                base_stamp_now, cards, decisions, base_events,
                heads=heads_now, aliases=aliases_now, proofs=base_proofs,
                has_missing_groups=has_missing_groups)))
            atomic(hashes_file, dump(hashes))
            atomic(marker, dump(dict(stamp=stamp_now, base_stamp=base_stamp_now, conflicts=conflicts,
                                     pending_ids=sorted(pending), approved_count=approved_count)))
            return db


def _write(home, changes, rows, action, paths, batch=None):
    key = os.environ.get('WHYWEFT_OWNER_KEY')
    if not key or not Path(key).is_file():
        raise ValueError('Owner key required')
    vcs.verify(home)
    head = vcs.head(home)
    updates: dict[Path, str | None] = {}
    destinations = set()
    mode = policy.mode(home)
    for c in changes:
        check(c, c['category'] == '01')
        if mode == 'personal' and c['scope'] not in policy.AREAS:
            raise ValueError('Expected a personal area')
        if action in ('create', 'edit', 'approve', 'import') and c['status'] != 'superseded':
            policy.validate(c, mode)
        dest = path_for(home, c)
        key = normalize('NFC', str(dest)).casefold()
        old = paths.get(c['id'])
        if (key in destinations or dest.is_symlink()
                or (dest.exists() and (not old or not old.samefile(dest)))):
            raise ValueError('Card destination collision')
        destinations.add(key)
        if c['id'] in paths and paths[c['id']] != dest:
            updates[paths[c['id']]] = None
        updates[dest] = card_text(c)
    if rows:
        originals = {e['id']: e for e in vcs.events(home)}
        for row in rows:
            row['proof'] = vcs.proof(home, originals[row['id']])
    record = dict(action=action, date=now(), parent=head, events=rows, batch=batch,
                  changes=[dict(id=c['id'], revision=c['revision'], hash=digest(c)) for c in changes])
    log = home / 'Brain' / REVIEWS / (now() + '_' + uuid.uuid4().hex + '.md')
    updates[log] = '# ' + action + '\n\n~~~json\n' + dump(record) + '\n~~~\n'
    previous = {p: p.read_text() if p.exists() else None for p in updates}
    brain = home / 'Brain'
    try:
        for path, content in updates.items():
            if content is None:
                path.unlink()
            else:
                atomic(path, content)
        if head != vcs.head(home):
            raise ValueError('Main advanced, review again')
        oid = vcs.commit(home, action, paths=list(updates))
    except Exception as exc:
        try:
            if head == vcs.head(home):
                for p, text in previous.items():
                    if text is None:
                        p.unlink(missing_ok=True)
                    else:
                        atomic(p, text)
                prune_empty_brain_dirs(brain, [p for p, text in previous.items() if text is None])
        except Exception as rb_exc:
            exc.add_note('rollback failed: ' + type(rb_exc).__name__)
        raise
    removed = [path for path, content in updates.items() if content is None]
    if removed:
        prune_empty_brain_dirs(brain, removed)
    return {'commit': oid, 'ids': [c['id'] for c in changes], 'action': action}


def as_card(event, old=None, imported=False):
    c = {k: v for k, v in event.items() if k in EDITABLE}
    if c['category'] == '01':
        raise ValueError('Cannot accept a profile proposal')
    verified = event['created_at'] if imported else now()
    due = date.fromisoformat(verified) + timedelta(days=PERIOD[c['tier']])
    if old:
        c['supersedes'] = old['id'] + '@' + str(old['revision'])
    if event.get('derived_from'):
        c['derived_from'] = event['derived_from']
    c.update(id=old['id'] if old else 'c_' + digest(event['id'])[:28],
             revision=old['revision'] + 1 if old else 1, scope=event['scope'],
             created_at=old['created_at'] if old else event['created_at'],
             review_due=due.isoformat(), verified_at=None if imported else now(),
             recorded_by=event['tool'], source_event=event['id'],
             status='archived' if c['category'] == '90' else 'active')
    return c


def disposition(e, action):
    return dict(id=e['id'], digest=digest(e), tool=e['tool'], scope=e['scope'],
                subject=e['subject'], action=action)


def validate_links(cards, new):
    for ref in new.get('depends_on', []):
        target, rev = ref.split('@')
        dep = cards.get(target)
        if (not dep or dep['scope'] not in (new['scope'], 'global') or dep['id'] == new['id']
                or dep['status'] != 'active' or dep['category'] == '01' or dep['revision'] != int(rev)):
            raise ValueError('Missing, cross-scope or stale dependency')


def _validate_reason(reason, *, default=None):
    if reason is None:
        if default is not None:
            return default
        raise ValueError('Reason is required')
    if not isinstance(reason, str):
        raise ValueError('Invalid reason')
    text = safe(reason).strip()
    if not text or len(text.encode()) > 240 or '\n' in text:
        raise ValueError('Invalid reason')
    return text


def active_dependents(cards, target_ids):
    """Return sorted active cards directly or transitively depending on target_ids."""
    targets = set(target_ids)
    direct_refs: dict[str, list[str]] = {}
    rev_adj: dict[str, set[str]] = {}
    for cid, card in cards.items():
        if card['category'] == '01' or card['status'] != 'active' or cid in targets:
            continue
        for ref in card.get('depends_on', ()):
            dep_id, _, dep_rev = ref.rpartition('@')
            if not dep_id or not dep_rev.isdecimal():
                continue
            parent = cards.get(dep_id)
            if parent and parent['revision'] == int(dep_rev):
                rev_adj.setdefault(dep_id, set()).add(cid)
                if dep_id in targets:
                    direct_refs.setdefault(cid, []).append(ref)
    impacted: set[str] = set()
    stack = list(targets)
    while stack:
        cur = stack.pop()
        for child in rev_adj.get(cur, ()):
            if child not in targets and child not in impacted:
                impacted.add(child)
                stack.append(child)
    rows = []
    for cid in sorted(impacted):
        c = cards[cid]
        rows.append({
            'id': cid,
            'revision': c['revision'],
            'scope': c['scope'],
            'subject': c['subject'],
            'direct_refs': sorted(direct_refs.get(cid, [])),
            'transitive': cid not in direct_refs,
        })
    return rows


def _build_supersedes_changes(cards, new_card, old_ids, *, reason=None, today=None):
    if not isinstance(old_ids, (list, tuple)) or not old_ids:
        raise ValueError('Specify at least one card ID to supersede')
    cleaned = [slug(oid) for oid in old_ids]
    if len(set(cleaned)) != len(cleaned):
        raise ValueError('Duplicate card ID in supersede list')
    if new_card['category'] == '01' or new_card['status'] != 'active':
        raise ValueError('Replacement card must be an active non-identity card')
    day = today or now()
    if any(new_card.get(k) and new_card[k] <= day for k in ('valid_until', 'review_due')):
        raise ValueError('Replacement card is expired')
    new_ref = f"{new_card['id']}@{new_card['revision']}"
    reason_text = _validate_reason(reason, default=f'已被 {new_ref} 替代')
    superseded = []
    for oid in cleaned:
        if oid == new_card['id']:
            raise ValueError('Cannot supersede a card with itself')
        old = cards.get(oid)
        if not old or old['category'] == '01':
            raise ValueError(f'Unknown or protected card: {oid}')
        if old['status'] != 'active':
            raise ValueError(f'Card is not active: {oid}')
        if old['scope'] != new_card['scope']:
            raise ValueError('Cannot supersede across different scopes')
        c = old.copy()
        for k in _LIFECYCLE_FIELDS:
            c.pop(k, None)
        c['revision'] = old['revision'] + 1
        c['supersedes'] = f"{oid}@{old['revision']}"
        c['status'] = 'superseded'
        c['superseded_by'] = new_ref
        c['demoted_at'] = day
        c['demote_reason'] = reason_text
        c['verified_at'] = day
        superseded.append(c)
    merged = list(dict.fromkeys([
        *new_card.get('supersedes_cards', []),
        *(f"{c['id']}@{c['revision']}" for c in superseded),
    ]))
    new_card['supersedes_cards'] = merged
    return superseded


def decide(home, eid, action, edit=None, *, supersedes=None):
    vcs.require_owner(home)
    if supersedes and action != 'approve':
        raise ValueError('--supersedes is only valid for approve')
    flush(home)
    cards, paths, decisions, events, pending, held = snapshot(home)
    eid = slug(eid)
    if eid in decisions:
        if decisions[eid]['action'] == action:
            return {'already_decided': eid}
        raise ValueError('Event already decided')
    e = events[eid]
    if e.get('kind') != 'milestone':
        raise ValueError('Only ordinary milestones here')
    changes = []
    superseded_ids = []
    if action == 'approve':
        if eid not in pending:
            raise ValueError('Held proposal: submit a new, independently verified record')
        old = cards.get(e.get('target'))
        if old and old['category'] == '01':
            raise ValueError('Identity requires a separate signature')
        if edit:
            if set(edit) - EDITABLE:
                raise ValueError('Cannot edit protected metadata')
        c = as_card(dict(e, **(edit or {})), old)
        for origin in e.get('derived_from', []):
            parents = [a for a in cards.values() if a.get('source_event') == origin]
            if len(parents) != 1 or decisions.get(origin, {}).get('action') != 'approve':
                raise ValueError('Review original evidence first')
            parent = parents[0]
            ref = parent['id'] + '@' + str(parent['revision'])
            if ref not in c.setdefault('depends_on', []):
                c['depends_on'].append(ref)
        if c['id'] in cards and not old:
            raise ValueError('ID collision')
        sup_cards = []
        if supersedes:
            sup_cards = _build_supersedes_changes(cards, c, supersedes, today=now())
            superseded_ids = [s['id'] for s in sup_cards]
        post_cards = dict(cards, **{x['id']: x for x in [c, *sup_cards]})
        validate_links(post_cards, c)
        changes.append(c)
        changes.extend(sup_cards)
    if not vcs.published(home, [e]):
        raise ValueError('Sync the original event before signing')
    result = _write(home, changes, [disposition(e, action)], action, paths)
    if superseded_ids:
        result['superseded'] = superseded_ids
    return result


def publish(home, batch, ids):
    vcs.require_owner(home)
    cards, paths, decisions, events, _, _ = snapshot(home)
    selected = weave.selected(home, batch, ids, seal=False)
    originals = []
    for item in selected:
        e = dict(item, kind='import')
        check(e)
        if e['id'] in decisions:
            if decisions[e['id']]['digest'] != digest(e):
                raise ValueError('Original changed')
            continue
        if any(x['scope'] == e['scope'] and x['subject'].casefold() == e['subject'].casefold()
               for x in list(cards.values()) + list(decisions.values())):
            raise ValueError('Existing topic: reconcile explicitly instead of importing')
        if as_card(e, imported=True)['id'] in cards:
            raise ValueError('Import ID already used')
        policy.validate(e, policy.mode(home))
        originals.append(e)
    weave.selected(home, batch, ids)
    for e in originals:
        vcs.append(home, e)
    if originals and not vcs.published(home, originals):
        raise ValueError('Sync the prepared events, then repeat publish-import')
    if originals:
        result = _write(home, [as_card(e, imported=True) for e in originals],
                        [disposition(e, 'import') for e in originals], 'import', paths, batch)
    else:
        result = {'already_imported': ids}
    weave.finish(home, batch, ids)
    return result


def demote(home, cid=None, *, reason=None, preview=False, expired=False, grace_days=14,
           apply=None, today=None):
    """Demote a single active card or batch-demote expired/overdue active cards."""
    if bool(cid) == bool(expired):
        raise ValueError('Specify either a card ID or --expired')
    day = today or now()
    cards, paths, *_ = snapshot(home)
    head = vcs.head(home)
    brain = home / 'Brain'

    if cid is not None:
        if apply is not None:
            raise ValueError('--apply is only used with --expired')
        reason_text = _validate_reason(reason)
        cid = slug(cid)
        old = cards.get(cid)
        if not old or old['category'] == '01':
            raise ValueError('Use the separate profile command for identity fields')
        if old['status'] != 'active':
            raise ValueError('Only active cards can be demoted')
        c = old.copy()
        for k in _LIFECYCLE_FIELDS:
            c.pop(k, None)
        c['revision'] = old['revision'] + 1
        c['supersedes'] = f"{cid}@{old['revision']}"
        c['status'] = 'demoted'
        c['demoted_at'] = day
        c['demote_reason'] = reason_text
        c['verified_at'] = day
        affected = active_dependents(cards, [cid])
        from_rel = paths[cid].relative_to(brain).as_posix()
        to_rel = path_for(home, c).relative_to(brain).as_posix()
        report = {
            'mode': 'single',
            'head': head,
            'applied': False,
            'id': cid,
            'scope': old['scope'],
            'from_revision': old['revision'],
            'to_revision': c['revision'],
            'status': 'demoted',
            'demote_reason': reason_text,
            'from_path': from_rel,
            'to_path': to_rel,
            'affected_dependents': affected,
        }
        if preview:
            return report
        vcs.require_owner(home)
        res = _write(home, [c], [], 'demote', paths)
        report.update(applied=True, commit=res['commit'], ids=res['ids'], action=res['action'])
        return report

    if type(grace_days) is not int or not 0 <= grace_days <= 3650:
        raise ValueError('grace_days must be an integer between 0 and 3650')
    cutoff = (date.fromisoformat(day) - timedelta(days=grace_days)).isoformat()
    reason_override = _validate_reason(reason) if reason is not None else None
    candidates = []
    changes = []
    for key in sorted(cards):
        old = cards[key]
        if old['category'] == '01' or old['status'] != 'active':
            continue
        vu = old.get('valid_until')
        rd = old.get('review_due')
        vu_hit = bool(vu and vu <= cutoff)
        rd_hit = bool(rd and rd <= cutoff)
        if not (vu_hit or rd_hit):
            continue
        expired_by = 'both' if (vu_hit and rd_hit) else ('valid_until' if vu_hit else 'review_due')
        item_reason = reason_override or (
            f'有效期已过（valid_until={vu} <= {cutoff}）' if vu_hit
            else f'复核期已逾期（review_due={rd} <= {cutoff}）'
        )
        c = old.copy()
        for k in _LIFECYCLE_FIELDS:
            c.pop(k, None)
        c['revision'] = old['revision'] + 1
        c['supersedes'] = f"{key}@{old['revision']}"
        c['status'] = 'demoted'
        c['demoted_at'] = day
        c['demote_reason'] = item_reason
        c['verified_at'] = day
        changes.append(c)
        candidates.append({
            'id': key,
            'scope': old['scope'],
            'from_revision': old['revision'],
            'to_revision': c['revision'],
            'valid_until': vu,
            'review_due': rd,
            'expired_by': expired_by,
            'demote_reason': item_reason,
            'from_path': paths[key].relative_to(brain).as_posix(),
            'to_path': path_for(home, c).relative_to(brain).as_posix(),
        })
    affected = active_dependents(cards, [c['id'] for c in changes])
    report = {
        'mode': 'expired',
        'head': head,
        'today': day,
        'cutoff': cutoff,
        'grace_days': grace_days,
        'applied': False,
        'count': len(candidates),
        'candidates': candidates,
        'affected_dependents': affected,
    }
    if preview and apply is not None:
        raise ValueError('Choose either --preview or --apply')
    if apply is None or preview:
        return report
    if not isinstance(apply, str) or not _OID40.fullmatch(apply) or apply != head:
        raise ValueError('Preview the current main before signing')
    vcs.require_owner(home)
    vcs.verify(home)
    if not changes:
        return report
    res = _write(home, changes, [], 'demote-expired', paths)
    report.update(applied=True, commit=res['commit'], ids=res['ids'], action=res['action'])
    return report


def supersede(home, old_ids, by_id, *, reason=None, apply=None, today=None):
    """Preview (default read-only) or atomically supersede old cards by an active replacement card."""
    day = today or now()
    new_id = slug(by_id)
    cards, paths, *_ = snapshot(home)
    head = vcs.head(home)
    brain = home / 'Brain'
    new_old = cards.get(new_id)
    if not new_old or new_old['category'] == '01':
        raise ValueError('Unknown or protected replacement card')
    if new_old['status'] != 'active':
        raise ValueError('Replacement card must be active')

    updated_new = new_old.copy()
    updated_new['revision'] = new_old['revision'] + 1
    updated_new['supersedes'] = f"{new_id}@{new_old['revision']}"

    sup_cards = _build_supersedes_changes(cards, updated_new, old_ids, reason=reason, today=day)
    post_cards = dict(cards, **{c['id']: c for c in [updated_new, *sup_cards]})
    validate_links(post_cards, updated_new)

    affected = active_dependents(cards, [c['id'] for c in sup_cards])
    replacement_dependents = active_dependents(cards, [new_id])
    superseded_previews = [
        {
            'id': c['id'],
            'scope': c['scope'],
            'from_revision': cards[c['id']]['revision'],
            'to_revision': c['revision'],
            'superseded_by': c['superseded_by'],
            'demote_reason': c['demote_reason'],
            'from_path': paths[c['id']].relative_to(brain).as_posix(),
            'to_path': path_for(home, c).relative_to(brain).as_posix(),
        }
        for c in sup_cards
    ]
    report = {
        'head': head,
        'applied': False,
        'replacement': {
            'id': new_id,
            'scope': updated_new['scope'],
            'from_revision': new_old['revision'],
            'to_revision': updated_new['revision'],
            'supersedes_cards': list(updated_new.get('supersedes_cards', [])),
        },
        'superseded': superseded_previews,
        'affected_dependents': affected,
        'replacement_dependents': replacement_dependents,
    }
    if apply is None:
        return report
    if not isinstance(apply, str) or not _OID40.fullmatch(apply) or apply != head:
        raise ValueError('Preview the current main before signing')
    vcs.require_owner(home)
    vcs.verify(home)
    res = _write(home, [updated_new, *sup_cards], [], 'supersede', paths)
    report.update(applied=True, commit=res['commit'], ids=res['ids'], action=res['action'])
    return report


def owner_change(home, action, cid, data=None, *, supersedes=None):
    if supersedes and action != 'create':
        raise ValueError('--supersedes is only valid for create')
    cards, paths, *_ = snapshot(home)
    slug(cid)
    old = cards.get(cid)
    if action == 'hide-profile':
        if not old or old['category'] != '01':
            raise ValueError('Unknown identity field')
        c = dict(old, revision=old['revision'] + 1, status='revoked', body='已撤回')
        return _write(home, [c], [], action, paths)
    if action == 'profile':
        if old and old['category'] != '01':
            raise ValueError('ID already in use')
        c = dict(title=cid, subject=cid, body=data, category='01', tier='long',
                 scope='global', created_at=now(), review_due=None)
    elif action == 'create':
        if old or set(data) - EDITABLE - {'scope'}:
            raise ValueError('Duplicate ID or invalid fields')
        c = {'created_at': now(), 'tier': 'medium', 'subject': data['title'], **data}
    else:
        if not old or old['category'] == '01':
            raise ValueError('Use the separate profile command for identity fields')
        c = old.copy()
        if old['status'] in ('revoked', 'missing', 'demoted', 'superseded') and action == 'edit':
            raise ValueError('Cannot implicitly reactivate this version')
        if action == 'edit':
            if not data or set(data) - EDITABLE:
                raise ValueError('Only editable fields are allowed')
            c.update(data)
        if action == 'withdraw':
            if old['status'] == 'revoked':
                return {'already_withdrawn': cid, 'revision': old['revision']}
            for k in _LIFECYCLE_FIELDS:
                c.pop(k, None)
            c['revoked_at'] = now()
            raw_reason = data.get('reason') if isinstance(data, dict) else data
            if raw_reason is not None:
                c['revoke_reason'] = _validate_reason(raw_reason)
        if action == 'restore':
            if data is None:
                if old['status'] not in ('demoted', 'superseded', 'archived', 'revoked'):
                    raise ValueError('Card is already active or cannot be restored directly')
                c = old.copy()
            else:
                c = historical(home, data, cid)
                if c is None:
                    raise ValueError('Historical card missing')
                if c['scope'] != old['scope'] or c['id'] != cid:
                    raise ValueError('Wrong historical scope')
            for k in _LIFECYCLE_FIELDS:
                c.pop(k, None)
    if action in ('edit', 'restore', 'withdraw'):
        c['supersedes'] = cid + '@' + str(old['revision'])
    c.update(id=cid, revision=old['revision'] + 1 if old else 1, verified_at=now(),
             status='revoked' if action == 'withdraw' else 'active')
    changes = [c]
    superseded_ids = []
    if action != 'profile':
        if c['category'] == '90' and action != 'withdraw':
            c['status'] = 'archived'
        if c['category'] == '01':
            raise ValueError('Separate profile signature required')
        c['review_due'] = (date.fromisoformat(now()) + timedelta(days=PERIOD[c['tier']])).isoformat()
        if action == 'create' and supersedes:
            sup_cards = _build_supersedes_changes(cards, c, supersedes, today=now())
            superseded_ids = [s['id'] for s in sup_cards]
            changes.extend(sup_cards)
        if action != 'withdraw':
            post_cards = dict(cards, **{x['id']: x for x in changes})
            validate_links(post_cards, c)
    result = _write(home, changes, [], action, paths)
    if action in ('create', 'edit'):
        warnings = card_norm.format_warnings(c)
        if warnings:
            result['warnings'] = warnings
    if superseded_ids:
        result['superseded'] = superseded_ids
    return result


def synchronize(home):
    # Fetch current policy before sending local proposals. A failed push keeps
    # the signed local branch, retried by vcs.sync even with an empty queue.
    result = vcs.sync(home)
    if any(queue(home).glob('*.json')):
        flush(home)
        result = vcs.sync(home)
    if result['mode'] == 'synced':
        atomic(home / 'Workspace/last-sync.json',
               dump({'at': datetime.now(timezone.utc).isoformat(), 'main': result['main']}))
    return result


def apply_markdown(home, cid, raw):
    """Edit a copy without giving the editor access to the signed checkout."""
    cards = snapshot(home)[0]
    old, draft = cards[slug(cid)], parse(raw)
    immutable = lambda c: {k: v for k, v in c.items() if k not in EDITABLE}
    if immutable(old) != immutable(draft) or set(old) - set(draft):
        raise ValueError('Stale draft or protected metadata changed')
    changes = {k: v for k, v in draft.items() if k in EDITABLE and old.get(k) != v}
    if not changes:
        raise ValueError('Empty draft')
    return owner_change(home, 'edit', cid, changes)


def signed_card(home, oid, cid, names):
    """An ID can itself contain '__'. Resolve suffix matches using signed metadata."""
    blobs = vcs.read_blobs_at(home, oid, names)
    if blobs is None:
        raise ValueError('Unreadable card')
    matches = [(name, parse(raw.decode())) for name, raw in blobs.items()]
    matches = [(name, card) for name, card in matches if card['id'] == cid]
    if len(matches) > 1:
        raise ValueError('Ambiguous historical record')
    return matches[0] if matches else (None, None)


def historical(home, oid, cid):
    if not re.fullmatch('[a-f0-9]{40}', oid) or not vcs._ancestor(home, oid, vcs.head(home)):
        raise ValueError('Use a full main ancestor commit ID')
    names = vcs._git(home, 'ls-tree', '-rz', '--name-only', oid).split('\0')
    suffix = '__' + slug(cid) + '.md'
    return signed_card(home, oid, cid, [n for n in names if n.endswith(suffix)])[1]


def undo(home, oid, apply=False):
    """Compensate for a signed batch. Do not revert decisions or device keys."""
    cards, paths, *_ = snapshot(home)
    if not re.fullmatch('[a-f0-9]{40}', oid) or not vcs._ancestor(home, oid, vcs.head(home)):
        raise ValueError('Expected a signed batch on main')
    logs = vcs._git(home, 'diff-tree', '--no-commit-id', '--name-only', '-r', '-z',
                    '--diff-filter=A', oid, '--', REVIEWS).strip('\0').split('\0')
    if len(logs) != 1 or not logs[0]:
        raise ValueError('Not a card batch')
    batch = json.loads(vcs._git(home, 'show', oid + ':' + logs[0]).split('\n~~~json\n')[1].split('\n~~~')[0])
    if not batch['changes'] or batch['action'] in ('profile', 'hide-profile'):
        raise ValueError('Handle identity or non-card decisions separately')
    changes = []
    for item in batch['changes']:
        cid = item['id']
        current = cards[cid]
        if current['revision'] != item['revision'] or current['category'] == '01':
            raise ValueError('Card has newer edits. Reconcile individually')
        previous = historical(home, batch['parent'], cid)
        if previous and previous['status'] == 'active':
            raise ValueError('Use restore after explicitly checking the earlier version')
        changes.append(dict(current, status='revoked', revision=current['revision'] + 1,
                            supersedes=cid + '@' + str(current['revision'])))
    impacted = {c['id'] for c in changes}
    while True:
        affected = {c['id'] for c in cards.values() if any(
            ref.partition('@')[0] in impacted for ref in c.get('depends_on', []))}
        if affected <= impacted:
            break
        impacted |= affected
    if not apply:
        return {'withdraw': [c['id'] for c in changes],
                'check_dependents': sorted(impacted - {c['id'] for c in changes})}
    return _write(home, changes, [], 'undo', paths, batch=oid)
