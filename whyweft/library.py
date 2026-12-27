"""Owner-only navigation of originals and reviewed retirement of old reading copies."""
import hashlib
import os
import re
import stat
from pathlib import Path
from unicodedata import normalize

from . import api, layout, store
from .common import artifact_digest, locked

_INDEXES = ('README.md', '原件迁移预览.md')
_GROUPS = tuple(layout.FOLDERS.values())


def _known_dir(parent, name):
    if not parent.parts:
        return name in (*layout.SCOPE_ROOTS, *_GROUPS)
    if parent.parts == ('projects',):
        return bool(re.fullmatch(r'[a-zA-Z0-9_-]{1,80}', name))
    return (parent.parts == ('global',) or
            (len(parent.parts) == 2 and parent.parts[0] == 'projects')) and name in _GROUPS


def _copy_digest(directory, path, info):
    """Recognize the old path-bound v1/v2 checksums, never just the filename."""
    index = len(path.parts) == 1 and path.name in _INDEXES
    if not index and (path.parent.name not in _GROUPS or
                      not re.fullmatch(r'\d{4}-\d{2}-\d{2}_.+__[a-zA-Z0-9_-]{1,80}\.md', path.name)):
        return None
    limit = 16777216 if index else 524288
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > limit:
        return None
    fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    with os.fdopen(fd, 'rb') as stream:
        if not os.path.samestat(os.fstat(fd), info):
            raise ValueError('Reading copy changed during check')
        raw = stream.read(limit + 1)
    header, newline, body = raw.partition(b'\n')
    if not newline or len(raw) != info.st_size:
        return None
    for version, name in (('v1', f'{path.parent.name or "记忆"}/{path.name}'),
                          ('v2', path.as_posix())):
        if not index and (version == 'v1') != (len(path.parts) == 2):
            continue
        digest = hashlib.sha256(normalize('NFC', name).encode() + b'\0' + body).hexdigest()
        if header == f'<!-- Whyweft reading {version} {digest} -->'.encode():
            return digest
    return None


def _scan(parent, name, relative, managed, preserved, approved=None):
    """Keep each operation relative to an open, private directory without following links."""
    directory = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
    removed = 0
    try:
        root = os.fstat(directory)
        if root.st_uid != os.getuid() or root.st_mode & 0o077:
            raise ValueError('Expected private reading directory')
        for child in sorted(os.listdir(directory)):
            path = relative / child
            key = path.as_posix()
            info = os.stat(child, dir_fd=directory, follow_symlinks=False)
            if info.st_uid != os.getuid() or info.st_mode & 0o077:
                preserved.append(key)
                continue
            if stat.S_ISDIR(info.st_mode) and _known_dir(relative, child):
                removed += _scan(directory, child, path, managed, preserved, approved)
                continue
            digest = _copy_digest(directory, path, info)
            if not digest:
                preserved.append(key)
                continue
            managed[key] = digest
            if approved is not None:
                current = os.stat(child, dir_fd=directory, follow_symlinks=False)
                if (approved.get(key) != digest or not os.path.samestat(current, info)
                        or current.st_ctime_ns != info.st_ctime_ns or current.st_size != info.st_size):
                    raise ValueError('Reading copy changed. Review library again')
                os.unlink(child, dir_fd=directory)
                removed += 1
        if removed and not os.listdir(directory):
            if not os.path.samestat(root, os.stat(name, dir_fd=parent, follow_symlinks=False)):
                raise ValueError('Reading directory changed. Review library again')
            os.rmdir(name, dir_fd=parent)
    finally:
        os.close(directory)
    return removed


def unavailable(cards, day):
    # Invalidate inactive dependencies transitively without recursive traversal.
    unavailable = set()
    dependents: dict[str, set[str]] = {}
    for cid, card in cards.items():
        if card['category'] == '01' or card['status'] != 'active':
            unavailable.add(cid)
            continue
        if any(card.get(k) and card[k] <= day for k in ('review_due', 'valid_until')):
            unavailable.add(cid)
        for ref in card.get('depends_on', []):
            dep, rev = ref.rsplit('@', 1)
            dependents.setdefault(dep, set()).add(cid)
            if cards.get(dep, {}).get('revision') != int(rev):
                unavailable.add(cid)
    stack = list(unavailable)
    while stack:
        new = dependents.get(stack.pop(), set()) - unavailable
        unavailable.update(new)
        stack.extend(new)
    return unavailable


def inspect(home, retire=None):
    """List active originals without creating or refreshing a search index or copies."""
    if not home.is_dir():
        raise ValueError('Initialize a vault first')
    with locked(home):
        ctx = api.check_read_access(home)
        head = ctx['state']['main']
        cards, paths, _ = store.reviewed_records(home, ctx)
        due = unavailable(cards, store.now())
        originals = [
            dict(id=cid, revision=card['revision'], scope=card['scope'], subject=card['subject'],
                 title=card['title'], review=cid in due, path=paths[cid].relative_to(home).as_posix())
            for cid, card in sorted(cards.items())
            if card['status'] == 'active' and card['category'] in layout.GROUP_BY_CODE
        ]
        managed, preserved = {}, []
        root = home / '记忆'
        if root.is_symlink():
            raise ValueError('Unexpected reading directory link')
        if root.exists():
            _scan(None, root, Path(), managed, preserved)
        digest = artifact_digest('retire-library', dict(head=head, copies=managed, preserved=preserved))
        removed = 0
        if retire is not None:
            if retire != digest or not managed:
                raise ValueError('No matching managed copies. Review library again')
            removed = _scan(None, root, Path(), {}, [], managed)
            if removed != len(managed):
                raise ValueError('Reading copies changed. Review library again')
        return dict(head=head, read_only=retire is None, cards=len(originals), originals=originals,
                    review=sum(item['review'] for item in originals),
                    managed=list(managed), preserved=preserved, removed=removed,
                    retire_digest=digest if managed and retire is None else None)
