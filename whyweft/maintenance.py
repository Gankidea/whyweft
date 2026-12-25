"""Owner-only maintenance. No handler in this module signs main."""
import hashlib
import os
import plistlib
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from . import library, store, vcs, weave
from .layout import display_title, ensure_private_dir, ensure_private_sub
from .common import atomic, dump, fsync_dir, read, slug

SHANGHAI = ZoneInfo('Asia/Shanghai')


def _usage(db, day):
    path = Path(str(db) + '.usage')
    if not path.exists():
        return {}
    with closing(sqlite3.connect(path)) as conn:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='uses'").fetchone():
            return {}
        return {(cid, revision): (tasks, days) for cid, revision, tasks, days in
                conn.execute('SELECT id,rev,count(*),count(DISTINCT day) FROM uses '
                             'WHERE day BETWEEN ? AND ? GROUP BY id,rev',
                             ((day - timedelta(days=29)).isoformat(), day.isoformat()))}


def _review(cards, pending, held, day, uses, single, idle):
    urgent: list[dict[str, str | int]] = []
    routine: list[dict[str, str | int]] = []
    quiet = {}
    for eid, event in sorted((pending | held).items()):
        age = (day - date.fromisoformat(event['created_at'])).days
        flags = []
        if eid in held:
            flags.append('隔离待复核')
        if event.get('conflict'):
            flags.append('冲突')
        if age >= 7:
            flags.append('待审至少七天')
        verb = '修订' if event.get('target') else '新增'
        (urgent if flags else routine).append({
            'id': eid, 'scope': event['scope'], 'tool': event['tool'], 'stage': event['stage'],
            'sources': len(set(event.get('sources', []))), 'action': '、'.join(flags) or verb})
    # Invalidate inactive dependencies transitively without recursive traversal.
    unavailable = set()
    dependents: dict[str, set[str]] = {}
    for cid, card in cards.items():
        if card['category'] == '01' or card['status'] != 'active':
            unavailable.add(cid)
            continue
        if any(card.get(k) and card[k] <= day.isoformat() for k in ('review_due', 'valid_until')):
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
    for cid, card in sorted(cards.items()):
        if card['category'] == '01' or card['status'] in ('revoked', 'archived'):
            continue
        revision, tier = card['revision'], card['tier']
        count, days = uses.get((cid, revision), (0, 0))
        row = {'id': cid, 'revision': revision, 'scope': card['scope'], 'uses': count}
        if cid in unavailable:
            if card.get('valid_until') and card['valid_until'] <= day.isoformat():
                message = '已过期，建议归档'
            elif card.get('review_due') and card['review_due'] <= day.isoformat():
                message = '复查到期，请核验证据'
            else:
                message = '依赖或来源失效，待复核'
            urgent.append(dict(row, action=message))
        elif count >= 3 and days >= 2 and tier != 'long' and card.get('sources'):
            routine.append(dict(row, action='请核实独立证据后升级至' +
                                ('中期' if tier == 'short' else '长期')))
        elif single and count == 0 and tier != 'short':
            # Only uninterrupted observations on the same revision qualify.
            key = f'{cid}@{revision}'
            quiet[key] = idle.get(key, day.isoformat())
            if (day - date.fromisoformat(quiet[key])).days >= (14 if tier == 'medium' else 60):
                routine.append(dict(row, action='两轮未用，建议降一级'))
    return urgent, routine, quiet


def _catalog(home, day, cards, paths):
    """Owner-only file navigation. Never send titles to Git or assistant APIs."""
    path = home / '记忆目录.md'
    marker = '<!-- Whyweft local catalog -->'
    if path.is_symlink():
        return
    old = path.read_text() if path.exists() else ''
    if path.exists() and not old.startswith(marker):
        return
    groups: dict[str, list[str]] = {}
    for cid, card in cards.items():
        if card['status'] != 'active' or card['category'] == '01':
            continue
        scope = card['scope']
        title = display_title(card).replace('\\', '＼').replace('[', '［').replace(']', '］')
        title = title.replace('<', '＜').replace('>', '＞').replace('!', '！')
        target = paths[cid].relative_to(home).as_posix()
        due = card['review_due']
        groups.setdefault(scope, []).append(
            f"- [{title}]({target}) · v{card['revision']} · {due} 复核")
    lines = [marker, '# 我的记忆目录', '',
             f'{day} 日结生成，手动修改会被下次日结覆盖。只列正式卡片，不含身份与待审内容。'
             '到期或依赖失效时，以接口实时可用性为准。']
    if (home / '记忆' / library.INDEX).is_file():
        lines.extend(['', f'[阅读目录与原件迁移预览](记忆/{library.INDEX})'])
    elif (home / '记忆' / library.PLAN).is_file():
        lines.extend(['', f'[五组阅读文件与待复核清单](记忆/{library.PLAN})'])
    if not groups:
        lines.extend(['', '尚无正式卡片。首次导入候选和日常提案的数量见 00_收件箱 的日结。'])
    for scope in sorted(groups, key=lambda x: (x != 'global', x)):
        name = '全局共享' if scope == 'global' else '项目 ' + scope
        lines.extend(['', f'## {name}（{len(groups[scope])} 条）', '', *sorted(groups[scope])])
    text = '\n'.join(lines) + '\n'
    if text != old:
        atomic(path, text)


def _daily(home, day):
    state = vcs._state(home)
    vcs.verify(home, state=state)
    heads = vcs._heads(home)
    if heads.get('main') != state['main']:
        raise ValueError('Unexpected main revision. Restore the last trusted snapshot.')
    trust = vcs._trust(home, state=state)
    ctx = {
        'home': Path(home).resolve(),
        'state': state,
        'verified': True,
        'head': state['main'],
        'heads': heads,
        'vcs_stamp': vcs.stamp(home, heads=heads),
        'trust': trust,
    }
    snap = store.snapshot(home, ctx=ctx)
    cards, paths, _, events, pending, held = snap
    _catalog(home, day, cards, paths)
    db = store.database(home, ctx=ctx, snapshot=snap)
    copies = _refresh_library(home, snapshot=snap, db=db)
    uses = _usage(db, day)
    single = len(trust['devices']) == 1 and Path(str(db) + '.usage').exists()
    state = home / 'Workspace/daily.json'
    last = read(state, {})
    yesterday = (day - timedelta(days=1)).isoformat()
    idle = last.get('idle', {}) if last.get('date') in (yesterday, day.isoformat()) else {}
    urgent, routine, quiet = _review(cards, pending, held, day, uses, single, idle)
    sources = {e['id']: store.digest(e) for e in events.values() if e['kind'] == 'milestone'}
    # A daily retry with late events refreshes one report. Keep the original baseline.
    baseline = last.get('baseline' if last.get('date') == day.isoformat() else 'events', {})
    new = sum(baseline.get(i) != h for i, h in sources.items())
    report = home / '00_收件箱' / f'{day}_日结.md'
    lines = [f'# {day} · Whyweft 日结', '', '## 必须看']
    for label, rows in (('', urgent), ('## 可批量审核', routine)):
        if label:
            lines.extend(['', label])
        for row in rows:
            if 'tool' in row:
                origin = f"{row['tool']} / {row['stage']}，来源 {row['sources']}"
            else:
                origin = f"v{row['revision']}，近 30 天有用 {row['uses']} 次"
            lines.append(f"- {row['scope']} · `{row['id']}` · {row['action']}（{origin}）")
        if not rows:
            lines.append('- 无')
    imports = []
    for manifest in sorted((home / 'Workspace/First-Weave').glob('*/manifest.json')):
        try:
            doc = weave._load(home, manifest.parent.name)
            if doc['state'] in ('open', 'prepared'):
                imports.append(f"- `{doc['batch']}` · 候选 {len(weave._cards(doc))} 条，待本人核对")
        except (ValueError, OSError, KeyError, TypeError):
            imports.append('- 导入清单异常，请检查本机暂存区')
    if imports:
        lines.extend(['', '## 首次导入（仅本机）', *imports])
    lines.extend(['', '## 仅统计', f'- 本轮新增 {new} 条小结' if new else '- 未收到新小结',
                  f'- 待审 {len(pending)}，隔离 {len(held)}',
                  '- 使用覆盖仅本机' if single else '- 使用覆盖未知，不按低频降级',
                  f'- 主线 `{ctx["head"]}`', ''])
    text = '\n'.join(lines)
    if (home / '00_收件箱').is_symlink() or report.is_symlink():
        raise ValueError('Unsafe report location')
    ensure_private_sub(home, '00_收件箱')
    if not report.exists() or report.read_text() != text:
        atomic(report, text)
    # Report is durable before advancing the checkpoint. A crash only replays an overwrite.
    atomic(state, dump({'date': day.isoformat(), 'events': sources, 'baseline': baseline,
                        'idle': quiet, 'report': report.name}))
    result = {'report': report.name, 'new': new, 'urgent': len(urgent), 'routine': len(routine)}
    if copies is not None:
        result['library'] = copies
    return result


def _asset(home, args):
    key = slug(args.id)
    index = home / 'Workspace/links' / (key + '.json')
    if index.parent.is_symlink():
        raise ValueError('Unsafe mapping location')
    old = read(index)
    if args.bind:
        if old and not args.replace:
            raise ValueError('Existing asset. Check it first, then use --replace to rebind')
        source = args.file.expanduser().absolute()
    elif old:
        source = Path(old['path'])
    else:
        return {'id': key, 'status': 'unmapped'}
    if source.is_symlink() or source.resolve().is_relative_to(home.resolve()):
        raise ValueError('Only external regular asset files are permitted')
    if not source.is_file():
        if args.bind:
            raise ValueError('Asset missing')
        return {'id': key, 'status': 'missing'}
    if source.stat().st_nlink != 1:
        raise ValueError('Refusing hard-linked assets')
    with source.open('rb') as stream:
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    if args.bind:
        if old and old['sha256'] != digest:
            raise ValueError('Different content requires a new asset ID')
        ensure_private_dir(index.parent)
        atomic(index, dump({'path': str(source.resolve()), 'sha256': digest}))
        return {'id': key, 'status': 'linked'}
    return {'id': key, 'status': 'ok' if digest == old['sha256'] else 'mismatch'}


def _brief_stderr(raw):
    if not raw:
        return ''
    text = raw.decode('utf-8', 'replace') if isinstance(raw, (bytes, bytearray)) else str(raw)
    return ' '.join(line.strip() for line in text.splitlines() if line.strip())[:240]


def _backup(home, recipient):
    """Stream a verified bundle into CMS. No plaintext backup on disk."""
    vcs.verify(home)
    raw_cert = recipient.expanduser()
    if raw_cert.is_symlink():
        raise ValueError('Recipient certificate cannot be a symbolic link')
    try:
        cert = raw_cert.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise ValueError('Expected an external public recipient certificate') from exc
    if not cert.is_file() or cert.is_relative_to(home.resolve()):
        raise ValueError('Expected an external public recipient certificate')
    trust = vcs._trust(home)
    refs = ['refs/heads/main']
    for name, oid in vcs._heads(home).items():
        m = vcs.BRANCH.fullmatch(name)
        if m and vcs._branch(trust, m[1]) == name:
            vcs._check_branch(home, vcs._state(home), trust, m[1], oid)
            refs.append('refs/heads/' + name)
    folder = home / 'Backups'
    if folder.is_symlink():
        raise ValueError('Invalid backup location')
    ensure_private_dir(folder)
    name = datetime.now(SHANGHAI).strftime('%Y%m%dT%H%M%S%f') + '.bundle.cms'
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    env.update(GIT_NO_REPLACE_OBJECTS='1', GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1')
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        output = Path(tmp) / name
        with subprocess.Popen(['git', '-C', str(home / 'Brain'), '-c', 'core.hooksPath=/dev/null',
                               'bundle', 'create', '-q', '-', *refs],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env) as proc:
            try:
                assert proc.stdout is not None
                with proc.stdout:
                    result = subprocess.run(
                        ['openssl', 'cms', '-encrypt', '-binary', '-outform',
                         'DER', '-aes-256-gcm', '-out', str(output), str(cert)],
                        stdin=proc.stdout, stderr=subprocess.PIPE, timeout=300,
                    )
                git_rc = proc.wait(timeout=30)
                git_err = _brief_stderr(proc.stderr.read(4096)) if proc.stderr is not None else ''
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=5)
                if proc.stderr is not None:
                    proc.stderr.close()
        openssl_err = _brief_stderr(getattr(result, 'stderr', b''))
        if result.returncode:
            detail = f': {openssl_err}' if openssl_err else ''
            if git_rc and git_rc not in (-13, 141) and git_err:
                detail = f'{detail}; git bundle (rc={git_rc}): {git_err}'
            raise ValueError(f'Encrypted bundle failed: openssl cms exited {result.returncode}{detail}')
        if git_rc:
            detail = f': {git_err}' if git_err else ''
            raise ValueError(f'Encrypted bundle failed: git bundle exited {git_rc}{detail}')
        if not output.is_file() or not output.stat().st_size:
            raise ValueError('Encrypted bundle failed: empty or missing output')
        output.chmod(0o600)
        os.replace(output, folder / name)
        fsync_dir(folder)
    return {'backup': name, 'head': vcs.head(home)}


def verify_backup(bundle_path, key_path, *, cert_path=None, home=None):
    """Decrypt a CMS backup inside an isolated temporary directory and verify the Git bundle."""
    raw_bundle = Path(bundle_path).expanduser()
    if raw_bundle.is_symlink():
        raise ValueError('Backup bundle cannot be a symbolic link')
    try:
        bundle = raw_bundle.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise ValueError('Expected an existing encrypted backup file') from exc
    if not bundle.is_file():
        raise ValueError('Expected an existing encrypted backup file')
    encrypted_bytes = bundle.stat().st_size
    if encrypted_bytes == 0:
        raise ValueError('Backup verification failed: encrypted backup file is empty')

    raw_key = Path(key_path).expanduser()
    if raw_key.is_symlink():
        raise ValueError('Private key cannot be a symbolic link')
    try:
        key = raw_key.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise ValueError('Expected an existing external private key') from exc
    if not key.is_file():
        raise ValueError('Expected an existing external private key')

    home_resolved = Path(home).expanduser().resolve() if home is not None else None
    if home_resolved is not None and key.is_relative_to(home_resolved):
        raise ValueError('Private key must reside outside the vault')

    cert = None
    if cert_path is not None:
        raw_cert = Path(cert_path).expanduser()
        if raw_cert.is_symlink():
            raise ValueError('Recipient certificate cannot be a symbolic link')
        try:
            cert = raw_cert.resolve(strict=True)
        except (OSError, RuntimeError) as exc:
            raise ValueError('Expected an existing external recipient certificate') from exc
        if not cert.is_file() or (home_resolved is not None and cert.is_relative_to(home_resolved)):
            raise ValueError('Expected an existing external recipient certificate')

    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    env.update(
        GIT_NO_REPLACE_OBJECTS='1',
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_CONFIG_NOSYSTEM='1',
        GIT_TERMINAL_PROMPT='0',
        LC_ALL='C',
    )

    with tempfile.TemporaryDirectory(prefix='whyweft-verify-') as tmp_dir:
        tmp = Path(tmp_dir)
        os.chmod(tmp, 0o700)
        decrypted = tmp / 'verified.bundle'
        bare = tmp / 'probe.git'
        try:
            # Pre-create with 0600 before decrypting so plaintext is never world/group-readable.
            dec_fd = os.open(decrypted, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            os.close(dec_fd)
            openssl_cmd = [
                'openssl', 'cms', '-decrypt', '-binary', '-inform', 'DER',
                '-in', str(bundle), '-inkey', str(key),
            ]
            if cert is not None:
                openssl_cmd.extend(['-recip', str(cert)])
            openssl_cmd.extend(['-out', str(decrypted)])
            dec = subprocess.run(openssl_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=300)
            if dec.returncode:
                detail = _brief_stderr(dec.stderr)
                suffix = f': {detail}' if detail else ''
                raise ValueError(f'Backup verification failed: openssl cms exited {dec.returncode}{suffix}')
            if not decrypted.is_file() or not decrypted.stat().st_size:
                raise ValueError('Backup verification failed: decrypted bundle is empty or missing')
            decrypted.chmod(0o600)
            bundle_bytes = decrypted.stat().st_size

            init_res = subprocess.run(
                ['git', 'init', '--bare', '-q', '--object-format=sha1', str(bare)],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, timeout=60,
            )
            if init_res.returncode:
                detail = _brief_stderr(init_res.stderr)
                suffix = f': {detail}' if detail else ''
                raise ValueError(f'Backup verification failed: git init exited {init_res.returncode}{suffix}')

            ver_res = subprocess.run(
                ['git', '-C', str(bare), '-c', 'core.hooksPath=/dev/null',
                 '-c', 'transfer.fsckObjects=true', 'bundle', 'verify', str(decrypted)],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, timeout=300,
            )
            if ver_res.returncode:
                detail = _brief_stderr(ver_res.stderr or ver_res.stdout)
                suffix = f': {detail}' if detail else ''
                raise ValueError(f'Backup verification failed: git bundle verify exited {ver_res.returncode}{suffix}')

            # `git bundle verify` only checks headers/prerequisites; unbundle with fsckObjects
            # verifies the full pack stream checksum and every commit/tree/blob object.
            unbundle_res = subprocess.run(
                ['git', '-C', str(bare), '-c', 'core.hooksPath=/dev/null',
                 '-c', 'transfer.fsckObjects=true', 'bundle', 'unbundle', str(decrypted)],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, timeout=300,
            )
            if unbundle_res.returncode:
                detail = _brief_stderr(unbundle_res.stderr or unbundle_res.stdout)
                suffix = f': {detail}' if detail else ''
                raise ValueError(f'Backup verification failed: git bundle unbundle exited {unbundle_res.returncode}{suffix}')

            heads_res = subprocess.run(
                ['git', '-C', str(bare), '-c', 'core.hooksPath=/dev/null',
                 'bundle', 'list-heads', str(decrypted)],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, timeout=60,
            )
            if heads_res.returncode:
                detail = _brief_stderr(heads_res.stderr)
                suffix = f': {detail}' if detail else ''
                raise ValueError(f'Backup verification failed: git bundle list-heads exited {heads_res.returncode}{suffix}')
            refs: dict[str, str] = {}
            for line in heads_res.stdout.decode('utf-8', 'replace').splitlines():
                parts = line.split(None, 1)
                if len(parts) == 2:
                    refs[parts[1]] = parts[0]
            if not refs:
                raise ValueError('Backup verification failed: bundle contains no refs')
            has_main = 'refs/heads/main' in refs
            return {
                'verified': True,
                'recoverable': has_main,
                'backup': bundle.name,
                'encrypted_bytes': encrypted_bytes,
                'bundle_bytes': bundle_bytes,
                'main': refs.get('refs/heads/main'),
                'ref_count': len(refs),
                'refs': refs,
            }
        finally:
            decrypted.unlink(missing_ok=True)
            shutil.rmtree(tmp, ignore_errors=True)


def _window(clock):
    local = clock.astimezone(SHANGHAI)
    return (local - timedelta(hours=23, minutes=30)).date()


def _refresh_library(home, **kwargs):
    try:
        return library.refresh(home, automatic=True, **kwargs)
    except (OSError, ValueError, sqlite3.Error, KeyError, TypeError) as exc:
        print('Whyweft: reading copies unavailable. Check with library.', file=sys.stderr)
        return {'status': 'unavailable', 'reason': type(exc).__name__}


def _tick(home, args):
    day = _window(datetime.now(SHANGHAI))
    if args.recipient and not args.leader:
        raise ValueError('Only the designated leader can schedule backups')
    result = {}
    try:
        result['sync'] = store.synchronize(home)
    except (ValueError, OSError, subprocess.SubprocessError):
        result['sync'] = {'mode': 'failed'}
    if args.leader:
        if read(home / 'Workspace/schedule-date.json', '') < day.isoformat():
            # Catch up all unseen events in one current-day reconciliation.
            result['daily'] = _daily(home, datetime.now(SHANGHAI).date())
            atomic(home / 'Workspace/schedule-date.json', dump(day.isoformat()))
        if args.recipient and read(home / 'Workspace/backup-date.json', '') < day.isoformat():
            result.update(_backup(home, args.recipient))
            atomic(home / 'Workspace/backup-date.json', dump(day.isoformat()))
    if result['sync']['mode'] == 'failed':
        raise ValueError('Synchronization failed. Local review and backup run independently; retry next tick.')
    if 'daily' not in result:
        refreshed = _refresh_library(home)
        if refreshed is not None:
            result['library'] = refreshed
    return result


def _schedule(home, args):
    vcs.verify(home)
    opts = [sys.executable, '-m', 'whyweft', '--home', str(home.resolve()), 'tick']
    if args.leader:
        opts.append('--leader')
    if args.recipient:
        if not args.leader:
            raise ValueError('Only the designated leader can schedule backups')
        opts.extend(['--recipient', str(args.recipient.expanduser().resolve(strict=True))])
    label = 'local.whyweft.' + store.digest(str(home.resolve()))[:12]
    path = home / 'Workspace' / (label + '.plist')
    dirs = sorted({str(Path(executable).parent) for name in ('git', 'openssl', 'ssh-keygen', 'gh')
                   if (executable := shutil.which(name))})
    config = {'Label': label, 'ProgramArguments': opts, 'RunAtLoad': True, 'StartInterval': 300,
              'WorkingDirectory': str(Path(__file__).resolve().parent.parent),
              'EnvironmentVariables': {'PYTHONNOUSERSITE': '1', 'PYTHONDONTWRITEBYTECODE': '1', 'PATH': ':'.join(dirs + ['/usr/bin', '/bin'])}}
    atomic(path, plistlib.dumps(config).decode())
    return {'plist': str(path), 'installed': False}


def commands(subparsers):
    p = subparsers.add_parser('library', help='Build local reading copies and a migration preview without signing')
    p.set_defaults(handler=lambda h, a: library.refresh(h))
    p = subparsers.add_parser('daily', help='Reconcile locally without approving proposals')
    p.set_defaults(handler=lambda h, a: _daily(h, datetime.now(SHANGHAI).date()))
    for name, func in [('schedule', _schedule), ('tick', _tick)]:
        p = subparsers.add_parser(name, help='Generate a launchd plist' if name == 'schedule'
                                  else 'Synchronize and catch up due work')
        p.add_argument('--leader', action='store_true')
        p.add_argument('--recipient', type=Path)
        p.set_defaults(handler=func)
    p = subparsers.add_parser('backup', help='Encrypt selected Git refs to a CMS recipient')
    p.add_argument('recipient', type=Path)
    p.set_defaults(handler=lambda h, a: _backup(h, a.recipient))
    p = subparsers.add_parser('verify-backup', help='Decrypt a CMS backup in isolation and run git bundle verify')
    p.add_argument('bundle', type=Path)
    p.add_argument('--key', required=True, type=Path, help='External private key (PEM) for CMS decryption')
    p.add_argument('--cert', type=Path, help='Optional external recipient certificate (PEM)')
    p.set_defaults(handler=lambda h, a: verify_backup(a.bundle, a.key, cert_path=a.cert, home=h), unlocked=True)
    for command in ('link-asset', 'check-asset'):
        p = subparsers.add_parser(command)
        p.add_argument('id')
        if command == 'link-asset':
            p.add_argument('file', type=Path)
            p.add_argument('--replace', action='store_true')
        p.set_defaults(handler=_asset, bind=command == 'link-asset')
