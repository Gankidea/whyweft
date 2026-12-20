"""Human-readable records, owner decisions and projection of live proposals."""
import hashlib
import os
import re
import sqlite3
import tempfile
import uuid
from datetime import datetime, timezone, date, timedelta
from pathlib import Path
import json

from . import search, vcs, weave
from .common import atomic, safe, dump, locked, read, read_cache, slug, fsync_dir
from .layout import CATS, TOPICS

PERIOD = {'short': 7, 'medium': 45, 'long': 180}
STAGES = ('decision', 'test', 'delivery')
REVIEWS = '99_系统/审核记录'
EDITABLE = {'title', 'body', 'category', 'tier', 'subject', 'tags', 'depends_on',
            'sources', 'valid_until', 'section'}
_FIELD_KEY = re.compile(r'[a-z_]+')
_DEP_REF = re.compile(r'[a-zA-Z0-9_-]{1,80}@[1-9][0-9]*')
_TITLE_SAFE = re.compile(r'[^\w-]+')
_OID40 = re.compile(r'[a-f0-9]{40}')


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
    for key in ('valid_until', 'created_at', 'review_due', 'verified_at'):
        if doc.get(key):
            date.fromisoformat(doc[key])
    safe(dump({k: v for k, v in doc.items() if k not in ('body', 'title', 'subject')}))


def path_for(home, c):
    title = _TITLE_SAFE.sub('_', c['title'])[:38]
    folder = home / 'Brain' / CATS[c['category']]
    if c['category'] == '40':
        folder /= slug(c['scope'])
    if c.get('section'):
        folder /= c['section']
    return folder / (c['created_at'] + '_' + title + '__' + slug(c['id']) + '.md')


def records(home):
    brain = home / 'Brain'
    cards, paths, decisions = {}, {}, {}
    for path in (p for name in TOPICS for p in (brain / name).rglob('*.md')):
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
        elif '__' in path.name and parts[0] in TOPICS:
            card = parse(path.read_text())
            check(card, identity=parts[0] == CATS['01'])
            if card['id'] in cards or CATS[card['category']] != parts[0]:
                raise ValueError('Duplicate card or mismatched category')
            cards[card['id']] = card
            paths[card['id']] = path
    return cards, paths, decisions


def queue(home):
    return home / 'Workspace/queue'


def submit(home, tool, scope, data, *, state=None, trust=None):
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
    if target and (not slug(target) or type(data.get('base')) is not int or data['base'] < 1):
        raise ValueError('Supply target and base revision')
    if data.get('category') == '01':
        raise ValueError('Use the private identity suggestion inbox')
    e = dict(category='02', subject=data['title'], tier='short', sources=[], tags=[],
             depends_on=[], derived_from=[])
    e.update(data)
    e.update(tool=slug(tool), scope=slug(scope), created_at=now(), kind='milestone')
    e['id'] = 'p_' + digest([tool, scope, task, stage, data.get('event_key') or data])[:32]
    check(e)
    path = queue(home) / (e['id'] + '.json')
    old = read(path) or read(home / 'Workspace/receipts' / path.name)
    if old:
        if dict(old, created_at=e['created_at']) != dict(e, recorded_at=old['recorded_at']):
            raise ValueError('Event key reused for different content')
        return {'id': e['id'], 'duplicate': True}
    e['recorded_at'] = datetime.now(timezone.utc).isoformat()
    atomic(path, dump(e))
    return {'id': e['id'], 'queued': True}


def flush(home):
    for path in sorted(queue(home).glob('*.json')):
        e = read(path)
        check(e)
        if path.stem != e['id'] or e.get('kind') != 'milestone':
            raise ValueError('Invalid local queue record')
        vcs.append(home, e)
        os.replace(path, home / 'Workspace/receipts' / path.name)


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
        if explain:
            row['explanation'] = explain_proposal(c, cards, decisions, events, pending=pending, today=today)
        rows.append(row)
    return rows


def _base_snapshot(home, *, _verified=False, ctx=None):
    valid_ctx = ctx is not None and ctx.get('home') == Path(home).resolve()
    state = ctx['state'] if valid_ctx and ctx.get('state') is not None else None
    trust = ctx['trust'] if valid_ctx and ctx.get('trust') is not None else None
    heads = ctx['heads'] if valid_ctx and ctx.get('heads') is not None else None
    if not _verified and not (valid_ctx and ctx.get('verified')):
        vcs.verify(home, state=state)
    cards, paths, decisions = records(home)
    events, proofs = {}, {}
    for event, proof in vcs.envelopes(home, state=state, trust=trust, heads=heads):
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
    return vcs_stamp, aliases, base_stamp, stamp, queue_raw


def _build_base_meta(base_stamp, cards, decisions, base_events):
    rejected = {i for i, x in decisions.items() if x['action'] == 'reject'}
    current_sources = {c.get('source_event'): c for c in cards.values() if c.get('source_event')}
    retired = {i for i, d in decisions.items() if d['action'] == 'approve'
               and current_sources.get(i, {}).get('status') != 'active'}
    undecided_base_events = {}
    decided_base_meta = {}
    for eid, ev in base_events.items():
        if eid in decisions:
            row = [digest(ev), ev.get('scope'), ev.get('kind')]
            if ev.get('derived_from'):
                row.append(list(ev['derived_from']))
            decided_base_meta[eid] = row
        else:
            undecided_base_events[eid] = ev
    return {
        'version': 1,
        'base_stamp': base_stamp,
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
        'decided_base_meta': decided_base_meta,
    }


def _valid_base_meta(meta, base_stamp):
    if not isinstance(meta, dict) or meta.get('version') != 1 or meta.get('base_stamp') != base_stamp:
        return False
    list_keys = ('profile_ids', 'profile_subject_hashes', 'non_nfkc_subjects',
                 'decision_ids', 'denied', 'derived_seeds')
    dict_keys = ('source_cards', 'undecided_base_events', 'decided_base_meta')
    return (all(isinstance(meta.get(k), list) for k in list_keys)
            and all(isinstance(meta.get(k), dict) for k in dict_keys))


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

    undecided_base = base_meta['undecided_base_events']
    decided_base = base_meta['decided_base_meta']
    decision_ids = set(base_meta['decision_ids'])
    profile_ids = set(base_meta['profile_ids'])
    profile_subject_hashes = set(base_meta['profile_subject_hashes'])
    non_nfkc_subjects = {(s, subj) for s, subj in base_meta['non_nfkc_subjects']}
    denied = {(s, subj) for s, subj in base_meta['denied']}
    source_cards = base_meta['source_cards']

    try:
        with search.open_reader(db) as conn:
            approved_count, existing_pending = search.index_summary(conn)
            if (approved_count != old_approved_count
                    or existing_pending != set(old_pending)
                    or len(before) != approved_count + len(existing_pending)
                    or not existing_pending <= before.keys()):
                return None, True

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
                    target = {'category': '01'} if tid in profile_ids else search.approved_card(conn, tid)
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
                        digest([key[0], key[1]]) in profile_subject_hashes
                        or key in non_nfkc_subjects
                        or search.approved_subject_exists(conn, e['scope'], e['subject'])
                    )
                    pending[i] = dict(e, depends_on=refs, pending=True, revision=1, status='active',
                                      conflict=bool(tid or has_subject))

            for pid in pending:
                if pid in profile_ids or search.approved_card(conn, pid) is not None:
                    raise ValueError('Proposal collision with official card')
    except sqlite3.DatabaseError:
        return None, True

    approved_hash_keys = before.keys() - existing_pending
    if set(pending).intersection(approved_hash_keys):
        raise ValueError('Proposal collision with official card')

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


def _project_docs(cards, aliases, pending):
    docs = {i: c for i, c in cards.items() if c['category'] != '01'}
    # Local vocabulary affects only approved global search projections, never source cards.
    for i, card in docs.items():
        if card['scope'] == 'global' and card['subject'] in aliases:
            extra = aliases[card['subject']]
            if (not isinstance(extra, list) or len(extra) > 24 or
                    any(not isinstance(t, str) or not 0 < len(t) <= 64 for t in extra)):
                raise ValueError('Invalid search aliases')
            docs[i] = dict(card, tags=card.get('tags', []) + [safe(t) for t in extra])
    docs.update(pending)
    return docs


def database_if_ready(home, *, ctx=None, sync_queue=False):
    """Return the index path when up to date and schema-compatible, else None."""
    db = home / 'Workspace/search.sqlite'
    marker = home / 'Workspace/search.json'
    _, _, base_stamp, stamp, queue_raw = _db_state(home, ctx=ctx)
    old = _read_dict_cache(marker, {})
    if db.exists() and old.get('stamp') == stamp and search.compatible(db):
        return db
    if sync_queue:
        hashes_file = home / 'Workspace/search.hashes'
        base_file = home / 'Workspace/search.base.json'
        synced, _ = _try_queue_sync(db, marker, hashes_file, base_file, base_stamp, stamp, old, queue_raw)
        if synced is not None:
            return synced
    return None


def database(home, force=False, *, ctx=None, snapshot=None):
    """Cache keyed by verified branch heads. Never index profile or staging."""
    db = home / 'Workspace/search.sqlite'
    marker = home / 'Workspace/search.json'
    hashes_file = home / 'Workspace/search.hashes'
    base_file = home / 'Workspace/search.base.json'
    _, aliases, base_stamp, stamp, queue_raw = _db_state(home, ctx=ctx)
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
    base_events = None
    if snapshot is not None:
        cards, _, decisions, events, pending, _ = snapshot
        valid_ctx = ctx is not None and ctx.get('home') == Path(home).resolve()
        if valid_ctx and '_base_events' in ctx:
            base_events = ctx['_base_events']
        elif not queue_raw:
            base_events = events
    else:
        cards, _, decisions, base_events = _base_snapshot(home, _verified=True, ctx=ctx)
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
        atomic(base_file, dump(_build_base_meta(base_stamp, cards, decisions, base_events)))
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
        vcs_stamp, aliases, base_stamp, stamp, queue_raw = _db_state(home)
        old = _read_dict_cache(marker, {})
        if db.exists() and old.get('stamp') == stamp and search.compatible(db):
            return db
        synced, corrupt_fallback = _try_queue_sync(
            db, marker, hashes_file, base_file, base_stamp, stamp, old, queue_raw)
        if synced is not None:
            return synced
        before = _read_dict_cache(hashes_file, {})
        need_rebuild = corrupt_fallback or not db.exists() or not before or not search.compatible(db)

    with tempfile.TemporaryDirectory(dir=home / 'Workspace') as tmp:
        staged = Path(tmp) / 'index'
        try:
            cards, _, decisions, base_events = _base_snapshot(home)
            _, pending, _ = _merge_queue(home, cards, decisions, base_events)
            docs = _project_docs(cards, aliases, pending)
            hashes = {i: digest(c) for i, c in docs.items()}
            if need_rebuild:
                search.rebuild(staged, docs.values())
        except Exception:
            with locked(home):
                return database(home)

        with locked(home):
            vcs_stamp_now, aliases_now, base_stamp_now, stamp_now, _ = _db_state(home)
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
            atomic(base_file, dump(_build_base_meta(base_stamp_now, cards, decisions, base_events)))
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
    for c in changes:
        check(c, c['category'] == '01')
        dest = path_for(home, c)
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
        except Exception as rb_exc:
            exc.add_note('rollback failed: ' + type(rb_exc).__name__)
        raise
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


def decide(home, eid, action, edit=None):
    vcs.require_owner(home)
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
        validate_links(cards, c)
        changes.append(c)
    if not vcs.published(home, [e]):
        raise ValueError('Sync the original event before signing')
    return _write(home, changes, [disposition(e, action)], action, paths)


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


def owner_change(home, action, cid, data=None):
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
        if old['status'] in ('revoked', 'missing') and action == 'edit':
            raise ValueError('Cannot implicitly reactivate this version')
        if action == 'edit':
            if not data or set(data) - EDITABLE:
                raise ValueError('Only editable fields are allowed')
            c.update(data)
        if action == 'restore':
            c = historical(home, data, cid)
            if c is None:
                raise ValueError('Historical card missing')
            if c['scope'] != old['scope'] or c['id'] != cid:
                raise ValueError('Wrong historical scope')
    if action in ('edit', 'restore'):
        c['supersedes'] = cid + '@' + str(old['revision'])
    c.update(id=cid, revision=old['revision'] + 1 if old else 1, verified_at=now(),
             status='revoked' if action == 'withdraw' else 'active')
    if action != 'profile':
        if c['category'] == '90' and action != 'withdraw':
            c['status'] = 'archived'
        if c['category'] == '01':
            raise ValueError('Separate profile signature required')
        c['review_due'] = (date.fromisoformat(now()) + timedelta(days=PERIOD[c['tier']])).isoformat()
        if action != 'withdraw':
            validate_links(cards, c)
    return _write(home, [c], [], action, paths)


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


def historical(home, oid, cid):
    if not re.fullmatch('[a-f0-9]{40}', oid) or not vcs._ancestor(home, oid, vcs.head(home)):
        raise ValueError('Use a full main ancestor commit ID')
    names = vcs._git(home, 'ls-tree', '-rz', '--name-only', oid).split('\0')
    matches = [n for n in names if n.endswith('__' + slug(cid) + '.md')]
    if not matches:
        return None
    if len(matches) != 1:
        raise ValueError('Ambiguous historical record')
    return parse(vcs._git(home, 'show', oid + ':' + matches[0]))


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
