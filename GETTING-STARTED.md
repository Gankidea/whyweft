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
| 记忆 | 首次运行 `ww library` 后生成的本机阅读副本和原件迁移预览，按需建立分组 |
| Private | 本人私密资料，不进入共享检索、自动汇总或 Git |
| Workspace | 本机签名设备、授权、候选队列、导入检查点、身份建议、附件映射、检索索引和使用记录 |
| Backups | 显式配置后的加密共享库备份 |

新库的 Brain/README.md 集中列出分类与子类，首次保存时建立分组目录。旧库继续支持原路径，迁移见[整理旧目录](MAINTENANCE.md#整理旧目录)。宿主入口只给出取用步骤。不要直接把整个 Brain 交给工具。项目使用稳定 ASCII 标识，路径和目录名不授予权限。global 代表明确允许全部项目使用的正式知识。

## 2　本人创建、查看、编辑与撤回

下例在库外准备一张合成决策卡。命令只在本人终端执行，CLI 直接访问本人数据，Agent 必须通过受限客户端接入。

~~~sh
DRAFT="$(mktemp -d)"
cat > "$DRAFT/decision.json" <<'JSON'
{"title":"回调去重方式","body":"每单只付款一次，因此暂按订单号去重。分批付款时重新评估。","scope":"orders","category":"03","section":"技术决策","subject":"payment/dedup","tier":"medium","sources":["spec4"]}
JSON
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
