"""Strictly read-only owner diagnostics (`ww doctor`). Never modifies vault or hosts."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import platform
import re
import shutil
import socket
import sqlite3
import stat
import subprocess
import sys
import time
from urllib.parse import quote

from . import __version__, activity, hosts, layout, search, vcs
from .common import artifact_digest

_STATUS_RANK = {'ok': 0, 'warn': 1, 'error': 2}
_MAX_DIAG_JSON_BYTES = 1_048_576


def _read_json_bounded(path: Path, max_bytes: int = _MAX_DIAG_JSON_BYTES) -> tuple[object, bool]:
    """Read a regular UTF-8 JSON file up to max_bytes without following symlinks."""
    try:
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode) or info.st_size > max_bytes:
            return None, False
        return json.loads(path.read_text(encoding='utf-8')), True
    except (OSError, json.JSONDecodeError, UnicodeDecodeError, RecursionError):
        return None, False
_SYNC_WINDOW = timedelta(hours=24)
_SYNC_WARN_THRESHOLD = timedelta(hours=4)
_OPENSSL_VER = re.compile(r'OpenSSL\s+(\d+)\.(\d+)')
_GIT_VER = re.compile(r'git version\s+([^\s]+)')


def _worst(*statuses: str) -> str:
    return max(statuses, key=lambda s: _STATUS_RANK.get(s, 0), default='ok')


def _item(name: str, status: str, summary: str, details: dict, suggestions: list[str] | None = None) -> dict:
    return {
        'name': name,
        'status': status,
        'summary': summary,
        'details': details,
        'suggestions': list(suggestions or []),
    }


def _clean_env() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    env.update(
        GIT_CONFIG_NOSYSTEM='1',
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_NO_REPLACE_OBJECTS='1',
        GIT_TERMINAL_PROMPT='0',
        LC_ALL='C',
    )
    return env


def _run_cmd(args: list[str], *, timeout: int = 10) -> tuple[int | None, str, str]:
    try:
        proc = subprocess.run(
            args,
            capture_output=True,
            text=True,
            env=_clean_env(),
            timeout=timeout,
        )
        return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
    except (OSError, subprocess.SubprocessError) as exc:
        return None, '', type(exc).__name__


def _check_toolchain() -> dict:
    suggestions: list[str] = []
    status = 'ok'

    py_ok = sys.version_info >= (3, 11)
    py_ver = platform.python_version()
    if not py_ok:
        status = _worst(status, 'error')
        suggestions.append('升级 Python 至 3.11 或更高版本')

    sqlite_ver = sqlite3.sqlite_version
    fts5_trigram = False
    try:
        with closing(sqlite3.connect(':memory:')) as conn:
            conn.execute("CREATE VIRTUAL TABLE t USING fts5(x, tokenize='trigram case_sensitive 1', content='')")
            fts5_trigram = True
    except sqlite3.Error:
        fts5_trigram = False
    if not fts5_trigram:
        status = _worst(status, 'error')
        suggestions.append('安装支持 FTS5 trigram 分词器的 SQLite 运行时')

    git_ver = None
    git_ok = False
    if shutil.which('git'):
        rc, out, _ = _run_cmd(['git', '--version'])
        if rc == 0 and out:
            git_ok = True
            match = _GIT_VER.search(out)
            git_ver = match.group(1) if match else out
    if not git_ok:
        status = _worst(status, 'error')
        suggestions.append('安装 Git 并确保其在 PATH 中可用')

    ssh_keygen_ok = shutil.which('ssh-keygen') is not None
    openssh_ver = None
    if ssh_keygen_ok and shutil.which('ssh'):
        _, out, err = _run_cmd(['ssh', '-V'])
        raw = (err or out).splitlines()[0].strip() if (err or out) else ''
        openssh_ver = raw.split(',')[0].strip() if raw else None
    if not ssh_keygen_ok:
        status = _worst(status, 'error')
        suggestions.append('安装支持 ssh-keygen -Y 签名的 OpenSSH')

    openssl_ver = None
    openssl3_ok = False
    if shutil.which('openssl'):
        rc, out, err = _run_cmd(['openssl', 'version'])
        raw = (out or err).splitlines()[0].strip() if (out or err) else ''
        if rc == 0 and raw:
            openssl_ver = raw
            match = _OPENSSL_VER.match(raw)
            openssl3_ok = bool(match and int(match.group(1)) >= 3)
    if not openssl3_ok:
        status = _worst(status, 'warn')
        suggestions.append('安装 OpenSSL 3+（支持 CMS AES-256-GCM）以使用加密备份与验真')

    details = {
        'python': {'version': py_ver, 'ok': py_ok},
        'sqlite': {'version': sqlite_ver, 'fts5_trigram': fts5_trigram},
        'git': {'available': git_ok, 'version': git_ver},
        'openssh': {'ssh_keygen': ssh_keygen_ok, 'version': openssh_ver},
        'openssl': {'version': openssl_ver, 'openssl3_plus': openssl3_ok},
    }
    summary = '工具链完整可用' if status == 'ok' else (
        '核心工具链可用，但 OpenSSL 3+ 不可用' if status == 'warn' else '核心运行工具链存在缺失或不兼容项'
    )
    return _item('toolchain', status, summary, details, suggestions)


def _inspect_dir_entry(path: Path, *, required: bool, strict_perms: bool) -> tuple[str, dict, str | None]:
    """Inspect directory metadata via lstat only. Never lists or reads directory contents."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        if required:
            return 'error', {'exists': False, 'symlink': False}, 'missing'
        return 'ok', {'exists': False, 'symlink': False}, None
    except OSError:
        return 'error', {'exists': False, 'symlink': False, 'unreadable': True}, 'unreadable'

    if stat.S_ISLNK(info.st_mode):
        return 'error', {'exists': True, 'symlink': True}, 'symlink'
    if not stat.S_ISDIR(info.st_mode):
        return 'error', {'exists': True, 'symlink': False, 'is_dir': False}, 'not_directory'

    mode = stat.S_IMODE(info.st_mode)
    owner_ok = info.st_uid == os.getuid()
    perms_ok = (mode & 0o077) == 0
    meta = {
        'exists': True,
        'symlink': False,
        'is_dir': True,
        'mode': oct(mode),
        'owner_ok': owner_ok,
        'permissions_ok': perms_ok,
    }
    if not owner_ok:
        return 'error', meta, 'wrong_owner'
    if not perms_ok:
        return ('error' if strict_perms else 'warn'), meta, 'wide_permissions'
    return 'ok', meta, None


def _check_directories(home: Path) -> dict:
    """Check vault directory permissions and symlink safety without reading Private/."""
    status = 'ok'
    suggestions: list[str] = []
    entries: dict[str, dict] = {}
    problems: list[tuple[str, str]] = []

    targets = [
        ('vault', home, True, True),
        ('Brain', home / 'Brain', True, True),
        ('Workspace', home / 'Workspace', True, True),
        ('00_收件箱', home / '00_收件箱', False, True),
        ('Backups', home / 'Backups', False, True),
        ('Private', home / 'Private', False, True),
        ('Workspace/queue', home / 'Workspace' / 'queue', False, True),
        ('Workspace/receipts', home / 'Workspace' / 'receipts', False, True),
        ('Workspace/First-Weave', home / 'Workspace' / 'First-Weave', False, True),
        ('Workspace/身份建议', home / 'Workspace' / '身份建议', False, True),
        ('Workspace/links', home / 'Workspace' / 'links', False, True),
    ]
    for label, path, required, strict_perms in targets:
        st, meta, issue = _inspect_dir_entry(path, required=required, strict_perms=strict_perms)
        entries[label] = meta
        status = _worst(status, st)
        if issue:
            problems.append((label, issue))

    git_path = home / 'Brain' / '.git'
    try:
        ginfo = git_path.lstat()
        if stat.S_ISLNK(ginfo.st_mode):
            entries['Brain/.git'] = {'exists': True, 'symlink': True}
            status = _worst(status, 'error')
            problems.append(('Brain/.git', 'symlink'))
        else:
            entries['Brain/.git'] = {'exists': True, 'symlink': False, 'is_dir': stat.S_ISDIR(ginfo.st_mode)}
            if not stat.S_ISDIR(ginfo.st_mode):
                status = _worst(status, 'error')
                problems.append(('Brain/.git', 'not_directory'))
    except FileNotFoundError:
        entries['Brain/.git'] = {'exists': False, 'symlink': False}
        status = _worst(status, 'error')
        problems.append(('Brain/.git', 'missing'))
    except OSError:
        entries['Brain/.git'] = {'exists': False, 'symlink': False, 'unreadable': True}
        status = _worst(status, 'error')
        problems.append(('Brain/.git', 'unreadable'))

    if any(issue == 'symlink' for _, issue in problems):
        suggestions.append('移除库目录中的符号链接，Whyweft 要求所有核心目录均为本地真实目录')
    if any(issue == 'wide_permissions' for _, issue in problems):
        suggestions.append('收紧库目录权限至仅本人可读写（chmod 700）')
    if any(issue == 'wrong_owner' for _, issue in problems):
        suggestions.append('确认库目录归属当前系统用户所有')
    if any(issue == 'missing' for _, issue in problems):
        suggestions.append('确认 --home 指向已通过 ww init 初始化的库目录')

    summary = '目录结构与权限正常' if status == 'ok' else (
        '目录存在权限告警' if status == 'warn' else '目录缺失、权限过宽或存在符号链接'
    )
    return _item('directories', status, summary, {'entries': entries}, suggestions)


def _find_git_locks(git_dir: Path) -> list[str]:
    locks: list[str] = []
    if not git_dir.is_dir() or git_dir.is_symlink():
        return locks
    try:
        for root, dirs, files in os.walk(git_dir, followlinks=False):
            root_path = Path(root)
            dirs[:] = [d for d in dirs if not (root_path / d).is_symlink()]
            for fname in files:
                if fname.endswith('.lock'):
                    rel = (root_path / fname).relative_to(git_dir).as_posix()
                    locks.append(rel)
    except OSError:
        pass
    return sorted(locks)


def _check_git(home: Path) -> tuple[dict, dict | None]:
    suggestions: list[str] = []
    status = 'ok'
    brain = home / 'Brain'
    git_dir = brain / '.git'
    vcs_dir = home / 'Workspace' / 'vcs'
    state_path = vcs_dir / 'state.json'

    lock_files = _find_git_locks(git_dir)
    if lock_files:
        status = _worst(status, 'error')
        suggestions.append('确认无正在运行的 Git 进程后清理残留 .git/*.lock 锁文件')

    state = None
    state_ok = False
    if vcs_dir.is_symlink() or state_path.is_symlink():
        status = _worst(status, 'error')
        suggestions.append('Workspace/vcs 与 state.json 不允许为符号链接')
    elif state_path.exists():
        loaded, ok = _read_json_bounded(state_path)
        if ok and isinstance(loaded, dict) and isinstance(loaded.get('main'), str) and isinstance(loaded.get('device'), str):
            state = loaded
            state_ok = True
    if not state_ok:
        status = _worst(status, 'error')
        suggestions.append('检查 Workspace/vcs/state.json 是否存在且未损坏')

    verify_ok = False
    verify_issue = None
    fsck_ok = False
    device_trusted = None
    device_revoked = None
    trust_epoch = None

    if state_ok and git_dir.is_dir() and not brain.is_symlink() and not git_dir.is_symlink():
        try:
            vcs.verify(home, state=state)
            verify_ok = True
        except ValueError as exc:
            verify_issue = str(exc)
            status = _worst(status, 'error')
            suggestions.append('检查 Brain 工作区未提交变更或主线偏移，恢复至可信提交后再同步')
        except OSError:
            verify_issue = 'git_unavailable'
            status = _worst(status, 'error')

        rc, _, _ = _run_cmd(
            ['git', '-C', str(brain), '-c', 'core.hooksPath=/dev/null',
             'fsck', '--connectivity-only', '--no-dangling'],
            timeout=30,
        )
        fsck_ok = rc == 0
        if not fsck_ok:
            status = _worst(status, 'error')
            suggestions.append('Git 对象库完整性校验未通过，请用离线备份核对并恢复')

        try:
            trust = vcs._trust(home, state=state)
            trust_epoch = trust.get('epoch')
            dev = trust.get('devices', {}).get(state['device'])
            device_trusted = bool(dev)
            device_revoked = bool(dev and 'cut' in dev)
            if not device_trusted or device_revoked:
                status = _worst(status, 'error')
                suggestions.append('当前设备未被授权或已被撤销，请核对设备授权列表')
        except (ValueError, KeyError, TypeError, json.JSONDecodeError):
            status = _worst(status, 'error')
            suggestions.append('无法读取当前主线的设备授权策略')
    else:
        status = _worst(status, 'error')

    queue_dir = home / 'Workspace' / 'queue'
    unflushed = 0
    if queue_dir.is_dir() and not queue_dir.is_symlink():
        try:
            unflushed = sum(1 for entry in os.scandir(queue_dir) if entry.name.endswith('.json'))
        except OSError:
            unflushed = 0

    details = {
        'state_valid': state_ok,
        'main': state.get('main') if state else None,
        'remote_configured': bool(state.get('url')) if state else False,
        'lock_files': lock_files,
        'working_tree_clean': verify_ok,
        'verify_issue': verify_issue,
        'fsck_ok': fsck_ok,
        'trust_epoch': trust_epoch,
        'device_trusted': device_trusted,
        'device_revoked': device_revoked,
        'unflushed_queue': unflushed,
    }
    summary = 'Git 主线与对象完整性正常' if status == 'ok' else 'Git 仓库存在锁文件、主线异常或完整性问题'
    return _item('git', status, summary, details, suggestions), state


def _check_sync(home: Path, state: dict | None, *, now_utc: datetime | None = None) -> dict:
    suggestions: list[str] = []
    now_dt = now_utc or datetime.now(timezone.utc)
    if state is None:
        return _item(
            'sync',
            'error',
            '缺少可信状态，无法评估同步窗口',
            {'mode': 'unknown', 'remote_configured': False, 'window_hours': 24},
            ['先修复 Workspace/vcs/state.json 后再复查同步状态'],
        )

    remote_configured = bool(state.get('url'))
    sync_file = home / 'Workspace' / 'last-sync.json'
    last: dict = {}
    last_invalid = False
    if sync_file.is_symlink():
        return _item(
            'sync',
            'error',
            'last-sync.json 为符号链接',
            {'mode': 'remote' if remote_configured else 'local', 'remote_configured': remote_configured, 'symlink': True},
            ['移除异常的 last-sync.json 符号链接并重新同步'],
        )
    if sync_file.exists():
        loaded, ok = _read_json_bounded(sync_file)
        if ok and isinstance(loaded, dict):
            last = loaded
        else:
            last_invalid = True

    at = last.get('at') if isinstance(last.get('at'), str) else None
    if not remote_configured:
        status = 'warn' if last_invalid else 'ok'
        if last_invalid:
            suggestions.append('Workspace/last-sync.json 格式异常，配置远端后同步将自动重写')
        return _item(
            'sync',
            status,
            '本地模式（未配置远端，不受 24 小时同步窗口限制）',
            {
                'mode': 'local',
                'remote_configured': False,
                'last_sync': at,
                'window_hours': 24,
                'remaining_seconds': None,
                'expired': False,
                'approaching_expiry': False,
            },
            suggestions,
        )

    parsed_at = None
    if at:
        try:
            parsed_at = datetime.fromisoformat(at)
            if parsed_at.tzinfo is None:
                parsed_at = parsed_at.replace(tzinfo=timezone.utc)
        except ValueError:
            parsed_at = None

    if parsed_at is None:
        return _item(
            'sync',
            'error',
            '已配置远端但缺少有效同步时间戳，已超过 24 小时授权窗口',
            {
                'mode': 'remote',
                'remote_configured': True,
                'last_sync': at,
                'window_hours': 24,
                'remaining_seconds': 0,
                'expired': True,
                'approaching_expiry': False,
                'synced_main_matches': False,
            },
            ['立即运行 ww sync 刷新远端同步与 24 小时授权窗口'],
        )

    elapsed = now_dt - parsed_at
    remaining = _SYNC_WINDOW - elapsed
    remaining_seconds = max(0, int(remaining.total_seconds()))
    expired = remaining <= timedelta(0)
    approaching = (not expired) and remaining <= _SYNC_WARN_THRESHOLD
    synced_main_matches = last.get('main') == state.get('main')

    status = 'ok'
    if expired:
        status = 'error'
        suggestions.append('远端同步已超过 24 小时窗口，请立即运行 ww sync')
    elif approaching:
        status = 'warn'
        suggestions.append(f'远端同步窗口剩余不足 {max(1, remaining_seconds // 3600 + 1)} 小时，建议尽快运行 ww sync')
    if not synced_main_matches and not expired:
        status = _worst(status, 'warn')
        suggestions.append('本地主线与上次同步提交不一致，建议运行 ww sync 推送最新变更')

    details = {
        'mode': 'remote',
        'remote_configured': True,
        'last_sync': at,
        'window_hours': 24,
        'remaining_seconds': remaining_seconds,
        'expired': expired,
        'approaching_expiry': approaching,
        'synced_main_matches': synced_main_matches,
    }
    if expired:
        summary = '远端同步已超时（超过 24 小时窗口）'
    elif approaching:
        summary = f'远端同步临近过期（剩余约 {remaining_seconds // 60} 分钟）'
    elif not synced_main_matches:
        summary = '同步窗口有效，但本地主线有未同步提交'
    else:
        summary = f'远端同步正常（距 24 小时窗口到期剩余约 {remaining_seconds // 3600} 小时）'
    return _item('sync', status, summary, details, suggestions)


def _read_sqlite_user_version_ro(db: Path) -> tuple[int | None, str | None]:
    uri = 'file:' + quote(str(db), safe='/:') + '?mode=ro'
    try:
        with closing(sqlite3.connect(uri, uri=True, timeout=5.0)) as conn:
            row = conn.execute('PRAGMA user_version').fetchone()
            return (int(row[0]) if row else None), None
    except sqlite3.DatabaseError as exc:
        return None, type(exc).__name__


def _check_index(home: Path) -> dict:
    db = home / 'Workspace' / 'search.sqlite'
    marker = home / 'Workspace' / 'search.json'
    suggestions: list[str] = []

    if db.is_symlink():
        return _item(
            'index',
            'error',
            '检索索引路径为符号链接',
            {'exists': True, 'symlink': True, 'expected_schema': search.SCHEMA_VERSION},
            ['移除异常的 search.sqlite 符号链接后运行 ww reindex'],
        )
    if not db.exists():
        return _item(
            'index',
            'warn',
            '检索索引尚未构建',
            {
                'exists': False,
                'symlink': False,
                'expected_schema': search.SCHEMA_VERSION,
                'schema_version': None,
                'schema_match': False,
                'integrity_ok': None,
            },
            ['运行 ww reindex（或执行一次查询）构建检索索引'],
        )
    if not db.is_file():
        return _item(
            'index',
            'error',
            'search.sqlite 不是普通文件',
            {'exists': True, 'is_file': False, 'expected_schema': search.SCHEMA_VERSION},
            ['移除异常路径后运行 ww reindex'],
        )

    schema_ver, read_err = _read_sqlite_user_version_ro(db)
    schema_match = schema_ver == search.SCHEMA_VERSION
    ok_integrity = search.integrity_ok(db)

    marker_symlink = marker.is_symlink()
    marker_present = marker.exists() and not marker_symlink
    marker_valid = False
    if marker_present:
        loaded, ok = _read_json_bounded(marker)
        marker_valid = ok and isinstance(loaded, dict) and isinstance(loaded.get('stamp'), str)

    status = 'ok'
    if read_err or not schema_match or not ok_integrity or marker_symlink:
        status = 'error'
        suggestions.append('运行 ww reindex 原子重建 SQLite 检索索引')
    elif not marker_valid:
        status = 'warn'
        suggestions.append('索引元数据缺失或已损坏，建议运行 ww reindex 刷新缓存')

    details = {
        'exists': True,
        'symlink': False,
        'expected_schema': search.SCHEMA_VERSION,
        'schema_version': schema_ver,
        'schema_match': schema_match,
        'integrity_ok': ok_integrity,
        'marker_present': marker_present,
        'marker_valid': marker_valid,
    }
    if status == 'ok':
        summary = f'SQLite 检索索引正常（schema v{schema_ver}，quick_check 通过）'
    elif status == 'warn':
        summary = 'SQLite 索引可用，但元数据缓存缺失或异常'
    else:
        summary = 'SQLite 索引损坏或 schema 版本不匹配'
    return _item('index', status, summary, details, suggestions)


def _check_grants(home: Path, *, now_ts: float | None = None, agents=None) -> dict:
    """Count active/expired grants without exposing credentials, hashes, or paths."""
    grants_dir = home / 'Workspace' / 'grants'
    now_val = time.time() if now_ts is None else now_ts
    suggestions: list[str] = []

    if grants_dir.is_symlink():
        return _item(
            'grants',
            'error',
            '授权目录为符号链接',
            {
                'symlink': True, 'total': 0, 'active': 0, 'expired': 0, 'invalid': 0,
                'write_enabled_active': 0, 'expiring_24h': 0, 'explicit_project_active': 0,
            },
            ['移除异常的 Workspace/grants 符号链接并核查本地授权'],
        )
    if not grants_dir.exists():
        return _item(
            'grants',
            'ok',
            '尚无本机工具授权记录',
            {
                'exists': False, 'total': 0, 'active': 0, 'expired': 0, 'invalid': 0,
                'write_enabled_active': 0, 'expiring_24h': 0, 'explicit_project_active': 0,
            },
        )
    if not grants_dir.is_dir():
        return _item(
            'grants',
            'error',
            'Workspace/grants 不是目录',
            {
                'exists': True, 'is_dir': False, 'total': 0, 'active': 0, 'expired': 0, 'invalid': 0,
                'write_enabled_active': 0, 'expiring_24h': 0, 'explicit_project_active': 0,
            },
            ['修复 Workspace/grants 目录'],
        )

    status = 'ok'
    info = grants_dir.lstat()
    perms_ok = info.st_uid == os.getuid() and (info.st_mode & 0o077) == 0
    if not perms_ok:
        status = _worst(status, 'error')
        suggestions.append('收紧 Workspace/grants 目录权限至 700')

    total = active = expired = invalid = write_active = expiring = explicit_active = 0
    try:
        entries = sorted(os.scandir(grants_dir), key=lambda e: e.name)
    except OSError:
        return _item(
            'grants',
            'error',
            '无法读取授权目录',
            {'exists': True, 'unreadable': True},
            ['检查 Workspace/grants 目录权限'],
        )

    for entry in entries:
        if not entry.name.endswith('.json'):
            continue
        total += 1
        path = Path(entry.path)
        if path.is_symlink():
            invalid += 1
            continue
        rule, ok = _read_json_bounded(path)
        if not ok or not isinstance(rule, dict):
            invalid += 1
            continue
        exp = rule.get('expires')
        if type(exp) not in (int, float) or not 0 <= exp < 2**63:
            invalid += 1
            continue
        row = agents.get(rule['tool']) if agents and isinstance(rule.get('tool'), str) else None
        if exp > now_val:
            active += 1
            expiring += exp <= now_val + 86400
            if rule.get('write') is True:
                write_active += 1
            if rule.get('allow_explicit_project') is True:
                explicit_active += 1
            if row is not None:
                row['active'] = row.get('active', 0) + 1
                row['writable'] = row.get('writable', 0) + int(rule.get('write') is True)
                row['expiring_24h'] = row.get('expiring_24h', 0) + int(exp <= now_val + 86400)
                row['explicit_project'] = row.get('explicit_project', 0) + int(
                    rule.get('allow_explicit_project') is True
                )
        else:
            expired += 1
            if row is not None:
                row['expired'] = row.get('expired', 0) + 1

    if invalid:
        status = _worst(status, 'error')
        suggestions.append('检查并清理损坏或异常的授权记录文件')
    if expired:
        status = _worst(status, 'warn')
        suggestions.append('清理已过期的本地授权（ww revoke-grant <id>）')
    if expiring:
        suggestions.append(f'有 {expiring} 份授权将在 24 小时内到期，请本人核对使用计划')

    details = {
        'exists': True,
        'permissions_ok': perms_ok,
        'total': total,
        'active': active,
        'expired': expired,
        'invalid': invalid,
        'write_enabled_active': write_active,
        'expiring_24h': expiring,
        'explicit_project_active': explicit_active,
    }
    if expiring:
        summary = f'授权统计：活跃 {active}（其中 {expiring} 份 24h 内到期），已过期 {expired}，异常 {invalid}'
    else:
        summary = f'授权统计：活跃 {active}，已过期 {expired}，异常 {invalid}'
    return _item('grants', status, summary, details, suggestions)


def _check_projects(home: Path) -> dict:
    """Count existing vs missing registered project directories without leaking paths."""
    proj_file = home / 'Workspace' / 'projects.json'
    suggestions: list[str] = []

    if proj_file.is_symlink():
        return _item(
            'projects',
            'error',
            'projects.json 为符号链接',
            {'symlink': True, 'total': 0, 'existing': 0, 'missing': 0},
            ['移除异常的 projects.json 符号链接并重新登记项目'],
        )
    if not proj_file.exists():
        return _item(
            'projects',
            'ok',
            '尚未登记项目目录',
            {'exists': False, 'total': 0, 'existing': 0, 'missing': 0},
        )
    data, ok = _read_json_bounded(proj_file)
    if not ok:
        return _item(
            'projects',
            'error',
            'projects.json 格式损坏',
            {'exists': True, 'valid': False, 'total': 0, 'existing': 0, 'missing': 0},
            ['修复或重建 Workspace/projects.json 后重新运行 ww project add'],
        )
    if not isinstance(data, dict) or any(not isinstance(k, str) or not isinstance(v, str) for k, v in data.items()):
        return _item(
            'projects',
            'error',
            'projects.json 内容结构异常',
            {'exists': True, 'valid': False, 'total': 0, 'existing': 0, 'missing': 0},
            ['检查 Workspace/projects.json 内容格式'],
        )

    existing = missing = 0
    for directory in data:
        try:
            if Path(directory).is_dir():
                existing += 1
            else:
                missing += 1
        except OSError:
            missing += 1

    status = 'warn' if missing else 'ok'
    if missing:
        suggestions.append('存在已缺失的登记项目目录，建议用 ww project list 核对并移除失效项')

    details = {
        'exists': True,
        'valid': True,
        'total': len(data),
        'existing': existing,
        'missing': missing,
    }
    summary = f'已登记项目目录：总计 {len(data)}，存在 {existing}，缺失 {missing}'
    return _item('projects', status, summary, details, suggestions)


def _check_broker(home: Path, socket_path: Path | None = None) -> dict:
    """Lightweight, non-blocking Unix socket liveness and permission probe."""
    explicit = socket_path is not None
    target = socket_path.expanduser().absolute() if socket_path else (home / 'Workspace' / 'broker.sock').absolute()
    suggestions: list[str] = []

    try:
        info = target.lstat()
    except FileNotFoundError:
        status = 'warn' if explicit else 'ok'
        if explicit:
            suggestions.append('指定的 broker socket 不存在，请启动本地代理（ww serve --socket <path>）')
        return _item(
            'broker',
            status,
            '指定的 broker socket 不存在' if explicit else '默认 broker socket 未运行（或使用了自定义 --socket）',
            {'explicit': explicit, 'exists': False, 'state': 'absent', 'alive': False, 'permissions_ok': None},
            suggestions,
        )
    except OSError:
        return _item(
            'broker',
            'warn',
            '无法访问 broker socket 路径',
            {'explicit': explicit, 'exists': False, 'state': 'probe_error', 'alive': False, 'permissions_ok': False},
            ['检查 broker socket 所在目录权限'],
        )

    if stat.S_ISLNK(info.st_mode):
        return _item(
            'broker',
            'error',
            'broker socket 路径为符号链接',
            {'explicit': explicit, 'exists': True, 'state': 'symlink', 'alive': False, 'permissions_ok': False},
            ['移除符号链接并在 700 私有目录重启代理'],
        )
    if not stat.S_ISSOCK(info.st_mode):
        return _item(
            'broker',
            'error',
            'broker socket 目标不是 Unix 套接字文件',
            {'explicit': explicit, 'exists': True, 'state': 'not_socket', 'alive': False, 'permissions_ok': False},
            ['检查 --socket 路径并清理错误占用的文件'],
        )

    sock_perm_ok = info.st_uid == os.getuid() and (info.st_mode & 0o077) == 0
    parent_perm_ok = False
    try:
        pinfo = target.parent.lstat()
        parent_perm_ok = (
            not stat.S_ISLNK(pinfo.st_mode)
            and stat.S_ISDIR(pinfo.st_mode)
            and pinfo.st_uid == os.getuid()
            and (pinfo.st_mode & 0o077) == 0
        )
    except OSError:
        parent_perm_ok = False
    permissions_ok = sock_perm_ok and parent_perm_ok

    alive = False
    state = 'stale'
    try:
        with socket.socket(socket.AF_UNIX) as probe:
            probe.settimeout(0.5)
            probe.connect(str(target))
            alive = True
            state = 'alive'
    except ConnectionRefusedError:
        alive = False
        state = 'stale'
    except OSError:
        alive = False
        state = 'probe_error'

    status = 'ok'
    if not permissions_ok:
        status = _worst(status, 'error')
        suggestions.append('收紧 broker socket 及其父目录权限至仅本人可访问（目录 700、套接字 600）')
    if state == 'stale':
        status = _worst(status, 'warn')
        suggestions.append('检测到未监听的残留套接字文件，重启代理（ww serve）将自动清理重绑')
    elif state == 'probe_error':
        status = _worst(status, 'warn')
        suggestions.append('套接字探活受阻，请确认当前环境权限与代理状态')

    details = {
        'explicit': explicit,
        'exists': True,
        'state': state,
        'alive': alive,
        'permissions_ok': permissions_ok,
        'socket_mode': oct(stat.S_IMODE(info.st_mode)),
    }
    if state == 'alive' and permissions_ok:
        summary = '本地代理套接字在线且权限合规'
    elif state == 'alive':
        summary = '本地代理套接字在线，但权限过宽'
    elif state == 'stale':
        summary = '检测到残留 broker socket（未监听）'
    else:
        summary = 'broker socket 探活未能完成'
    return _item('broker', status, summary, details, suggestions)


def _project_host_diag(diag: dict, tool_drift: dict) -> dict:
    entry: dict[str, object] = {
        'status': diag.get('status', 'unknown'),
        'reason': diag.get('reason'),
        'instruction': (diag.get('instruction') or {}).get('status'),
        'mcp': (diag.get('mcp') or {}).get('status'),
        'drift_fields': sorted(tool_drift.keys()) if isinstance(tool_drift, dict) else [],
    }
    if isinstance(diag.get('hook'), dict):
        entry['hook'] = diag['hook'].get('status')
    if isinstance(diag.get('cli'), dict):
        entry['cli'] = diag['cli'].get('status')
    return entry


def _classify_host_error(exc: Exception) -> dict:
    msg = str(exc)
    instr_st = 'unknown'
    mcp_st = 'unknown'
    reason = 'invalid-config'
    if 'instruction' in msg or 'markers' in msg:
        instr_st = 'invalid-config'
        reason = 'invalid-instruction'
    elif 'credential' in msg:
        reason = 'invalid-credential'
    elif 'MCP' in msg:
        mcp_st = 'invalid-config'
    elif 'symlink' in msg:
        reason = 'symlink'
        mcp_st = 'invalid-config'
    else:
        mcp_st = 'invalid-config'
    return {
        'status': 'invalid-config',
        'reason': reason,
        'instruction': instr_st,
        'mcp': mcp_st,
        'drift_fields': [],
    }


def _check_hosts(home: Path) -> dict:
    """Read-only host drift summary reusing hosts.upgrade_hosts(..., dry_run=True)."""
    table = hosts.wiring()
    by_host: dict[str, dict] = {}
    raw_report = None
    try:
        raw_report = hosts.upgrade_hosts(home, dry_run=True, refresh_mcp=False)
    except (ValueError, OSError, RecursionError):
        raw_report = None

    if raw_report is not None:
        diags = raw_report.get('diagnostics', {})
        drifts = raw_report.get('drift', {})
        for tool in table:
            by_host[tool] = _project_host_diag(diags.get(tool, {}), drifts.get(tool, {}))
    else:
        for tool in table:
            try:
                single = hosts.upgrade_hosts(home, [tool], dry_run=True, refresh_mcp=False)
                diag = single.get('diagnostics', {}).get(tool, {})
                tool_drift = single.get('drift', {}).get(tool, {})
                by_host[tool] = _project_host_diag(diag, tool_drift)
            except (ValueError, OSError, RecursionError) as exc:
                by_host[tool] = _classify_host_error(exc)

    counts = {'ok': 0, 'drifted': 0, 'needs_update': 0, 'manual': 0, 'skipped': 0, 'invalid': 0}
    for info in by_host.values():
        st = info['status']
        mcp_st = info['mcp']
        hook_st = info.get('hook')
        cli_st = info.get('cli')
        if (st == 'invalid-config' or mcp_st in ('invalid-config', 'invalid-entry')
                or hook_st == 'invalid-config' or cli_st in ('invalid-cli', 'not-executable')):
            counts['invalid'] += 1
        elif info['drift_fields'] or st == 'drift' or mcp_st == 'drift' or cli_st == 'drift':
            counts['drifted'] += 1
        elif st == 'would-change' or mcp_st in ('would-add', 'missing-entry', 'missing-config'):
            counts['needs_update'] += 1
        elif st == 'manual-mcp':
            counts['manual'] += 1
        elif st == 'skipped':
            counts['skipped'] += 1
        else:
            counts['ok'] += 1

    suggestions: list[str] = []
    status = 'ok'
    if counts['invalid']:
        status = 'error'
        suggestions.append('存在畸形或异常的宿主配置文件，请人工检查对应宿主 JSON/TOML 配置')
    if counts['drifted'] or counts['needs_update']:
        status = _worst(status, 'warn')
        suggestions.append('运行 ww upgrade-hosts --dry-run 查看宿主配置与 MCP 漂移详情')

    details = {
        'protocol_version': layout.PROTOCOL_VERSION,
        'counts': counts,
        'hosts': by_host,
    }
    if status == 'ok':
        summary = f"宿主配置只读体检正常（正常 {counts['ok']}，手动核对 {counts['manual']}，跳过 {counts['skipped']}）"
    elif status == 'warn':
        summary = f"检测到宿主配置漂移或待更新（漂移 {counts['drifted']}，待更新 {counts['needs_update']}）"
    else:
        summary = f"检测到 {counts['invalid']} 个异常宿主配置"
    return _item('hosts', status, summary, details, suggestions)


def run(home: Path, *, socket_path: Path | None = None, now_utc: datetime | None = None) -> dict:
    """Execute all strictly read-only doctor checks and return a structured report."""
    home = Path(home).expanduser().absolute()
    now_dt = now_utc or datetime.now(timezone.utc)
    dir_check = _check_directories(home)
    git_check, state = _check_git(home)
    checks = [
        _check_toolchain(),
        dir_check,
        git_check,
        _check_sync(home, state, now_utc=now_dt),
        _check_index(home),
        _check_grants(home, now_ts=now_dt.timestamp()),
        _check_projects(home),
        _check_broker(home, socket_path=socket_path),
        _check_hosts(home),
    ]
    overall = _worst(*(c['status'] for c in checks))
    counts = {level: sum(1 for c in checks if c['status'] == level) for level in ('ok', 'warn', 'error')}
    suggestions = list(dict.fromkeys(tip for c in checks for tip in c['suggestions']))
    return {
        'status': overall,
        'version': __version__,
        'protocol_version': layout.PROTOCOL_VERSION,
        'read_only': True,
        'checked_at': now_dt.isoformat(),
        'counts': counts,
        'checks': checks,
        'suggestions': suggestions,
    }


_SNAPSHOT_COUNTS = {
    'git': ('unflushed_queue',),
    'grants': ('total', 'active', 'expired', 'invalid', 'write_enabled_active', 'expiring_24h', 'explicit_project_active'),
    'projects': ('total', 'existing', 'missing'),
    'hosts': ('ok', 'drifted', 'needs_update', 'manual', 'skipped', 'invalid'),
}


def snapshot(report: dict) -> dict:
    """Project a doctor report onto stable fields before hashing or sharing it."""
    checks = []
    for check in report['checks']:
        name = check['name']
        item = {'name': name, 'status': check['status']}
        if name in _SNAPSHOT_COUNTS:
            details = check['details']
            source = details['counts'] if name == 'hosts' else details
            counts = {key: source[key] for key in _SNAPSHOT_COUNTS[name] if key in source}
            if name == 'git':
                counts['lock_files'] = len(details['lock_files'])
            item['counts'] = counts
        checks.append(item)

    result = {key: report[key] for key in ('version', 'protocol_version', 'read_only', 'status')}
    result['counts'] = {level: report['counts'][level] for level in _STATUS_RANK}
    result['checks'] = checks
    result['digest'] = artifact_digest('diagnostics', result)
    return result


def agents_report(home: Path, proposal: str | None = None, *, now_ts: float | None = None) -> dict:
    """Strictly read-only cross-agent activity, delivery, and grant summary."""
    home = Path(home).expanduser().absolute()
    if home.is_symlink() or (home / 'Workspace').is_symlink():
        raise ValueError('Unexpected local link')
    now_int = int(time.time()) if now_ts is None else int(now_ts)
    report = activity.report(home, proposal, now=now_int)
    agents = report['agents']
    for tool in activity.TOOLS:
        row = agents.setdefault(tool, {})
        for field in ('active', 'writable', 'expiring_24h', 'expired', 'explicit_project'):
            row.setdefault(field, 0)
    report['grants'] = _check_grants(home, now_ts=now_ts, agents=agents)
    activity_valid = report['status'] != 'invalid'
    if activity_valid:
        total_outstanding = sum(agents[t].get('outstanding', 0) for t in activity.TOOLS)
        total_overdue = sum(agents[t].get('overdue', 0) for t in activity.TOOLS)
        overdue_tools = [t for t in activity.TOOLS if agents[t].get('overdue', 0) > 0]
    else:
        total_outstanding = None
        total_overdue = None
        overdue_tools = []
    report['summary'] = {
        'outstanding': total_outstanding,
        'overdue': total_overdue,
        'overdue_tools': overdue_tools,
        'ungranted_tools': [t for t in activity.TOOLS if agents[t]['active'] == 0 and agents[t]['expired'] == 0],
        'active_tools': [t for t in activity.TOOLS if agents[t]['active'] > 0],
        'explicit_project_tools': [t for t in activity.TOOLS if agents[t]['explicit_project'] > 0],
        'expiring_24h_tools': [t for t in activity.TOOLS if agents[t]['expiring_24h'] > 0],
        'expired_tools': [t for t in activity.TOOLS if agents[t]['expired'] > 0],
        'expired_only_tools': [t for t in activity.TOOLS if agents[t]['active'] == 0 and agents[t]['expired'] > 0],
        'deliveries': len(report['deliveries']),
    }
    return report


def _command(home, args):
    if args.agents:
        return agents_report(home, args.proposal)
    if args.proposal:
        raise ValueError('Use --proposal with --agents')
    report = run(home, socket_path=args.socket)
    return snapshot(report) if args.snapshot else report


def commands(subparsers):
    p = subparsers.add_parser('doctor', help='Read-only vault, toolchain, index, broker, and host diagnostics')
    p.add_argument('--socket', type=Path, help='Optional broker Unix socket path to probe')
    p.add_argument('--json', action='store_true', help='Output structured JSON (default)')
    modes = p.add_mutually_exclusive_group()
    modes.add_argument('--snapshot', action='store_true', help='Output stable redacted JSON with a diagnostics digest')
    modes.add_argument('--agents', action='store_true', help='Only local agent activity and grant counts')
    p.add_argument('--proposal', help='Filter cross-agent reads by proposal ID with --agents')
    p.set_defaults(handler=_command, unlocked=True)
