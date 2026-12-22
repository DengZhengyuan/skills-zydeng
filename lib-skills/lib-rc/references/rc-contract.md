# LibVault RC Contract

本文件是 `lib-rc` 的唯一 schema、body 和索引契约。其他 skills 不复制这些 schema，只引用本文件。

## 按库选择样例

先读取当前库的 `README.md`、`SYSTEM-CONVENTIONS.md`、存在时的 `LIBVAULT-PROFILE.json` 和同类卡片。仅加载与当前库匹配的一份样例。配置无法读取或损坏时，先报告问题，避免把读取失败当作旧库。

- `profile` 为 `print-reading-v1` 时，使用 [精读库各类型样例](print-reading-v1.md)。各类型均有 `reading_plan`、`labels` 和 `index`。只在新建时默认 `未筛选`，其余允许值为 `暂存`、`精读`。不添加 `status` 或 `read_status`，不根据文件是否生成或打印来推断阅读安排。
- 其他库继续遵守其既有规则。使用旧字段的库见 [原有库各类型样例与索引](legacy.md)。不把本库的变动扩展到别的库。

## 精读库的人工内容与打印链接

以下只适用于 `print-reading-v1`。

- `labels` 是用户文献集，`index` 是可选项目，两者都用 YAML list，允许为空。保留原值，只有用户明确要求或当前库有明确证据时才更新。
- 保留中文简介、点评和原始来源入口。book、manual、thesis 的选章在 `## 精读范围` 下以实际同级 `chap.*` 双链列出。范围不明时不制作整本。
- 保留 `<!-- lib-print:start -->` 至 `<!-- lib-print:end -->` 的整个自动区段。只有 `$lib-print` 维护打印链接、按用户确认把文件从 `04 Print/未打印/` 移至 `04 Print/`。改阅读安排不移动或删除 PDF。

## 共同规则

- RC 文件名使用 `RC - <doc-key>.md`。
- frontmatter 必须包含 `type: reference_card` 和 `doc_type`。
- 正文、PDF、DOCX 和 note 链接只放在 RC body。
- `index` 的统一语义是 project/use-case，即 source 被用于哪里。
- `index` 是 YAML list；没有明确项目时使用 `[]`。
- 旧 manual/book/proposal RC 缺少 `index` 时，在该 RC 下次被更新时补为 `[]`；不要未经要求批量迁移整个 vault。
- `created` 保留首次创建日期；除 other 外不默认增加 `updated`。
- 不把无法确认的 metadata 写成确定事实。

## 字段依据

- paper 依据明确作者标记区分共同第一作者和通讯作者。无法确认时留待核对。
- thesis 从封面、摘要、目录或前言提取作者、导师和机构。
- paper、thesis 的 `ai_topics` 来自标题、摘要、关键词和正文。只统一同词大小写并去重，不自动合并不同概念。人工 `labels` 与 `index` 分开维护。
- manual 按实际对象填写 `target_type`，如 `software`、`hardware`。book 的 `creators` 为列表。
- proposal 从标题页或正文明确字段提取作者和年份。other 允许按证据补充作者、年份，`topics` 是通用主题，与 `ai_topics` 分开。

## Body 契约

- `paper`：中文卡片、`点评`、`Paper link`、`PDF link`、`Keywords`、`Affiliations`。
- `thesis`：约 200 字中文介绍、`点评`、`MD link`、`PDF link`、`Keywords`。
- `manual/book`：约 200 字中文摘要、`Source note`、`PDF link`。
- `proposal`：约 200 字中文摘要、`Source note`、`PDF link/PDF links` 或 `DOCX link`。
- `other`：文档用途、关键事项、适用场景、待核对、`Source note`、源文件链接、`Keywords`。

已有 `note - ...` 时可加入 `Notes`；不要为此强行创建 note。

## 索引契约

- 索引目标为 RC。以 `02 Index/` 为根，paper、thesis 的 `ai_topics` 在 `Topics/`，适用于本库的 `labels` 在 `Labels/`，各类 `index` 在 `Projects/`，`doc_type` 在 `Doc Types/`。
- `Projects/` 保留 `Projects Index.md` 和实际非空项目对应的页面。Topics 和 People 可用 DataviewJS，其余沿用当前库的 Dataview 查询。
- 精读库的日常入口是 `00 Dashboard/LibVault Dashboard.md`，全库入口是 `02 Index/Doc Types/Doc Types Index.md`。不建 Reading Status 和 Needs Project Assignment 页面。原有库按对应样例与当前库实际入口校验。

## 更新与验证

- 保留用户已有的 `点评`、正文卡片和人工链接。
- 不向严格 schema 添加旧字段，例如 `source_note`、`source_pdf`、`collections` 或错误的 reading-status 字段。
- 校验所有列表字段、适用的阅读安排或状态、正文链接和 Dataview 可见性。分清静态查询检查与实际渲染核验。
- 校验 source/chap Markdown 不含 frontmatter。
