"""Single-source host wiring: managed blocks, idempotency, MCP ensure, dry-run, drift checks."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from whyweft import __main__ as cli_main, bridge, hosts


class HostWiring(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = Path(self.tmp.name)
        self.run = self.d / ".whyweft-run"
        self.enterContext(patch.multiple(hosts, HOME=self.d, RUN=self.run))
        self.block = hosts.managed_block("codex")

    def _seed_key(self, tool: str) -> Path:
        key = self.run / tool / "whyweft.key"
        key.parent.mkdir(parents=True, exist_ok=True)
        key.touch()
        return key

    def test_append_preserves_existing(self):
        f = self.d / "a.md"
        f.write_text("# 既有\n保留我\n")
        self.assertTrue(hosts._apply_instruction(f, self.block, self.d / "bk"))
        t = f.read_text()
        self.assertIn("保留我", t)
        self.assertIn(hosts.START, t)

    def test_idempotent(self):
        f = self.d / "a.md"
        hosts._apply_instruction(f, self.block, self.d / "bk")
        self.assertFalse(hosts._apply_instruction(f, self.block, self.d / "bk"))

    def test_replace_keeps_single_block(self):
        f = self.d / "a.md"
        hosts._apply_instruction(f, self.block, self.d / "bk")
        newer = self.block.replace("v", "v2", 1)
        self.assertTrue(hosts._apply_instruction(f, newer, self.d / "bk"))
        self.assertEqual(f.read_text().count(hosts.START), 1)

    def test_codex_legacy_migration(self):
        f = self.d / "b.md"
        f.write_text("# 头\n<!-- whyweft-memory-protocol:start -->\n旧\n"
                     "<!-- whyweft-memory-protocol:end -->\n尾\n")
        self.assertTrue(hosts._apply_instruction(f, self.block, self.d / "bk"))
        t = f.read_text()
        self.assertNotIn("whyweft-memory-protocol", t)
        self.assertIn(hosts.START, t)
        self.assertIn("尾", t)

    def test_malformed_block_does_not_overwrite_user_text(self):
        f = self.d / "a.md"
        text = hosts.END + "\n保留我\n" + hosts.START
        f.write_text(text)
        with self.assertRaises(ValueError):
            hosts._apply_instruction(f, self.block, self.d / "bk")
        self.assertEqual(f.read_text(), text)

    def test_mcp_ensure_idempotent_and_preserves(self):
        m = self.d / "mcp.json"
        m.write_text('{"mcpServers":{"other":{}}}')
        m.write_text(hosts._inspect_json_mcp(m, "codex")[0])
        self.assertIsNone(hosts._inspect_json_mcp(m, "codex")[0])
        servers = json.loads(m.read_text())["mcpServers"]
        self.assertIn("whyweft", servers)
        self.assertIn("other", servers)

    def test_block_defers_to_server(self):
        self.assertIn("instructions", self.block)
        self.assertIn("open({})", self.block)
        self.assertIn("codex", self.block)
        self.assertNotIn("codex/whyweft", self.block)

    def test_project_milestones_require_matching_writable_mcp(self):
        for tool in hosts.wiring():
            with self.subTest(tool=tool):
                block = hosts.managed_block(tool)
                for phrase in (
                    f"v{hosts.layout.PROTOCOL_VERSION}", "核对简报 project_scope",
                    "禁止向 global 投递项目内容", "明确里程碑", "命中目标项目、可写且支持相应参数",
                    "open 附 task 和 expect_stage（decision/test/delivery）",
                    "submit 提交脱敏摘要", "同一 task", "stage 取原 expect_stage",
                    "expected_scope 填目标项目", "queued 或 duplicate 为 true", "禁止借用其他工具凭证",
                ):
                    self.assertIn(phrase, block)

    def test_desktop_global_verification_is_host_local_and_read_only(self):
        block = hosts.managed_block("deepseek-harness")
        self.assertIn("DeepSeek Desktop 处理项目任务时，若 project_scope 为 global", block)
        self.assertIn("自动从项目目录用本宿主已授权入口", block)
        self.assertIn("$HOME/.whyweft-run/deepseek-harness/whyweft", block)
        self.assertIn("只读验证。仅限 check/open/search/read", block)
        self.assertIn("check 成功后 open 核对范围", block)
        self.assertIn("写入交由项目专用 Web MCP", block)
        self.assertNotIn("deepseek-harness", self.block)

    def test_bad_config_leaves_instructions_untouched(self):
        instr = self.d / ".claude/CLAUDE.md"
        instr.parent.mkdir()
        instr.write_text("# keep")
        self._seed_key("claude")
        for bad in ("{", '[]', '{"mcpServers":null}', '{"mcpServers":{"whyweft":"oops"}}'):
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
            self._seed_key(tool)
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
            self._seed_key(tool)
            instruction.parent.mkdir(parents=True, exist_ok=True)
            instruction.write_text("# keep\n")
            if path:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("{}")
        result = hosts.upgrade_hosts(self.d)
        self.assertFalse(result["dry_run"])
        self.assertFalse(result["refresh_mcp"])
        self.assertEqual(result["drift"], {})
        self.assertEqual(result["skipped"], {"codex": "manual-mcp", "deepseek-harness": "manual-mcp"})
        seen_instr: set[Path] = set()
        for tool, (instruction, path) in hosts.wiring().items():
            assert instruction is not None
            backup = Path(result["backup"]) / tool
            first_for_instr = instruction not in seen_instr
            seen_instr.add(instruction)
            expected_changes = (["instruction"] if first_for_instr else []) + (["mcp"] if path else [])
            self.assertEqual(result["hosts"][tool], expected_changes)
            if first_for_instr:
                self.assertEqual((backup / instruction.name).read_text(), "# keep\n")
            else:
                self.assertFalse((backup / instruction.name).exists())
            if path:
                self.assertEqual((backup / path.name).read_text(), "{}")
                server = json.loads(path.read_text())["mcpServers"]["whyweft"]
                self.assertEqual(server["command"], sys.executable)
                self.assertEqual(server["env"]["PYTHONPATH"], str(Path(bridge.__file__).resolve().parents[1]))
                self.assertEqual(server["args"][-1], str(self.run / tool / "whyweft.key"))
        repeat = hosts.upgrade_hosts(self.d)
        self.assertIsNone(repeat["backup"])
        self.assertEqual(repeat["drift"], {})
        self.assertEqual(list(repeat["hosts"].values()), ["unchanged"] * len(hosts.wiring()))

    def test_dry_run_makes_no_changes_or_backups_and_predicts_drift(self):
        # Claude: needs both instruction and mcp added
        (self.d / ".claude").mkdir()
        claude_md = self.d / ".claude/CLAUDE.md"
        claude_md.write_text("# user claude\n")
        claude_cfg = self.d / ".claude.json"
        claude_cfg.write_text('{"mcpServers":{"other":{}}}')
        self._seed_key("claude")

        # Gemini: instruction up to date, mcp has drifted paths
        (self.d / ".gemini").mkdir()
        gemini_md = self.d / ".gemini/GEMINI.md"
        gemini_md.write_text("# keep\n\n" + hosts.managed_block("gemini") + "\n")
        gemini_cfg = self.d / ".gemini/settings.json"
        drifted_gemini = json.dumps({
            "mcpServers": {
                "whyweft": {
                    "command": "/old/bin/python3",
                    "args": ["-P", "-m", "whyweft", "mcp", "--credential", "/old/gemini/whyweft.key"],
                    "env": {"PYTHONPATH": "/old/whyweft"},
                }
            }
        }, indent=2)
        gemini_cfg.write_text(drifted_gemini)
        self._seed_key("gemini")

        # Codex: TOML has drifted PYTHONPATH
        (self.d / ".codex").mkdir()
        codex_md = self.d / ".codex/AGENTS.md"
        codex_md.write_text("# codex\n")
        codex_toml = self.d / ".codex/config.toml"
        toml_text = (
            "# user comment\n"
            "[mcp_servers.whyweft]\n"
            f'command = "{sys.executable}"\n'
            f'args = ["-P", "-m", "whyweft", "mcp", "--credential", "{self.run / "codex" / "whyweft.key"}"]\n'
            "[mcp_servers.whyweft.env]\n"
            'PYTHONPATH = "/moved/whyweft"\n'
        )
        codex_toml.write_text(toml_text)
        self._seed_key("codex")

        res = hosts.upgrade_hosts(self.d, ["claude", "gemini", "codex", "workbuddy"], dry_run=True)
        self.assertTrue(res["dry_run"])
        self.assertIsNone(res["backup"])
        self.assertFalse((self.run / "host-backups").exists())
        self.assertEqual(res["hosts"]["claude"], ["instruction", "mcp"])
        self.assertEqual(res["hosts"]["gemini"], "unchanged")
        self.assertEqual(res["hosts"]["codex"], ["instruction"])
        self.assertEqual(res["hosts"]["workbuddy"], "unchanged")
        self.assertEqual(res["skipped"], {"codex": "manual-mcp", "workbuddy": "no-unique-user"})
        self.assertEqual(set(res["drift"]["gemini"]), {"command", "PYTHONPATH", "credential"})
        self.assertEqual(set(res["drift"]["codex"]), {"PYTHONPATH"})
        self.assertEqual(res["diagnostics"]["claude"]["mcp"]["status"], "would-add")
        self.assertEqual(res["diagnostics"]["gemini"]["mcp"]["status"], "drift")
        self.assertEqual(res["diagnostics"]["codex"]["mcp"]["status"], "drift")

        # Dry-run with refresh_mcp predicts refresh for JSON only, still writes nothing
        res_refresh = hosts.upgrade_hosts(self.d, ["gemini", "codex"], dry_run=True, refresh_mcp=True)
        self.assertTrue(res_refresh["dry_run"])
        self.assertTrue(res_refresh["refresh_mcp"])
        self.assertIsNone(res_refresh["backup"])
        self.assertFalse((self.run / "host-backups").exists())
        self.assertEqual(res_refresh["hosts"]["gemini"], ["mcp"])
        self.assertEqual(res_refresh["diagnostics"]["gemini"]["mcp"]["status"], "would-refresh")
        self.assertEqual(res_refresh["hosts"]["codex"], ["instruction"])
        self.assertEqual(res_refresh["diagnostics"]["codex"]["mcp"]["status"], "drift")

        # Verify zero modifications on disk
        self.assertEqual(claude_md.read_text(), "# user claude\n")
        self.assertEqual(claude_cfg.read_text(), '{"mcpServers":{"other":{}}}')
        self.assertEqual(gemini_cfg.read_text(), drifted_gemini)
        self.assertEqual(codex_md.read_text(), "# codex\n")
        self.assertEqual(codex_toml.read_text(), toml_text)

    def test_json_mcp_drift_preserved_by_default_and_refreshed_with_backup(self):
        (self.d / ".claude").mkdir()
        instr = self.d / ".claude/CLAUDE.md"
        instr.write_text(hosts.managed_block("claude") + "\n")
        self._seed_key("claude")
        cfg = self.d / ".claude.json"
        original = json.dumps({
            "theme": "dark",
            "mcpServers": {
                "other": {"command": "echo"},
                "whyweft": {
                    "command": "/stale/python3",
                    "args": ["-P", "-m", "whyweft", "mcp", "--credential=/stale/claude.key"],
                    "env": {"PYTHONPATH": "/stale/src", "CUSTOM_FLAG": "keep-me"},
                    "timeout": 30,
                },
            },
        }, indent=2)
        cfg.write_text(original)

        # Default upgrade detects drift but preserves existing entry without modifying or backing up
        default_res = hosts.upgrade_hosts(self.d, ["claude"])
        self.assertIsNone(default_res["backup"])
        self.assertEqual(default_res["hosts"]["claude"], "unchanged")
        self.assertEqual(cfg.read_text(), original)
        expected_src = str(Path(bridge.__file__).resolve().parents[1])
        expected_key = str(self.run / "claude" / "whyweft.key")
        self.assertEqual(default_res["drift"]["claude"], {
            "command": {"actual": "/stale/python3", "expected": sys.executable},
            "PYTHONPATH": {"actual": "/stale/src", "expected": expected_src},
            "credential": {"actual": "/stale/claude.key", "expected": expected_key},
        })
        self.assertEqual(default_res["diagnostics"]["claude"]["status"], "drift")
        self.assertEqual(default_res["diagnostics"]["claude"]["mcp"]["status"], "drift")

        # Explicit refresh backs up original and updates paths while preserving sibling settings
        refreshed = hosts.upgrade_hosts(self.d, ["claude"], refresh_mcp=True)
        self.assertIsNotNone(refreshed["backup"])
        self.assertEqual((Path(refreshed["backup"]) / "claude" / ".claude.json").read_text(), original)
        self.assertEqual(refreshed["hosts"]["claude"], ["mcp"])
        self.assertEqual(refreshed["diagnostics"]["claude"]["mcp"]["status"], "refreshed")
        self.assertEqual(set(refreshed["drift"]["claude"]), {"command", "PYTHONPATH", "credential"})

        data = json.loads(cfg.read_text())
        self.assertEqual(data["theme"], "dark")
        self.assertEqual(data["mcpServers"]["other"], {"command": "echo"})
        ww = data["mcpServers"]["whyweft"]
        self.assertEqual(ww["command"], sys.executable)
        self.assertEqual(ww["args"][-1], expected_key)
        self.assertEqual(ww["env"]["PYTHONPATH"], expected_src)
        self.assertEqual(ww["env"]["CUSTOM_FLAG"], "keep-me")
        self.assertEqual(ww["timeout"], 30)

        # Subsequent run is clean and idempotent
        again = hosts.upgrade_hosts(self.d, ["claude"], refresh_mcp=True)
        self.assertIsNone(again["backup"])
        self.assertEqual(again["drift"], {})
        self.assertEqual(again["hosts"]["claude"], "unchanged")
        self.assertEqual(again["diagnostics"]["claude"]["mcp"]["status"], "ok")

    def test_gemini_cli_skip_write_idempotent_and_isolated_from_antigravity(self):
        # Missing ~/.gemini directory -> skip safely
        r0 = hosts.upgrade_hosts(self.d, ["gemini"])
        self.assertEqual(r0["skipped"], {"gemini": "missing-host-directory"})
        self.assertFalse((self.d / ".gemini").exists())

        # ~/.gemini exists, missing settings.json -> skip safely
        (self.d / ".gemini").mkdir()
        r1 = hosts.upgrade_hosts(self.d, ["gemini"])
        self.assertEqual(r1["skipped"], {"gemini": "missing-mcp-config"})
        self.assertFalse((self.d / ".gemini/GEMINI.md").exists())

        # settings.json exists, missing gemini credential -> skip safely
        settings = self.d / ".gemini/settings.json"
        settings.write_text('{"selectedAuthType":"oauth"}')
        r2 = hosts.upgrade_hosts(self.d, ["gemini"])
        self.assertEqual(r2["skipped"], {"gemini": "missing-credential"})
        self.assertEqual(settings.read_text(), '{"selectedAuthType":"oauth"}')
        self.assertFalse((self.d / ".gemini/GEMINI.md").exists())

        # Add gemini credential only: updates GEMINI.md and settings.json, skips antigravity
        self._seed_key("gemini")
        gemini_md = self.d / ".gemini/GEMINI.md"
        gemini_md.write_text("# my gemini rules\n")
        r3 = hosts.upgrade_hosts(self.d, ["gemini", "antigravity"])
        self.assertEqual(r3["hosts"]["gemini"], ["instruction", "mcp"])
        self.assertEqual(r3["skipped"], {"antigravity": "missing-mcp-config"})
        self.assertFalse((self.d / ".gemini/config/mcp_config.json").exists())
        self.assertIn("# my gemini rules", gemini_md.read_text())
        self.assertEqual(gemini_md.read_text().count(hosts.START), 1)
        g_cfg = json.loads(settings.read_text())
        self.assertEqual(g_cfg["selectedAuthType"], "oauth")
        self.assertEqual(g_cfg["mcpServers"]["whyweft"]["args"][-1], str(self.run / "gemini" / "whyweft.key"))

        # Now add antigravity separately: updates its own mcp_config.json without clobbering gemini
        self._seed_key("antigravity")
        ag_cfg = self.d / ".gemini/config/mcp_config.json"
        ag_cfg.parent.mkdir(parents=True)
        ag_cfg.write_text("{}")
        md_before = gemini_md.read_text()
        r4 = hosts.upgrade_hosts(self.d, ["antigravity", "gemini"])
        self.assertEqual(r4["hosts"]["antigravity"], ["mcp"])
        self.assertEqual(r4["hosts"]["gemini"], "unchanged")
        self.assertEqual(gemini_md.read_text(), md_before)
        self.assertEqual(json.loads(ag_cfg.read_text())["mcpServers"]["whyweft"]["args"][-1],
                         str(self.run / "antigravity" / "whyweft.key"))
        self.assertEqual(json.loads(settings.read_text())["mcpServers"]["whyweft"]["args"][-1],
                         str(self.run / "gemini" / "whyweft.key"))
        self.assertIn("antigravity", r4["diagnostics"]["gemini"]["instruction"]["shared_with"])
        self.assertIn("gemini", r4["diagnostics"]["antigravity"]["instruction"]["shared_with"])

        # Repeated runs in either order stay strictly idempotent
        for order in (["gemini", "antigravity"], ["antigravity", "gemini"]):
            rep = hosts.upgrade_hosts(self.d, order)
            self.assertIsNone(rep["backup"])
            self.assertEqual(rep["drift"], {})
            self.assertEqual(rep["hosts"], {order[0]: "unchanged", order[1]: "unchanged"})

    def test_codex_toml_readonly_inspection_and_deepseek_manual_mcp(self):
        (self.d / ".codex").mkdir()
        (self.d / ".codex/AGENTS.md").write_text("# codex rules\n")
        self._seed_key("codex")
        (self.d / ".dsh").mkdir()
        (self.d / ".dsh/AGENTS.md").write_text("# dsh rules\n")
        self._seed_key("deepseek-harness")

        # 1. Drifted TOML with comments must never be rewritten even when refresh_mcp=True
        toml_path = self.d / ".codex/config.toml"
        drifted_toml = (
            "# keep my comment\n"
            'model = "o3"\n\n'
            "[mcp_servers.whyweft]\n"
            'command = "/old/python3"\n'
            f'args = ["-P", "-m", "whyweft", "mcp", "--credential", "{self.run / "codex" / "whyweft.key"}"]\n\n'
            "[mcp_servers.whyweft.env]\n"
            'PYTHONPATH = "/old/src"\n'
        )
        toml_path.write_text(drifted_toml)
        r1 = hosts.upgrade_hosts(self.d, ["codex", "deepseek-harness"], refresh_mcp=True)
        self.assertEqual(toml_path.read_text(), drifted_toml)
        self.assertEqual(r1["skipped"], {"codex": "manual-mcp", "deepseek-harness": "manual-mcp"})
        self.assertEqual(r1["hosts"], {"codex": ["instruction"], "deepseek-harness": ["instruction"]})
        self.assertEqual(set(r1["drift"]["codex"]), {"command", "PYTHONPATH"})
        self.assertEqual(r1["diagnostics"]["codex"]["mcp"]["status"], "drift")
        self.assertEqual(r1["diagnostics"]["deepseek-harness"]["mcp"]["status"], "manual-check-required")

        # 2. Matching TOML reports ok with zero drift
        expected_src = str(Path(bridge.__file__).resolve().parents[1])
        ok_toml = (
            "[mcp_servers.whyweft]\n"
            f'command = "{sys.executable}"\n'
            f'args = ["-P", "-m", "whyweft", "mcp", "--credential", "{self.run / "codex" / "whyweft.key"}"]\n'
            "[mcp_servers.whyweft.env]\n"
            f'PYTHONPATH = "{expected_src}"\n'
        )
        toml_path.write_text(ok_toml)
        r2 = hosts.upgrade_hosts(self.d, ["codex"])
        self.assertEqual(r2["drift"], {})
        self.assertEqual(r2["diagnostics"]["codex"]["mcp"]["status"], "ok")

        # 3. Missing whyweft table reports missing-entry
        toml_path.write_text('model = "o3"\n')
        r3 = hosts.upgrade_hosts(self.d, ["codex"])
        self.assertEqual(r3["diagnostics"]["codex"]["mcp"]["status"], "missing-entry")

        # 4. Broken TOML reports invalid-config safely without altering file
        broken_toml = "[mcp_servers.whyweft\ncommand = [\n"
        toml_path.write_text(broken_toml)
        r4 = hosts.upgrade_hosts(self.d, ["codex"])
        self.assertEqual(r4["diagnostics"]["codex"]["mcp"]["status"], "invalid-config")
        self.assertEqual(toml_path.read_text(), broken_toml)

        # 5. Symlinked TOML is never followed
        target = self.d / "outside.toml"
        target.write_text(ok_toml)
        toml_path.unlink()
        toml_path.symlink_to(target)
        r5 = hosts.upgrade_hosts(self.d, ["codex"])
        self.assertEqual(r5["diagnostics"]["codex"]["mcp"]["status"], "invalid-config")
        self.assertEqual(r5["diagnostics"]["codex"]["mcp"]["detail"], "symlink")

    def test_legacy_antigravity_block_upgrades_cleanly_for_gemini_and_unknown_host(self):
        self.assertEqual(hosts.managed_block("gemini"), hosts.managed_block("antigravity"))
        (self.d / ".gemini").mkdir()
        gemini_md = self.d / ".gemini/GEMINI.md"
        legacy_ag = (
            "# user notes\n\n"
            f"{hosts.START}\n"
            "## Whyweft 长期记忆（系统托管 v1.4.0，勿手改）\n"
            "MCP 不可用时报告缺口，仅用 antigravity 已授权的 client check 自检。\n"
            f"{hosts.END}\n"
        )
        gemini_md.write_text(legacy_ag)
        (self.d / ".gemini/settings.json").write_text("{}")
        (self.d / ".gemini/config").mkdir()
        (self.d / ".gemini/config/mcp_config.json").write_text("{}")
        self._seed_key("gemini")
        self._seed_key("antigravity")

        dry = hosts.upgrade_hosts(self.d, ["gemini", "antigravity", "mystery"], dry_run=True)
        self.assertEqual(dry["hosts"], {"gemini": ["instruction", "mcp"], "antigravity": ["mcp"], "mystery": "unknown-host"})
        self.assertEqual(dry["diagnostics"]["mystery"], {"status": "unknown-host"})
        self.assertEqual(gemini_md.read_text(), legacy_ag)

        applied = hosts.upgrade_hosts(self.d, ["gemini", "antigravity", "mystery"])
        self.assertEqual(applied["hosts"], dry["hosts"])
        self.assertIn("# user notes", gemini_md.read_text())
        self.assertEqual(gemini_md.read_text().count(hosts.START), 1)
        self.assertIn("gemini / antigravity", gemini_md.read_text())
        self.assertEqual((Path(applied["backup"]) / "gemini" / "GEMINI.md").read_text(), legacy_ag)

    def test_malformed_markers_or_json_leave_both_files_untouched(self):
        (self.d / ".gemini").mkdir()
        gemini_md = self.d / ".gemini/GEMINI.md"
        broken_md = hosts.END + "\n保留用户文本\n" + hosts.START
        gemini_md.write_text(broken_md)
        settings = self.d / ".gemini/settings.json"
        settings.write_text('{"mcpServers":{}}')
        self._seed_key("gemini")

        for dry_run in (True, False):
            with self.assertRaises(ValueError):
                hosts.upgrade_hosts(self.d, ["gemini"], dry_run=dry_run)
            self.assertEqual(gemini_md.read_text(), broken_md)
            self.assertEqual(settings.read_text(), '{"mcpServers":{}}')
            self.assertFalse((self.run / "host-backups").exists())

        # Restore valid md, corrupt settings.json -> dry-run and apply both protect md
        gemini_md.write_text("# valid user notes\n")
        settings.write_text("{not-json")
        for dry_run in (True, False):
            with self.assertRaises(ValueError):
                hosts.upgrade_hosts(self.d, ["gemini"], dry_run=dry_run)
            self.assertEqual(gemini_md.read_text(), "# valid user notes\n")
            self.assertFalse((self.run / "host-backups").exists())

    def test_cli_upgrade_hosts_flags(self):
        args = cli_main.cli().parse_args([
            "upgrade-hosts", "--tools", "gemini", "codex", "--dry-run", "--refresh-mcp"
        ])
        self.assertEqual(args.tools, ["gemini", "codex"])
        self.assertTrue(args.dry_run)
        self.assertTrue(args.refresh_mcp)
        with patch.object(hosts, "upgrade_hosts", return_value={"ok": True}) as mock_fn:
            out = args.handler(self.d, args)
        self.assertEqual(out, {"ok": True})
        mock_fn.assert_called_once_with(self.d, ["gemini", "codex"], dry_run=True, refresh_mcp=True)

    def test_five_hosts_symlink_dangling_args_drift_hook_dsh_cli_and_legacy_markers(self):
        # 1. Antigravity: dangling symlink mcp_config.json and symlink credential rejected; malformed args detected.
        (self.d / ".gemini/config").mkdir(parents=True)
        ag_md = self.d / ".gemini/GEMINI.md"
        ag_md.write_text(
            "# keep\n<!-- whyweft-memory-protocol:start -->\nold\n<!-- whyweft-memory-protocol:end -->\n"
        )
        ag_cfg = self.d / ".gemini/config/mcp_config.json"
        ag_cfg.symlink_to(self.d / "missing_target.json")
        self._seed_key("antigravity")
        with self.assertRaises(ValueError):
            hosts.upgrade_hosts(self.d, ["antigravity"], dry_run=True)
        ag_cfg.unlink()
        expected_ag = bridge.mcp_server(self.run / "antigravity" / "whyweft.key")
        ag_cfg.write_text(json.dumps({
            "mcpServers": {
                "whyweft": {
                    "command": expected_ag["command"],
                    "args": ["--credential", str(self.run / "antigravity" / "whyweft.key")],
                    "env": dict(expected_ag["env"]),
                }
            }
        }))
        ag_dry = hosts.upgrade_hosts(self.d, ["antigravity"], dry_run=True)
        self.assertTrue(ag_dry["diagnostics"]["antigravity"]["instruction"]["legacy_markers"])
        self.assertIn("args", ag_dry["drift"]["antigravity"])
        self.assertEqual(ag_dry["diagnostics"]["antigravity"]["mcp"]["status"], "drift")

        # Symlinked credential pointing to another host must be rejected.
        self._seed_key("codex")
        (self.run / "antigravity/whyweft.key").unlink()
        (self.run / "antigravity/whyweft.key").symlink_to(self.run / "codex/whyweft.key")
        with self.assertRaises(ValueError):
            hosts.upgrade_hosts(self.d, ["antigravity"], dry_run=True)

        # 2. Claude: UserPromptSubmit hook inspection (ok / missing-hook / invalid-config).
        (self.d / ".claude").mkdir()
        (self.d / ".claude/CLAUDE.md").write_text(hosts.managed_block("claude") + "\n")
        self._seed_key("claude")
        (self.d / ".claude.json").write_text(json.dumps({
            "mcpServers": {"whyweft": bridge.mcp_server(self.run / "claude" / "whyweft.key")}
        }))
        claude_settings = self.d / ".claude/settings.json"
        claude_settings.write_text(json.dumps({
            "hooks": {"UserPromptSubmit": [{"hooks": [{"type": "command", "command": "whyweft hook"}]}]}
        }))
        c_ok = hosts.upgrade_hosts(self.d, ["claude"], dry_run=True)
        self.assertEqual(c_ok["diagnostics"]["claude"]["status"], "ok")
        self.assertEqual(c_ok["diagnostics"]["claude"]["hook"]["status"], "ok")

        claude_settings.write_text("{malformed")
        c_bad = hosts.upgrade_hosts(self.d, ["claude"], dry_run=True)
        self.assertEqual(c_bad["diagnostics"]["claude"]["hook"]["status"], "invalid-config")
        self.assertEqual(c_bad["diagnostics"]["claude"]["status"], "invalid-config")

        # 3. Codex: config.toml as a directory reports invalid-config at both mcp and top level.
        (self.d / ".codex").mkdir()
        (self.d / ".codex/AGENTS.md").write_text(hosts.managed_block("codex") + "\n")
        (self.d / ".codex/config.toml").mkdir()
        codex_dir = hosts.upgrade_hosts(self.d, ["codex"], dry_run=True)
        self.assertEqual(codex_dir["diagnostics"]["codex"]["mcp"]["status"], "invalid-config")
        self.assertEqual(codex_dir["diagnostics"]["codex"]["mcp"]["detail"], "not-a-file")
        self.assertEqual(codex_dir["diagnostics"]["codex"]["status"], "invalid-config")

        # 4. DeepSeek Harness: readonly CLI inspection (ok / not-executable / drift / symlink).
        (self.d / ".dsh").mkdir()
        (self.d / ".dsh/AGENTS.md").write_text(hosts.managed_block("deepseek-harness") + "\n")
        self._seed_key("deepseek-harness")
        dsh_cli = self.run / "deepseek-harness/whyweft"
        expected_src = str(Path(bridge.__file__).resolve().parents[1])
        dsh_cli.write_text(f'#!/bin/sh\nPYTHONPATH="{expected_src}" exec python3 -m whyweft "$@"\n')
        dsh_cli.chmod(0o700)
        dsh_ok = hosts.upgrade_hosts(self.d, ["deepseek-harness"], dry_run=True)
        self.assertEqual(dsh_ok["diagnostics"]["deepseek-harness"]["cli"]["status"], "ok")
        self.assertEqual(dsh_ok["diagnostics"]["deepseek-harness"]["status"], "manual-mcp")

        dsh_cli.write_text('#!/bin/sh\nPYTHONPATH="/stale/whyweft/path" exec python3 -m whyweft "$@"\n')
        dsh_cli.chmod(0o700)
        dsh_drift = hosts.upgrade_hosts(self.d, ["deepseek-harness"], dry_run=True)
        self.assertEqual(dsh_drift["diagnostics"]["deepseek-harness"]["cli"]["status"], "drift")
        self.assertEqual(dsh_drift["diagnostics"]["deepseek-harness"]["status"], "drift")
        self.assertIn("PYTHONPATH", dsh_drift["drift"]["deepseek-harness"])

        dsh_cli.chmod(0o600)
        dsh_noexec = hosts.upgrade_hosts(self.d, ["deepseek-harness"], dry_run=True)
        self.assertEqual(dsh_noexec["diagnostics"]["deepseek-harness"]["cli"]["status"], "not-executable")
        self.assertEqual(dsh_noexec["diagnostics"]["deepseek-harness"]["status"], "invalid-config")

        dsh_cli.unlink()
        dsh_cli.symlink_to(self.d / "outside_cli")
        dsh_link = hosts.upgrade_hosts(self.d, ["deepseek-harness"], dry_run=True)
        self.assertEqual(dsh_link["diagnostics"]["deepseek-harness"]["cli"]["status"], "invalid-cli")
        self.assertEqual(dsh_link["diagnostics"]["deepseek-harness"]["status"], "invalid-config")

        # Duplicate --credential flag in MCP args must trigger credential drift (argparse uses last).
        (self.d / ".claude/settings.json").unlink()
        claude_cred = str(self.run / "claude" / "whyweft.key")
        (self.d / ".claude.json").write_text(json.dumps({
            "mcpServers": {
                "whyweft": {
                    **bridge.mcp_server(self.run / "claude" / "whyweft.key"),
                    "args": ["-P", "-m", "whyweft", "mcp", "--credential", claude_cred,
                             "--credential", str(self.run / "codex" / "whyweft.key")],
                }
            }
        }))
        dup_cred = hosts.upgrade_hosts(self.d, ["claude"], dry_run=True)
        self.assertIn("credential", dup_cred["drift"]["claude"])
        self.assertEqual(dup_cred["diagnostics"]["claude"]["mcp"]["status"], "drift")

        # 5. WorkBuddy: symlinked .workbuddy or directory mcp.json never silently passes as ok.
        wb_target = self.d / "wb_real"
        wb_target.mkdir()
        (self.d / ".workbuddy").symlink_to(wb_target)
        with self.assertRaises(ValueError):
            hosts.upgrade_hosts(self.d, ["workbuddy"], dry_run=True)
        (self.d / ".workbuddy").unlink()
        (self.d / ".workbuddy/user-one-personal").mkdir(parents=True)
        (self.d / ".workbuddy/mcp.json").mkdir()
        self._seed_key("workbuddy")
        with self.assertRaises(ValueError):
            hosts.upgrade_hosts(self.d, ["workbuddy"], dry_run=True)


if __name__ == "__main__":
    unittest.main()
