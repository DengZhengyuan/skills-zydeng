---
name: purple-periodic
description: 维护 Purple Sys daily、weekly、monthly 周期笔记，将 daily 内容归档到已有 logs，并按分层来源汇总周月进展。不负责行动面板重算或 transcript 整理。
---

# purple-periodic

## 概述

`purple-periodic` 用来维护 Purple Sys 的 periodic 工作流，控制 token 消耗，并把信息按层次组织起来。它把 daily note 视为原始输入，把 project log 视为项目长期主线，把分类 idea logs 视为 ideas 的长期沉淀层，把 weekly 视为第一层汇总，把 monthly 视为第二层汇总。当前还默认区分 daily 里的“已发生事实”和“未来 7 天短期承诺”，避免把短期强调误写成事实层。

## 核心规则

- 控制来源范围。除非用户明确要求做全量回溯，否则不要扫描整个 vault。
- 把 daily note 作为沟通、学习、idea、触发事项和短期承诺提示的主要来源，但要区分已发生事实与未来几天的强调。
- 把 project log 作为 daily 内容归档后的项目进展事实来源。
- 把 `Idea Collection` 下的分类 idea logs 作为 ideas 的长期沉淀来源。
- 把新增文档视为轻量补漏层，而不是主要叙事来源。
- 汇总时保持“综合归纳”，不要把来源笔记中的每个 bullet 原样重写一遍。
- `Project` 是稀缺容器，不因为一次短期主题就自动创建。
- `inbox` 允许长期存在；它表示“暂未决定归属”，不等于系统错误。
- 不要因为 daily 里出现一条推进，就自动新建 project 或 log。
- `待跟进事项 / 下周重点方向 / 下月重点方向` 必须谨慎收紧：只把明确承诺、明确未闭合事项、真实阻塞或高置信度延续线程写成待跟进。
- 不把普通讨论、老师追问、AI 推断出的合理改进自动改写成下周 / 下月待办；推测性内容只能写成“可关注 / 待确认 / 候选方向”，并说明证据较弱。

## Weekly 复盘流程

当需要创建或更新 weekly note 时：

1. 先读取目标 weekly note 或 weekly template。
2. 读取该周所有 daily notes。
3. 读取同一周相关的 project logs。
只读取该周明显有更新的 log，或在这一周 daily 中被链接到的 log。
4. 读取该周新增的 project、material、record notes。
5. 额外检查该周仍处于 `inbox` 的 material / meeting，以及 daily 中反复出现但尚未稳定归属的主题。
同时读取 `未来几天需要做的事情` 作为短期承诺提示，但不把它们当作本周已发生事实。
6. 按章节综合整理。

使用以下来源优先级：

- `本周推进的项目`：优先看 project logs，再用 daily 补上下文。
- `本周关键沟通 / 决策`：优先看 daily notes。
- `本周学习 / 系统建设`：优先看 daily notes。
- `本周形成的想法 / 线索`：优先看 daily notes，尤其是 idea 栏。
- `本周阻塞 / 待跟进事项`：由 `今日杂项 / 触发事项` 和 project log 中明确尚未闭合的状态综合判断；不把所有未解决讨论都转成待办。
- `下周重点方向`：从本周的明确阻塞、未闭合线程、项目动量和 `未来几天需要做的事情` 中提炼；推测性方向必须谨慎写成“可关注 / 待确认”，且不原样抄写短期承诺。
- `是否需要新建 project`：只做候选判断，不直接创建。优先看反复出现的 inbox 主题簇。

## Monthly 复盘流程

当需要创建或更新 monthly note 时：

1. 先读取目标 monthly note 或 monthly template。
2. 读取该月所有 weekly reviews。
3. 用关键更新过的 project logs 作为校验层。
4. 用该月新增文档作为轻量补漏层。
5. 额外检查本月仍处于 `inbox` 的 material / meeting，以及跨多个 weekly 反复出现的未归属主题。
6. 只有在 weekly 缺失或明显不完整时，才回退去读原始 daily notes。
7. 先写 `本月核心结论`，再按月度主题归并。

默认不要直接把 daily 中的 `未来几天需要做的事情` 当作月度事实来源；月度层只继承 weekly 已经沉淀出的判断。

使用以下来源优先级：

- `本月核心结论`：先从全部 weekly 中提炼 3-5 条月度判断，优先输出阶段变化、节点结果和 recurring issues。
- `本月产出 / 节点成果`：优先看 weekly reviews，再用新增文档补关键材料、结果和阶段节点。
- `本月推进的项目`：优先看 weekly reviews，再用关键 project logs 校验。
- `本月学生与课题推进`：优先看 weekly reviews，必要时再查看相关 student logs。
- `本月关键沟通 / 决策`：优先看 weekly reviews。
- `本月学习 / 系统建设`：优先看 weekly reviews。
- `本月形成的想法 / 线索`：优先看 weekly reviews，必要时再查看 daily 中的 idea 或 idea logs。
- `本月反复出现的问题 / 阻塞`：从 weekly 中重复出现的明确阻塞和 recurring friction 推断；不要把一次性提醒扩写成长期阻塞。
- `下月重点方向`：从前文的明确阻塞、项目动量、学生推进和阶段判断中自然推导；推测性方向只能写成候选或可关注，不写成已经承诺的待办。
- `是否需要新建 project`：只做候选判断，不直接创建。优先看跨周重复出现的 inbox 主题簇。

即使 monthly 因 weekly 缺失而回退 daily，也不要直接把 `未来几天需要做的事情` 当作月度事实，只能把它视为当时的短期意图线索。

Monthly 输出时必须遵守：

- 先写 `本月核心结论`，不能直接从项目板块开始。
- 不按周顺序复述 weekly，而是按月重组。
- `本月产出 / 节点成果` 只列关键成果，不做文件目录。
- `本月学生与课题推进` 独立组织，不并入项目板块。
- `下月重点方向` 必须由前文自然推出，不能重新发散。

## Daily 归档规则

当用户要求归档或重组 daily 内容时：

- 先读目标 log 的相应日期、来源回链和已有条目，复用已归档内容，避免重复追加。
- 先把内容写入已确认的目标，再读回核对内容、日期及来源链接；验证成功后才将 daily 中对应原条目收拢为短摘要和目标回链。目标写入失败时保留 daily 原文。
- 中断后重试先核对两端实际文件状态；已写入的条目不重复追加，尚未成功归档的条目不从 daily 移除。

- 只有在已存在对应 project 和 project log 时，才把 `今日项目推进` 中的 bullets 移入对应的 project log。
- 当 daily 中出现学生相关沟通、进展或安排，但当前没有对应学生 log 时，先询问用户是否新建该学生 log，不要直接创建。
- 如果用户同意新建学生 log，则必须从模板中的 student profile / `99 Template/Record/Student Log Template.md` 创建，再把当天对应内容归入新建的学生 log。
- 把 `[Research]` ideas 移入 `log Research idea`。
- 把 `[Skill]` ideas 移入 `log Skill idea`。
- 把 `[Unsorted]` ideas 暂时留在 daily note 中，或转入待分类区。
- `今日杂项 / 触发事项` 默认保留在 daily 作为短期事实输入，不自动升级成长期 log。
- `未来几天需要做的事情` 默认不移入 project log，只留给 weekly 和 action board 判断短期承诺。
- 只有在某个项目下的 ideas 已经持续积累时，才考虑建立项目专属 idea log。
- 对尚未形成稳定项目线的推进，不自动创建 project 或 log；必要时保留在 daily，或建议相关 material / meeting 继续保持 `inbox`。
- 保留 daily note 作为当天原始痕迹，不要把它变成长期项目记录。

## Project 候选建议与创建规则

当 weekly 或 monthly 中出现一批相关 inbox 内容时：

- 可以提出“是否新建 project”的候选建议。
- 建议时要说明候选 project 将统筹哪些 material、meeting、daily 主题。
- 只有在用户明确同意后，才创建新的 project 和 project log。
- 创建后，再把相关 inbox material / meeting 链接到该 project，并把 `status` 改成 `linked`。
- 创建后，可以用相关 daily 和 material 回填一版初始 project log。

## Obsidian 执行方式

当用户在 live vault 中工作时，可优先使用当前可用的 `obsidian:obsidian-cli`；CLI 不可用、无法定位 vault 或不能读到内容时，使用已确认 vault 路径直接读取文件、定向搜索和编辑。CLI 或 Git 不可用本身不构成停止理由。把 vault 当前模板视为章节名称和输出形状的契约。

典型动作：

- 在提出结构修改前，先读取目标 periodic template。
- 只读取目标时间段所需的 daily、weekly、log 和新增 notes。
- 编辑笔记时优先保留现有标题，除非用户明确要求改结构。
- 汇总时按行为和结果分组，不要按文件清单罗列。
- 如果要建议新建 project，先给候选方案，不要直接落文件。

## 参考资料

当你需要可直接复用的 weekly 或 monthly 汇总 prompt，或想快速查看精简版来源选择规则时，读取 `references/prompt-templates.md`。
