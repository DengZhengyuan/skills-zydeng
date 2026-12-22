# AI Log 记录约定

## 正文与必要补充

overview 是可独立阅读的一段正文，说明实质工作、结果及必要停点。details 可省略或为空，复杂事项按需补充参数、理由、验证范围和成果链接，避免重复 overview。event_title 为可选事件标题，缺省沿用来源对话标题。原来源标题、记录时间保存在机器元数据中。

科研／复杂项目应保留需求与适用范围、工况与参数、结果及量纲、观察与解释的区别、实际验证范围、已公开讨论的判断依据、重要尝试与放弃原因、明确的未知和产物位置。不要把“完成模型测试”当作充分记录。简单任务可以更短，但仍要解释实际做了什么。

只记录已发生内容。计划写成计划，阶段成果写成阶段成果；AI 交付不等于用户已阅读或确认。后续更正追加为更正条目，保留原记录。历史来源中的“验证通过”表述记录为原对话当时报告的验证，不宣称这次重新核验。

## 写入输入

```json
{
  "source": {
    "kind": "codex",
    "host_id": "local",
    "thread_id": "来自当前宿主的对话标识",
    "turn_id": "来自当前宿主的轮次标识",
    "thread_title": "原对话标题",
    "cwd": "本机工作目录",
    "project_id": null,
    "project_name": "仅在已经知道原生项目名时填入",
    "thread_url": "codex://threads/对话标识"
  },
  "checkpoint": "result",
  "event_time": "2026-10-07T20:00:00+08:00",
  "overview": "实质工作、结果与停点的速览。",
  "details": [
    {"heading": "具体工作与结果", "text": "足够恢复上下文的实际内容，可含 Markdown、关键数据与成果链接。"},
    {"heading": "当前停点", "text": "实际尚未解决的问题或后续已经明确的接续位置。"}
  ],
  "related_projects": []
}
```

- `kind` 与 `host_id` 必须显式提供，依据当前宿主确认。本机来源仅用 `kind=codex` 或 `kind=work` 且 `host_id=local`，缺项不得猜填。
- 授权的跨来源补查中，ChatGPT 来源用 `kind=chatgpt`、`host_id=null`、`project_id` 为真实 ChatGPT 项目 ID 或 null。source 内另给 `is_work`（宿主布尔值）、`reviewed=true`（已核实实质工作）、`completed_at`（原始 completedAt，与 event_time 相同）。只用已完成的轮次，thread_id、turn_id 和 thread_title 均取原值。不传 cwd 或 thread_url，链接由程序生成。无项目工作单列，同名不同 ID 的本机与 ChatGPT 项目保持各自日志。通常用 result。同轮包含多次独立推送时，只有取得原消息时间和稳定 ID 才用 `progress:message_<原消息ID>`，completed_at 按对应消息完成时间填写。
- 阶段标识只用英文字母、数字、连字符或下划线，如 `progress:qa`、`blocked:missing_source`。中文阶段名写在 `event_title` 或正文中。
- `checkpoint`：开始用 `start`；最终交付用 `result`；中间用 `progress:<固定阶段名>` 或 `blocked:<固定阻塞名>`。同一事实重试保留相同标识；有新事实用新阶段名。补录最终交付也用 `result`，便于与实时记录去重。
- 稳定身份是 `thread_id + turn_id + checkpoint`，不依赖容易改名的项目或对话标题。既有事件发生项目冲突时脚本拒绝复制，须保留原条目并写清归属更正。
- `event_time` 使用原事件时间；脚本另存本次记录时间，统一显示为 Asia/Shanghai。
- `related_projects` 填精确现有 Purple 项目笔记标题，不含 `[[ ]]`；脚本确认笔记存在。不要根据相似主题强行链接。
- 当前输出文件用绝对 Markdown 文件链接，含空格时使用 `<绝对路径>`；历史路径已无法访问时保留来源原路径并说明尚未重新确认。

脚本按原始时间插入条目，使用锁和原子替换，读回验证后才确认成功。机器标记、`source_project_key` 和 `_state/` 用于去重与恢复；人工补充可以写在正文中，不删除机器标记。来源项目改名保留原文件路径，后续条目显示新名字，避免已有链接失效。

## 历史精简与连续事项合并

用户授权整理历史时，逐条登记处理方式、依据、保留事实和合并目标。同一天、同一来源项目、同一对话中同一具体事项的开始、重复进展和结果可以合并。独立交付、方法变化和有独立意义的失败保留清晰时间节点。跨日阶段分别保留。更正说明当时判断与后来的改变，历史计划不得改写为已执行。

合并块使用最后一个事件的 id 和 event_time，其 source_events 数组保存全部原事件的 id、thread_id、turn_id、checkpoint、event_time、recorded_at。正文标明必要的阶段时间，原标识锚点保留。record_sources 同时用于追加去重和历史补录回执验证。机器标记的配对必须完整。

整理前保存一次压缩快照及逐条合并映射到 _state。用已有项目文件位置，coal 的独立根目录继续显式指定 --ai-root。辅助快照不作为周期回顾来源。集中说明通用历史补录口径，具体来源缺失和验证局限仍跟随对应事项。
