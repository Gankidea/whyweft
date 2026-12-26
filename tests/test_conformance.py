"""Frozen synthetic vectors. Expected bytes are reviewed, never regenerated on test."""
import unittest

from whyweft import bridge, common, layout, receipts, search, store


class ContractVectors(unittest.TestCase):
    value = {'字': '甲', 'a': [True, None, 2]}

    def test_memory_groups_partition_public_categories(self):
        codes = [code for group in layout.GROUPS.values() for code in group]
        self.assertEqual(len(layout.GROUPS), 5)
        self.assertEqual(len(codes), len(set(codes)))
        self.assertEqual(set(codes), layout.CATS.keys() - {'01', '90', '99', 'asset'})
        self.assertLessEqual(len(layout.ROUTE.encode()), 1024)

    def test_legacy_bytes_identity_and_protocol(self):
        self.assertEqual(common.dump(self.value), '{"a":[true,null,2],"字":"甲"}')
        self.assertEqual(store.digest(self.value),
                         '56ad94ab9273ddfe24c937fe132ac471dfd45f5350b35db26e86d1208d97e77a')
        card = dict(tags=['甲'], revision=2, body='一\n二')
        expected = '---\nrevision: 2\ntags: ["甲"]\n---\n一\n二\n'
        self.assertEqual(store.card_text(card), expected)
        self.assertEqual(store.parse(expected), card)
        self.assertEqual((search.SCHEMA_VERSION, layout.PROTOCOL_VERSION), (3, '1.5.0'))
        self.assertEqual(bridge.READ + bridge.WRITE, ('open', 'search', 'read', 'submit', 'mark', 'suggest'))
        self.assertEqual(bridge._schema('read')['inputSchema']['required'], ['id', 'revision'])

    def test_review_states_are_distinct(self):
        for expected, pending, held, decisions, synced, effective in [
            ('pending', {'p': {}}, {}, {}, True, False),
            ('held', {}, {'p': {}}, {}, True, False),
            ('sync_pending', {}, {}, {'p': {'action': 'reject'}}, False, None),
            ('rejected', {}, {}, {'p': {'action': 'reject'}}, True, False),
            ('unknown', {}, {}, {}, True, None),
        ]:
            row = receipts._result(None, 'p', ({}, {}, decisions, {}, pending, held), synced)
            self.assertEqual((row['status'], row['effective']), (expected, effective))

    def test_domains_and_order(self):
        digest = common.artifact_digest
        self.assertEqual(digest('card', self.value),
                         'fa5f828c7172326e222d7e0c7f7fd7172cc35d0a931e65b384cc070242bfb4ca')
        self.assertEqual(digest('result', dict(reversed(self.value.items()))),
                         '0267a24a755b16eeebdc8b9b003650045df743cd2b361b86dcbccbe0c884b6e2')
        refs = [['a', 1], ['b', 1]]
        self.assertNotEqual(digest('result', refs), digest('result', refs[::-1]))
        self.assertNotEqual(digest('result', refs), digest('result', [['a', 2], ['b', 1]]))

    def test_strict_types(self):
        for value in [1.0, float('nan'), [1, {'x': 0.1}], (1, 2), {1: 'nontext'}]:
            with self.assertRaises(ValueError):
                common.artifact_digest('card', value)
        for raw in ['{"x":0,"x":1}', '[{"x":1,"x":2}]', 'NaN', '1.0']:
            with self.assertRaises(ValueError):
                common.artifact_loads(raw)
