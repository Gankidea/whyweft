# Whyweft

**换个助手，也知道当初为什么这么改。**

Whyweft 把跨 AI 助手共享的工程决策与依据保存为本机 Markdown 文件，由 Git 保留完整版本历史。AI 只能通过本机 Unix 套接字或 MCP 提交待审提案，必须经本人 SSH 密钥签署后才会更新正式记录。零 Python 第三方依赖，当前发布版为 `v2.0.0`（记忆协议 `1.5.0`）。

[运行演示](#运行演示) · [建库与审核](GETTING-STARTED.md) · [接入助手](AGENT-GUIDE.md) · [首次导入](IMPORT.md) · [远端同步](SYNC.md) · [维护与体检](MAINTENANCE.md) · [验收记录](VERIFICATION.md) · [安全策略](SECURITY.md) · [参与贡献](CONTRIBUTING.md) · [v2.0.0](CHANGELOG.md)

## 运行演示

订单系统开始支持分批付款，第二笔付款被当成重复回调。接手的助手通过 `open` 会同时看到正式决定与待审新证据：

> **已审核**　按订单号去重，前提是每单只付款一次。
>
> **未核实**　分批付款用例 T24 失败。改按支付事件 ID 去重。

在 macOS 或类 Unix 终端运行以下命令。核心运行零 `pip` 依赖，需 Python 3.11+（SQLite 支持 FTS5 trigram）、支持 SSH 签名与 SHA-1 仓库的 Git，以及支持 `ssh-keygen -Y` 的 OpenSSH；加密备份与验真另需 OpenSSL 3+，GitHub 私有远端校验另需 `gh`。

```sh
git clone https://github.com/Gankidea/whyweft.git
cd whyweft
python3 -B -m whyweft --version
python3 -B demo.py
```

预期版本输出为 `whyweft 2.0.0`。随后 [演示脚本](demo.py) 会在独立临时目录中生成一次性 Ed25519 密钥，离线模拟 Codex、WorkBuddy 与 Claude 三个助手的完整接力：

1. 两份同源历史摘要折叠为一条正式记录；
2. WorkBuddy 在同项目看到「已审核」与「未核实」并存，Claude 在另一项目看不到该提案；
3. 模拟本人签署产生 **v2**（改按支付事件 ID 去重），再用 `restore` 通过反向提交恢复为 **v3**（v2 及其依据仍留在 Git 历史里）；
4. 第 ⑥ 步生成本机日结报告即完成。全程不连接模型或远端，退出时自动清除临时库与一次性密钥。macOS 也可双击 [Whyweft.command](Whyweft.command) 选 `1`。

## 一条记忆如何生效

- **助手只提线索，不改主线**　确认决策、测试完成或阶段交付时，持有写凭证的助手通过 `submit` 提交脱敏小结，写入本机队列并同步至该工具专属分支 `agent/<tool>`。同项目助手可立即查到待审摘要，跨设备接续需等双方同步。[提案队列与状态机](whyweft/store.py)
- **新会话按预算检索与全景概览**　`open` 返回不超过 `6 KiB` 的开场简报（含路由指引、`scope_source`、当前项目与共享全局摘要、优先提取 `## 结论` 段的 `project_index` / `subjects` 及最多 24 条 `global_index`）。进一步查找用 `search`（支持主题、`symbol` 精确符号、`category` 分类、`global_only`、`index_only` 4 KiB 分页清单与 `include_demoted` 历史降权追溯），再用 `read` 指定 ID 与版本分页读取正文（每页最多 `2,048` 字节，用 `next` 续读，可选 `evidence=true` 查看显式依赖闭包）。默认仅检索 `active` 有效记录，先排除依赖失效、过期、降权、已被取代与已撤回记录，再限制候选数。开启白名单显式切项目开关（`grant-policy --project-select on`，默认关闭）后，授权宿主可显式传 `project` 切换已授权项目，写操作双重锁定 `expected_scope == project`。[读取投影](whyweft/api.py) · [检索与排序](whyweft/search.py)
- **本人签名采纳与冲突诊断**　在受保护的本人终端用 `ww review --show` 查看待审正文、目标版本与来源，确认后用 `ww approve` / `ww reject` 签署决议（或附 `--file` 修订字段）。针对旧版本的更新、并行竞争、命中历史驳回或依赖失效的提案会被隔离（`held`）；运行 `ww review --explain` 可直接列出目标版本偏差、派生链根因、失效依赖与可批准性建议。[审核与恢复示例](GETTING-STARTED.md#3日常审核) · [端到端测试](tests/test_end_to_end.py)
- **可逆回滚与离线回执**　`ww withdraw` 撤回有效视图，`ww restore <id> <commit>` 以更高版本恢复旧提交，均不重写 Git 历史；整批导入可用 `ww undo` 预览并撤回。若接入手机或外部审批通道，可通过 [回执模块](whyweft/receipts.py) 或默认纯只读的 `ww review-bridge`（显式 `--apply approve|reject` 才用本人密钥签署）防止重复批准，并用 `status` 逐条核对生效状态及同步滞后（区分 `sync_pending` 与超过 24 小时的 `stale_sync`）。[逐条核对审核结果](AGENT-GUIDE.md#逐条核对审核结果) · [回执测试](tests/test_receipts.py)

## 从自己的项目开始

1. **建库并隔离存储**　按 [建库与审核](GETTING-STARTED.md) 在源码库和云同步目录之外初始化数据目录（`ww init --device mac`），将本人签名私钥保存在库外。指南中的 `ww` 是当前终端定义的封装函数。
2. **启动本机代理并独立授权**　按 [接入助手](AGENT-GUIDE.md) 在私有 `0700` 目录启动 Unix 套接字代理（`ww serve --socket ...`），为每款工具签发独立限时凭证（`ww grant`，默认 24 小时，可选 1–720 小时）。跨项目接入时用 `ww project add` 登记目录，并按需开启 `--global`。
3. **接入宿主并逐级验收**　当前支持六款宿主（Codex、Claude Code、Gemini CLI、Antigravity、DeepSeek Harness、WorkBuddy）的命令行或 MCP stdio 接入。批量更新指令或 JSON MCP 配置前，先运行 `ww upgrade-hosts --dry-run` 只读预检路径漂移（默认保留已有同名条目，确认后可用 `--refresh-mcp` 备份刷新；Codex 的 `config.toml` 仅只读体检不改写）。验收时需逐级核对：**配置已写入** → **客户端已识别**（如 `codex mcp get whyweft --json`、`claude mcp get whyweft`）→ **工具可调用**（`client check` / `open`）→ **新会话首轮自动开场生效**。
4. **按需启用导入、同步与备份**　历史摘要用 [首次合并](IMPORT.md) 筛选暂存；多设备协作再开 [私有 Git 同步](SYNC.md)；定期对账、`launchd` 调度与加密备份见 [维护与体检](MAINTENANCE.md)。停用时先执行 `ww revoke-grant` 撤销凭证、移除宿主配置并停止代理与定时任务，个人库、签名密钥与备份原样保留。[连接诊断与停用](AGENT-GUIDE.md#codex-连接诊断与停用)

## 技术设计与关键取舍

```text
AI 宿主 (MCP stdio / client CLI)
  -> bridge.py  私有 Unix 套接字，16 线程并发、逐次验权
  -> api.py     受限投影与字节预算裁剪 (open / search / read / submit)
  -> search.py  可重建 SQLite FTS5 trigram + 中文二元索引
  -> store.py   卡片状态机、队列增量与 main 推进增量同步
  -> vcs.py     本人签名 main 主线 + agent/<tool> 仅追加分支
```

- **Markdown + Git 签名主线为唯一真相，SQLite 仅作可重建索引**　正式记录全部以带前置元数据的可读 Markdown 存在 `Brain/` 中（V2 零空目录作用域布局：`global/<五组>/`、`projects/<scope>/<五组>/` 与 `<scope>/_archive/`，兼容旧布局并支持 `ww compact-layout` 与 `ww normalize-cards` 离线整理），主线提交与设备授权经 OpenSSH Ed25519 验签（[vcs.py](whyweft/vcs.py)）；`Workspace/search.sqlite`（Schema v3，含独立 `category` / `status` 列、FTS5 trigram 与中文二元索引，[search.py](whyweft/search.py)）只负责查询加速。代价是读写校验需经 Git 子进程；换来无厂商锁定的透明存储、四态生命周期（`active`/`demoted`/`superseded`/`revoked`）可审计历史，以及索引损坏或旧版升级时的自动原子重建自愈。
- **并发解耦 + 两级增量同步，遇边界无条件回退全量**　本地代理以 16 线程有界并发服务请求，冷重建在全局锁外单飞执行后短锁原子切换，避免重建阻塞 `submit` 与其他读请求，并对不可变 `main` OID 缓存信任校验结果（[bridge.py](whyweft/bridge.py)）。仅本地队列变动走队列增量，单卡推进 `main` 走 `git diff-tree` + `cat-file --batch` 增量同步（[store.py](whyweft/store.py)）；遇到非卡片元文件、身份卡、检索别名变更、超阈值（>64 变更）或 SQLite 异常时立即无条件回退全量重建，确保与全量索引逐字段等价。[并发测试](tests/test_bridge.py) · [增量同步测试](tests/test_search.py)
- **显式安全边界，不假装操作系统沙箱**　核心目录创建与校验使用 `O_NOFOLLOW | O_DIRECTORY` + 属主检查 + `fchmod(0700)`，拒绝符号链接（[layout.py](whyweft/layout.py)）；但本机套接字隔离依赖宿主沙箱。若客户端运行在同一系统账号且具备任意读盘或命令执行权限，可绕过接口直接读盘，此时应使用隔离账号、加密卷或 [文件交接](AGENT-GUIDE.md#文件或粘贴交接)。

## 数据与运行边界

| 目录 | 存放内容 | 同步与权限边界 |
|---|---|---|
| `Brain/` | 正式 Markdown 卡片、审核记录与 Git 历史 | 唯一进入 Git 同步的目录；`main` 由本人签署，`agent/<tool>` 仅追加待审事件 |
| `Workspace/` | 本地授权、待投递队列、可重建 SQLite 索引与使用统计 | 仅存本机，不随 Git 同步；敏感目录以 `0700` 加固 |
| `Private/` | 本人私密原件 | 不进 Git、不进共享索引、`ww doctor` 亦不读取；默认未加密 |
| `Backups/` | 显式生成的 OpenSSL CMS AES-256-GCM 加密备份 | 仅含共享 Git 历史，不含 `Private/`、密钥、授权与本地索引 |

- **网络与云端边界**：本地模式零外网请求；仅配置私有远端执行 `ww sync` 时通信（GitHub HTTPS 会经 `gh` 核验私有状态与仓库 ID）。接入云端助手前，需确认允许其接收返回的记忆片段；私有远端的读者均可读取已同步的待审提案。
- **远端 24 小时读取窗口**：绑定远端后，若超过 24 小时未成功同步，助手读取接口会主动暂停以防沿用过期授权，运行 `ww sync` 即可恢复。
- **撤回与删除语义**：`ww withdraw` 与 `ww hide-profile` 仅隐藏当前有效视图，**不会擦除 Git 历史、远端副本或已外发内容**；若凭据误入提交，应先轮换凭据而非依赖回滚。
- **签名权边界**：普通工具凭证不能批准提案，也不接触 `WHYWEFT_OWNER_KEY`。手机推送、远程传输与本人签名触发需由部署方另行接入。

## 诊断、验证与排错

### 只读体检与离线备份验真

- **`ww doctor`**（支持 `--agents`、`--snapshot`、`--socket <path>` 与 `--json`）：严格只读、不改盘、不触碰 `Private/`，一次核查工具链、核心目录权限与符号链接、Git `fsck` 与残留 `.git/*.lock`、24 小时同步窗口余量、只读 `?mode=ro` SQLite 完整性、零泄露授权/项目/跨端活动统计、代理套接字活性及宿主配置漂移摘要。[体检实现](whyweft/doctor.py) · [只读全链路体检](MAINTENANCE.md#只读全链路体检)
- **`ww verify-backup <bundle.cms> --key <privkey>`**：在独立 `0700` 临时目录内离线解密 CMS 备份并执行 `git bundle verify` 与 `unbundle`+`fsckObjects`，退出时彻底清理明文。[加密备份与隔离恢复](MAINTENANCE.md#加密备份与隔离恢复)
- **`ww audit-purge` / `ww alert`**：`ww audit-purge` 严格只读定位目标记录在 `Brain/`、`Workspace/` 与 Git 历史中的出现面；`ww alert`（及 `tick`/`schedule --notify`）以只读纯整数计数与 4 小时冷却提供本机提醒，零正文与路径泄露。[维护与体检](MAINTENANCE.md)

### 回归测试

在仓库根目录运行全隔离测试（全部采用合成数据、临时目录与一次性密钥，不触碰本机真实库或宿主配置）：

```sh
PYTHONPATH="$PWD" PYTHONNOUSERSITE=1 python3 -B -m unittest -v
```

确认结尾输出 `OK` 且检查是否有跳过项（`v2.0.0` 发布基线为 22 个测试模块共 289 项全通过、0 跳过；若运行环境禁止本机 Unix 套接字，代理与跨目录用例可能跳过）。详细测试范围、合成性能对比与十万条检索基准见 [验收记录](VERIFICATION.md)。

**当前未覆盖与限制**：尚未完成真实手机端与私有通知/传输/解锁签名服务的端到端联调；尚未完成全部 6 款宿主实机新会话自动开场、真实多设备并发竞争与十万级真实签名卡片全链路端到端实测。

### 常见排错

- **搜不到已知决定**　先核对 `project_scope`、复核到期日与 `depends_on` 依赖版本；`global_index_truncated` 为真时改用关键词 `search`；已知 ID 和版本可直接 `read`。
- **提案被隔离或冲突**　运行 `ww review --show --explain` 查看阻塞的目标版本、并行冲突、历史驳回或失效依赖，再决定修订重提或驳回。
- **签名前提示同步或读取暂停**　远端模式审核前后各运行一次 `ww sync`；超过 24 小时未同步时先恢复同步。若直接修改了 `Brain/` 内受管 Markdown，先将草稿另存库外、恢复受管文件后再用 `ww edit` 提交。
- **源码移动或升级后宿主失联**　先运行 `ww upgrade-hosts --dry-run` 查看路径漂移，按需用 `--refresh-mcp` 刷新 JSON 宿主或手动核对 Codex/DeepSeek 配置，再重启 `ww serve` 并重连客户端。

反馈问题请附带版本（`python3 -B -m whyweft --version`）、复现命令与脱敏合成输入，勿包含真实记忆或凭证。安全漏洞披露见 [安全策略](SECURITY.md)，贡献规范与本地门禁见 [参与贡献](CONTRIBUTING.md)。本项目采用 [Apache-2.0 许可证](LICENSE) 开源。
