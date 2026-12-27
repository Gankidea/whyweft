"""Owner-only, offline fork. A new signature never certifies itself as the old owner."""
import os
from pathlib import Path
import re
import tempfile

from . import layout, store, vcs
from .common import artifact_digest, atomic, dump, slug


def verify_lineage(home, root, pin, public):
    """Trust the independently pinned tip first. Earlier signers apply to closed ranges only."""
    vcs._verify_sig(home, pin, public, read_only=True)
    trust = vcs._trust(home, state={'main': pin})
    segments = trust.get('previous_owners', []) + [dict(end=pin, public=public)]
    start = root
    for i, row in enumerate(segments):
        end, signer = row['end'], row['public']
        if (not vcs._OID40.fullmatch(end) or end == start or
                not re.fullmatch(r'ssh-ed25519 [A-Za-z0-9+/=]+', signer)):
            raise ValueError('Invalid owner history')
        if not i:
            vcs._verify_sig(home, root, signer, read_only=True)
            if vcs._git(home, 'ls-tree', root):
                raise ValueError('Nonempty base')
        policy = vcs._check_main(home, dict(main=start, base=root, owner=signer), end)
        if policy.get('previous_owners', []) != segments[:i]:
            raise ValueError('Inconsistent owner history')
        start = end
    return trust


def recover(home, args):
    dest = args.destination.expanduser()
    if dest.is_symlink() or dest.exists():
        raise ValueError('Recovery requires a new directory')
    dest = dest.resolve()
    if not dest.parent.is_dir() or dest.is_relative_to(home) or any(
            (p / 'Workspace/vcs/state.json').is_file() for p in dest.parents):
        raise ValueError('Choose a new destination outside all vaults')
    device = slug(args.device)
    key = vcs._owner(home, args.new_key)
    if key.stat().st_mode & 0o077 or key.stat().st_uid != os.getuid():
        raise ValueError('Use a private owner key file')
    public = vcs._pub(str(key) + '.pub')
    s = vcs._state(home)
    vcs.verify(home, state=s)
    trust = verify_lineage(home, s['base'], s['main'], s['owner'])
    devices = trust['devices']
    if (device in devices or public == s['owner'] or
            any(public == d['key'] for d in devices.values()) or
            any(public == r['public'] for r in trust.get('previous_owners', []))):
        raise ValueError('Use a fresh owner key and device name')
    if any(store.queue(home).glob('*.json')):
        raise ValueError('Resolve unflushed proposals in the original vault first')
    refs = {'main': s['main']}
    cuts = {}
    for name, tip in vcs._heads(home).items():
        match = vcs.BRANCH.fullmatch(name)
        if match and name == vcs._branch(trust, match[1]):
            refs[name] = cuts[match[1]] = tip
    cards, _, decisions = store.reviewed_records(home, {})
    if any(c['status'] == 'missing' for c in cards.values()):
        raise ValueError('Missing source evidence')
    inputs = dict(source=s['owner'], refs=refs, new_owner=public, device=device, destination=str(dest))
    review = artifact_digest('recover-owner', inputs)
    plan = dict(source_main=s['main'], cards=len(cards), decisions=len(decisions),
                branches=len(cuts), review=review, applied=False, remote_bound=False,
                new_fingerprint=vcs._run(['ssh-keygen', '-lf', '-'], public+'\n').split()[1])
    if args.apply is None:
        return plan
    if args.apply != review:
        raise ValueError('Recovery inputs changed, review again')
    # Reserve the destination exclusively. Never merge with an existing directory.
    dest.mkdir(mode=0o700)
    try:
        with tempfile.TemporaryDirectory(dir=dest) as tmp:
            stage = Path(tmp)
            layout.local(stage)
            pub = vcs._device_key(stage, device)['public_key']
            vcs._repo(stage)
            vcs._git(stage, 'fetch', '-q', '--no-tags', '--no-write-fetch-head',
                     '--no-recurse-submodules', str(home / 'Brain'),
                     *['refs/heads/' + name for name in refs])
            for name, oid in refs.items():
                vcs._git(stage, 'update-ref', 'refs/heads/' + name, oid, vcs.ZERO)
            vcs._git(stage, 'read-tree', '-u', '--reset', s['main'])
            for entry in devices.values():
                entry.setdefault('cut', cuts)
            trust['epoch'] += 1
            devices[device] = dict(key=vcs._pub(pub), tools=['*'], since=trust['epoch'])
            trust.setdefault('previous_owners', []).append(dict(end=s['main'], public=s['owner']))
            path = stage / 'Brain' / vcs.TRUST
            atomic(path, dump(trust) + '\n')
            state = dict(owner=public, main=s['main'], base=s['base'], device=device, seen={})
            main = vcs._write(stage, 'Start independent owner recovery ' + review, state, key, [path])
            vcs.verify(stage)
            restored, _, checks = store.reviewed_records(stage, {})
            if (restored != cards or checks != decisions or
                    any(c['status'] == 'missing' for c in restored.values()) or
                    vcs.changed_paths(stage, s['main'], main) != [('M', vcs.TRUST)]):
                raise ValueError('Recovery evidence mismatch')
            vcs.verify(home, state=s)
            heads = vcs._heads(home)
            if (any(heads.get(k) != v for k, v in refs.items()) or
                    any(store.queue(home).glob('*.json'))):
                raise ValueError('Source changed during recovery')
            for item in stage.iterdir():
                item.rename(dest / item.name)
    except Exception:
        if not any(dest.iterdir()):
            dest.rmdir()
        raise
    return dict(plan, applied=True, main=main)
