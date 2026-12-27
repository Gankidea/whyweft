"""Whyweft's signed Git transport. The owner working tree never switches branches."""
from collections import OrderedDict
import hashlib
import json
import os
import re
import subprocess
import tempfile
import threading
import unicodedata
from pathlib import Path

from .common import artifact_digest, atomic, dump, read, read_cache, safe, slug
from .layout import CARD_ROOTS, ensure_private_dir, local, valid_brain_path

TRUST = '99_系统/设备授权/devices.json'
ROOTS = set('AGENTS.md CLAUDE.md GEMINI.md README.md agent.md'.split())
ZERO = '0' * 40
MAX = 1048576
BRANCH = re.compile(r'agent(?:-v[1-9][0-9]*)?/([a-zA-Z0-9_-]{1,80})')
_OID40 = re.compile(r'[0-9a-f]{40}')
_TRUST_CACHE_MAX = 128
_TRUST_CACHE: OrderedDict[tuple[str, str], str] = OrderedDict()
_TRUST_CACHE_LOCK = threading.Lock()


def _dir(h):
    d = h / 'Workspace' / 'vcs'
    if d.is_symlink() or d.parent.is_symlink():
        raise ValueError('Unsafe credentials directory')
    return d


def _run(args, data='', check=True, env=None):
    try:
        clean = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
        clean.update(GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull,
                     GIT_NO_REPLACE_OBJECTS='1', GIT_TERMINAL_PROMPT='0', LC_ALL='C')
        proc = subprocess.run(args, input=data.encode(), capture_output=True,
                              env=clean | (env or {}), timeout=90)
    except (subprocess.TimeoutExpired, OSError) as exc:
        raise ValueError('Git/SSH unavailable or timeout') from exc
    if proc.returncode:
        if not check and proc.returncode in (1, 128):
            return None
        # Never print transport credentials or untrusted bytes from stderr.
        raise ValueError('Git/SSH rejected operation: ' + str(args[0]) + ' ' +
                         next((op for op in args if op in ('verify-commit','push','fetch',
                               'commit-tree','ls-remote','update-ref','merge','read-tree',
                               'status','sign','verify','add','show')), 'check'))
    return proc.stdout.decode('utf8')


def _run_bytes(args, data=b'', check=True, env=None):
    try:
        clean = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
        clean.update(GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull,
                     GIT_NO_REPLACE_OBJECTS='1', GIT_TERMINAL_PROMPT='0', LC_ALL='C')
        proc = subprocess.run(args, input=data, capture_output=True,
                              env=clean | (env or {}), timeout=90)
    except (subprocess.TimeoutExpired, OSError) as exc:
        raise ValueError('Git/SSH unavailable or timeout') from exc
    if proc.returncode:
        if not check and proc.returncode in (1, 128):
            return None
        raise ValueError('Git/SSH rejected operation: ' + str(args[0]) + ' check')
    return proc.stdout


def _brain(h):
    b = h / 'Brain'
    if b.is_symlink() or (b / '.git').is_symlink():
        raise ValueError('Unsafe repository path')
    return b


def _git_cmd(h, *args):
    b = _brain(h)
    return ['git', '-C', str(b), '-c', 'core.hooksPath=/dev/null',
            '-c', 'core.precomposeunicode=true', '-c', 'gpg.format=ssh',
            '-c', 'user.name=Whyweft', '-c', 'user.email=owner@whyweft.local',
            '-c', 'fetch.fsckObjects=true', '-c', 'http.followRedirects=false',
            '-c', 'credential.https://github.com.helper=!gh auth git-credential', *args]


def _git(h, *args, **kwargs):
    return _run(_git_cmd(h, *args), **kwargs)


def _git_bytes(h, *args, **kwargs):
    return _run_bytes(_git_cmd(h, *args), **kwargs)


def _state(h):
    s = read(_dir(h) / 'state.json')
    if not s:
        raise ValueError('No trusted checkout')
    return s


def _save(h, s):
    atomic(_dir(h) / 'state.json', dump(s))


def _pub(path):
    parts = Path(path).read_text().split()
    if len(parts) < 2 or parts[0] != 'ssh-ed25519' or not re.fullmatch('[A-Za-z0-9+/=]+', parts[1]):
        raise ValueError('Expected an OpenSSH Ed25519 public key')
    return ' '.join(parts[:2])


def _owner(h, key=None):
    p = Path(key or os.environ.get('WHYWEFT_OWNER_KEY', '')).expanduser().resolve()
    if not p.is_file() or p.is_relative_to(h.resolve()):
        raise ValueError('Supply WHYWEFT_OWNER_KEY outside the vault')
    return p


def _device_key(h, name):
    h = Path(h)
    if h.is_symlink():
        raise ValueError('Unsafe credentials directory')
    if not h.exists():
        h.mkdir(mode=0o700, parents=True, exist_ok=True)
    ensure_private_dir(h)
    d = _dir(h)
    ensure_private_dir(d.parent)
    ensure_private_dir(d)
    key = d / 'device'
    slug(name)
    if key.is_symlink() or (d / 'device.pub').is_symlink():
        raise ValueError('Unsafe device key')
    if not key.exists():
        _run(['ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-C', name, '-f', str(key)])
    if read(d / 'name.json', name) != name:
        raise ValueError('Device identity already exists')
    atomic(d / 'name.json', dump(name))
    return {'name': name, 'public_key': str(d / 'device.pub')}


def _repo(h):
    b = h / 'Brain'
    if (b / '.git').exists() or _dir(h).joinpath('state.json').exists():
        raise ValueError('Vault already initialized')
    if b.is_symlink():
        raise ValueError('Unsafe repository path')
    ensure_private_dir(b)
    _git(h, 'init', '-q', '-b', 'main', '--object-format=sha1')


def _sign_commit(h, tree, parent, key, author, message):
    parents = ['-p', parent] if parent else []
    return _git(h, 'commit-tree', tree, *parents, '-S' + str(key),
                '-m', safe(message), env={'GIT_AUTHOR_EMAIL': author + '@whyweft.local'}).strip()


def _verify_sig(h, oid, public, *, read_only=False):
    with tempfile.TemporaryDirectory(dir=None if read_only else _dir(h)) as tmp:
        allowed = Path(tmp) / 'allowed'
        atomic(allowed, 'signer ' + public + '\n')
        _git(h, '-c', 'gpg.ssh.allowedSignersFile=' + str(allowed), 'verify-commit', oid)


def _valid_path(path):
    parts = path.split('/')
    if path not in ROOTS and path != TRUST and not valid_brain_path(parts):
        raise ValueError('Unexpected Brain path')
    if any(not part or part.startswith('.') or '\\' in part for part in parts):
        raise ValueError('Unsafe Brain path')
    safe(path)


def _status(h):
    result = _git(h, 'status', '--porcelain=v1', '--ignored', '--no-renames',
                  '-z', '--untracked-files=all')
    return {unicodedata.normalize('NFC', x[3:]) for x in result.split('\0') if x}


def head(h):
    return _git(h, 'rev-parse', '--verify', 'refs/heads/main').strip()


def _base_check(h, s):
    lines = _git(h, 'rev-parse', 'refs/heads/main', '--symbolic-full-name', 'HEAD').splitlines()
    if len(lines) != 2 or lines[0] != s['main'] or lines[1] != 'refs/heads/main':
        raise ValueError('Unexpected main revision. Restore the last trusted snapshot.')


def verify(h, *, state=None):
    s = _state(h) if state is None else state
    raw = _git(h, 'status', '--porcelain=v2', '--branch', '--ignored', '--no-renames',
               '-z', '--untracked-files=all', env={'GIT_OPTIONAL_LOCKS': '0'})
    oid = branch = None
    dirty = False
    finder_only = True
    for entry in raw.split('\0'):
        if not entry:
            continue
        if entry.startswith('# branch.oid '):
            oid = entry[13:]
        elif entry.startswith('# branch.head '):
            branch = entry[14:]
        elif not entry.startswith('# '):
            dirty = True
            if not entry.startswith('? ') or Path(entry[2:]).name != '.DS_Store':
                finder_only = False
    if branch != 'main' or oid != s['main']:
        raise ValueError('Unexpected main revision. Restore the last trusted snapshot.')
    if dirty:
        if finder_only:
            raise ValueError('Uncommitted Brain changes. Check untracked Finder .DS_Store files.')
        raise ValueError('Uncommitted Brain changes. Review the owner draft first.')


def _trust(h, *, state=None):
    s = _state(h) if state is None else state
    main_oid = s['main']
    brain = _brain(h)
    cache_key = (str(brain.resolve()), main_oid) if isinstance(main_oid, str) and _OID40.fullmatch(main_oid) else None
    if cache_key is not None:
        with _TRUST_CACHE_LOCK:
            cached = _TRUST_CACHE.get(cache_key)
            if cached is not None:
                _TRUST_CACHE.move_to_end(cache_key)
                return json.loads(cached)
    raw = _git(h, 'show', main_oid + ':' + TRUST)
    parsed = json.loads(raw)
    if cache_key is not None:
        with _TRUST_CACHE_LOCK:
            _TRUST_CACHE[cache_key] = raw
            _TRUST_CACHE.move_to_end(cache_key)
            while len(_TRUST_CACHE) > _TRUST_CACHE_MAX:
                _TRUST_CACHE.popitem(last=False)
    return parsed


def _write(h, message, s, key, paths=None):
    changed = _status(h)
    if _pub(str(key) + '.pub') != s['owner']:
        raise ValueError('Unexpected owner key')
    if paths is not None:
        expected = {unicodedata.normalize('NFC', str(Path(p).relative_to(h / 'Brain') if Path(p).is_absolute() else p))
                    for p in paths}
        if changed - expected:
            raise ValueError('Unrelated working tree changes')
    if not changed:
        return s['main']
    for name in changed:
        _valid_path(name)
        p = h / 'Brain' / name
        if any(x.is_symlink() for x in [p, *p.parents[:len(Path(name).parts)]]):
            raise ValueError('Symlinks are not allowed in Brain')
        if p.exists():
            if not p.is_file() or p.stat().st_nlink != 1 or p.stat().st_size > MAX:
                raise ValueError('Expected a small regular UTF-8 file')
            safe(p.read_text())
    try:
        _git(h, 'add', '-A', '--', '.')
        if _status(h) != changed:
            raise ValueError('Working tree changed during approval')
        tree = _git(h, 'write-tree').strip()
        oid = _sign_commit(h, tree, s['main'], key, 'owner', message)
        _verify_sig(h, oid, s['owner'])
        _git(h, 'update-ref', 'refs/heads/main', oid, s['main'])
        try:
            _save(h, dict(s, main=oid))
        except OSError:
            # An error after atomic replacement may already have persisted the new tip.
            if read(_dir(h) / 'state.json', {}).get('main') != oid:
                _git(h, 'update-ref', 'refs/heads/main', s['main'], oid)
                raise
    except Exception as exc:
        try:
            _git(h, 'read-tree', s['main'])
        except Exception as rb_exc:
            exc.add_note('rollback failed: ' + type(rb_exc).__name__)
        raise
    s['main'] = oid
    return oid


def init(home: Path, owner_key: Path, device: str):
    key = _owner(home, owner_key)
    owner = _pub(str(key) + '.pub')
    _device_key(home, device)
    _repo(home)
    root = _sign_commit(home, _git(home, 'mktree').strip(), None, key, 'owner', 'Whyweft base')
    _verify_sig(home, root, owner)
    _git(home, 'update-ref', 'refs/heads/main', root, ZERO)
    trust = {'epoch': 1, 'devices': {device: {'key': _pub(_dir(home) / 'device.pub'),
                                            'tools': ['*']}}, 'generations': {}}
    atomic(home / 'Brain' / TRUST, dump(trust) + '\n')
    _write(home, 'Initialize Whyweft', dict(owner=owner, main=root, base=root, device=device,
                                           seen={}), key)


def commit(home: Path, message: str, paths=None):
    s = _state(home)
    _base_check(home, s)
    if TRUST in _status(home):
        raise ValueError('Change authorizations with trust, revoke or rotate only')
    return _write(home, message, s, _owner(home), paths)


def _branch(trust, tool):
    g = trust['generations'].get(slug(tool), 1)
    return ('agent' if g == 1 else 'agent-v' + str(g)) + '/' + tool


def _heads(h, prefix='refs/heads/'):
    lines = _git(h, 'for-each-ref', '--format=%(refname) %(objectname)', prefix)
    return {name[len(prefix):]: oid for name, oid in
            (line.split() for line in lines.splitlines()) if name.startswith(prefix)}


def stamp(home: Path, *, heads=None):
    all_heads = _heads(home) if heads is None else heads
    return hashlib.sha256(dump(all_heads).encode()).hexdigest()


def changed_paths(home: Path, old_oid: str, new_oid: str, *, max_changes: int = 64):
    """Return [(status, nfc_path), ...] between two ancestor-ordered 40-hex commits, or None to fallback."""
    if (not isinstance(old_oid, str) or not isinstance(new_oid, str)
            or not _OID40.fullmatch(old_oid) or not _OID40.fullmatch(new_oid)
            or max_changes < 0):
        return None
    if old_oid == new_oid:
        return []
    try:
        if not _ancestor(home, old_oid, new_oid):
            return None
        raw = _git(home, 'diff-tree', '--no-commit-id', '--name-status', '-r',
                   '--no-renames', '-z', old_oid, new_oid, check=False)
    except (ValueError, OSError):
        return None
    if raw is None:
        return None
    if not raw:
        return []
    tokens = raw.split('\0')
    if tokens[-1] != '' or len(tokens) % 2 != 1:
        return None
    changes = []
    for i in range(0, len(tokens) - 1, 2):
        status = tokens[i]
        rel = unicodedata.normalize('NFC', tokens[i + 1])
        if status not in ('A', 'M', 'D') or not rel:
            return None
        parts = rel.split('/')
        if any(not part or part in ('.', '..') or '\\' in part or '\n' in part or '\r' in part
               for part in parts):
            return None
        changes.append((status, rel))
        if len(changes) > max_changes:
            return None
    return changes


def read_blobs_at(home: Path, oid: str, rel_paths):
    """Batch-read bounded blob bytes at an exact 40-hex commit OID, or None on any mismatch."""
    if not isinstance(oid, str) or not _OID40.fullmatch(oid):
        return None
    unique = []
    seen = set()
    for rel in rel_paths:
        if (not isinstance(rel, str) or not rel
                or any(ch in rel for ch in ('\n', '\r', '\0'))):
            return None
        if rel not in seen:
            seen.add(rel)
            unique.append(rel)
    if not unique:
        return {}
    req = ''.join(f'{oid}:{rel}\n' for rel in unique).encode('utf-8')
    try:
        out = _git_bytes(home, 'cat-file', '--batch', data=req, check=False)
    except (ValueError, OSError):
        return None
    if out is None:
        return None
    blobs = {}
    pos = 0
    total = len(out)
    for rel in unique:
        nl = out.find(b'\n', pos)
        if nl == -1:
            return None
        try:
            header = out[pos:nl].decode('utf-8')
        except UnicodeDecodeError:
            return None
        parts = header.split()
        if len(parts) != 3 or parts[1] != 'blob' or not parts[2].isdecimal():
            return None
        size = int(parts[2])
        if size > MAX:
            return None
        start = nl + 1
        end = start + size
        if end >= total or out[end:end + 1] != b'\n':
            return None
        blobs[rel] = out[start:end]
        pos = end + 1
    if pos != total:
        return None
    return blobs


def _active(trust, device, tool):
    d = trust['devices'].get(device)
    if not d or ('*' not in d['tools'] and tool not in d['tools']):
        raise ValueError('Device is not trusted for this branch')
    return d


def _envelope(h, event, s, trust):
    who = s['device']
    if 'cut' in _active(trust, who, slug(event['tool'])):
        raise ValueError('Device revoked')
    slug(event['id'])
    safe(dump(event))
    body = {'device': who, 'epoch': trust['epoch'], 'event': event}
    sig = _run(['ssh-keygen', '-Y', 'sign', '-n', 'whyweft', '-f', str(_dir(h) / 'device')],
               dump(body))
    return dump({'payload': body, 'sig': sig})


def _blob(h, tip, name):
    return (_git(h, 'rev-parse', '--verify', '--quiet', tip + ':' + name, check=False) or '').strip()


def _check_envelope(h, value, trust, tool, name, blob, *, read_only=False):
    env = json.loads(value)
    payload = env['payload']
    dev = _active(trust, payload['device'], tool)
    if 'cut' in dev:
        cut = dev['cut'].get(tool)
        if not cut or _blob(h, cut, name) != blob:
            raise ValueError('Event outside the trusted revocation boundary')
    event = payload['event']
    if (event['tool'] != tool or name != 'proposals/' + slug(event['id']) + '.json'
            or not dev.get('since', 1) <= payload['epoch'] <= trust['epoch'] or dump(env) != value):
        raise ValueError('Malformed proposal')
    safe(dump(event))
    with tempfile.TemporaryDirectory(dir=None if read_only else _dir(h)) as tmp:
        signers, sig = Path(tmp) / 'allowed', Path(tmp) / 'sig'
        atomic(signers, 'signer ' + dev['key'] + '\n')
        atomic(sig, env['sig'])
        _run(['ssh-keygen', '-Y', 'verify', '-I', 'signer', '-n', 'whyweft',
              '-f', str(signers), '-s', str(sig)], dump(payload))
    return event


def _ancestor(h, a, b):
    return a == b or _git(h, 'merge-base', '--is-ancestor', a, b, check=False) is not None


def _history(h, start, tip):
    if not _ancestor(h, start, tip):
        raise ValueError('Unrelated history or rollback')
    lines = _git(h, 'log', '--reverse', '--format=%H%x00%P%x00%ae', start + '..' + tip)
    prev = start
    for line in lines.splitlines():
        oid, parent, email = line.split('\0')
        if parent != prev:
            raise ValueError('Nonlinear history rejected')
        yield oid, email.split('@')[0]
        prev = oid


def _check_branch(h, s, trust, tool, tip, *, read_only=False):
    # Cache validation of immutable Git objects for this exact signed trust policy.
    cache_path = _dir(h) / 'checked.json'
    raw_checked = read_cache(cache_path, {})
    checked = raw_checked if isinstance(raw_checked, dict) else {}
    key = str(trust['epoch']) + '/' + tool
    cached_tip = checked.get(key)
    if not isinstance(cached_tip, str) or not _OID40.fullmatch(cached_tip):
        cached_tip = None
    if cached_tip == tip:
        return
    start = cached_tip or s['base']
    if not _ancestor(h, start, tip):
        start = s['base']
    for oid, author in _history(h, start, tip):
        dev = _active(trust, author, tool)
        if 'cut' in dev and not _ancestor(h, oid, dev['cut'].get(tool, s['base'])):
            raise ValueError('Unauthorized transport after revocation')
        _verify_sig(h, oid, dev['key'], read_only=read_only)
        raw = _git(h, 'diff-tree', '--no-commit-id', '-r', '--no-renames', '-z', oid)
        change = raw.split('\0')
        if len(change) != 3:
            raise ValueError('One proposal per commit required')
        meta, name, _ = change
        if not meta.startswith(':000000 100644 ') or not meta.endswith(' A'):
            raise ValueError('Agent branch is append-only')
        blob = meta.split()[3]
        if int(_git(h, 'cat-file', '-s', blob)) > MAX:
            raise ValueError('Proposal too large')
        _check_envelope(h, _git(h, 'cat-file', 'blob', blob), trust, tool, name, blob, read_only=read_only)
    if not read_only:
        checked[key] = tip
        atomic(cache_path, dump(checked))


def _append_tree(h, s, tip, name, value):
    if len(value.encode()) > MAX:
        raise ValueError('Proposal too large')
    blob = _git(h, 'hash-object', '-w', '--stdin', data=value).strip()
    existing = _blob(h, tip, name)
    if existing:
        if existing != blob:
            raise ValueError('Conflicting event id')
        return tip
    with tempfile.TemporaryDirectory(dir=_dir(h)) as d:
        env = {'GIT_INDEX_FILE': str(Path(d) / 'index')}
        _git(h, 'read-tree', tip, env=env)
        _git(h, 'update-index', '--add', '--cacheinfo', '100644,' + blob + ',' + name, env=env)
        tree = _git(h, 'write-tree', env=env).strip()
    return _sign_commit(h, tree, tip, _dir(h) / 'device', s['device'], 'Append proposal')


def append(home: Path, event: dict):
    s, trust = _state(home), _trust(home)
    tool = slug(event['tool'])
    branch = _branch(trust, tool)
    prev = _heads(home).get(branch)
    tip = prev or s['base']
    _check_branch(home, s, trust, tool, tip)
    name = 'proposals/' + slug(event['id']) + '.json'
    if _blob(home, tip, name):
        old = json.loads(_git(home, 'show', tip + ':' + name))['payload']
        if old['event'] == event and old['device'] == s['device']:
            return tip
        raise ValueError('Conflicting proposal ID')
    oid = _append_tree(home, s, tip, name, _envelope(home, event, s, trust))
    _check_branch(home, s, trust, tool, oid)
    _git(home, 'update-ref', 'refs/heads/' + branch, oid, prev or ZERO)
    return oid


def _all(h, tip):
    rows = _git(h, 'ls-tree', '-rz', tip).split('\0')
    pairs = [row.split('\t', 1) for row in rows if row]
    if not pairs:
        return
    # The JSON envelope is canonical and always one line, without trailing LF.
    result = _git(h, 'cat-file', '--batch', data=''.join(meta.split()[2] + '\n'
                                                       for meta, _ in pairs)).split('\n')
    for i, (meta, path) in enumerate(pairs):
        yield path, meta.split()[2], result[i * 2 + 1]


def envelopes(home: Path, *, state=None, trust=None, heads=None, read_only=False):
    s = _state(home) if state is None else state
    trust = _trust(home, state=s) if trust is None else trust
    all_heads = _heads(home) if heads is None else heads
    for branch, tip in all_heads.items():
        m = BRANCH.fullmatch(branch)
        if m and branch == _branch(trust, m[1]):
            _check_branch(home, s, trust, m[1], tip, read_only=read_only)
            for _, _, value in _all(home, tip):
                yield json.loads(value)['payload']['event'], hashlib.sha256(value.encode()).hexdigest()


def events(home: Path):
    for event, _ in envelopes(home):
        yield event


def check_writer(home, tool, *, state=None, trust=None):
    s = _state(home) if state is None else state
    t = _trust(home, state=s) if trust is None else trust
    if 'cut' in _active(t, s['device'], tool):
        raise ValueError('Device revoked')


def require_owner(home):
    key = _owner(home)
    if _pub(str(key) + '.pub') != _state(home)['owner']:
        raise ValueError('Unexpected owner key')
    return key


def _url(value):
    if not (Path(value).is_absolute() or re.fullmatch(
            r'(?:ssh://(?:[\w.-]+@)?|https://|git@)[\w.-]+(?::[\d]+)?[/:][\w./-]+', value)):
        raise ValueError('Use an absolute local path, SSH or HTTPS without embedded credentials')
    return value


def _github_guard(url, pinned=None):
    """Require a stable private repository for GitHub.com HTTPS remotes."""
    if not url.lower().startswith('https://github.com/'):
        if pinned is not None:
            raise ValueError('Pinned GitHub repository URL changed')
        return None
    repo = url[19:].removesuffix('.git')
    if not re.fullmatch(r'[a-zA-Z0-9_-]+/[a-zA-Z0-9_.-]+', repo) or repo.split('/')[1] in ('.', '..'):
        raise ValueError('Expected GitHub owner/repository')
    info = json.loads(_run(['gh', 'api', '--hostname', 'github.com', 'repos/' + repo]))
    if (info.get('private') is not True or info.get('visibility') != 'private'
            or info.get('full_name', '').lower() != repo.lower() or not info.get('id')
            or (pinned is not None and pinned != info['id'])):
        raise ValueError('GitHub repository must remain private and match its original ID and name')
    return info['id']


def _fetch(h, s):
    url = s['url']
    repo_id = _github_guard(url, s.get('github_id'))
    if repo_id:
        s['github_id'] = repo_id
    lines = _git(h, 'ls-remote', '--heads', url)
    names = [line.split('\t')[1][11:] for line in lines.splitlines()]
    refs = [name for name in names if name == 'main' or BRANCH.fullmatch(name)]
    if not refs:
        return {}
    if 'main' not in refs:
        raise ValueError('Missing main')
    # Untrusted references do not update the checked-out main or any local agent branch.
    _git(h, 'fetch', '-q', '--no-tags', '--no-recurse-submodules', '--no-write-fetch-head',
         url, *[f'+refs/heads/{name}:refs/whyweft/in/{name}' for name in refs])
    stage = _heads(h, 'refs/whyweft/in/')
    return {name: stage[name] for name in refs}


def _check_main(h, s, tip):
    for oid, _ in _history(h, s['main'], tip):
        _verify_sig(h, oid, s['owner'])
        raw = _git(h, 'diff-tree', '--no-commit-id', '-r', '--no-renames', '-z', oid)
        parts = raw.split('\0')
        for meta, name in zip(parts[::2], parts[1::2]):
            _valid_path(name)
            if meta.endswith(' D'):
                continue
            if meta.split()[1] != '100644' or int(_git(h, 'cat-file', '-s', meta.split()[3])) > MAX:
                raise ValueError('Unsafe main entry')
    policy = json.loads(_git(h, 'show', tip + ':' + TRUST))
    if s['main'] != s['base']:
        previous = json.loads(_git(h, 'show', s['main'] + ':' + TRUST))
        if policy != previous and policy['epoch'] <= previous['epoch']:
            raise ValueError('Trust version rollback')
    return policy


def _check_seen(h, s, name, tip):
    old = s['seen'].get(name)
    if old and (not tip or not _ancestor(h, old, tip)):
        raise ValueError('Remote rollback: ' + name)


def _push(h, s, name, tip):
    _github_guard(s['url'], s.get('github_id'))
    _git(h, 'push', '-q', '--no-follow-tags', s['url'], tip + ':refs/heads/' + name)


def _sync_main(h, s, remote):
    tip = remote.get('main')
    if tip and not s['seen'].get('main') and _trust(h).get('previous_owners'):
        if not _ancestor(h, s['main'], tip):
            raise ValueError('Use an empty remote for owner recovery')
    _check_seen(h, s, 'main', tip)
    if tip and not _ancestor(h, tip, s['main']):
        _check_main(h, s, tip)
        _git(h, 'merge', '--ff-only', '-q', tip)
        s['main'] = tip
    elif tip != s['main']:
        _push(h, s, 'main', s['main'])
    s['seen']['main'] = s['main']
    _save(h, s)


def _recoverable(h, tip):
    # Old generations can contain arbitrary untrusted commits. Read only small proposal blobs.
    for row in _git(h, 'ls-tree', '-rlz', tip, '--', 'proposals').split('\0'):
        if not row:
            continue
        meta, path = row.split('\t', 1)
        mode, kind, blob, size = meta.split()
        if (mode == '100644' and kind == 'blob' and int(size) <= MAX
                and re.fullmatch(r'proposals/[a-zA-Z0-9_-]{1,80}\.json', path)):
            try:
                value = _git(h, 'cat-file', 'blob', blob)
            except UnicodeDecodeError:
                continue
            yield path, blob, value


def _merge(h, s, trust, tool, tip, other, *, salvage=False):
    """Copy original immutable envelopes only. Transport commits are signed anew."""
    if not salvage:
        if _ancestor(h, other, tip):
            return tip
        if _ancestor(h, tip, other):
            return other
    for name, blob, value in (_recoverable if salvage else _all)(h, other):
        old = _blob(h, tip, name)
        if old == blob:
            continue
        if salvage:
            try:
                _check_envelope(h, value, trust, tool, name, blob)
            except (ValueError, KeyError, TypeError):
                continue
        if old:
            raise ValueError('Conflicting original envelopes for the same ID')
        tip = _append_tree(h, s, tip, name, value)
    return tip


def _sync_agent(h, s, trust, tool, local, remote):
    name = _branch(trust, tool)
    old, upstream = local.get(name), remote.get(name)
    _check_seen(h, s, name, upstream)
    tip = upstream or s['base']
    _check_branch(h, s, trust, tool, tip)
    if old and old != tip:
        _check_branch(h, s, trust, tool, old)
        tip = _merge(h, s, trust, tool, tip, old)
    # After a rotation only valid original signatures can carry old data forward.
    # No invalid transport head itself is ever attached to the new branch.
    for source in (local, remote):
        for branch, oid in source.items():
            m = BRANCH.fullmatch(branch)
            if (m and m[1] == tool and branch != name
                    and (branch.startswith('agent/') or
                         int(branch.split('/')[0][7:]) < trust['generations'].get(tool, 1))):
                if oid == s['seen'].get('copied:' + branch):
                    continue
                if not _ancestor(h, oid, tip):
                    tip = _merge(h, s, trust, tool, tip, oid, salvage=True)
                s['seen']['copied:' + branch] = oid
    if tip == s['base']:
        return
    _check_branch(h, s, trust, tool, tip)
    if tip != upstream:
        _push(h, s, name, tip)
    if tip != old:
        _git(h, 'update-ref', 'refs/heads/' + name, tip, old or ZERO)
    s['seen'][name] = tip
    _save(h, s)


def sync_plan(home: Path):
    """Compare local Git objects only. Even an equal tip is not authenticated."""
    state = _state(home)

    def git(*args, check=True):
        return _git(home, '--git-dir=.git', *args, check=check,
                    env={'GIT_NO_LAZY_FETCH': '1', 'GIT_OPTIONAL_LOCKS': '0', 'GIT_ALLOW_PROTOCOL': ''})

    local, snapshot = {}, {}
    prefixes = {'refs/heads/': local, 'refs/whyweft/in/': snapshot}
    for row in git('for-each-ref', '--format=%(refname) %(objectname)', *prefixes).splitlines():
        ref, oid = row.split(' ')
        for prefix, tips in prefixes.items():
            name = ref.removeprefix(prefix)
            if name == 'main' or BRANCH.fullmatch(name):
                tips[name] = oid
    main = local.get('main')
    if not main or not _OID40.fullmatch(main) or main != state['main']:
        raise ValueError('Local main does not match trusted state')
    # Read generation metadata without populating the trust cache.
    trust = json.loads(git('cat-file', 'blob', main + ':' + TRUST))
    seen = {k: v for k, v in state['seen'].items() if k == 'main' or BRANCH.fullmatch(k)}

    def rollback(name):
        old, tip = seen.get(name), snapshot.get(name)
        if not old or old == tip:
            return False
        return (not tip or not _OID40.fullmatch(old) or
                git('merge-base', '--is-ancestor', old, tip, check=False) is None)

    def relation(name):
        here, other = local.get(name), snapshot.get(name)
        if not other:
            return 'missing_snapshot'
        if not here:
            return 'missing_local'
        if here == other:
            return 'equal'
        base = git('merge-base', here, other, check=False)
        if not base:
            return 'unknown_ancestry'
        return {here: 'snapshot_ahead', other: 'local_ahead'}.get(
            base.strip(), 'diverged_blocked' if name == 'main' else 'diverged')

    def proposals(tip):
        blobs = {}
        if not tip:
            return blobs
        for row in git('ls-tree', '-rz', tip, '--', 'proposals').split('\0'):
            if not row:
                continue
            meta, path = row.split('\t', 1)
            mode, kind, oid = meta.split()
            if (mode == '100644' and kind == 'blob' and
                    re.fullmatch(r'proposals/[a-zA-Z0-9_-]{1,80}\.json', path)):
                blobs[path] = oid
        return blobs

    tools = {}
    names = local.keys() | snapshot.keys()
    old_tools = set()
    for branch in names:
        match = BRANCH.fullmatch(branch)
        if match and int(branch.split('/')[0][7:] or 1) < trust['generations'].get(match[1], 1):
            old_tools.add(match[1])
    for tool in sorted({m[1] for n in names | seen.keys() if (m := BRANCH.fullmatch(n))}):
        name = _branch(trust, tool)
        left, right = proposals(local.get(name)), proposals(snapshot.get(name))
        shared = left.keys() & right.keys()
        duplicate = sum(left[k] == right[k] for k in shared)
        tools[tool] = dict(relation=relation(name), missing_snapshot=name not in snapshot,
                           old_generation=tool in old_tools,
                           suspected_rollback=rollback(name),
                           proposals=dict(duplicate=duplicate, conflict=len(shared) - duplicate,
                                          local_only=len(left) - len(shared),
                                          snapshot_only=len(right) - len(shared)))
    inputs = artifact_digest('sync-inputs', dict(local=local, snapshot=snapshot, seen=seen))
    plan = dict(version=1, verification='topology_only', snapshot_may_be_stale=True,
                main=relation('main'), suspected_rollback=rollback('main'), tools=tools, inputs=inputs)
    return dict(plan, digest=artifact_digest('sync-plan', plan))


def sync(home: Path):
    verify(home)
    s = _state(home)
    if not s.get('url'):
        return {'mode': 'local', 'main': s['main']}
    remote = _fetch(home, s)
    _sync_main(home, s, remote)
    local, trust = _heads(home), _trust(home)
    tools = sorted({m[1] for key in (*local, *remote, *s['seen'])
                    if (m := BRANCH.fullmatch(key))})
    failed = []
    for tool in tools:
        try:
            _sync_agent(home, s, trust, tool, local, remote)
        except (ValueError, KeyError, TypeError, IndexError):
            failed.append(tool)
    if failed:
        raise ValueError('Sync incomplete. Inspect quarantined or competing branches: ' +
                         ', '.join(failed))
    return {'mode': 'synced', 'main': s['main'], 'tools': tools}


def proof(home: Path, event: dict):
    s, trust = _state(home), _trust(home)
    tool = event['tool']
    ref = _branch(trust, tool)
    oid = _heads(home)[ref]
    _check_branch(home, s, trust, tool, oid)
    blob = _blob(home, oid, 'proposals/' + slug(event['id']) + '.json')
    if not blob:
        raise ValueError('Missing proposal')
    original = _git(home, 'cat-file', 'blob', blob)
    if json.loads(original)['payload']['event'] != event:
        raise ValueError('Inconsistent proposal')
    return {'ref': ref, 'oid': oid, 'blob': blob,
            'digest': hashlib.sha256(original.encode()).hexdigest()}


def published(home: Path, events: list[dict]):
    s, trust = _state(home), _trust(home)
    local = _heads(home)
    other = _fetch(home, s) if s.get('url') else local
    if s['main'] != other.get('main'):
        return False
    for event in events:
        tool = slug(event['tool'])
        name = _branch(trust, tool)
        path = 'proposals/' + slug(event['id']) + '.json'
        if name not in local or name not in other:
            return False
        _check_seen(home, s, name, other[name])
        _check_branch(home, s, trust, tool, other[name])
        blob = _blob(home, other[name], path)
        if not blob or _blob(home, local[name], path) != blob:
            return False
        if json.loads(_git(home, 'cat-file', 'blob', blob))['payload']['event'] != event:
            return False
    return True


def _change(h, args):
    verify(h)
    s, trust = _state(h), _trust(h)
    op = args.vcs_op
    if op == 'trust':
        name = slug(args.name)
        pub = _pub(args.pubkey)
        devices = trust['devices']
        if name in devices or pub in [entry['key'] for entry in devices.values()]:
            raise ValueError('Device or key already registered')
        devices[name] = {'key': pub, 'since': trust['epoch'] + 1,
                         'tools': [slug(t) for t in args.tools] or ['*']}
    elif op == 'revoke':
        dev = trust['devices'].get(slug(args.name))
        if not dev or 'cut' in dev:
            raise ValueError('Unknown or revoked device')
        cuts = {}
        for name, tip in _heads(h).items():
            m = BRANCH.fullmatch(name)
            if m and _branch(trust, m[1]) == name:
                _check_branch(h, s, trust, m[1], tip)
                cuts[m[1]] = tip
        dev['cut'] = cuts
    else:
        tool = slug(args.tool)
        current = _heads(h).get(_branch(trust, tool))
        if current:
            _check_branch(h, s, trust, tool, current)
        trust['generations'][tool] = trust['generations'].get(tool, 1) + 1
        if current:
            _git(h, 'update-ref', 'refs/heads/' + _branch(trust, tool), current, ZERO)
    trust['epoch'] += 1
    key = _owner(h)
    path = h / 'Brain' / TRUST
    previous = path.read_text()
    atomic(path, dump(trust) + '\n')
    try:
        oid = _write(h, 'Owner: ' + op, s, key, [path])
    except Exception as exc:
        try:
            atomic(path, previous)
            _git(h, 'restore', '--staged', '--', TRUST)
        except Exception as rb_exc:
            exc.add_note('rollback failed: ' + type(rb_exc).__name__)
        raise
    return {'main': oid, 'epoch': trust['epoch']}


def _join(h, args):
    name = read(_dir(h) / 'name.json')
    if not name:
        raise ValueError('Run device-key first')
    if not re.fullmatch('[0-9a-f]{40}', args.pin):
        raise ValueError('Pass the full trusted main commit')
    url, public = _url(args.url), _pub(args.owner_pubkey)
    if (h / 'Brain').exists() and any((h / 'Brain').iterdir()):
        raise ValueError('Join requires an empty Brain')
    # Validate and check out in a temporary worktree so a bad pin is retryable.
    with tempfile.TemporaryDirectory(dir=_dir(h)) as tmp:
        stage = Path(tmp)
        _repo(stage)
        _dir(stage).mkdir(parents=True)
        s = _prepare_join(stage, url, public, name, args.pin, _pub(_dir(h) / 'device.pub'),
                          recovered=getattr(args, 'recovered', False))
        os.replace(stage / 'Brain', h / 'Brain')
    _save(h, s)
    local(h)
    return sync(h)


def _prepare_join(h, url, public, name, pin, device_public, *, recovered=False):
    s = dict(url=url, owner=public, device=name, seen={})
    remote = _fetch(h, s)
    if remote.get('main') != pin:
        raise ValueError('Expected the out-of-band pinned main')
    root = _git(h, 'rev-list', '--max-parents=0', pin).strip()
    s.update(base=root, main=root)
    if recovered:
        from .recovery import verify_lineage
        policy = verify_lineage(h, root, pin, public)
    else:
        _verify_sig(h, root, public)
        if _git(h, 'ls-tree', root):
            raise ValueError('Nonempty base')
        policy = _check_main(h, s, pin)
    entry = policy['devices'].get(name, {})
    if entry.get('key') != device_public or 'cut' in entry:
        raise ValueError('Owner has not authorized this device')
    _git(h, 'update-ref', 'refs/heads/main', pin, ZERO)
    _git(h, 'read-tree', '-u', '--reset', pin)
    s.update(main=pin, seen={'main': pin})
    return s


def _remote(h, args):
    verify(h)
    s = _state(h)
    if s.get('url') and s['url'] != args.url:
        raise ValueError('Remote already pinned. Join separately to migrate.')
    s['url'] = _url(args.url)
    repo_id = _github_guard(s['url'], s.get('github_id'))
    if repo_id:
        s['github_id'] = repo_id
    _save(h, s)
    return {'configured': True}


def commands(subparsers):
    from .recovery import recover
    p = subparsers.add_parser('recover-owner', help='Preview an independent offline vault with a new signer')
    p.add_argument('destination', type=Path)
    p.add_argument('--new-key', type=Path, required=True)
    p.add_argument('--device', required=True)
    p.add_argument('--apply', metavar='REVIEW_DIGEST')
    p.set_defaults(handler=recover)
    p = subparsers.add_parser('sync-plan', help='Preview topology only from possibly stale local refs')
    p.set_defaults(handler=lambda h, args: sync_plan(h), unlocked=True)
    p = subparsers.add_parser('device-key', help='Prepare a separate local device identity')
    p.add_argument('name')
    p.set_defaults(handler=lambda h, args: _device_key(h, args.name))
    p = subparsers.add_parser('remote', help='Pin a private Git URL or local bare repository')
    p.add_argument('url')
    p.set_defaults(handler=_remote)
    p = subparsers.add_parser('join', help='Join with a trusted owner public key and main commit')
    p.add_argument('url')
    p.add_argument('--recovered', action='store_true', help='Check historical owner ranges from a separately pinned recovery tip')
    p.add_argument('owner_pubkey', type=Path)
    p.add_argument('pin')
    p.set_defaults(handler=_join)
    for op in ('trust', 'revoke', 'rotate'):
        p = subparsers.add_parser(op, help='Owner device/branch authorization')
        p.add_argument('tool' if op == 'rotate' else 'name')
        if op == 'trust':
            p.add_argument('pubkey', type=Path)
            p.add_argument('--tools', nargs='+', default=[])
        p.set_defaults(handler=_change, vcs_op=op)
