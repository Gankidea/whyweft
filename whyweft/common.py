"""Shared boundary checks. Inputs to Git are UTF-8 text only."""
import json
import fcntl
from contextlib import contextmanager
import os
import re
import tempfile
from pathlib import Path


def slug(value: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,80}', value):
        raise ValueError("Expected a stable ASCII identifier (1–80 letters, digits, _ or -)")
    return value


_SECRET = re.compile(
    r"-----BEGIN [^\n]*PRIVATE KEY|\b(?:sk-|gh[pousr]_|github_pat_|xox[baprs]-)[A-Za-z0-9_-]{8,}"
    r"|\bAKIA[A-Z0-9]{16}|\bBearer\s+[\w.\-]{6,}"
    r"|(?:password|passwd|api[_ -]?key|access[_ -]?token|token|secret|密码|验证码|密钥)"
    r"""["']?\s*[:=：]\s*\S+|(?:https?://)[^/\s]+:[^/\s]+@"""
    r"|(?:/Users/|/home/|/private/|/var/folders/|/tmp/|~/|(?<!\w)[A-Z]:[\\/]|file://)"
    r"|(?<![a-z0-9])(?:1[3-9]\d{9}|\d{15,19}|\d{17}X)(?![a-z0-9])", re.I)


_CTRL = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f]')


def safe(text: str) -> str:
    if not isinstance(text, str) or _CTRL.search(text):
        raise ValueError("Invalid text")
    if _SECRET.search(text):
        raise ValueError("Possible secret, personal number or local path. Redact before submitting")
    return text


def atomic(path: Path, text: str):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if path.is_symlink():
        raise ValueError("Symlink destination")
    fd, tmp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def dump(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def read(path, default=None):
    if path.is_symlink():
        raise ValueError("Unexpected symlink")
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else default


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
