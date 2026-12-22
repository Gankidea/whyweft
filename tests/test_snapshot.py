"""Stable, redacted doctor snapshots."""
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from whyweft import doctor, hosts
from whyweft.common import artifact_digest, dump


class SnapshotTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.home = self.root / 'home'
        self.home.mkdir(mode=0o700)
        self.enterContext(patch.multiple(hosts, HOME=self.home, RUN=self.home / '.whyweft-run'))
        self.vault = self.root / 'vault'
        workspace = self.vault / 'Workspace'
        (workspace / 'vcs').mkdir(parents=True)
        self.base = datetime(2026, 1, 1, tzinfo=timezone.utc)
        (workspace / 'vcs/state.json').write_text(dump({
            'main': 'secret-main', 'device': 'secret-device', 'url': 'secret-url',
        }))
        (workspace / 'last-sync.json').write_text(dump({
            'main': 'secret-main', 'at': self.base.isoformat(),
        }))

    def report(self, hours):
        return doctor.run(self.vault, now_utc=self.base + timedelta(hours=hours))

    def test_clock_and_redacted_fields_do_not_affect_digest(self):
        first, later = self.report(1), self.report(2)
        checks = {c['name']: c for c in later['checks']}
        self.assertNotEqual(first['checked_at'], later['checked_at'])
        self.assertEqual(checks['sync']['details']['remaining_seconds'], 22 * 3600)
        checks['git']['details']['verify_issue'] = 'secret-path'
        checks['hosts']['details']['counts']['secret-host'] = 1
        checks['toolchain']['details']['git']['version'] = 'secret-banner'
        checks['projects']['details']['secret-project'] = 1
        later['suggestions'].append('secret-tip')
        snap = doctor.snapshot(later)
        self.assertEqual(snap, doctor.snapshot(first))
        self.assertNotIn('secret', dump(snap))
        self.assertEqual(set(snap), {
            'version', 'protocol_version', 'read_only', 'status', 'counts', 'checks', 'digest',
        })
        for key in ('version', 'protocol_version', 'read_only', 'status', 'counts'):
            self.assertEqual(snap[key], first[key])
        self.assertEqual([(c['name'], c['status']) for c in snap['checks']],
                         [(c['name'], c['status']) for c in first['checks']])
        for item in snap['checks']:
            self.assertLessEqual(set(item), {'name', 'status', 'counts'})
        digest = snap.pop('digest')
        self.assertEqual(digest, artifact_digest('diagnostics', snap))

    def test_lock_names_are_reduced_to_counts(self):
        report = self.report(1)
        details = next(c['details'] for c in report['checks'] if c['name'] == 'git')
        details['lock_files'] = ['secret-ref.lock']
        snap = doctor.snapshot(report)
        git = next(c for c in snap['checks'] if c['name'] == 'git')
        self.assertEqual(git['counts'], {'lock_files': 1, 'unflushed_queue': 0})
        self.assertNotIn('secret', dump(snap))
        details['lock_files'] = ['other.lock']
        self.assertEqual(snap, doctor.snapshot(report))

    def test_status_and_count_changes_affect_digest(self):
        initial = doctor.snapshot(self.report(1))
        warning = doctor.snapshot(self.report(21))
        self.assertNotEqual(initial['digest'], warning['digest'])
        grants = self.vault / 'Workspace/grants'
        grants.mkdir(mode=0o700)
        for count in (1, 2):
            (grants / f'secret-{count}.json').write_text('{}')
            snap = doctor.snapshot(self.report(1))
            check = next(c for c in snap['checks'] if c['name'] == 'grants')
            self.assertEqual(check['status'], 'error')
            self.assertEqual(check['counts']['invalid'], count)
            self.assertNotEqual(initial['digest'], snap['digest'])
            initial = snap

    def test_cli_read_only_and_default_unchanged(self):
        def cli(*args):
            result = subprocess.run(
                [sys.executable, '-m', 'whyweft', '--home', str(self.vault), 'doctor', *args],
                env=dict(os.environ, HOME=str(self.home)), capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)

        def tree():
            return {p: (p.stat().st_mtime_ns, p.read_bytes() if p.is_file() else None)
                    for p in self.root.rglob('*')}

        before = tree()
        full = cli()
        self.assertIn('checked_at', full)
        self.assertIn('details', full['checks'][0])
        self.assertNotIn('digest', full)
        snap = cli('--snapshot')
        self.assertEqual(snap, doctor.snapshot(full))
        self.assertEqual(snap, cli('--json', '--snapshot'))
        self.assertEqual(before, tree())
