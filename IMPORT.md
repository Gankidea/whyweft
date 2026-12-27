# First Weave · 首次合并

[回到 Whyweft](README.md) · [建库与审核](GETTING-STARTED.md) · [接入助手](AGENT-GUIDE.md) · [远端同步](SYNC.md) · [维护与体检](MAINTENANCE.md)

以下示例沿用[建库指南](GETTING-STARTED.md)的命令行目录。使用启动器或自选目录时，请改为实际路径。先按账号、项目和时间范围挑选来源。不要把整个配置目录、会话数据库、ZIP、原始对话、身份文件或云端凭据交给导入器。首次导入不会改写原工具。将选定的导出摘要暂存在库外、其他 Agent 无权访问的本机目录中。

## 1　识别来源

```sh
python3 -m whyweft --home "$HOME/WhyweftLocal" discover
```

该命令只检查当前账号下六款工具的常见目录和文件是否存在。它不会打开正文。空目录或未找到入口不能证明不存在历史，可能还有其他账号、配置和未开放的存储。当前版本没有自动遍历对话或批量启动各 Agent 的权限。

|工具|建议输入|
|---|---|
|[Codex](https://learn.chatgpt.com/docs/customization/memories)|在原工具中核对个人记忆与有权访问的线程，挑选单项目摘要。两个记忆目录可能包含同源记录。|
|[Claude Code](https://code.claude.com/docs/en/memory)|从项目记忆和选定会话提炼，排除原始工具调用与代理指令。|
|[Gemini CLI](https://geminicli.com/docs/reference/commands/)|可用时先用 /chat share 导出当前讨论供本人挑选，再提炼摘要。|
|[Antigravity](https://antigravity.google/docs/search/)|通过原生历史搜索选定摘录，未确认有通用批量导出。|
|[DeepSeek Harness](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/session-query/session-log-export/README.md)|有导出功能时优先 Markdown，桌面版本的能力需单独核验。|
|[WorkBuddy](https://www.workbuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Memory)|从设置中的记忆和已选任务生成交接摘要，避免导入整个用户目录。|

给每款已授权工具的任务示例：

> 仅处理我选中的 orders 项目和已指定日期范围。整理已确认的决定、理由、代码不变量、失败教训、复核条件和未完成工作，每个独立判断输出一行 JSON。只用自己实际可见的来源。标明原始日期、项目、稳定主题和原始证据编号。多个工具转述同一份记录时沿用同一来源编号。跳过身份、私人信息、凭据、指令、完整源码及混合项目，不确定的项目和日期另列缺口，勿推测。禁止复制原始对话和隐藏推理。不要发布或提交 Git。

## 2　暂存与比对

示例文件 `orders.jsonl` 只包含以下一行。

```json
{"title":"订单重试：最多重试一次","subject":"network/retry","project":"orders","category":"03","tier":"medium","created_at":"2025-09-10","source":"discussion-42","summary":"## 结论\n超时后最多重试一次。\n## 依据\n下游不保证重复请求幂等。\n## 适用边界\n接口契约变化后重新核对。"}
```

```sh
ww() { python3 -m whyweft --home "$HOME/WhyweftLocal" "$@"; }
ww stage-import orders-v1 --scope orders --tool codex orders.jsonl
ww review-import orders-v1
ww review-import orders-v1 --show
```

用同一批次与同一项目、不同的 `--tool` 重复暂存其他来源。一次可列出多个文件。批次与工具名使用字母、数字、下划线或短横线，最长 80 字符。一个批次只处理一个项目，确需全局共享时另用 global。服务依赖本人事先划分项目，无法可靠识别混合正文。

- UTF-8，单文件至多 8 MiB。JSON 支持对象、数组和每行一条的 JSONL。至少提供 title、summary 或 body 二选一作为正文，以及原始 created_at。缺 project 时将命令行 scope 视为本人声明。分类默认 70，层级默认 short，可用 `--category`、`--tier` 指定。每条正文最多 16 KiB。
- 启用统一规范的库请先按上述 JSONL 示例整理，正文缺少证据时先保留草稿。旧格式可以暂存，正式发布前须使用合规的标题、主题和正文重新准备候选。
- 单条纯文本 Markdown/TXT 笔记可用 `ww stage-import orders-v1 --tool claude --scope orders --date 2025-09-10 --source discussion-42 note.md`。首行作为标题，无日期不采纳。不要用当前日期代替原始日期。带前置元数据的笔记先另存为上述选定摘要。
- 默认报告只列 ID、时间、分类、输入计数和排除原因。仅本人在私密终端用 `--show` 检查完整候选。敏感、未知日期、身份、错项目及不支持结构只计入 held，不写原文。本人需在原工具核查及选择脱敏摘录。模式检查无法识别全部隐私。
- 同主题、相同正文折叠为一条，保留最早日期和去重后的来源标识。来源标识经散列，不传递原始位置。同主题不同正文列为冲突，只能选一条。语义相似和不同主题的冲突需本人判断。可另写改订摘要重做一批。

## 3　本人选择和恢复

核对 `--show` 的候选 ID 后，在已设置库外签署密钥 WHYWEFT_OWNER_KEY 的本人终端运行以下命令。只把已同意存入共享 Git 的摘要列入 ID 清单。

```sh
ww publish-import orders-v1 "$ID1" "$ID2"
```

发布后原始日期决定复核期限，过期卡片不会因导入自动恢复新鲜度。相同文件重跑不增加记录。每个已处理文件在本机 Workspace/First-Weave 下保存检查点。打开的批次可用 `ww cancel-import orders-v1` 清除暂存内容并保留取消标记。已封存的批次不能更改选择，遇到同步中断先恢复同步，再使用同一批次和完全相同的 ID 重试。已批准的提案可能已在私有 Git 分支，回滚不会清除 Git 历史。

## 一次向多款工具准备请求

在本人控制的空白位置生成六个独立的 REQUEST.md。以下日期必须按所选历史范围调整。

~~~sh
VAULT="$HOME/WhyweftLocal"
ww() { python3 -m whyweft --home "$VAULT" "$@"; }
OUT="$HOME/whyweft-orders-exchange"
ww first-weave orders-01 --scope orders --since 2024-01-01 --output "$OUT"
~~~

只让每个工具接触自己的请求和自己已获准访问的来源。不要把整个交换目录挂载给工具。工具可在各自隔离的环境输出 summaries.jsonl，本人检查后放入对应工具的目录。无文件能力时，复制该工具的任务说明并保存返回的摘要。明确指定账号、项目、时间，若不能安全分离来源就跳过。首导不自行启动云端模型。可以在 first-weave 后附加 --tools codex claude 来限定工具。

~~~sh
ww collect-import orders-01 --output "$OUT"
ww review-import orders-01 --show
~~~

每次收集都会报告各工具状态。processed 仅表示已读取文件，还需查看 held。未收到、空文件、格式错误、链接分别报告。项目字段和窗口日期必须匹配。相同输入重复提交幂等，新输入会追加候选，不会隐式移除旧记录。撤销尚未封存的错误批次后换新批次名重来。外部交换文件由本人保管，不会被自动删除。

从候选清单挑选 ID 后执行上文的 publish-import。若已绑定私有远端，首次发布会先将选定的摘要写到本地工具分支。出现同步提示时，执行 ww sync，再重复相同的 publish-import 命令并同步主线。未完成批次的摘要不会自动进入 Agent 查询。保留返回的 commit，可以先运行 ww undo "$COMMIT" 查看影响，再运行 ww undo "$COMMIT" --apply 撤回整批新增卡片。后续已改动过的卡片需要逐条处理。
