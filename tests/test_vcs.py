import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from whyweft import vcs


class TransportTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.owner = self.root / 'owner'
        self.a, self.b = self.root / 'local', self.root / 'remote'
        self.remote = self.root / 'remote.git'
        self.pub = self.root / 'owner.pub'
        self.keygen(self.owner)
        env = patch.dict(os.environ, WHYWEFT_OWNER_KEY=str(self.owner))
        env.start()
        self.addCleanup(env.stop)
        (self.a / 'Brain').mkdir(parents=True)
        (self.a / 'Brain' / 'agent.md').write_text('routing')
        vcs.init(self.a, self.owner, 'a')
        self.e = {'tool': 'codex', 'id': 'p1', 'body': '文档'}

    def keygen(self, path):
        subprocess.run(['ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-f', path], check=True)

    def test_append(self):
        vcs.verify(self.a)
        oid = vcs.append(self.a, self.e)
        self.assertEqual(oid, vcs.append(self.a, self.e))
        second = self.e | {'id': 'p2', 'body': 'another'}
        vcs.append(self.a, second)
        self.assertEqual(list(vcs.events(self.a)), [self.e, second])
        with self.assertRaises(ValueError):
            vcs.append(self.a, self.e | {'body': 'changed'})
        self.assertEqual(vcs._git(self.a, 'branch', '--show-current').strip(), 'main')
        vcs.verify(self.a)

    def cli(self, h, *argv):
        import argparse
        p = argparse.ArgumentParser()
        vcs.commands(p.add_subparsers())
        args = p.parse_args(list(map(str,argv)))
        return args.handler(h, args)

    def pair(self):
        subprocess.run(['git', 'init', '-q', '--bare', self.remote], check=True)
        self.cli(self.a, 'remote', self.remote)
        dev = self.cli(self.b, 'device-key', 'b')
        self.cli(self.a, 'trust', 'b', dev['public_key'], '--tools', 'codex')
        vcs.sync(self.a)
        self.cli(self.b, 'join', self.remote, self.pub, vcs.head(self.a))
        self.assertEqual(vcs.head(self.a), vcs.head(self.b))
        vcs.verify(self.b)

    def test_race(self):
        self.pair()
        vcs.append(self.a, self.e)
        self.assertFalse(vcs.published(self.a, [self.e]))
        e2 = self.e | {'id': 'p2'}
        vcs.append(self.b, e2)
        vcs.sync(self.a)
        vcs.sync(self.b)
        vcs.sync(self.a)
        self.assertTrue(vcs.published(self.a, [self.e, e2]))
        self.assertEqual(list(vcs.events(self.a)), [self.e, e2])
        self.assertEqual(vcs.stamp(self.a), vcs.stamp(self.b))
        with self.assertRaises(ValueError):
            vcs.append(self.b, self.e | {'tool':'other'})

    def test_device_revoke(self):
        self.pair()
        vcs.append(self.b, self.e)
        vcs.sync(self.b)
        vcs.sync(self.a)
        vcs.append(self.b, self.e | {'id':'late'})
        vcs.sync(self.b)
        self.cli(self.a, 'revoke', 'b')
        with self.assertRaisesRegex(ValueError, 'Sync incomplete'):
            vcs.sync(self.a)
        self.cli(self.a, 'rotate', 'codex')
        vcs.sync(self.a)
        self.assertEqual(list(vcs.events(self.a)), [self.e])
        vcs.append(self.a, self.e | {'id':'p3'})
        vcs.sync(self.a)
        vcs.sync(self.b)
        with self.assertRaises(ValueError):
            vcs.append(self.b, self.e | {'id':'p4'})
        self.assertEqual([x['id'] for x in vcs.events(self.a)], ['p1', 'p3'])

    def test_no_unrelated(self):
        b = self.a / 'Brain'
        (b/'README.md').write_text('foo')
        (b/'one.md').write_text('bar')
        with self.assertRaises(ValueError):
            vcs.commit(self.a,'review',[b/'README.md'])
        with self.assertRaises(ValueError):
            vcs.commit(self.a,'review')
        (b/'one.md').unlink()
        (b/'CLAUDE.md').symlink_to(b/'README.md')
        with self.assertRaises(ValueError):
            vcs.commit(self.a,'review')
        (b/'CLAUDE.md').unlink()
        before = vcs.head(self.a)
        self.assertNotEqual(before, vcs.commit(self.a, 'review', [b/'README.md']))
        vcs.verify(self.a)

    def test_wrong_owner(self):
        fake = self.root/'fake'
        self.keygen(fake)
        (self.a/'Brain'/'README.md').write_text('impersonation')
        before = vcs.head(self.a)
        with patch.dict(os.environ, WHYWEFT_OWNER_KEY=str(fake)):
            with self.assertRaises(ValueError):
                vcs.commit(self.a,'review')
        self.assertEqual(vcs.head(self.a), before)

    def test_signed_main_rollback(self):
        self.pair()
        old = vcs.head(self.a)
        (self.a/'Brain'/'README.md').write_text('trusted')
        vcs.commit(self.a, 'review')
        vcs.sync(self.a)
        vcs.sync(self.b)
        self.assertEqual(vcs.head(self.b), vcs.head(self.a))
        subprocess.run(['git','-C',self.remote,'update-ref','refs/heads/main',old], check=True)
        with self.assertRaisesRegex(ValueError, 'rollback'):
            vcs.sync(self.b)

    def test_layout(self):
        from whyweft.layout import initialize
        h = self.root / 'Whyweft'
        initialize(h, self.owner, 'test')
        vcs.verify(h)

    def test_trust_cache_immutable_invalidates_on_main_change_and_bounded(self):
        real_run = vcs._run
        show_calls = 0

        def counting_run(args, *a, **kw):
            nonlocal show_calls
            if args and args[0] == 'git' and 'show' in args:
                show_calls += 1
            return real_run(args, *a, **kw)

        with patch.object(vcs, '_run', side_effect=counting_run):
            with vcs._TRUST_CACHE_LOCK:
                vcs._TRUST_CACHE.clear()
            first = vcs._trust(self.a)
            second = vcs._trust(self.a)
            self.assertEqual(show_calls, 1)
            self.assertEqual(first, second)
            # Mutating returned dict must never poison cached immutable entry.
            first['epoch'] = 999
            first['devices']['a']['cut'] = {'codex': '0' * 40}
            third = vcs._trust(self.a)
            self.assertEqual(show_calls, 1)
            self.assertEqual(third['epoch'], 1)
            self.assertNotIn('cut', third['devices']['a'])

        # Revoking a device advances main OID and immediately invalidates old trust.
        self.pair()
        self.cli(self.a, 'revoke', 'b')
        after_revoke = vcs._trust(self.a)
        self.assertIn('cut', after_revoke['devices']['b'])
        self.assertGreater(after_revoke['epoch'], 1)

        # Bounded cache size cap prevents unbounded memory growth.
        with patch.object(vcs, '_TRUST_CACHE_MAX', 2):
            with vcs._TRUST_CACHE_LOCK:
                vcs._TRUST_CACHE.clear()
            for i in range(4):
                (self.a / 'Brain' / 'README.md').write_text(f'rev-{i}')
                vcs.commit(self.a, f'rev {i}')
                vcs._trust(self.a)
            with vcs._TRUST_CACHE_LOCK:
                self.assertLessEqual(len(vcs._TRUST_CACHE), 2)

    def test_verify_merges_git_checks_and_rejects_bad_head_or_dirty_tree(self):
        real_run = vcs._run
        calls = []

        def counting_run(args, *a, **kw):
            calls.append(args)
            return real_run(args, *a, **kw)

        with patch.object(vcs, '_run', side_effect=counting_run):
            vcs.verify(self.a)
        self.assertEqual(len(calls), 1)
        self.assertIn('status', calls[0])

        calls.clear()
        with patch.object(vcs, '_run', side_effect=counting_run):
            vcs._base_check(self.a, vcs._state(self.a))
        self.assertEqual(len(calls), 1)
        self.assertIn('rev-parse', calls[0])

        # Dirty untracked file is rejected.
        dirty = self.a / 'Brain' / 'scratch.tmp'
        dirty.write_text('draft')
        with self.assertRaisesRegex(ValueError, 'Uncommitted'):
            vcs.verify(self.a)
        dirty.unlink()
        vcs.verify(self.a)

        # Detached HEAD at exact same main commit is rejected.
        oid = vcs.head(self.a)
        subprocess.run(['git', '-C', str(self.a / 'Brain'), 'checkout', '-q', '--detach', oid], check=True)
        with self.assertRaisesRegex(ValueError, 'Unexpected main'):
            vcs.verify(self.a)
        with self.assertRaisesRegex(ValueError, 'Unexpected main'):
            vcs._base_check(self.a, vcs._state(self.a))

        # Non-main branch at exact same commit is rejected.
        subprocess.run(['git', '-C', str(self.a / 'Brain'), 'checkout', '-q', '-b', 'other'], check=True)
        with self.assertRaisesRegex(ValueError, 'Unexpected main'):
            vcs.verify(self.a)
        subprocess.run(['git', '-C', str(self.a / 'Brain'), 'checkout', '-q', 'main'], check=True)
        vcs.verify(self.a)

    def test_checked_json_corrupt_self_heals_and_rejects_symlink(self):
        vcs.append(self.a, self.e)
        second = self.e | {'id': 'p2', 'body': 'two'}
        vcs.append(self.a, second)
        cache_path = self.a / 'Workspace' / 'vcs' / 'checked.json'
        self.assertTrue(cache_path.is_file())

        for payload in (b'{truncated', b'\xff\xfe{bad', b'[]', b'{"1/codex":"not-a-valid-oid"}'):
            cache_path.write_bytes(payload)
            self.assertEqual(list(vcs.events(self.a)), [self.e, second])
            repaired = json.loads(cache_path.read_text(encoding='utf-8'))
            self.assertIsInstance(repaired, dict)
            self.assertIn('1/codex', repaired)

        target = self.root / 'outside.json'
        target.write_text('{}', encoding='utf-8')
        cache_path.unlink()
        cache_path.symlink_to(target)
        with self.assertRaisesRegex(ValueError, 'symlink'):
            list(vcs.events(self.a))

    def test_write_rollback_error_does_not_mask_original_exception(self):
        (self.a / 'Brain' / 'README.md').write_text('trigger write')
        real_git = vcs._git

        def flaky_git(h, *args, **kwargs):
            if args and args[0] == 'update-ref':
                raise RuntimeError('primary update-ref failure')
            if args and args[0] == 'read-tree':
                raise OSError('rollback read-tree failure')
            return real_git(h, *args, **kwargs)

        with patch.object(vcs, '_git', side_effect=flaky_git):
            with self.assertRaisesRegex(RuntimeError, 'primary update-ref failure') as cm:
                vcs.commit(self.a, 'review')
        self.assertTrue(any('rollback failed: OSError' in note for note in getattr(cm.exception, '__notes__', ())))

    def test_changed_paths_and_read_blobs_at_boundaries(self):
        from whyweft import layout, store
        h = self.root / 'inc_vault'
        layout.initialize(h, self.owner, 'test')
        oid0 = vcs.head(h)
        self.assertEqual(vcs.changed_paths(h, oid0, oid0), [])

        store.owner_change(h, 'create', 'card_a', dict(
            scope='orders', subject='sub/a', title='Alpha',
            body='line1\nline2 中文多行', category='02'))
        oid1 = vcs.head(h)
        diff1 = vcs.changed_paths(h, oid0, oid1)
        self.assertIsNotNone(diff1)
        self.assertTrue(any(st == 'A' and p.endswith('__card_a.md') for st, p in diff1))
        self.assertTrue(any(st == 'A' and p.startswith('99_系统/审核记录/') for st, p in diff1))

        # Rename/move (title + category change) splits cleanly into D + A under --no-renames.
        store.owner_change(h, 'edit', 'card_a', dict(title='Beta', category='21', body='updated'))
        oid2 = vcs.head(h)
        diff2 = vcs.changed_paths(h, oid1, oid2)
        self.assertIsNotNone(diff2)
        d_paths = [p for st, p in diff2 if st == 'D' and p.endswith('__card_a.md')]
        a_paths = [p for st, p in diff2 if st == 'A' and p.endswith('__card_a.md')]
        self.assertEqual(len(d_paths), 1)
        self.assertEqual(len(a_paths), 1)

        # read_blobs_at reads multi-line UTF-8 blobs accurately and returns None on missing/invalid inputs.
        blobs = vcs.read_blobs_at(h, oid1, d_paths)
        self.assertIsNotNone(blobs)
        self.assertIn('line1\nline2 中文多行', blobs[d_paths[0]].decode('utf-8'))
        self.assertIsNone(vcs.read_blobs_at(h, oid1, ['no/such/file.md']))
        self.assertIsNone(vcs.read_blobs_at(h, 'not-an-oid', d_paths))

        # Invalid OIDs, non-ancestor reverse order, threshold overflow, and rename/copy codes return None.
        self.assertIsNone(vcs.changed_paths(h, 'bad-oid', oid1))
        self.assertIsNone(vcs.changed_paths(h, 'f' * 40, oid1))
        self.assertIsNone(vcs.changed_paths(h, oid2, oid1))
        self.assertIsNone(vcs.changed_paths(h, oid0, oid2, max_changes=1))
        with patch.object(vcs, '_git', return_value='R100\0old.md\0new.md\0'):
            with patch.object(vcs, '_ancestor', return_value=True):
                self.assertIsNone(vcs.changed_paths(h, oid1, oid2))

    def test_layout_local_hardens_0700_under_wide_umask_and_rejects_symlinks(self):
        import stat
        from whyweft import doctor, layout
        prev_umask = os.umask(0o022)
        try:
            # 1. Pre-existing wide-permission home/Workspace + fresh Private dirs are all hardened to 0o700.
            h1 = self.root / 'wide_local'
            h1.mkdir(mode=0o755)
            (h1 / 'Workspace').mkdir(mode=0o755)
            layout.local(h1)
            checked = [
                h1,
                h1 / '00_收件箱',
                h1 / 'Backups',
                h1 / 'Workspace',
                h1 / 'Workspace/First-Weave',
                h1 / 'Workspace/queue',
                h1 / 'Workspace/身份建议',
                h1 / 'Workspace/receipts',
                h1 / 'Workspace/links',
                h1 / 'Private',
                *(h1 / 'Private' / d for d in layout.PRIVATE.split()),
            ]
            for d in checked:
                info = d.lstat()
                self.assertTrue(stat.S_ISDIR(info.st_mode), str(d))
                self.assertEqual(stat.S_IMODE(info.st_mode), 0o700, str(d))

            # 2. Programmatic initialize() under wide umask passes doctor directories check cleanly.
            h2 = self.root / 'wide_init'
            layout.initialize(h2, self.owner, 'wide')
            for d in (h2, h2 / 'Brain', h2 / 'Workspace', h2 / 'Workspace/vcs', h2 / 'Private'):
                self.assertEqual(stat.S_IMODE(d.lstat().st_mode), 0o700, str(d))
            with patch.dict(os.environ, HOME=str(self.root)):
                report = doctor.run(h2)
            dir_check = next(item for item in report['checks'] if item['name'] == 'directories')
            self.assertEqual(dir_check['status'], 'ok', dir_check)

            # 3. Symlinked sensitive dir is rejected without modifying symlink target permissions.
            outside = self.root / 'outside_target'
            outside.mkdir(mode=0o755)
            os.chmod(outside, 0o755)
            h3 = self.root / 'sym_vault'
            h3.mkdir(mode=0o700)
            (h3 / 'Private').symlink_to(outside)
            with self.assertRaisesRegex(ValueError, 'Unsafe local directory'):
                layout.local(h3)
            self.assertEqual(stat.S_IMODE(outside.lstat().st_mode), 0o755)

            # 4. Foreign-owned directory is rejected before os.fchmod.
            foreign = self.root / 'foreign_dir'
            foreign.mkdir(mode=0o755)
            fake_stat = os.stat_result((stat.S_IFDIR | 0o755, 0, 0, 1, os.getuid() + 1, 0, 0, 0, 0, 0))
            with patch.object(os, 'fstat', return_value=fake_stat), \
                    patch.object(os, 'fchmod', side_effect=AssertionError('must not fchmod foreign dir')):
                with self.assertRaisesRegex(ValueError, 'Unsafe local directory'):
                    layout.ensure_private_dir(foreign)
        finally:
            os.umask(prev_umask)

class GithubGuard(unittest.TestCase):
    def test_visibility_and_pinned_id(self):
        url = 'https://github.com/example/test.git'
        good = dict(id=71, full_name='example/test', private=True, visibility='private')
        with patch.object(vcs, '_run', return_value=json.dumps(good)):
            self.assertEqual(vcs._github_guard(url), 71)
            self.assertEqual(vcs._github_guard(url, 71), 71)
            with self.assertRaises(ValueError):
                vcs._github_guard(url, 12)
        for change in [dict(private=False), dict(visibility='public'), dict(full_name='example/new')]:
            with patch.object(vcs, '_run', return_value=json.dumps(good | change)), self.assertRaises(ValueError):
                vcs._github_guard(url)
        with patch.object(vcs, '_git') as git, patch.object(vcs, '_run', return_value=json.dumps(good)):
            with self.assertRaises(ValueError):
                vcs._push(None, {'url': url, 'github_id': 99}, 'main', 'test')
            git.assert_not_called()
