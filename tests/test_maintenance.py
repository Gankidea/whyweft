import argparse
import hashlib
import io
import json
import os
import plistlib
import subprocess
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from whyweft import layout, maintenance as m, store, search, vcs


class TestMaintenance(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.h = self.root / 'vault'
        self.owner = self.root / 'owner'
        subprocess.run(['ssh-keygen', '-q', '-t', 'ed25519', '-f', self.owner, '-N', ''], check=True)
        env = patch.dict(os.environ, WHYWEFT_OWNER_KEY=str(self.owner))
        env.start()
        self.addCleanup(env.stop)
        layout.initialize(self.h, self.owner, 'unit')
        self.parser = argparse.ArgumentParser()
        m.commands(self.parser.add_subparsers())

    def call(self, *args):
        a = self.parser.parse_args(list(map(str, args)))
        return a.handler(self.h, a)

    def test_reconcile(self):
        today = date.fromisoformat(store.now())
        store.owner_change(self.h, 'create', 'C1',
                           dict(scope='demo', title='topic', body='claim', category='03',
                                tier='medium', sources=['s1']))
        db = store.database(self.h)
        for i in range(3):
            self.assertTrue(search.mark(db, 'demo', 'C1', 1, f't{i}',
                                        today=(today-timedelta(days=i)).isoformat()))
        head = vcs.head(self.h)
        result = m._daily(self.h, today)
        report = self.h / '00_收件箱' / result['report']
        self.assertIn('独立证据', report.read_text())
        self.assertEqual(result['new'], 0)
        store.submit(self.h, 'codex', 'demo', dict(task='task', stage='decision',
                                                title='topic', body='sample text'))
        late = m._daily(self.h, today)
        self.assertEqual(late['new'], 1)
        self.assertEqual(late['urgent'], 1)
        self.assertEqual(late, m._daily(self.h, today))
        self.assertNotIn('sample text', report.read_text())
        self.assertEqual(len(list(report.parent.glob('*.md'))), 1)
        next_day = m._daily(self.h, today + timedelta(days=45))
        self.assertEqual(next_day['new'], 0)
        self.assertEqual(next_day['urgent'], 2)
        self.assertIn('待审至少七天', (report.parent / next_day['report']).read_text())
        self.assertEqual(vcs.head(self.h), head)

    def test_missing_usage_and_expired_dependencies(self):
        day = date(2026, 12, 1)
        valid = dict(scope='a', category='03', tier='medium', revision=1,
                     status='active', depends_on=[])
        cards = dict(expired=dict(valid, valid_until='2026-12-01'),
                     child=dict(valid, depends_on=['expired@1']), quiet=valid)
        urgent, routine, quiet = m._review(cards, {}, {}, day, {}, False, {'quiet@1':'2026-10-01'})
        self.assertEqual({x['id'] for x in urgent}, {'expired', 'child'})
        self.assertEqual(routine, [])
        self.assertFalse(quiet)
        _, routine, _ = m._review(cards, {}, {}, day, {}, True, {'quiet@1':'2026-10-01'})
        self.assertEqual([x['id'] for x in routine], ['quiet'])

    def test_asset(self):
        external = self.root / 'document'
        external.write_text('a')
        self.assertEqual(self.call('check-asset', 'item')['status'], 'unmapped')
        self.assertFalse((self.h / 'Workspace/links').exists())
        self.call('link-asset', 'item', external)
        self.assertEqual((self.h / 'Workspace/links').stat().st_mode & 0o777, 0o700)
        self.assertEqual(self.call('check-asset', 'item'), dict(id='item', status='ok'))
        external.write_text('b')
        self.assertEqual(self.call('check-asset', 'item')['status'], 'mismatch')
        with self.assertRaises(ValueError):
            self.call('link-asset', 'item', external, '--replace')
        external.unlink()
        self.assertEqual(self.call('check-asset', 'item')['status'], 'missing')
        moved = self.root / 'moved'
        moved.write_text('a')
        self.assertEqual(self.call('link-asset', 'item', moved, '--replace')['status'], 'linked')
        with self.assertRaises(ValueError):
            self.call('link-asset', 'secret', self.h/'Workspace/vcs/device')
        vcs.verify(self.h)

    def test_scheduler(self):
        self.assertEqual(m._window(datetime.fromisoformat('2026-12-10T15:29:00Z')), date(2026, 12, 9))
        self.assertEqual(m._window(datetime.fromisoformat('2026-12-10T15:30:00Z')), date(2026, 12, 10))
        plist = self.call('schedule', '--leader')
        self.assertFalse(plist['installed'])
        cfg = plistlib.loads(Path(plist['plist']).read_bytes())
        self.assertEqual(cfg['ProgramArguments'][-2:], ['tick', '--leader'])
        self.assertEqual(cfg['StartInterval'], 300)
        self.assertNotIn('daily', self.call('tick'))
        self.assertIn('daily', self.call('tick', '--leader'))
        self.assertNotIn('daily', self.call('tick', '--leader'))

    def test_resume_interrupted_report(self):
        today = date.fromisoformat(store.now())
        store.submit(self.h, 'codex', 'demo',
                     dict(task='check', stage='test', title='topic', body='sample'))
        def fail_state(path, content):
            if path.name == 'daily.json':
                raise OSError('simulated crash')
            return original(path, content)
        original = m.atomic
        with patch.object(m, 'atomic', side_effect=fail_state), self.assertRaises(OSError):
            m._daily(self.h, today)
        self.assertFalse((self.h/'Workspace/daily.json').exists())
        self.assertEqual(m._daily(self.h, today)['new'], 1)
        self.assertEqual(len(list((self.h/'00_收件箱').glob('*.md'))), 1)

    def test_local_staging_counts_only(self):
        from whyweft import weave
        weave._save(self.h, dict(batch='batch1', state='open', inputs={
            'one': {'cards': [dict(scope='x', subject='secret_topic', body='private_body',
                                   created_at='2026-01-01', sources=[])]}}))
        result = self.call('daily')
        text = (self.h/'00_收件箱'/result['report']).read_text()
        self.assertIn('候选 1 条', text)
        self.assertNotIn('secret_topic', text)
        self.assertNotIn('private_body', text)

    def test_local_catalog_separates_scopes_and_omits_sensitive_or_unapproved_content(self):
        store.owner_change(self.h, 'profile', 'intro', 'private profile')
        for scope in ['global', 'demo']:
            store.owner_change(self.h, 'create', 'c_'+scope,
                               dict(scope=scope, category='05', title='title_'+scope, body='body'))
        store.submit(self.h, 'codex', 'demo',
                     dict(task='check', stage='test', title='pending title', body='pending content'))
        self.call('daily')
        catalog = self.h/'记忆目录.md'
        text = catalog.read_text()
        self.assertIn('title_global', text)
        self.assertIn('title_demo', text)
        self.assertIn('【demo·方法】title_demo', text)
        self.assertNotIn('private profile', text)
        self.assertNotIn('pending title', text)
        self.assertNotIn('body', text)
        self.assertEqual(text.count('](Brain/'), 2)
        store.owner_change(self.h, 'withdraw', 'c_demo')
        self.call('daily')
        self.assertNotIn('title_demo', catalog.read_text())
        catalog.write_text('owner notes')
        self.call('daily')
        self.assertEqual(catalog.read_text(), 'owner notes')

    def _old_copy(self, rel, version='v2', body='old\n'):
        root = self.h / '记忆'
        page = root / rel
        layout.ensure_private_sub(self.h, page.parent.relative_to(self.h))
        name = f'{page.parent.name}/{page.name}' if version == 'v1' else rel
        digest = hashlib.sha256((name + '\0' + body).encode()).hexdigest()
        page.write_text(f'<!-- Whyweft reading {version} {digest} -->\n' + body)
        page.chmod(0o600)
        return page

    def test_library_preview_never_writes_or_refreshes_copies(self):
        store.owner_change(self.h, 'profile', 'intro', 'private profile')
        store.owner_change(self.h, 'create', 'sample', dict(
            scope='demo', category='21', title='回调核验', body='首行', subject='demo/callback'))
        store.submit(self.h, 'codex', 'demo', dict(task='test', stage='test',
                                                   title='pending', body='unreviewed'))
        store.flush(self.h)
        (self.h / 'Workspace/vcs/checked.json').unlink(missing_ok=True)
        index = self._old_copy('README.md')
        def state():
            return {p: (p.stat().st_mtime_ns, p.stat().st_size) for p in self.h.rglob('*')}
        before = state()
        listing = self.call('library')
        self.assertTrue(listing['read_only'])
        self.assertEqual(listing['cards'], 1)
        self.assertEqual(state(), before)
        for forbidden in ('private profile', 'pending', 'unreviewed', '首行'):
            self.assertNotIn(forbidden, str(listing))
        store.owner_change(self.h, 'edit', 'sample', dict(category='03', title='决策'))
        self.assertNotIn('library', self.call('tick'))
        self.assertEqual(self.call('library')['originals'][0]['revision'], 2)
        store.owner_change(self.h, 'withdraw', 'sample')
        self.assertNotIn('library', self.call('daily'))
        self.assertEqual(self.call('library')['cards'], 0)
        self.assertEqual(index.stat().st_mtime_ns, before[index][0])
        self.assertEqual(list(index.parent.iterdir()), [index])
        self.assertNotIn('(记忆/', (self.h/'记忆目录.md').read_text())

    def test_library_retirement_checks_access_and_exact_reviewed_files(self):
        store.owner_change(self.h, 'create', 'memo', dict(scope='demo', category='05', title='旧', body='原稿'))
        head = vcs.head(self.h)
        root = self.h / '记忆'
        page = self._old_copy('04_知识/2026-01-01_旧__memo.md', 'v1')
        self._old_copy('原件迁移预览.md', 'v1')
        self._old_copy('global/01_决策/2026-01-01_旧__g.md')
        self._old_copy('projects/demo/03_方法/2026-01-01_旧__memo.md')
        info = self.call('library')
        self.assertEqual(len(info['managed']), 4)
        with patch('whyweft.api.check_read_access', side_effect=ValueError('expired')):
            with self.assertRaises(ValueError):
                self.call('library', '--retire', info['retire_digest'])
        self.assertTrue(page.exists())
        self._old_copy('README.md')
        with self.assertRaisesRegex(ValueError, 'Review library'):
            self.call('library', '--retire', info['retire_digest'])
        self.assertTrue(page.exists())
        confirmed = self.call('library')['retire_digest']
        result = self.call('library', '--retire', confirmed)
        self.assertEqual(result['removed'], 5)
        self.assertFalse(root.exists())
        self.assertIsNone(self.call('library')['retire_digest'])
        self.assertEqual(vcs.head(self.h), head)
        vcs.verify(self.h)

    def test_library_retries_interrupted_retirement_after_new_preview(self):
        first = self._old_copy('README.md')
        last = self._old_copy('原件迁移预览.md')
        approved = self.call('library')['retire_digest']
        unlink = os.unlink
        def fail_once(name, **kwargs):
            if name == last.name:
                raise OSError('interrupted')
            return unlink(name, **kwargs)
        with patch.object(os, 'unlink', fail_once), self.assertRaises(OSError):
            self.call('library', '--retire', approved)
        self.assertFalse(first.exists())
        self.assertTrue(last.exists())
        with self.assertRaises(ValueError):
            self.call('library', '--retire', approved)
        self.call('library', '--retire', self.call('library')['retire_digest'])
        self.assertFalse(last.parent.exists())

    def test_library_protects_local_notes_links_and_edited_pages(self):
        old = self._old_copy('README.md')
        page = self._old_copy('global/01_决策/2026-01-01_测试__note.md')
        reviewed = self.call('library')['retire_digest']
        page.write_text(page.read_text() + 'owner note')
        with self.assertRaises(ValueError):
            self.call('library', '--retire', reviewed)
        self.assertTrue(old.exists())
        root = self.h / '记忆'
        note = root / 'custom.md'
        note.write_text('custom')
        linked = self._old_copy('原件迁移预览.md')
        (self.root / 'linked').hardlink_to(linked)
        (root / 'projects').symlink_to(self.root)
        unknown = self._old_copy('notes/01_决策/2026-01-01_自写__personal.md')
        info = self.call('library')
        self.assertEqual(info['managed'], ['README.md'])
        self.assertCountEqual(info['preserved'], [
            'notes', 'projects', '原件迁移预览.md', 'custom.md', page.relative_to(root).as_posix()])
        self.call('library', '--retire', info['retire_digest'])
        self.assertTrue(page.read_text().endswith('owner note'))
        self.assertEqual(note.read_text(), 'custom')
        self.assertTrue((root / 'projects').is_symlink())
        self.assertTrue(unknown.exists())
        self.assertTrue(linked.exists())

    def test_library_flags_expired_and_invalid_dependencies_for_owner(self):
        data = dict(scope='demo', category='21', title='原因', body='内容')
        store.owner_change(self.h, 'create', 'parent', data)
        store.owner_change(self.h, 'create', 'child', dict(data, title='后果', depends_on=['parent@1']))
        self.assertEqual(self.call('library')['cards'], 2)
        store.owner_change(self.h, 'edit', 'parent', dict(valid_until='2001-01-01'))
        self.assertEqual(self.call('library')['review'], 2)
        self.assertTrue(all(row['review'] for row in self.call('library')['originals']))
        self.assertFalse((self.h / '记忆').exists())

    def test_guarded_revision_inherits_unspecified_metadata_and_retry(self):
        data = dict(scope='demo', category='21', subject='demo/flow', tier='long',
                    title='流程', body='第一版', tags=['标签'], section='工程实践',
                    valid_until='2099-01-01', sources=['用例 A'])
        store.owner_change(self.h, 'create', 'parent', dict(data, subject='demo/base'))
        store.owner_change(self.h, 'create', 'child', dict(data, depends_on=['parent@1']))
        db = store.database(self.h)
        event = dict(task='update', stage='delivery', title='流程变更', subject='demo/flow',
                     target='child', base=1, body='第二版', event_key='delta', section='工程实践')
        pid = store.submit(self.h, 'codex', 'demo', event, db=db)['id']
        self.assertTrue(store.submit(self.h, 'codex', 'demo', event, db=db)['duplicate'])
        store.decide(self.h, pid, 'approve')
        card = store.records(self.h)[0]['child']
        self.assertEqual(card['depends_on'], ['parent@1'])
        for key in ('sources', 'tier', 'tags', 'section', 'category', 'valid_until'):
            self.assertEqual(card[key], data[key])
        self.assertTrue(store.submit(self.h, 'codex', 'demo', event, db=db)['duplicate'])

    def test_encrypted_bundle(self):
        if not subprocess.check_output(['openssl', 'version']).startswith(b'OpenSSL '):
            self.skipTest('OpenSSL with AES-GCM CMS required')
        cert, key = self.root / 'test.crt', self.root / 'test.key'
        subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1',
                        '-subj', '/CN=localtest', '-keyout', key, '-out', cert],
                       check=True, stderr=subprocess.DEVNULL)
        (self.h/'Private/test.txt').write_text('test_private')
        vcs.append(self.h, dict(id='first', tool='codex', body='test_signed'))
        result = self.call('backup', cert)
        encrypted = self.h / 'Backups' / result['backup']
        self.assertTrue(encrypted.is_file())
        bundle = self.root / 'safe.bundle'
        subprocess.run(['openssl', 'cms', '-decrypt', '-binary', '-inform', 'DER', '-in', encrypted,
                        '-recip', cert, '-inkey', key, '-out', bundle], check=True)
        repo = self.root / 'restored.git'
        subprocess.run(['git', 'clone', '--bare', '-q', bundle, repo], check=True)
        self.assertEqual(subprocess.check_output(['git', '-C', repo, 'rev-parse',
                                                  'main']).decode().strip(), vcs.head(self.h))
        self.assertIn(b'test_signed', subprocess.check_output(
            ['git', '-C', repo, 'show', 'agent/codex:proposals/first.json']))
        files = subprocess.check_output(['git', '-C', repo, 'ls-tree', '-r', 'main'])
        self.assertNotIn(b'Private/', files)
        self.assertNotIn(b'Workspace/', files)
        with self.assertRaises(ValueError):
            self.call('backup', key)
        self.assertEqual(len(list((self.h / 'Backups').iterdir())), 1)

    def test_backup_failure_preserves_subprocess_error_and_cleans_temp_artifacts(self):
        cert = self.root / 'dummy.crt'
        cert.write_text('dummy-cert')

        def make_proc(rc, stderr_bytes):
            class FakeProc:
                def __init__(self):
                    self.stdout = io.BytesIO(b'bundle-bytes')
                    self.stderr = io.BytesIO(stderr_bytes)
                    self._rc = None

                def __enter__(self):
                    return self

                def __exit__(self, *exc):
                    return False

                def wait(self, timeout=None):
                    self._rc = rc
                    return rc

                def poll(self):
                    return self._rc

                def kill(self):
                    self._rc = -9

            return FakeProc()

        real_run = subprocess.run
        real_popen = subprocess.Popen

        def only_openssl(handler):
            def wrapped(cmd, *a, **kw):
                if cmd and cmd[0] == 'openssl':
                    return handler(cmd, *a, **kw)
                return real_run(cmd, *a, **kw)
            return wrapped

        def only_bundle_popen(rc, stderr_bytes):
            def wrapped(cmd, *a, **kw):
                if cmd and 'bundle' in cmd:
                    return make_proc(rc, stderr_bytes)
                return real_popen(cmd, *a, **kw)
            return wrapped

        # 1. OpenSSL fails without creating output file: must surface openssl stderr, never FileNotFoundError.
        with patch.object(subprocess, 'Popen', side_effect=only_bundle_popen(-13, b'')), \
                patch.object(subprocess, 'run', side_effect=only_openssl(
                    lambda cmd, *a, **kw: subprocess.CompletedProcess(
                        cmd, 2, b'', b'cms: invalid recipient certificate\n'))):
            with self.assertRaisesRegex(ValueError, 'openssl cms exited 2.*invalid recipient certificate'):
                m._backup(self.h, cert)
        self.assertEqual(list((self.h / 'Backups').iterdir()), [])

        # 2. git bundle fails while openssl creates partial output: must surface git error and clean temp file.
        def write_partial(cmd, *a, **kw):
            out_idx = cmd.index('-out') + 1
            Path(cmd[out_idx]).write_bytes(b'partial-garbage')
            return subprocess.CompletedProcess(cmd, 0, b'', b'')

        with patch.object(subprocess, 'Popen', side_effect=only_bundle_popen(128, b'fatal: bad object main\n')), \
                patch.object(subprocess, 'run', side_effect=only_openssl(write_partial)):
            with self.assertRaisesRegex(ValueError, 'git bundle exited 128.*bad object main'):
                m._backup(self.h, cert)
        self.assertEqual(list((self.h / 'Backups').iterdir()), [])

        # 3. Both exit 0 yet output file missing: clear ValueError, never FileNotFoundError.
        with patch.object(subprocess, 'Popen', side_effect=only_bundle_popen(0, b'')), \
                patch.object(subprocess, 'run', side_effect=only_openssl(
                    lambda cmd, *a, **kw: subprocess.CompletedProcess(cmd, 0, b'', b''))):
            with self.assertRaisesRegex(ValueError, 'empty or missing output'):
                m._backup(self.h, cert)
        self.assertEqual(list((self.h / 'Backups').iterdir()), [])

    def test_daily_reuses_single_snapshot_even_on_cold_index(self):
        today = date.fromisoformat(store.now())
        store.owner_change(self.h, 'create', 'snap_card',
                           dict(scope='demo', title='单快照卡片', body='验证日结单次快照一致性', category='03'))
        store.submit(self.h, 'codex', 'demo',
                     dict(task='daily_snap', stage='test', title='待审提案', body='提案正文'))
        for name in ('search.sqlite', 'search.json', 'search.hashes', 'search.base.json'):
            (self.h / 'Workspace' / name).unlink(missing_ok=True)

        counts = {'snapshot': 0, 'records': 0, 'envelopes': 0, 'verify': 0}
        real_snapshot = store.snapshot
        real_records = store.records
        real_envelopes = vcs.envelopes
        real_verify = vcs.verify

        def count_snapshot(*a, **kw):
            counts['snapshot'] += 1
            return real_snapshot(*a, **kw)

        def count_records(*a, **kw):
            counts['records'] += 1
            return real_records(*a, **kw)

        def count_envelopes(*a, **kw):
            counts['envelopes'] += 1
            return real_envelopes(*a, **kw)

        def count_verify(*a, **kw):
            counts['verify'] += 1
            return real_verify(*a, **kw)

        with patch.object(store, 'snapshot', side_effect=count_snapshot), \
                patch.object(store, 'records', side_effect=count_records), \
                patch.object(vcs, 'envelopes', side_effect=count_envelopes), \
                patch.object(vcs, 'verify', side_effect=count_verify):
            res = m._daily(self.h, today)

        self.assertEqual(counts, {'snapshot': 1, 'records': 1, 'envelopes': 1, 'verify': 1})
        self.assertEqual(res['new'], 1)
        self.assertTrue((self.h / 'Workspace/search.sqlite').is_file())
        self.assertTrue((self.h / 'Workspace/search.base.json').is_file())
        self.assertIn('单快照卡片', (self.h / '记忆目录.md').read_text())
        report_text = (self.h / '00_收件箱' / res['report']).read_text()
        self.assertIn(f'主线 `{vcs.head(self.h)}`', report_text)
        # Subsequent database() call hits the freshly written index with zero Brain scan.
        with patch.object(store, 'records', side_effect=AssertionError('Index should already be warm')):
            self.assertEqual(store.database(self.h), self.h / 'Workspace/search.sqlite')

    def test_verify_backup_valid_tampered_wrong_key_and_no_plaintext_leftover(self):
        if not subprocess.check_output(['openssl', 'version']).startswith(b'OpenSSL '):
            self.skipTest('OpenSSL with AES-GCM CMS required')
        cert1, key1 = self.root / 'r1.crt', self.root / 'r1.key'
        cert2, key2 = self.root / 'r2.crt', self.root / 'r2.key'
        for cert, key, cn in ((cert1, key1, '/CN=r1'), (cert2, key2, '/CN=r2')):
            subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1',
                            '-subj', cn, '-keyout', key, '-out', cert],
                           check=True, stderr=subprocess.DEVNULL)
        vcs.append(self.h, dict(id='verify_evt', tool='codex', body='signed_payload'))
        backup_res = self.call('backup', cert1)
        encrypted = self.h / 'Backups' / backup_res['backup']

        verify_tmp = self.root / 'verify_tmp'
        verify_tmp.mkdir(mode=0o700)
        with patch.dict(os.environ, TMPDIR=str(verify_tmp)):
            # 1. Valid backup passes verification (with --key alone and with optional --cert).
            res = self.call('verify-backup', encrypted, '--key', key1)
            self.assertTrue(res['verified'])
            self.assertTrue(res['recoverable'])
            self.assertEqual(res['main'], vcs.head(self.h))
            self.assertIn('refs/heads/main', res['refs'])
            self.assertIn('refs/heads/agent/codex', res['refs'])
            self.assertEqual(res['ref_count'], len(res['refs']))
            self.assertGreater(res['bundle_bytes'], 0)
            self.assertGreater(res['encrypted_bytes'], 0)
            self.assertEqual(list(verify_tmp.iterdir()), [])

            res_with_cert = self.call('verify-backup', encrypted, '--key', key1, '--cert', cert1)
            self.assertTrue(res_with_cert['verified'])
            self.assertEqual(list(verify_tmp.iterdir()), [])

            # 1b. CLI offline verification works even when --home does not exist and never creates it.
            offline_home = self.root / 'offline_nonexistent_home'
            cli_proc = subprocess.run(
                [sys.executable, '-m', 'whyweft', '--home', str(offline_home),
                 'verify-backup', str(encrypted), '--key', str(key1)],
                capture_output=True, text=True, timeout=60,
            )
            self.assertEqual(cli_proc.returncode, 0, cli_proc.stderr)
            cli_res = json.loads(cli_proc.stdout)
            self.assertTrue(cli_res['verified'])
            self.assertTrue(cli_res['recoverable'])
            self.assertFalse(offline_home.exists())
            self.assertEqual(list(verify_tmp.iterdir()), [])

            # 2. Wrong private key fails cleanly and leaves no temp plaintext.
            with self.assertRaisesRegex(ValueError, 'openssl cms exited'):
                self.call('verify-backup', encrypted, '--key', key2)
            self.assertEqual(list(verify_tmp.iterdir()), [])

            # 3. Tampered ciphertext fails CMS decryption and leaves no temp plaintext.
            tampered = self.root / 'tampered.bundle.cms'
            raw = bytearray(encrypted.read_bytes())
            raw[len(raw) // 2] ^= 0xFF
            tampered.write_bytes(bytes(raw))
            with self.assertRaisesRegex(ValueError, 'openssl cms exited'):
                self.call('verify-backup', tampered, '--key', key1)
            self.assertEqual(list(verify_tmp.iterdir()), [])

            # 4. Valid CMS wrapping non-bundle bytes fails git bundle verify and cleans temp plaintext.
            bad_plain = self.root / 'bad.plain'
            bad_plain.write_bytes(b'not a valid git bundle payload')
            bad_cms = self.root / 'bad_bundle.cms'
            subprocess.run(['openssl', 'cms', '-encrypt', '-binary', '-outform', 'DER',
                            '-aes-256-gcm', '-in', bad_plain, '-out', bad_cms, cert1], check=True)
            with self.assertRaisesRegex(ValueError, 'git bundle verify exited'):
                self.call('verify-backup', bad_cms, '--key', key1)
            self.assertEqual(list(verify_tmp.iterdir()), [])

            # 5. Symlinked key or key inside vault is rejected.
            key_link = self.root / 'key_link.pem'
            key_link.symlink_to(key1)
            with self.assertRaisesRegex(ValueError, 'symbolic link'):
                self.call('verify-backup', encrypted, '--key', key_link)
            vault_key = self.h / 'Workspace/leaked.key'
            vault_key.write_text(key1.read_text())
            with self.assertRaisesRegex(ValueError, 'outside the vault'):
                self.call('verify-backup', encrypted, '--key', vault_key)
            self.assertEqual(list(verify_tmp.iterdir()), [])

    def test_verify_backup_empty_truncated_pack_and_symlink_guards(self):
        cert, key = self.root / 'v_cert.crt', self.root / 'v_key.key'
        subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1',
                        '-subj', '/CN=verify-edge', '-keyout', key, '-out', cert],
                       check=True, stderr=subprocess.DEVNULL)
        # 1. Symlinked recipient cert is rejected by backup.
        cert_link = self.root / 'cert_link.crt'
        cert_link.symlink_to(cert)
        with self.assertRaisesRegex(ValueError, 'symbolic link'):
            self.call('backup', cert_link)

        # Create a real encrypted backup and also a raw Git bundle to craft corrupted/truncated pack payloads.
        backup_res = self.call('backup', cert)
        encrypted = self.h / 'Backups' / backup_res['backup']
        raw_bundle = self.root / 'raw.bundle'
        subprocess.run(['git', '-C', str(self.h / 'Brain'), 'bundle', 'create', '-q', str(raw_bundle), 'refs/heads/main'],
                       check=True)
        raw_bytes = raw_bundle.read_bytes()

        verify_tmp = self.root / 'verify_edge_tmp'
        verify_tmp.mkdir(mode=0o700)
        with patch.dict(os.environ, TMPDIR=str(verify_tmp)):
            # 2. Empty 0-byte encrypted backup fails immediately with clear message and zero leftover.
            empty_cms = self.root / 'empty.bundle.cms'
            empty_cms.write_bytes(b'')
            with self.assertRaisesRegex(ValueError, 'empty'):
                self.call('verify-backup', empty_cms, '--key', key)
            self.assertEqual(list(verify_tmp.iterdir()), [])

            # 3. Symlinked bundle (both valid target and dangling) is rejected cleanly.
            bundle_link = self.root / 'bundle_link.cms'
            bundle_link.symlink_to(encrypted)
            with self.assertRaisesRegex(ValueError, 'symbolic link'):
                self.call('verify-backup', bundle_link, '--key', key)
            dangling_link = self.root / 'dangling_bundle.cms'
            dangling_link.symlink_to(self.root / 'does_not_exist.cms')
            with self.assertRaisesRegex(ValueError, 'symbolic link'):
                self.call('verify-backup', dangling_link, '--key', key)
            self.assertEqual(list(verify_tmp.iterdir()), [])

            # 4. Valid CMS wrapping a Git bundle with corrupted pack checksum or truncated pack
            #    (which `git bundle verify` alone accepts) must be rejected by `git bundle unbundle`.
            corrupt_checksum = self.root / 'corrupt_checksum.bundle'
            corrupt_checksum.write_bytes(raw_bytes[:-10] + b'\x00' * 10)
            truncated_pack = self.root / 'truncated_pack.bundle'
            truncated_pack.write_bytes(raw_bytes[:len(raw_bytes) // 2])
            for label, payload in (('checksum', corrupt_checksum), ('truncated', truncated_pack)):
                cms_out = self.root / f'{label}.bundle.cms'
                subprocess.run(['openssl', 'cms', '-encrypt', '-binary', '-outform', 'DER',
                                '-aes-256-gcm', '-in', payload, '-out', cms_out, cert], check=True)
                with self.assertRaisesRegex(ValueError, 'git bundle (?:verify|unbundle) exited'):
                    self.call('verify-backup', cms_out, '--key', key)
                self.assertEqual(list(verify_tmp.iterdir()), [])
