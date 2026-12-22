# 本机历史补录

用户明确要求后执行。此流程读取历史并写 AI Log，不恢复、启动、归档或发送消息给原对话，不执行历史命令。不要用旁支代理自动分工。

## 清点与分批读取

1. 若有 `list_projects`，先同步最新项目列表。
2. 运行 `python3 <技能目录>/scripts/history.py inventory`。从本机只读状态数据库与 `sessions/`、`archived_sessions/` 的全部持久化记录建立联合清单；包括普通列表之外的历史和归档。清单写入 AI 专区 `_state/backfill.json`，原记录保持只读。来源文件变化时相应任务重新进入待处理，其余保留续跑状态。
3. `history.py next --limit 3` 取下一小批；明确指定对话时按指定 ID 处理，不把一次点名补录扩为全量。
4. 对每个任务调用 `history.py page --thread <ID> --max-chars 18000`，按返回的 `next_cursor` 用 `--cursor <值>` 继续直到空。被拆分的长消息根据 `origin_thread_id / source_record_offset / text_offset` 拼接；不能把截取的一页当作完整历史。

分页结果只含用户消息、公开进展／成果和任务结束事件。工具命令、内部推理和开发者指令不进入摘要输入。派生对话按明确的原始字节边界读取继承背景，`origin_thread_id` 区分祖先与本对话；继承部分提供理解背景，不重复生成祖先任务条目。旧式派生文件按创建时间标记继承部分。

## 总结、写入与续跑

- 按本对话实际轮次（`turn_id`）整理有实质内容的阶段。通常每个已经交付的轮次用一条 `result`；中断或只有进展的轮次用明确的 `progress:<阶段名>`／`blocked:<阻塞名>`。每轮只记新增决定、结果和必要背景，省略无实质变化的重复请求与状态。保留科学条件、实际结果和更正顺序，避免整段复制用户消息、计划和回复。按记录约定精简后，原条目标识仍用于续跑去重。
- 原工作时间取该轮可见进展或交付消息的时间。`source.thread_id` 使用拥有该轮次的对话 ID；纯继承背景不重新写入派生对话。
- 用 `ai_log.py append` 写入，每个条目读回成功后保存返回的 `entry_id`。正在处理大对话时可在读完一段明确完整的轮次后先写其成果，读取游标继续前进；续跑时已保存条目仍由同一身份去重。
- 完整读完且无来源警告后，`history.py mark --thread <ID> --status written --entry-id <已验证ID>`；有多条时重复 `--entry-id`。没有实质工作且已读完的，标 `skipped --note <实际原因>`。来源缺失用 `missing`，读取失败用 `failed`，只能保存部分内容用 `partial`；后三种必须说明实际缺口。
- 完成一批、用户暂停或本轮必须停止时，运行 `history.py report`，生成 `历史补录覆盖报告.md` 和 `_state/backfill-coverage.json`。报告成功、跳过、失败、缺失、部分完成和剩余待处理的数量，返回对应文件链接；不能把尚有 pending／partial／failed／missing 的报告说成全部完成。
- 再次调用补录全部时重新清点并使用已有清单继续。已确认成功的条目不重复。失败任务重试时按明确 ID 分页读取，再重新 `mark`。

## 宿主分页读取的备用入口

若本机源格式不受支持、派生边界缺失或源文件读取报错，可用可用的宿主 `read_thread(threadId, turnLimit, cursor)` 读取全部页。缩短返回内容时必须明确是否截断，不能拿预览作为完整材料；在 `functions.exec` 中只输出所需用户消息、公开进展／成果和分页信息，过滤 reasoning 和大段命令。

确实读完后，保留每一页的游标链作为 JSON 数组：

```json
[
  {"thread_id":"原ID","cursor":null,"next_cursor":"下一页游标","has_more":true},
  {"thread_id":"原ID","cursor":"下一页游标","next_cursor":null,"has_more":false}
]
```

用 `history.py read-proof --thread <ID> --input <证明文件>` 验证完整链，再总结并写入。已有来源警告需要保留说明；备用读取未能恢复缺口时仍标 partial／failed／missing。

官方读取接口也有 [thread/list、thread/read 和历史分页说明](https://learn.chatgpt.com/docs/app-server#threads)。本机脚本不依赖启动额外代理或模型调用，适用于当前安装的分页历史存储。
