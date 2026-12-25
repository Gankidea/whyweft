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


def _update(state, tool, scope, action, data, result, now):
    row = state['agents'].setdefault(tool, {})
    if result is None:
        row.update(last_failure=now, failed_action=action)
        return
    skipped = action == 'submit' and 'skipped' in result
    row['last_skipped' if skipped else 'last_' + action] = now
    if action == 'open':
        row['last_scope'] = 'global' if scope == 'global' else 'project'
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


def record(home, tool, scope, action, data, result, *, now=None):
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
            _update(state, tool, scope, action, data, result, int(time.time()) if now is None else now)
            after = dump(state)
            if before != after:
                atomic(workspace / _FILE, after)
        finally:
            os.close(fd)
    except _ERRORS:
        print('Whyweft: agent activity unavailable', file=sys.stderr)


def report(home, proposal=None, *, now=None):
    """Project only validated scalar fields, even if the local cache was edited."""
    if proposal is not None and not re.fullmatch(r'p_[0-9a-f]{32}', proposal):
        raise ValueError('Expected a proposal ID')
    now = int(time.time()) if now is None else now
    try:
        state = _load(home / 'Workspace')
        agents = {}
        for tool in TOOLS:
            row = state['agents'].get(tool, {})
            values = {}
            for key in (*ACTIONS, 'failure', 'skipped'):
                stamp = row.get('last_' + key)
                if type(stamp) is int:
                    values['last_' + key] = stamp
            if row.get('failed_action') in ACTIONS:
                values['failed_action'] = row['failed_action']
            if row.get('last_scope') in ('global', 'project'):
                values['last_scope'] = row['last_scope']
            times = [v['at'] for v in state['expected'].values() if v['tool'] == tool]
            agents[tool] = dict(values, outstanding=len(times),
                                overdue=sum(t <= now - OVERDUE_SECONDS for t in times))
        deliveries = []
        for item in state['deliveries'].values():
            if proposal and item['proposal'] != artifact_digest('proposal', proposal):
                continue
            if (item['sender'] in TOOLS and item['reader'] in TOOLS
                    and item['coverage'] in ('partial', 'full')
                    and type(item['at']) is int and type(item['revision']) is int):
                deliveries.append({k: item[k] for k in ('sender', 'reader', 'revision', 'coverage', 'at')})
        deliveries.sort(key=lambda x: x['at'], reverse=True)
        return dict(status='ok' if state['agents'] else 'empty', agents=agents, deliveries=deliveries)
    except _ERRORS:
        return dict(status='invalid', agents={}, deliveries=[])
