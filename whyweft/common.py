"""Shared boundary checks. Inputs to Git are UTF-8 text only."""
import errno
import json
import fcntl
import hashlib
from contextlib import contextmanager
import os
import re
import tempfile
from pathlib import Path

_SLUG = re.compile(r'[A-Za-z0-9_-]{1,80}')


def slug(value: str) -> str:
    if not isinstance(value, str) or not _SLUG.fullmatch(value):
        raise ValueError("Expected a stable ASCII identifier (1–80 letters, digits, _ or -)")
    return value


_SECRET_MAIN = re.compile(
    r"-----begin [^\n]*private key"
    r"|\b(?:sk-|gh[pousr]_|github_pat_|xox[baprs]-)[a-z0-9_-]{8,}"
    r"|\bakia[a-z0-9]{16}"
    r"|\bbearer\s+[\w.\-]{6,}"
    r"|(?:password|passwd|api[_ -]?key|access[_ -]?token|token|secret)"
    r"""["']?\s*[:=：]\s*\S+"""
    r"|(?:https?://)[^/\s]+:[^/\s]+@"
    r"|(?:/users/|/home/|/private/|/var/folders/|/tmp/|~/|file://)")
_SECRET_ZH = re.compile(r"""(?:密码|验证码|密钥)["']?\s*[:=：]\s*\S+""")
_SECRET_DRIVE = re.compile(r"(?<!\w)[a-z]:[\\/]")
_DIGITS11 = re.compile(r"\d{11}")
_SECRET_NUM = re.compile(r"(?<![a-z0-9])(?:1[3-9]\d{9}|\d{15,19}|\d{17}x)(?![a-z0-9])")


def _has_secret(text: str) -> bool:
    low = text.lower() if text.isascii() else text.casefold()
    if _SECRET_MAIN.search(low):
        return True
    if not text.isascii() and ("密码" in text or "验证码" in text or "密钥" in text) and _SECRET_ZH.search(text):
        return True
    if (":/" in low or ":\\" in low) and _SECRET_DRIVE.search(low):
        return True
    if _DIGITS11.search(low) and _SECRET_NUM.search(low):
        return True
    return False


_CTRL = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f]')


def safe(text: str) -> str:
    if not isinstance(text, str) or _CTRL.search(text):
        raise ValueError("Invalid text")
    if _has_secret(text):
        raise ValueError("Possible secret, personal number or local path. Redact before submitting")
    return text


def fsync_dir(path: Path):
    """Best-effort directory fsync so atomic renames survive power loss."""
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0))
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError as exc:
        if exc.errno not in (errno.EINVAL, errno.EBADF, errno.EROFS, getattr(errno, 'ENOTSUP', -1)):
            raise
    finally:
        os.close(fd)


def atomic(path: Path, text: str):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if path.is_symlink():
        raise ValueError("Symlink destination")
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix='.whyweft-tmp-')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        fsync_dir(path.parent)
    finally:
        Path(tmp).unlink(missing_ok=True)


def dump(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def artifact_digest(domain: str, value) -> str:
    """Domain-separated v1 JSON for new artifacts only. Keep signed data unchanged."""
    def check(item):
        if type(item) is dict and all(isinstance(k, str) for k in item):
            for child in item.values():
                check(child)
        elif type(item) is list:
            for child in item:
                check(child)
        elif item is not None and type(item) not in (str, int, bool):
            raise ValueError('Invalid artifact value')

    check(value)
    return hashlib.sha256((f'whyweft:{slug(domain)}:v1\0' + dump(value)).encode()).hexdigest()


def artifact_loads(text: str):
    def unique(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError('Duplicate artifact field')
        return obj

    def invalid(_):
        raise ValueError('Expected integer')

    return json.loads(text, object_pairs_hook=unique, parse_constant=invalid, parse_float=invalid)


def read(path, default=None):
    if path.is_symlink():
        raise ValueError("Unexpected symlink")
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else default


def read_cache(path, default=None):
    """Read a disposable JSON cache file; return default when missing or corrupted."""
    if path.is_symlink():
        raise ValueError("Unexpected symlink")
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return default


@contextmanager
def locked(home: Path):
    """Hold one process lock per vault even during initialization and join."""
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    if home.is_symlink() or home.stat().st_uid != os.getuid() or home.stat().st_mode & 0o077:
        raise ValueError('Use a private, owner-only home directory (mode 700)')
    for name in ('Brain', 'Workspace', '00_收件箱', 'Backups', 'Private'):
        if (home / name).is_symlink():
            raise ValueError('Vault folders cannot be symbolic links')
    fd = os.open(home, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)
