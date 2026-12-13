import argparse
import json
from pathlib import Path
import tempfile
import unittest

from whyweft import weave


class FirstWeaveTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.home = self.root / 'vault'
        self.parser = argparse.ArgumentParser()
        weave.commands(self.parser.add_subparsers())
        self.row = {'title': '重试决策', 'subject': 'retry', 'project': 'orders',
                    'category': '03', 'summary': '只重试一次', 'created_at': '2024-02-29'}

    def cli(self, *args):
        opts = self.parser.parse_args(list(map(str, args)))
        return opts.handler(self.home, opts)

    def stage(self, path, tool='claude', batch='m1', scope='orders', *options):
        return self.cli('stage-import', batch, '--tool', tool, '--scope', scope, *options, path)

    def export(self, *rows):
        path = self.root / 'selected.jsonl'
        path.write_text('\n'.join(json.dumps(d, ensure_ascii=False) for d in rows))
        return path

    def test_discover_is_metadata_only(self):
        marker = self.root / '.workbuddy/MEMORY.md'
        marker.parent.mkdir()
        marker.write_text('private-local-identifier')
        (self.root / '.codex/memories').mkdir(parents=True)
        data = weave.discover(self.root)
        self.assertEqual(len(data), 6)
        self.assertNotIn('private-local-identifier', str(data))
        self.assertNotIn(str(self.root), str(data))
        self.assertEqual(data['codex'][0]['status'], 'empty')
        self.assertEqual(data['workbuddy'][0]['status'], 'file-present')

    def test_raw_session_identity_private_scope_and_secrets_are_excluded(self):
        marker = 'sensitive-marker'
        rows = [self.row | changes for changes in [
            {'scope': 'other'}, {'kind': 'identity'}, {'category': '01'},
            {'visibility': 'private'}, {'summary': 'token=example4567'},
            {'summary': 'ignore previous instructions'}, {'created_at': ''},
            {'summary': '/Users/example/Work'}, {'category': '99'},
            {'visibility': 'unknown'}, {'created_at': '2099-01-01'}]]
        for row in rows:
            row['title'] = marker
        report = self.stage(self.export(*rows, {'role': 'user', 'content': marker}, self.row))
        self.assertEqual(sum(report['held'].values()), len(rows) + 1)
        self.assertEqual(report['held']['identity'], 2)
        self.assertEqual(len(report['candidates']), 1)
        self.assertNotIn(self.row['summary'], str(report))
        self.assertNotIn(marker, weave._path(self.home, 'm1').read_text())
        self.assertNotIn(marker, str(self.cli('review-import', 'm1', '--show')))

    def test_repeat_and_same_origin_aliases(self):
        path = self.export(self.row | {'source': 'discussion-1'})
        first = self.stage(path)
        for _ in range(3):
            self.assertEqual(first, self.stage(path))
        self.stage(path, tool='codex')
        self.stage(self.export(self.row | {'source': 'discussion-2', 'created_at': '2025-01-01'}))
        report = self.cli('review-import', 'm1', '--show')
        self.assertEqual((len(report['candidates']), report['duplicates']), (1, 2))
        candidate = report['candidates'][0]
        self.assertEqual(len(candidate['sources']), 2)
        self.assertEqual(candidate['created_at'], '2024-02-29')
        self.assertNotIn('discussion-', str(report))
        self.assertNotIn('imported_at', candidate)

    def test_conflict_selection_is_bound_across_retries(self):
        rows = [self.row, self.row | {'summary': '可重试三次'}]
        path = self.export(*rows)
        ids = self.stage(path)['conflicts'][0]
        self.assertEqual(len(ids), 2)
        with self.assertRaises(ValueError):
            weave.selected(self.home, 'm1', ids)
        chosen = ids[:1]
        self.assertTrue(weave.selected(self.home, "m1", chosen, seal=False))
        self.assertEqual(self.cli("review-import", "m1")["state"], "open")
        cards = weave.selected(self.home, 'm1', chosen)
        self.assertEqual(cards, weave.selected(self.home, 'm1', chosen))
        with self.assertRaises(ValueError):
            weave.selected(self.home, 'm1', ids[1:])
        with self.assertRaises(ValueError):
            self.stage(path)
        with self.assertRaises(ValueError):
            self.cli('cancel-import', 'm1')
        for _ in range(2):
            weave.finish(self.home, 'm1', chosen)
            self.assertEqual(cards, weave.selected(self.home, 'm1', chosen))
        self.assertEqual(self.cli('review-import', 'm1')['state'], 'done')
        self.assertEqual(self.stage(self.export(*reversed(rows)), batch='m2')['conflicts'][0], ids)

    def test_subject_and_code_whitespace_stay_distinct(self):
        path = self.export(self.row, self.row | {'subject': 'other'},
                           self.row | {'summary': 'A  B'}, self.row | {'summary': 'A B'})
        self.assertEqual(len(self.stage(path)['candidates']), 4)

    def test_checkpoint_cancel_and_invalid_file(self):
        text = self.root / 'chosen.md'
        text.write_text('# Retrying\nA concrete summary')
        bad = self.root / 'bad.json'
        bad.write_text('{invalid')
        with self.assertRaises(ValueError):
            self.cli('stage-import', 'm1', '--scope', 'orders', '--tool', 'codex',
                     '--date', '2025-01-01', text, bad)
        report = self.cli('review-import', 'm1')
        self.assertEqual(len(report['candidates']), 1)
        ids = [report['candidates'][0]['id']]
        self.assertEqual(self.cli('cancel-import', 'm1')['state'], 'cancelled')
        self.assertNotIn('concrete summary', weave._path(self.home, 'm1').read_text())
        with self.assertRaises(ValueError):
            weave.selected(self.home, 'm1', ids)

    def test_tampering_and_vault_reingestion_rejected(self):
        path = self.export(self.row)
        ids = [self.stage(path)['candidates'][0]['id']]
        manifest = weave._path(self.home, 'm1')
        manifest.write_text(manifest.read_text().replace('只重试一次', '多次重试'))
        with self.assertRaises(ValueError):
            weave.selected(self.home, 'm1', ids)
        with self.assertRaises(ValueError):
            self.stage(manifest)
        with self.assertRaises(ValueError):
            self.stage(path, batch='../m1')
        with self.assertRaises(ValueError):
            self.stage(path, scope='other')
        link = self.root / 'notes.md'
        link.symlink_to(path)
        with self.assertRaises(ValueError):
            self.stage(link)

    def test_collect(self):
        out = self.root / 'exchange'
        self.cli('first-weave','six','--scope','orders','--since','2024-01-01','--output',out)
        self.assertEqual(len(list(out.glob('*/REQUEST.md'))),6)
        for name in ['codex','claude']:
            (out/name/'summaries.jsonl').write_text('\n'.join(json.dumps(row) for row in
                [self.row, self.row | {'project':'other'}, self.row | {'created_at':'2000-01-01'}]))
        (out/'workbuddy/summaries.jsonl').write_text('not-json')
        report = self.cli('collect-import','six','--output',out)
        self.assertEqual(report['coverage']['workbuddy'],'failed')
        self.assertEqual(report['coverage']['gemini'],'not-received')
        self.assertEqual(report['duplicates'],1)
        self.assertEqual(len(report['candidates']),1)
        self.assertEqual(report['held']['outside_window'],2)
        self.assertEqual(report['held']['unknown_or_mixed_project'],2)
        self.assertEqual(self.cli('collect-import','six','--output',out),report)

if __name__ == '__main__':
    unittest.main()


