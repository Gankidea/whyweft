"""Personal notes never enter the ordinary vault. All identities are disposable."""
import json
import os
from pathlib import Path
from unittest.mock import patch

from tests.test_end_to_end import WorkflowCase
from whyweft import api, bridge, store, vcs
from whyweft.common import dump, read


class PersonalWorkflow(WorkflowCase):
    def setUp(self):
        super().setUp()
        self.enterContext(patch.dict(os.environ, HOME=str(self.root)))
        self.shared = self.home
        self.home = self.root / 'separate'
        self.cli('init', '--personal', '--device', 'private')
        guide = (Path(__file__).resolve().parents[1] / 'PERSONAL.md').read_text()
        self.examples = json.loads(guide.split('~~~json\n', 1)[1].split('\n~~~', 1)[0])

    def grant(self, area, access):
        path = self.root / (area + '-' + access)
        self.cli('grant', 'codex', area, '--personal', access, '--hours', '1',
                 '--socket', self.root / 'p.sock', '--credential', path)
        return read(path)

    def request(self, cred, action, **data):
        with patch.dict(os.environ, WHYWEFT_OWNER_KEY=''):
            return bridge._dispatch(self.home, dict(id=cred['id'], token=cred['token'],
                                                    action=action, cwd=str(self.shared), data=data))

    def test_examples_stay_in_their_area_and_out_of_shared_search(self):
        self.assertEqual(set(self.examples), {'background', 'preferences', 'goals', 'habits'})
        readers = {area: self.grant(area, 'read') for area in ('background', 'preferences', 'ideas', 'health')}
        for cid, draft in self.examples.items():
            with self.subTest(card=cid):
                path = self.root / (cid + '.json')
                path.write_text(dump(draft))
                self.cli('create', cid, '--file', path)
                for area, reader in readers.items():
                    ref = dict(area=area, id=cid, revision=1)
                    if area == draft['scope']:
                        self.assertEqual(self.request(reader, 'personal_read', **ref)['body'], draft['body'])
                    else:
                        with self.assertRaises(ValueError):
                            self.request(reader, 'personal_read', **ref)
                for scope in ('global', 'orders'):
                    result = api.call(self.shared, 'codex', scope, 'search', {'text': draft['title']})
                    self.assertEqual(result['approved'], [])
                    with self.assertRaises(ValueError):
                        api.call(self.shared, 'codex', scope, 'read', dict(id=cid, revision=1))
        self.assertEqual(store.snapshot(self.shared)[0], {})
        self.assertEqual(self.cli('sync')['mode'], 'local')

    def test_signed_revision_owner_edit_and_demotion(self):
        both = self.grant('preferences', 'both')
        note = self.examples['habits']
        proposal = dict(area='preferences', task='summary', stage='decision',
                        **{field: note[field] for field in ('subject', 'title', 'body')})
        pid = self.request(both, 'personal_propose', **proposal)['id']
        with self.assertRaises(ValueError):
            self.request(both, 'approve', id=pid)
        with patch.dict(os.environ, WHYWEFT_OWNER_KEY=''):
            self.cli('approve', pid, fail=True)
        query = dict(area='preferences', text='复盘')
        self.assertEqual(self.request(both, 'personal_search', **query)['approved'], [])
        cid = self.cli('approve', pid)['ids'][0]
        ref = dict(area='preferences', id=cid, revision=1)
        revised = dict(proposal, task='summary2', target=cid, base=1,
                       body=note['body'] + '\n\n## 关联与演进\n本人新增复盘时间限制。')
        second = self.request(both, 'personal_propose', **revised)['id']
        self.assertEqual(self.request(both, 'personal_read', **ref)['body'], note['body'])
        self.assertEqual(self.cli('approve', second)['ids'], [cid])
        with self.assertRaises(ValueError):
            self.request(both, 'personal_read', **ref)
        ref['revision'] = 2
        self.assertEqual(self.request(both, 'personal_read', **ref)['body'], revised['body'])
        path = self.root / 'edit.json'
        self.cli('edit', cid, '--template', path)
        path.write_text(dump(dict(read(path), title='每周复盘：先检查有无遗漏')))
        self.cli('edit', cid, '--file', path)
        ref['revision'] = 3
        self.assertEqual(self.request(both, 'personal_read', **ref)['title'], '【preferences·决策】每周复盘：先检查有无遗漏')
        before = vcs.head(self.home)
        args = ('demote', cid, '--reason', '已暂停这项习惯')
        self.assertFalse(self.cli(*args, '--preview')['applied'])
        self.assertEqual(vcs.head(self.home), before)
        self.assertTrue(self.cli(*args)['applied'])
        self.assertEqual(self.cli('show', cid)['status'], 'demoted')
        self.assertEqual(self.request(both, 'personal_search', **query)['approved'], [])
        for revision in (3, 4):
            with self.assertRaises(ValueError):
                self.request(both, 'personal_read', **dict(ref, revision=revision))
        self.assertEqual(store.historical(self.home, before, cid)['revision'], 3)
        self.cli('restore', cid)
        self.assertEqual(self.request(both, 'personal_read', **dict(ref, revision=5))['revision'], 5)
        self.cli('revoke-grant', both['id'])
        with self.assertRaises(ValueError):
            self.request(both, 'personal_search', **query)
