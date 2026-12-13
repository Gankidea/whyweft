"""V1.3 universal access: directory-bound scopes, global fallback, policy updates."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest

from whyweft.common import atomic, dump, read


class UniversalAccess(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.home = self.root/'w'
        self.sock = self.root/'s'
        self.clean = os.environ.copy()
        self.clean.pop('WHYWEFT_OWNER_KEY', None)
        self.owner = dict(self.clean, WHYWEFT_OWNER_KEY=str(self.root/'key'))
        subprocess.run(['ssh-keygen','-q','-t','ed25519','-N','','-f',self.root/'key'],check=True)
        with socket.socket(socket.AF_UNIX) as probe:
            try:
                probe.bind(str(self.root/'probe'))
            except PermissionError:
                self.skipTest('Unix sockets disallowed here; run outside the sandbox')
        self.command = [sys.executable,'-m','whyweft','--home',self.home]
        self.cli('init','--device','test',owner=True)
        self.project = self.root/'proj'
        self.project.mkdir()
        self.other = self.root/'other'
        self.other.mkdir()
        self.cli('project','add','alpha',str(self.project),owner=True)
        self.grant = self.cli('grant','muse','alpha','--write','--global',
                              '--credential',self.root/'muse.key','--socket',self.sock,owner=True)
        self.legacy = self.cli('grant','codex','alpha',
                               '--credential',self.root/'legacy.key','--socket',self.sock,owner=True)
        self.server = subprocess.Popen([*self.command,'serve','--socket',self.sock],
                                       stderr=subprocess.PIPE,env=self.clean)
        self.addCleanup(self.server.communicate,timeout=5)
        self.addCleanup(self.server.terminate)
        for _ in range(200):
            if self.server.poll() is not None:
                self.fail(self.server.stderr.read().decode())
            if self.sock.is_socket():
                break
            time.sleep(.025)
        card = self.root/'card.json'
        for scope, title in [('alpha','项目决策'), ('global','通用偏好')]:
            atomic(card, dump(dict(title=title, subject=title, category='05',
                                   scope=scope, body=title+'正文')))
            self.cli('create','card_'+scope,'--file',card,owner=True)

    def cli(self,*args,owner=False,fail=False,cwd=None):
        proc = subprocess.run([*self.command,*args],capture_output=True,text=True,
                              env=self.owner if owner else self.clean,timeout=30,
                              cwd=cwd or self.root)
        if fail:
            self.assertNotEqual(proc.returncode,0)
            return proc.stderr
        self.assertEqual(proc.returncode,0,proc.stderr)
        return json.loads(proc.stdout)

    def call(self, key, action, data=None, cwd=None, fail=False):
        return self.cli('client','--credential',self.root/key,action,dump(data or {}),
                        cwd=cwd or self.root, fail=fail)

    def test_directory_binding_and_global_fallback(self):
        inside = self.call('muse.key','open',cwd=self.project)
        self.assertEqual(inside['project_scope'],'alpha')
        outside = self.call('muse.key','open',cwd=self.other)
        self.assertEqual(outside['project_scope'],'global')
        self.assertEqual({r['scope'] for r in outside['approved']},{'global'})
        self.assertEqual(outside['pending'],[])
        nested = self.project/'sub'
        nested.mkdir()
        self.assertEqual(self.call('muse.key','open',cwd=nested)['project_scope'],'alpha')

    def test_global_write_and_isolation(self):
        event = dict(task='t1',stage='decision',title='通用结论',body='跨项目适用的结论')
        out = self.call('muse.key','submit',event,cwd=self.other)
        self.assertTrue(out['queued'])
        pending = self.call('muse.key','open',cwd=self.other)
        self.assertEqual([(r['tool'],r['scope'],r['status']) for r in pending['pending']],
                         [('muse','global','未核实')])
        inside = self.call('muse.key','open',cwd=self.project)
        self.assertEqual(inside['pending'],[])
        queue = self.cli('review-queue',owner=True)['pending']
        self.assertEqual([(e['tool'],e['scope']) for e in queue],[('muse','global')])
        self.call('legacy.key','submit',event,cwd=self.other,fail=True)

    def test_ungranted_project_denied_and_policy_update(self):
        self.cli('project','add','beta',str(self.other),owner=True)
        fallback = self.call('muse.key','open',cwd=self.other)
        self.assertEqual(fallback['project_scope'],'global')
        self.assertEqual({r['scope'] for r in fallback['approved']},{'global'})
        self.cli('grant-policy',self.grant['id'],'--scopes','alpha','beta',owner=True)
        self.assertEqual(self.call('muse.key','open',cwd=self.other)['project_scope'],'beta')
        self.cli('grant-policy',self.grant['id'],'--global','off',owner=True)
        self.cli('project','remove','beta',str(self.other),owner=True)
        self.assertEqual(self.call('muse.key','open',cwd=self.other)['project_scope'],'alpha')

    def test_legacy_grant_unchanged_and_check_reports_scope(self):
        self.assertEqual(self.call('legacy.key','open',cwd=self.other)['project_scope'],'alpha')
        report = self.call('muse.key','check',cwd=self.other)
        self.assertEqual(report['project_scope'],'global')
        self.assertTrue(report['global_read'])
        self.assertEqual(self.call('muse.key','check',cwd=self.project)['project_scope'],'alpha')

    def test_project_registry_validation(self):
        self.cli('project','add','alpha',str(self.other),owner=True,fail=True)
        nested = self.project/'child'
        nested.mkdir()
        self.cli('project','add','gamma',str(nested),owner=True,fail=True)
        self.cli('project','add','gamma',str(self.root/'missing'),owner=True,fail=True)


if __name__ == '__main__':
    unittest.main()
