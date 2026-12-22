"""Owner-selected version references. A digest alone does not authenticate the owner."""
import hashlib
import os
import re
import secrets
import stat
from contextlib import contextmanager
from pathlib import Path

from . import api, store, vcs
from .common import artifact_digest, artifact_loads, dump, safe, slug
from .layout import CATS, GROUP_BY_CODE

_LIMIT = 65536


@contextmanager
def _parent(path):
    # Pin each directory while descending, including for exclusive creation.
    path = path.absolute()
    fd = os.open(path.anchor, os.O_DIRECTORY)
    try:
        for part in path.parts[1:-1]:
            child = os.open(part, os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def _load(path):
    with _parent(path) as parent:
        fd = os.open(path.name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=parent)
    with os.fdopen(fd, 'rb') as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError('Expected a regular file')
        raw = stream.read(_LIMIT + 1)
    if len(raw) > _LIMIT:
        raise ValueError('File too large')
    try:
        return artifact_loads(raw.decode('utf-8'))
    except RecursionError as exc:
        raise ValueError('Invalid nesting') from exc


def _body(scope, items):
    safe(slug(scope))
    if not isinstance(items, list) or not 1 <= len(items) <= 100:
        raise ValueError('Select 1–100 versions')
    previous = ''
    for item in items:
        if not isinstance(item, dict) or set(item) not in (
                {'id', 'revision'}, {'id', 'revision', 'summary'}):
            raise ValueError('Invalid selection fields')
        cid = safe(slug(item['id']))
        rev = item['revision']
        if cid <= previous or type(rev) is not int or not 1 <= rev < 2**63:
            raise ValueError('Expected unique ascending IDs and positive revisions')
        previous = cid
        if 'summary' in item:
            text = safe(item['summary'])
            if not text.strip() or not text.isprintable() or len(text.encode()) > 240:
                raise ValueError('Expected a short redacted summary')
    return dict(version=1, scope=scope, items=items)


def _check_source(home, oid, trust, heads, source):
    # Search only signed review metadata. Check all evidence in the same decision.
    matches = vcs._git(home, 'grep', '-lzF', '-e', '"id":' + dump(slug(source)),
                       oid, '--', store.REVIEWS, check=False)
    names = (matches or '').rstrip('\0').split('\0')
    if len(names) != 1 or not names[0].startswith(oid + ':'):
        raise ValueError('Missing or ambiguous review')
    raw = vcs._git(home, 'show', names[0])
    rows = artifact_loads(raw.split('\n~~~json\n', 1)[1].split('\n~~~', 1)[0])['events']
    if not any(r['id'] == source and r['action'] in ('approve', 'import') for r in rows):
        raise ValueError('Unapproved source')
    for row in rows:
        if row['action'] == 'reject':
            continue
        tool = row['tool']
        tip = heads.get(vcs._branch(trust, tool))
        name = 'proposals/' + slug(row['id']) + '.json'
        blob = tip and vcs._blob(home, tip, name)
        if not blob or blob != row['proof']['blob']:
            raise ValueError('Missing source evidence')
        value = vcs._git(home, 'cat-file', 'blob', blob)
        event = vcs._check_envelope(home, value, trust, tool, name, blob)
        if (store.digest(event) != row['digest'] or
                hashlib.sha256(value.encode()).hexdigest() != row['proof']['digest']):
            raise ValueError('Inconsistent source evidence')


def _check_versions(home, body):
    ctx = api.check_read_access(home)
    state = ctx['state']
    vcs.verify(home, state=state)
    oid = state['main']
    vcs._verify_sig(home, oid, state['owner'])
    heads = vcs._heads(home)
    folders = [CATS[code] for code in GROUP_BY_CODE]
    tree = vcs._git(home, 'ls-tree', '-rz', oid, '--', *folders)
    paths = {}
    for entry in tree.split('\0'):
        if entry.startswith('100644 blob '):
            path = entry.split('\t', 1)[1]
            # Titles and IDs can both contain the delimiter. Confirm the ID in the blob.
            for match in re.finditer(r'(?=__([A-Za-z0-9_-]{1,80})\.md$)', path):
                paths.setdefault(match[1], []).append(path)

    today = store.now()
    cards = {}
    stack = [(item['id'], item['revision'], (body['scope'],), False) for item in body['items']]
    visiting = set()
    while stack:
        cid, rev, scopes, exiting = stack.pop()
        if exiting:
            visiting.remove(cid)
            continue
        if cid in visiting:
            raise ValueError('Cyclic dependency')
        if cid not in cards:
            names = paths.get(cid, [])
            if len(names) != 1:
                raise ValueError('Missing or ambiguous card')
            blobs = vcs.read_blobs_at(home, oid, names)
            if not blobs:
                raise ValueError('Unreadable card')
            card = store.parse(blobs[names[0]].decode())
            store.check(card)
            if (card['id'] != cid or CATS[card['category']] != names[0].split('/')[0]
                    or card['status'] != 'active' or card.get('pending')
                    or type(card['revision']) is not int or not card.get('review_due')
                    or card['review_due'] <= today or (card.get('valid_until') or '9999-12-31') <= today):
                raise ValueError('Invalid or expired card')
            cards[cid] = card
            if card.get('source_event'):
                _check_source(home, oid, ctx['trust'], heads, card['source_event'])
            visiting.add(cid)
            stack.append((cid, rev, scopes, True))
            for ref in card.get('depends_on', []):
                parent, version = ref.split('@')
                stack.append((parent, int(version), (card['scope'], 'global'), False))
        if cards[cid]['revision'] != rev or cards[cid]['scope'] not in scopes:
            raise ValueError('Wrong scope or stale revision')


def export_bundle(home, args):
    vcs.require_owner(home)
    if any(p.resolve().is_relative_to(home.resolve()) for p in (args.selection, args.out)):
        raise ValueError('Use external files')
    body = _body(args.scope, _load(args.selection))
    _check_versions(home, body)
    digest = artifact_digest('bundle', body)
    raw = (dump(dict(body, digest=digest)) + '\n').encode()
    if len(raw) > _LIMIT:
        raise ValueError('Bundle too large')
    # Publish a complete file without replacing even a concurrently created target.
    with _parent(args.out) as parent:
        tmp = '.whyweft-bundle-' + secrets.token_hex(16)
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=parent)
        try:
            with os.fdopen(fd, 'wb') as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            os.link(tmp, args.out.name, src_dir_fd=parent, dst_dir_fd=parent, follow_symlinks=False)
        finally:
            os.unlink(tmp, dir_fd=parent)
    return dict(digest=digest, count=len(body['items']))


def verify_bundle(_home, args):
    data = _load(args.file)
    if (not isinstance(data, dict) or set(data) != {'version', 'scope', 'items', 'digest'}
            or type(data['version']) is not int or data['version'] != 1):
        raise ValueError('Invalid bundle')
    digest = artifact_digest('bundle', _body(data['scope'], data['items']))
    if data['digest'] != digest:
        raise ValueError('Inconsistent bundle')
    if args.expected is not None and args.expected != digest:
        raise ValueError('External digest mismatch')
    return dict(digest=digest, self_consistent=True, matched=True if args.expected is not None else None)


def commands(subparsers):
    export = subparsers.add_parser('export-bundle', allow_abbrev=False,
                                   help='Export selected approved versions with owner-supplied summaries')
    export.add_argument('--scope', required=True)
    export.add_argument('--selection', type=Path, required=True,
                        help='JSON array sorted by id: id, revision, optional redacted summary')
    export.add_argument('--out', type=Path, required=True)
    export.set_defaults(handler=export_bundle)
    verify = subparsers.add_parser('verify-bundle', allow_abbrev=False,
                                   help='Check a bundle offline, optionally against an independent digest')
    verify.add_argument('file', type=Path)
    verify.add_argument('--expected')
    verify.set_defaults(handler=verify_bundle, unlocked=True)
