# Whyweft 项目交接文档

**2026-12-26 · 固定接续分支 [handoff](https://github.com/Gankidea/whyweft/tree/handoff)**

Knolo 调研、优先级确认、五批实现、6 模块深度加固与独立盲审收口已推送至 `origin/handoff`（云端 CI 三矩阵 217/217 零跳过全绿）。2026-12-25 至 2026-12-26 已真实证实 P1 跨端读取回执、Antigravity 独立端主仓核心闭环与 DeepSeek 2/3 通道，本机主力验收宿主由本人收窄为 **Antigravity / DeepSeek Harness / Codex**。随后已在本地 `handoff` 完成 **V2 四批次架构重构（Batch R1–R4）与独立盲审收口修复**（协议升级至 `1.5.0`、SQLite Schema v3、22 个测试模块 **289/289** 零跳过全绿，尚未推送，待本人一站式审阅批准）。新会话可直接复制[接续提示词](#新对话接续-prompt)。文末保留旧版验收和原始假设。

## 当前状态

| 核对项 | 2026-12-26 V2 四批交付与独立盲审收口实查结果 |
|---|---|
| 已推送基线（`origin/handoff`） | `1218e6576f36c30682b720b5a55ba371d0d3c7cb`（含 `b2a74a5` 6 模块深度加固与 `1218e65` 独立盲审 3 项 P2 修复）。GitHub Actions 云端 Run `51726859118` 三矩阵（Ubuntu 3.11 / Ubuntu 3.13 / macOS 3.13）一次全部通过且 **217/217 零跳过**。 |
| 本地 `handoff` 待推送增量 | 基于 `1218e65` 新增 6 笔本地提交：`de8bacb`（真实宿主实测与跨端回执归档）+ `0382751`（Batch R1 零空目录作用域布局与 1:1 阅读镜像）+ `1bbe955`（Batch R2 卡片软校验、智能摘要与 `normalize-cards`）+ `4afb24a`（Batch R3 四态生命周期、Schema v3 与只读 `audit-purge`）+ `4a3dd11`（Batch R4 全景概览、白名单显式切项目、本机纯计数提醒与协议 `1.5.0`）+ 本轮独立盲审 7 项 P1/P2 修复与 `HANDOFF.md` 收口。**全部仅落本地 `handoff`，尚未执行 `git push`**，待本人审阅批准后推送。 |
| `main` 与版本 | 本地 `main` 为 `14824d2839515986b84cbe918f41c17fb75d7b9b`，远端 `origin/main` 为 `c9279855f2a2d52e1dcbdd49045983a32f5dca8e`，均零触碰；`v1.6.0` 标签（tag 对象 `8a51debaf71cf35e4c254f7c545d3dbd76da0e99` 指向 `3d1cab8d1458a9fdf972bbcbcd5daf209169b6a0`）未改动。源码仍报告软件版本 `whyweft 1.6.0`（未发新版），协议版本已演进至 `1.5.0`，SQLite 索引为 Schema v3。 |
| 本地 5 道全量门禁 | 全部通过且零跳过：静态白名单/纯标准库护栏（45 个 `.py` 纯标准库文件、61 个白名单受跟踪文件，Python 3.11 语法全兼容）、版本校验 `whyweft 1.6.0`、隔离演示 **6/6**、全量单测 22 个模块 **289/289** 零跳过（较 `1218e65` 新增 72 项）、16 项本机忽略条目完整保留。 |
| 变更范围与白名单 | 严格白名单 `.gitignore` 精确放行公开源码、测试与治理文件；全部 16 项本机忽略条目完整保留，零私密/本机绝对路径入仓。纯 Python 3.11+ 标准库、零第三方依赖。 |
| 本机运行目录与宿主配置 | 保持独立管理、零触碰（未部署运行目录、未修改真实宿主配置、未直读真实库或 `Private/`、未提交测试记录）。本人终端只读 `doctor --agents` 已核实：4 个宿主 MCP 配置均准确指向本机运行目录 `~/.local/share/whyweft/runtime`（无真实路径漂移），5 份受管指令块当前为 `1.4.1`（待本人批准升级运行目录后再用 `ww upgrade-hosts` 同步至 `1.5.0`），活跃授权 6 份、已过期 0、24h 临期 0。 |

交接提交的完整哈希以本地最新提交或推送后回执为准。可用 `git log -1 --format=%H -- HANDOFF.md` 找到当前分支最近一次交接，再用 `git rev-parse HEAD origin/handoff main origin/main` 和 `git ls-remote origin refs/heads/handoff refs/heads/main 'refs/tags/v1.6.0^{}'` 核对实时尖端。后续若有新提交先看差异，勿按表中旧值重置分支。

## 本人明确提出的要求

- 按 K3 → K1 → K2 → K5 → K4 吸收 Knolo 的轻量能力。坚持本地优先、Python 标准库零第三方依赖、白名单和人工审批。保留 Git SSH 签名及本人 OpenPGP 审批边界，不引入独立二进制容器或多语言运行时。
- 统一旧记忆阅读格式、后续命名、读取与增量修订规则，过滤低价值提交。旧原件只生成五组阅读文件和迁移预览，正式改动留给本人签署。
- 核实六项 Agent 能力，分别交付其他宿主的适配提示词和 Muse 的审核提示词。将自主触发、按提示调用、CLI 降级、入队、同步、读取、审核和生效分开取证。
- **本机目标宿主范围收窄（本人明确决策）**：Claude Code 与 WorkBuddy 日常极少使用，**不再纳入本机日常验收范围**（历史单测与代码兼容性照常保持；`claude`/`workbuddy` 既有授权仍有效，如需最小权限吊销由本人自行执行 `revoke-grant`）。本机主力目标宿主聚焦三款：**Antigravity / DeepSeek Harness / Codex**。
- 严格边界：证据归档仅在本地 `handoff` 完成，**严禁未经本人批准执行 `git push`**；仍严禁合并或改写 `main`、改打 `v1.6.0` 标签、部署或升级本机运行目录、修改真实宿主配置、重装服务或发版（主线合并、`v1.6.x` 发版与本机运行目录升级均需本人另行明确授权）。保留无关改动、个人文档、未跟踪文件、受保护文件和真实训练数据。禁止直读库目录、私人资料、凭证或签名配置，禁止跨工具借用授权、初始化真实库、代签或删除正式记忆。

## 已验收的交付

- **V2 四批次核心架构重构与独立盲审收口（本地 `handoff` 待本人批准推送，`0382751`..`HEAD`）**：
  - **Batch R1（`0382751`，简洁目录、零空目录与 1:1 阅读镜像）**：[layout.py](whyweft/layout.py)、[library.py](whyweft/library.py)、[doctor.py](whyweft/doctor.py) 落地零预建空目录与 `0700`/`O_NOFOLLOW` 懒创建（`Private/` 零子目录预建、`Workspace/` 仅建 `vcs/`、`Brain/` 仅建 `99_系统/`），新卡落 `global/<五组>/` 与 `projects/<scope>/<五组>/`、非活跃卡归入 `<scope>/_archive/` 并自动裁剪空壳目录；`validate_card_path()` 完整兼容 V1/V1.6/V2 三代路径并严守 `01_身份` 隔离；增强 `ww compact-layout` 结构化预览（`plan`/`remove_indexes`/`remove_empty_dirs`/`preserved_custom_files`）与单提交迁移；`ww library` 与 `Brain/` 形成 1:1 阅读镜像（[test_layout.py](tests/test_layout.py) 10 项）。
  - **Batch R2（`1bbe955`，卡片规范化、`## 结论` 智能摘要与 `ww normalize-cards`）**：新增 [normalize.py](whyweft/normalize.py)，支持 `domain/topic` 主题规范、`对象：结论` 标题范式与 `3+1` 极简骨架（`## 结论`/`## 依据`/`## 适用边界`/`## 关联与演进`）；`submit` 非阻断软校验与 `【scope·group】` 前缀剥离；`open`/`search` 及阅读副本优先提取 `## 结论` 纯文本摘要并严守字节上限；提供 `ww create/edit --template` 及严格只读 `--export-plan` / `--plan` 预览 / `--apply REVIEWED_HEAD`（支持 `--cascade-deps` 级联更新下游 `depends_on`）离线规范化工具（[test_normalize.py](tests/test_normalize.py) 19 项）。
  - **Batch R3（`4afb24a`，四态生命周期、SQLite Schema v3 与只读 `ww audit-purge`）**：[search.py](whyweft/search.py) 升级 Schema v3（独立 `status` 列与无损自动重建），完整支持 `active`/`demoted`/`superseded`/`revoked` 四态与 `search(include_demoted=true)` 历史降权追溯（`revoked` 严格不可见、`mark` 仅计活跃卡）；[store.py](whyweft/store.py) 落地 `ww demote`（单卡/`--expired`/`--preview`/`--apply`/`--grace-days`）、`ww supersede`（双向指针 `superseded_by`/`supersedes_cards`）、`create/approve --supersedes`、`withdraw --reason` 与 `restore` 省略 `<commit>` 便捷恢复；[maintenance.py](whyweft/maintenance.py) 新增严格只读零写盘的 `ww audit-purge` 泄露面定位工具（[test_lifecycle.py](tests/test_lifecycle.py) 22 项）。
  - **Batch R4（`4a3dd11`，检索全景、白名单显式切项目、本机提醒与协议 `1.5.0`）**：[api.py](whyweft/api.py) 与 [retrieval.py](whyweft/retrieval.py) 在 `open({})` 6144 B 预算内新增 `project_index`/`subjects`/`scope_source` 及 `search(index_only=true, offset=...)` 4 KiB 分页清单；[bridge.py](whyweft/bridge.py) 落地默认关闭的白名单显式切项目开关（`grant --allow-project-select`、`grant-policy --project-select on|off`），统一拒绝文案零白名单泄露，`submit` 双重锁定 `expected_scope == project` 且禁投 `global`；[maintenance.py](whyweft/maintenance.py) 落地纯整数计数、4 小时冷却去重与参数化 `osascript` 的 `ww alert`（及 `tick/schedule --notify`）；协议升级至 `1.5.0`（[test_v2_retrieval_and_alert.py](tests/test_v2_retrieval_and_alert.py) 21 项）。
  - **本轮独立盲审收口（0 P0 / 2 P1 / 5 P2 全部修复并回归验证）**：修复 `store.submit()` 剥离展示前缀前未对原始标题执行 `safe()` 敏感拦截、修复 `maintenance.alert()` 打开 SQLite 未强制 `?mode=ro` 与冷却状态文件缺少体积/损坏/时钟回拨/符号链接容错、修复 `layout.ensure_private_sub()` 先验路径穿越校验、补齐 `maintenance.audit_purge()` 对 `home`/`Workspace` 符号链接防护、对齐 `library.py` 阅读摘要优先取 `## 结论` 段、阻断使用已过期卡作为 `supersede` 替代目标、`demote --expired` 互斥校验与 `normalize-cards` 级联去重及 `scope_active` 防御性排除 `01` 分类；新增 5 组回归与极限压测，本地 5 道门禁 **289/289 零跳过**全绿。
- **开源治理与云端合成 CI（已推送至 `origin/handoff` `1218e65`）**　在 `14824d2` → `edfd200` 基础上，`6ba379d`、`5b19ab8` 与 `0c096e3` 落仓 Apache-2.0 [LICENSE](LICENSE)、[SECURITY.md](SECURITY.md)、[CONTRIBUTING.md](CONTRIBUTING.md) 与纯标准库合成 CI（[.github/workflows/ci.yml](.github/workflows/ci.yml)、[scripts/ci_check.py](scripts/ci_check.py)），并修复并发服务器排空与 Linux ext4 inode 复用边界。随后 `b2a74a5` 与 `1218e65` 已获授权推送至 `origin/handoff`，GitHub Actions Run `51726859118` 三矩阵（Ubuntu 3.11 / Ubuntu 3.13 / macOS 3.13）一次全部通过且 **217/217 零跳过**。
- **离线合成实验 A 与实验 B（已推送至 `origin/handoff` `6ba379d`）**　实验 A 在 [activity.py](whyweft/activity.py) 落地 `OVERDUE_RESERVE = 64` 逾期保留配额（[test_activity.py](tests/test_activity.py) 新增 3 项回归），防止高并发新任务驱逐已逾期漏提；实验 B 在 [test_evidence.py](tests/test_evidence.py) 锁定 `read(evidence=true)` 显式 `depends_on` 依赖闭包边界，确保不自动混入无显式建边的同 `subject` 卡片或未核实 `pending` 冲突。
- **6 模块深度离线加固与独立盲审收口（已推送至 `origin/handoff` `1218e65`）**　`b2a74a5` 对 [activity.py](whyweft/activity.py)、[doctor.py](whyweft/doctor.py)、[hosts.py](whyweft/hosts.py)、[layout.py](whyweft/layout.py)、[maintenance.py](whyweft/maintenance.py)、[receipts.py](whyweft/receipts.py) 实施边界与安全加固（畸形时间戳/自读/提案筛选元信息、`doctor --agents` 跨端聚合与多故障共存告警、五宿主符号链接/悬空链接/参数漂移/Claude Hook/DSH CLI 体检、目录整理 NFC 大小写冲突与嵌套空目录清理、加密备份 `unbundle`+`fsckObjects` 与 `0600` 预建零明文残留、审核回执 `target`/`base` 导出与 `held` 基线过期元信息及损坏 `last-sync.json` 容错）。随后独立盲审确认 **0 P0 / 0 P1**，最小化修复 **3 项 P2**（`1218e65`：DSH CLI `not-executable` 误报正常与 `drift_fields` 缺失及无界读取、`_extract_credential` 重复参数绕过与非 UTF-8/符号链接指令错归类、`doctor.py` 非普通文件 `search.json` 与无界/深层嵌套 JSON 崩溃风险）并补齐回归单测。本地 5 道全量门禁与云端 Run `51726859118` 三矩阵均通过（版本 `whyweft 1.6.0`、演示 **6/6**、18 个测试模块 **217/217** 零跳过、16 项本机忽略条目完整保留）。[历史验收记录](VERIFICATION.md)中的 135 项是 `v1.6.0` 发布基线。
- **P1-1 跨端读取回执与授权健康基线（2026-12-25 至 2026-12-26 端到端真实证实）**　本人终端运行 `doctor --agents --proposal p_faec2fe0ef96116bd7cbe661323195b8` 实测返回 `proposal_filter: { matched: true, count: 2 }`，`deliveries` 含 2 条真实 `coverage: "full"` 跨端读取回执（均针对 `codex` 尚未审核的候选 `p_faec2fe0ef96116bd7cbe661323195b8` rev 1）：
  - `sender: codex` → `reader: antigravity`（`revision: 1, coverage: full`，经 Orca 主仓原生 MCP 完整读取）；
  - `sender: codex` → `reader: deepseek-harness`（`revision: 1, coverage: full`，经主仓项目只读 CLI 完整读取）。
  同时核实五端授权健康基线：活跃 6 份、已过期 0、24h 临期 0、`permissions_ok: true`、`outstanding: 0, overdue: 0`；5 份受管指令块均为 `1.4.1`，`claude.hook` 与 `deepseek-harness.cli` 均 `ok`；4 个宿主 MCP 配置均准确指向本机运行目录 `~/.local/share/whyweft/runtime`（无真实路径漂移）。
- **P0-3 Antigravity 独立端实测（2026-12-25 至 2026-12-26 主仓核心闭环证实，揭示双服务根因）**　分两轮核实：
  - **第 1 轮（自然开场「你好」）**：**自动触发证实**——SessionStart 注入全局与项目两条开场提醒后，未提记忆词即自发调用 `open({})`；实测全局 `whyweft` MCP 因独立端常驻进程 `cwd` 未绑定主仓回退 `project_scope: "global"`（15 条全局目录），随后自动降级 Antigravity 专属只读 CLI 命中 `project_scope: "whyweft"`。
  - **第 2 轮（工作区专属 MCP 核实）**：独立端**已暴露工作区专属服务 `whyweft-local_whyweft`**（第 1 轮因延迟工具发现未优先命中，第 2 轮按提示调用成功），直接返回 `project_scope: "whyweft"`、`global_index: 15`（未截断）、`pending: 1`（`p_faec2fe0ef96116bd7cbe661323195b8`）；实测 `open.json` 与 `submit.json` 均为 `v1.4.1`（`open` 含 `task`/`expect_stage`，`submit` 含必填 `task`/`stage` 与可选 `expected_scope`）。
  - **明确仍待验证子项**：独立 Antigravity 非项目目录单独复验、自然任务下真实可写 `submit` 与自动漏提闭环。
- **P0-4 DeepSeek 三通道实测进展（2026-12-25 至 2026-12-26，2/3 通道通过，1/3 待测）**：
  - **项目只读 CLI（CLI 降级）——已实测通过**：主仓 `check --expect-scope whyweft`（`status=ok, project_scope=whyweft, project_read=true, global_read=true, global_index_size=15`）、主仓 `open`（`project_scope=whyweft, approved=4, pending=1, profile={}`）、主仓 `read`（完整返回 `p_faec2fe0ef96116bd7cbe661323195b8` rev 1 并产生 `coverage=full` 跨端回执）、`/tmp` 下 `check`（准确回退 `project_scope=global` 无泄漏）。
  - **DeepSeek Desktop 原生 MCP——已实测通过**：按提示调用 `open({})` 返回 `project_scope: "global"`、`pending: []`（0 条项目待审，零泄漏）。
  - **专用 Web 运行档（`DSH-Whyweft.command`）——待验证**：需配置登录/Key 后按需实测。
- **本机目标宿主范围收窄与 Codex 额度窗口**　本人明确确认 Claude Code 与 WorkBuddy 日常极少使用，退出本机日常验收范围（代码兼容与单测照常保持；`claude`/`workbuddy` 既有授权仍有效，如需最小权限吊销由本人自行执行 `revoke-grant`）。本机主力聚焦 **Antigravity / DeepSeek Harness / Codex**；Codex 因账号额度触顶保留为**待验证**，待 `2026-12-27T05:31Z`（北京时间 13:31）额度恢复后由本人补测 `v1.4.1` 参数与自然增量 `submit` 闭环。
- **记忆整理**　2026-12-22 阅读副本实测 60 个链接有效，其中 45 条当时可检索、15 条待复核。五组按需建目录，计划组当时为空。预览列出 16 个可在迁移后清理的旧目录。数量仅代表当日快照。旧原件、版本和签名历史保留。双设备签名同步、路径冲突及失败回滚使用[合成用例](tests/test_vcs.py)验证。
- **读写规则**　按主题检索，按 ID 和整数版本读取。按[统一命名与修订规则](AGENT-GUIDE.md#统一检索和命名)复用 `subject`，更新时提供 `target` 和 `base`。带 `expected_scope` 的提交核对范围、旧版和增量。低价值、无变化或已待审的内容可能返回 `skipped`，不得换标识重投。旧入口保留离线兼容，缺少同主题校验。
- **真实调用与记忆交付**　Codex 已观察到自然任务开场、检索和定版读取。12 月 22 日另一次明确触发的交付已入队，并在 15:35（UTC+8）核实进入同步确认分支且移出队列。12 月 25 日按原候选与正式 ID 的映射核对，正式版本已审核可读。旧候选不能继续用于未核实读取测试。
- **宿主与审核材料**　前次写入五份受管指令并通过幂等检查。两个独立提示词、可刷新看板及 Knolo 架构对比保存在本机交付目录。带有设备时间和候选标识的文件不进入公开仓库。旧提示词中固定的候选仅供历史核对。跨端测试请选当前仍未核实的真实候选。

### 六项能力与证据边界

下表综合 2026-12-25 至 2026-12-26 真实宿主实测、本人终端只读 `doctor --agents` 诊断和[活动测试](tests/test_activity.py)、[多客户端测试](tests/test_v13.py)、[体检测试](tests/test_doctor.py)、[宿主测试](tests/test_hosts.py)。合成身份已覆盖协议、漂移与故障边界，真实宿主逐端区分已证实与待验证子项。

| 优先级与能力 | 已实现及真实观测 | 尚不能证明的事项 |
|---|---|---|
| P0 调用健康 | `doctor --agents` 可见开场、搜索、读取、提交、跳过、最近失败及跨工具聚合 `summary`。Codex 有历史项目调用记录；Antigravity 独立端第 1 轮自然「你好」已证实自发调用 `open({})`（全局回退后自动降级 CLI 命中 `whyweft`），第 2 轮直调工作区专属 `whyweft-local_whyweft` 命中 `whyweft`；DeepSeek 项目只读 CLI 与 Desktop 原生 MCP 均已实测通过。Claude Code 与 WorkBuddy 已退出本机日常验收。 | 活动仍按工具聚合，无法直接区分同工具多会话归属。Antigravity 独立端非项目目录复验与自然任务可写 `submit`、Codex 额度恢复后的 `v1.4.1` 复测、DeepSeek 专用 Web 运行档（`DSH-Whyweft.command`）仍待实测。 |
| P0 沉淀遗漏 | 用 `task` 与 `expect_stage` 登记，同工具、项目、任务和阶段匹配才关闭预期。满 900 秒计逾期，跳过单列；已落地 `OVERDUE_RESERVE=64` 防并发驱逐。本人终端 `doctor --agents` 实查 `outstanding: 0, overdue: 0`。 | 未登记的任务不在统计内。零逾期不能证明所有交付都已提交；Antigravity 独立端与 Codex 在自然任务下的真实可写 `submit` 与自动漏提闭环仍待取证。 |
| P0 DeepSeek 项目范围 | **2/3 通道已实测通过**：项目只读 CLI 主仓 `check`/`open`/`read` 命中 `whyweft`（`global_index_size=15`、`approved=4, pending=1`、`read` 产出 `coverage=full` 跨端回执）且 `/tmp` 下 `check` 准确回退 `global` 零泄漏；Desktop 原生 MCP 调用 `open({})` 返回 `global` 且 `pending: []` 零泄漏。 | 专用 Web 运行档（`DSH-Whyweft.command`）尚未配置登录/Key 实测（待按需验证）；Desktop 原生 MCP 仍不随工作区切换项目。 |
| P1 授权临期 | 开场 `grant_warning` 及 24 小时统计已实现，`doctor --agents` 区分 `active_tools`/`expiring_24h_tools`/`expired_only_tools`/`ungranted_tools`。本人终端实查：活跃授权 6 份、已过期 0、24h 临期 0、`permissions_ok: true`；4 个宿主 MCP 均指向 `~/.local/share/whyweft/runtime` 无漂移。`claude`/`workbuddy` 既有授权仍有效，如需最小权限吊销由本人自行执行 `revoke-grant`。 | 授权计数不代表宿主当前在线。临期告警有合成测试，**授权 24h 临期自然窗口**尚未在真实环境触发。 |
| P1 跨端交付 | **端到端真实证实**：本人终端运行 `doctor --agents --proposal p_faec2fe0ef96116bd7cbe661323195b8` 返回 `proposal_filter: { matched: true, count: 2 }`，`deliveries` 含 2 条真实 `coverage: "full"` 跨端回执（均为 `codex` 待审候选 rev 1：`codex` → `antigravity` 经 Orca 原生 MCP、`codex` → `deepseek-harness` 经主仓项目只读 CLI）。 | 需在下一次真实增量交付时，配合自然任务可写 `submit` 闭环复验从入队、同步、跨端读取到审核生效的全链（无增量不制造候选）。 |
| P1 协议统一 | 5 份受管指令块经实查均为 `1.4.1`，`claude.hook` 与 `deepseek-harness.cli` 均 `ok`，4 个宿主 MCP 配置无路径漂移；Antigravity 独立端实测 `whyweft-local_whyweft` 的 `open.json` 与 `submit.json` 均为 `v1.4.1`（含 `task`/`expect_stage`/`stage`/`expected_scope`）。 | Codex 待 `2026-12-27T05:31Z`（北京时间 13:31）额度恢复后补测 `v1.4.1` 参数与自然增量 `submit`；Antigravity 独立端自然任务可写 `submit` 闭环尚待证实。 |

## 已实现但待复核的内容与执行顺序

按下列顺序由本人批准或真机/独立端配合取证。无相应授权或缺少外部输入时保留未验证状态，继续其他独立项。

| 顺序 | 工作与验收条件 | 外部依赖 |
|---|---|---|
| 1 | **三主力宿主剩余实测补齐（Antigravity / DeepSeek Harness / Codex）**：① Antigravity 独立端补测非项目目录单独复验（确认回退 `global` 零泄漏）以及自然任务下真实可写 `submit` 与自动漏提闭环；② Codex 待 `2026-12-27T05:31Z`（北京时间 13:31）额度恢复后，由本人补测 `v1.4.1` 参数（`task`/`expect_stage`/`expected_scope`）与自然增量 `submit` 闭环；③ DeepSeek 专用 Web 运行档（`DSH-Whyweft.command`）待配置登录/Key 后按需实测（项目只读 CLI 与 Desktop 原生 MCP 已通过）。（Claude Code 与 WorkBuddy 已退出本机日常验收范围；既有授权如需最小权限吊销由本人自行执行 `revoke-grant`。） | 独立新会话、Codex 额度重置（`2026-12-27T05:31Z`）、DSH Web 登录/Key 配置；无真实增量不制造测试候选 |
| 2 | **P1-1 授权 24h 临期自然窗口观察**：当前活跃授权 6 份、已过期 0、24h 临期 0；待真实授权自然进入 24 小时临期窗口时，核实开场 `grant_warning` 与 `doctor --agents` 的 `expiring_24h_tools` 表现。 | 真实授权自然进入 24h 临期窗口（不人工篡改授权制造临期） |
| 3 | **P1-3 Muse 独立审核对照与真机 R1 手机 OpenPGP 签署**：Muse 独立对照宿主报告和回执（批次 `partial` 必须逐项读 `results`，`held`、`sync_pending`、`stale_sync` 均不能报生效）。真机 R1 由本人完成手机 OpenPGP 签署和回传，仅用 `status` 复查，单项 `approved` 且 `effective=true` 才算生效。 | Muse 审核端或脱敏报告、真机、本人 OpenPGP 签署和同步通道。审核角色不自动拥有授权 |
| 4 | **P1-4 全端升级后真实库 V2 目录精简与卡片规范化（本人预览 + 亲自签名）**：所有同步端升级至 V2 后，本人在自己终端依次执行 `ww compact-layout`（预览并 `--apply REVIEWED_HEAD` 迁移至 `global/`/`projects/<scope>/`/`_archive/` 并清理空壳旧目录）与 `ww normalize-cards --export-plan` → 审阅编辑 → `--plan` 预览 → `--apply REVIEWED_HEAD [--cascade-deps]` 完成存量卡片规范化与过时/冗余卡降级或替代（`Private/` 由本人按需自整理）。详见[维护手册](MAINTENANCE.md#整理旧目录)。 | 所有同步端先升级，记忆库干净（含无 `.DS_Store`/未跟踪/暂存残留），本人确认新预览并亲自签署。代码仓 HEAD 不能替代记忆库 HEAD |
| 5 | **真实加密备份离线隔离验真**：按[备份验真流程](MAINTENANCE.md#加密备份与隔离恢复)由本人在隔离环境对真实加密备份运行 `ww verify-backup`，核实可解密、`git bundle verify` 与 `unbundle`+`fsckObjects` 通过且零明文残留。 | 本人控制的真实备份、恢复材料和独立环境。现有自动化只覆盖合成备份 |
| 6 | **本地 `handoff` 推送跑云端 CI、`main` 合并 / 发版 / 本机运行目录升级与协议 `1.5.0` 同步**：① 批准将本地 `handoff`（`1218e65..HEAD` 6 笔提交）推送至 `origin/handoff` 触发三矩阵云端 CI；② 评估合入 `main`、发版与升级本机运行目录 `~/.local/share/whyweft/runtime`；③ 升级后运行 `ww upgrade-hosts --dry-run` 核对并同步五宿主受管协议块至 `1.5.0`，按需为常驻桌面端/独立端显式开启 `grant-policy --project-select on` 与 `ww alert --notify` / `ww schedule --notify`。 | 本人分别明确授权推送、合并、发版、运行目录升级与宿主开关调整 |

## 确认缺失的功能

下列范围按当前 `handoff` 仓库核对。后续建设需单独确定优先级。

| 缺口与依据 | 验收条件 | 外部依赖 |
|---|---|---|
| 未登记任务的自动漏提检测。[活动记录](whyweft/activity.py)只接收显式预期。 | 真正的任务完成信号可与阶段回执匹配，普通问答与跳过不误报。 | 宿主可提供可靠结束信号与稳定任务标识。 |
| DeepSeek Desktop 尚未在真实宿主验证白名单显式切项目闭环（源码已在 [bridge.py](whyweft/bridge.py) 落地 `--allow-project-select` + `project` 参数，待运行目录升级并获本人开启后实测）。 | 启用白名单切项目后原生会话可按 `project` 切换已授权项目，未授权/未开启均拒绝零泄露。 | 运行目录升级至 V2、本人显式开启 `--project-select on` 并完成真实会话复测。 |
| 跨设备/手机端外部主动通知（本机 macOS 纯计数提醒 `ww alert --notify` 已在 [maintenance.py](whyweft/maintenance.py) 落地，跨设备与手机审核推送仍需独立通道）。 | 在选定外部渠道仅发送脱敏提示，重复事件不刷屏，失效后可撤销，保持本人审批。 | 本人选定外部通知渠道并授权，真机联调。 |

## 优化建议

| 证据强度 | 建议与验证办法 | 依赖 |
|---|---|---|
| 已有证据 | Antigravity 独立端已同时暴露全局 `whyweft` 与工作区专属 `whyweft-local_whyweft` 两个 MCP 服务；实测第 1 轮自然开场因延迟工具发现未优先命中 `whyweft-local_whyweft`，先调全局 `whyweft` 回退 `global` 再降级只读 CLI 才命中 `whyweft`，第 2 轮按提示直调 `whyweft-local_whyweft` 即一次命中。建议探索在独立端首轮优先发现并调用延迟加载的 `whyweft-local_whyweft`，避免先走全局回退再 CLI 降级的绕路；验证办法为在主仓独立端新会话直接发自然开场，核对首轮即直连 `whyweft-local_whyweft` 返回 `project_scope=whyweft`，且非项目目录仍回退 `global`。 | 独立端延迟工具发现机制与新会话对照复测 |
| 已有证据 | [活动统计](whyweft/activity.py)按工具汇总，无法识别多会话归属。先对齐宿主时间和调用记录。只有并行任务仍无法归因时，再评估短期匿名关联标识。用同工具双会话验证互不串联且不保存路径、正文或凭证。 | 可控的双会话环境和隐私评审 |
| 已有证据 | `1.4.1` 期间已观察到旧会话缺少新参数。复核时直接检查 `task`、`expect_stage`、`expected_scope`，旧会话只读。新旧会话对照，确认缺参不会误投或虚报已登记。 | 同一宿主的旧连接及新会话 |
| 已复现并加固 | 离线合成实验 A 已复现高并发新任务洪水驱逐已逾期漏提的缺陷，已在 [activity.py](whyweft/activity.py) 落地 64 槽逾期保留配额（`OVERDUE_RESERVE`）并补充 3 项回归单测。残余边界：全员未满 900 秒且同时在途超过 128 条时仍按 FIFO 裁剪。 | 隔离高负载样本（已验证） |
| 已验证边界 | 离线合成实验 B 核实无显式 `depends_on` 的同 `subject` 卡与活跃 `pending` 冲突均不自动混入 `evidence.references`，维持零额外查询与不混入未核实内容契约，已在 [test_evidence.py](tests/test_evidence.py) 锁定回归单测。后续按需再评估类型化边或独立冲突计数提示。 | 显式建边规范或未来类型化边立项 |

## 新对话接续 Prompt

```text
请在 Whyweft 主仓的固定分支 handoff 接续。第一件事是核对 Whyweft 钩子简报的 project_scope=whyweft。没有简报才调用本宿主工作区专属 MCP（如 whyweft-local_whyweft）或本宿主 MCP open({})。若 MCP 不可用，报告缺口并仅用本宿主已授权的 check 自检，通过后才用同一入口只读降级。global 不投递项目内容。

先核对本地 HEAD、暂存区、工作区、handoff、origin/handoff、main、origin/main 及 v1.6.0，再用 git ls-remote 核对 GitHub 实际尖端，完整阅读 HANDOFF.md。遇到差异先查明来源，不重置、不覆盖。origin/handoff（1218e65）已通过云端 Run 51726859118 三矩阵 217/217 零跳过全绿；本地 handoff 在此基础上新增 6 笔待推送提交（de8bacb 实测归档 + Batch R1–R4 V2 架构重构 + 独立盲审 7 项 P1/P2 修复收口），本地 5 道门禁 289/289 零跳过全绿，协议升级至 1.5.0、SQLite Schema v3，尚未推送。

2026-12-25 至 2026-12-26 已真实证实：P1 跨端读取回执（本人终端 doctor --agents --proposal p_faec2fe0ef96116bd7cbe661323195b8 返回 matched=true, count=2，codex->antigravity 与 codex->deepseek-harness 均为 coverage=full；活跃授权 6、过期 0、24h 临期 0、4 宿主 MCP 均指向 ~/.local/share/whyweft/runtime 无漂移）、Antigravity 独立端主仓核心闭环（自然「你好」自发触发 + 工作区专属 whyweft-local_whyweft 命中 whyweft 且参数齐全）、DeepSeek 2/3 通道（项目只读 CLI 与 Desktop 原生 MCP 均通过）。本人已将本机日常验收宿主收窄为三主力：Antigravity / DeepSeek Harness / Codex（Claude Code 与 WorkBuddy 退出日常验收，代码兼容保留，既有授权按需由本人执行 revoke-grant）。

优先推进待本人批准与剩余实测项：① 批准推送本地 handoff 跑云端三矩阵 CI，再评估合入 main、发版与升级本机运行目录并同步协议 1.5.0（按需开启 --project-select on 与 --notify）；② 全端升级后由本人在自己终端用 compact-layout 与 normalize-cards 预览并亲自签名迁移真实库；③ Antigravity 独立端非项目目录复验与自然任务可写 submit/自动漏提闭环；④ Codex 待 2026-12-27T05:31Z（北京时间 13:31）额度恢复后补测参数与自然增量 submit；⑤ DeepSeek 专用 Web 运行档（DSH-Whyweft.command）配置登录/Key 后按需实测；⑥ P1-1 授权 24h 临期自然窗口、P1-3 Muse 独立审核与真机 R1 手机 OpenPGP 签署、真实加密备份离线隔离验真。缺少真实证据就列出依赖，不为测试制造候选。

保留个人文档、无关改动、受保护文件、真实训练数据和 16 项本机白名单忽略条目。坚持纯 Python 标准库、本地优先、分工具授权和本人签署。勿直读真实库、私人资料、凭证或签名配置。不要继承旧授权执行推送、合并、部署、改宿主、升级本机运行目录、迁移原件或发布。
```

---

## 历史证据与原始假设

以下按阶段保留，过去的分支位置、测试数、现场状态和假设均有时间范围。下一步以上文执行顺序为准。

### 2026-12-22 接续进展（未发布）

基于 `handoff` 的 `5f5b55f` 对照 Knolo `386962e` 完成五项首轮实现。软件和协议版本号沿用 1.6.0 与 1.4.1。合并时保留 `origin/main` 的 `c927985` 导航更新。

首批合并版本 `342fea2` 隔离验证通过 191 项测试，零跳过，演示 6/6。五组检索覆盖 14 个普通分类，保留旧目录、版本和签名，标题只在展示层加前缀。见[统一检索和命名](AGENT-GUIDE.md#统一检索和命名)。受管指令支持登记预期，新增[本机活动统计](MAINTENANCE.md#确认助手是否实际读取)。升级后需重新连接宿主，以实际参数和调用回执判断生效。下文 176 和 179 项为阶段记录，设备部署情况需在对应机器复核。

| 顺序 | 已实现 | 范围 |
|---|---|---|
| K3 | 版本化 JSON 摘要与合成黄金向量 | 旧签名输入和 ID 不变 |
| K1 | 可选检索回执、`verify-retrieval`、关联 `mark` | 绑定实际返回的投影，无法重放历史排名 |
| K2 | `read` 可选依赖清单 | 展示已审依赖和覆盖情况，不推断语义反证 |
| K5 | `doctor --snapshot`、`sync-plan` | 仅本地快照，预演不联网、不验证签名、不执行合并 |
| K4 | `export-bundle`、`verify-bundle` | 仅选定版本和本人提供的摘要，离线检查不导入 |

用法见 [Agent 接入](AGENT-GUIDE.md#核对返回版本与依赖) 和 [维护手册](MAINTENANCE.md#比较体检与预演同步)。隔离验收依次通过 135、139、144、154、164、176 项，均零跳过，最终 176 项耗时 127.682 秒。每轮版本为 `whyweft 1.6.0`，演示 6/6。该阶段未覆盖真机手机 OpenPGP 与真实跨宿主联调。Git 主线使用 SSH 签名，手机审批流程维持原有门控。

#### 旧库与新库接续

新版支持 [整理旧目录](MAINTENANCE.md#整理旧目录)。新库按需建立五组，旧库先用 `library` 生成统一阅读文件，`compact-layout` 默认仅预览。所有同步端先升级，再由本人签署移动原件并清理未定制索引。不要对真实库自动执行签名操作。ID、正文、版本和历史不变，路径同时兼容两种布局。检索、导出和历史恢复按原分类及版本检查。

本批隔离验证通过 206 项，零跳过，耗时 153.560 秒。版本为 `whyweft 1.6.0`，演示 6/6。新版受管宿主使用 `expected_scope` 检查项目和同主题修订，`skipped` 单列。旧入口保留离线能力。测试覆盖模拟双设备迁移、目录冲突、状态写入失败回滚、撤回后清理重试和元数据继承。

#### 补充验收 · Agent 自动读写

源码新增 [项目范围校验](AGENT-GUIDE.md#验证项目范围和自动提交)。`client check --expect-scope` 可校验项目并抽读正式版本，`submit` 的可选 `expected_scope` 可阻止项目候选误投其他范围。旧调用兼容。隔离演示 6/6，回归 179 项零跳过（138.853 秒）。`tests/test_v13.py` 通过六份独立合成授权验证 MCP 开场、正式读取、候选去重、同项目接力与范围隔离。

真实 Codex 已确认项目与全局读取、脱敏里程碑提交及待审读回，观察到后台同步时间推进。其余宿主需在各自原生会话观察首轮调用和实际里程碑触发。尤其注意 DeepSeek Harness Desktop 的全局范围。定时同步仅处理已提交的数据，无法证明宿主自动发起过调用。

### 2026-12-20 发布时的项目全景

#### 1.1 基线与版本信息

- **公开仓库**：`https://github.com/Gankidea/whyweft`
- **当时发布基线**：`main` / 标签 `v1.6.0`（基于 `v1.5.0` `248cd39ef38496f87757aa8c32424243adad7a1f` 合入 `handoff` `67e813015ec02646bf1eed8d7b36b90820b44c0f` 正式发布）
- **固定接续分支**：`handoff`（已快进对齐 `main` / `v1.6.0`，后续接续工作沿用此分支）
- **软件版本**：`whyweft 1.6.0`（`whyweft/__init__.py` 与 MCP `serverInfo.version` 同步报告）
- **记忆协议版本**：`1.4.1`（`whyweft/layout.py` 中 `PROTOCOL_VERSION`）
- **运行依赖**：零外部 Python 第三方依赖；要求 Python 3.11+、带 FTS5 trigram 的 SQLite、支持 SSH 签名和 SHA-1 仓库的 Git、支持 `ssh-keygen -Y` 的 OpenSSH；加密备份需支持 CMS AES-256-GCM 的 OpenSSL 3；GitHub 私有仓库校验需 `gh`。

#### 1.2 核心架构演进（截至 v1.6.0）

- **V1.2（基础记忆库与隔离边界）**：Markdown 原件由所有者掌管并签署合入 `main`，每款工具追加提案至各自 `agent/<tool>` 分支；本机通过私有 Unix 套接字代理对外提供 `open`/`search`/`read`/`submit`/`mark`/`suggest` 六个动作；SQLite 仅作可重建检索索引；提供首次合并（`first-weave`）、每日对账（`daily`/`tick`）、`launchd` 调度与 OpenSSL CMS 加密备份。
- **V1.3（跨项目全局接入，`d0b0615`）**：引入 `--global`、`--scopes`、`grant-policy` 与 `project add/remove/list`。代理依据调用方进程工作目录（`cwd`）自动解析 `project_scope`——命中已登记且已授权目录返回项目范围，其余目录在开启 `global_access` 后自动回退 `global` 只读；`open` 返回限长 `global_index` 与 `global_index_truncated`；`search`/`open` 支持 `global_only: true`；客户端支持 `check` 只读自检。
- **V1.4（单源协议与宿主配置同步，`81c3390` / `d1c35ac`）**：统一服务端协议文稿 `PROTOCOL`（`v1.4.1`）与 MCP `instructions` 注入，新增 `ww upgrade-hosts` 为多宿主幂等写入受管协议块并补充缺失的 JSON MCP 条目，修改前先保存备份。
- **V1.5.0（检索修复与手机审核回执，`7d3a97f` / `248cd39`）**：
  - 检索先完成依赖有效性校验再限制候选条数（`whyweft/search.py`），避免大量失效依赖记录挤出有效记忆；
  - 新增 `ww review-queue` 统一输出含正文、分类、目标和基准版本的待审清单；
  - 新增所有者侧审核桥模块 `whyweft/receipts.py`，支持 `inbox`/`outbox`/`queue.json`/`proposals` 异步批处理、`approve` 防重签与 `status` 逐项可读性核验（区分 `approved`、`sync_pending`、`superseded`、`revoked`、`inactive`、`held`、`rejected`、`pending`、`unknown`）。
- **V1.6.0（性能跃升、生产级稳定性加固与只读运维诊断，2026-12-20）**：
  - 落地 SQLite Schema v2 分类列与复合索引、两级增量索引同步（队列增量 + `main` 推进 `git diff-tree` 增量）、不可变 `main` OID 信任缓存、请求级校验上下文与 16 线程有界并发代理（锁外单飞冷重建 + 短锁原子切换）；
  - 完成代理抗压与优雅停机（Slowloris 整包超时、`SIGTERM`/`SIGINT` 排空与归属套接字清理、`listen(64)` 瞬时容错、MCP 畸形/超长帧恢复）、目录 `fsync` 与 SQLite/`checked.json` 自愈、审核桥坏入箱隔离与异常前缀回执、无符号链接追踪的 `0700` 属主目录硬加固；
  - 新增严格只读 `ww doctor`（SQLite `?mode=ro`）、离线 `ww verify-backup`、冲突诊断 `ww review --explain`、`ww review-bridge` CLI（及 `reject`/`stale_sync`）与 `ww upgrade-hosts --dry-run/--refresh-mcp`（含 `gemini` CLI 与 `codex` TOML 只读体检）；测试规模由 83 项扩充至 135 项。

#### 1.3 代码与测试导航

| 模块 | 职责说明 |
|---|---|
| `whyweft/__init__.py` | 定义软件版本号 `__version__ = '1.6.0'` |
| `whyweft/__main__.py` | 所有者 CLI 入口与全局文件锁串行控制 |
| `whyweft/layout.py` | 目录结构、分类定义 `CATS`、协议文本 `ROUTE`/`PROTOCOL`、初始化与无符号链接追踪的 `0700` 目录权限硬加固 `ensure_private_dir` |
| `whyweft/common.py` | 原子写入（含目录 `fsync`）、文件锁、容错缓存读取、JSON 序列化、预编译 `slug` 与敏感/控制字符过滤 |
| `whyweft/vcs.py` | 私有 Git 分支管理、Ed25519 签名验证、不可变 `main` OID 信任缓存、单次 `status --porcelain=v2`/`rev-parse` 合并校验、`changed_paths`/`read_blobs_at` 安全增量查询、`checked.json` 损坏自愈与写事务回滚异常保护 |
| `whyweft/store.py` | 卡片解析与校验、`submit` 队列、审核决议、撤回/恢复、版本依赖传播、冲突/隔离提案诊断 `explain_proposal`/`review_items`、队列增量与 `main` 推进 `git diff-tree` 增量索引同步（跳过 `Brain/` 全扫）及异常无条件回退自愈 |
| `whyweft/search.py` | SQLite FTS5 trigram + 中文二元批量构建、单会话复用 `open_reader`、`busy_timeout`、完整性检查 `integrity_ok`、支持叠加排除的已审索引查询辅助与有效引用去重 |
| `whyweft/api.py` | 面向助手的受限投影视图（`open`/`search`/`read`/`submit`/`mark`/`suggest`），支持请求级校验上下文透传、单读连接复用与索引页损坏自动重建自愈 |
| `whyweft/bridge.py` | 本机 Unix 套接字代理（有界并发工作线程 + 锁外单飞重建 + 请求级上下文与队列增量快路径 + `SIGTERM`/`SIGINT` 优雅排空与安全套接字清理 + `_line` 整包截止时间防 Slowloris + `listen(64)` 与瞬时 `accept` 容错）、目录范围解析 `_resolve_scope`、MCP stdio 服务端（支持 `params`/`arguments` 为 `null` 与超长帧分块排空恢复）与 `check` 自检 |
| `whyweft/weave.py` | `first-weave` 首次历史导入、敏感/身份正则拦截、同源去重与冲突检测 |
| `whyweft/maintenance.py` | 每日对账日报（复用单次验证上下文与 `store.snapshot` 避免重复扫描）、外部附件 SHA-256 绑定、`launchd` 调度生成、CMS 加密备份（先查子进程退出码并保留 stderr 诊断，再校验产物）与离线隔离备份验真 `verify_backup`（`ww verify-backup`） |
| `whyweft/doctor.py` | 严格只读所有者全链路体检 `ww doctor`（工具链、目录权限/符号链接、Git 完整性与残留锁、24h 同步窗口余量、SQLite schema/`quick_check`、零泄露授权/项目统计、代理套接字探活与宿主漂移只读摘要） |
| `whyweft/hosts.py` | 单源宿主指令块同步、六宿主（含 `gemini` CLI）JSON MCP 注册升级、`--dry-run` 只读预检、路径漂移诊断（`--refresh-mcp` 显式刷新）及 Codex TOML 只读体检 |
| `whyweft/receipts.py` | 手机/外部审核桥批处理核心 `process(home, root, approve=None, reject=None)`（坏入箱文件隔离、回调异常路径下已签前缀回执与队列落盘保护）、逐项状态核验（批量复用索引句柄）与受保护 `review-bridge` CLI |
| `tests/` | 11 个单元测试模块（`test_bridge`、`test_doctor`、`test_end_to_end`、`test_hosts`、`test_maintenance`、`test_receipts`、`test_retrieval_budget`、`test_search`、`test_v13`、`test_vcs`、`test_weave`），`v1.6.0` 共 135 项测试（较 `v1.5.0` 基线 83 项新增 52 项） |

#### 发布验收
- 按小批 A/B/C/O4、持续迭代 E1–E5 推进并落地；
- 合并前独立代码与逻辑复核（`67e8130`）；
- v1.6.0 正式发布与运行目录升级（`3d1cab8`）；
- 发布时收口验证：运行隔离验证三连，`python3 -m whyweft --version` 输出 1.6.0，`demo.py` 成功，135/135 项单测零跳过全通过。保留了量化压测与性能基准证据。

### 对照 Knolo 前的设计假设（历史）
- **历史优化建议与证据状态**：已有性能压测等量化证明，部分边界防护与多端竞争待真机进一步复现。
- **参考 `HiveForensics-AI/knolo-core` 架构的定向优化方向（待评估/待复现假设，需坚持 Whyweft 零第三方依赖、纯标准库、本地优先、人工审批门控的核心定位）**：
  * **核心架构背景（已通过 GitHub API 实测核对 `HiveForensics-AI/knolo-core`）**：Knolo（v6.2.x，Local-first / Deterministic / Verifiable / No Vector DB / MCP）围绕四大机制构建：
    1) **V5 Knowledge Image + Deterministic Contracts（KIP-0001~0003/0027）**：内容寻址对象与不可变事件账本、规范化编码（CBOR）、域分离 SHA-256 根（`stateRoot`）、断电安全双 superblock 与单文件可移植验证镜像；
    2) **KAR（Knowledge-Aware Retrieval，KAR-1）与 Committed Evidence Graph（CEG）**：在已提交证据图上按声明计划确定性求出“最小充分证据集”，区分 support / opposition / qualification / temporal / authority 前沿，给出 `SATISFIED` / `UNSATISFIED_EVIDENCE_REQUIREMENTS` 及覆盖率报告（coverage）与可重放证据证书；
    3) **可验证检索回执与有界追踪（Query Receipts / Knolo Cortex / KIP-0007/0018/0021）**：每次查询返回确定性回执（receipt id + state root，可 `receipt export/verify/cite`），明确区分“完整性校验通过”与“事实被证明”，并用有界执行/EQL 计划控制上下文与延迟；
    4) **跨 Agent 互操作、权威治理与黄金一致性向量（KIP-0008~0016/0024~0029 + `conformance/`）**：签名权威信封与密钥轮换、分歧合并计划（divergent merge planning）、跨 Runtime 黄金测试向量（conformance vectors）、只读管理快照（KIP-0026）与可验证组合（verifiable composition）。
  * **面向 Whyweft 的高杠杆借鉴假设（以下为原始设想，已落地范围见 2026-12-22 表格）**：
    - **假设 K1（可验证检索回执 & `mark` 闭环升级）**：借鉴 Knolo Query Receipt，为 `open`/`search`/`read` 生成绑定 `head` + `watermark` + 卡片 `(id, revision)` 列表的轻量确定性检索回执（本地不落敏感正文），支撑“证明 Agent 到底引用了哪一版记忆”与防漂移审计；
    - **假设 K2（关系图与最小证据前沿，轻量化 KAR 思路）**：Whyweft 已有 `depends_on` / `conflicts` / 生效时间与分类体系，可探索在现有卡片图上增加类型化边（support / supersede / qualify / conflict）与确定性“最小充分上下文包 + 覆盖缺口提示”，避免单纯关键词/BM25 漏掉限定条件或反证；
    - **假设 K3（规范化摘要与黄金一致性向量 `conformance/`）**：借鉴 Knolo 域分离 SHA-256 与 golden vectors，为 Whyweft 卡片规范化哈希、审批回执、索引 Schema 与协议边界建立只读黄金向量测试集，防版本演进静默破坏；
    - **假设 K4（只读可移植知识包 / Snapshot Export & Verify）**：借鉴 V5 Knowledge Image / Exchange Capsule，在不触碰 `Private` 与私钥前提下，支持按项目/范围导出带 `stateRoot` 校验的只读脱敏知识包并可离线验真与挂载；
    - **假设 K5（分歧同步合并计划与宿主诊断快照）**：借鉴 KIP-0015/0026，将 `ww doctor` 演进为更结构化的只读诊断快照，并强化多端异步审阅时的分歧合并预演（dry-run merge plan）。
