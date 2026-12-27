# 独立个人记忆库

个人库默认关闭。先决定一条信息能否交给协作工具。只有本人确认可以分享的摘要才进入这个库。原始证件、密码、私钥、账号、完整病历和未脱敏日记都留在隔离存储中。`Private/` 不会被扫描、重写或导入。

**个人库不会自动出现在工程库的面板、Muse、普通 MCP 或全局索引中。** 工具按类别取得访问权。同一类别中的全部有效卡都可能被这个工具检索。需要逐卡隔离时，不要把可见范围不同的资料放在同一授权类别。MCP 授权无法阻止同一个系统账号下的其他进程访问明文文件，也无法撤回已经传给模型的内容。

## 1　选择类别

| 内容 | scope 或 area | subject 示例 | 建议保留 |
| --- | --- | --- | --- |
| 个人背景 | `background` | `experience/tools` | 实际经验、熟悉程度、最近确认时间 |
| 沟通偏好 | `preferences` | `writing/summary` | 默认偏好及例外 |
| 个人目标 | `ideas` | `learning/goal` | 目标、里程碑、复核条件 |
| 工作习惯 | `preferences` | `workflow/weekly-review` | 触发条件、做法、停止条件 |
| 健康相关 | `health` | `routine/breaks` | 本人明确允许分享的生活安排 |

只有四个授权类别。个人目标与私人想法共用 `ideas`，工作习惯与沟通偏好共用 `preferences`。没有单独的 `goals` 或 `habits` 权限。身份画像字段仍由本人独立维护。

## 2　初始化与授权

在可信的本人环境中按[独立个人库指南](GETTING-STARTED.md#4独立个人库handoff-开发版)设置库外的签署密钥、独立库根和套接字。已初始化的库不要重复初始化。以下示例假设当前目录可以导入 Whyweft，个人库及其 broker 已由本人启动。

~~~sh
umask 077
PERSONAL="$HOME/WhyweftPersonal"
RUN_PERSONAL="$HOME/.whyweft-personal"
wp() { python3 -m whyweft --home "$PERSONAL" "$@"; }
wp status
wp grant codex preferences --personal propose --hours 1 \
  --socket "$RUN_PERSONAL/p.sock" --credential "$RUN_PERSONAL/preferences-propose.key"
~~~

每个工具、每个类别使用独立凭证路径。授权返回的 `whyweft-personal` 仅在受信任会话中启用。不要把授权返回值、凭证或正文交给公共仓库、其他工具或外部服务。无需读取旧内容时选 `propose`，只允许新增提案。只读选 `read`，需同时读取和提议修订时才选 `both`。权限过期或撤销后必须重新授权。个人端不用普通的 `open` 和 `client check`。

## 3　逐篇整理

先为每篇原件写一句经本人确认的事实。把推测、重复和暂时状态删出摘要，给有时效的事实标明复核时间。无依据的空文件留空，不虚构背景。按稳定的 `subject` 复用同一张卡，冲突时标明时间与适用范围。检索结果自动显示类别前缀，草稿标题不要手写前缀。

以下四条是**虚构示例**，不能当成真实画像。选一条，将单个对象写入库外草稿，按实际情况替换全部事实。对象外层的键仅是示例名称。

~~~json
{
  "background": {
    "scope": "background",
    "category": "03",
    "subject": "experience/tools",
    "title": "数据整理：熟悉表格筛选和透视表",
    "body": "## 结论\n可以直接说明表格筛选和透视表的操作。\n\n## 依据\n本人已独立完成一次月度统计，并确认掌握基础操作。\n\n## 适用边界\n涉及脚本或数据库时先核对经验，不推定熟悉。"
  },
  "preferences": {
    "scope": "preferences",
    "category": "03",
    "subject": "writing/summary",
    "title": "进度汇报：先写结果再列待办",
    "body": "## 结论\n进度汇报先说明结果，然后列出待办事项。\n\n## 依据\n本人在团队复盘中明确选择该顺序。\n\n## 适用边界\n只适用于内部简报，正式报告沿用约定格式。"
  },
  "goals": {
    "scope": "ideas",
    "category": "03",
    "subject": "learning/goal",
    "title": "学习目标：本月完成两篇读书笔记",
    "body": "## 结论\n本月计划整理两篇读书笔记，每篇提炼一个实践问题。\n\n## 依据\n本人本月初选定了两篇材料。\n\n## 适用边界\n仅限本月，月底复核进度并决定是否延续。"
  },
  "habits": {
    "scope": "preferences",
    "category": "03",
    "subject": "workflow/weekly-review",
    "title": "每周复盘：先对照上周目标",
    "body": "## 结论\n每周复盘先对照上周目标，再安排下周计划。\n\n## 依据\n本人连续两周试用后确认继续采用。\n\n## 适用边界\n休假周跳过，恢复工作后再复核。"
  }
}
~~~

## 4　提案、签署与验证

- 具有读权限的工具在本人提出具体需求时调用 `personal_search`，传入 `area` 和非空 `text`，再以相同 `area`、返回的 `id` 和整数 `revision` 调用 `personal_read`。只返回当前有效、已签署的卡片。
- 具有提案权限的工具调用 `personal_propose`，填写 `area`、`task`、`stage`、`subject`、`title`、`body`。修订还须具备双权限，填写原卡 `target` 与当前版本 `base`。不传 `scope`、`category` 或项目参数。只有 `queued` 或 `duplicate` 为真才表示已有记录，不能据此报告生效。
- 本人运行 `wp review --scope preferences --show --explain`，核对来源、内容与范围。确认后执行 `wp approve "$EVENT_ID"`，不采纳时执行 `wp reject "$EVENT_ID"`。审核前的提案不进入工具的正式读取结果。
- 本人用 `wp show "$CARD_ID"` 检查版本和状态，再从授权的个人接口读回。不要把个人库交给工程库的同步或签署批次。

## 5　本人修订、降级与撤权

下列命令按需单独执行。草稿路径必须在库外，且不能覆盖已有文件。改完草稿后先核对差异。

~~~sh
wp edit "$CARD_ID" --template "$RUN_PERSONAL/revision.json"
# 本人编辑并确认草稿后
wp edit "$CARD_ID" --file "$RUN_PERSONAL/revision.json"
~~~

失去时效的卡先预览下游影响，再由本人决定是否签署降级。单卡降级不使用批量 `--apply` 参数。

~~~sh
wp demote "$CARD_ID" --reason "原有条件已经结束" --preview
# 确认影响范围后
wp demote "$CARD_ID" --reason "原有条件已经结束"
~~~

降级后，个人接口无法再读取这张卡。历史版本仍在签名库中。重新确认有效后，本人可用 `wp restore "$CARD_ID"` 创建新的活跃版本。结束协作时执行 `wp revoke-grant "$GRANT_ID"`，移除对应的个人工具注册。撤销授权与删除历史是两件事。
