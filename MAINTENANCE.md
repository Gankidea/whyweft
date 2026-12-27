# 本人维护手册

[回到 Whyweft](README.md) · [建库与审核](GETTING-STARTED.md) · [接入助手](AGENT-GUIDE.md) · [远端同步](SYNC.md) · [验收记录](VERIFICATION.md)

下文用 `ww` 代表在 Whyweft 源码目录执行 `python3 -m whyweft --home "$VAULT"`。所有命令均在受保护的本人环境运行，只使用已初始化的库。不要向 Agent 暴露主目录或解密密钥。

## 整理旧目录

1. 本人运行 `ww library` 只读查看 `originals`。查看时会验证提案来源，不回写验证缓存。这份清单按 ID 列出活跃原件的版本、范围、主题、标题及 `Brain/` 相对路径，不含身份、待审、已归档卡或正文。`review` 标记到期、复核日已到或依赖失效的原件。清单仅供导航，实际来源与检索有效性仍用 `read` 核实。日结生成的单文件 `记忆目录.md` 直接链接原件。`library`、`daily` 和 `tick` 均不再生成或刷新 `记忆/`，旧副本可能已过期。
2. 旧库可先核对同一输出中的 `managed`（路径和内容校验通过的旧副本）与 `preserved`（手改、链接、权限异常或陌生条目）。**退役会永久移除受管副本，执行前请确认原件齐全、没有需要另存的内容，并先停用旧版定时任务。** 本人确认后执行 `ww library --retire REVIEWED_DIGEST`，把占位符换成本次核对的 `retire_digest`。没有可退役副本时该值为空。命令重新核对主线和清单，仅移除未改动的受管文件和因此清空的上级目录，不会改动原件或签署提交。中断后可能已移除部分副本，请重新预览剩余清单。旧版校验和只能识别常规手改，不能证明来源可信。
3. 确认所有同步设备都已更新 Whyweft 并支持 V2 路径（`Brain/global/`、`Brain/projects/<scope>/` 及 `_archive/`）。旧版路径校验会拒绝新目录。先同步，在本人终端执行 `ww compact-layout`，核对 `head`、逐条迁移明细 `plan`（含 `id`、`status`、`from_rel`、`to_rel`）、待清理默认索引/空目录以及保留自定义文件告警 `preserved_custom_files`。仅预览不会签署。若 Git 提示有未提交改动，先核对差异，Finder 缓存也会触发保护。
4. 核对预览的逐条路径后，本人在签名环境执行 `ww compact-layout --apply REVIEWED_HEAD`，将占位符替换为核对过的完整提交号。程序在原主线后追加一次本人签名提交：活跃卡迁移至 `global/` 或 `projects/<scope>/` 五组目录，非活跃卡（`demoted`/`superseded`/`revoked`/`archived`）归入对应 `_archive/`，原件内容、卡片 ID、版本和签名历史保持不变，并自动清理空壳旧目录。更换设备或主线推进后重新核对。
5. 签署后运行 `ww sync`、`ww library` 和 `ww daily`，其他设备同步后按相同 ID 和版本抽读。使用 `restore` 恢复单条历史会产生新版本。目录迁移不属于可用 `undo` 撤回的卡片批次。

### 统一记忆规范与旧卡复核（handoff 开发版）

用 `ww card-audit` 只读检查非身份活跃卡。输出扫描数和各组卡片 ID、问题代码与复核建议，省略标题、主题值与正文。检查项包括格式缺项、依据段缺失或未填、有效期或复核日已到、同范围正文去除首尾空白后完全相同，以及同范围同主题正文不同。

同范围的两段结论若只在首个“允许／禁止”“启用／禁用”或“必须／不得”用词上相反，会标记 `opposing_rules`。这些线索需要本人核对生效时间和例外条件。程序无法判定所有语义矛盾，也不能验证所填依据是否属实。

已启用主机日结时，`ww daily` 和定时日结复用同一份已验证快照，在本地日报中列出到期提醒和需要复核的卡片。重复、冲突和缺少依据的建议按卡片 ID 与版本定位。日结不会自动修订、延长有效期、降级、合并或删除原件。

新 CLI 库默认在签名前检查普通卡。旧库先执行 `ww enforce-format` 查看模式和主线版本。先升级所有写入端，完成草稿整理后由本人执行 `ww enforce-format --apply REVIEWED_HEAD` 签署规范。此操作新增规范声明，保留原卡历史。旧版本程序无法执行新门禁。

1. 在库外私有目录生成 `ww normalize-cards --export-plan "$DRAFT/plan.json" --include-history`。不加 scope 会检查所有普通项目和全局。计划包含原文，请勿上传。只读历史摘要列出降级、替代和归档记录的缺项，不重写已签历史或恢复撤回卡。
2. 逐张复核原有证据。使用稳定的 `domain/topic` 和「对象：结论」，依次写 `## 结论`、`## 依据`、`## 适用边界`，按需追加 `## 关联与演进`。空文件、占位文本和缺失的事实留待本人核实。核对计划的 proposed 字段后再预览和签署。格式整理和依赖联动不会延长复核期限。
3. 新建前用 `ww normalize-cards --check-draft "$DRAFT/card.json"` 检查。普通助手旧式提案可能入队并返回缺项，签名前用 `ww review --show` 查 suggested_edit，再以 `ww approve ID --file "$DRAFT/edit.json"` 提供经核实的改动。原件不直接编辑。
4. 同一主题有新证据时更新原 ID，注明依据和前一版本。暂不采用时降级，有明确继任版本时替代。错误或不应再公开检索的卡先 `ww withdraw ID --preview` 检查依赖，再由本人 `ww withdraw ID --reason "撤回原因" --apply REVIEWED_HEAD`。重复撤回不会追加版本。逻辑删除保留 Git 历史，不能清除已同步内容。发现凭证泄露先吊销并排查备份。

### 其他旧目录与授权的只读核对

- 本人可用 `ww doctor` 检查目录、授权和同步状态。仅考虑已停止相关任务且确认无隐藏条目、无链接的空目录。旧版 `Workspace/` 下可按需重建的项包括 `First-Weave`、`queue`、`receipts`、`身份建议` 和 `links`。保留 `Workspace/` 本身、授权、版本状态、索引和套接字。个人旧分类由本人在本机单独确认，工具不扫描 `Private/`。
- 先检查闲置宿主是否仍参与同步、读取或提案，确需撤权时由本人按授权 ID 单独执行 `ww revoke-grant`。备份和运行目录归档按用途与日期另行盘点，保留可用的回滚基线及唯一副本。上述项目均不在 `library --retire` 的处理范围内。

## 卡片规范化与四态生命周期

- **离线批量规范化（`ww normalize-cards`）**：
  - `ww normalize-cards --export-plan /tmp/norm-plan.json [--scope <scope>]` 严格只读扫描并导出库外整理草案，可自动识别旧单行结构卡并拆分为 3+1 骨架（`## 结论`/`## 依据`/`## 适用边界`）。
  - `ww normalize-cards --plan /tmp/norm-plan.json` 只读预检逐卡 diff、同范围 `subject` 唯一性及受影响的 `depends_on` 下游卡（支持 `--cascade-deps` 同批联动更新）。
  - 本人审阅后在签名环境执行 `ww normalize-cards --plan /tmp/norm-plan.json --apply REVIEWED_HEAD` 一次性原子签名提交。
- **四态正式生命周期（`active` / `demoted` / `superseded` / `revoked`）**：
  - `ww demote <id> --reason "<原因>"`（可加 `--preview` 检查下游依赖）将过时或低频活跃卡降级；`ww demote --expired [--grace-days 14] [--apply REVIEWED_HEAD]` 预览或批量降级到期卡。
  - `ww supersede <old_id...> --by <new_id> [--reason "..."] [--apply REVIEWED_HEAD]` 预览或单提交原子写入双向替代指针（`superseded_by` / `supersedes_cards`）。
  - `ww withdraw <id> [--reason "..."]` 执行日常逻辑删除（落盘 `revoked`，检索与 `read` 均严格不可见）；`ww restore <id> [<commit>]` 省略 `<commit>` 时便捷恢复当前降级/替代/撤回卡的最近活跃版本。
- **极端泄露只读排查（`ww audit-purge`）**：
  - 日常删除一律使用 `ww withdraw`。仅当误将密钥或隐私提交进 `Brain/` 时，由本人在终端运行严格只读的 `ww audit-purge <card_id_or_keyword>` 定位 `Brain/`、审核记录、Git 提交、`agent/*` 分支及本机 `Workspace/`/`Backups/` 影响面，并按报告中的离线手工步骤由本人处理，绝不由 Agent 执行。

## 对账与调度

- `ww daily` 立即重算本机日结。打开 `00_收件箱/YYYY-MM-DD_日结.md`，用 `ww review --show` 查看对应提案，确认后单独审核；遇到隔离或冲突提案时可用 `ww review --explain`（可配合 `--show`）查看阻塞目标版本、失效依赖与下一步处理建议。开放的首次导入批次会列出本机候选数量。报告只列当前状态、工具、阶段、来源数、ID 等，不复制原始对话或改动主线。
- `ww tick` 执行一次同步（可加 `--notify` 在同步后触发一次本机纯计数提醒检测）。指定**一台**设备运行 `ww tick --leader`。每到北京时间 23:30 后的第一次检查会执行日结。首次启动或睡眠数天后，合并未处理小结并按实际运行日期出一份报告，不补造历史日记。当天重复运行 `daily` 会更新同一份报告，覆盖迟到事件。写完报告才推进检查点，写入中断可重试。
- 近期有用任务达到三次、跨两天且给出来源时，日报提示先核实独立证据再升级。只有设备唯一且本机存在使用历史、每天连续观察到某版本近 30 天使用次数为零时，才在中期 14 天、长期 60 天后建议降一级；观察中断重新计时。多设备覆盖未知时保留强制复核，禁用低频降级。过期、依赖失效、隔离、冲突和积压七天的提案优先列出。未审批不会自动改写记忆。
- `ww schedule --leader` 在 Workspace 生成 [macOS launchd](https://developer.apple.com/library/archive/documentation/MacOSX/Conceptual/BPSystemStartup/Chapters/CreatingLaunchdJobs.html) plist。其他设备省略 `--leader`。运行时需保持当前 Python 和源码路径有效。plist 在加载时启动并每 300 秒检查一次，系统睡眠或未登录时不保证准点。它不含本人签名密钥。生成命令不会注册或启动系统服务。

如选择启用，先核对生成文件的 ProgramArguments 和 WorkingDirectory、运行目录读写权限及 Git 凭证。将以下变量指向生成命令返回的绝对路径。只在当前本人会话内测试的命令如下，退出登录将停止。

```sh
plutil -lint "$PLIST"
launchctl bootstrap "gui/$(id -u)" "$PLIST"
# 停用
launchctl bootout "gui/$(id -u)" "$PLIST"
```

同步异常时会在本机可核验快照上尝试日结并报告失败。远端异常时不要根据本地日报执行高影响操作。授权或快照无法通过检查时需先修复。定时进程不负责审核、删除、强推或修改系统配置。

## 确认助手是否实际读取

本人可在任务前后运行 `ww doctor --agents`，比较每种工具最近一次成功的 `open`、`search`、`read`、`submit` 及失败动作的 Unix 秒时间戳。查看最近开场的范围类型、有效和可写授权数、24 小时内到期数。新代理启用前的活动不回填。统计按授权工具汇总，多会话可能共用标识，需结合宿主调用记录判断是否自动触发。

可写项目用 `open` 的 `task` 和 `expect_stage` 登记预期。同工具、项目、任务和阶段的提交成功或明确跳过会关闭预期。跳过仅更新 `last_skipped`，不算入队。满 900 秒仍未关闭计入 `overdue`。未登记的任务无法检测漏提。普通问答无需登记。

`ww doctor --agents --proposal p_…` 只筛选指定候选的跨工具读取回执，参数换成完整候选 ID。核对发送方、读取方、版本和时间。单次从头返回全部正文记为 `full`，分页只记 `partial`，不能据此推断模型理解、审批或远端同步。预期和读取回执分别最多保留 128 条，存于本机 Workspace，记录失败不会中断业务请求。

## 外部附件

用 `ww link-asset asset_demo "$FILE"` 将源文件与不透明 ID 绑定。共享说明卡只写 `asset_demo` 和经审核的摘要。映射存于本机 Workspace/links，首次绑定时创建。原件必须为库外普通文件，不接受符号链接和硬链接。

- `ww check-asset asset_demo` 返回 ok、missing、mismatch 或 unmapped。仅 ok 表示与本机登记的 SHA-256 相同，不保证内容真实。未映射、丢失或变动时不能声称原件已核实。
- 文件移动后使用 `ww link-asset asset_demo "$NEWFILE" --replace`。摘要不符时不能重新绑定，应另建 ID 并复核引用。换机需要在本机重新登记。

## 加密备份与隔离恢复

先准备外部 RSA 公钥证书（PEM）及分开保管的解密私钥。执行 `ww backup "$CERT"`。使用 [Git bundle](https://git-scm.com/docs/git-bundle) 导出已核验主线和活跃工具分支，通过管道直接交给 [OpenSSL CMS](https://docs.openssl.org/3.5/man1/openssl-cms/) 的 AES-256-GCM 加密，结果在 Backups 中。依赖支持 CMS AES-GCM 的 OpenSSL，系统自带 LibreSSL 可能不兼容。加密失败不会回退到明文。指定 `ww schedule --leader --recipient "$CERT"` 可在每次日结窗口运行一次备份。请另存至独立介质并定期试恢复。

备份包括 Git 历史中曾存在的共享内容，不含 Private、设备私钥、登录授权、原件、待投递队列、暂存批次、索引和使用记录。请分别保护私库、未发布资料和恢复密钥。解密前只在隔离的受保护目录操作，确认密钥与证书属于本人。以下命令要求新建空目录，命令间成功才继续。

```sh
umask 077
mkdir "$RESTORE" &&
openssl cms -decrypt -binary -inform DER -in "$BACKUP" -recip "$CERT" \
  -inkey "$KEY" -out "$RESTORE/recovered.bundle" &&
git clone --bare "$RESTORE/recovered.bundle" "$RESTORE/archive.git" &&
git -C "$RESTORE/archive.git" fsck --full &&
git -C "$RESTORE/archive.git" rev-parse refs/heads/main
```

解密失败时不要使用可能残留的部分明文。日常定期验真可直接运行 `ww verify-backup "$BACKUP" --key "$KEY"`（可选 `--cert "$CERT"`），该命令在隔离临时目录内完成 OpenSSL CMS 解密与 `git bundle verify`，输出可恢复状态与 refs 摘要并在退出时彻底清理明文临时目录。恢复目录应保持离线，核对独立保存的本人公钥、最新主线提交、设备授权和撤回记录，再通过正常设备接入流程使用。旧备份不应覆盖当前仓库，不能替代最新的撤回清单。

## 只读全链路体检

运行 `ww doctor`（支持 `--socket "$RUN/w.sock"` 与 `--json`）执行严格只读体检，不修改记忆库、不重建索引、不写入宿主配置、不读取 `Private/` 或打印密钥与正文：

- 汇总 Python 3.11+、SQLite FTS5 trigram、Git、OpenSSH 与 OpenSSL 3+ 工具链状态；
- 检查库目录、`Brain`、`Workspace` 权限与符号链接边界；
- 检查 `Brain` 仓库完整性、残留 `.git/*.lock` 锁文件、当前 `main` 状态与 24 小时同步窗口余量；
- 只读核验 SQLite 索引 schema 版本与 `PRAGMA quick_check(1)` 完整性；
- 仅统计活跃/过期本地授权与已登记项目目录存在/缺失数量，并可选对 broker socket 做轻量探活；
- 复用 `upgrade-hosts --dry-run` 只读汇总宿主配置漂移并输出修复建议。

### 比较体检与预演同步

源码版 `ww doctor --snapshot` 保留版本、检查状态和选定计数，去掉时间、路径、详情和建议。可比较两次 `digest`，发生变化时用完整 `ww doctor` 定位原因。相同摘要只表示这些字段一致。

`ww sync-plan` 比较记忆库本地分支与最近保留的 `refs/whyweft/in/`，不会刷新远端、写缓存、签署或合并。它只检查提交关系与提案文件的对象标识。快照可能过时或缺失，`suspected_rollback` 是复核提示。工具分支的 `duplicate` 指同 ID 同内容，`conflict` 指同 ID 不同内容。主线分歧、祖先关系未知、旧代提示均需人工核实。预演没有执行入口，不能代替签名和权限验证。

## 离线核对选定版本

源码版 `export-bundle` 只供本人使用。把要分享的版本另存为库外 JSON 数组，按 ID 升序列出 1 至 100 个同范围条目。示例使用合成 ID。

~~~json
[{"id":"d17","revision":2},{"id":"d18","revision":1,"summary":"仅适用于单次付款。"}]
~~~

~~~sh
ww export-bundle --scope orders --selection selection.json --out orders.json
ww verify-bundle orders.json
ww verify-bundle orders.json --expected "$DIGEST"
~~~

导出核对当前已签主线、选定版本、依赖和相关审批证据。使用普通文件和真实目录，选择文件与输出都放在库外。输出要求文件系统支持硬链接，权限为 0600，目标已存在时拒绝覆盖。选择文件和知识包分别限制在 64 KiB。

正文、附件和来源不会随包传递。`summary` 是本人专门撰写的可选摘要，最多 240 个 UTF-8 字节。它未作为原卡正文签署。分享前请人工复核范围名、ID 和摘要，敏感信息过滤无法保证匿名。验证无需记忆库或签名权限。只确认文件内部一致时，`self_consistent` 为 true，`matched` 为空。通过独立可信渠道取得导出时的摘要并传入 `--expected`，匹配后 `matched` 才为 true。摘要不符则命令失败。离线检查无法确定作者、原文真实性或后续撤回状态，也不会挂载、导入或执行包内内容。

## 本机轻量主动提醒

运行 `ww alert [--notify] [--cooldown-hours 4]` 可执行严格只读检测，仅聚合四项纯整数计数（`grants_expiring_24h`、`milestones_overdue`、`pending_conflicts`、`cards_due_review`），绝不读取或拼接任何卡片标题、正文、路径或凭证 ID：

- 四项全为 0 时静默返回 `{"alert": false, "notified": false, "counts": {...}}`；
- 存在非零项时将脱敏计数指纹落盘至 `Workspace/alert-state.json`，相同指纹在冷却窗口内（默认 4 小时）自动抑制重复提醒；指纹变化或超过冷却窗口后重新触发；
- 仅当显式传入 `--notify` 且运行在 macOS 时，通过 `/usr/bin/osascript` 参数化 `argv` 传参发送纯计数中文提醒，亦可搭配 `ww tick --notify` 或 `ww schedule --notify` 按需启用。

## 本机记忆目录

运行 `ww daily` 时会在数据目录根部生成 记忆目录.md，按全局和项目链接到正式 Markdown。仅本人本地可见，未包含私库、画像、提案或摘要正文。索引保留待复核的有效状态卡片，实际可读性以实时检索为准。程序生成的目录会在日结刷新，个人笔记请另存。

### 本人签署密钥无法使用时

先检查本人设备和离线备份。仍有旧身份可用时优先保留原库。忘记口令且无法解锁时，`recover-owner` 可在**全新目录**建立独立副本。它不会重设旧口令，也不能证明新密钥持有人就是原签署人。请本人核对独立保存的旧提交、原签名公钥、新公钥指纹和目标目录。其他设备必须另外确认新信任起点。

1. 在库外准备单独的 OpenSSH Ed25519 密钥，设置强口令，将加密密钥文件和口令分开备份。不得复用设备密钥。新设备名称必须未曾使用。
2. 运行预览，核对 `source_main`、`cards`、`decisions` 和 `new_fingerprint`。仅在本人确认后，将本次返回的完整 `review` 传给第二条命令。以下变量分别指向原库、新目录、新私钥及确认的摘要。

```sh
python3 -m whyweft --home "$OLD" recover-owner "$NEW" --new-key "$NEW_KEY" --device recovered-mac
python3 -m whyweft --home "$OLD" recover-owner "$NEW" --new-key "$NEW_KEY" --device recovered-mac --apply "$REVIEW"
```

恢复会核对本地主线的分段签名、当前提案分支和原始证据。旧版本保留原签名，旧设备仅能验证截至恢复时的历史。新身份签署独立副本的设备授权变更。原库、私人目录、工具凭证、未落盘队列和远端设置不会迁入新工作区。未落盘提案会阻止恢复。原库及其备份须继续保留。

恢复完成后先在新库核对 `status`。新提交改变了版本基线，原有待签计划必须重新预览。日常签署切换需要单独配置新库和本人密钥。首次同步使用新的空私有远端。其他设备须重新授权，使用 `join --recovered` 并通过独立渠道核对新公钥与最新完整提交。普通 `join` 保留原有单一签署人校验。
