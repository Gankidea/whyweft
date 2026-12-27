# Whyweft

**让不同的 AI 助手接着同一份工程决策工作。** Whyweft 把结论、依据和适用条件存成本机 Markdown。助手通过 MCP 按项目检索，也能提出修订。只有你审核并签署后，修订才会进入 Git 主线。

[运行演示](#运行演示) · [建库与审核](GETTING-STARTED.md) · [接入助手](AGENT-GUIDE.md) · [维护手册](MAINTENANCE.md) · [v2.0.0 发布说明](https://github.com/Gankidea/whyweft/releases/tag/v2.0.0)

## 运行演示

一个订单现在可以分两次付款。旧规则按订单号去重，第二笔款就会被当成重复回调。Codex 报告了失败用例，换 WorkBuddy 接手时，它能同时看到旧决定和新证据。

在 macOS 或 Linux 上准备 Python 3.11+（SQLite 支持 FTS5 trigram）、支持 SSH 签名和 SHA-1 仓库的 Git，以及支持 `ssh-keygen -Y` 的 OpenSSH。无需安装第三方 Python 包。

```sh
git clone --branch v2.0.0 --depth 1 https://github.com/Gankidea/whyweft.git
cd whyweft
python3 -B -m whyweft --version
python3 -B demo.py
```

版本应为 `whyweft 2.0.0`，记忆协议为 `1.5.0`。[发布版演示](https://github.com/Gankidea/whyweft/blob/v2.0.0/demo.py) 的部分输出如下。

```text
② WorkBuddy 在同一项目接续
  已审核    按订单号去重，前提是每单只付款一次。
  未核实    分批付款用例 T24 失败。改按支付事件 ID 去重。
③ 另一项目看不到这条提案。
```

演示先将两份同源摘要合成一条记录，再模拟本人签署修订，生成第 2 版。随后用 `restore` 把旧规则恢复为第 3 版，第 2 版及其依据仍能从 Git 历史追溯。看到第 ⑥ 步生成日结报告即完成。

整个流程用临时库和一次性密钥模拟三款助手，不连接模型或远端，退出自动清理。macOS 也可双击 [Whyweft.command](Whyweft.command) 选择 `1`。

## 一条记忆如何生效

以演示里的 `payment/dedup` 为例，一次修订有三个可以分别核对的阶段。

1. **查证原决定。** 调用 `open({})`，核对 `project_scope` 与 `scope_source`。用 `search({"text":"回调"})` 找到卡片，再把返回的 `id` 和整数 `revision` 交给 `read`。查看「每单只付款一次」这个前提，才能判断旧规则为什么失效。
2. **提交新证据。** 有写权限的助手通过 `submit` 沿用原主题，把原卡 ID 和版本填入 `target`、`base`，用 `expected_scope` 锁定目标项目，并附上用例 T24。`queued=true` 表示本机已入队。同项目助手能读到待审摘要，跨设备需双方同步。
3. **本人核对并签署。** 在本人终端运行 `ww review --show --explain`，检查来源、目标和版本。把提案 ID 赋给 `EVENT_ID`，用 `ww approve "$EVENT_ID"` 采纳，或用 `ww reject "$EVENT_ID"` 驳回。采纳后重新检索，按新版本号读取正文，核对去重依据是否已改为支付事件 ID。

如果绑定了私有远端，审核前先运行 `ww sync`，签署后再同步一次。遇到 `Sync the original event before signing` 时，先同步原始提案，再核对目标版本。若本地已经签署但上传失败，先用 `ww status` 确认主线版本，恢复连接后重试同步即可。其他设备需同步后才能看到新版本。

这里的 `ww` 是[建库指南](GETTING-STARTED.md)中指向指定记忆库的终端函数。查看[提案处理实现](whyweft/store.py)、[端到端测试](tests/test_end_to_end.py)或[外部审核回执](AGENT-GUIDE.md#逐条核对审核结果)。

### 检索结果不完整时

开场简报上限为 6 KiB，包含项目与共享目录、已审核摘要及单列的待审线索。目录截断时，用 `search({"index_only":true,"offset":0})` 开始分页，把返回的 `next_offset` 传给下一次查询的 `offset`。目录最多检索 500 条，超出时按主题或分类缩小范围。正文每页最多 2,048 字节，把 `read` 返回的 `next` 原样传给下一页的 `offset`，直到它为 `null`。

- 只查共享结论用 `global_only: true`。显式切换项目默认关闭，开启后仍受凭证白名单限制。
- 要核对依赖，用 `read` 的 `evidence: true` 查看明确记录的版本关系。系统不会从相似措辞推断两条结论互相冲突。
- 追溯降级或已被替代的记录用 `include_demoted: true`。撤回的记录不会出现在助手检索结果里。

[完整调用示例](AGENT-GUIDE.md#统一检索和命名) · [读取接口](whyweft/api.py) · [检索与排序](whyweft/search.py) · [依赖测试](tests/test_evidence.py)

## 从自己的项目开始

1. **建库。** 在源码库和自动同步目录之外选一个空目录，把签名私钥放在库外。按[建库与审核](GETTING-STARTED.md)初始化，运行 `ww status` 核对目标库。已有的历史摘要可按[首次导入指南](IMPORT.md)筛选、去重和审核。
2. **接入一个助手。** 按[运行代理](AGENT-GUIDE.md#运行代理)启动本机 Unix 套接字服务。每款工具单独使用限时凭证，默认只读、有效 24 小时。先核对客户端识别的服务，再执行 `client check`，最后在宿主新会话观察是否自动调用 `open`。
3. **验证接力。** 在同一项目用第二款助手查找一条已审核决定，再对照[接力示例](AGENT-GUIDE.md#验证工具接力)核对待审状态。六款宿主的接入方式和自动调用能力各异，详见[宿主指南](AGENT-GUIDE.md#六款宿主的起点)。
4. **按需开启同步。** 单机可离线使用。多设备先阅读[私有 Git 同步](SYNC.md)，定时任务与备份见[维护手册](MAINTENANCE.md)。停用时撤销各工具授权，移除宿主配置，停止代理和计划任务。[连接诊断与停用](AGENT-GUIDE.md#codex-连接诊断与停用)

## 技术设计与关键取舍

**用 Git 保留决定，用 SQLite 加速查找。** [签名主线](whyweft/vcs.py)保存可直接阅读的 Markdown 和审核历史。助手提案先进入本机队列，再追加到工具分支（初始为 `agent/<tool>`，轮换后带代次编号）。SQLite Schema v3 使用 FTS5 trigram 和中文二元索引。检索前需要核验签名和版本，索引损坏时可用 `ww reindex` 从原件重建。

**让日常改动只更新受影响的记录。** [本机代理](whyweft/bridge.py)逐次验权。队列变动单独更新，主线推进时根据 Git 差异更新卡片。遇到身份、别名或超出增量范围的变更时，回退到完整重建。[并发测试](tests/test_bridge.py) · [增量同步测试](tests/test_search.py)

**保留修改过程。** `demote` 将旧结论移出默认检索，`supersede` 指向替代版本，`withdraw` 撤回记录，`restore` 用新版本恢复旧内容。旧库可先预览 `compact-layout` 和 `normalize-cards` 的变更，再由本人签名迁移。[整理旧目录](MAINTENANCE.md#整理旧目录) · [生命周期测试](tests/test_lifecycle.py)

## 数据与运行边界

- `Brain/` 保存签名原件。全局规则与项目卡分目录存放，只有这棵目录参与 Git 同步。私有远端的读者也能读取已同步的待审提案。使用 GitHub HTTPS 时另需 `gh` 验证远端。
- `Workspace/` 留在本机，包含授权、队列、索引与使用统计。`Private/` 不进入共享检索和 Git，默认未加密。拥有同一系统账号完整磁盘权限的程序仍能直接读文件。敏感数据应使用隔离账号或加密卷。
- 接入云端助手前，请确认允许模型接收返回的内容。撤回、隐藏画像或吊销凭证都无法擦除 Git 历史、远端副本和已外发内容。凭据误入记录时先轮换，再用 `ww audit-purge` 排查影响范围。
- `Backups/` 中的加密备份只包含所选 Git 历史，不覆盖个人目录、本机授权、索引或密钥。恢复材料需另行保管。

## 诊断、验证与排错

### 只读体检与离线备份验真

运行 [`ww doctor`](MAINTENANCE.md#只读全链路体检) 核对同步时效、索引和代理状态。自定义套接字需传 `--socket`。用 `ww doctor --agents` 查看各工具的授权和调用统计。加密备份另需支持 CMS AES-256-GCM 的 OpenSSL 3+。用 `ww verify-backup <bundle.cms> --key <解密私钥>` 在隔离环境验证，步骤见[加密备份与隔离恢复](MAINTENANCE.md#加密备份与隔离恢复)。

### 常见排错

- **检索结果为空。** 核对项目范围、授权期限、复核日和依赖版本。已绑定远端的库满 24 小时未成功同步会暂停助手读取，先运行 `ww sync`。
- **提案显示 `held`。** 用 `ww review --show --explain` 核对并行修订、历史驳回或依赖失效。读取最新版本后再决定是否重提。
- **升级后宿主失联。** 用 `ww upgrade-hosts --dry-run` 预览路径漂移，确认配置后重启代理并重连客户端。命令行自检通过仍需在宿主内复验。

### 回归测试

在仓库根目录运行以下命令。完整测试需要本机 Unix 套接字权限和 OpenSSL 3+。

```sh
python3 -B scripts/ci_check.py --static
PYTHONPATH="$PWD" PYTHONNOUSERSITE=1 python3 -B -m unittest -v
```

以 `OK` 且零跳过为通过标准。[v2.0.0 验收记录](https://github.com/Gankidea/whyweft/blob/v2.0.0/VERIFICATION.md)记录了 289 项合成测试。[CI](.github/workflows/ci.yml) 覆盖 Ubuntu 上的 Python 3.11、3.13 和 macOS 上的 Python 3.13。真机手机签署、真实备份恢复和所有宿主的自动调用需在各自环境单独验证。

> **本地开发进度，尚未发布。** 协议 1.6.0 为项目目录预留开场空间。新库要求卡片写明结论、依据和适用边界。个人记忆采用独立库与单独授权。发布版 v2.0.0 的 `ww library` 会生成阅读副本，本地开发版改为只读列出原件。

[版本记录](CHANGELOG.md) · [验收记录](VERIFICATION.md) · [安全披露](SECURITY.md) · [贡献指南](CONTRIBUTING.md) · [Apache-2.0 许可证](LICENSE)
