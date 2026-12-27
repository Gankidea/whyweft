"""Owner CLI and scoped adapters. Run with python3 -m whyweft."""
import argparse
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

from . import __version__, api, bridge, bundle, doctor, hosts, layout, maintenance, normalize, policy, receipts, retrieval, store, vcs, weave
from .common import artifact_loads, dump, locked, slug


def cli():
    p = argparse.ArgumentParser(prog='whyweft', description='Whyweft · 本地文件记忆库')
    p.add_argument('--version', action='version', version='%(prog)s ' + __version__)
    local = Path.home() / 'WhyweftLocal'
    default = local if (local / 'Workspace/vcs/state.json').is_file() else Path.home() / 'Documents/Whyweft'
    p.add_argument('--home', type=Path, default=default)
    sub = p.add_subparsers(dest='command', required=True)
    compact = sub.add_parser('compact-layout', help='Preview grouping signed cards and retiring default indexes')
    compact.add_argument('--apply', metavar='REVIEWED_HEAD', help='Owner only, sign the reviewed cleanup')
    compact.set_defaults(handler=lambda h, a: layout.compact(h, a.apply))
    init = sub.add_parser('init', help='Create a local vault using WHYWEFT_OWNER_KEY')
    init.add_argument('--device', required=True)
    init.add_argument('--personal', action='store_true', help='Initialize a separate, local-only personal vault')
    fmt = sub.add_parser('enforce-format', help='Preview or sign the 3+1 card policy for an existing vault')
    fmt.add_argument('--apply', metavar='REVIEWED_HEAD')
    fmt.set_defaults(handler=lambda h, a: policy.enforce(h, a.apply))
    for cmd in ('status', 'sync', 'reindex'):
        sub.add_parser(cmd)
    sub.add_parser('review-queue', help='Owner-only compact list of pending proposals')
    vr = sub.add_parser('verify-retrieval', help='Check a receipt-bearing response from stdin offline')
    vr.add_argument('--expected', help='Independently retained retrieval digest')
    vr.set_defaults(unlocked=True)
    uh = sub.add_parser('upgrade-hosts', help='Refresh host instructions and supported MCP registrations')
    uh.add_argument('--tools', nargs='+')
    uh.add_argument('--dry-run', action='store_true', help='Inspect planned changes and MCP path drift without writing files')
    uh.add_argument('--refresh-mcp', action='store_true', help='Refresh drifted JSON whyweft MCP entries after creating a backup')
    uh.set_defaults(handler=lambda h, a: hosts.upgrade_hosts(h, a.tools, dry_run=a.dry_run, refresh_mcp=a.refresh_mcp))
    review = sub.add_parser('review', help='Owner-only queue and evidence')
    review.add_argument('--scope')
    review.add_argument('--show', action='store_true')
    review.add_argument('--explain', action='store_true', help='Explain hold, conflict, and dependency blocking details')
    undo = sub.add_parser('undo', help='Preview or withdraw a whole batch of new cards')
    undo.add_argument('commit')
    undo.add_argument('--apply', action='store_true')
    undo.set_defaults(handler=lambda h, a: store.undo(h, a.commit, a.apply))
    dm = sub.add_parser('demote', help='Demote an active card or batch-demote expired/overdue active cards')
    dm.add_argument('id', nargs='?', help='Card ID to demote (omit when using --expired)')
    dm.add_argument('--reason', help='Reason for demotion (required for single-card demote)')
    dm.add_argument('--preview', action='store_true', help='Read-only preview including downstream depends_on impact')
    dm.add_argument('--expired', action='store_true', help='List or batch-demote expired/overdue active cards')
    dm.add_argument('--grace-days', type=int, default=14, help='Grace days past valid_until/review_due (default 14)')
    dm.add_argument('--apply', metavar='REVIEWED_HEAD', help='Owner only, sign --expired batch against reviewed main')
    dm.set_defaults(handler=lambda h, a: store.demote(
        h, a.id, reason=a.reason, preview=a.preview, expired=a.expired,
        grace_days=a.grace_days, apply=a.apply))
    sp = sub.add_parser('supersede', help='Preview or atomically supersede old cards with an active replacement card')
    sp.add_argument('old_ids', nargs='+', help='One or more active card IDs to mark as superseded')
    sp.add_argument('--by', required=True, dest='by_id', help='Active replacement card ID')
    sp.add_argument('--reason', help='Optional reason for superseding')
    sp.add_argument('--apply', metavar='REVIEWED_HEAD', help='Owner only, sign atomic supersede against reviewed main')
    sp.set_defaults(handler=lambda h, a: store.supersede(
        h, a.old_ids, a.by_id, reason=a.reason, apply=a.apply))
    for cmd in ('profile', 'hide-profile', 'create', 'edit', 'withdraw', 'restore', 'approve', 'reject', 'show'):
        a = sub.add_parser(cmd)
        a.add_argument('id')
        if cmd in ('create', 'edit', 'profile', 'approve'):
            a.add_argument('--file', type=Path, required=cmd == 'profile')
        if cmd in ('create', 'edit'):
            a.add_argument('--template', nargs='?', const='-',
                           help='Emit a 3+1 skeleton draft template to stdout or an external path')
        if cmd in ('create', 'approve'):
            a.add_argument('--supersedes', nargs='+',
                           help='Atomically mark one or more old active card IDs as superseded by this card')
        if cmd == 'withdraw':
            a.add_argument('--reason', help='Optional reason for logical withdrawal')
            choice = a.add_mutually_exclusive_group()
            choice.add_argument('--preview', action='store_true', help='Show affected references before withdrawal')
            choice.add_argument('--apply', metavar='REVIEWED_HEAD', help='Withdraw against reviewed main only')
        if cmd == 'restore':
            a.add_argument('commit', nargs='?')
    batch = sub.add_parser('publish-import', help='Sign exactly the selected candidate IDs')
    batch.add_argument('batch')
    batch.add_argument('ids', nargs='+')
    a = sub.add_parser('call', help='Owner-only local call, JSON via --file or stdin')
    a.add_argument('tool')
    a.add_argument('scope')
    a.add_argument('action', choices=bridge.READ + bridge.WRITE)
    a.add_argument('--file', type=Path)
    a.add_argument('--profile', action='append', default=[])
    vcs.commands(sub)
    bundle.commands(sub)
    weave.commands(sub)
    bridge.commands(sub)
    maintenance.commands(sub)
    normalize.commands(sub)
    receipts.commands(sub)
    doctor.commands(sub)
    return p


def run(h, a):
    cmd = a.command
    if cmd == 'verify-retrieval':
        raw = sys.stdin.buffer.read(bridge.LIMIT + 1)
        try:
            if len(raw) <= bridge.LIMIT:
                result = artifact_loads(raw.decode())
                digest = result['receipt']['digest']
                if retrieval.verify(result) and (a.expected is None or a.expected == digest):
                    return dict(status='matched' if a.expected is not None else 'consistent', digest=digest)
        except (KeyError, AttributeError, TypeError, ValueError, RecursionError):
            pass
        raise ValueError('Invalid retrieval receipt or digest mismatch')
    if cmd == 'init':
        key = os.environ.get('WHYWEFT_OWNER_KEY')
        if not key:
            raise ValueError('Specify WHYWEFT_OWNER_KEY (OpenSSH Ed25519)')
        if a.personal and any((p / 'Workspace/vcs/state.json').is_file() for p in h.parents):
            raise ValueError('Choose a separate home outside the existing vault')
        return layout.initialize(h, Path(key).expanduser().resolve(), a.device,
                                 card_policy=policy.PERSONAL if a.personal else policy.STANDARD)
    if cmd == 'normalize-cards' and a.check_draft:
        return a.handler(h, a)
    if cmd not in ('discover', 'device-key', 'join', 'client', 'mcp', 'doctor', 'verify-backup', 'verify-bundle'):
        if not (h / 'Workspace/vcs/state.json').is_file():
            raise ValueError('Initialize a vault first')
    if cmd in ('call', 'project', 'profile', 'remote', 'upgrade-hosts', 'export-bundle',
               'schedule', 'review-bridge', 'first-weave', 'stage-import', 'publish-import', 'collect-import'):
        if policy.mode(h) == 'personal':
            raise ValueError('Command unavailable in a local personal vault')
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
    if cmd in ('status', 'review', 'review-queue', 'show'):
        cards, _, decisions, events, pending, held = store.snapshot(h)
        if cmd == 'review-queue':
            return {'pending': receipts.pending_rows(pending)}
        if cmd == 'show':
            return cards[slug(a.id)]
        if cmd == 'status':
            return dict(main=vcs.head(h), cards=len(cards), decisions=len(decisions),
                        events=len(events), pending=len(pending), held=len(held),
                        unflushed=len(list(store.queue(h).glob('*.json'))),
                        missing=[i for i,c in cards.items() if c['status']=='missing'])
        return store.review_items(cards, decisions, events, pending, held,
                                  scope=a.scope, show=a.show, explain=a.explain)
    if cmd == 'publish-import':
        return store.publish(h, a.batch, a.ids)
    if cmd in ('create', 'edit'):
        if a.template is not None and a.file is not None:
            raise ValueError('Choose either --file or --template')
        if a.template is not None:
            return normalize.write_draft_template(h, cmd, a.id, a.template)
        if a.file is None:
            raise ValueError('Specify --file or --template')
    data = None
    if getattr(a, 'file', None):
        if a.file.resolve().is_relative_to(h):
            raise ValueError('Use an external draft')
        raw = a.file.read_text()
        if cmd == 'edit' and raw.startswith('---\n'):
            return store.apply_markdown(h, a.id, raw)
        data = raw.strip() if cmd == 'profile' else json.loads(raw)
    if cmd in ('approve', 'reject'):
        return store.decide(h, a.id, cmd, data, supersedes=getattr(a, 'supersedes', None))
    if cmd == 'restore':
        data = a.commit
    if cmd == 'withdraw':
        if a.preview or a.apply is not None:
            vcs.verify(h)
            head = vcs.head(h)
            if a.preview:
                cards = store.records(h)[0]
                old = cards[slug(a.id)]
                if old['category'] == '01':
                    raise ValueError('Use the separate profile command')
                return dict(head=head, id=a.id, scope=old['scope'], revision=old['revision'],
                            status=old['status'], affected_dependents=store.active_dependents(cards, [a.id]),
                            applied=False, history_retained=True)
            if head != a.apply:
                raise ValueError('Review withdrawal again against current main')
        data = a.reason
    return store.owner_change(h, cmd, a.id, data, supersedes=getattr(a, 'supersedes', None))


def main():
    os.umask(0o077)
    a = cli().parse_args()
    home = a.home.expanduser().absolute() if a.command == 'doctor' else a.home.expanduser().resolve()
    try:
        if getattr(a, 'unlocked', False) or a.command == 'discover' or getattr(a, 'check_draft', None):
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
