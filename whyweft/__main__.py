"""Owner CLI and scoped adapters. Run with python3 -m whyweft."""
import argparse
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

from . import api, layout, store, vcs, weave
from .common import dump, locked, slug


def cli():
    p = argparse.ArgumentParser(prog='whyweft', description='Whyweft · 本地文件记忆库')
    local = Path.home() / 'WhyweftLocal'
    default = local if (local / 'Workspace/vcs/state.json').is_file() else Path.home() / 'Documents/Whyweft'
    p.add_argument('--home', type=Path, default=default)
    sub = p.add_subparsers(dest='command', required=True)
    init = sub.add_parser('init', help='Create a local vault using WHYWEFT_OWNER_KEY')
    init.add_argument('--device', required=True)
    for cmd in ('status', 'sync', 'reindex'):
        sub.add_parser(cmd)
    sub.add_parser('review-queue', help='Owner-only compact list of pending proposals')
    uh = sub.add_parser('upgrade-hosts', help='Regenerate all agent wiring from the authoritative protocol')
    uh.add_argument('--tools', nargs='+')
    uh.set_defaults(handler=lambda h, a: __import__('whyweft.hosts', fromlist=['upgrade_hosts']).upgrade_hosts(h, a.tools))
    review = sub.add_parser('review', help='Owner-only queue and evidence')
    review.add_argument('--scope')
    review.add_argument('--show', action='store_true')
    undo = sub.add_parser('undo', help='Preview or withdraw a whole batch of new cards')
    undo.add_argument('commit')
    undo.add_argument('--apply', action='store_true')
    undo.set_defaults(handler=lambda h, a: store.undo(h, a.commit, a.apply))
    for cmd in ('profile', 'hide-profile', 'create', 'edit', 'withdraw', 'restore', 'approve', 'reject', 'show'):
        a = sub.add_parser(cmd)
        a.add_argument('id')
        if cmd in ('create', 'edit', 'profile', 'approve'):
            a.add_argument('--file', type=Path, required=cmd != 'approve')
        if cmd == 'restore':
            a.add_argument('commit')
    batch = sub.add_parser('publish-import', help='Sign exactly the selected candidate IDs')
    batch.add_argument('batch')
    batch.add_argument('ids', nargs='+')
    a = sub.add_parser('call', help='Owner-only local call, JSON via --file or stdin')
    a.add_argument('tool')
    a.add_argument('scope')
    a.add_argument('action', choices=['open','search','read','submit','suggest','mark'])
    a.add_argument('--file', type=Path)
    a.add_argument('--profile', action='append', default=[])
    vcs.commands(sub)
    weave.commands(sub)
    from . import bridge, maintenance
    bridge.commands(sub)
    maintenance.commands(sub)
    return p


def run(h, a):
    cmd = a.command
    if cmd == 'init':
        key = os.environ.get('WHYWEFT_OWNER_KEY')
        if not key:
            raise ValueError('Specify WHYWEFT_OWNER_KEY (OpenSSH Ed25519)')
        return layout.initialize(h, Path(key).expanduser().resolve(), a.device)
    if cmd not in ('discover', 'device-key', 'join', 'client', 'mcp'):
        if not (h / 'Workspace/vcs/state.json').is_file():
            raise ValueError('Initialize a vault first')
    if hasattr(a, 'handler'):
        return a.handler(h, a)
    if cmd == 'call':
        data = a.file.read_text() if a.file else ('' if sys.stdin.isatty() else sys.stdin.read(65537))
        if len(data) > 65536:
            raise ValueError('Too much input')
        return api.call(h, a.tool, a.scope, a.action, json.loads(data or '{}'), a.profile)
    if cmd == 'sync':
        return store.synchronize(h)
    if cmd == 'reindex':
        store.database(h, force=True)
        return {'rebuilt': True, 'main': vcs.head(h)}
    if cmd == 'review-queue':
        _, _, _, _, pending, _ = store.snapshot(h)
        rows = []
        for e in sorted(pending.values(), key=lambda e: e['created_at']):
            rows.append(dict(id=e['id'], tool=e['tool'], scope=e['scope'],
                             stage=e.get('stage'), title=e['title'],
                             created_at=e['created_at'], category=e.get('category'),
                             tier=e.get('tier'), subject=e.get('subject'),
                             body=e.get('body', ''), sources=e.get('sources', []),
                             conflict=bool(e.get('conflict')),
                             depends_on=e.get('depends_on', []),
                             derived_from=e.get('derived_from', [])))
        return {'pending': rows}
    if cmd in ('status', 'review', 'show'):
        cards, paths, decisions, events, pending, held = store.snapshot(h)
        if cmd == 'show':
            return cards[slug(a.id)]
        if cmd == 'status':
            return dict(main=vcs.head(h), cards=len(cards), decisions=len(decisions),
                        events=len(events), pending=len(pending), held=len(held),
                        unflushed=len(list(store.queue(h).glob('*.json'))),
                        missing=[i for i,c in cards.items() if c['status']=='missing'])
        return [c if a.show else {k: c[k] for k in
                ('id','tool','title','scope','created_at','hold','target','base','conflict') if k in c}
                for c in [*pending.values(), *held.values()] if not a.scope or a.scope == c['scope']]
    if cmd == 'publish-import':
        return store.publish(h, a.batch, a.ids)
    data = None
    if getattr(a, 'file', None):
        if a.file.resolve().is_relative_to(h):
            raise ValueError('Use an external draft')
        raw = a.file.read_text()
        if cmd == 'edit' and raw.startswith('---\n'):
            return store.apply_markdown(h, a.id, raw)
        data = raw.strip() if cmd == 'profile' else json.loads(raw)
    if cmd in ('approve', 'reject'):
        return store.decide(h, a.id, cmd, data)
    if cmd == 'restore':
        data = a.commit
    return store.owner_change(h, cmd, a.id, data)


def main():
    os.umask(0o077)
    a = cli().parse_args()
    home = a.home.expanduser().resolve()
    try:
        if getattr(a, 'unlocked', False) or a.command == 'discover':
            result = run(home, a)
        else:
            with locked(home):
                result = run(home, a)
        if result is not None:
            print(dump(result))
    except (ValueError, OSError, TypeError, KeyError, IndexError, AttributeError,
            sqlite3.Error, subprocess.SubprocessError) as exc:
        err = str(exc) if type(exc) is ValueError else f'Check input or local state ({type(exc).__name__})'
        print(dump({'error': err}), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
