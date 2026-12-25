# Whyweft 项目交接文档

**2026-12-25 · 固定接续分支 [handoff](https://github.com/Gankidea/whyweft/tree/handoff)**

下一步先验收各宿主在真实项目中的自主读写和跨端回执。Knolo 调研、优先级确认与五批实现均已完成。新会话可直接复制[接续提示词](#新对话接续-prompt)。文末保留旧版验收和原始假设。

## 当前状态

| 核对项 | 2026-12-25 盲审收口实查结果 |
|---|---|
| 已推送基线（`origin/handoff`） | `0c096e3941f3a54a7e095c643ea06cec3d084254`（涵盖 `edfd200` → `6ba379d` → `5b19ab8` → `0c096e3`：纯合成 CI、实验 A/B 加固、Apache-2.0 治理文档、Linux ext4 inode 复用与并发收尾修复）。GitHub Actions 云端 Run `51721028905` 三矩阵（Ubuntu 3.11 / Ubuntu 3.13 / macOS 3.13）零跳过全绿。 |
| 本地 `handoff` 待推送增量 | 基于 `0c096e3` 新增本地加固提交 `b2a74a5fe60314bd25bd8a5fd3256f03e204cc64`（6 模块深度加固与回归）及本轮独立盲审 P2 补强与 `HANDOFF.md` 收口提交。**仅落本地 `handoff`，尚未执行 `git push`**，待本人统一批准后推送并触发云端 CI 复验。 |
| `main` 与版本 | 本地 `main` 为 `14824d2839515986b84cbe918f41c17fb75d7b9b`，远端 `origin/main` 为 `c9279855f2a2d52e1dcbdd49045983a32f5dca8e`，均零触碰；`v1.6.0` 标签（tag 对象 `8a51debaf71cf35e4c254f7c545d3dbd76da0e99` 指向 `3d1cab8d1458a9fdf972bbcbcd5daf209169b6a0`）未改动。源码仍报告 `whyweft 1.6.0` 与协议 `1.4.1`，未发新版。 |
| 变更范围与白名单 | 严格白名单 `.gitignore` 精确放行 `.github/workflows/ci.yml`、`scripts/ci_check.py`、`LICENSE`、`SECURITY.md`、`CONTRIBUTING.md`。全部 16 项本机忽略条目完整保留，零私密/本机文件入仓。纯 Python 标准库、零第三方依赖、Python 3.11+ 兼容。 |
| 本机运行目录与宿主配置 | 保持独立管理、零触碰（未部署运行目录、未修改真实宿主配置、未直读真实库或 `Private/`、未提交测试记录）。 |

交接提交的完整哈希以本地最新提交或推送后回执为准。可用 `git log -1 --format=%H -- HANDOFF.md` 找到当前分支最近一次交接，再用 `git rev-parse HEAD origin/handoff main origin/main` 和 `git ls-remote origin refs/heads/handoff refs/heads/main 'refs/tags/v1.6.0^{}'` 核对实时尖端。后续若有新提交先看差异，勿按表中旧值重置分支。

## 本人明确提出的要求

- 按 K3 → K1 → K2 → K5 → K4 吸收 Knolo 的轻量能力。坚持本地优先、Python 标准库零第三方依赖、白名单和人工审批。保留 Git SSH 签名及本人 OpenPGP 审批边界，不引入独立二进制容器或多语言运行时。
- 统一旧记忆阅读格式、后续命名、读取与增量修订规则，过滤低价值提交。旧原件只生成五组阅读文件和迁移预览，正式改动留给本人签署。
- 核实六项 Agent 能力，分别交付其他宿主的适配提示词和 Muse 的审核提示词。将自主触发、按提示调用、入队、同步、读取、审核和生效分开取证。
- 严格边界：离线加固与独立盲审仅在本地 `handoff` 完成并保留全部证据，**严禁未经本人批准执行 `git push`**；仍严禁合并或改写 `main`、改打 `v1.6.0` 标签、部署本机运行目录、修改真实宿主配置、重装服务或发版。保留无关改动、个人文档、未跟踪文件、受保护文件和真实训练数据。禁止直读库目录、私人资料、凭证或签名配置，禁止跨工具借用授权、初始化真实库、代签或删除正式记忆。

## 已验收的交付

- **开源治理与云端合成 CI（已推送至 `origin/handoff` `0c096e3`）**　在 `14824d2` → `edfd200` 基础上，`6ba379d`、`5b19ab8` 与 `0c096e3` 落仓 Apache-2.0 [LICENSE](LICENSE)、[SECURITY.md](SECURITY.md)、[CONTRIBUTING.md](CONTRIBUTING.md) 与纯标准库合成 CI（[.github/workflows/ci.yml](.github/workflows/ci.yml)、[scripts/ci_check.py](scripts/ci_check.py)），并修复并发服务器排空与 Linux ext4 inode 复用边界。GitHub Actions Run `51721028905` 三矩阵（Ubuntu Python 3.11、Ubuntu Python 3.13、macOS Python 3.13）零跳过全绿。
- **离线合成实验 A 与实验 B（已推送至 `origin/handoff` `6ba379d`）**　实验 A 在 [activity.py](whyweft/activity.py) 落地 `OVERDUE_RESERVE = 64` 逾期保留配额（[test_activity.py](tests/test_activity.py) 新增 3 项回归），防止高并发新任务驱逐已逾期漏提；实验 B 在 [test_evidence.py](tests/test_evidence.py) 锁定 `read(evidence=true)` 显式 `depends_on` 依赖闭包边界，确保不自动混入无显式建边的同 `subject` 卡片或未核实 `pending` 冲突。
- **6 模块深度离线加固与独立盲审收口（本地 `handoff` 待推送）**　`b2a74a5` 对 [activity.py](whyweft/activity.py)、[doctor.py](whyweft/doctor.py)、[hosts.py](whyweft/hosts.py)、[layout.py](whyweft/layout.py)、[maintenance.py](whyweft/maintenance.py)、[receipts.py](whyweft/receipts.py) 实施边界与安全加固（畸形时间戳/自读/提案筛选元信息、`doctor --agents` 跨端聚合与多故障共存告警、五宿主符号链接/悬空链接/参数漂移/Claude Hook/DSH CLI 体检、目录整理 NFC 大小写冲突与嵌套空目录清理、加密备份 `unbundle`+`fsckObjects` 与 `0600` 预建零明文残留、审核回执 `target`/`base` 导出与 `held` 基线过期元信息及损坏 `last-sync.json` 容错）。随后由独立盲审逐行复核，确认 **0 P0 / 0 P1**，发现并最小化修复 **3 项 P2**（DSH CLI `not-executable` 误报正常与 `drift_fields` 缺失及无界读取、`_extract_credential` 重复参数绕过与非 UTF-8/符号链接指令错归类、`doctor.py` 非普通文件 `search.json` 与无界/深层嵌套 JSON 崩溃风险）并补齐回归单测。本地 5 道全量门禁复核通过：静态零三方依赖与白名单守卫通过、版本 `whyweft 1.6.0`、演示 **6/6**、18 个测试模块 **217/217** 零跳过、16 项本机忽略条目完整保留。[历史验收记录](VERIFICATION.md)中的 135 项是 `v1.6.0` 发布基线。
- **外部三款宿主只读探活实况（严格保留为待验证）**　在只读探活排查中确认三款外部宿主受限于独立环境条件而无法在本轮完成端到端实测：Claude Code 尚未完成本机登录认证（需执行 `claude auth login`）；DeepSeek Harness 需启动项目专用 Web 运行档（`dsh web`）；Codex 账号额度已触顶，预计 `2026-12-27T05:31Z` 重置。上述宿主均如实保留为**待验证**，未做任何推断性放行。
- **记忆整理**　2026-12-22 阅读副本实测 60 个链接有效，其中 45 条当时可检索、15 条待复核。五组按需建目录，计划组当时为空。预览列出 16 个可在迁移后清理的旧目录。数量仅代表当日快照。旧原件、版本和签名历史保留。双设备签名同步、路径冲突及失败回滚使用[合成用例](tests/test_vcs.py)验证。
- **读写规则**　按主题检索，按 ID 和整数版本读取。按[统一命名与修订规则](AGENT-GUIDE.md#统一检索和命名)复用 `subject`，更新时提供 `target` 和 `base`。带 `expected_scope` 的提交核对范围、旧版和增量。低价值、无变化或已待审的内容可能返回 `skipped`，不得换标识重投。旧入口保留离线兼容，缺少同主题校验。
- **真实调用与记忆交付**　Codex 已观察到自然任务开场、检索和定版读取。12 月 22 日另一次明确触发的交付已入队，并在 15:35（UTC+8）核实进入同步确认分支且移出队列。12 月 25 日按原候选与正式 ID 的映射核对，正式版本已审核可读。旧候选不能继续用于未核实读取测试。
- **宿主与审核材料**　前次写入五份受管指令并通过幂等检查。两个独立提示词、可刷新看板及 Knolo 架构对比保存在本机交付目录。带有设备时间和候选标识的文件不进入公开仓库。旧提示词中固定的候选仅供历史核对。跨端测试请选当前仍未核实的真实候选。

### 六项能力与证据边界

下表基于 2026-12-25 11:10（UTC+8）只读诊断和[活动测试](tests/test_activity.py)、[多客户端测试](tests/test_v13.py)、[体检测试](tests/test_doctor.py)、[宿主测试](tests/test_hosts.py)。合成身份已覆盖协议、漂移与故障边界，真实宿主仍需逐端验收。

| 优先级与能力 | 已实现及观测 | 尚不能证明的事项 |
|---|---|---|
| P0 调用健康 | `doctor --agents` 可见开场、搜索、读取、提交、跳过、最近失败及跨工具聚合 `summary`。Codex 最近范围为项目，Antigravity 有开场、搜索和读取记录，最近开场为 global。 | 活动按工具聚合，不能从最后一次范围推断其他调用的项目或是否自动触发。Claude Code（需 `claude auth login`）、DeepSeek Harness（需 `dsh web`）、WorkBuddy 当时无活动观测。 |
| P0 沉淀遗漏 | 用 `task` 与 `expect_stage` 登记，同工具、项目、任务和阶段匹配才关闭预期。满 900 秒计逾期，跳过单列；已落地 `OVERDUE_RESERVE=64` 防并发驱逐。快照中未结和逾期均为零。 | 未登记的任务不在统计内。零逾期不能证明所有交付都已提交。 |
| P0 DeepSeek 项目范围 | 已提供 Desktop 回退规则、自身项目 CLI 只读路径（含 `hosts.py` / `doctor.py` 权限与漂移体检）和项目专用 Web MCP 入口。 | Desktop 原生 MCP 曾解析到 global。三条通道尚缺启动 `dsh web` 后的独立项目实测。 |
| P1 授权临期 | 开场 `grant_warning` 及 24 小时统计已实现，`doctor --agents` 区分 `active_tools`/`expiring_24h_tools`/`expired_only_tools`/`ungranted_tools`。五款目标宿主各有一份有效可写授权，临期数为零。Gemini 当时无有效授权。 | 授权计数不代表宿主已连接。临期行为有合成测试，真实快照未遇到临期。 |
| P1 跨端交付 | `doctor --agents --proposal` 可按候选筛选不同工具的正文读取，输出 `proposal_filter` 元信息，完整单次读取为 `full`，片段为 `partial`（已过滤自读与异常记录）。预期和回执各保留最多 128 条。 | 上次交付未查到跨工具读取回执。自读、仅搜索和已审核版本读取均不满足此验收；当前待审提案需由本人终端执行 `ww doctor --agents --proposal p_faec2fe0ef96116bd7cbe661323195b8` 核证。 |
| P1 协议统一 | Codex、Claude Code、Antigravity、DeepSeek Harness、WorkBuddy 已有统一受管规则，并新增只读 Hook/CLI/TOML/JSON 漂移与畸形配置体检。 | 版本号相同仍可能留有旧会话参数，五端自主提交未逐一证实。 |

## 已实现但待复核的内容与执行顺序

按下列顺序由本人批准或真机/独立端配合取证。无相应授权或缺少外部输入时保留未验证状态，继续其他独立项。

| 顺序 | 工作与验收条件 | 外部依赖 |
|---|---|---|
| 1 | **本地 `handoff` 推送与分支/发版决策**：核对本地 `handoff`（`b2a74a5` + 盲审收口提交）与 `origin/handoff`（`0c096e3`）差异，经本人批准后推送 `origin/handoff` 并复验云端 CI 三矩阵（217 项零跳过）全绿；按需单独决策 `main` 合并、版本号/发版与本机运行目录升级。 | 本人批准 `git push` 与后续合并/部署/发版窗口 |
| 2 | **本人终端提案与诊断核证**：在本人终端运行 `ww doctor --agents --proposal p_faec2fe0ef96116bd7cbe661323195b8`，核对真实跨端读取回执、未结/逾期统计与五端授权健康。 | 本人终端与当前真实库（仅只读诊断，不提交测试记录） |
| 3 | **五端独立实测**：各宿主在新会话先做自然任务，再[按提示检查](AGENT-GUIDE.md#验证项目范围和自动提交)，记录时间、通道、具体范围、已审核 ID 与版本。优先核实 Antigravity 项目范围与 WorkBuddy；外部三端解除受阻后逐一补测：Claude Code 先完成 `claude auth login`、DeepSeek Harness 启动 `dsh web`（并将 Desktop、项目 CLI、专用 Web 分行记录，CLI 仅只读）、Codex 待 `2026-12-27T05:31Z` 额度重置后复测。 | 各端独立授权、新会话、可观察的调用记录；Claude 登录、DSH Web 启动、Codex 额度重置 |
| 4 | **真实增量跨端读取取证**：对下一次真实增量交付，核对登记、主动提交、队列及同步证据。由另一真实工具在审核前读同一候选版本，按[本机活动记录](MAINTENANCE.md#确认助手是否实际读取)核对双方工具、时间、版本和覆盖。无增量不制造候选。 | 两款已授权宿主、尚待审核的真实交付、本人提供的脱敏诊断 |
| 5 | **Muse 独立审核与真机 R1 签署**：Muse 独立对照宿主报告和回执。批次 `partial` 必须逐项读 `results`，`held`、`sync_pending`、`stale_sync` 均不能报生效。真机 R1 由本人完成手机 OpenPGP 签署和回传，仅用 `status` 复查，单项 `approved` 且 `effective=true` 才算生效。 | Muse 审核端或脱敏报告、真机、本人签署和同步通道。审核角色不自动拥有授权 |
| 6 | **全端升级后旧库目录迁移签署**：按[整理旧目录](MAINTENANCE.md#整理旧目录)重新预览，核对最新记忆库完整 HEAD。本人签署后各端同步，以同一 ID 和版本比对内容及历史，只清理已确认无定制内容的索引。 | 所有同步端先升级，记忆库干净（含无 `.DS_Store`/未跟踪/暂存残留），本人确认新预览并亲自签署。代码仓 HEAD 不能替代记忆库 HEAD |
| 7 | **真实加密备份离线验真**：按[备份验真流程](MAINTENANCE.md#加密备份与隔离恢复)由本人在隔离环境对真实加密备份运行 `ww verify-backup`，核实可解密、`git bundle verify` 与 `unbundle`+`fsckObjects` 通过且零明文残留。 | 本人控制的真实备份、恢复材料和独立环境。现有自动化只覆盖合成备份 |

## 确认缺失的功能

下列范围按当前 `handoff` 仓库核对。后续建设需单独确定优先级。

| 缺口与依据 | 验收条件 | 外部依赖 |
|---|---|---|
| 未登记任务的自动漏提检测。[活动记录](whyweft/activity.py)只接收显式预期。 | 真正的任务完成信号可与阶段回执匹配，普通问答与跳过不误报。 | 宿主可提供可靠结束信号与稳定任务标识。 |
| DeepSeek Desktop 未提供随目标工作区自动切换项目的已验证绑定。[宿主管理](whyweft/hosts.py)仅管理其指令与 CLI 只读体检，当前依靠其他项目通道。 | 原生会话在登记目录命中正确项目，项目外仍回退全局，错误范围拒绝写入。 | Desktop 支持传递工作目录或项目级绑定，并获得相应配置授权。 |
| 临期、逾期及手机审核的外部主动通知。现有[诊断](whyweft/doctor.py)和[审核桥](whyweft/receipts.py)提供查询与回执。 | 在选定渠道仅发送脱敏提示，重复事件不刷屏，失效后可撤销，保持本人审批。 | 本人选定通知渠道并授权，真机联调。 |

## 优化建议

| 证据强度 | 建议与验证办法 | 依赖 |
|---|---|---|
| 已有证据 | [活动统计](whyweft/activity.py)按工具汇总，无法识别多会话归属。先对齐宿主时间和调用记录。只有并行任务仍无法归因时，再评估短期匿名关联标识。用同工具双会话验证互不串联且不保存路径、正文或凭证。 | 可控的双会话环境和隐私评审 |
| 已有证据 | `1.4.1` 期间已观察到旧会话缺少新参数。复核时直接检查 `task`、`expect_stage`、`expected_scope`，旧会话只读。新旧会话对照，确认缺参不会误投或虚报已登记。 | 同一宿主的旧连接及新会话 |
| 已复现并加固 | 离线合成实验 A 已复现高并发新任务洪水驱逐已逾期漏提的缺陷，已在 [activity.py](whyweft/activity.py) 落地 64 槽逾期保留配额（`OVERDUE_RESERVE`）并补充 3 项回归单测。残余边界：全员未满 900 秒且同时在途超过 128 条时仍按 FIFO 裁剪。 | 隔离高负载样本（已验证） |
| 已验证边界 | 离线合成实验 B 核实无显式 `depends_on` 的同 `subject` 卡与活跃 `pending` 冲突均不自动混入 `evidence.references`，维持零额外查询与不混入未核实内容契约，已在 [test_evidence.py](tests/test_evidence.py) 锁定回归单测。后续按需再评估类型化边或独立冲突计数提示。 | 显式建边规范或未来类型化边立项 |

## 新对话接续 Prompt

```text
请在 Whyweft 主仓的固定分支 handoff 接续。第一件事是核对 Whyweft 钩子简报的 project_scope=whyweft。没有简报才调用本宿主 MCP open({})。若 MCP 不可用，报告缺口并仅用本宿主已授权的 check 自检，通过后才用同一入口只读降级。global 不投递项目内容。

先核对本地 HEAD、暂存区、工作区、handoff、origin/handoff、main、origin/main 及 v1.6.0，再用 git ls-remote 核对 GitHub 实际尖端，完整阅读 HANDOFF.md。遇到差异先查明来源，不重置、不覆盖。origin/handoff（0c096e3）已落地 Apache-2.0、纯合成 CI（Run 51721028905 三矩阵全绿）与实验 A/B；本地 handoff 在此基础上完成了 6 模块离线加固（b2a74a5）与独立盲审 P2 修复收口（版本 1.6.0、演示 6/6、217 项零跳过），待本人批准推送。Knolo 五批已完成。

优先推进待本人批准与实测项：先确认是否推送本地 handoff 触发云端 CI；再在本人终端核证 ww doctor --agents --proposal p_faec2fe0ef96116bd7cbe661323195b8；五端独立实测需区分自然触发、按提示调用、CLI 降级、入队、同步、跨工具读取与本人审批（外部三端受阻条件：Claude Code 需 claude auth login、DeepSeek Harness 需 dsh web、Codex 额度预计 2026-12-27T05:31Z 重置），再核对 Muse/真机 R1 审核、全端升级后旧目录迁移签署与真实加密备份验真。缺少真实证据就列出依赖，不为测试制造候选。

保留个人文档、无关改动、受保护文件、真实训练数据和 16 项本机白名单忽略条目。坚持纯 Python 标准库、本地优先、分工具授权和本人签署。勿直读真实库、私人资料、凭证或签名配置。不要继承旧授权执行推送、合并、部署、改宿主、迁移原件或发布。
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
