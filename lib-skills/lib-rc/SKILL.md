---
name: lib-rc
description: 为已入库 LibVault 文档生成、更新或校验 Reference Card，维护文献集、项目用途、阅读安排或既有阅读状态及 Dataview 索引。不运行 MinerU、不移动 source，也不改写正文。
---

# lib-rc

## 开始前

1. 确认当前可访问的 vault 是用户指定或当前打开的 LibVault，不根据旧路径猜测。
2. 读取 vault 中的 `README.md`、`SYSTEM-CONVENTIONS.md`、存在时的 `LIBVAULT-PROFILE.json` 和同类型现有 RC 样例。
3. 必须读取 [references/rc-contract.md](references/rc-contract.md)，按库配置选择其中链接的精读库或原有库样例，只读匹配的一份。
4. 如果用户最新指示、vault 当前规范与 contract 冲突，先以用户指示和当前 vault 为准，并报告差异。

## 固定边界

- 把 `RC - ...` 作为 document 唯一 metadata/index 主表。
- 不给 `MD - ...` 或 `chap.xx - ...` 添加 frontmatter。
- 不运行 MinerU，不移动 PDF，不重写 source Markdown。
- 把正文、PDF、DOCX 和 note 入口放在 RC body，不放入 frontmatter。
- 更新已有 RC 时保留用户写入的 `点评`、正文卡片和已有正文链接，除非用户明确要求覆盖。
- 不维护静态 RC 列表或 collection 空壳页；索引由 Dataview/DataviewJS 从 RC 动态生成。

## 工作流

仅校验、查看或解释时，读卡片、原件和现有索引并报告差异，不改卡片、不新建项目页。收到新建或更新要求时，只处理指定卡片和对应字段。已确认打印后的归档交给 `$lib-print`。

1. 根据同文件夹 source 和用户说明确认 `doc_type`。
2. 从 title、abstract、keywords、作者区、目录或正文提取可确认 metadata。
3. 无法可靠确认的字段留空或列为 `待核对`，不猜测作者、年份、单位、主题或项目归属。
4. 按 `rc-contract.md` 生成或更新 frontmatter。
5. 按文档类型维护 RC body 链接、中文介绍、关键词和点评区。
6. 当 `index` 出现新值时，确保对应 Projects Dataview 页面存在；不要把 `ai_topics` 或 `labels` 混入 Projects。
7. 完成后校验 RC、source、索引和链接。

## 元数据与索引

各类字段、索引入口及新建样例见 [RC 契约](references/rc-contract.md)。精读库更新已有卡片时保留原来的阅读安排、文献集、项目、精读范围和打印自动区段，除非用户明确要求更改相应人工字段。

## 验证

完成前至少检查：

- frontmatter 与 `doc_type` 对应 schema 一致。
- list 字段保持 YAML list。
- 根据 profile 校验 `reading_plan` 或既有 reading status，只使用对应允许值。
- `MD - ...` 与 `chap.xx - ...` 不含 frontmatter。
- RC body 的 source/PDF/DOCX 链接能解析。
- 新 `index` 值有对应 Projects 页面。
- 当前库的全库 RC 页面能动态查询该 RC；print-reading-v1 使用 `02 Index/Doc Types/Doc Types Index.md`，其他库按现存页面校验。

若同一任务由 `$lib-import` 发起，在其文件、图片和 PDF 验证完成后再执行本工作流。
