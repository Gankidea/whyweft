"""Single-source host wiring: managed blocks, idempotency, MCP ensure."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from whyweft import bridge, hosts


class HostWiring(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = Path(self.tmp.name)
        self.run = self.d / ".whyweft-run"
        self.enterContext(patch.multiple(hosts, HOME=self.d, RUN=self.run))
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

    def test_malformed_block_does_not_overwrite_user_text(self):
        f = self.d/"a.md"
        text = hosts.END + "\n保留我\n" + hosts.START
        f.write_text(text)
        with self.assertRaises(ValueError):
            hosts._apply_instruction(f, self.block, self.d/"bk")
        self.assertEqual(f.read_text(), text)

    def test_mcp_ensure_idempotent_and_preserves(self):
        m = self.d/"mcp.json"
        m.write_text('{"mcpServers":{"other":{}}}')
        m.write_text(hosts._mcp_update(m, "codex"))
        self.assertIsNone(hosts._mcp_update(m, "codex"))
        servers = json.loads(m.read_text())["mcpServers"]
        self.assertIn("whyweft", servers)
        self.assertIn("other", servers)

    def test_block_defers_to_server(self):
        self.assertIn("instructions", self.block)
        self.assertIn("open({})", self.block)
        self.assertIn("codex", self.block)
        self.assertNotIn("codex/whyweft", self.block)

    def test_bad_config_leaves_instructions_untouched(self):
        instr = self.d / ".claude/CLAUDE.md"
        instr.parent.mkdir()
        instr.write_text("# keep")
        (self.run / "claude").mkdir(parents=True)
        (self.run / "claude/whyweft.key").touch()
        for bad in ("{", '[]', '{"mcpServers":null}'):
            (self.d / ".claude.json").write_text(bad)
            with self.assertRaises(ValueError):
                hosts.upgrade_hosts(self.d, ["claude"])
            self.assertEqual(instr.read_text(), "# keep")

    def test_empty_home_does_not_create_hosts(self):
        result = hosts.upgrade_hosts(self.d)
        self.assertEqual(set(result["skipped"]), set(hosts.wiring()))
        self.assertFalse(list(self.d.iterdir()))

    def test_missing_inputs_and_ambiguous_user_do_not_create_entries(self):
        config = self.d / ".claude.json"
        config.write_text("{}")
        (self.d / ".claude").mkdir()
        (self.d / ".gemini").mkdir()
        for tool in ("workbuddy", "antigravity"):
            (self.run / tool).mkdir(parents=True)
            (self.run / tool / "whyweft.key").touch()
        for user in ("a", "b"):
            (self.d / f".workbuddy/user-{user}-personal").mkdir(parents=True)
        (self.d / ".workbuddy/mcp.json").write_text("{}")
        result = hosts.upgrade_hosts(self.d, ["claude", "antigravity", "workbuddy"])
        self.assertEqual(result["skipped"], {"claude": "missing-credential",
                         "antigravity": "missing-mcp-config", "workbuddy": "no-unique-user"})
        self.assertEqual(config.read_text(), "{}")
        self.assertFalse(list(self.d.rglob("*.md")))
        self.assertEqual((self.d / ".workbuddy/mcp.json").read_text(), "{}")

    def test_upgrade_real_files_and_repeat(self):
        (self.d / ".workbuddy/user-one-personal").mkdir(parents=True)
        for tool, (instruction, path) in hosts.wiring().items():
            assert instruction is not None
            (self.run / tool).mkdir(parents=True)
            (self.run / tool / "whyweft.key").touch()
            instruction.parent.mkdir(parents=True, exist_ok=True)
            instruction.write_text("# keep\n")
            if path:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("{}")
        result = hosts.upgrade_hosts(self.d)
        self.assertEqual(result["skipped"], {"codex": "manual-mcp", "deepseek-harness": "manual-mcp"})
        for tool, (instruction, path) in hosts.wiring().items():
            assert instruction is not None
            backup = Path(result["backup"]) / tool
            self.assertEqual(result["hosts"][tool], ["instruction", "mcp"] if path else ["instruction"])
            self.assertEqual((backup / instruction.name).read_text(), "# keep\n")
            if path:
                self.assertEqual((backup / path.name).read_text(), "{}")
                server = json.loads(path.read_text())["mcpServers"]["whyweft"]
                self.assertEqual(server["command"], sys.executable)
                self.assertEqual(server["env"]["PYTHONPATH"], str(Path(bridge.__file__).resolve().parents[1]))
                self.assertEqual(server["args"][-1], str(self.run / tool / "whyweft.key"))
        repeat = hosts.upgrade_hosts(self.d)
        self.assertIsNone(repeat["backup"])
        self.assertEqual(list(repeat["hosts"].values()), ["unchanged"] * 5)


if __name__ == "__main__":
    unittest.main()
