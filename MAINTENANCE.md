# 本人维护手册

[回到 Whyweft](README.md) · [建库与审核](GETTING-STARTED.md) · [接入助手](AGENT-GUIDE.md) · [远端同步](SYNC.md) · [验收记录](VERIFICATION.md)

下文用 `ww` 代表在 Whyweft 源码目录执行 `python3 -m whyweft --home "$VAULT"`。所有命令均在受保护的本人环境运行，只使用已初始化的库。不要向 Agent 暴露主目录或解密密钥。

## 对账与调度

- `ww daily` 立即重算本机日结。打开 `00_收件箱/YYYY-MM-DD_日结.md`，用 `ww review --show` 查看对应提案，确认后单独审核；遇到隔离或冲突提案时可用 `ww review --explain`（可配合 `--show`）查看阻塞目标版本、失效依赖与下一步处理建议。开放的首次导入批次会列出本机候选数量。报告只列当前状态、工具、阶段、来源数、ID 等，不复制原始对话或改动主线。
- `ww tick` 执行一次同步。指定**一台**设备运行 `ww tick --leader`。每到北京时间 23:30 后的第一次检查会执行日结。首次启动或睡眠数天后，合并未处理小结并按实际运行日期出一份报告，不补造历史日记。当天重复运行 `daily` 会更新同一份报告，覆盖迟到事件。写完报告才推进检查点，写入中断可重试。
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

## 外部附件

用 `ww link-asset asset_demo "$FILE"` 将源文件与不透明 ID 绑定。共享说明卡只写 `asset_demo` 和经审核的摘要。映射存于本机 Workspace/links。原件必须为库外普通文件，不接受符号链接和硬链接。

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

## 本机记忆目录

运行 `ww daily` 时会在数据目录根部生成 记忆目录.md，按全局和项目链接到正式 Markdown。仅本人本地可见，未包含私库、画像、提案或摘要正文。索引保留待复核的有效状态卡片，实际可读性以实时检索为准。程序生成的目录会在日结刷新，个人笔记请另存。
