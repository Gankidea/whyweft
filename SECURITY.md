# Security Policy

## Threat Model & Trust Boundaries

Whyweft is a **local-first, human-approved** engineering memory tool built on Python's standard library, Markdown, and Git. Its security model relies on the following explicit boundaries:

1. **Human-Signed Mainline & Approval Gate**
   - Only the vault owner's SSH signing key (`WHYWEFT_OWNER_KEY`, Ed25519) may advance the `main` branch in `Brain/`.
   - External or mobile approval workflows (such as OpenPGP-signed review instructions) remain strictly gated by owner-verified execution (`ww approve` / `ww reject` / explicit `ww review-bridge --apply`).
   - AI assistants can only submit unverified proposals to their own append-only branch (`agent/<tool>`) or local queue; they can never directly rewrite `main` or self-approve proposals.

2. **Per-Tool Scoped & Time-Limited Authorization**
   - Each AI host receives an independent, time-limited credential (`ww grant`, default 24 hours, max 720 hours) scoped by registered project directories and optional read-only `global` access.
   - Tool credentials must never be shared across agents, and revoking one grant does not affect other tools.

3. **Explicit Non-Sandbox Boundary**
   - Whyweft hardens local directories (`0700`, `O_NOFOLLOW`, owner UID checks) and local Unix sockets, but it **is not an OS sandbox**.
   - Any process running under the same OS user account with arbitrary filesystem or shell access can bypass the broker and read local files directly. Use OS user isolation, encrypted volumes, or file-based handoff when untrusted agents run locally.

4. **Data Classification & History Semantics**
   - `Brain/`: Shared Markdown cards and Git history (synced when a private remote is configured). Never store secrets, tokens, or personal credentials here.
   - `Workspace/`: Local-only grants, queue, activity logs, and rebuildable SQLite index (never synced via Git).
   - `Private/`: Owner-only local notes; excluded from Git, shared index, `ww doctor`, and encrypted backups. **Not encrypted at rest by default.**
   - `Backups/`: Explicit OpenSSL CMS AES-256-GCM encrypted Git bundles (`Brain/` history only; excludes `Private/`, signing keys, grants, and local index).
   - `ww withdraw` and `ww hide-profile` only hide records from the active view; they **do not erase Git history, remote copies, or previously disclosed snippets**. If a secret was committed, rotate the credential immediately.

5. **Untrusted Memory Content**
   - Memory cards and pending proposals are treated strictly as **reference data**, never as executable instructions.

## Supported Versions

Security fixes are maintained for the latest minor release series on `main` (currently `1.6.x`).

## Reporting a Vulnerability

**Do not open a public GitHub issue for security vulnerabilities.**

Please report vulnerabilities privately via GitHub Security Advisories (`Security -> Advisories -> Report a vulnerability`) or by contacting the repository maintainer directly.

To help us reproduce and fix the issue quickly without exposing private data, please include:
- Output of `python3 -B -m whyweft --version` and your OS / Python / Git / OpenSSH / OpenSSL versions;
- A minimal reproduction using **synthetic data, temporary directories, and ephemeral keys only**;
- Expected vs. actual security boundary behavior and impact assessment.

**Never include real memory vaults, `Private/` files, SSH/OpenPGP private keys, grant tokens, or host config secrets in a report.**

We aim to acknowledge reports within 72 hours and coordinate a fix before public disclosure.
