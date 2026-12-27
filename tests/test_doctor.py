"""Isolated unit tests for strictly read-only `ww doctor` diagnostics."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from whyweft import doctor, hosts, search, store, vcs
from whyweft.common import dump


class DoctorTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.fake_home = self.root / 'home'
        self.fake_home.mkdir(mode=0o700)
        self.fake_run = self.fake_home / '.whyweft-run'
        self.enterContext(patch.multiple(hosts, HOME=self.fake_home, RUN=self.fake_run))

        self.key = self.root / 'owner'
        subprocess.run(['ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-f', self.key], check=True)
        self.vault = self.root / 'vault'
        self.env = os.environ.copy()
        self.env['HOME'] = str(self.fake_home)
        self.env['WHYWEFT_OWNER_KEY'] = str(self.key)
        self.cli('init', '--device', 'docunit')
        self.cli('reindex')

    def cli(self, *args, fail=False):
        proc = subprocess.run(
            [sys.executable, '-m', 'whyweft', '--home', str(self.vault), *args],
            capture_output=True, text=True, env=self.env, timeout=30,
        )
        self.assertEqual(proc.returncode, int(fail), (proc.stderr, proc.stdout))
        return json.loads(proc.stderr if fail else proc.stdout)

    def _by_name(self, report):
        return {c['name']: c for c in report['checks']}

    def test_healthy_vault_read_only_and_zero_sensitive_leak(self):
        private_file = self.vault / 'Private/01_真实身份/secret.txt'
        private_file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        private_file.write_text('PRIVATE_SUPER_SECRET_TOKEN_XYZ')
        profile_draft = self.root / 'profile.txt'
        profile_draft.write_text('OWNER_PROFILE_SECRET_TEXT')
        self.cli('profile', 'intro', '--file', str(profile_draft))

        card_draft = self.root / 'card.json'
        card_draft.write_text(dump({
            'scope': 'demo', 'title': '敏感正文测试：隔离', 'subject': 'sample/privacy', 'category': '21',
            'body': '## 结论\nSECRET_CARD_BODY_MARKER\n## 依据\nSample\n## 适用边界\nTest',
        }))
        self.cli('create', 'c_secret', '--file', str(card_draft))
        self.cli('reindex')

        cred_dir = self.root / 'creds'
        cred_dir.mkdir(mode=0o700)
        cred_file = cred_dir / 'codex.key'
        grant = self.cli('grant', 'codex', 'demo', '--write', '--credential', str(cred_file))
        cred_data = json.loads(cred_file.read_text())

        proj_dir = self.root / 'proj_alpha_unique_path'
        proj_dir.mkdir(mode=0o700)
        self.cli('project', 'add', 'demo', str(proj_dir))

        # Record vault & fake_home file snapshot before running doctor.
        before_vault = sorted(p.relative_to(self.vault).as_posix() for p in self.vault.rglob('*'))
        before_home = sorted(p.relative_to(self.fake_home).as_posix() for p in self.fake_home.rglob('*'))

        report = self.cli('doctor', '--json')
        checks = self._by_name(report)

        self.assertTrue(report['read_only'])
        self.assertEqual(set(checks), {
            'toolchain', 'directories', 'git', 'sync', 'index',
            'grants', 'projects', 'broker', 'hosts',
        })
        self.assertEqual(checks['directories']['status'], 'ok')
        self.assertEqual(checks['git']['status'], 'ok')
        self.assertTrue(checks['git']['details']['fsck_ok'])
        self.assertTrue(checks['git']['details']['working_tree_clean'])
        self.assertEqual(checks['sync']['status'], 'ok')
        self.assertEqual(checks['index']['status'], 'ok')
        self.assertTrue(checks['index']['details']['integrity_ok'])
        self.assertEqual(checks['index']['details']['schema_version'], search.SCHEMA_VERSION)
        self.assertEqual(checks['grants']['status'], 'ok')
        self.assertEqual(checks['grants']['details']['active'], 1)
        self.assertEqual(checks['grants']['details']['expired'], 0)
        self.assertEqual(checks['projects']['status'], 'ok')
        self.assertEqual(checks['projects']['details']['existing'], 1)
        self.assertEqual(checks['projects']['details']['missing'], 0)
        self.assertEqual(checks['broker']['status'], 'ok')
        self.assertEqual(checks['hosts']['status'], 'ok')
        if checks['toolchain']['details']['openssl']['openssl3_plus']:
            self.assertEqual(report['status'], 'ok')

        # Strictly read-only: no files created or removed anywhere.
        after_vault = sorted(p.relative_to(self.vault).as_posix() for p in self.vault.rglob('*'))
        after_home = sorted(p.relative_to(self.fake_home).as_posix() for p in self.fake_home.rglob('*'))
        self.assertEqual(before_vault, after_vault)
        self.assertEqual(before_home, after_home)

        # Zero sensitive content leakage.
        serialized = dump(report)
        owner_pub = (self.root / 'owner.pub').read_text().split()[1]
        for secret in (
            'PRIVATE_SUPER_SECRET_TOKEN_XYZ',
            'OWNER_PROFILE_SECRET_TEXT',
            'SECRET_CARD_BODY_MARKER',
            cred_data['token'],
            grant['id'],
            owner_pub,
            str(proj_dir),
            str(cred_file),
            str(self.vault),
        ):
            self.assertNotIn(secret, serialized)

    def test_sync_window_missing_approaching_and_expired(self):
        bare = self.root / 'remote.git'
        subprocess.run(['git', 'init', '--bare', '-q', str(bare)], check=True)
        self.cli('remote', str(bare))

        # Before first sync: missing last-sync.json -> error / expired.
        checks = self._by_name(doctor.run(self.vault))
        self.assertEqual(checks['sync']['status'], 'error')
        self.assertTrue(checks['sync']['details']['expired'])
        self.assertEqual(checks['sync']['details']['remaining_seconds'], 0)

        # After sync: healthy window.
        self.cli('sync')
        last = json.loads((self.vault / 'Workspace/last-sync.json').read_text())
        base_dt = datetime.fromisoformat(last['at'])

        ok_checks = self._by_name(doctor.run(self.vault, now_utc=base_dt + timedelta(hours=2)))
        self.assertEqual(ok_checks['sync']['status'], 'ok')
        self.assertFalse(ok_checks['sync']['details']['expired'])
        self.assertFalse(ok_checks['sync']['details']['approaching_expiry'])
        self.assertGreater(ok_checks['sync']['details']['remaining_seconds'], 21 * 3600)

        # 21h elapsed (3h remaining) -> approaching_expiry warn.
        warn_checks = self._by_name(doctor.run(self.vault, now_utc=base_dt + timedelta(hours=21)))
        self.assertEqual(warn_checks['sync']['status'], 'warn')
        self.assertTrue(warn_checks['sync']['details']['approaching_expiry'])
        self.assertFalse(warn_checks['sync']['details']['expired'])

        # 25h elapsed -> expired error.
        exp_checks = self._by_name(doctor.run(self.vault, now_utc=base_dt + timedelta(hours=25)))
        self.assertEqual(exp_checks['sync']['status'], 'error')
        self.assertTrue(exp_checks['sync']['details']['expired'])
        self.assertEqual(exp_checks['sync']['details']['remaining_seconds'], 0)

    def test_git_lock_file_and_directory_permissions_and_symlink(self):
        lock_file = self.vault / 'Brain/.git/index.lock'
        lock_file.write_text('')
        checks = self._by_name(doctor.run(self.vault))
        self.assertEqual(checks['git']['status'], 'error')
        self.assertEqual(checks['git']['details']['lock_files'], ['index.lock'])
        lock_file.unlink()

        # Overly permissive Workspace mode -> directories error.
        ws = self.vault / 'Workspace'
        os.chmod(ws, 0o755)
        try:
            checks = self._by_name(doctor.run(self.vault))
            self.assertEqual(checks['directories']['status'], 'error')
            self.assertFalse(checks['directories']['details']['entries']['Workspace']['permissions_ok'])
        finally:
            os.chmod(ws, 0o700)

        # Symlinked vault path -> directories error.
        link_vault = self.root / 'vault_symlink'
        link_vault.symlink_to(self.vault)
        checks = self._by_name(doctor.run(link_vault))
        self.assertEqual(checks['directories']['status'], 'error')
        self.assertTrue(checks['directories']['details']['entries']['vault']['symlink'])

    def test_index_missing_schema_mismatch_and_corrupted(self):
        db = self.vault / 'Workspace/search.sqlite'
        db.unlink()
        checks = self._by_name(doctor.run(self.vault))
        self.assertEqual(checks['index']['status'], 'warn')
        self.assertFalse(checks['index']['details']['exists'])
        # Strictly read-only: must NOT recreate the missing database.
        self.assertFalse(db.exists())

        # Schema mismatch (user_version = 1).
        self.cli('reindex')
        with closing(sqlite3.connect(db)) as conn:
            conn.execute('PRAGMA user_version = 1')
            conn.commit()
        checks = self._by_name(doctor.run(self.vault))
        self.assertEqual(checks['index']['status'], 'error')
        self.assertEqual(checks['index']['details']['schema_version'], 1)
        self.assertFalse(checks['index']['details']['schema_match'])
        self.assertFalse(checks['index']['details']['integrity_ok'])

        # Corrupted SQLite bytes -> error without auto-rebuild.
        db.write_bytes(b'NOT A SQLITE DATABASE' * 100)
        checks = self._by_name(doctor.run(self.vault))
        self.assertEqual(checks['index']['status'], 'error')
        self.assertFalse(checks['index']['details']['integrity_ok'])
        self.assertTrue(db.read_bytes().startswith(b'NOT A SQLITE DATABASE'))

        # Strictly read-only DB (0o400) inside read-only Workspace (0o500) must still verify cleanly.
        self.cli('reindex')
        ws = self.vault / 'Workspace'
        os.chmod(db, 0o400)
        os.chmod(ws, 0o500)
        try:
            checks_ro = self._by_name(doctor.run(self.vault))
            self.assertEqual(checks_ro['index']['status'], 'ok')
            self.assertTrue(checks_ro['index']['details']['integrity_ok'])
            self.assertTrue(search.compatible(db))
            self.assertTrue(search.integrity_ok(db))
        finally:
            os.chmod(ws, 0o700)
            os.chmod(db, 0o600)

    def test_grants_and_projects_diagnostics(self):
        grants_dir = self.vault / 'Workspace/grants'
        grants_dir.mkdir(mode=0o700, exist_ok=True)
        now = int(time.time())
        (grants_dir / 'active_g.json').write_text(dump({
            'tool': 'codex', 'scope': 'demo', 'write': True, 'expires': now + 3600, 'hash': 'h1',
        }))
        (grants_dir / 'expired_g.json').write_text(dump({
            'tool': 'claude', 'scope': 'demo', 'write': False, 'expires': now - 60, 'hash': 'h2',
        }))
        (grants_dir / 'broken_g.json').write_text('{bad json')

        existing_dir = self.root / 'proj_exists'
        existing_dir.mkdir()
        missing_dir = self.root / 'proj_deleted_secret_name'
        (self.vault / 'Workspace/projects.json').write_text(dump({
            str(existing_dir): 'demo',
            str(missing_dir): 'gone',
        }))

        report = doctor.run(self.vault)
        checks = self._by_name(report)
        self.assertEqual(checks['grants']['status'], 'error')
        self.assertEqual(checks['grants']['details']['active'], 1)
        self.assertEqual(checks['grants']['details']['expired'], 1)
        self.assertEqual(checks['grants']['details']['invalid'], 1)
        self.assertEqual(checks['grants']['details']['write_enabled_active'], 1)

        self.assertEqual(checks['projects']['status'], 'warn')
        self.assertEqual(checks['projects']['details']['total'], 2)
        self.assertEqual(checks['projects']['details']['existing'], 1)
        self.assertEqual(checks['projects']['details']['missing'], 1)

        serialized = dump(report)
        self.assertNotIn('active_g', serialized)
        self.assertNotIn('expired_g', serialized)
        self.assertNotIn('proj_deleted_secret_name', serialized)

        # Removing broken grant leaves expired grant -> warn.
        (grants_dir / 'broken_g.json').unlink()
        checks2 = self._by_name(doctor.run(self.vault))
        self.assertEqual(checks2['grants']['status'], 'warn')

    def test_broker_socket_probe_alive_stale_wide_and_missing(self):
        sock_dir = self.root / 'sk'
        sock_dir.mkdir(mode=0o700)
        sock_path = sock_dir / 'b.sock'

        # Missing explicit socket -> warn.
        checks = self._by_name(doctor.run(self.vault, socket_path=sock_path))
        self.assertEqual(checks['broker']['status'], 'warn')
        self.assertEqual(checks['broker']['details']['state'], 'absent')

        # Bind live Unix socket.
        srv = socket.socket(socket.AF_UNIX)
        try:
            try:
                srv.bind(str(sock_path))
            except PermissionError:
                self.skipTest('Unix sockets disallowed in this environment')
            sock_path.chmod(0o600)
            srv.listen(4)
            checks_live = self._by_name(doctor.run(self.vault, socket_path=sock_path))
            self.assertEqual(checks_live['broker']['status'], 'ok')
            self.assertEqual(checks_live['broker']['details']['state'], 'alive')
            self.assertTrue(checks_live['broker']['details']['alive'])
            self.assertTrue(checks_live['broker']['details']['permissions_ok'])

            # Wide socket permissions -> error.
            sock_path.chmod(0o644)
            checks_wide = self._by_name(doctor.run(self.vault, socket_path=sock_path))
            self.assertEqual(checks_wide['broker']['status'], 'error')
            self.assertFalse(checks_wide['broker']['details']['permissions_ok'])
            sock_path.chmod(0o600)
        finally:
            srv.close()

        # Closed listener with leftover socket file -> stale warn.
        checks_stale = self._by_name(doctor.run(self.vault, socket_path=sock_path))
        self.assertEqual(checks_stale['broker']['status'], 'warn')
        self.assertEqual(checks_stale['broker']['details']['state'], 'stale')
        self.assertFalse(checks_stale['broker']['details']['alive'])

    def test_host_drift_summary_read_only_in_isolated_home(self):
        claude_dir = self.fake_home / '.claude'
        claude_dir.mkdir(mode=0o700)
        instr = claude_dir / 'CLAUDE.md'
        instr.write_text('# keep\n' + hosts.managed_block('claude') + '\n')
        cred = self.fake_run / 'claude' / 'whyweft.key'
        cred.parent.mkdir(parents=True, mode=0o700)
        cred.write_text('{}')
        mcp_cfg = self.fake_home / '.claude.json'
        expected = hosts.bridge.mcp_server(cred)
        drifted = {
            'mcpServers': {
                'whyweft': {
                    'command': expected['command'],
                    'args': list(expected['args']),
                    'env': dict(expected['env'], PYTHONPATH='/old/secret/checkout/path'),
                }
            }
        }
        raw_cfg = json.dumps(drifted)
        mcp_cfg.write_text(raw_cfg)

        report = doctor.run(self.vault)
        checks = self._by_name(report)
        self.assertEqual(checks['hosts']['status'], 'warn')
        self.assertEqual(checks['hosts']['details']['counts']['drifted'], 1)
        self.assertEqual(checks['hosts']['details']['hosts']['claude']['drift_fields'], ['PYTHONPATH'])
        # Never leaks old path or mutates files or creates backups.
        self.assertNotIn('/old/secret/checkout/path', dump(report))
        self.assertEqual(mcp_cfg.read_text(), raw_cfg)
        self.assertFalse((self.fake_run / 'host-backups').exists())

    def test_uninitialized_vault_not_created_and_private_never_opened(self):
        missing_vault = self.root / 'never_created_vault'
        proc = subprocess.run(
            [sys.executable, '-m', 'whyweft', '--home', str(missing_vault), 'doctor', '--json'],
            capture_output=True, text=True, env=self.env, timeout=30,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        report = json.loads(proc.stdout)
        self.assertEqual(report['status'], 'error')
        self.assertFalse(missing_vault.exists())

        # Make Private/ unreadable (0o000) to prove doctor never lists or reads inside Private/.
        priv = self.vault / 'Private'
        os.chmod(priv, 0o000)
        try:
            checks = self._by_name(doctor.run(self.vault))
            self.assertEqual(checks['directories']['status'], 'ok')
        finally:
            os.chmod(priv, 0o700)

    def test_agents_report_cross_tool_summary_ungranted_expiring_expired_and_invalid_activity(self):
        from whyweft import activity

        grants_dir = self.vault / 'Workspace/grants'
        grants_dir.mkdir(mode=0o700, exist_ok=True)
        now = 2000
        # codex: active & expiring within 24h (writable)
        (grants_dir / 'g_codex.json').write_text(dump({
            'tool': 'codex', 'scope': 'secret_scope', 'write': True, 'expires': now + 3600, 'hash': 'h_codex',
        }))
        # claude: expired only
        (grants_dir / 'g_claude.json').write_text(dump({
            'tool': 'claude', 'scope': 'secret_scope', 'write': False, 'expires': now - 10, 'hash': 'h_claude',
        }))
        # antigravity: active >24h read-only
        (grants_dir / 'g_ag.json').write_text(dump({
            'tool': 'antigravity', 'scope': 'secret_scope', 'write': False, 'expires': now + 200000, 'hash': 'h_ag',
        }))
        # broken grant coexists with expired grant -> both suggestions must be present
        (grants_dir / 'g_broken.json').write_text('{bad')

        pid = 'p_' + '1' * 32
        activity.record(self.vault, 'codex', 'secret_scope', 'open',
                        {'task': 'overdue_t', 'expect_stage': 'test'}, {}, now=now - 1000)
        activity.record(self.vault, 'claude', 'secret_scope', 'open',
                        {'task': 'fresh_t', 'expect_stage': 'delivery'}, {}, now=now - 100)
        activity.record(self.vault, 'antigravity', 'secret_scope', 'read', {}, {
            'status': '未核实', 'tool': 'codex', 'id': pid, 'revision': 1, 'body': 'SECRET_PROPOSAL_BODY', 'next': 10,
        }, now=now - 50)
        activity.record(self.vault, 'antigravity', 'secret_scope', 'read', {}, {
            'status': '未核实', 'tool': 'codex', 'id': pid, 'revision': 1, 'body': 'SECRET_PROPOSAL_BODY', 'next': None,
        }, now=now - 40)

        rep = doctor.agents_report(self.vault, now_ts=now)
        self.assertEqual(rep['status'], 'ok')
        self.assertEqual(rep['summary']['outstanding'], 2)
        self.assertEqual(rep['summary']['overdue'], 1)
        self.assertEqual(rep['summary']['overdue_tools'], ['codex'])
        self.assertEqual(rep['summary']['active_tools'], ['codex', 'antigravity'])
        self.assertEqual(rep['summary']['expiring_24h_tools'], ['codex'])
        self.assertEqual(rep['summary']['expired_tools'], ['claude'])
        self.assertEqual(rep['summary']['expired_only_tools'], ['claude'])
        self.assertEqual(set(rep['summary']['ungranted_tools']), {'gemini', 'deepseek-harness', 'workbuddy'})
        self.assertEqual(rep['summary']['deliveries'], 1)
        # All tools expose consistent integer grant counters even when ungranted.
        self.assertEqual(rep['agents']['workbuddy']['active'], 0)
        self.assertEqual(rep['agents']['workbuddy']['expired'], 0)
        self.assertIn('24h 内到期', rep['grants']['summary'])
        self.assertTrue(any('revoke-grant' in s for s in rep['grants']['suggestions']))
        self.assertTrue(any('损坏或异常' in s for s in rep['grants']['suggestions']))
        self.assertTrue(any('24 小时内到期' in s for s in rep['grants']['suggestions']))

        # Proposal filter: matched vs unmatched, zero sensitive leakage.
        hit = doctor.agents_report(self.vault, proposal=pid, now_ts=now)
        self.assertTrue(hit['proposal_filter']['matched'])
        self.assertEqual(hit['deliveries'][0]['coverage'], 'full')
        miss = doctor.agents_report(self.vault, proposal='p_' + '9' * 32, now_ts=now)
        self.assertFalse(miss['proposal_filter']['matched'])
        self.assertEqual(miss['deliveries'], [])
        for secret in ('SECRET_PROPOSAL_BODY', 'secret_scope', 'h_codex', 'g_codex'):
            self.assertNotIn(secret, dump(rep))
            self.assertNotIn(secret, dump(hit))

        # Corrupt agent-activity.json still preserves per-tool grant stats without faking 0 outstanding.
        (self.vault / 'Workspace/agent-activity.json').write_text('{"agents": broken')
        broken_rep = doctor.agents_report(self.vault, proposal=pid, now_ts=now)
        self.assertEqual(broken_rep['status'], 'invalid')
        self.assertIsNone(broken_rep['summary']['outstanding'])
        self.assertIsNone(broken_rep['summary']['overdue'])
        self.assertEqual(broken_rep['agents']['codex']['active'], 1)
        self.assertEqual(broken_rep['agents']['claude']['expired'], 1)
        self.assertFalse(broken_rep['proposal_filter']['matched'])

    def test_hosts_check_classifies_instruction_hook_credential_and_dangling_symlink(self):
        # Claude: valid MCP, malformed CLAUDE.md markers -> instruction invalid (not mislabeled as mcp).
        (self.fake_home / '.claude').mkdir(mode=0o700)
        (self.fake_home / '.claude/CLAUDE.md').write_text(hosts.END + '\nkeep\n' + hosts.START)
        cred_claude = self.fake_run / 'claude/whyweft.key'
        cred_claude.parent.mkdir(parents=True, mode=0o700)
        cred_claude.write_text('{}')
        (self.fake_home / '.claude.json').write_text(dump({'mcpServers': {'whyweft': hosts.bridge.mcp_server(cred_claude)}}))

        # Antigravity: symlinked credential -> invalid-credential (never ok).
        (self.fake_home / '.gemini/config').mkdir(parents=True, mode=0o700)
        (self.fake_home / '.gemini/GEMINI.md').write_text(hosts.managed_block('antigravity') + '\n')
        (self.fake_home / '.gemini/config/mcp_config.json').write_text('{}')
        ag_cred_dir = self.fake_run / 'antigravity'
        ag_cred_dir.mkdir(parents=True, mode=0o700)
        (ag_cred_dir / 'whyweft.key').symlink_to(cred_claude)

        # WorkBuddy: dangling symlink mcp.json -> error (never silently skipped as ok).
        (self.fake_home / '.workbuddy/user-one-personal').mkdir(parents=True, mode=0o700)
        (self.fake_home / '.workbuddy/mcp.json').symlink_to(self.root / 'nonexistent_secret_target.json')

        report = doctor.run(self.vault)
        checks = self._by_name(report)
        self.assertEqual(checks['hosts']['status'], 'error')
        self.assertEqual(checks['hosts']['details']['counts']['invalid'], 3)
        by_host = checks['hosts']['details']['hosts']
        self.assertEqual(by_host['claude']['instruction'], 'invalid-config')
        self.assertEqual(by_host['claude']['reason'], 'invalid-instruction')
        self.assertNotEqual(by_host['claude']['mcp'], 'invalid-config')
        self.assertEqual(by_host['antigravity']['reason'], 'invalid-credential')
        self.assertEqual(by_host['workbuddy']['status'], 'invalid-config')
        self.assertNotIn('nonexistent_secret_target', dump(report))
        self.assertNotIn(str(self.fake_home), dump(report))

        # Fix CLAUDE.md and corrupt ~/.claude/settings.json -> hook invalid-config triggers error.
        (self.fake_home / '.claude/CLAUDE.md').write_text(hosts.managed_block('claude') + '\n')
        (self.fake_home / '.claude/settings.json').write_text('{broken-hook-json')
        report2 = doctor.run(self.vault)
        claude_host = self._by_name(report2)['hosts']['details']['hosts']['claude']
        self.assertEqual(claude_host['hook'], 'invalid-config')
        self.assertEqual(claude_host['status'], 'invalid-config')

        # Non-UTF-8 CLAUDE.md classifies as invalid-instruction rather than MCP error.
        (self.fake_home / '.claude/settings.json').unlink()
        (self.fake_home / '.claude/CLAUDE.md').write_bytes(b'\xff\xfeinvalid')
        report3 = doctor.run(self.vault)
        claude_bad_enc = self._by_name(report3)['hosts']['details']['hosts']['claude']
        self.assertEqual(claude_bad_enc['instruction'], 'invalid-config')
        self.assertEqual(claude_bad_enc['reason'], 'invalid-instruction')

        # DeepSeek Harness non-executable CLI is flagged invalid (never ok); drifted CLI reports drift_fields.
        (self.fake_home / '.dsh').mkdir(mode=0o700)
        (self.fake_home / '.dsh/AGENTS.md').write_text(hosts.managed_block('deepseek-harness') + '\n')
        dsh_dir = self.fake_run / 'deepseek-harness'
        dsh_dir.mkdir(parents=True, mode=0o700)
        (dsh_dir / 'whyweft.key').write_text('{}')
        dsh_cli = dsh_dir / 'whyweft'
        dsh_cli.write_text('#!/bin/sh\nPYTHONPATH="/stale/path" exec python3 -m whyweft "$@"\n')
        dsh_cli.chmod(0o600)
        report4 = doctor.run(self.vault)
        dsh_noexec = self._by_name(report4)['hosts']['details']['hosts']['deepseek-harness']
        self.assertEqual(dsh_noexec['cli'], 'not-executable')
        self.assertEqual(dsh_noexec['status'], 'invalid-config')
        dsh_cli.chmod(0o700)
        report5 = doctor.run(self.vault)
        dsh_drifted = self._by_name(report5)['hosts']['details']['hosts']['deepseek-harness']
        self.assertEqual(dsh_drifted['cli'], 'drift')
        self.assertEqual(dsh_drifted['status'], 'drift')
        self.assertEqual(dsh_drifted['drift_fields'], ['PYTHONPATH'])

        # Non-regular search.json directory and oversized projects.json never crash doctor.run().
        marker = self.vault / 'Workspace/search.json'
        if marker.exists():
            marker.unlink()
        marker.mkdir()
        (self.vault / 'Workspace/projects.json').write_text('{"' + 'a' * (doctor._MAX_DIAG_JSON_BYTES + 16) + '":"x"}')
        report6 = doctor.run(self.vault)
        checks6 = self._by_name(report6)
        self.assertEqual(checks6['index']['status'], 'warn')
        self.assertFalse(checks6['index']['details']['marker_valid'])
        self.assertEqual(checks6['projects']['status'], 'error')
        self.assertFalse(checks6['projects']['details']['valid'])


if __name__ == '__main__':
    unittest.main()
