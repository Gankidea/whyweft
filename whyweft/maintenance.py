"""Owner-only maintenance. No handler in this module signs main."""
import hashlib
import math
import os
import plistlib
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import stat
from urllib.parse import quote
from zoneinfo import ZoneInfo

from . import doctor, library, search, store, vcs, weave
from .layout import display_title, ensure_private_dir, ensure_private_sub
from .common import artifact_digest, atomic, dump, fsync_dir, read, slug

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
    unavailable = library.unavailable(cards, day.isoformat())
    for cid, card in sorted(cards.items()):
        if card['category'] == '01' or card['status'] in ('revoked', 'archived', 'demoted', 'superseded'):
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
    suggestions = [row for row in _audit_cards(cards, day.isoformat())['findings']
                   if row['issue'] in ('duplicate_body', 'subject_conflict', 'opposing_rules', 'missing_evidence')]
    if suggestions:
        lines.extend(['', '## 卡片复核建议'])
        for row in suggestions:
            refs = '、'.join(f"`{cid}@{cards[cid]['revision']}`" for cid in row['ids'])
            lines.append(f"- {refs} · {row['suggestion']}")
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
    return {'report': report.name, 'new': new, 'urgent': len(urgent), 'routine': len(routine)}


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
    if getattr(args, 'notify', False):
        result['alert'] = alert(home, notify=True)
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
    if getattr(args, 'notify', False):
        opts.append('--notify')
    label = 'local.whyweft.' + store.digest(str(home.resolve()))[:12]
    path = home / 'Workspace' / (label + '.plist')
    dirs = sorted({str(Path(executable).parent) for name in ('git', 'openssl', 'ssh-keygen', 'gh')
                   if (executable := shutil.which(name))})
    config = {'Label': label, 'ProgramArguments': opts, 'RunAtLoad': True, 'StartInterval': 300,
              'WorkingDirectory': str(Path(__file__).resolve().parent.parent),
              'EnvironmentVariables': {'PYTHONNOUSERSITE': '1', 'PYTHONDONTWRITEBYTECODE': '1', 'PATH': ':'.join(dirs + ['/usr/bin', '/bin'])}}
    atomic(path, plistlib.dumps(config).decode())
    return {'plist': str(path), 'installed': False}


_AUDIT_MAX_FILE_BYTES = 4 * 1024 * 1024
_AUDIT_MAX_LIST = 50
_AUDIT_REMEDIATION_STEPS = (
    '1. 立即止损：使用 ww revoke-grant 吊销受影响工具授权，并轮换任何可能泄露的密钥或令牌。',
    '2. 离线清洗：在库外隔离目录克隆 Brain，由本人手工运行 git filter-repo 剥离涉密 blob、对应审核记录及 agent/* 分支引用（切勿由 Agent 执行）。',
    '3. 重签与清理缓存：用本人 WHYWEFT_OWNER_KEY 重签清洗后的主线并更新 Workspace/vcs/state.json，清除本机 Workspace/search.*、queue、receipts、记忆/ 阅读副本及涉密期间的 Backups/*.bundle.cms 加密备份。',
    '4. 远端与多端重置：强推或重建私有远端仓库，并在所有同步设备重新执行 ww join 验证新信任根。',
)


def _git_ro(home: Path, *args: str) -> tuple[int, bytes]:
    brain = home / 'Brain'
    if brain.is_symlink() or (brain / '.git').is_symlink() or not (brain / '.git').exists():
        return 128, b''
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    env.update(
        GIT_NO_REPLACE_OBJECTS='1',
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_CONFIG_NOSYSTEM='1',
        GIT_TERMINAL_PROMPT='0',
        GIT_OPTIONAL_LOCKS='0',
        LC_ALL='C',
    )
    try:
        proc = subprocess.run(
            ['git', '-C', str(brain), '-c', 'core.hooksPath=/dev/null', *args],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
            timeout=90,
        )
        return proc.returncode, proc.stdout
    except (subprocess.TimeoutExpired, OSError):
        return 128, b''


def _file_contains_target(path: Path, target: str, target_folded: str) -> bool:
    try:
        info = path.lstat()
    except OSError:
        return False
    if not stat.S_ISREG(info.st_mode) or info.st_size > _AUDIT_MAX_FILE_BYTES:
        return False
    try:
        text = path.read_bytes().decode('utf-8', errors='replace')
    except OSError:
        return False
    return target in text or target_folded in text.casefold()


def audit_purge(home: Path, target: str) -> dict:
    """Strictly read-only exposure audit across Brain, review logs, Git refs, and Workspace.

    Never modifies files, never rewrites Git history, never decrypts backups, and never
    emits private keys, card bodies, or matched content snippets.
    """
    home = Path(home)
    if home.is_symlink():
        raise ValueError('Unsafe local directory')
    if not isinstance(target, str):
        raise ValueError('Target must be a non-empty string')
    needle = target.strip()
    if not needle or len(needle.encode('utf-8')) > 240 or any(ch in needle for ch in ('\x00', '\n', '\r')):
        raise ValueError('Invalid audit target')
    needle_folded = needle.casefold()

    def _matches(text: str) -> bool:
        return needle in text or needle_folded in text.casefold()

    brain = home / 'Brain'
    reviews_prefix = store.REVIEWS + '/'
    brain_paths: list[str] = []
    review_logs: list[str] = []
    if brain.is_dir() and not brain.is_symlink():
        for walk_root, dirnames, filenames in os.walk(brain, topdown=True, followlinks=False):
            wp = Path(walk_root)
            dirnames[:] = sorted(
                d for d in dirnames
                if d != '.git' and not (wp / d).is_symlink()
            )
            for fname in sorted(filenames):
                fp = wp / fname
                if fp.is_symlink():
                    continue
                rel = fp.relative_to(brain).as_posix()
                if _matches(rel) or _file_contains_target(fp, needle, needle_folded):
                    if rel.startswith(reviews_prefix):
                        review_logs.append(rel)
                    else:
                        brain_paths.append(rel)

    # Git main history (strictly read-only with GIT_OPTIONAL_LOCKS=0).
    main_commits: list[str] = []
    rc_main, out_main = _git_ro(home, 'rev-list', 'refs/heads/main')
    if rc_main == 0:
        ordered_main = [line for line in out_main.decode('utf-8', 'replace').splitlines() if line]
        matched_set: set[str] = set()
        rc_s, out_s = _git_ro(home, 'log', '--format=%H', '-i', '-S' + needle, 'refs/heads/main')
        if rc_s == 0:
            matched_set.update(line for line in out_s.decode('utf-8', 'replace').splitlines() if line)
        rc_g, out_g = _git_ro(home, 'log', '--format=%H', '--fixed-strings', '-i', '--grep=' + needle, 'refs/heads/main')
        if rc_g == 0:
            matched_set.update(line for line in out_g.decode('utf-8', 'replace').splitlines() if line)
        rc_n, out_n = _git_ro(home, 'log', '--format=%x00%H', '--name-only', 'refs/heads/main')
        if rc_n == 0:
            for block in out_n.decode('utf-8', 'replace').split('\x00'):
                lines = [ln for ln in block.splitlines() if ln]
                if len(lines) >= 2 and any(_matches(p) for p in lines[1:]):
                    matched_set.add(lines[0])
        main_commits = [oid for oid in ordered_main if oid in matched_set]

    git_main = {
        'commit_count': len(main_commits),
        'oldest_commit': main_commits[-1] if main_commits else None,
        'newest_commit': main_commits[0] if main_commits else None,
        'commits': main_commits[:_AUDIT_MAX_LIST],
        'truncated': len(main_commits) > _AUDIT_MAX_LIST,
    }

    # Agent branches (refs/heads/agent* matching vcs.BRANCH).
    agent_branches: list[dict] = []
    rc_refs, out_refs = _git_ro(home, 'for-each-ref', '--format=%(refname:short)', 'refs/heads/')
    if rc_refs == 0:
        for branch in sorted(line for line in out_refs.decode('utf-8', 'replace').splitlines() if line):
            if not vcs.BRANCH.fullmatch(branch):
                continue
            matched_paths: set[str] = set()
            rc_bg, out_bg = _git_ro(home, 'grep', '-l', '-z', '-F', '-i', '-e', needle, branch, '--')
            if rc_bg == 0:
                prefix = branch + ':'
                for entry in out_bg.decode('utf-8', 'replace').split('\x00'):
                    if entry.startswith(prefix):
                        matched_paths.add(entry[len(prefix):])
            rc_bt, out_bt = _git_ro(home, 'ls-tree', '-r', '-z', '--name-only', branch)
            if rc_bt == 0:
                for entry in out_bt.decode('utf-8', 'replace').split('\x00'):
                    if entry and _matches(entry):
                        matched_paths.add(entry)
            rc_bl, out_bl = _git_ro(home, 'log', '--format=%H', '-i', '-S' + needle, branch)
            b_commits = [line for line in out_bl.decode('utf-8', 'replace').splitlines() if line] if rc_bl == 0 else []
            if matched_paths or b_commits:
                agent_branches.append({
                    'branch': branch,
                    'commit_count': len(b_commits),
                    'matched_paths': sorted(matched_paths),
                })

    # Workspace temporary artifacts (strictly read-only).
    def _scan_flat_dir(folder: Path) -> list[str]:
        hits: list[str] = []
        if not folder.is_dir() or folder.is_symlink():
            return hits
        for entry in sorted(folder.iterdir(), key=lambda p: p.name):
            if entry.is_symlink():
                continue
            if _matches(entry.name) or _file_contains_target(entry, needle, needle_folded):
                hits.append(entry.name)
        return hits

    ws_dir = home / 'Workspace'
    ws_safe = ws_dir.is_dir() and not ws_dir.is_symlink()
    queue_hits = _scan_flat_dir(ws_dir / 'queue') if ws_safe else []
    receipt_hits = _scan_flat_dir(ws_dir / 'receipts') if ws_safe else []

    # Read-only SQLite scan (never triggers schema rebuild or writes).
    db_path = ws_dir / 'search.sqlite'
    sqlite_matched_ids: list[str] = []
    usage_matches = 0
    db_exists = ws_safe and db_path.is_file() and not db_path.is_symlink()
    if db_exists:
        uri = 'file:' + quote(str(db_path.absolute()), safe='/:') + '?mode=ro'
        try:
            with closing(sqlite3.connect(uri, uri=True, timeout=5.0)) as conn:
                cols = {row[1] for row in conn.execute('PRAGMA table_info(cards)')}
                if {'id', 'data'} <= cols:
                    for cid, raw in conn.execute('SELECT id, data FROM cards ORDER BY id'):
                        if _matches(str(cid)) or (isinstance(raw, str) and _matches(raw)):
                            sqlite_matched_ids.append(str(cid))
        except sqlite3.DatabaseError:
            pass
    usage_path = Path(str(db_path) + '.usage')
    if ws_safe and usage_path.is_file() and not usage_path.is_symlink():
        uri = 'file:' + quote(str(usage_path.absolute()), safe='/:') + '?mode=ro'
        try:
            with closing(sqlite3.connect(uri, uri=True, timeout=5.0)) as conn:
                if conn.execute("SELECT 1 FROM sqlite_master WHERE name='uses'").fetchone():
                    usage_matches = int(
                        conn.execute('SELECT COUNT(*) FROM uses WHERE id=?', (needle,)).fetchone()[0]
                    )
        except sqlite3.DatabaseError:
            pass

    reading_hits: list[str] = []
    reading_root = home / '记忆'
    if reading_root.is_dir() and not reading_root.is_symlink():
        for walk_root, dirnames, filenames in os.walk(reading_root, topdown=True, followlinks=False):
            wp = Path(walk_root)
            dirnames[:] = sorted(d for d in dirnames if not (wp / d).is_symlink())
            for fname in sorted(filenames):
                fp = wp / fname
                if fp.is_symlink():
                    continue
                rel = fp.relative_to(reading_root).as_posix()
                if _matches(rel) or _file_contains_target(fp, needle, needle_folded):
                    reading_hits.append(rel)

    backup_files: list[str] = []
    backups_dir = home / 'Backups'
    if backups_dir.is_dir() and not backups_dir.is_symlink():
        for entry in sorted(backups_dir.iterdir(), key=lambda p: p.name):
            if not entry.is_symlink() and entry.is_file():
                backup_files.append(entry.name)

    any_match = bool(
        brain_paths
        or review_logs
        or git_main['commit_count']
        or agent_branches
        or queue_hits
        or receipt_hits
        or sqlite_matched_ids
        or usage_matches
        or reading_hits
    )
    return {
        'read_only': True,
        'target_digest': hashlib.sha256(needle.encode('utf-8')).hexdigest()[:16],
        'any_match': any_match,
        'brain_paths': brain_paths,
        'review_logs': review_logs,
        'git_main': git_main,
        'agent_branches': agent_branches,
        'workspace': {
            'queue': queue_hits,
            'receipts': receipt_hits,
            'search_sqlite': {
                'exists': db_exists,
                'matched_count': len(sqlite_matched_ids),
                'matched_ids': sqlite_matched_ids[:_AUDIT_MAX_LIST],
                'truncated': len(sqlite_matched_ids) > _AUDIT_MAX_LIST,
                'usage_matches': usage_matches,
            },
            'reading_copies': reading_hits,
            'backups': backup_files,
            'backups_note': (
                '加密备份未解密；若涉密发生在备份之前，请由本人离线核对并移除或轮换对应备份文件'
                if backup_files else None
            ),
        },
        'remediation_steps': list(_AUDIT_REMEDIATION_STEPS),
    }


def _read_index_alert_counts(home: Path, today_iso: str) -> tuple[int, int]:
    """Strictly read-only count of pending conflicts and cards due for review."""
    db = home / 'Workspace/search.sqlite'
    if db.is_file() and not db.is_symlink() and search.compatible(db):
        try:
            with closing(search._connect(db, read_only=True)) as conn:
                pending_conflicts = int(conn.execute(
                    'SELECT COUNT(*) FROM cards WHERE pending=1 AND conflict=1'
                ).fetchone()[0])
                cards_due_review = int(conn.execute(
                    "SELECT COUNT(*) FROM cards WHERE pending=0 AND status='active' AND category!='01' AND expires<=?",
                    (today_iso,),
                ).fetchone()[0])
            return pending_conflicts, cards_due_review
        except (OSError, sqlite3.Error, ValueError):
            pass
    try:
        cards, _, _, _, pending, _ = store.snapshot(home)
        pending_conflicts = sum(1 for c in pending.values() if c.get('conflict'))
        cards_due_review = sum(
            1 for c in cards.values()
            if c.get('category') != '01' and c.get('status') == 'active' and min(
                (x[:10] for x in (c.get('review_due'), c.get('valid_until')) if x),
                default='9999-12-31',
            ) <= today_iso
        )
        return pending_conflicts, cards_due_review
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        return 0, 0


_MAX_ALERT_STATE_BYTES = 65536


def _read_alert_state(state_path: Path) -> dict:
    """Safely read bounded alert cooldown state without following symlinks or crashing on corruption."""
    try:
        info = state_path.lstat()
    except FileNotFoundError:
        return {}
    except OSError as exc:
        raise ValueError('Unsafe alert state path') from exc
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
        raise ValueError('Unsafe alert state path')
    if info.st_size > _MAX_ALERT_STATE_BYTES:
        return {}
    try:
        data = read(state_path, {})
    except (OSError, ValueError, UnicodeDecodeError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


def _format_alert_message(counts: dict[str, int]) -> str:
    """Build a count-only notification string. Never include titles, bodies, paths, or grant IDs."""
    parts: list[str] = []
    if counts['pending_conflicts']:
        parts.append(f"{counts['pending_conflicts']} 项待审冲突")
    if counts['grants_expiring_24h']:
        parts.append(f"{counts['grants_expiring_24h']} 份授权 24h 内到期")
    if counts['milestones_overdue']:
        parts.append(f"{counts['milestones_overdue']} 项逾期未提里程碑")
    if counts['cards_due_review']:
        parts.append(f"{counts['cards_due_review']} 张卡片待复核")
    return 'Whyweft 提醒：' + '，'.join(parts) + '，请运行 ww doctor 核对'


_OSASCRIPT = Path('/usr/bin/osascript')


def _send_macos_notification(message: str) -> bool:
    """Send a local macOS notification via parameterized osascript argv (zero string interpolation)."""
    if sys.platform != 'darwin' or not _OSASCRIPT.is_file():
        return False
    script = 'on run argv\ndisplay notification (item 1 of argv) with title "Whyweft"\nend run'
    try:
        proc = subprocess.run(
            [str(_OSASCRIPT), '-e', script, message],
            capture_output=True, text=True, timeout=5, check=False,
        )
        return proc.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def alert(home: Path, *, notify: bool = False, cooldown_hours: float = 4.0,
          now_ts: float | None = None, notifier=None) -> dict:
    """Read-only count-only local alert detector with cooldown deduplication."""
    home = Path(home).expanduser().absolute()
    if home.is_symlink() or (home / 'Workspace').is_symlink():
        raise ValueError('Unexpected local link')
    if isinstance(cooldown_hours, bool) or not isinstance(cooldown_hours, (int, float)) or not math.isfinite(cooldown_hours) or cooldown_hours < 0:
        raise ValueError('Invalid cooldown_hours')
    now_val = time.time() if now_ts is None else float(now_ts)
    today_iso = datetime.fromtimestamp(now_val, timezone.utc).date().isoformat()

    agents_rep = doctor.agents_report(home, now_ts=now_val)
    grants_expiring = int(agents_rep['grants']['details'].get('expiring_24h', 0))
    raw_overdue = agents_rep['summary'].get('overdue')
    milestones_overdue = int(raw_overdue) if isinstance(raw_overdue, int) else 0
    pending_conflicts, cards_due_review = _read_index_alert_counts(home, today_iso)

    counts = {
        'grants_expiring_24h': grants_expiring,
        'milestones_overdue': milestones_overdue,
        'pending_conflicts': pending_conflicts,
        'cards_due_review': cards_due_review,
    }
    state_path = home / 'Workspace/alert-state.json'
    prev = _read_alert_state(state_path)

    if sum(counts.values()) == 0:
        if state_path.exists() and (prev.get('fingerprint') is not None or prev.get('alerted_at') is not None):
            atomic(state_path, dump({'fingerprint': None, 'alerted_at': None, 'counts': counts}))
        return {'alert': False, 'notified': False, 'suppressed': False, 'counts': counts}

    fingerprint = artifact_digest('alert', counts)
    prev_fp = prev.get('fingerprint')
    prev_at = prev.get('alerted_at')
    cooldown_sec = float(cooldown_hours) * 3600.0
    in_cooldown = (
        prev_fp == fingerprint
        and isinstance(prev_at, (int, float))
        and not isinstance(prev_at, bool)
        and math.isfinite(float(prev_at))
        and 0.0 <= (now_val - float(prev_at)) < cooldown_sec
    )
    if in_cooldown:
        return {'alert': False, 'notified': False, 'suppressed': True, 'counts': counts}

    ensure_private_sub(home, 'Workspace')
    atomic(state_path, dump({'fingerprint': fingerprint, 'alerted_at': int(now_val), 'counts': counts}))
    message = _format_alert_message(counts)
    notified = False
    if notify:
        notified = bool(notifier(message)) if notifier is not None else _send_macos_notification(message)
    return {
        'alert': True,
        'notified': notified,
        'suppressed': False,
        'counts': counts,
        'message': message,
    }


def card_audit(home):
    """Report structural and same-scope review candidates without exposing card text."""
    from . import api
    cards = store.reviewed_records(home, api.check_read_access(home))[0]
    return _audit_cards(cards, store.now())


def _audit_cards(cards, today):
    from . import normalize
    bodies, subjects, rules = {}, {}, {}
    findings = []
    scanned = 0

    def flag(ids, issue, suggestion):
        findings.append(dict(ids=ids, issue=issue, suggestion=suggestion))

    for cid, card in sorted(cards.items()):
        if card['category'] == '01' or card['status'] != 'active':
            continue
        scanned += 1
        warnings = normalize.format_warnings(card)
        for issue in warnings:
            flag([cid], issue, '按卡片规范核对主题、标题和三段正文，缺少事实时先核实依据')
        if 'missing_sections' in warnings and '依据' in normalize.missing_sections(card['body']):
            flag([cid], 'missing_evidence', '缺少依据段或内容未填，请核实原始资料后补充')
        if card.get('valid_until') and card['valid_until'] <= today:
            flag([cid], 'expired', '核实有效期，已不适用时预览降级影响')
        elif card.get('review_due') and card['review_due'] <= today:
            flag([cid], 'review_due', '核对新证据和适用边界后再修订')
        scope, body = card['scope'], card['body'].strip()
        if body:
            bodies.setdefault((scope, body), []).append(cid)
        subject = search._norm(card.get('subject', '').strip())
        if subject:
            subjects.setdefault((scope, subject), []).append(cid)
        # Compare the same literal claim except for one opposite policy verb.
        conclusion = normalize.extract_sections(body).get('结论', '').rstrip('。.')
        verb = re.search('允许|禁止|启用|禁用|必须|不得', conclusion)
        if verb:
            pair = {'禁止': '允许', '禁用': '启用', '不得': '必须'}.get(verb[0], verb[0])
            key = (scope, conclusion[:verb.start()], pair, conclusion[verb.end():])
            rules.setdefault(key, {})[cid] = verb[0]
    for ids in bodies.values():
        if len(ids) > 1:
            flag(ids, 'duplicate_body', '比对来源和依赖，确认重复后再选择保留版本')
    for ids in subjects.values():
        if len(ids) > 1 and len({cards[i]['body'].strip() for i in ids}) > 1:
            flag(ids, 'subject_conflict', '同主题正文不同，核对依据、适用条件与替代关系')
    for group in rules.values():
        if len(set(group.values())) > 1:
            flag(list(group), 'opposing_rules', '结论用词相反，请比对生效时间、适用边界与例外条件')
    return dict(scanned=scanned, findings=findings)


def commands(subparsers):
    p = subparsers.add_parser('card-audit', help='Read-only checks for incomplete, due or overlapping active cards')
    p.set_defaults(handler=lambda h, a: card_audit(h), unlocked=True)
    p = subparsers.add_parser('library', help='List active originals and inspect old reading copies without writing')
    p.add_argument('--retire', metavar='REVIEWED_DIGEST', help='Remove only reviewed, unchanged managed copies')
    p.set_defaults(handler=lambda h, a: library.inspect(h, a.retire), unlocked=True)
    p = subparsers.add_parser('daily', help='Reconcile locally without approving proposals')
    p.set_defaults(handler=lambda h, a: _daily(h, datetime.now(SHANGHAI).date()))
    p = subparsers.add_parser(
        'alert',
        help='Read-only count-only local alert check with cooldown deduplication and optional macOS notification',
    )
    p.add_argument('--notify', action='store_true', help='Send a local macOS count-only notification when alert triggers')
    p.add_argument('--cooldown-hours', type=float, default=4.0, help='Suppress duplicate alerts within N hours (default 4)')
    p.set_defaults(handler=lambda h, a: alert(h, notify=a.notify, cooldown_hours=a.cooldown_hours), unlocked=True)
    p = subparsers.add_parser(
        'audit-purge',
        help='Strictly read-only exposure audit for a card ID or sensitive keyword (never rewrites history)',
    )
    p.add_argument('target', help='Card ID, proposal ID, or keyword to locate across Brain, Git, and Workspace')
    p.set_defaults(handler=lambda h, a: audit_purge(h, a.target), unlocked=True)
    for name, func in [('schedule', _schedule), ('tick', _tick)]:
        p = subparsers.add_parser(name, help='Generate a launchd plist' if name == 'schedule'
                                  else 'Synchronize and catch up due work')
        p.add_argument('--leader', action='store_true')
        p.add_argument('--recipient', type=Path)
        p.add_argument('--notify', action='store_true',
                       help='Run count-only alert check with notification after sync')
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
