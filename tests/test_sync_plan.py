import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from whyweft import common, vcs


class SyncPlanTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        brain = self.home / 'Brain'
        brain.mkdir()
        subprocess.run(['git', 'init', '-q', '-b', 'main', brain], check=True)
        policy = brain / vcs.TRUST
        policy.parent.mkdir(parents=True)
        policy.write_text('{"generations":{"rotated":2}}')
        self.git('add', '.')
        self.git('commit', '-qm', 'private-message')
        self.main = self.git('rev-parse', 'HEAD')
        self.state = dict(main=self.main, seen={}, url='private-url')
        self.path = self.home / 'Workspace/vcs/state.json'
        self.path.parent.mkdir(parents=True)
        self.save()

    def save(self):
        self.path.write_text(json.dumps(self.state))

    def git(self, *args, **kwargs):
        return vcs._git(self.home, *args, **kwargs).strip()

    def tip(self, message, proposals=None):
        if proposals is None:
            tree = self.git('rev-parse', 'HEAD^{tree}')
            return self.git('commit-tree', tree, '-p', self.main, '-m', message)
        rows = []
        for name, body in proposals.items():
            blob = self.git('hash-object', '-w', '--stdin', data=body)
            rows.append(f'100644 blob {blob}\t{name}.json\n')
        subtree = self.git('mktree', data=''.join(rows))
        tree = self.git('mktree', data=f'040000 tree {subtree}\tproposals\n')
        return self.git('commit-tree', tree, '-p', self.main, '-m', message)

    def ref(self, name, tip, remote=False):
        prefix = 'refs/whyweft/in/' if remote else 'refs/heads/'
        self.git('update-ref', prefix + name, tip)

    def plan(self):
        return vcs.sync_plan(self.home)

    def test_main_and_digest(self):
        self.assertEqual(self.plan()['main'], 'missing_snapshot')
        self.ref('main', self.main, True)
        plan = self.plan()
        self.assertEqual(plan['main'], 'equal')
        self.assertEqual(plan.pop('digest'), common.artifact_digest('sync-plan', plan))
        self.assertEqual(plan['inputs'], common.artifact_digest('sync-inputs', {
            'local': {'main': self.main}, 'snapshot': {'main': self.main}, 'seen': {}}))
        left, right = self.tip('left'), self.tip('right')
        self.ref('main', right, True)
        self.assertEqual(self.plan()['main'], 'snapshot_ahead')
        self.ref('main', self.main, True)
        self.ref('main', left)
        self.state['main'] = left
        self.save()
        self.assertEqual(self.plan()['main'], 'local_ahead')
        self.ref('main', right, True)
        self.assertEqual(self.plan()['main'], 'diverged_blocked')
        tree = self.git('rev-parse', 'HEAD^{tree}')
        self.ref('main', self.git('commit-tree', tree, '-m', 'unrelated'), True)
        self.assertEqual(self.plan()['main'], 'unknown_ancestry')

    def test_blob_counts_and_redaction(self):
        a = self.tip('a', dict(private_id='private-body', shared='x', left='a'))
        b = self.tip('b', dict(private_id='other', shared='x', right='b'))
        self.ref('agent/tool', a)
        self.ref('agent/tool', b, True)
        plan = self.plan()
        self.assertEqual(plan['tools']['tool']['relation'], 'diverged')
        self.assertEqual(plan['tools']['tool']['proposals'], dict(
            duplicate=1, local_only=1, snapshot_only=1, conflict=1))
        for secret in ('private', self.main, a, b, str(self.home)):
            self.assertNotIn(secret, json.dumps(plan))
        self.ref('agent/tool', self.tip('c', dict(private_id='other', shared='x', right='b')), True)
        self.assertNotEqual(plan['digest'], self.plan()['digest'])

    def test_generation_and_rollback(self):
        old = self.tip('old', dict(old='value'))
        self.ref('agent/rotated', old, True)
        self.ref('agent-v2/rotated', self.main)
        self.ref('main', self.main, True)
        self.state['seen'] = {'main': old, 'agent-v2/rotated': old, 'copied:agent/rotated': old}
        self.save()
        plan = self.plan()
        self.assertTrue(plan['suspected_rollback'])
        tool = plan['tools']['rotated']
        self.assertTrue(tool['old_generation'])
        self.assertTrue(tool['missing_snapshot'])
        self.assertTrue(tool['suspected_rollback'])
        self.assertEqual(sum(tool['proposals'].values()), 0)
        self.ref('agent-v2/rotated', self.main, True)
        self.assertTrue(self.plan()['tools']['rotated']['suspected_rollback'])

    def test_seen_only_and_unrelated_refs(self):
        self.state['seen'] = {'agent/gone': self.main}
        self.save()
        plan = self.plan()
        self.assertTrue(plan['tools']['gone']['suspected_rollback'])
        self.ref('private-branch', self.main)
        self.ref('private-snapshot', self.main, True)
        self.assertEqual(plan, self.plan())
        self.ref('agent/gone', self.tip('next', dict(first='value')), True)
        tool = self.plan()['tools']['gone']
        self.assertFalse(tool['suspected_rollback'])
        self.assertEqual(tool['proposals']['snapshot_only'], 1)

    def test_local_state_mismatch(self):
        self.ref('main', self.tip('changed'))
        with self.assertRaisesRegex(ValueError, 'Local main'):
            self.plan()

    def test_cli_read_only(self):
        self.ref('main', self.main, True)
        self.ref('agent/tool', self.tip('local', dict(first='x')))

        def snapshot():
            return {p: (p.stat().st_mtime_ns, p.read_bytes() if p.is_file() else None)
                    for p in self.home.rglob('*')}

        before = snapshot()
        with patch.object(vcs, '_TRUST_CACHE', {}) as cache:
            with patch.object(subprocess, 'run', wraps=subprocess.run) as calls:
                plan = self.plan()
            self.assertFalse(cache)
        for call in calls.call_args_list:
            self.assertEqual(call.args[0][0], 'git')
            self.assertEqual(call.kwargs['env']['GIT_NO_LAZY_FETCH'], '1')
        output = subprocess.check_output([sys.executable, '-B', '-m', 'whyweft',
                                          '--home', self.home, 'sync-plan'])
        self.assertEqual(json.loads(output), plan)
        self.assertEqual(plan['verification'], 'topology_only')
        self.assertTrue(plan['snapshot_may_be_stale'])
        self.assertEqual(plan['tools']['tool']['proposals']['local_only'], 1)
        self.assertEqual(snapshot(), before)
