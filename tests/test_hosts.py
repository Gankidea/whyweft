"""Single-source host wiring: managed blocks, idempotency, MCP ensure."""
import json
import tempfile
import unittest
from pathlib import Path

from whyweft import hosts


class HostWiring(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = Path(self.tmp.name)
        self.block = hosts.managed_block("codex")

    def test_append_preserves_existing(self):
        f = self.d/"a.md"
        f.write_text("# 既有\n保留我\n")
        self.assertTrue(hosts._apply_instruction(f, self.block, self.d/"bk"))
        t = f.read_text()
        self.assertIn("保留我", t)
        self.assertIn(hosts.START, t)

    def test_idempotent(self):
        f = self.d/"a.md"
        hosts._apply_instruction(f, self.block, self.d/"bk")
        self.assertFalse(hosts._apply_instruction(f, self.block, self.d/"bk"))

    def test_replace_keeps_single_block(self):
        f = self.d/"a.md"
        hosts._apply_instruction(f, self.block, self.d/"bk")
        newer = self.block.replace("v", "v2", 1)
        self.assertTrue(hosts._apply_instruction(f, newer, self.d/"bk"))
        self.assertEqual(f.read_text().count(hosts.START), 1)

    def test_codex_legacy_migration(self):
        f = self.d/"b.md"
        f.write_text("# 头\n<!-- whyweft-memory-protocol:start -->\n旧\n"
                     "<!-- whyweft-memory-protocol:end -->\n尾\n")
        self.assertTrue(hosts._apply_instruction(f, self.block, self.d/"bk"))
        t = f.read_text()
        self.assertNotIn("whyweft-memory-protocol", t)
        self.assertIn(hosts.START, t)
        self.assertIn("尾", t)

    def test_mcp_ensure_idempotent_and_preserves(self):
        m = self.d/"mcp.json"
        m.write_text('{"mcpServers":{"other":{}}}')
        self.assertTrue(hosts._ensure_mcp_json(m, "codex", self.d/"bk"))
        self.assertFalse(hosts._ensure_mcp_json(m, "codex", self.d/"bk"))
        servers = json.loads(m.read_text())["mcpServers"]
        self.assertIn("whyweft", servers)
        self.assertIn("other", servers)

    def test_block_defers_to_server(self):
        self.assertIn("instructions", self.block)
        self.assertIn("open({})", self.block)


if __name__ == "__main__":
    unittest.main()
