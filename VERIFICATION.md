# Whyweft 验收记录

## handoff 开发验收 · 2026-12-27

本轮以 `9509289f21f14e4e4f28442d6038d12701848c81` 为起点。源码仍报告 `whyweft 2.0.0`，开发协议 1.6.0，Schema v3。发布版数据单列在下一节。当前任务和接续顺序见 [HANDOFF.md](HANDOFF.md)。

| 本机检查 | 本次结果 |
|---|---|
| 标准库导入与公开文件白名单 | 51 个 Python 文件，68 个公开候选文件，静态检查通过 |
| 合成演示 | ① 至 ⑥ 全部执行，进程正常退出 |
| 隔离单测 | 26 个模块共 317 项通过，0 失败，0 跳过。按模块使用独立的临时 HOME 和 TMPDIR，逐份执行零跳过检查，核对测试模块列表无遗漏 |
| 重点回归 | 开场预算、独立个人域授权、提案与撤权、生命周期、目录副本退出、身份恢复、日结与审计均在本次测试集中 |
| 仓外检查 | 12 项面板模拟测试通过。虚拟认证器完成本地网页配对、勾选和签名。真机 Touch ID、远程 Face ID 与正式签署联动仍待验收 |

此前一轮 313 项测试中有 15 项失败，跨目录子进程报告找不到 `whyweft`。本轮按 CI 设置仓库根的绝对 `PYTHONPATH`，在完整测试集逐模块重跑，没有跳过或移除用例。复现单进程门禁可使用下节命令。运行日志及个人环境信息留在仓外。云端 CI 请按推送后对应的提交查询，不沿用旧提交的绿灯。

## v2.0.0 · 2026-12-26

在 macOS 27.3.1 arm64、Python 3.14.3、SQLite 3.53.0、Git 2.54.0、OpenSSH 10.6p1 和 OpenSSL 4.1.1 上完成全量隔离验收（零外部 Python 第三方依赖），并配有纯标准库 GitHub Actions 三矩阵合成 CI（Ubuntu Python 3.11 / Ubuntu Python 3.13 / macOS Python 3.13）。所有自动化测试均使用合成内容、临时 Git 仓库、隔离 `HOME` 与一次性密钥。在源码根目录运行以下 5 道本地门禁：

```sh
PYTHONPATH="$PWD" PYTHONNOUSERSITE=1 python3 -B scripts/ci_check.py --static
ver=$(PYTHONPATH="$PWD" PYTHONNOUSERSITE=1 python3 -B -m whyweft --version) && echo "$ver" \
  && PYTHONPATH="$PWD" PYTHONNOUSERSITE=1 python3 -B scripts/ci_check.py --check-version "$ver"
PYTHONPATH="$PWD" PYTHONNOUSERSITE=1 python3 -B demo.py
PYTHONPATH="$PWD" PYTHONNOUSERSITE=1 python3 -B -m unittest -v 2>&1 | tee /tmp/whyweft-unittest.log
PYTHONPATH="$PWD" PYTHONNOUSERSITE=1 python3 -B scripts/ci_check.py --check-unittest-log /tmp/whyweft-unittest.log
```

5 道本地门禁全部绿灯：静态白名单与纯标准库护栏通过（45 个 `.py` 纯标准库文件、61 个受跟踪白名单文件，零私密与本机绝对路径泄露）；版本输出严格为 `whyweft 2.0.0`；`demo.py` 6/6 步通过并自动清理临时库；全量单元测试 **22 个模块共 289 项全部通过（`OK`），0 跳过**（较 `v1.6.0` 的 135 项新增 154 项）。

### 自动化测试（22 个模块，289 项，0 跳过）

- [V2 目录布局与 1:1 阅读镜像](tests/test_layout.py)（10 项）：验证零预建空目录、`0700`/`O_NOFOLLOW` 懒创建、`global/`/`projects/<scope>/`/`_archive/` 路径规范、三代路径兼容、`01_身份` 隔离、增强 `ww compact-layout` 预览/单提交迁移与 `ww library` 1:1 阅读镜像。
- [卡片规范化与批量整理](tests/test_normalize.py)（19 项）：验证 `domain/topic`、`对象：结论`、`3+1` 骨架软校验、`【scope·group】` 展示前缀剥离与先验敏感拦截、`## 结论` 智能摘要提取、`create/edit --template` 及 `ww normalize-cards` 的 `--export-plan`/`--plan`/`--apply` 与 `--cascade-deps` 级联去重。
- [四态生命周期、Schema v3 与只读泄露审计](tests/test_lifecycle.py)（22 项）：验证 `active`/`demoted`/`superseded`/`revoked` 四态转换、Schema v3 独立 `status` 列与无损自动升级、`search(include_demoted=true)`、`ww demote`/`supersede`/`withdraw --reason`/`restore` 省略 `<commit>` 及严格只读零写盘 `ww audit-purge`。
- [V2 检索全景、白名单切项目与本机提醒](tests/test_v2_retrieval_and_alert.py)（21 项）：验证 `open({})` 内 `project_index`/`subjects`/`scope_source`（严格 `<= 6144 B`）、`search(index_only=true, offset=...)` 4 KiB 分页、白名单显式切项目开关与零泄露拒绝及 `submit` 双重锁定、`ww alert` 纯计数/`?mode=ro`/4h 冷却安全校验/参数化 `osascript` 与协议 `1.5.0`。
- [活动统计与逾期保留](tests/test_activity.py)（11 项）：验证 `task`/`expect_stage` 漏提统计、跨端读取回执与 `OVERDUE_RESERVE = 64` 逾期保留配额。
- [证据闭包与离线核验](tests/test_evidence.py)（10 项）、[检索回执](tests/test_retrieval.py)（8 项）、[检索预算](tests/test_retrieval_budget.py)（4 项）、[离线检查包](tests/test_bundle.py)（9 项）、[摘要黄金向量](tests/test_conformance.py)（5 项）、[体检快照](tests/test_snapshot.py)（4 项）、[同步预演](tests/test_sync_plan.py)（6 项）：验证 Knolo 五批轻量化能力及零未核实混入契约。
- [检索与增量同步](tests/test_search.py)（24 项）、[端到端工作流](tests/test_end_to_end.py)（21 项）、[宿主升级与漂移](tests/test_hosts.py)（21 项）、[Git 传输与权限边界](tests/test_vcs.py)（19 项）、[维护与离线备份验真](tests/test_maintenance.py)（18 项）、[本机代理与并发](tests/test_bridge.py)（16 项）、[审核桥与回执](tests/test_receipts.py)（13 项）、[只读体检与跨端诊断](tests/test_doctor.py)（10 项）、[跨项目授权与范围校验](tests/test_v13.py)（10 项）、[首次导入](tests/test_weave.py)（8 项）：全部通过且无退化。

### v2.0.0 覆盖边界

- 本机已通过真实宿主观测确认 `codex` → `antigravity` / `deepseek-harness` 跨端完整读取回执、Antigravity 独立端主仓自动开场与工作区专属 MCP、以及 DeepSeek 项目只读 CLI 与 Desktop 原生 MCP；但 Antigravity 独立端非项目目录复验与自然任务可写 `submit`、Codex 协议 `1.5.0` 参数与增量 `submit`、DeepSeek 专用 Web 运行档与白名单显式切项目真机闭环仍待后续实测补齐。
- 尚未验证授权 24 小时临期自然窗口、真实手机端 OpenPGP 签署与私有通知/传输/审核服务联调、真实加密备份的离线隔离验真，以及大规模多端并发竞争与十万级真实签名卡片全链路端到端延迟。
- `Private` 目录按设计不自动加密、不进入 Git 与共享索引；项目采用 [Apache-2.0 许可证](LICENSE) 开源。

---

## v1.6.0 · 2026-12-20

在 macOS 27.3 arm64、Python 3.14.3、SQLite 3.53.0、Git 2.54.0、OpenSSH 10.6p1 和 OpenSSL 4.1.1 上验证（零外部 Python 第三方依赖）。所有测试均使用合成内容、临时 Git 仓库、隔离 `HOME` 与一次性密钥。在源码根目录运行以下命令：

```sh
PYTHONPATH="$PWD" PYTHONNOUSERSITE=1 python3 -B -m whyweft --version
PYTHONPATH="$PWD" PYTHONNOUSERSITE=1 python3 -B demo.py
PYTHONPATH="$PWD" PYTHONNOUSERSITE=1 python3 -B -m unittest -v
```

版本输出 `whyweft 1.6.0`。`demo.py` 六步演示全部通过并自动清理临时库。全量单元测试 **135 项全部通过（`Ran 135 tests in 147.947s`, `OK`），0 跳过**（较 `v1.5.0` 的 83 项新增 52 项）。

### 自动化测试（135 项，0 跳过）

- [本机代理与并发](tests/test_bridge.py)（15 项）：验证 16 线程有界并发、锁外单飞冷重建不阻塞 `submit`、重建期撤销重验、Slowloris 整包超时与线程池恢复、`SIGTERM`/非主线程优雅排空与归属套接字清理、`accept()` 瞬时容错、MCP `null` 参数与超长帧排空恢复，以及热读去重与队列增量快路径。
- [只读体检](tests/test_doctor.py)（8 项）：在隔离目录与只读权限（`0400`/`0500`）下验证 `ww doctor` 严格只读（SQLite `?mode=ro`）、零路径/零密钥/零内容泄露、从不读取 `Private/`、残留 Git 锁/目录权限/符号链接/24 小时同步窗口/索引损坏/套接字探活与宿主漂移只读摘要。
- [检索与两级增量同步](tests/test_search.py)（23 项）：验证 Schema v2 分类列与复合索引、旧 v1 索引自动原子升级并保留 `.usage`、SQLite 页内损坏与元数据截断自愈、队列增量同步与主线推进 `git diff-tree` 增量同步（覆盖 `create`/`edit`/`approve`/`reject`/`withdraw`/`restore`、依赖链与派生提案传播）的逐字段等价性及保守回退。
- [端到端工作流](tests/test_end_to_end.py)（17 项）：新增 `ww review --explain` 冲突/隔离/历史驳回/派生链与依赖失效（含自依赖）诊断验收。
- [宿主升级与漂移](tests/test_hosts.py)（18 项）：验证 `ww upgrade-hosts --dry-run` 只读预检、路径漂移诊断、`--refresh-mcp` 备份后刷新、`gemini` CLI 独立隔离配置及 `codex`（`config.toml`）只读 TOML 诊断。
- [维护与离线备份验真](tests/test_maintenance.py)（11 项）：新增 `ww verify-backup` 离线 CMS 解密与 `git bundle verify` 验真（合法/篡改/错密钥/坏 bundle 均无明文残留）、备份失败 stderr 诊断与冷索引日结单快照计数。
- [审核桥与回执](tests/test_receipts.py)（12 项）：新增 `stale_sync` 24 小时同步过期回执、默认安全禁用的显式 `reject` 回调与 `ww review-bridge` CLI、5 类坏入箱文件逐条隔离及回调异常下的已签前缀精确回执落盘。
- [Git 传输与权限边界](tests/test_vcs.py)（14 项）：新增不可变 `main` OID 信任缓存、单次合并校验、`checked.json` 损坏自愈与符号链接拒绝、写回滚异常保护、`changed_paths`/`read_blobs_at` 边界，以及宽 `umask 0o022` 下无符号链接追踪的 `0700` 目录硬加固与属主校验。
- [跨项目授权](tests/test_v13.py)（5 项）、[检索预算](tests/test_retrieval_budget.py)（4 项）、[首次导入](tests/test_weave.py)（8 项）：全量回归无退化。

### 合成隔离库性能对比（E1–E5，种子 `20261213`）

> 以下对比数据均来自纯合成卡片与隔离临时目录，仅用于衡量同机同环境下代码改造前后收益，不代表含真实网络/远端同步延迟的端到端表现。

| 维度 | 合成场景 | 改造前 | 改造后 | 变化 |
|---|---|---:|---:|---:|
| 索引构建（E1） | `store.records`（2,000 卡） | 0.428 s | 0.276 s | -35.5% |
| 索引构建（E1） | `store.database` 冷建（2,000 卡） | 0.820 s | 0.600 s | -26.8% |
| 索引构建（E1） | `search.rebuild`（10,000 / 20,000 卡） | 2.844 / 5.999 s | 2.450 / 4.994 s | -13.9% / -16.8% |
| 并发解耦（O4） | 5,000 卡 8 路 5s 读超时率 / 慢客户端阻塞 | 50% / 5.06 s | 0% / 0.12 s | 超时清零 / -97.6% |
| 热读去重（E2） | 2,000 卡热读 `open` / `search` P50（Git 子进程） | 113.11 / 113.57 ms（8 次） | 38.33 / 38.84 ms（2 次） | ~3.0x（-75% 子进程） |
| 队列增量（E2） | 2,000 卡 `submit` 后首次 `search` P50 | 731.73 ms | 42.37 ms | 17.3x（-94.2%） |
| 队列增量（E2） | 10,000 卡 `submit` 后首次 `search` P50 | 1767.96 ms | 67.24 ms | 26.3x（-96.2%） |
| 主线增量（E5） | 2,000 卡 `edit` / `approve` 后首次 `search` P50 | 328.20 / 339.81 ms | 103.90 / 134.30 ms | 3.2x / 2.5x |
| 主线增量（E5） | 10,000 卡 `edit` / `approve` 后首次 `search` P50 | 1324.63 / 1323.26 ms | 142.10 / 173.83 ms | 9.3x / 7.6x |

### v1.6.0 覆盖边界

- 尚未验证真实手机端与私有传输/通知/解锁签名服务的端到端联调（`receipts.py` 与 `review-bridge` 已完成离线全隔离单测）。
- 尚未验证全部 6 款宿主实机新会话自动开场、真实多设备并发竞争与长期休眠跨多日日结，以及十万级真实签名卡片全链路端到端延迟。
- `Private` 目录按设计不自动加密且不进入 Git/共享索引；仓库尚未指定开源许可证。

---

## v1.5.0 · 2026-12-14

在 macOS arm64、Python 3.14.3、SQLite 3.53.0 和 Git 2.54.0 上验证。使用合成内容、临时 Git 仓库和一次性密钥。在源码根目录运行以下命令。

```sh
python3 -m whyweft --version
python3 -B demo.py
PYTHONPATH="$PWD" \
  python3 -B -m unittest -v
```

版本应为 `whyweft 1.5.0`。演示共六步，两个工具提交的相同证据合并为一条，另一项目看不到提案，签署生成 v2，恢复生成 v3，最后生成日结。演示结束时清理临时库。

### 自动化测试

核心优化提交通过 77 项。加入 6 项审核回执测试后，发布副本通过 83 项，无跳过。若环境禁止本机套接字，代理和跨目录用例可能跳过，检查结尾的 `skipped`。

- [检索](tests/test_search.py)把 100 条依赖失效的记录排在一条有效记录之前，最近记录、中文关键词和精确代码符号均找到有效项。这个用例只验证特定漏检，不衡量自然语言检索准确率。
- [审核队列与分页](tests/test_end_to_end.py)核对修订目标和基准版本，检查简报上限和长正文逐页读取。[宿主升级](tests/test_hosts.py)在临时目录验证缺失配置、备份及重复执行。
- [本机代理](tests/test_bridge.py)核对命令行与 MCP 服务报告的软件版本一致，另验协议指引和工具权限。[跨项目授权](tests/test_v13.py)核对目录切换和全局查询。

### 手机审核回执

单独复现这组场景可运行 `python3 -B -m unittest -v tests.test_receipts`。[六项测试](tests/test_receipts.py)逐项读取输出文件，检查正式版本和签名调用次数。

| 场景 | 实测结果 |
|---|---|
| 签署完成后超时，重复请求或回执丢失 | 签署一次，重查确认原版本生效 |
| 请求只有状态查询、隐藏草稿或格式错误 | 未调用签名程序 |
| 同批有驳回、隔离或未知 ID | 不启动该批签署，待审项保留 |
| 两条修订指向同一版 | 第一条生效，另一条隔离。后续编辑可识别版本替换 |
| 签署后尚未同步 | 先返回 `sync_pending`，同步后只查状态即可确认 |
| 签署未完成、记录撤回、到期或依赖失效 | 均未报告生效 |

另用临时 Git 仓库模拟手机和 Mac 传递 5 个请求，其中一条提案已在电脑上批准。审核桥只为另一条提案调用了一次合成签署。此实验使用独立的传输和签名脚本，未验证真实手机通知、外部服务或私人签名流程。

## 检索基准

在本版核心检索代码上运行 `python3 -B benchmark.py --size 100000 --queries 500 --restarts 30`。种子为 20261213，十万条合成记录建索引耗时 35.93 秒，占用 649.85 MiB。[原始结果](benchmark-run.jsonl)

| 场景 | P50 毫秒 | P95 毫秒 | P99 毫秒 |
|---|---:|---:|---:|
| 单路查询，500 次 | 7.20 | 13.76 | 14.56 |
| 四路并发查询，共 500 次 | 27.64 | 55.60 | 59.54 |
| 写入后读取 | 8.14 | 10.90 | 19.26 |
| 重启后首次查询，30 次 | 53.50 | 57.12 | 85.63 |

P95 表示本次样本中 95% 的操作在该时长内完成。结果仅衡量检索组件，未计入完整签名验证、Git、进程间通信和宿主处理。失效候选密集时会检查更多记录。单次测量不能证明稳定提速。

## 覆盖边界

尚未验证五款宿主的所有新会话能自动开场，也未验证大规模多端竞争、长期休眠恢复及所有历史导出格式。旧版 72 项和 48 项测试、启动器与备份记录见[历史验收](https://github.com/Gankidea/whyweft/blob/6b53de19d91154dd994becda23d34c475ab3d972/VERIFICATION.md)。

## 真实启用前

- [首次合并](IMPORT.md) 只接收筛选后的摘要。敏感内容检测可能漏报，发布前需本人查看。保留原始来源，以便复核。
- [工具接入](AGENT-GUIDE.md) 依赖终端、MCP 或文件交接能力。自动开场及结束触发取决于各宿主，未修改宿主全局配置。
- Private 不进入程序管理的 Git 与共享索引，磁盘内容未自动加密。同一账号的任意文件访问权限可能绕过接口，应使用隔离账号或受保护的加密卷。撤回不清除 Git 历史。
- [远端](SYNC.md) 和 [日结调度](MAINTENANCE.md) 需另行启用。日结提供复核建议，正式变更保留本人签署步骤。
