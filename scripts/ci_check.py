"""Pure-stdlib static, whitelist, version, and zero-skip CI guards for Whyweft."""
from __future__ import annotations

import argparse
import ast
from contextlib import closing
from pathlib import Path
import re
import sqlite3
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
LOCAL_MODULES = frozenset({'whyweft', 'tests', 'demo', 'benchmark'})

FORBIDDEN_EXTENSIONS = frozenset({
    '.key', '.pem', '.p12', '.pfx', '.crt', '.cer', '.asc', '.gpg',
    '.sqlite', '.db', '.sock', '.lock', '.env',
})
FORBIDDEN_NAMES = frozenset({
    'Private', 'id_ed25519', 'id_rsa', '.env',
    '.agents', '.claude', '.codex', '.workbuddy', '.omx',
    '.omx-state-locks', '.omx-state-locks.identity.json',
    'AGENTS.md', 'CLAUDE.md', 'GEMINI.md', 'DSH-Whyweft.command',
    'PROGRESS.md', 'UPGRADE-VERIFICATION-REPORT.md',
    'Whyweft-Design', 'output', 'update_handoff.py',
})
ALLOWED_TOP_DIRS = frozenset({'whyweft', 'tests', 'scripts', '.github'})
ALLOWED_ROOT_PATTERNS = (
    re.compile(r'^\.gitignore$'),
    re.compile(r'^LICENSE$'),
    re.compile(r'^[A-Z0-9_-]+\.md$'),
    re.compile(r'^(?:demo|benchmark)\.py$'),
    re.compile(r'^Whyweft\.command$'),
    re.compile(r'^benchmark-run\.jsonl$'),
)
CONTENT_SKIP_FILES = frozenset({'whyweft/common.py', 'scripts/ci_check.py'})
SECRET_CONTENT_PATTERNS = (
    ('private_key_header', re.compile(r'-----BEGIN [^\n]*PRIVATE KEY-----')),
    ('token_prefix', re.compile(r'\b(?:gh[pousr]_|github_pat_|xox[baprs]-|sk-)[A-Za-z0-9_-]{8,}')),
    ('aws_access_key', re.compile(r'\bAKIA[0-9A-Z]{16}\b')),
    ('local_user_path', re.compile(r'(?:/Users/|/home/|[A-Za-z]:\\Users\\)[A-Za-z0-9._-]+')),
)


def _git_ls_files() -> list[str]:
    out = subprocess.check_output(
        ['git', 'ls-files', '--cached', '--others', '--exclude-standard'],
        cwd=ROOT, text=True,
    )
    return sorted({line for line in out.splitlines() if line})


def check_runtime_and_imports(tracked_files: list[str]) -> list[str]:
    errors: list[str] = []
    if sys.version_info < (3, 11):
        errors.append(f'Python 3.11+ required, got {sys.version.split()[0]}')

    try:
        with closing(sqlite3.connect(':memory:')) as conn:
            conn.execute(
                "CREATE VIRTUAL TABLE t USING fts5(x, tokenize='trigram case_sensitive 1', content='')"
            )
    except sqlite3.Error as exc:
        errors.append(f'SQLite FTS5 trigram unavailable: {exc}')

    py_files = [f for f in tracked_files if f.endswith('.py')]
    if not py_files:
        errors.append('No tracked Python files found')
        return errors

    for rel in py_files:
        path = ROOT / rel
        if not path.is_file():
            errors.append(f'Tracked Python file missing on disk: {rel}')
            continue
        source = path.read_text(encoding='utf-8')
        try:
            tree = ast.parse(source, filename=rel)
        except SyntaxError as exc:
            errors.append(f'SyntaxError in {rel}:{exc.lineno}: {exc.msg}')
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split('.')[0]
                    if top not in sys.stdlib_module_names and top not in LOCAL_MODULES:
                        errors.append(f'Disallowed non-stdlib import in {rel}:{node.lineno}: {alias.name}')
            elif isinstance(node, ast.ImportFrom):
                if node.level == 0 and node.module:
                    top = node.module.split('.')[0]
                    if top not in sys.stdlib_module_names and top not in LOCAL_MODULES:
                        errors.append(f'Disallowed non-stdlib import in {rel}:{node.lineno}: {node.module}')
    return errors


def _path_allowed(rel: str) -> bool:
    parts = Path(rel).parts
    if len(parts) == 1:
        return any(pat.fullmatch(parts[0]) for pat in ALLOWED_ROOT_PATTERNS)
    top = parts[0]
    if top not in ALLOWED_TOP_DIRS:
        return False
    if top in ('whyweft', 'tests', 'scripts'):
        return len(parts) == 2 and parts[1].endswith('.py')
    if top == '.github':
        return len(parts) == 3 and parts[1] == 'workflows' and parts[2].endswith(('.yml', '.yaml'))
    return False


def check_whitelist_and_privacy(tracked_files: list[str]) -> list[str]:
    errors: list[str] = []
    gitignore = ROOT / '.gitignore'
    if not gitignore.is_file():
        errors.append('Missing .gitignore')
    else:
        lines = [line.strip() for line in gitignore.read_text(encoding='utf-8').splitlines()]
        if '/*' not in lines:
            errors.append('.gitignore must keep root deny-all whitelist rule "/*"')

    for rel in tracked_files:
        path = Path(rel)
        parts = path.parts
        if any(part in FORBIDDEN_NAMES for part in parts):
            errors.append(f'Forbidden local/private path tracked: {rel}')
            continue
        if path.suffix.lower() in FORBIDDEN_EXTENSIONS:
            errors.append(f'Forbidden sensitive file extension tracked: {rel}')
            continue
        if not _path_allowed(rel):
            errors.append(f'Tracked file outside public whitelist layout: {rel}')
            continue

        if rel in CONTENT_SKIP_FILES or parts[0] == 'tests':
            continue
        disk_path = ROOT / rel
        if not disk_path.is_file():
            errors.append(f'Tracked file missing on disk: {rel}')
            continue
        text = disk_path.read_text(encoding='utf-8', errors='replace')
        for label, pattern in SECRET_CONTENT_PATTERNS:
            match = pattern.search(text)
            if match:
                errors.append(f'Disallowed content ({label}) in {rel}: {match.group(0)!r}')
    return errors


def check_version(output: str) -> list[str]:
    sys.path.insert(0, str(ROOT))
    import whyweft  # noqa: PLC0415

    actual = output.strip()
    expected = f'whyweft {whyweft.__version__}'
    errors: list[str] = []
    if not re.fullmatch(r'whyweft \d+\.\d+\.\d+', actual):
        errors.append(f'Invalid version format: {actual!r}')
    if actual != expected:
        errors.append(f'Version mismatch: got {actual!r}, expected {expected!r}')
    return errors


def check_unittest_log(log_path: Path) -> list[str]:
    text = log_path.read_text(encoding='utf-8', errors='replace')
    errors: list[str] = []
    ran_match = re.search(r'^Ran (\d+) tests? in ([0-9.]+)s$', text, re.MULTILINE)
    if not ran_match:
        errors.append('unittest log missing "Ran N tests" summary')
    elif int(ran_match.group(1)) <= 0:
        errors.append('unittest ran 0 tests')
    if not re.search(r'^OK$', text, re.MULTILINE):
        errors.append('unittest log did not end with exact "OK" (failure or skipped tests detected)')
    if re.search(r'\bskipped=', text) or re.search(r'\.\.\. skipped\b', text):
        errors.append('unittest log contains skipped tests (zero-skip policy)')
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Whyweft pure-stdlib CI verification guards')
    parser.add_argument('--static', action='store_true',
                        help='Run Python 3.11+, zero-third-party import, and whitelist/privacy guards')
    parser.add_argument('--check-version', metavar='OUTPUT',
                        help='Verify output string of `python3 -B -m whyweft --version`')
    parser.add_argument('--check-unittest-log', type=Path, metavar='LOGFILE',
                        help='Verify unittest -v log succeeded with zero skipped tests')
    args = parser.parse_args(argv)

    run_static = args.static or (args.check_version is None and args.check_unittest_log is None)
    errors: list[str] = []

    if run_static:
        tracked = _git_ls_files()
        errors.extend(check_runtime_and_imports(tracked))
        errors.extend(check_whitelist_and_privacy(tracked))
        if not errors:
            py_count = sum(1 for f in tracked if f.endswith('.py'))
            print(f'CI static guard OK: {py_count} Python files (stdlib-only), {len(tracked)} tracked files (whitelist-clean).')

    if args.check_version is not None:
        v_errs = check_version(args.check_version)
        errors.extend(v_errs)
        if not v_errs:
            print(f'CI version guard OK: {args.check_version.strip()}')

    if args.check_unittest_log is not None:
        u_errs = check_unittest_log(args.check_unittest_log)
        errors.extend(u_errs)
        if not u_errs:
            print(f'CI unittest zero-skip guard OK: {args.check_unittest_log}')

    if errors:
        for err in errors:
            print(f'ERROR: {err}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
