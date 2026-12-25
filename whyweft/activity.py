"""Bounded local broker observations. No queries, card contents, paths or grant IDs."""
import fcntl
import os
import re
import stat
import sys
import time

from .common import artifact_digest, atomic, dump, read

TOOLS = ('codex', 'claude', 'gemini', 'antigravity', 'deepseek-harness', 'workbuddy')
ACTIONS = ('open', 'search', 'read', 'submit')
LIMIT = 128
OVERDUE_SECONDS = 900
OVERDUE_RESERVE = LIMIT // 2
_ERRORS = (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError, IndexError)
_FILE = 'agent-activity.json'
_SCOPE_SOURCES = ('explicit', 'cwd', 'global_fallback', 'default')


def _trim_expected(expected, now):
    while len(expected) > LIMIT:
        cutoff = now - OVERDUE_SECONDS
        overdue = [k for k, v in expected.items() if v['at'] <= cutoff]
        fresh = [k for k, v in expected.items() if v['at'] > cutoff]
        pool = fresh if fresh and len(overdue) <= OVERDUE_RESERVE else (overdue or expected)
        del expected[min(pool, key=lambda key: (expected[key]['at'], key))]


def _load(workspace):
    if workspace.is_symlink():
        raise ValueError('Unexpected workspace link')
    path = workspace / _FILE
    if path.is_symlink() or (path.exists() and (
            not stat.S_ISREG(path.stat().st_mode) or path.stat().st_size > 131072)):
        raise ValueError('Invalid activity file')
    state = read(path, dict(agents={}, expected={}, deliveries={}))
    if set(state) != {'agents', 'expected', 'deliveries'} or not all(
            isinstance(v, dict) for v in state.values()):
        raise ValueError('Invalid activity state')
    return state


def _update(state, tool, scope, action, data, result, now, scope_source=None):
    row = state['agents'].setdefault(tool, {})
    if result is None:
        row.update(last_failure=now, failed_action=action)
        return
    skipped = action == 'submit' and 'skipped' in result
    row['last_skipped' if skipped else 'last_' + action] = now
    if action == 'open':
        row['last_scope'] = 'global' if scope == 'global' else 'project'
    if scope_source in _SCOPE_SOURCES:
        row['last_scope_source'] = scope_source
    if action == 'submit' or (action == 'open' and 'expect_stage' in data):
        stage = data['stage'] if action == 'submit' else data['expect_stage']
        key = artifact_digest('milestone', [tool, scope, data['task'], stage])
        if action == 'submit':
            state['expected'].pop(key, None)
        else:
            state['expected'].setdefault(key, dict(tool=tool, at=now))
    if (action == 'read' and result.get('status') == '未核实' and result.get('body')
            and result.get('tool') in TOOLS and result['tool'] != tool):
        digest = artifact_digest('proposal', result['id'])
        key = artifact_digest('delivery', [digest, result['revision'], tool])
        full = not data.get('offset') and result['next'] is None
        deliveries = state['deliveries']
        if full or deliveries.get(key, {}).get('coverage') != 'full':
            deliveries[key] = dict(proposal=digest, revision=result['revision'],
                                   sender=result['tool'], reader=tool, at=now,
                                   coverage='full' if full else 'partial')
    _trim_expected(state['expected'], now)
    deliveries = state['deliveries']
    while len(deliveries) > LIMIT:
        del deliveries[min(deliveries, key=lambda key: (deliveries[key]['at'], key))]


def record(home, tool, scope, action, data, result, *, now=None, scope_source=None):
    """Serialize observers outside the vault lock. Never fail a request on diagnostics."""
    if tool not in TOOLS or action not in ACTIONS:
        return
    workspace = home / 'Workspace'
    try:
        fd = os.open(workspace, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            state = _load(workspace)
            before = dump(state)
            _update(state, tool, scope, action, data, result, int(time.time()) if now is None else now,
                    scope_source=scope_source)
            after = dump(state)
            if before != after:
                atomic(workspace / _FILE, after)
        finally:
            os.close(fd)
    except _ERRORS:
        print('Whyweft: agent activity unavailable', file=sys.stderr)


def _valid_timestamp(value) -> bool:
    return type(value) is int and 0 <= value < 2**63


def _proposal_filter_meta(deliveries: list[dict], *, invalid: bool = False) -> dict:
    if invalid:
        return {
            'matched': False,
            'count': 0,
            'detail': '本地活动日志损坏，无法核对跨端读取记录',
        }
    count = len(deliveries)
    if count:
        return {
            'matched': True,
            'count': count,
            'detail': f'已找到 {count} 条跨端读取记录',
        }
    return {
        'matched': False,
        'count': 0,
        'detail': '未找到该提案的跨端读取记录（尚未被其他宿主读取、读取未完成或记录已滚动淘汰）',
    }


def report(home, proposal=None, *, now=None):
    """Project only validated scalar fields, even if the local cache was edited."""
    if proposal is not None and not re.fullmatch(r'p_[0-9a-f]{32}', proposal):
        raise ValueError('Expected a proposal ID')
    now = int(time.time()) if now is None else now
    try:
        state = _load(home / 'Workspace')
        raw_agents = state['agents']
        raw_expected = state['expected']
        raw_deliveries = state['deliveries']
        for tool in TOOLS:
            if tool in raw_agents and not isinstance(raw_agents[tool], dict):
                raise ValueError('Invalid agent row')
        expected_by_tool: dict[str, list[int]] = {tool: [] for tool in TOOLS}
        for entry in raw_expected.values():
            if not isinstance(entry, dict) or 'tool' not in entry or not _valid_timestamp(entry.get('at')):
                raise ValueError('Invalid expected milestone entry')
            entry_tool = entry['tool']
            if entry_tool in expected_by_tool:
                expected_by_tool[entry_tool].append(entry['at'])
        agents = {}
        for tool in TOOLS:
            row = raw_agents.get(tool, {})
            values = {}
            for key in (*ACTIONS, 'failure', 'skipped'):
                stamp = row.get('last_' + key)
                if _valid_timestamp(stamp):
                    values['last_' + key] = stamp
            if row.get('failed_action') in ACTIONS:
                values['failed_action'] = row['failed_action']
            if row.get('last_scope') in ('global', 'project'):
                values['last_scope'] = row['last_scope']
            if row.get('last_scope_source') in _SCOPE_SOURCES:
                values['last_scope_source'] = row['last_scope_source']
            times = expected_by_tool[tool]
            agents[tool] = dict(values, outstanding=len(times),
                                overdue=sum(t <= now - OVERDUE_SECONDS for t in times))
        deliveries = []
        target_digest = artifact_digest('proposal', proposal) if proposal else None
        for item in raw_deliveries.values():
            if not isinstance(item, dict) or not isinstance(item.get('proposal'), str):
                raise ValueError('Invalid delivery entry')
            if target_digest and item['proposal'] != target_digest:
                continue
            sender = item.get('sender')
            reader = item.get('reader')
            if (sender in TOOLS and reader in TOOLS and sender != reader
                    and item.get('coverage') in ('partial', 'full')
                    and _valid_timestamp(item.get('at'))
                    and type(item.get('revision')) is int and item['revision'] >= 1):
                deliveries.append({k: item[k] for k in ('sender', 'reader', 'revision', 'coverage', 'at')})
        deliveries.sort(key=lambda x: x['at'], reverse=True)
        has_known_activity = any(t in raw_agents for t in TOOLS) or any(expected_by_tool.values()) or bool(deliveries)
        result = dict(status='ok' if has_known_activity else 'empty', agents=agents, deliveries=deliveries)
        if proposal is not None:
            result['proposal_filter'] = _proposal_filter_meta(deliveries)
        return result
    except _ERRORS:
        result = dict(status='invalid', agents={}, deliveries=[])
        if proposal is not None:
            result['proposal_filter'] = _proposal_filter_meta([], invalid=True)
        return result
