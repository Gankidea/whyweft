# Contributing to Whyweft

Thank you for your interest in contributing to Whyweft. To keep the project transparent, auditable, and durable across AI tools, please follow the guidelines below.

## Core Engineering Red Lines

1. **Zero Third-Party Python Dependencies**
   - Runtime code (`whyweft/`), tests (`tests/`), demo (`demo.py`), and CI guards (`scripts/`) must use **only the Python 3.11+ standard library** and internal repository modules.
   - Do not add `requirements.txt`, `pyproject.toml` runtime dependencies, or external `pip` packages.
   - Required system tools remain minimal: Python 3.11+ (with SQLite FTS5 trigram), Git (SSH signing & SHA-1 repo support), OpenSSH (`ssh-keygen -Y`), and OpenSSL 3+ (for CMS encrypted backup & verification tests).

2. **Local-First & Human-Approval Boundaries**
   - Preserve owner-signed `main`, per-tool isolated credentials, read-only diagnostics (`ww doctor`), and atomic/recoverable index rebuilds.
   - Never add automatic secret exfiltration, implicit telemetry, or unapproved writes to `main`.

3. **Whitelist `.gitignore` & Zero Private Data**
   - This repository uses a strict **deny-all whitelist** `.gitignore` (`/*` at the top).
   - Every new tracked file or directory must be explicitly allowlisted with minimal patterns.
   - Never commit private vaults, `Private/` content, `*.key` / `*.pem` credentials, local host configs (`.claude/`, `.codex/`, `.agents/`, `.workbuddy/`, `AGENTS.md`, `CLAUDE.md`, `GEMINI.md`), or personal local home-directory paths (such as `/Users/<name>` or `/home/<name>`).

## Development & Isolated Verification Workflow

All tests and demos must run in fully isolated temporary directories with synthetic data and ephemeral keys — never against a real vault or real host configurations.

Before opening a pull request, run the full local verification sequence from the repository root:

```sh
# 1. Static Python 3.11+, zero-third-party import, and whitelist/privacy guard
PYTHONPATH="$PWD" PYTHONNOUSERSITE=1 python3 -B scripts/ci_check.py --static

# 2. Version format verification
ver="$(PYTHONPATH="$PWD" PYTHONNOUSERSITE=1 python3 -B -m whyweft --version)"
echo "$ver"
PYTHONPATH="$PWD" PYTHONNOUSERSITE=1 python3 -B scripts/ci_check.py --check-version "$ver"

# 3. Ephemeral synthetic end-to-end demo
PYTHONPATH="$PWD" PYTHONNOUSERSITE=1 python3 -B demo.py

# 4. Full isolated unit test suite (must pass with 0 skipped tests)
PYTHONPATH="$PWD" PYTHONNOUSERSITE=1 python3 -B -m unittest -v 2>&1 | tee /tmp/whyweft-unittest.log
PYTHONPATH="$PWD" PYTHONNOUSERSITE=1 python3 -B scripts/ci_check.py --check-unittest-log /tmp/whyweft-unittest.log
```

> **macOS note**: System `/usr/bin/openssl` is LibreSSL, which will skip CMS AES-GCM backup tests. Prepend Homebrew OpenSSL 3 (`export PATH="$(brew --prefix openssl@3)/bin:$PATH"`) before running `unittest` so all tests execute with zero skips.

## Pull Request Checklist

- [ ] Scope is focused and minimal; no unrelated formatting churn.
- [ ] All new behaviors or bug fixes include deterministic, synthetic unit tests under `tests/`.
- [ ] All five verification gates pass locally with **0 skipped tests**.
- [ ] `git status -sb` and `git ls-files` contain only intended public files with zero secrets or local paths.
- [ ] Documentation (`README.md`, `AGENT-GUIDE.md`, `MAINTENANCE.md`, `VERIFICATION.md`, `CHANGELOG.md`) is updated if user-facing behavior or CLI flags change.
