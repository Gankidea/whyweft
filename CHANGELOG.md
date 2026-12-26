# Whyweft 版本说明

## [2.0.0] - 2026-12-26

本次大版本完成 **V2 作用域零空目录架构、统一卡片规范化与离线批量整理、四态生命周期与 SQLite Schema v3、检索全景概览与白名单显式切项目、本机纯计数提醒、Apache-2.0 开源治理与纯标准库三矩阵合成 CI**，记忆协议升级至 **`1.5.0`**，并维持纯 Python 3.11+ 标准库、零第三方依赖、本地优先与本人签名审批边界。

### 开源治理、纯标准库 CI 与深度加固

- **开源治理与三矩阵合成 CI**：落仓 Apache-2.0 [LICENSE](LICENSE)、[SECURITY.md](SECURITY.md)、[CONTRIBUTING.md](CONTRIBUTING.md) 与纯标准库合成 CI（[.github/workflows/ci.yml](.github/workflows/ci.yml)、[scripts/ci_check.py](scripts/ci_check.py)），覆盖 Ubuntu Python 3.11、Ubuntu Python 3.13 与 macOS Python 3.13 三矩阵的静态白名单/零第三方依赖护栏、版本校验、6 步离线演示与零跳过全量单测门禁。
- **Knolo 轻量化五批能力与逾期保护**：落地版本化 JSON 摘要与合成黄金向量、`verify-retrieval` 与 `mark` 检索投影关联、`read(evidence=true)` 显式 `depends_on` 依赖闭包、`doctor --snapshot` / `sync-plan` 本地对比预演、`export-bundle` / `verify-bundle` 离线检查包，以及 [activity.py](whyweft/activity.py) 64 槽 `OVERDUE_RESERVE` 逾期保留配额与跨端读取回执统计（`doctor --agents`）。
- **6 模块深度加固与两轮独立盲审清零**：全面加固 `activity`、`doctor`、`hosts`、`layout`、`maintenance`、`receipts`（跨端诊断聚合、符号链接/悬空链接/参数漂移/Claude Hook/DSH CLI 体检、NFC 大小写冲突与嵌套空目录清理、加密备份 `unbundle`+`fsckObjects` 与 `0600` 零明文残留、坏状态容错等）；两轮独立盲审发现项（`0 P0 / 0 P1 / 3 P2` 与 V2 四批盲审 `0 P0 / 2 P1 / 5 P2`）全部修复并补齐回归测试。

### V2 作用域零空目录架构与 1:1 阅读镜像

- **零预建空目录与懒创建**：初始化不再预建空目录（`Private/` 零子目录、`Workspace/` 仅建 `vcs/`、`Brain/` 仅建 `99_系统/`），按需通过 `0700`/`O_NOFOLLOW` 安全懒创建；新卡片落 `global/<五组>/` 与 `projects/<scope>/<五组>/`，非活跃卡片自动归入 `<scope>/_archive/` 并裁剪空壳目录；`validate_card_path()` 完整兼容 V1 / V1.6 / V2 三代布局并严守 `01_身份` 隔离。
- **增强 `ww compact-layout` 与 `ww library`**：`ww compact-layout` 默认严格只读并输出结构化预览（`plan`、`remove_indexes`、`remove_empty_dirs`、`preserved_custom_files`），确认后经 `--apply REVIEWED_HEAD` 单次签名提交完成迁移；`ww library` 与 `Brain/` 形成 1:1 作用域阅读镜像，摘要优先提取 `## 结论` 段。

### 统一卡片结构软校验与离线批量整理

- **卡片规范与智能摘要**：新增 [normalize.py](whyweft/normalize.py)，支持 `domain/topic` 主题规范、`对象：结论` 标题范式与 `3+1` 极简正文骨架（`## 结论` / `## 依据` / `## 适用边界` / `## 关联与演进`）；`submit` 执行先验敏感校验与 `【scope·group】` 展示前缀剥离，并给出非阻断软校验提示；`open` / `search` 与阅读镜像优先提取 `## 结论` 纯文本摘要并严守字节预算。
- **离线规范化与模板草稿**：新增 `ww create/edit --template` 骨架草稿生成与 `ww normalize-cards` 离线批量整理工具（`--export-plan` 导出只读规划、`--plan` 预览变更、`--apply REVIEWED_HEAD` 本人签署应用，支持 `--cascade-deps` 级联更新并去重下游 `depends_on`）。

### 四态生命周期、SQLite Schema v3 与只读 `ww audit-purge`

- **四态生命周期**：正式卡片支持 `active` / `demoted` / `superseded` / `revoked` 四态；新增 `ww demote`（单卡及 `--expired` / `--preview` / `--apply` / `--grace-days`）、`ww supersede`（双向维护 `superseded_by` / `supersedes_cards` 并禁止指向已过期卡）、`create/approve --supersedes`、`withdraw --reason` 与 `restore` 省略 `<commit>` 便捷恢复。
- **SQLite Schema v3**：[search.py](whyweft/search.py) 升级至 Schema v3（新增独立 `status` 列，旧 v2 索引首次访问无损自动原子重建并保留 `.usage` 统计）；默认检索仅命中 `active` 卡，`search(include_demoted=true)` 可按需追溯历史降权记录，`revoked` 严格不可见且 `mark` 仅计活跃卡。
- **只读泄露面定位**：新增严格只读、零写盘、防符号链接的 `ww audit-purge`（[maintenance.py](whyweft/maintenance.py)），辅助定位待清理记录在 `Brain/`、`Workspace/` 与历史提交中的出现面，不自动改写 Git 历史。

### 检索全景、白名单显式切项目、本机提醒与协议 `1.5.0`

- **检索全景概览与分页清单**：`open({})` 在 6,144 字节预算内新增 `project_index`、`subjects` 与 `scope_source`；`search(index_only=true, offset=...)` 提供 4 KiB 预算分页轻量清单，方便先览全局再按需 `read`。
- **白名单显式切项目（默认关闭）**：新增 `ww grant --allow-project-select` 与 `ww grant-policy --project-select on|off`；开启后授权宿主可在 `open` / `search` / `read` / `mark` / `submit` 显式传入 `project` 切换已授权项目（未开启或未授权统一返回零白名单泄露拒绝文案），`submit` 双重锁定 `expected_scope == project` 且严禁向 `global` 投递项目内容。
- **本机纯计数提醒**：新增 `ww alert`（及 `tick` / `schedule --notify`），以严格 `?mode=ro` 只读查询输出纯整数计数（待审/冲突/临期/逾期等），内置 4 小时冷却去重、冷却文件安全校验与参数化 `osascript` macOS 通知，零正文与零敏感路径泄露。
- **记忆协议 `1.5.0`**：同步更新服务端 `PROTOCOL` 与 `ww upgrade-hosts` 受管协议块至 `v1.5.0`。

### 升级已有环境

1. 在新版运行目录或源码目录执行 `python3 -B -m whyweft --version`，应显示 `whyweft 2.0.0`。MCP `serverInfo.version` 同步报告 `2.0.0`，记忆协议版本升级至 `1.5.0`。
2. 升级本机运行目录并重启本地代理后，首次查询或 `ww reindex` 会将本地 SQLite 索引自动无损原子升级至 Schema v3，原有 `.usage` 引用计数完整保留，无需改动 `Brain/` 原件。
3. 从 `$HOME` 目录使用新版运行目录执行 `ww upgrade-hosts --dry-run` 确认零路径漂移后，再执行 `ww upgrade-hosts` 自动备份并刷新各宿主受管协议块至 `1.5.0`（默认保留既有 MCP 路径）。
4. 全端升级至 `v2.0.0` 后，由本人在自己终端按需运行 `ww compact-layout`（预览 → `--apply REVIEWED_HEAD`）与 `ww normalize-cards`（`--export-plan` → 审阅 → `--plan` → `--apply REVIEWED_HEAD`）完成真实库目录精简与存量卡片规范化。
5. 全隔离自动化测试规模由 `v1.6.0` 的 135 项扩展至 **289 项**（22 个测试模块，0 跳过）。[验收记录](VERIFICATION.md) · [维护指南](MAINTENANCE.md) · [宿主升级](AGENT-GUIDE.md#升级助手接入)

## v1.6.0 · 2026-12-20

本次版本聚焦**全链路检索与代理性能跃升、生产级稳定性与安全加固、以及零修改只读运维诊断体系**，继续保持零外部 Python 第三方依赖与 Python 3.11+ 兼容。

### 性能跃升（纯合成隔离库基准，种子 `20261213`）

> 以下对比数据均来自隔离临时目录与纯合成卡片基准，用于衡量代码改造前后同机同环境收益，不代表含真实网络/远端同步延迟的端到端表现。

- **两级增量索引同步**：
  - 队列增量（仅 `Workspace/queue/*.json` 变更）：10,000 卡单次 `submit` 后首次查询 P50 由 `1767.96 ms → 67.24 ms`（**26.3x**，`open` `1747.77 → 70.61 ms`）；2,000 卡由 `731.73 → 42.37 ms`（**17.3x**）。
  - 主线推进增量（`main` 推进单卡 `create`/`edit`/`approve`/`reject`/`withdraw`/`restore`，基于 `git diff-tree` 与 `cat-file --batch`）：10,000 卡 `edit` 后首次 `search` P50 由 `1324.63 → 142.10 ms`（**9.3x**），`approve` 后首次 `search` 由 `1323.26 → 173.83 ms`（**7.6x**）；2,000 卡提升 **2.5x–3.2x**。遇非卡片元数据、身份卡、别名变更、超阈值或异常时自动无条件回退全量重建，确保与全量索引逐字段等价。
- **代理热路径去重与并发解耦**：
  - 不可变 `main` OID 信任缓存 + 请求级锁内校验上下文透传：2,000 卡热读 Git 子进程由 `8 → 2`（**-75%**），`open`/`search` P50 由 `113 ms → 38 ms`（**~3x**）。
  - 16 线程有界并发代理 + 锁外单飞冷重建 + 短锁原子切换：冷重建期不再阻塞 `submit` 与外部 CLI，5,000 卡 8 路 5s 读超时由 `50% → 0%`，慢客户端阻塞由 `5.06s → 0.12s`。
- **SQLite 索引构建与分类检索加速（Schema v2）**：
  - 新增独立 `category TEXT` 列与复合索引（`recent_category`、`subjects`）、查询内依赖缓存、分块批量建库与单读连接复用 `open_reader`；冷重建耗时降 **14%–27%**，旧 v1 索引首次访问自动原子升级并保留使用计数。

### 稳定性与安全边界加固

- **代理抗压与优雅停机**：`_line` 增加整包总截止时间防 Slowloris 滴灌；主线程响应 `SIGTERM`/`SIGINT` 先停监听、排空在途请求并按 `(st_dev, st_ino)` 归属清理套接字；显式 `listen(64)` 与瞬时 `accept()` 容错；MCP stdio 规范处理 `null` 参数并支持超长帧排空后保持存活。
- **持久化与自愈**：`atomic()` 补齐父目录 `fsync`；`search.sqlite` 页损、schema 过旧或缓存元数据截断时自动原子重建自愈；`checked.json` 损坏自愈且拒绝符号链接；Git 写事务回滚异常不再掩盖原始错误。
- **目录与审核桥加固**：基于 `O_NOFOLLOW | O_DIRECTORY` + `fstat` 属主校验 + `fchmod` 的 `0700` 目录硬加固（宽 `umask 0o022` 下亦生效，绝不修改符号链接目标）；审核桥坏入箱文件逐条隔离、回调异常路径下仍落盘已签前缀精确回执。

### 运维诊断与多宿主管理升级

- **`ww doctor`**：严格只读全链路体检，一次核查工具链（Python 3.11+/SQLite FTS5/Git/OpenSSH/OpenSSL 3+）、目录权限与符号链接边界（绝不读取 `Private/`）、Git `fsck` 与残留锁、24 小时同步窗口余量、只读 `?mode=ro` SQLite 完整性、零泄露授权/项目统计、代理套接字探活与宿主漂移只读摘要。
- **`ww verify-backup <bundle.cms> --key <privkey>`**：在独立 `0700` 临时目录内离线解密 CMS 备份并执行 `git bundle verify`/`list-heads`，退出时彻底清理明文。
- **`ww review --explain`**：解释隔离/冲突提案的目标版本偏差、并列待审、历史驳回、派生链根因、失效依赖（含自依赖）与可批准性建议。
- **审核桥离线增强**：精准区分远端 24 小时同步过期回执（`stale_sync`），新增默认禁用的显式 `reject` 回调与默认纯只读、`--apply` 显式启用的 `ww review-bridge` CLI。
- **多宿主升级体检（`ww upgrade-hosts`）**：新增 `--dry-run` 只读预检、路径漂移诊断（默认保留不静默覆盖）与 `--refresh-mcp` 备份后显式刷新；补齐 `gemini` CLI 独立配置支持及 `codex`（`config.toml`）只读 TOML 漂移诊断。

### 升级已有环境

1. 在新版源码目录执行 `python3 -m whyweft --version`，应显示 `whyweft 1.6.0`。MCP 的 `serverInfo.version` 同步报告软件版本，记忆协议版本仍为 `1.4.1`。
2. 首次查询或运行 `ww reindex` 会将本地 SQLite 索引平滑原子升级至 Schema v2（`search.base.json` v2），原有 `.usage` 引用计数完整保留，无需修改 `Brain/` Markdown 原件。
3. 升级本机运行目录后需重启本地代理（`ww serve`）并重连各宿主 MCP 客户端；变更宿主配置前建议先执行 `ww upgrade-hosts --dry-run` 预检漂移，确认后再按需执行正式更新或 `--refresh-mcp`。
4. 测试规模由 v1.5.0 的 83 项扩展至 **135 项**（全隔离合成测试，0 跳过）。[验收记录](VERIFICATION.md) · [维护指南](MAINTENANCE.md) · [宿主升级](AGENT-GUIDE.md#升级助手接入)

## v1.5.0 · 2026-12-14

### 审核后可以逐条查证

一条提案离开待审队列，可能已批准、已驳回，也可能被隔离。接入回执模块后，可用原提案 ID 发出 `status` 查询，核对正式记忆的 ID、版本和当前可读性。远端模式下，签名已完成但主线同步尚未确认时，回执会提示等待同步。

- 同一请求内的重复 ID 只处理一次。已经批准的提案不会再次签署。
- 批量处理遇到超时或只完成一部分时，队列与逐条回执依据处理后的同一份记录生成。已撤回、已被取代和依赖失效的版本会显示各自的原因。
- [接入说明](AGENT-GUIDE.md#逐条核对审核结果) · [回执测试](tests/test_receipts.py)

### 有效记录不再被失效项挤出候选列表

检索先核对依赖，再限制候选数。回归用例将 100 条失效记录排在一条有效记录之前，最近记录、中文关键词和代码符号三种查询都能找回它。审核队列也会列出修订针对的记忆和基准版本。

### 升级已有环境

1. 在新版源码目录执行 `python3 -m whyweft --version`，应显示 `whyweft 1.5.0`。MCP 的 `serverInfo.version` 同步报告软件版本，记忆协议版本为 `1.4.1`。
2. 让代理和客户端使用新版源码，重启代理并重新连接。已有同名 MCP 配置会保留，移动过源码目录时请核对启动路径。[宿主升级](AGENT-GUIDE.md#升级助手接入)
3. 自建审核桥需接入 `whyweft.receipts.process`。传输、手机提醒和签名服务由部署方提供。旧回执保留当时的结果，需要现状时请用新的请求名查询。

[验收记录](VERIFICATION.md) · [运行演示](README.md#运行演示)
