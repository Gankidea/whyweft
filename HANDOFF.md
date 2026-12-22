# Whyweft 项目交接文档（v1.6.0）

固定接续分支为 `handoff`。仓库采用白名单 `.gitignore`，本机配置、个人文档、私钥、授权凭证与真实记忆库均不在跟踪范围内。合并至 `main`、部署或发布版本需另行授权。

## 2026-12-22 接续进展（未发布）

基于 `handoff` 的 `5f5b55f` 对照 Knolo `386962e` 完成五项首轮实现。以下第一至八节保留 v1.6.0 发布时的历史记录和原始假设。接续时请使用本节及实际 Git 状态，旧提示词中的调研和优先级确认已经完成。软件和协议版本号沿用 1.6.0 与 1.4.1。合并时保留 `origin/main` 的 `c927985` 导航更新。

首批合并版本 `342fea2` 隔离验证通过 191 项测试，零跳过，演示 6/6。五组检索覆盖 14 个普通分类，保留旧目录、版本和签名，标题只在展示层加前缀。见[统一检索和命名](AGENT-GUIDE.md#统一检索和命名)。受管指令支持登记预期，新增[本机活动统计](MAINTENANCE.md#确认助手是否实际读取)。升级后需重新连接宿主，以实际参数和调用回执判断生效。下文 176 和 179 项为阶段记录，设备部署情况需在对应机器复核。

| 顺序 | 已实现 | 范围 |
|---|---|---|
| K3 | 版本化 JSON 摘要与合成黄金向量 | 旧签名输入和 ID 不变 |
| K1 | 可选检索回执、`verify-retrieval`、关联 `mark` | 绑定实际返回的投影，无法重放历史排名 |
| K2 | `read` 可选依赖清单 | 展示已审依赖和覆盖情况，不推断语义反证 |
| K5 | `doctor --snapshot`、`sync-plan` | 仅本地快照，预演不联网、不验证签名、不执行合并 |
| K4 | `export-bundle`、`verify-bundle` | 仅选定版本和本人提供的摘要，离线检查不导入 |

用法见 [Agent 接入](AGENT-GUIDE.md#核对返回版本与依赖) 和 [维护手册](MAINTENANCE.md#比较体检与预演同步)。隔离验收依次通过 135、139、144、154、164、176 项，均零跳过，最终 176 项耗时 127.682 秒。每轮版本为 `whyweft 1.6.0`，演示 6/6。该阶段未覆盖真机手机 OpenPGP 与真实跨宿主联调。Git 主线使用 SSH 签名，手机审批流程维持原有门控。

### 旧库与新库接续

新版支持 [整理旧目录](MAINTENANCE.md#整理旧目录)。新库按需建立五组，旧库先用 `library` 生成统一阅读文件，`compact-layout` 默认仅预览。所有同步端先升级，再由本人签署移动原件并清理未定制索引。不要对真实库自动执行签名操作。ID、正文、版本和历史不变，路径同时兼容两种布局。检索、导出和历史恢复按原分类及版本检查。

本批隔离验证通过 206 项，零跳过，耗时 153.560 秒。版本为 `whyweft 1.6.0`，演示 6/6。新版受管宿主使用 `expected_scope` 检查项目和同主题修订，`skipped` 单列。旧入口保留离线能力。测试覆盖模拟双设备迁移、目录冲突、状态写入失败回滚、撤回后清理重试和元数据继承。

### 补充验收 · Agent 自动读写

源码新增 [项目范围校验](AGENT-GUIDE.md#验证项目范围和自动提交)。`client check --expect-scope` 可校验项目并抽读正式版本，`submit` 的可选 `expected_scope` 可阻止项目候选误投其他范围。旧调用兼容。隔离演示 6/6，回归 179 项零跳过（138.853 秒）。`tests/test_v13.py` 通过六份独立合成授权验证 MCP 开场、正式读取、候选去重、同项目接力与范围隔离。

真实 Codex 已确认项目与全局读取、脱敏里程碑提交及待审读回，观察到后台同步时间推进。其余宿主需在各自原生会话观察首轮调用和实际里程碑触发。尤其注意 DeepSeek Harness Desktop 的全局范围。定时同步仅处理已提交的数据，无法证明宿主自动发起过调用。

---

## 一、项目全景与当前状态

### 1.1 基线与版本信息

- **公开仓库**：`https://github.com/Gankidea/whyweft`
- **当前发布基线**：`main` / 标签 `v1.6.0`（基于 `v1.5.0` `248cd39ef38496f87757aa8c32424243adad7a1f` 合入 `handoff` `67e813015ec02646bf1eed8d7b36b90820b44c0f` 正式发布）
- **固定接续分支**：`handoff`（已快进对齐 `main` / `v1.6.0`，后续接续工作沿用此分支）
- **软件版本**：`whyweft 1.6.0`（`whyweft/__init__.py` 与 MCP `serverInfo.version` 同步报告）
- **记忆协议版本**：`1.4.1`（`whyweft/layout.py` 中 `PROTOCOL_VERSION`）
- **运行依赖**：零外部 Python 第三方依赖；要求 Python 3.11+、带 FTS5 trigram 的 SQLite、支持 SSH 签名和 SHA-1 仓库的 Git、支持 `ssh-keygen -Y` 的 OpenSSH；加密备份需支持 CMS AES-256-GCM 的 OpenSSL 3；GitHub 私有仓库校验需 `gh`。

### 1.2 核心架构演进（截至 v1.6.0）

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

### 1.3 代码与测试导航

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

---

## 二、本人明确提出的要求
- **发版与接续**：完成 v1.6.0 发布与本机运行目录升级，在 `handoff` 分支执行本轮工作收口与交接更新。
- **后续优化目标**：下一阶段以 `HiveForensics-AI/knolo-core` 为参考，探索定向优化 Whyweft。

## 三、当前状态与 Git/运行基线
- **Git 提交基线**：
  - `handoff` / `origin/handoff`：`3d1cab8d1458a9fdf972bbcbcd5daf209169b6a0`
  - `main`：`3d1cab8d1458a9fdf972bbcbcd5daf209169b6a0`
  - `origin/main`：`c9279855f2a2d52e1dcbdd49045983a32f5dca8e`（注意：origin/main 已有 v1.6.0 后的展示文档整备提交，后续需对齐文档变动，**严禁擅自改写 main**）
  - `v1.6.0` 标签：指向 `3d1cab8d1458a9fdf972bbcbcd5daf209169b6a0`
- **运行基线**：本机运行目录已升级至 `1.6.0`（旧版备份位于 `~/.local/share/whyweft/runtime.bak-pre-v1.6.0`），本地代理与 MCP `1.6.0`/`1.4.1` 验真状态可用（已按隔离单侧无异常通过）。

## 四、已完成且有证据的验收
- 按小批 A/B/C/O4、持续迭代 E1–E5 推进并落地；
- 合并前独立代码与逻辑复核（`67e8130`）；
- v1.6.0 正式发布与运行目录升级（`3d1cab8`）；
- 本轮收口验证：运行隔离验证三连，`python3 -m whyweft --version` 输出 1.6.0，`demo.py` 成功，135/135 项单测零跳过全通过。保留了量化压测与性能基准证据。

## 五、已实现但待复核的内容
- **真机手机端审核闭环（R1）**：OpenPGP 签名 → 回传 → `review`/`status` 查证。（外部依赖：真机手机端与同步通信就绪）
- **5 款宿主受管指令块升级**：从 `1.4.0` 升级至 `1.4.1`（`ww upgrade-hosts`）。（外部依赖：本人明确授权写入宿主配置文件）
- **其他待真机/跨宿主复核项**：如 `ww verify-backup` 在真实加密备份上的演练等。

## 六、确认缺失的功能
- **开源合规与 CI**：公开仓库开源许可证（`LICENSE`）与离线合成 GitHub Actions CI。（等待后续验收条件与外部依赖）
- **移动端体验**：手机端自动同步/推送辅助或更轻量的移动端体验。
- **架构演进**：对标 `HiveForensics-AI/knolo-core` 后识别出的可借鉴能力缺口（处于设计评估阶段）。

## 七、值得优化的地方（区分「已有证据」与「待复现假设」）
- **历史优化建议与证据状态**：已有性能压测等量化证明，部分边界防护与多端竞争待真机进一步复现。
- **参考 `HiveForensics-AI/knolo-core` 架构的定向优化方向（待评估/待复现假设，需坚持 Whyweft 零第三方依赖、纯标准库、本地优先、人工审批门控的核心定位）**：
  * **核心架构背景（已通过 GitHub API 实测核对 `HiveForensics-AI/knolo-core`）**：Knolo（v6.2.x，Local-first / Deterministic / Verifiable / No Vector DB / MCP）围绕四大机制构建：
    1) **V5 Knowledge Image + Deterministic Contracts（KIP-0001~0003/0027）**：内容寻址对象与不可变事件账本、规范化编码（CBOR）、域分离 SHA-256 根（`stateRoot`）、断电安全双 superblock 与单文件可移植验证镜像；
    2) **KAR（Knowledge-Aware Retrieval，KAR-1）与 Committed Evidence Graph（CEG）**：在已提交证据图上按声明计划确定性求出“最小充分证据集”，区分 support / opposition / qualification / temporal / authority 前沿，给出 `SATISFIED` / `UNSATISFIED_EVIDENCE_REQUIREMENTS` 及覆盖率报告（coverage）与可重放证据证书；
    3) **可验证检索回执与有界追踪（Query Receipts / Knolo Cortex / KIP-0007/0018/0021）**：每次查询返回确定性回执（receipt id + state root，可 `receipt export/verify/cite`），明确区分“完整性校验通过”与“事实被证明”，并用有界执行/EQL 计划控制上下文与延迟；
    4) **跨 Agent 互操作、权威治理与黄金一致性向量（KIP-0008~0016/0024~0029 + `conformance/`）**：签名权威信封与密钥轮换、分歧合并计划（divergent merge planning）、跨 Runtime 黄金测试向量（conformance vectors）、只读管理快照（KIP-0026）与可验证组合（verifiable composition）。
  * **面向 Whyweft 的高杠杆借鉴假设（均标注为「待设计验证假设」）**：
    - **假设 K1（可验证检索回执 & `mark` 闭环升级）**：借鉴 Knolo Query Receipt，为 `open`/`search`/`read` 生成绑定 `head` + `watermark` + 卡片 `(id, revision)` 列表的轻量确定性检索回执（本地不落敏感正文），支撑“证明 Agent 到底引用了哪一版记忆”与防漂移审计；
    - **假设 K2（关系图与最小证据前沿，轻量化 KAR 思路）**：Whyweft 已有 `depends_on` / `conflicts` / 生效时间与分类体系，可探索在现有卡片图上增加类型化边（support / supersede / qualify / conflict）与确定性“最小充分上下文包 + 覆盖缺口提示”，避免单纯关键词/BM25 漏掉限定条件或反证；
    - **假设 K3（规范化摘要与黄金一致性向量 `conformance/`）**：借鉴 Knolo 域分离 SHA-256 与 golden vectors，为 Whyweft 卡片规范化哈希、审批回执、索引 Schema 与协议边界建立只读黄金向量测试集，防版本演进静默破坏；
    - **假设 K4（只读可移植知识包 / Snapshot Export & Verify）**：借鉴 V5 Knowledge Image / Exchange Capsule，在不触碰 `Private` 与私钥前提下，支持按项目/范围导出带 `stateRoot` 校验的只读脱敏知识包并可离线验真与挂载；
    - **假设 K5（分歧同步合并计划与宿主诊断快照）**：借鉴 KIP-0015/0026，将 `ww doctor` 演进为更结构化的只读诊断快照，并强化多端异步审阅时的分歧合并预演（dry-run merge plan）。

## 八、执行顺序、待办与「可直接粘贴到新对话的接续 Prompt」

### 8.1 待办任务清单
1. **核对并对齐 origin/main**：`origin/main` 上已有展示文档整备提交（如 `c9279855...`），需要在接下来的迭代中对齐变动。
2. **Knolo 深度研读与架构映射**：评估 K1-K5，产出对比方案。
3. **真实多设备与宿主联调**：如 R1、5 款宿主升级 1.4.1 的复核。
4. **开源许可与 CI 补充**。

### 8.2 新对话接续 Prompt
请直接复制以下内容并在新对话中执行：

> 请接续推进 Whyweft 项目（工作在固定接续分支 `handoff`，当前已对齐 `main` / `v1.6.0`；未获明确授权不要合并到 `main`、不要部署或发版）。
>
> **第一件要做的事**：
> 1. 开场先调用 Whyweft MCP `open({})`（或降级 `check`）并核对本地主仓 `/Users/zahnwang/Documents/项目/whyweft` 的 Git 尖端（`handoff`、`main`、`v1.6.0`）与 `HANDOFF.md`。
> 2. 阅读并确认当前 135 项测试全通过、0 跳过（保留所有未跟踪的个人文档、本机配置与受保护文件）。
>
> **本轮新对话核心目标**：
> 先深度研读 `HiveForensics-AI/knolo-core`（README、核心 `spec/` KIP 与 `KAR-1.md`、MCP/检索/回执实现）并与 Whyweft v1.6.0 源码（`whyweft/`）做逐项架构对照。**先产出《Knolo vs Whyweft 架构对比与可落地优化方案（含取舍边界、零依赖约束与分批路线图）》并请本人确认优先级，再按小批在 `handoff` 分支推进**。
>
> **红线原则**：
> 坚持 Whyweft 纯 Python 标准库零外部依赖、人工 OpenPGP 审批门控、不照搬重型架构导致过度设计；严禁未经授权合并 `main`、部署运行目录、发版、重装服务或泄露私密数据。
