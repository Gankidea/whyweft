# Whyweft 项目交接文档

## 2026-12-28 · 阶段收尾

本阶段到此结束，停止日常运行及远程部署推进。下方的接续提示、任务顺序和运行状态作为开发历史保留，不再用于自动启动工作。

- **公开版本**　`main` 与 `v2.0.0` 保持不变。此次仅更新交接说明，未发布新的软件版本。
- **本地开发**　完成了单篇 Markdown 授权、差异审核、备份回滚、个人卡选段整理和审计提示的改进。个人卡与原件各自审核，互不自动写回。
- **验证范围**　本地开发工作树通过 330 项测试。仓外管理面板通过 44 项测试。远程审核原型通过 56 项隔离测试，并用同一笔合成提案分别验证了虚拟设备批准、临时身份签署与临时 Git 远端回读。这些结果不代表本次文档提交包含相应代码或已经通过生产验收。
- **部署边界**　远程接入停在只读预检。没有上线审核站，也没有用真实手机或生产签署身份完成远程签署。

本次公开收尾不包含本机记忆、私人原件、授权配置、签署材料或运行日志。保留的源码可用于独立研究和合成演示。今后如重新启用，应重新选择数据范围并建立独立授权。

---

**2026-12-27 · [固定接续分支 handoff](https://github.com/Gankidea/whyweft/tree/handoff) · 开发协议 1.6.0，尚未发版**

先读本节和[接续 Prompt](#新对话接续-prompt)。下方 12 月 26 日及更早的数字、旧路径安排和执行顺序仅作历史证据。**下一批从 Private 授权读写开始，手机不在场也能推进。** 此次只收口既有成果和计划，不启动下表中的新开发或部署。

## 当前状态与复核方法

- 本轮开始时，本地 HEAD、handoff、origin/handoff 和 GitHub 分支都在 `9509289f21f14e4e4f28442d6038d12701848c81`。暂存区为空。此值是交接前的父提交，接手时查实时尖端。
- 公开 main 和 v2.0.0 解引用后均为 `5cf5ab5e8655c37fcf9fd6ff683439202ea7cefd`，附注标签对象为 `e5d4b9895b6a43cbc396c15fb5e3abe9d300a2a0`。发布版协议 1.5.0，handoff 与已验收的本机运行协议 1.6.0。软件版本仍为 2.0.0，SQLite Schema v3。两个协议版本分别对应发布线和开发线。
- 本仓保存可公开的代码、合成测试和说明。正式记忆及其签名历史在另一私有仓。Mac 面板、手机原型、个人主页草稿和本机报告在仓外。克隆本分支不会安装这些组件。本人资料、真实训练数据、授权与日志不得提交到公开仓。

```sh
git status --ignored -s
git diff --cached --stat
git diff --stat
git rev-parse HEAD handoff origin/handoff main origin/main v2.0.0 'v2.0.0^{commit}'
git ls-remote origin refs/heads/handoff refs/heads/main refs/tags/v2.0.0 'refs/tags/v2.0.0^{}'
```

遇到差异先查来源，保留本机忽略项、个人文档和无关改动。禁止重置、强推、复用其他宿主的凭证或复制真实资料到测试夹具。

## 本人明确要求

1. **Private 可由本人授权读取和修改。** 默认关闭，授权后能逐篇整理原件、核对差异并写回。密码、私钥、证件等极密资料独立隔离。本人画像仍由本人修改。禁止直接扫描私人目录，禁止把个人内容默认送入 global、工程检索、公开仓或外部服务。
2. **原件与个人记忆分别管理。** 个人背景、偏好、目标和工作习惯可形成可检索的个人卡。工具使用独立授权，只提交提案，由本人审核签名。新旧卡采用稳定主题、统一标题和有依据的正文。低价值记录优先修订或降级，保留历史。
3. **本人可在面板和 Muse 审核。** 展示原文与拟稿差异、勾选、签署和同步结果。Mac 支持 Touch ID。手机离开 Mac 后也应能发起和批准，先做独立站子域的本地原型。手机批准、本机签署、远端同步须分别取证。
4. **持续维护与发布验收。** 自动提示过期、重复、矛盾和依据缺失。统一宿主协议，整理 GitHub 项目与个人主页。继续使用 Python 3.11+ 标准库、本地优先、按工具授权。合并、部署、修改真实库或宿主、发布、后续推送均需当次授权。

## 已完成且有证据

| 范围 | 验收结论 | 复核入口 |
|---|---|---|
| 本人签署与恢复 | 旧库和恢复库 64 张卡、64 条审批与 69 条事件证据相符。恢复后本人签署本批 29 + 4 张，核过 6 个提交的签名、逐卡内容和活跃状态。33/33 已生效，严格策略 `standard`，主线与四个提案分支对齐。待审 0，暂挂 1，缺失 0，未落盘 0。无需重复签署。 | 本机复核 `status`、签署回执和私有远端。恢复机制见 [维护手册](MAINTENANCE.md) 和 [合成测试](tests/test_recovery.py)。 |
| 目录与生命周期 | 33 活跃、19 已替代、12 已降级，7 个原件目录。重复阅读副本已移出，`library` 默认只读。64 张格式检查无告警。新版 `card-audit` 扫描 33 张活跃卡无发现。 | [目录实现](whyweft/library.py) · [维护审计](tests/test_card_audit.py) · [生命周期](tests/test_lifecycle.py) |
| 检索与宿主 | 五处托管块已备份更新为 1.6.0。维护模块已备份部署并重启 broker，doctor 9/9。Codex 实测项目范围 whyweft，15 条共享和 18 条项目索引均不截断。独立 subjects 列表仍可能被压缩，本次复核为 0 条且截断标记为真。 | `open({})`、[预算测试](tests/test_retrieval_budget.py)、[协议说明](AGENT-GUIDE.md)。目录截断时用 `search(index_only=true)` 分页。 |
| 独立个人域 | 已有独立本机库及按类别发放的读、提案或二者授权。合成库验证普通检索隔离、越界拒绝、签署、修订、降级、恢复和撤权。目标归 ideas，工作习惯归 preferences。 | [个人域说明与合成模板](PERSONAL.md) · [隔离测试](tests/test_personal_workflow.py)。这些测试不代表真实 Private 原件已改写。 |
| 本机与公开展示 | 面板 12 项模拟回归通过。Muse 状态桥曾延迟，下一轮已回读到 33/33、standard、synced。项目及主页草稿在本机浏览器以 1440、390 像素和浅深主题分别检查，记录无横向溢出或损坏图片。 | 本机保留测试日志和预览记录。README 随 handoff 提交，线上 main、主页、About、Topics 另行核对。 |

当前源码验收见 [本轮验证记录](VERIFICATION.md)。历史 289 项和旧 CI 链接只对应原发布基线。

## 已实现但待复核

- **Mac 端。** 面板已有单卡编辑、固定批次签署与同步回执。新代码通过操作锁区分运行中与意外中断。指纹助手已编译，可用性检测通过，模拟身份完成启用、解锁和关闭。需重开新版面板，实测本人指纹、取消、改用口令及双窗口最终刷新。不得为测试重签旧批次。
- **手机本地原型。** 隔离浏览器已用虚拟认证器完成通行密钥配对、勾选和批准。真实 iPhone 和异地审批链路尚未验收。用户验证标志不能单独证明用了 Face ID。
- **日常维护。** 审计与日结可生成建议，不自动删除、改写或降级。日常调度是否按预期产出建议，需在有有效样本的窗口核实。零告警只覆盖已实现的规则。
- **跨端。** 本版 Codex 与服务自检有证据。其余宿主更新了托管块，仍需分别用各自授权复验真实新会话。旧的三端取证保留在历史部分。

## 已确认缺口与执行顺序

| 顺序与交付 | 通过条件 | 外部依赖 |
|---|---|---|
| P0-1 授权读写 Private 原件 | 先用合成 Markdown 验证默认拒绝、本人选定文件、只读和可写分离、超时与撤销。写回前核对原版本和逐行差异，确认后备份、原子替换、回读、可恢复。换文件、越界、符号链接、并发改稿或取消均不写。 | 无需手机。真实原件需本人具体授权，不以历史广泛授权代替当前选择。 |
| P0-2 独立个人域和持续审核 | 接通本机个人库初始化、选稿与新提案审核入口。能先看原文与拟稿，再勾选签署。只签选中且版本未变的项目。部分失败可续接。个人卡不流入工程库、Muse 或私有同步仓。逐篇标记已改、保留和缺证。 | 桌面辅助代码尚未接入面板。真实个人库初始化、授权和逐篇写回需本人参与。 |
| P0-3 Mac 签署 | 核对新窗口使用最新组件，验证 Touch ID 取消不签、成功后状态可回读、指纹变化可退回口令。模拟中断后不长期显示 running。 | Mac、本人的指纹和解锁操作。测试使用独立身份。 |
| P0-4 手机、Muse 与 VPS | 首先离线验证请求内容、版本、来源、有效期、撤销、防重放和回执。Mac 必须对照本地待签内容独立验签，拒绝旧批次、篡改和重复请求。手机批准、本机提交、私有远端回读逐步显示。 | 可信 HTTPS 子域、本人配对、明确的远端执行授权和真机。尚未部署，手机离线时只推进合成测试。历史 OpenPGP 路线须另行核对，不能用通行密钥模拟代替。 |
| P1 维护、实测和公开展示 | 验证日结、DeepSeek 专用 Web、跨端读取回执、真实加密备份离线验真。复核主页当前版本后再更新项目卡片、About 和 Topics，线上双宽双主题验收，按新提交核对 CI。 | 各自宿主、本人备份及可信离线环境、GitHub 发布授权。合并 main、打标签及部署独立授权。 |

### 建议的本地与云端链路

普通工具经各自的 MCP 授权读取已审核卡并提交提案。本人审核后，Mac 将正式版本写入签名 Git 主线，再向独立私有仓同步。公开代码仓不接收真实记忆。私人原件只有经本人授权的本机入口可以处理。另行批准的脱敏摘要才能进入个人域。

建议个人网站只提供独立入口，VPS 反向代理到受限的审核服务。Muse 只传脱敏请求和状态。配对材料、原件、SSH 密钥和口令不经过聊天或公共网页。若 Mac 不在线，手机端只能显示已批准或待执行。远程如何安全地触发正式签署仍需设计，不能以收到请求替代本人证明。

### 优化建议与证据边界

- **已有证据。** 曾出现界面 32/33 且 running，随后签名与远端均为 33/33。补跨窗口和延迟回执回归，显示上次核对时间。禁止看到旧提示就自动重签。
- **已有证据。** 两层目录可见，但独立 subjects 列表仍会截断。先量化不同预算下的主题命中率，保留按范围分页和原文读取。
- **待复现假设。** 同义冲突、语义重复可能漏过字面比对。先构造正反样本衡量误报和漏报，再决定是否扩大规则。不能依据相似度自动删卡。
- **待决定。** 建议首批授权绑定工具、文件、读写类型和截止时间。是否允许一次选择多份原件、授权最长多久、是否允许长期保存脱敏稿，留待本人选择。默认不扩权。

### 新对话接续 Prompt

```text
在 Whyweft 本地主仓固定分支 handoff 接续。第一件事核对已注入的 Whyweft 简报；没有简报才调用本工作区或本宿主的 open({})。确认 project_scope=whyweft，核对两层索引、subjects 和截断标志。MCP 不可用先报告，只用本宿主专属入口 check，不借用其他工具凭证。
按 HANDOFF.md 顶部命令比对本地 HEAD、暂存区、工作区、忽略项与 GitHub 的 handoff、main、v2.0.0。完整阅读交接，差异先查明，不重置、不覆盖。确认 33/33 已签、standard 和同步回执，勿重签。
先做 P0-1。Private 必须可在我明确授权后读取和修改。用合成 Markdown 验证按文件限时授权、只读与写入分离、差异、备份、撤销和回滚。手机暂不可用时继续做个人域隔离、新提案逐项审核、Mac 状态刷新、离线验签与重放测试。真实手机、VPS 部署和发布分开验收。
保留全部忽略项、无关改动、个人文档及真实训练数据。不要扫描私人原件或读取密钥、凭证与签名配置。只提交脱敏公共材料。上轮提交推送授权已用完；新推送、合并、部署、真实库或宿主改动和发版另行授权。
```

---

## 2026-12-26 及更早的历史交接

以下按原时间保留，历史任务列表和旧 Prompt 不作为当前指令。


**2026-12-26 · 固定接续分支 [handoff](https://github.com/Gankidea/whyweft/tree/handoff) · 当前发布基线 `v2.0.0`**

**Whyweft `v2.0.0` 已正式发布并完成本机升级与真实记忆库 V2 迁移收口**（`main` / `v2.0.0` = `5cf5ab5e8655c37fcf9fd6ff683439202ea7cefd`，协议 `1.5.0`，SQLite Schema `v3`，Apache-2.0 开源，纯 Python 3.11+ 标准库零依赖；本地 5 道门禁 **289/289 零跳过**，GitHub Actions 三矩阵 CI 全绿）。本机运行目录 `~/.local/share/whyweft/runtime` 已先备份后升级至 `2.0.0`，`local.whyweft.broker` 优雅重启，5 款宿主受管协议块已带备份刷新至 `1.5.0`（0 路径漂移）；三主力宿主（**Antigravity / DeepSeek Harness / Codex**）核心能力与跨端读取回执均已完成真实取证；本人已在自己终端完成真实记忆库 64 张卡片的 `compact-layout` 与 `normalize-cards` 签名迁移、1:1 阅读镜像刷新、私有远端同步及 `doctor` **9/9 全绿**验收。新会话可直接复制[新对话接续 Prompt](#新对话接续-prompt)。文末保留旧版历史证据与原始假设。

## 一、当前基线与本人明确提出的要求

### 当前基线

| 核对项 | 2026-12-26 `v2.0.0` 收口基线 |
|---|---|
| 发布基线（`main` / `v2.0.0`） | `main` 与 `v2.0.0^{commit}` 均为 `5cf5ab5e8655c37fcf9fd6ff683439202ea7cefd`（附注标签 `v2.0.0` 对象 `e5d4b9895b6a43cbc396c15fb5e3abe9d300a2a0`，GitHub Release `v2.0.0` 已公开）；固定接续分支 `handoff` 基于 `v2.0.0` 仅承载本轮交接文档更新。 |
| 软件、协议与索引版本 | 软件版本 `whyweft 2.0.0`（`whyweft/__init__.py` 与 MCP `serverInfo.version` 同步报告），记忆协议 `1.5.0`（`whyweft/layout.py`），SQLite 索引 Schema `v3`，Apache-2.0 许可，纯 Python 3.11+ 标准库零第三方依赖。 |
| 本地与云端全量门禁 | 本地 5 道隔离门禁全绿：45 个 `.py` 纯标准库（Python 3.11 AST 0 errors）、61 个受跟踪文件白名单干净、`whyweft 2.0.0`、`demo.py` **6/6**、`unittest` 22 个模块 **289/289 零跳过**；GitHub Actions 三矩阵 CI（Ubuntu 3.11 / Ubuntu 3.13 / macOS 3.13）全绿（`main` Run `51898540961`、`handoff` Run `51898543814`）。 |
| 白名单与受保护条目 | `.gitignore` 严格白名单放行公开源码、测试与治理文件；全部 16 项本机忽略条目与个人文档（`.agents/`、`.claude/`、`.codex/`、`.omx-state-locks.identity.json`、`.omx-state-locks/`、`.omx/`、`.workbuddy/`、`AGENTS.md`、`CLAUDE.md`、`DSH-Whyweft.command`、`GEMINI.md`、`PROGRESS.md`、`UPGRADE-VERIFICATION-REPORT.md`、`Whyweft-Design/`、`output/`、`update_handoff.py`）完整保留且绝不纳入 Git 跟踪。 |
| 本机运行与真实记忆库状态 | 本机运行目录已先保留 `~/.local/share/whyweft/runtime.bak-pre-v2.0.0`（`0700`）后升级至 `2.0.0`，`local.whyweft.broker` 优雅重启（`w.sock` `0600`），5 款宿主受管协议块已带备份刷新至 `1.5.0`（0 路径漂移）；真实记忆库已由本人亲自签名完成 V2 目录精简与 64 卡规范化迁移，`doctor` **9/9 全绿**（`0 warn / 0 error`）。 |

实时尖端与发布状态可用以下命令核对：

```sh
git rev-parse HEAD handoff origin/handoff main origin/main v2.0.0 'v2.0.0^{commit}'
git ls-remote origin refs/heads/handoff refs/heads/main refs/tags/v2.0.0
git log -1 --format=%H -- HANDOFF.md
```

后续若有新提交先查明差异来源，勿按历史记录重置分支。

### 本人明确提出的要求与本轮新增决策

- **核心设计约束（一贯坚持）**：按 K3 → K1 → K2 → K5 → K4 吸收 Knolo 的轻量能力；坚持本地优先、纯 Python 3.11+ 标准库零第三方依赖、白名单隔离与人工审批门控；保留 Git SSH 签名与本人 OpenPGP 审批边界，不引入独立二进制容器或多语言运行时。
- **目标主力宿主收敛为三款（本轮明确决策）**：本机主力目标宿主聚焦 **Antigravity / DeepSeek Harness / Codex**，**不再日常跟进 Claude Code 与 WorkBuddy**（代码兼容性与单元测试照常保持；`claude`/`workbuddy` 既有授权仍有效，如需最小权限吊销由本人自行执行 `revoke-grant`）。
- **受控个人记忆域评估诉求（本轮新增决策）**：希望评估**打破 `Private/` 完全孤岛，设计受控个人记忆域**——分层隔离极密凭证（私钥、令牌、口令等仍绝对不可触达），对非极密个人笔记/偏好支持按凭证显式授权读取，提案经本人审核与签名后生效，且与公开/项目域严格隔离。
- **开源展示与主页整备诉求（本轮新增决策）**：后续推进 **`Gankidea/whyweft` `v2.0.0` GitHub `README.md` / About / Topics** 与个人主页 **`Gankidea/Gankidea`** 展示整备，并完成桌面/移动双宽与浅色/深色双主题浏览器复验。
- **读写、取证与授权红线**：自主触发、按提示调用、CLI 降级、入队、同步、读取、审核和生效分开取证；涉及 `git push`、合并或改写 `main`、发版打标签、部署或升级本机运行目录、修改真实宿主配置、重装服务或迁移/删改真实记忆库原件，**每次均须本人当次明确授权，不得继承历史授权**。保留个人文档、无关改动、受保护文件与 16 项本机忽略条目；严禁直读 `~/WhyweftLocal/Brain`、`~/WhyweftLocal/Private`、私钥或签名配置，严禁复用其他工具凭证、初始化真实库、代签或删除正式记忆。

## 二、已完成且有证据的验收

### 1. `v2.0.0` 正式发布、V2 四批次架构与双侧全绿 CI

- **`v2.0.0` 正式发布（`5cf5ab5e8655c37fcf9fd6ff683439202ea7cefd`，GitHub Release `v2.0.0`）**：
  - 本地 5 道隔离门禁全部通过且零跳过：45 个 `.py` 纯标准库（Python 3.11 AST 0 errors）、61 个受跟踪文件白名单干净、`whyweft 2.0.0`、`demo.py` **6/6**、`unittest` 22 个模块 **289/289 零跳过**、16 项本机忽略条目完整保留。
  - 云端 GitHub Actions 三矩阵 CI（Ubuntu 3.11 / Ubuntu 3.13 / macOS 3.13）全绿：`main` Run `51898540961`、`handoff` Run `51898543814`。
- **V2 四批次核心架构重构与盲审收口**：
  - **Batch R1（`0382751`，简洁目录、零空目录与 1:1 阅读镜像）**：[layout.py](whyweft/layout.py)、[library.py](whyweft/library.py)、[doctor.py](whyweft/doctor.py) 落地零预建空目录与 `0700`/`O_NOFOLLOW` 懒创建，新卡落 `global/<五组>/` 与 `projects/<scope>/<五组>/`、非活跃卡归入 `<scope>/_archive/` 并裁剪空壳目录；`validate_card_path()` 兼容 V1/V1.6/V2 三代路径并严守 `01_身份` 隔离；增强 `ww compact-layout` 结构化预览与单提交迁移；`ww library` 与 `Brain/` 形成 1:1 阅读镜像（[test_layout.py](tests/test_layout.py) 10 项）。
  - **Batch R2（`1bbe955`，卡片规范化、`## 结论` 智能摘要与 `ww normalize-cards`）**：新增 [normalize.py](whyweft/normalize.py)，支持 `domain/topic`、`对象：结论` 标题与 `3+1` 极简骨架；`submit` 非阻断软校验与展示前缀剥离；`open`/`search`/阅读副本优先提取 `## 结论`；提供严格只读 `--export-plan` / `--plan` 预览 / `--apply REVIEWED_HEAD [--cascade-deps]`（[test_normalize.py](tests/test_normalize.py) 19 项）。
  - **Batch R3（`4afb24a`，四态生命周期、SQLite Schema v3 与只读 `ww audit-purge`）**：[search.py](whyweft/search.py) 升级 Schema v3，支持 `active`/`demoted`/`superseded`/`revoked` 四态与 `search(include_demoted=true)`；[store.py](whyweft/store.py) 落地 `ww demote`/`ww supersede`/`create/approve --supersedes`/`withdraw --reason`/`restore`；[maintenance.py](whyweft/maintenance.py) 新增严格只读零写盘的 `ww audit-purge`（[test_lifecycle.py](tests/test_lifecycle.py) 22 项）。
  - **Batch R4（`4a3dd11`，检索全景、白名单显式切项目、本机提醒与协议 `1.5.0`）**：[api.py](whyweft/api.py) 与 [retrieval.py](whyweft/retrieval.py) 在 `open({})` 6144 B 预算内新增 `project_index`/`subjects`/`scope_source` 与 `search(index_only=true, offset=...)` 4 KiB 分页清单；[bridge.py](whyweft/bridge.py) 落地默认关闭的白名单显式切项目开关（`grant --allow-project-select`、`grant-policy --project-select on|off`），`submit` 双重锁定 `expected_scope == project` 且禁投 `global`；[maintenance.py](whyweft/maintenance.py) 落地纯整数计数、4 小时冷却去重与参数化 `osascript` 的 `ww alert`（及 `tick/schedule --notify`）；协议升级至 `1.5.0`（[test_v2_retrieval_and_alert.py](tests/test_v2_retrieval_and_alert.py) 21 项）。
  - **V2 独立盲审收口（`0edffd5`，0 P0 / 2 P1 / 5 P2 全修）**：修复 `store.submit()` 剥离展示前缀前未对原始标题执行 `safe()` 敏感拦截、修复 `maintenance.alert()` 打开 SQLite 未强制 `?mode=ro` 与冷却状态文件容错、补齐 `layout.ensure_private_sub()` 先验路径穿越校验与 `maintenance.audit_purge()` 符号链接防护、对齐 `library.py` 优先取 `## 结论` 段、阻断过期卡作 `supersede` 目标、`demote --expired` 互斥校验与 `normalize-cards` 级联去重及 `scope_active` 防御性排除 `01` 分类。

### 2. 本机运行升级、三主力宿主实测与真实库 V2 迁移

- **本机运行目录与宿主协议升级**：
  - 先保留 `~/.local/share/whyweft/runtime.bak-pre-v2.0.0`（`0700`）完整备份，再升级至 `2.0.0`；`local.whyweft.broker` 已优雅重启（`w.sock` 权限 `0600`）；5 款宿主受管协议块已带备份刷新至 `1.5.0`，MCP 路径 0 漂移。
- **三主力宿主真实验证证据**：
  - **Codex**：`v2.0.0 / 1.5.0` 主仓自然开场自动触发、`project_scope=whyweft`、`scope_source=cwd`、`search(index_only=true)` 紧凑分页（18 条无 body）、`/tmp` 回退 `global`（`scope_source=global_fallback`, `pending=0`）全通过。
  - **Antigravity**：独立端主仓自然开场自动触发 + 工作区插件 `whyweft-local_whyweft` 命中 `whyweft` + Orca 调度会话与专属双目录 CLI 自检（主仓 `whyweft` / `/tmp` `global`）通过。
  - **DeepSeek Harness**：项目只读 CLI（主仓 `check`/`open`/`read` + `/tmp` 回退 `global` 零泄漏）与 Desktop 原生 MCP（`project_scope=global`、`pending=0` 零泄漏）双通道通过。
  - **跨端读取回执（P1-1）**：本人终端 `doctor --agents --proposal p_faec2fe0ef96116bd7cbe661323195b8` 实测返回 `proposal_filter: { matched: true, count: 2 }`，实证 `codex → antigravity` 与 `codex → deepseek-harness` 两条真实 `coverage=full` 回执（针对待审候选 rev 1）。
- **真实记忆库 V2 平滑迁移与统一整理（由本人亲自在终端签名完成）**：
  - `compact-layout --apply`（主线提交 `8105746f530a40fd1ece5f4401ddd60d2f5af0bd`）：64 张原件迁入 V2 两级目录（`global/`、`projects/<scope>/`、`<scope>/_archive/`），18 个旧目录清空，0 冲突。
  - `normalize-cards --apply`（主线提交 `0fd079ea7f2a69ae4eb6fd761d7b894504b185b9`）：64 张卡片全部规范化且 `remaining_warnings=0`（`global` 15 活跃 + 2 降级；`whyweft` 18 活跃 + 19 替代 + 10 降级）。
  - `library` 刷新 33 张活跃卡 1:1 阅读镜像（`review=0`）、`sync` 已同步私有远端、`doctor` **9/9 全绿**（`0 warn / 0 error`）；主仓 `open` 实测 `subjects=18`、`global_index=15`（未截断）、`pending=0`。

### 3. 前序已验收基础（保留历史证据）

- **开源治理、合成实验与 6 模块加固（`1218e65` / Run `51726859118`）**：落仓 Apache-2.0 [LICENSE](LICENSE)、[SECURITY.md](SECURITY.md)、[CONTRIBUTING.md](CONTRIBUTING.md) 与纯标准库合成 CI（[.github/workflows/ci.yml](.github/workflows/ci.yml)、[scripts/ci_check.py](scripts/ci_check.py)）；完成离线合成实验 A（[activity.py](whyweft/activity.py) `OVERDUE_RESERVE = 64` 逾期保留配额）与实验 B（[test_evidence.py](tests/test_evidence.py) 锁定 `read(evidence=true)` 显式 `depends_on` 依赖闭包）；完成 `activity`/`doctor`/`hosts`/`layout`/`maintenance`/`receipts` 6 模块深度加固与独立盲审收口（0 P0 / 0 P1 / 3 P2 全修）。[历史验收记录](VERIFICATION.md)中的 135 项为 `v1.6.0` 发布基线。
- **读写规则与早期真实交付**：统一按主题检索、按 ID 与整数版本读取、复用 `subject` 与 `target`/`base` 修订，`expected_scope` 校验范围与低价值 `skipped` 防重投；2026-12-22 至 12-25 已核实 Codex 交付入队、同步确认、正式审核可读与映射核对。

### 六项能力与证据边界

下表综合 2026-12-25 至 2026-12-26 真实宿主实测、本人终端真实库 V2 迁移与 `doctor` 诊断，以及 [test_activity.py](tests/test_activity.py)、[test_v13.py](tests/test_v13.py)、[test_doctor.py](tests/test_doctor.py)、[test_hosts.py](tests/test_hosts.py)、[test_v2_retrieval_and_alert.py](tests/test_v2_retrieval_and_alert.py) 合成覆盖。

| 优先级与能力 | 已实现及真实观测 | 尚不能证明的事项 |
|---|---|---|
| P0 调用健康 | `doctor` 9/9 全绿，`doctor --agents` 可见各动作与跨工具聚合。Codex 在 `v2.0.0 / 1.5.0` 下主仓自然开场、`scope_source=cwd`、`search(index_only=true)` 18 条无 body 及 `/tmp` 回退 `global` 全通过；Antigravity 独立端自然开场 + 工作区插件 `whyweft-local_whyweft` + Orca 会话与专属双目录 CLI 自检通过；DeepSeek 项目只读 CLI 与 Desktop 原生 MCP 通过。Claude Code 与 WorkBuddy 已退出本机日常验收。 | 活动仍按工具聚合，无法直接区分同工具多会话归属；Antigravity 独立端非项目目录单独复验与自然任务可写 `submit`、DeepSeek 专用 Web（`DSH-Whyweft.command`）与白名单切项目仍待实测。 |
| P0 沉淀遗漏 | 用 `task` 与 `expect_stage` 登记，满 900 秒计逾期，跳过单列；已落地 `OVERDUE_RESERVE=64` 防并发驱逐。真实库 `doctor --agents` 实查 `outstanding: 0, overdue: 0`。 | 未显式登记的任务不在统计内；Antigravity 独立端与 Codex 在真实增量里程碑任务中的自动 `open(task, expect_stage)` + 可写 `submit`（含软校验）与自动漏提闭环仍待取证。 |
| P0 DeepSeek 项目范围 | 项目只读 CLI（主仓 `check`/`open`/`read` 命中 `whyweft` + `/tmp` 回退 `global` 零泄漏）与 Desktop 原生 MCP（`project_scope=global`、`pending=0` 零泄漏）双通道已实测通过；源码已实现可选 `--allow-project-select` / `project` 切项目能力。 | 专用 Web 运行档（`DSH-Whyweft.command`）尚未配置登录/Key 实测；开启 `--project-select on` 后的真实白名单显式切项目闭环尚未实测。 |
| P1 授权临期 | 开场 `grant_warning`、`ww alert --notify` 与 `doctor --agents` 临期统计已实现；真实库 `doctor` 实查活跃授权健康、`permissions_ok: true`、0 过期、0 临期。`claude`/`workbuddy` 既有授权由本人按需决定是否 `revoke-grant`。 | 授权计数不代表宿主在线；真实授权自然进入 24 小时临期窗口时的 `grant_warning` 与 `ww alert --notify` 尚未在真实环境自然触发。 |
| P1 跨端交付 | **端到端真实证实**：实测 `codex → antigravity` 与 `codex → deepseek-harness` 两条真实 `coverage=full` 跨端读取回执（`p_faec2fe0ef96116bd7cbe661323195b8` rev 1）。 | 待在下一次真实增量里程碑交付时复验自然可写 `submit` → 同步 → 跨端读取 → 审核生效全链（无增量不制造测试候选）。 |
| P1 协议统一 | 5 款宿主受管协议块已带备份刷新至 `1.5.0`（0 路径漂移），本机运行目录与 broker 已升级至 `2.0.0`，Codex 已实证 `1.5.0` 新字段（`scope_source`、`subjects`、`search(index_only=true)`）。 | Antigravity 独立端与 Codex 真实增量 `submit` 软校验、Muse 独立审核与真机 R1 OpenPGP 签署生效闭环仍待取证。 |

## 三、已实现但待复核的内容

以下能力均已在 `v2.0.0` 源码与单元测试中实现并通过合成验证，留待外部条件具备或本人授权后逐项真机/真实宿主取证（无真实增量不为测试制造候选）：

| 编号 | 待复核事项 | 验收条件 | 外部依赖 |
|---|---|---|---|
| 1 | **DeepSeek 专用 Web（`DSH-Whyweft.command`）与可选白名单显式切项目（`--project-select on`）实测** | 专用 Web 运行档主仓 `open({})` 返回 `project_scope=whyweft`；本人显式开启 `--project-select on` 后，授权内 `project` 切换可读、未授权/未开启拒绝零白名单泄露、`submit` 严守 `expected_scope == project` 且禁投 `global`。 | 专用 Web 登录/Key 配置；本人显式执行 `ww grant-policy <tool> --project-select on` 并在真实会话实测。 |
| 2 | **Antigravity 独立端非项目目录单独复验与自然任务真实可写 `submit`** | 非项目目录（如 `/tmp`）独立会话调用 `open({})` 准确回退 `global` 且零项目待审泄漏；主仓真实增量里程碑任务中自然完成可写 `submit` 并返回 `queued=true`（不绕过协议与范围校验）。 | 独立端新会话与真实的增量里程碑交付场景。 |
| 3 | **Codex 真实增量里程碑任务自动 `open(task, expect_stage)` + `submit`（含软校验）闭环** | Codex 在真实里程碑任务开场登记 `task`/`expect_stage`，完成后按 `1.5.0` 规范（`domain/topic`、`对象：结论`、`## 结论` 骨架、`expected_scope=whyweft`）自动 `submit` 入队并关闭预期，软校验告警正确反馈且不阻断合法提交。 | 真实的增量里程碑开发/交付任务（不为测试制造空候选）。 |
| 4 | **Muse 独立审核对照与真机 R1 手机 OpenPGP 签署回传 + `status` 查证** | Muse 独立对照宿主报告与回执（批次 `partial` 逐项读 `results`，`held`/`sync_pending`/`stale_sync` 均不得误报生效）；真机 R1 完成本人手机 OpenPGP 签署回传，仅以 `status` 复查确认单项 `approved` 且 `effective=true`。 | Muse 审核端或脱敏报告、真机设备、本人 OpenPGP 私钥签署与同步通道。 |
| 5 | **真实加密备份离线隔离 `ww verify-backup` 验真** | 在离线隔离环境对本人真实加密备份执行 `ww verify-backup`，核实可正常解密、`git bundle verify` 与 `unbundle`+`fsckObjects` 全通过且退出后零明文残留。 | 本人控制的真实加密备份、恢复密钥材料与离线隔离环境。 |
| 6 | **授权 24h 临期自然窗口 `grant_warning` 与 `ww alert --notify` 实测** | 当真实授权自然进入 24 小时临期窗口时，开场返回 `grant_warning`、`doctor --agents` 准确列出 `expiring_24h_tools`、`ww alert --notify` 仅发脱敏纯计数提醒且遵守 4 小时冷却去重。 | 真实授权自然临近过期（不人工篡改授权制造临期）与 macOS 通知权限。 |

## 四、确认缺失的功能

以下功能尚未在 `v2.0.0` 实现，需按优先级单独设计与立项：

| 缺失功能与依据 | 验收条件 | 外部依赖 |
|---|---|---|
| **未显式登记任务的自动漏提检测**（[activity.py](whyweft/activity.py) 仅追踪显式传入 `task` + `expect_stage` 的预期）。 | 可识别宿主真实任务完成信号并与阶段回执匹配，普通问答、闲聊与 `skipped` 不误报。 | 各宿主提供可靠的任务结束事件钩子与稳定任务标识。 |
| **受控个人记忆域（打破 `Private/` 完全孤岛）**（当前 `Private/` 与 `01_身份` 对全部 Agent 完全黑盒隔离，无法在受控授权下服务个性化记忆协作）。 | 极密凭证（私钥、令牌、口令等）保持物理/目录级彻底隔离；非极密个人笔记与偏好支持按凭证显式授权只读/提议，提案必须经本人审核与签名后生效，且与 `global` 及项目域严格隔离、零越权泄漏。 | 本人拍板分层目录边界、授权粒度、敏感过滤规则与审批交互方案。 |
| **GitHub `v2.0.0` 公开展示深度整备**（当前公开 `README.md` 与个人主页尚未按 `v2.0.0` 新能力及作品集规范全面重写与复验）。 | `Gankidea/whyweft` 的 `README.md` 按作品集规范重写并同步更新仓库 About/Topics；个人主页 `Gankidea/Gankidea` 同步更新 Whyweft `v2.0.0` 展示；完成桌面/移动双宽与浅色/深色双主题浏览器渲染复验。 | 本人确认公开文案口径、授权推送公开仓与个人主页仓库，以及浏览器视觉复验环境。 |
| **跨设备 / 手机端外部主动通知**（本机 macOS 纯计数提醒 `ww alert --notify` 已在 [maintenance.py](whyweft/maintenance.py) 落地，跨设备/手机端审核推送仍缺失）。 | 在选定外部通道仅推送脱敏计数提示，支持冷却防刷屏与随时撤销，保持本人审批边界不变。 | 本人选定外部推送渠道并完成真机联调授权。 |

## 五、优化建议

以下明确区分**【已有证据】**与**【待复现假设】**，保留历史观测记录：

| 证据强度 | 建议与现状依据 | 验证办法与依赖 |
|---|---|---|
| **【已有证据】** | **`open({})` 6 KiB 预算下 `project_index` 空间优化**：真实记忆库完成 V2 规范化整理（`whyweft` 共 18 张活跃卡、`global` 共 15 张活跃卡）后，主仓 `open({})` 实测因 4 条 `approved` 摘要 + 15 条较长结论式 `global_index` 标题 + 18 条 `subjects` + `route` 占满 6144 B 预算，导致 `project_index` 仅展示 1 条（`project_truncated=True`）。建议优化 6 KiB 内部预算分配（例如精简 `open` 内 `approved` 摘要条数/长度，或缩短 `global_index` 标题单条裁剪上限，为 `project_index` 预留保底预算），使 18 张项目活跃卡在开场直接展示更多甚至全量，减少首轮额外 `search(index_only=true)` 往返。 | 在 [retrieval.py](whyweft/retrieval.py) / [api.py](whyweft/api.py) 调整预算配比并补充 18 项目卡 + 15 全局卡真实规模单测，确认仍严格 `<= 6144 B` 且 `project_index` 可见条数显著提升。 |
| **【已有证据】** | **受控个人记忆域架构演进**：当前 `Private/` 完全孤岛无法支撑受控个人笔记/偏好协作。建议采用「极密凭证不可见层 + 受控个人记忆层」双层隔离设计，仅向显式授权凭证开放只读与候选提议，仍由本人审核签名入主线。 | 先输出架构与威胁模型方案文档待本人拍板，再分批落地并做越权/泄漏零容忍回归。 |
| **【已有证据】** | **本机闲置授权与历史备份收敛（供本人确认清理清单）**：① Claude Code 与 WorkBuddy 已退出日常验收，本人可按最小权限原则自行执行 `ww revoke-grant` 吊销闲置授权；② 本机存在历史备份与归档目录 `~/.local/share/whyweft/runtime.bak-pre-v1.6.0`（保留 `runtime.bak-pre-v2.0.0` 作回滚基线即可）及 `~/.whyweft-run/` 下 12-13 历史归档目录，建议由本人在确认无回滚需求后自行决定是否清理（本轮收口严守红线，未触碰任何上述目录）。 | 均由本人在个人终端自主核对后决定执行，Agent 不越权修改或删除。 |
| **【已有证据】** | **独立端工作区插件首轮优先发现**：Antigravity 独立端第 1 轮自然开场曾因延迟工具发现先调全局 `whyweft` 回退 `global` 再降级只读 CLI，第 2 轮直调工作区专属 `whyweft-local_whyweft` 即一次命中 `whyweft`。建议通过启用 `--project-select on` 或强化首轮工具发现引导消除绕路。 | 主仓独立端新会话发自然开场，核对首轮直连返回 `project_scope=whyweft` 且非项目目录仍回退 `global`。 |
| **【已有证据】** | **历史观测保留（多会话归属与旧会话缺参）**：[activity.py](whyweft/activity.py) 按工具汇总难以区分同工具并行多会话归属；`1.4.1` 期间曾观测旧会话缺少新参数。若并行任务归因成为痛点，再评估短期匿名关联标识（不存路径、正文或凭证）；复核旧连接时始终先核对工具入参 schema。 | 可控双会话隐私评审与新旧会话对照复核。 |
| **【待复现假设】** | **`activity.py` 128 槽全员未逾期瞬时并发峰值 FIFO 裁剪边界**：离线合成实验 A 已通过 `OVERDUE_RESERVE=64` 消除新任务驱逐已逾期漏提的风险，但若瞬时同时在途且全员未满 900 秒的预期超过 128 条，仍会触发 FIFO 裁剪。 | 高并发多代理场景下复现后再评估是否扩容或分桶。 |
| **【待复现假设】** | **`read` 隐式限定条件覆盖边界**：离线合成实验 B 已锁定 [test_evidence.py](tests/test_evidence.py) 仅追踪显式 `depends_on` 边、不混入未核实 `pending` 冲突的契约；若两张同 `subject` 卡片存在语义限定关系但未显式建边，`read(evidence=true)` 不会自动补齐。 | 待真实使用中出现漏限定条件案例后，再评估类型化边或独立只读提示计数。 |
| **【待复现假设】** | **卡片规模破百后的同义召回增强**：当前纯标准库 SQLite FTS5 trigram + 中文二元切分在 33 张活跃卡规模下表现充裕；当单库活跃卡突破百张且跨术语表述增多时，可能出现同义词召回不足。 | 保持纯标准库零依赖前提，待真实检索漏召回样本出现后再评估轻量同义词表或显式标签增强。 |

## 六、下一步执行顺序与新对话接续 Prompt

### 下一阶段执行顺序（按投入产出比排序）

1. **① GitHub `v2.0.0` README 与个人主页整备及双宽双主题浏览器复验**
   - 按作品集规范重写 `Gankidea/whyweft` 的 `README.md`（突出 `v2.0.0` 架构亮点、安全边界、快速上手与真实数据），梳理仓库 About / Topics 建议，并同步整备个人主页 `Gankidea/Gankidea`；在桌面/移动双宽与浅色/深色双主题下完成浏览器渲染复验，待本人授权后再推送公开仓与个人主页。
2. **② `open({})` 6 KiB 内 `project_index` 空间优化小批**
   - 针对真实库 18 张活跃项目卡实测 `project_index` 仅展示 1 条（`project_truncated=True`）的已证实痛点，优化 6144 B 内 `approved` / `global_index` / `subjects` / `project_index` 预算配比，补齐单测并跑通全量门禁，经本人授权后合入与部署。
3. **③ 受控个人记忆域方案设计与拍板**
   - 输出「极密凭证绝对隔离 + 非极密个人记忆按凭证显式授权读取 + 提案本人审核签名生效 + 与全局/项目域严格隔离」的详细设计方案与威胁模型，经本人逐项评审拍板后再启动实现。
4. **④ 剩余真实宿主 / 真机 R1 / 备份验真收口**
   - 在真实工作流或外部条件就绪时逐项补齐：Antigravity 独立端非项目目录与自然可写 `submit`、Codex 真实增量里程碑 `open(task, expect_stage)` + `submit` 闭环、DeepSeek 专用 Web（`DSH-Whyweft.command`）与 `--project-select on` 实测、Muse 独立审核与真机 R1 手机 OpenPGP 签署生效、真实加密备份离线隔离 `ww verify-backup`、以及授权 24h 临期自然窗口与 `ww alert --notify` 观察。

### 历史接续 Prompt（2026-12-26）

```text
请在 Whyweft 本地主仓（~/Documents/项目/whyweft）的固定接续分支 handoff 接续工作。

第一件事：
1. 核对开场 Whyweft MCP 记忆简报（若尚无简报，优先调用工作区专属 MCP whyweft-local_whyweft 的 open({})，否则调用本宿主 whyweft 的 open({})），确认 project_scope=whyweft 与 global_index 状态；若 MCP 不可用，先报告缺口，仅运行本宿主已授权的 "$HOME/.whyweft-run/<本宿主>/whyweft" check 自检通过后再用同一入口只读降级，严禁复用其他工具凭证。
2. 核对本地与 GitHub 真实尖端（git status --ignored -s、git rev-parse HEAD handoff origin/handoff main origin/main v2.0.0 'v2.0.0^{commit}'、git ls-remote origin refs/heads/handoff refs/heads/main refs/tags/v2.0.0），遇到差异先查明来源，不重置、不覆盖。
3. 完整阅读 HANDOFF.md 后再向我汇报核对结果并推进下一步。

当前基线与已完成状态：
- Whyweft v2.0.0 已正式发布并公开 Release（main 与 v2.0.0 指向 5cf5ab5e8655c37fcf9fd6ff683439202ea7cefd，协议 1.5.0，SQLite Schema v3，Apache-2.0，纯 Python 3.11+ 标准库零依赖；本地 5 道门禁 289/289 零跳过，GitHub Actions 三矩阵 CI 全绿）。
- 本机运行目录 ~/.local/share/whyweft/runtime 已带备份升级至 2.0.0，local.whyweft.broker 已优雅重启，5 款宿主受管协议块已带备份刷新至 1.5.0（0 路径漂移）；三主力宿主（Antigravity / DeepSeek Harness / Codex）核心能力与跨端读取回执（codex -> antigravity / deepseek-harness）均已真实证实；Claude Code 与 WorkBuddy 已退出本机日常验收范围。
- 真实记忆库已由本人在终端亲自签名完成 V2 迁移与规范化（compact-layout 64 卡零冲突清空 18 旧目录、normalize-cards 64 卡 0 告警、library 33 张活跃卡 1:1 阅读镜像、sync 已同步私有远端、doctor 9/9 全绿 0 warn / 0 error）。

本轮新对话核心目标（按优先级推进，具体先做哪一项请与我确认）：
1. GitHub v2.0.0 公开展示整备：按作品集规范重写 Gankidea/whyweft README.md、梳理 About/Topics，并同步更新个人主页 Gankidea/Gankidea，完成桌面/移动双宽与浅色/深色双主题浏览器渲染复验。
2. open({}) 6 KiB 预算内 project_index 空间优化小批：解决真实库 18 张项目活跃卡因 approved/global_index/subjects/route 占满预算导致 project_index 仅显 1 条（project_truncated=True）的问题。
3. 受控个人记忆域方案设计与拍板：打破 Private/ 完全孤岛，设计极密凭证彻底隔离、非极密个人记忆按需显式授权读取、提案经本人审核签名生效的隔离方案。
4. 按外部条件推进剩余真实宿主/真机 R1/备份验真（不为测试制造空候选）。

严格红线：
- 严格保留仓库内全部 16 项本机忽略条目与个人文档，绝不删除、绝不纳入 Git 跟踪；绝不在公开仓库写入个人绝对路径或敏感信息，保持 scripts/ci_check.py --static 零告警。
- 严禁直读 ~/WhyweftLocal/Brain、~/WhyweftLocal/Private、私钥、凭证或签名配置；严禁触碰或删除 ~/.local/share/whyweft/runtime.bak-* 与 ~/.whyweft-run/ 下历史备份/凭证。
- 涉及 git push、合并或改写 main、打标签发版、部署本机运行目录、修改真实宿主配置或迁移/改动真实记忆库，每次均须我当次明确授权，严禁继承历史授权。
- 坚持纯 Python 3.11+ 标准库零依赖、本地优先、分工具独立授权与本人人工审批签名门控。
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
