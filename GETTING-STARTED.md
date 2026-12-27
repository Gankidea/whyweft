# 本人建库与审核

[回到 Whyweft](README.md) · [首次合并](IMPORT.md) · [接入助手](AGENT-GUIDE.md) · [远端同步](SYNC.md) · [维护与体检](MAINTENANCE.md) · [验收记录](VERIFICATION.md)

## 1　初始化本人库

开发和实测环境为 macOS、Python 3.14、SQLite 3.53、Git 2.54、OpenSSH。程序不需要 pip 安装。需 Python 3.11+ 及支持 FTS5 trigram 的 SQLite、支持 SSH 签名和 SHA-1 仓库的 Git、支持 ssh-keygen -Y 的 OpenSSH。加密备份另需兼容 AES-GCM 的 OpenSSL 3。

**先选存储边界。** 源码可单独保存。实际数据使用独立空目录，不要放在源码、其他项目或自动同步目录里。若 Documents 开启了 iCloud、公司云盘等同步，改用下面的命令行方式，选择独立本机位置。Private 仅由目录权限保护，程序不会自动加密它。涉及私密原件时使用本人独占的加密卷或隔离账号。不要让拥有任意本机文件访问权限的 Agent 进入该账号。明文私钥、密码、验证码不存入卡片。

已有 ~/WhyweftLocal/Workspace/vcs/state.json 时，启动器和未指定 --home 的 CLI 优先使用 ~/WhyweftLocal。首次双击启动器的选项 2 默认使用 ~/Documents/Whyweft 及 ~/.ssh/whyweft-owner。也可以从当前源码目录执行下列命令，选用其他路径。请设置签名口令，备份密钥及公钥。不要覆盖已有密钥。

~~~sh
umask 077
export VAULT="$HOME/WhyweftLocal"
export WHYWEFT_OWNER_KEY="$HOME/.ssh/whyweft-owner"
mkdir -p "$HOME/.ssh"
test -e "$WHYWEFT_OWNER_KEY" || ssh-keygen -t ed25519 -C whyweft-owner -f "$WHYWEFT_OWNER_KEY"
ww() { python3 -m whyweft --home "$VAULT" "$@"; }
ww init --device mac
ww status
~~~

以上 ww 函数仅在当前终端有效。执行示例前先确认 ww status 返回预期的主线提交。使用启动器初始化时将 VAULT 改为对应位置。签署在本人终端进行，口令通过系统终端或已配置的安全签名环境处理。后台任务不需要本人私钥。机器隔离及签名解锁策略由本人管理。

| 目录 | 内容及生命周期 |
|---|---|
| 00_收件箱 | 本人日结报告 |
| Brain | 唯一的 Git 工作树。普通卡片按决策、计划、方法、知识、记录分组。身份、系统、归档和附件单独管理 |
| 记忆目录.md | 日结生成的导航文件，直接链接原件。旧版重复副本见[退役说明](MAINTENANCE.md#整理旧目录) |
| Private | 本人私密资料，不进入共享检索、自动汇总或 Git |
| Workspace | 本机签名设备、授权、候选队列、导入检查点、身份建议、附件映射、检索索引和使用记录 |
| Backups | 显式配置后的加密共享库备份 |

新库的 Brain/README.md 集中列出分类与子类，首次保存时建立分组目录。旧库继续支持原路径，迁移见[整理旧目录](MAINTENANCE.md#整理旧目录)。宿主入口只给出取用步骤。不要直接把整个 Brain 交给工具。项目使用稳定 ASCII 标识，路径和目录名不授予权限。global 代表明确允许全部项目使用的正式知识。

## 2　本人创建、查看、编辑与撤回

下例在库外准备一张合成决策卡。命令只在本人终端执行，CLI 直接访问本人数据，Agent 必须通过受限客户端接入。

~~~sh
DRAFT="$(mktemp -d)"
cat > "$DRAFT/decision.json" <<'JSON'
{"title":"回调去重：按订单号判断重复","body":"## 结论\n按订单号去重。\n## 依据\n规范 spec4 规定每单只付款一次。\n## 适用边界\n支持分批付款时重新评估。","scope":"orders","category":"03","section":"技术决策","subject":"payment/dedup","tier":"medium","sources":["spec4"]}
JSON
ww normalize-cards --check-draft "$DRAFT/decision.json"
ww create d17 --file "$DRAFT/decision.json"
ww show d17
ww call claude orders search <<'JSON'
{"text":"去重","category":"03"}
JSON
~~~

每次签署都返回主线提交号。复制任一卡片的 Markdown 文件到库外，在编辑器里修改正文或可编辑字段，然后执行 ww edit d17 --file "$DRAFT/副本.md"。也可提供只列变更字段的 JSON。保留头部的原始 ID、版本等受保护字段。旧版副本将被拒绝。受管目录有未签署的改动时程序暂停读取与签署，先将草稿另存并恢复受管文件。找回历史请用新提交，避免重写 Git 历史。

~~~sh
ww withdraw d17
ww restore d17 "$EARLIER_COMMIT"
ww reindex
~~~

restore 使用当前主线上的完整 40 位旧提交号，恢复成更高版本。先确认旧内容仍正确，依赖旧版本的文件必须重新核实。整批新增可用 undo 查看影响并撤回。身份单独用 ww profile intro --file "$DRAFT/intro.txt" 录入允许共享的简短文字。只有通过 --profile intro 发放的凭证能读取该字段。ww hide-profile intro 会使其停止投递，旧 Git 提交仍留存。

## 3　日常审核

- 先运行 ww review，按需使用 ww review --scope orders --show 查看原始提案；遇到隔离或冲突提案时加 `--explain` 查看阻塞原因与建议。日报由 ww daily 生成。
- 已绑定远端时先执行 ww sync。确认后用 ww approve "$EVENT_ID" 采纳，或加 --file 修订字段的 JSON。明确否决用 ww reject "$EVENT_ID"。未决定的条目保留。签署后再同步。
- 同一任务和主题的交接在开场简报折叠，所有未处置事件都能在审核箱复查。派生提案先核实上游。针对旧版卡片的更新必须重新提交。被否决的主题或不确定的衍生关系会隔离，出现独立新证据时由本人审阅后另建记录。
- 记录按 short、medium、long 分别在 7、45、180 天复查。硬截止及到期记录不进入默认结果。自动展示和反复打开不算有效使用。使用、检索缓存和临时队列不跨设备。检索与有效期按 UTC 日期，日结按北京时间。
- 自动轮询、真实 Git 远端、个人历史、MCP 客户端和其他工具配置均需本人单独启用。云端宿主可能把接收的片段发往服务端，签发凭证前确认允许的范围。

## 4　独立个人库（handoff 开发版）

[按类别授权、逐篇整理和复核个人记忆](PERSONAL.md)

个人库与工程库使用两个独立的库根、Git 历史、索引、队列、套接字和授权。现有 `Private/` 保持隔离，不扫描、不自动导入。先由本人摘出可以分享的事实，删除姓名、证件号、账号、口令、私钥及原始病历等敏感信息。使用独立系统账号或加密存储限制原始文件访问，同账号程序不受 MCP 边界保护。

在本人终端选择空目录，设置库外签名密钥。个人库不要放在工程库、项目或自动同步目录内。示例只授予一小时的偏好读取权限。

~~~sh
umask 077
PERSONAL="$HOME/WhyweftPersonal"
RUN_PERSONAL="$HOME/.whyweft-personal"
mkdir -m 700 "$RUN_PERSONAL"
wp() { python3 -m whyweft --home "$PERSONAL" "$@"; }
wp init --personal --device personal
wp serve --socket "$RUN_PERSONAL/p.sock" &
wp grant codex preferences --personal read --hours 1 --socket "$RUN_PERSONAL/p.sock" --credential "$RUN_PERSONAL/preferences.key"
~~~

每份凭证只选一类，分别为 `background` 背景、`preferences` 偏好、`health` 健康、`ideas` 私人思考。按最小权限选择 `read`、`propose` 或 `both`，使用独立凭证文件。仅在受信任会话配置返回的 `whyweft-personal`。不绑定项目，不随普通 `open` 返回。切换权限时先 `wp revoke-grant <授权ID>`，再重新授权。

- 本人用 `wp create note --template` 准备草稿，草稿的 scope 默认为空，必须显式填入授权类别，另选稳定的主题如 `writing/summary`。按上例检查并签署。
- 在本人明确要求时用 `personal_search({"area":"preferences","text":"摘要"})`，再用 `personal_read` 传入同一 area、id 和 revision。只可见该类已签署且当前有效的内容。
- `personal_propose` 需要 area、task、stage、subject、title、body。只提议的凭证不能读或指定修订目标。双权限凭证可提供 target 和 base。本人在个人库用 `wp review --show` 核对并以 `wp approve` 或 `wp reject` 签署。普通项目凭证不能调用个人接口。
- 个人库 CLI 禁止配置远端、通用导出及自动接入宿主。已经返回给模型的内容无法通过撤销授权收回。不要把个人域材料复制到工程项目、公开文档或全局卡。
