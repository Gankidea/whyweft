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
