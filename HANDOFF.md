# Whyweft 项目交接文档（v1.6.0）

本文档为面向后续接续对话的公开仓库交接基线，维护于固定接续分支 `handoff`（已与 `main` / `v1.6.0` 对齐）。仓库采用白名单 `.gitignore`；本机配置、个人文档、私钥、授权凭证与真实记忆库均不在仓库跟踪范围内，合并至 `main`、部署或发布版本需另行授权。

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

## 二、用户明确提出的要求

1. **所有权与控制边界**：Markdown 原件由本人掌管，正式记忆变更必须经本人密钥签署；AI 仅可通过受限通道提交候选、标记有效引用或提交身份建议，严禁自批记忆、越权读取私人目录、复用其他工具凭证或重新开启临时私人授权。
2. **数据与配置隔离**：公开源码仓与个人私有记忆库严格分离；修改任何宿主或本地配置前必须保留备份；私人资料、真实身份、联系方式、本机路径、凭据和真实训练/业务数据严禁进入公开分支。
3. **跨工具与跨目录体验**：各宿主通过独立授权接入；已授权项目目录返回项目记忆与共享全局记忆，其余目录安全回退为 `global` 只读；新会话第一条消息（含问候与闲聊）先调用 `open({})` 再回应。
4. **交接与迭代规范**：本轮收口需全面核对 Git/GitHub 状态并完成适用验证；清楚区分“已验收”“待复核”“确认缺失”与“优化建议”；使用固定接续分支 `handoff` 承载交接与后续小步迭代，并区分依赖手机的联调与手机暂不可用时可继续推进的独立小批。

---

## 三、已完成且有证据的验收

### 3.1 `v1.6.0` 正式发布前全量实测（2026-12-20，基于 `main` 合并 `handoff` 后）

- **版本核对**：运行 `PYTHONPATH="$PWD" PYTHONNOUSERSITE=1 python3 -B -m whyweft --version` → 输出 `whyweft 1.6.0`。
- **合成演示**：运行 `PYTHONPATH="$PWD" PYTHONNOUSERSITE=1 python3 -B demo.py` → 6 步演示全部通过（同源折叠、项目隔离、v2 签署采纳、v3 反向恢复、生成日结并清理临时库）。
- **全量回归测试**：运行 `PYTHONPATH="$PWD" PYTHONNOUSERSITE=1 python3 -B -m unittest -v` → **135 项全部通过（`Ran 135 tests in 147.947s`, `OK`），无跳过项**。覆盖：
  - `tests.test_bridge`（15 项）：并发代理、锁外单飞重建、Slowloris 整包超时、优雅停机与归属套接字清理、`accept()` 容错、MCP 畸形/超长帧恢复、热读去重与队列增量；
  - `tests.test_doctor`（8 项）：严格只读（含 `0400`/`0500` 只读 SQLite）、零敏感泄露、`Private/` 不触碰、Git 锁/权限/符号链接、24h 窗口、索引损坏、socket 探活与宿主漂移摘要；
  - `tests.test_end_to_end`（17 项）：批量签署需同步、上下文预算、依赖传播恢复、多页读取、画像隔离、`review --explain` 冲突/自依赖诊断；
  - `tests.test_hosts`（18 项）：受管协议块幂等替换、`--dry-run` 只读预检、路径漂移与 `--refresh-mcp`、`gemini` CLI 与 `codex` TOML 只读诊断；
  - `tests.test_maintenance`（11 项）：日结计数与单快照复用、附件校验、调度、CMS 备份失败诊断与离线 `verify-backup` 验真；
  - `tests.test_receipts`（12 项）：防重签、`status` 只查、`stale_sync`、显式 `reject`、`review-bridge` CLI、坏入箱隔离与异常前缀回执落盘；
  - `tests.test_retrieval_budget`（4 项）：`global_only` 排除项目、Top-1 精确度与符号无误报；
  - `tests.test_search`（23 项）：Schema v2 分类索引、密集失效找回、旧索引原子升级与页损自愈、队列增量与 `main` 推进 `git diff-tree` 增量等价及回退；
  - `tests.test_v13`（5 项）：目录绑定、`global` 回退、跨项目隔离、策略更新与 `check`；
  - `tests.test_vcs`（14 项）：GitHub 私有仓库校验、设备撤销、不可变信任缓存、合并校验、`checked.json` 自愈、回滚异常保护、`changed_paths`/`read_blobs_at` 与 `0700` 目录属主加固；
  - `tests.test_weave`（8 项）：仅元数据探测、敏感/身份拦截、去重冲突、防篡改。

### 3.2 已有发布文档与合成基准证据（见 `VERIFICATION.md` 与 `CHANGELOG.md`）

- **检索组件基准**：`benchmark.py --size 100000 --queries 500 --restarts 30`（种子 `20261213`），十万条合成记录建索引 `35.93` 秒，索引 `649.85 MiB`；单路 P99 `14.56 ms`，四路并发 P99 `59.54 ms`，写入后读取 P99 `19.26 ms`，重启后首次查询 P99 `85.63 ms`。
- **审核桥模拟多端实验**：使用临时 Git 仓库模拟 5 个混合批准请求（其中 1 条已在桌面端签署），审核桥仅触发 1 次合成签署，未重复批准。
- **公开页面验证**：`v1.5.0` 发布后已通过匿名浏览器核验 GitHub 发布页与文档展示（记录于 `CHANGELOG.md` 与项目记忆）。

---

## 四、已实现但待复核的内容

| 编号 | 待复核事项 | 验收条件 | 外部依赖 |
|---|---|---|---|
| R1 | 真实手机审核端到端闭环 | 真机发出 `approve` 与 `status` 请求，Mac 端 `receipts.process` 仅签署未批准提案、正确返回 `outbox` 回执，远端推送后在手机端确认 `effective: true` 与重复请求不重签 | 真实手机端、私有通信传输层、本人签名环境与私有 Git 远端 |
| R2 | 全部 6 款宿主新会话自动开场与跨目录切换实机抽检 | Codex、Claude Code、Gemini CLI、Antigravity、DeepSeek Harness、WorkBuddy 在项目目录与非项目目录各自通过独立新会话验证首轮 `open({})`、`project_scope` 切换与待审可见性 | 各宿主的本地安装环境、有效桌面 GUI 权限与个人授权会话 |
| R3 | 真实多设备并发竞争、设备撤销传播与长期休眠日结 | 两台真实设备离线各写提案后重连同步、撤销其中一台设备并验证边界外提案隔离、设备睡眠跨多日后 `tick --leader` 正确补出日结 | 第二台物理/隔离设备、真实私有 Git 远端与多日真实时间跨度 |
| R4 | `ww upgrade-hosts` 在真实多宿主升级场景的增量复验 | 对已配置但指令过旧的多宿主运行 `upgrade-hosts` 后，备份完整生成、不破坏用户原有内容与已有 MCP 条目、重复运行返回 `unchanged` | 各宿主真实用户配置目录现状（如本机 Antigravity 实际优先使用工作区插件与规则文件） |
| R5 | 十万条真实签名卡片全链路端到端延迟 | 含签名验证、Git 读写、Unix IPC、SQLite 查询与宿主调用在内的全链路延迟满足日常交互可接受阈值 | 十万级带真实签名卡片的测试库生成环境与压测时长 |

---

## 五、确认缺失的功能

| 编号 | 缺失项 | 验收条件 | 外部依赖 |
|---|---|---|---|
| M1 | 开源许可证文件 `LICENSE` | 根目录补充本人选定的 `LICENSE` 并纳入 `.gitignore` 白名单，同时更新 `README.md` 许可证声明 | 需要本人决策并授权采用的开源协议类型 |
| M2 | 手机审核桥外部传输、通知推送与独立签名包装器 | 提供独立、可配置的传输投递、超时重试与本人解锁签名触发脚本，与 `receipts.process` 对接跑通 | 手机端接入载体、加密传输通道与 macOS 本人钥匙串/签名环境 |
| M3 | `receipts.py` 的 `reject` 动作支持及桥接 CLI 子命令 | **已在 `v1.6.0` 正式发布**（默认安全禁用的显式 `reject` 回调、混合批/重复/远端同步防护，以及默认纯只读、`--apply` 显式启用的 `review-bridge` CLI） | 待与真机链路（R1/M2）一并实机联调 |
| M4 | `hosts.py` 对 `gemini` CLI 的支持，以及 `codex`（TOML）/ `deepseek-harness` 的 MCP 体检报告 | **已在 `v1.6.0` 正式发布**（`hosts.wiring()` 已补齐 `gemini` CLI 的 `~/.gemini/GEMINI.md` 与 `~/.gemini/settings.json` 隔离配置；`codex` 通过 Python 3.11+ 标准库 `tomllib` 只读诊断 `~/.codex/config.toml` 路径漂移且不改写 TOML，`deepseek-harness` 明确报告需人工核对） | 待随 R4 在真实多宿主环境实机增量复验 |
| M5 | `Private` 目录自动加密与多宿主自动历史爬虫 | **当前有意设计为缺失以保障安全边界**；如需改变需单独立项评审加密密钥托管与跨账号权限隔离方案 | 本人安全边界决策与专用密钥体系 |

---

## 六、值得优化的地方

| 编号 | 优化点 | 依据类型 | 具体线索与建议 |
|---|---|---|---|
| O1 | `search.py` 按 `category` 过滤依赖 `json_extract` 且密集失效场景检查开销上升 | **已在 `v1.6.0` 发布** | `whyweft/search.py`（`SCHEMA_VERSION = 2`）新增独立 `category TEXT` 列、`recent_category`/`subjects` 复合索引、查询内依赖查找缓存及旧索引自动原子重建，`whyweft/store.py` 纳入 schema 版本校验；`benchmark.py` 新增密集依赖失效与分类过滤场景并输出 P50/P95/P99 与检查开销，`tests/test_search.py` 已补齐回归单测。 |
| O2 | `receipts.py` 对远端 24 小时同步过期报错提示过于笼统 | **已在 `v1.6.0` 发布** | `whyweft/api.py` 抽取 `STALE_SYNC_ERROR` 并兼容缺失 `at` 时间戳；`whyweft/receipts.py` 精准返回 `stale_sync`（`effective: None`）与同步后 `status` 查证指引，已在 `tests/test_receipts.py` 补齐离线回归测试。 |
| O3 | `hosts.py` 跳过已有同名 MCP 条目时无法发现路径漂移 | **已在 `v1.6.0` 发布** | `whyweft/hosts.py` 与 `ww upgrade-hosts` 已新增只读 `--dry-run` 预检、已有 `whyweft` MCP 条目 `command`/`env.PYTHONPATH`/`--credential` 路径漂移诊断（默认保留不静默覆盖）以及显式备份后刷新的 `--refresh-mcp`，并在 `tests/test_hosts.py` 补齐 18 项全隔离单测。 |
| O4 | 大库重建索引期间 `locked(home)` 串行锁与 5 秒套接字超时潜在竞争 | **已在 `v1.6.0` 发布** | 离线 1k/5k/10k/20k 合成库高并发复现证实：`bridge.py:237` 的 `conn.settimeout(5)` 仅作用于服务端连接 I/O（原生客户端 `_request` 为 60s，Claude 钩子为 8s），但单线程 `_serve` 循环 + 在 `locked(home)` 内同步执行 `snapshot`/`search.rebuild` 会导致慢客户端队头阻塞 5s、重建期阻塞 `submit`/外部 CLI，且并发 `submit` 反复触发全量 `snapshot`（5k 卡 5s 客户端超时率 50%~81%，10k 卡 100%，20k 卡 16 路混合总耗时 39.2s + 恢复 17.2s，超时后索引与锁均未损坏）。已在 `bridge.py`/`store.py`/`api.py`/`common.py` 落地有界并发线程（16）、锁外单飞重建 + 短锁原子切换（兼顾并发 `submit` 增量补齐与重建后重校验授权）及控制字符正则/去重扫描优化：冷重建耗时降 28%~35%，5k 卡 8 路 5s 超时清零（50%→0%），1k~20k 全部 `submit` 零超时（<1s），10k/20k 16 路 60s 总耗时由 22.8s/39.2s 降至 8.9s/17.3s，慢客户端阻塞由 5.06s 降至 0.12s；`tests/test_bridge.py` 新增 4 项确定性并发回归单测。注：≥10k 卡首次冷重建本身约 5.9s~12.0s，原生 60s 客户端零超时，若外部调用方设 ≤5s 读超时仍会等待冷建库完成。 |
| O5 | 缺少离线只读自动化 CI（GitHub Actions） | **待复现假设** | 当前依赖人工运行 `unittest` 与 `demo.py`（见 `VERIFICATION.md` 每次发布人工统计）；若后续持续演进，增加纯合成数据的 GitHub Actions 回归检查可防止引入退化，但需本人授权放入 `.github/workflows/` 及白名单。 |

---

## 七、执行顺序与待办清单

### 7.1 总体执行顺序

1. **首轮复核（新对话第一步）**：进入仓库先执行 `git status -sb`、`git fetch origin`、核对 `handoff` 与 `main` 指向，运行 `--version`、`demo.py` 与 `unittest -v` 建立本轮测试基线。
2. **手机可用时（优先 P0）**：优先完成 **R1（真实手机审批闭环）**，随后按需补齐 **M2** 外部桥接脚本并实测。
3. **手机暂不可用时（并行/顺序推进独立小批）**：严格按以下**小批 A → B → C → D** 推进，每批独立验证并保持全量 `unittest` 零跳过通过后再提交到 `handoff`（严禁混改、严禁越权合并到 `main`）：

### 7.2 手机暂不可用时可继续推进的小批

- **小批 A：审核桥离线稳健性增强（对应 M3 + O2）— 已在 `handoff` 完成**
  - 已在 `whyweft/api.py` 与 `whyweft/receipts.py` 细化远端 24 小时同步过期回执（`stale_sync`，`effective: None`）及恢复路径；
  - 已实现默认安全的显式 `reject` 回调支持（重复幂等、防误伤已批准/隔离/未知项、同轮冲突拦截、远端 `sync_pending` 对称提示）与受保护的 `review-bridge` CLI（默认只读、显式 `--apply approve/reject` 才用本机密钥逐条签署并同步）；
  - 已在 `tests/test_receipts.py` 扩展至 10 项离线单测并完成全量 87 项零跳过回归。
- **小批 B：检索分类索引与密集失效压测（对应 O1）— 已在 `handoff` 完成**
  - 已在 `whyweft/search.py`（`SCHEMA_VERSION = 2`）与 `whyweft/store.py` 落地独立 `category TEXT` 列、复合索引（`recent_category`、`subjects`）、单次查询内依赖查找缓存，以及旧索引（缺 `category` 列或 schema 过旧）自动原子重建与失败回退保护；
  - 已在 `benchmark.py` 补充 5 组密集依赖失效与分类过滤压测场景（保留全部既有参数与 JSONL 输出兼容），输出 P50/P95/P99 与检查开销指标；
  - 已在 `tests/test_search.py` 扩展至 18 项单测并完成全量 92 项零跳过回归。
- **小批 C：宿主升级体检与路径漂移诊断（对应 O3 + M4）— 已在 `handoff` 完成**
  - 已在 `whyweft/hosts.py` 与 `whyweft/__main__.py` 新增 `ww upgrade-hosts --dry-run` 只读预检（不写文件、不建备份目录）与已有 `whyweft` MCP 条目的 `command`/`env.PYTHONPATH`/`--credential` 路径漂移诊断（默认保留不静默覆盖，提供显式 `--refresh-mcp` 备份后安全刷新 JSON 条目）；
  - 已在 `hosts.wiring()` 补齐 `gemini` CLI（`~/.gemini/GEMINI.md` 共享中立受管块 + `~/.gemini/settings.json`，与 `antigravity` 配置/凭证严格隔离、缺失目录或凭证安全跳过），并为 `codex`（`tomllib` 只读检查 `~/.codex/config.toml`）与 `deepseek-harness` 输出清晰的 `manual-mcp` 体检状态；
  - 已同步更新 `AGENT-GUIDE.md` 与 `HANDOFF.md`，在 `tests/test_hosts.py` 扩展至 18 项全隔离单测并完成全量 99 项零跳过回归。
- **小批 D：文档与工程治理（对应 M1 + O5，需本人授权确认）**
  - 若本人选定开源协议，新增 `LICENSE`、更新 `.gitignore` 白名单及 `README.md`；
  - 若本人授权，补充仅跑合成测试与 `demo.py` 的离线 CI 配置。

### 7.3 持续深度迭代路线图（Batch E1–E5，稳定性 / 性能 / 安全 / 诊断全面升级）

- **Batch E1：核心索引构建与扫描加速 + 原子持久性及 SQLite 损坏自愈 — 已在 `handoff` 完成**
  - **涉及模块**：`whyweft/common.py`、`whyweft/search.py`、`whyweft/store.py`、`whyweft/api.py`、`whyweft/receipts.py`、`tests/test_search.py`；
  - **稳定性加固**：`common.atomic` 补齐父目录 `fsync_dir` 与可识别 `.whyweft-tmp-` 前缀；新增 `common.read_cache` 容错读取一次性缓存文件（仍拒绝符号链接）；`search.py` 全连接统一 `PRAGMA busy_timeout = 5000` 并新增 `integrity_ok`（`PRAGMA quick_check(1)`）；`store.py` 与 `api.py` 实现 `search.json`/`search.hashes` 截断损坏、增量更新异常及页内 B-tree 损坏（即便 page 1 schema 完整）全自动原子重建自愈；
  - **性能加速**：`search.py` 批量重建采用临时库关闭日志/延迟建二级索引/500 行分块 `executemany` + 文件与目录 `fsync`、预编译正则与去重中文二元 `map(str.__add__)`、ASCII `_norm` 快路径、`_channel` LRU 缓存及单快照连接复用 `open_reader`；`common.py` 分段门控敏感词检查避免全字符回溯；`store.py` 去除重复字段扫描与重复 `vcs.verify`；`receipts.py` 批量核验复用索引句柄；
  - **隔离前后实测对比（种子 `20261213`）**：
    - `store.records(2,000 卡)`：`0.428s → 0.276s`（**-35.5%**）；
    - `store.database(2,000 卡冷建)`：`0.820s → 0.600s`（**-26.8%**）；
    - `search.rebuild(10,000 卡)`：`2.844s → 2.450s`（**-13.9%**），索引 `67.08 → 65.89 MiB`；
    - `search.rebuild(20,000 卡)`：`5.999s → 4.994s`（**-16.8%**），索引 `134.59 → 132.06 MiB`；
    - `open()` 3 路查询 SQLite 层：`1.99ms → 1.61ms`（**-19.3%**，且共享单一一致快照）；
    - 故障注入验证（截断 `search.json`/`search.hashes`、保留 page 1 破坏页内数据、增量更新抛 `DatabaseError`、并发 `mark`+`query`）全部通过，`tests/test_search.py` 扩至 21 项，全量 106 项零跳过通过。
- **Batch E2：代理热路径去重与队列增量同步加速 — 已在 `handoff` 完成**
  - **涉及模块**：`whyweft/vcs.py`、`whyweft/search.py`、`whyweft/store.py`、`whyweft/api.py`、`whyweft/bridge.py`、`tests/test_vcs.py`、`tests/test_bridge.py`、`tests/test_search.py`；
  - **改造落地**：
    - `vcs.py` 新增按不可变 `(resolved_brain, main_oid)` 键控的有界 LRU 信任缓存（每次返回独立 JSON 副本，防原地修改污染；`main` 变更或设备撤销后自动失效），合并 `verify()`（单次 `status --porcelain=v2 --branch`）与 `_base_check()`（单次 `rev-parse`），`checked.json` 接入 `read_cache` + OID 校验自愈（保持符号链接拒绝），并为 `_write()`/`_change()`（及 `store._write()`）回滚路径增加异常保护，防止回滚出错掩盖原始异常；
    - `bridge.py` → `api.py` → `store.py` 透传单次锁内请求级校验上下文（复用已核验 `state`/`trust`/`head`/`heads`/`vcs_stamp`，绝不跨锁或跨请求缓存授权状态，完整保留设备撤销、24h 同步过期、跨项目隔离与主线回退语义）；
    - `store.py` + `search.py` 实现仅 `Workspace/queue/*.json` 增删改时的增量索引同步（按文件内容 SHA-256 精确识别队列变更，结合 `search.base.json` 与 `search.sqlite` 跳过 `Brain/` 全库扫描并保持 `search.hashes`/`search.json` 与全量重建完全一致；任何元数据漂移或 `sqlite3.DatabaseError` 自动回退全量重建）；
  - **隔离前后实测对比（纯合成库，种子 `20261213`）**：
    - 热读 `bridge._dispatch(open)`（2,000 卡）：Git 子进程 `8 → 2`（**-75%**），P50 `113.11ms → 38.33ms`（**-66.1%，3.0x**），P95 `117.75ms → 42.59ms`，P99 `118.13ms → 43.47ms`；
    - 热读 `bridge._dispatch(search)`（2,000 卡）：Git 子进程 `8 → 2`（**-75%**），P50 `113.57ms → 38.84ms`（**-65.8%，2.9x**），P95 `133.99ms → 40.93ms`，P99 `151.70ms → 41.38ms`（**-72.7%，3.7x**）；
    - 热读 `bridge._dispatch(read)`（2,000 卡）：Git 子进程 `6 → 2`（**-66.7%**），P50 `94.75ms → 37.37ms`（**-60.6%，2.5x**），P95 `111.94ms → 43.60ms`，P99 `129.70ms → 48.45ms`；
    - 2,000 卡单次 `submit` 后首次查询：`search` P50 `731.73ms → 42.37ms`（**-94.2%，17.3x**），`open` P50 `699.75ms → 42.71ms`（**-93.9%，16.4x**）；
    - 10,000 卡单次 `submit` 后首次查询：`search` P50 `1767.96ms → 67.24ms`（**-96.2%，26.3x**），`open` P50 `1747.77ms → 70.61ms`（**-96.0%，24.8x**）；
    - 新增 7 项隔离单元测试（`test_vcs` +4、`test_bridge` +2、`test_search` +1），全量 113 项零跳过通过。
- **Batch E3：Unix Socket 代理抗压、优雅停机与审核桥/维护健壮性加固 — 已在 `handoff` 完成**
  - **涉及模块**：`whyweft/bridge.py`、`whyweft/receipts.py`、`whyweft/maintenance.py`、`whyweft/store.py`、`tests/test_bridge.py`、`tests/test_receipts.py`、`tests/test_maintenance.py`；
  - **改造落地**：
    - `bridge.py`：`_serve` 仅在主线程安全注册/恢复 `SIGTERM`/`SIGINT` 处理器，停机时先关监听停止接收新连接、按总时限排空在途工作线程，并通过 `(st_dev, st_ino)` 归属校验清理本机套接字文件（防误删覆盖套接字与停机残留死套接字）；`_line(conn, timeout)` 基于 `time.monotonic()` 动态缩减每次 `recv` 剩余超时，实施整包总截止时间与 `LIMIT` 帧长硬上限，杜绝 Slowloris 逐字节滴灌耗尽线程池；显式 `listen(64)` 并对 `EINTR`/`EAGAIN`/`ECONNABORTED`/`EMFILE`/`ENOBUFS` 等瞬时 `accept()` 错误安全容错与短退避；`_mcp` 规范将 `params: null`/`arguments: null` 归一化为 `{}`、拒绝非对象参数与非法方法/ID，并新增 `_read_mcp_frame` 分块排空超长帧且返回标准 JSON-RPC `-32600` 错误后保持帧对齐与服务存活；
    - `receipts.py`：`_requests` 对非 UTF-8、畸形 JSON、不可读权限文件、目录误入、符号链接及超 1 MiB 入箱文件逐条隔离并写出清晰错误回执，不阻断相邻合法请求；`process` 在回调抛任意异常路径下通过 `_finalize` 基于真实仓库快照写出已到达/已尝试请求的精确回执（含已签前缀与失败项状态）并刷新 `queue.json` 与 `proposals/`，同时保留未到达请求与原始异常传播；
    - `maintenance.py` + `store.py`：`_backup` 改为先检查 `openssl cms` 与 `git bundle` 子进程 `returncode` 并保留精简 `stderr` 诊断（避免 `FileNotFoundError` 掩盖真实错误），再校验输出产物存在且非空，任何异常均由 `TemporaryDirectory` 与 `finally` 清理子进程和半成品；`_daily` 复用单次已核验上下文与 `store.snapshot(home, ctx=ctx)`（经 `store.database(..., ctx=ctx, snapshot=snap)` 透传），消除冷/过期索引场景下的二次全库扫描并保证目录、索引与日结视图完全一致；
  - **故障注入与全量回归实测**：
    - 新增 8 项确定性全隔离单测（`test_bridge` +4、`test_receipts` +2、`test_maintenance` +2），覆盖 Slowloris 滴灌超时与线程池恢复、`SIGTERM`/非主线程优雅排空与归属套接字清理、`accept()` 瞬时错误容错、MCP `null` 参数/畸形 JSON/非 UTF-8/超长帧恢复、审核桥 5 类坏入箱文件隔离与 `approve`/`reject` 回调异常前缀回执落盘、备份失败错误保留与残留清理，以及冷索引日结单快照计数验证；
    - `python3 -B -m whyweft --version` → `whyweft 1.5.0`；`python3 -B demo.py` → 6/6 步通过；`python3 -B -m unittest -v` → **121 项全通过（`Ran 121 tests in 124.889s`, `OK`），0 跳过**。
- **Batch E4：所有者只读全链路体检（`ww doctor`）、备份验真（`ww verify-backup`）与冲突排障诊断（`ww review --explain`）— 已在 `handoff` 完成**
  - **涉及模块**：`whyweft/doctor.py`（新增）、`whyweft/__main__.py`、`whyweft/maintenance.py`、`whyweft/store.py`、`MAINTENANCE.md`、`AGENT-GUIDE.md`、`tests/test_doctor.py`（新增）、`tests/test_maintenance.py`、`tests/test_end_to_end.py`；
  - **改造落地**：
    - `doctor.py` + `__main__.py`：新增严格只读（`unlocked=True`、免 `state.json` 强校验以支持异常/未建库诊断）的 `ww doctor`（支持 `--socket <path>` 与 `--json`），覆盖工具链（Python 3.11+、SQLite FTS5 trigram、Git、OpenSSH、OpenSSL 3+）、核心目录权限与符号链接边界（绝不读取或遍历 `Private/`）、Git `fsck --connectivity-only` 与 `.git/*.lock` 残留检测、24 小时同步窗口剩余时长/临期/超期状态、SQLite `user_version` 与只读 `integrity_ok()`、零路径/零密钥泄露的授权与项目目录统计、轻量非阻断 broker socket 探活以及复用 `hosts.upgrade_hosts(..., dry_run=True)` 的宿主配置漂移只读摘要，输出整体状态（`ok`/`warn`/`error`）与可执行建议；
    - `maintenance.py` + `__main__.py`：新增离线 `ww verify-backup <bundle.cms> --key <privkey>`（可选 `--cert`，`unlocked=True` 免锁支持无库目录离线验真），在独立 `0700` `tempfile.TemporaryDirectory()` 内执行 OpenSSL CMS 解密与空裸仓 `git bundle verify`/`list-heads`，返回可恢复状态、refs 摘要与大小并在 `finally` 彻底清除临时明文；
    - `store.py` + `__main__.py`：保持 `ww review` / `ww review --show` 向后兼容，新增 `--explain`（`explain_proposal` / `review_items`）精准诊断 `held` / 冲突提案的目标版本偏差、取代决议、并列待审竞争、历史驳回主题、派生链根因与 `depends_on` 缺失/撤回/取代/过期明细，并给出 `can_approve` 判定与下一步处理建议；
  - **全隔离回归实测**：
    - 新增 10 项全隔离单测（`test_doctor` +8、`test_maintenance` +1、`test_end_to_end` +1），均使用独立临时 `HOME` 与临时库，覆盖零敏感泄露、只读不改盘、24h 窗口、残留锁、损坏 SQLite、socket 探活、合法/篡改/错密钥/坏 bundle 备份验真无明文残留及 `review --explain` 全场景；
    - `python3 -B -m whyweft --version` → `whyweft 1.5.0`；`python3 -B demo.py` → 6/6 步通过；`python3 -B -m unittest -v` → **131 项全通过（`Ran 131 tests in 140.183s`, `OK`），0 跳过**。
- **Batch E5（收官批）：`main` 推进 `git diff-tree` 增量索引更新 + `layout.py` 敏感目录 `0700` 硬加固 — 已在 `handoff` 完成**
  - **涉及模块**：`whyweft/vcs.py`、`whyweft/store.py`、`whyweft/search.py`、`whyweft/layout.py`、`tests/test_search.py`、`tests/test_vcs.py`、`HANDOFF.md`；
  - **改造落地**：
    - `vcs.py`：新增 `changed_paths(home, old_oid, new_oid, max_changes=64)`（严格校验 40-hex OID 与祖先关系，使用 `git diff-tree --no-commit-id --name-status -r --no-renames -z`，拒绝 rename/copy/非 `A/M/D`/超阈值/异常并统一返回 `None` 触发全量回退）与 `read_blobs_at(home, oid, rel_paths)`（单次 `cat-file --batch` 字节长度精准批量读取旧版本卡片）；
    - `store.py` + `search.py`：升级 `search.base.json` 至 `v2`（记录 `main_oid`、`heads`、`aliases_digest`、`approved_decision_ids`/`rejected_ids`/`retired_ids`、`undecided_base_proofs` 与 `has_missing_groups`），抽出共享 `_compute_pending_from_meta`（支持只读连接叠加增量卡片与 `search.approved_subject_exists(..., exclude_ids=...)`），落地 `_try_main_incremental_sync` 并接入 `database_if_ready`/`database`/`refresh_database_unlocked`：单卡 `create`/`edit`（含改名改分类迁移）/`approve`（含 `agent/*` 同步追加）/`reject`/`withdraw`/`restore` 均跳过 `Brain/` 全扫，精确同步 SQLite 卡片/FTS5/冲突标志/`depends_on` 依赖链可见性与派生提案 `held ↔ pending` 传播；凡遇非卡片元文件（如信任清单 `devices.json`）、别名变更、`01` 身份卡、`old_oid` 无效/非祖先、超阈值变更或 `sqlite3.DatabaseError` 均无条件安全回退全量重建，确保与全量重建逐字段 100% 等价；
    - `layout.py`（及 `vcs.py` 初始化目录）：新增基于 `O_NOFOLLOW | O_DIRECTORY` + `os.fchmod(..., 0o700)` 的 `ensure_private_dir()`，在 `local()` 与 `initialize()` 中逐层加固 `home`、`Brain`、`Workspace`、`Private` 及全部敏感子目录权限至 `0o700`（宽 `umask 0o022` 下亦生效，绝不追踪或修改符号链接）；
  - **隔离前后量化对比（纯合成库，种子 `20261213`，单卡变更推进 `main` 后首次 `api.call` 延迟）**：
    - 2,000 卡（7 轮）：
      - `edit` 后首次 `search`：P50 `328.20 → 103.90 ms`（**-68.3%，3.2x**），P95 `344.33 → 117.20 ms`，P99 `346.56 → 119.41 ms`；
      - `edit` 后首次 `open`：P50 `334.31 → 107.40 ms`（**-67.9%，3.1x**），P95 `341.23 → 118.49 ms`，P99 `343.06 → 121.19 ms`；
      - `approve` 后首次 `search`：P50 `339.81 → 134.30 ms`（**-60.5%，2.5x**），P95 `356.86 → 160.14 ms`，P99 `360.81 → 168.54 ms`；
      - `approve` 后首次 `open`：P50 `335.59 → 134.69 ms`（**-59.9%，2.5x**），P95 `340.02 → 177.14 ms`，P99 `340.58 → 178.13 ms`；
    - 10,000 卡（5 轮）：
      - `edit` 后首次 `search`：P50 `1324.63 → 142.10 ms`（**-89.3%，9.3x**），P95 `1340.51 → 157.15 ms`，P99 `1341.80 → 160.03 ms`；
      - `edit` 后首次 `open`：P50 `1328.88 → 145.90 ms`（**-89.0%，9.1x**），P95 `1348.06 → 163.92 ms`，P99 `1350.10 → 166.14 ms`；
      - `approve` 后首次 `search`：P50 `1323.26 → 173.83 ms`（**-86.9%，7.6x**），P95 `1364.16 → 175.82 ms`，P99 `1370.20 → 176.04 ms`；
      - `approve` 后首次 `open`：P50 `1334.93 → 174.75 ms`（**-86.9%，7.6x**），P95 `1353.39 → 179.94 ms`，P99 `1354.27 → 180.82 ms`；
  - **全隔离回归实测**：
    - 新增 4 项确定性隔离单测（`test_search` +2、`test_vcs` +2），覆盖 `create`/`edit`/`approve`/`reject`/`withdraw`/`restore` 逐字段等价、依赖链与派生提案传播、非卡片/信任清单/无效 OID/超阈值/SQLite 错误全回退、`changed_paths`/`read_blobs_at` 边界，以及 `umask 0o022` 下 `layout.local()`/`initialize()` `0700` 硬加固与符号链接零篡改防护；
    - `python3 -B -m whyweft --version` → `whyweft 1.5.0`；`python3 -B demo.py` → 6/6 步通过；`python3 -B -m unittest -v` → **135 项全通过（`Ran 135 tests in 159.347s`, `OK`），0 跳过**。
- **E1–E5 整轮持续迭代总成果汇总（`handoff` 相对 `v1.5.0` 基线）**：
  - **性能跃升**：冷库建索引降 14%–27%（E1）；代理热读 Git 子进程减 67%–75%、延迟降 61%–66%（E2）；10k 卡队列变更首次查询由 `1.77s → 67ms`（26x，E2），10k 卡主线推进（`edit`/`approve`）首次查询由 `1.33s → 142–175ms`（7.6x–9.3x，E5），全链路读写全面告别 O(N) 磁盘扫描；
  - **稳定性与安全加固**：原子写目录 `fsync` + SQLite 页损/元数据损坏全自动自愈（E1）；不可变 OID 信任缓存 + 写回滚异常保护（E2）；代理 Slowloris 整包超时防护、优雅停机归属套接字清理、MCP 畸形/超长帧恢复、审核桥坏入箱隔离与前缀回执落盘、备份失败诊断（E3）；无符号链接追踪的 `0700` 目录权限硬加固（E5）；
  - **运维诊断与回归质量**：补齐严格只读全链路体检 `ww doctor`、离线备份验真 `ww verify-backup` 与冲突排障 `ww review --explain`（E4）；单元测试由 `v1.5.0` 的 **83 项** 扩展至 **135 项（+52 项）**，保持零外部 Python 依赖、全量 0 跳过通过。
- **合并前独立全面代码复核与 `v1.6.0` 正式发布（2026-12-20）— 已完成**：
  - 覆盖安全与隔离边界、仓库白名单审计、并发/两级增量索引等价性、审核桥回执健壮性、零第三方依赖与 Python 3.11+ 兼容性及文档一致性；
  - 发现 **0 个 P0、0 个 P1、4 个 P2** 并已全部最小修复且补齐回归断言（`67e8130`）；
  - 经本人授权已合入 `main`、提升版本至 `1.6.0`、更新 `CHANGELOG.md` / `VERIFICATION.md` / `README.md` / `HANDOFF.md`、通过 135/135 全量零跳过验证并打标发布 `v1.6.0`，`handoff` 已快进对齐 `main`。

---

## 八、新对话接续 Prompt

> 请接续推进 Whyweft 项目（工作在固定接续分支 `handoff`，当前已对齐 `main` / `v1.6.0`；未获明确授权不要合并到 `main`、不要部署或发版）。
>
> **第一件要做的事**：
> 1. 调用 Whyweft `open({})` 获取当前项目记忆；
> 2. 运行 `git status -sb`、`git fetch origin --prune --tags`、`git log --oneline --decorate -n 12` 核对本地 `handoff`、`main` 与 GitHub 远端尖端是否一致；
> 3. 阅读 `HANDOFF.md`、`CHANGELOG.md` 和 `VERIFICATION.md`，并运行 `PYTHONPATH="$PWD" PYTHONNOUSERSITE=1 python3 -B -m whyweft --version`（确认 `whyweft 1.6.0`）、`PYTHONPATH="$PWD" PYTHONNOUSERSITE=1 python3 -B demo.py` 和 `PYTHONPATH="$PWD" PYTHONNOUSERSITE=1 python3 -B -m unittest -v` 确认当前 135 项测试全通过、0 跳过（保留所有未跟踪的个人文档、本机配置与受保护文件）。
>
> **验证通过后按以下优先级推进**：
> - 若本人本轮提供真机手机端与通信条件：按 `HANDOFF.md` 第四章 **R1** 与第五章 **M2** 联调真实手机审批闭环与 `status` 查证；
> - 若本人本轮授权实机多宿主抽检：按 **R2** / **R4** 对各宿主新会话自动开场与 `upgrade-hosts` 做实机增量复验；
> - 若本人本轮授权开源治理（小批 D）：补充 `LICENSE`（M1）与纯合成离线 CI（O5）。
