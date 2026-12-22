---
name: purple-doc-bridge
description: 将 Purple Sys / Obsidian 笔记导出为 Word DOCX，或把 DOCX 按当前模板导入 Purple Sys Material。支持课题组模板及无模板转换；不负责会议整理或周期总结。
---

# purple-doc-bridge

## 概述

`purple-doc-bridge` 处理 Purple Sys 与 Word 文档之间的双向桥接。

默认有两个模式：

- `export`：Purple Sys Markdown / note -> Word `.docx`
- `import`：Word `.docx` -> Purple Sys `03 Material/` note

优先使用 `pandoc` 做格式转换；涉及 DOCX 读取、检查或版式敏感处理时，读取当前 skills 列表中的 `documents:documents`（Documents）skill，不依赖旧的 `$doc` 名称或插件版本路径。

导出脚本使用支持 `wikilinks_title_after_pipe` 的 Pandoc，遇到可能的 YAML 头时还需要 `PyYAML`。导入脚本使用 `PyYAML`、`markdown-it-py` 和 Pandoc，降级提取需要 `python-docx`。先检查当前可用的 Python 环境，确实缺包时使用任务环境安装。`python` 示例均指已确认依赖齐全的解释器。

## 固定边界

- 这个 skill 只负责文档格式桥接，不替代 `purple-meeting-record` 的 transcript 整理、`purple-periodic` 的周期总结或 `purple-action-board` 的行动判断。
- 写入 Purple Sys 前准备可审阅的目标字段、落点和正文；沿用用户已经确认的内容及写入授权。只有未确认且会改变归属或写入范围的信息才需要追问。
- 导出时沿用用户提供或已确认的路径和模板；没有模板偏好时采用下述默认值。最终交付真实 DOCX。
- 读取 Purple Sys 时，把 vault 里的 `SYSTEM-CONVENTIONS.md` 与相关 `99 Template/Material/` 模板视为当前契约。
- `03 Material/` 是知识输入与中间产物区；只有用户明确要求时才回填 daily 或其他 log。
- 各写入目标分别核对授权。导出时 `--force` 只覆盖指定的 DOCX，导入时只覆盖指定的 Material 笔记。保留原件用 `--attach-original`，另有明确授权替换同名不同内容的附件时才加 `--force-attachment`。嵌入媒体随获准导入的正文按内容分开保存，不覆盖其他内容。
- 不使用写死的 Purple Sys 路径。优先从当前 Obsidian 上下文解析 vault；无法确认时要求调用方显式传入 `--vault`。

## 工具优先级

1. Markdown -> DOCX：优先用 `scripts/export_md_to_docx.py`，逐个来源解析 Pandoc 文档树并解析图片绝对路径，再合并生成 DOCX，避免同名相对图片错用。
2. DOCX -> Markdown：优先用 `scripts/import_docx_to_material.py`，按模板完整字段更新 frontmatter，提取正文和内嵌媒体。新增媒体使用 `images/<note-key>/<content-hash>-<filename>`，不同 Material 互不覆盖。
3. 版式验证：按当前 Documents skill 执行；最低内容检查为 `pandoc -t plain --standalone`。无法渲染时明确说明只完成了内容及包结构检查，不能把它表述成页面检查。
4. 模板：默认使用 `assets/templates/gas-solid-fluidization-template.docx`。模板登记和更新规则见 [references/template-registry.md](references/template-registry.md)。

## Export: Purple Sys Markdown -> Word

### 输入与默认值

先从本次请求和已有上下文确定以下信息；不把清单逐项变成用户问卷：

- source note path：一个或多个 Purple Sys Markdown 文件路径。
- output：用户指定或已确认的最终路径；未指定时默认在源文件旁使用同名 `.docx`，合并多个源文件时放在第一个源文件旁，以文档标题命名。
- template：用户指定模板或不用模板的选择优先；否则用内置课题组模板。
- TOC：是否加入目录；默认只有较长正式文档才加。
- verification：根据交付要求执行 Documents 的验证流程，不要求用户选择验证技术。
- overwrite：目标已存在时默认停止；用户明确要求覆盖后才传 `--force`。

### 默认导出流程

1. 读取源 Markdown，确认标题和主要章节。
2. 轻量预处理 Obsidian Markdown：
   - 仅去除文件开头可确认为非空 YAML 映射的元数据。普通分隔线之间的正文、代码块、行内代码保留。
   - `[[page]]` -> `page`，`[[page|alias]]` -> `alias`。
   - `![[file]]` -> `[attachment: file]`。
   - callout 标记展平为普通引用。以上转换只作用于正文中的相应语法，代码示例中的原始语法不改。
3. 分别解析每个来源的 Markdown 图片（含空格、URL 编码和 reference-style 链接），在合并前绑定到各自来源路径；缺图时报告并停止生成不完整成品。
4. 在系统临时目录生成合并后的 Pandoc JSON 和临时 DOCX；用 `--reference-doc` 应用模板，用户选择不用模板时不传该参数。
5. 验证：
   - 用 `pandoc -t plain --standalone <docx>` 读回。脚本对照解析后的正文检查标题、章节文字、数字出现次数及图片嵌入关系。另对照原始笔记核查开头和结尾、量值及单位、公式、章节顺序和图片归属。脚本检查不能代替逐项核对。
   - 若版式重要：按当前 Documents skill 渲染并检查页面。
6. 验证通过后复制到用户确认的最终路径。

### 推荐命令

```bash
python scripts/export_md_to_docx.py \
  --source "/path/to/source.md" \
  --output "/path/to/output.docx" \
  --title "文档标题" \
  --template assets/templates/gas-solid-fluidization-template.docx \
  --toc
```

从 `purple-doc-bridge/` skill 目录运行上面的命令，或把脚本和模板参数换成解析后的绝对路径。目标已存在且用户确认覆盖时追加 `--force`。

## Import: Word -> Purple Sys Material

### 输入与写入范围

先准备以下字段。已给出的字段、已审阅稿和写入授权持续有效；只询问剩余的实质缺项：

- source docx：Word 文件路径。
- vault：当前已确认的 Purple Sys vault 根目录。
- title / filename：Material 标题和目标文件名。
- material template / type：默认用 `99 Template/Material/Note Template.md`，`material_type: note`。
- frontmatter：至少确认 `material_type`、`status`、`project`、`created`。
- attachment：是否把原 DOCX 复制到 `03 Material/attachments/` 并在 note 中链接。
- backlink：是否给 daily note 加短 backlink；默认不自动写 daily。

### 默认导入流程

1. 读取 `SYSTEM-CONVENTIONS.md` 和目标 Material 模板；按完整 YAML 字段替换本次标准值，保留其他字段和顺序。模板字段是列表时继续使用列表，空 project 列表为 `[]`。
2. 用 `pandoc -f docx -t markdown --wrap=none --extract-media=...` 提取正文和内嵌媒体；按 Material 分隔媒体路径并重写链接，不覆盖其他 note 的资源。
3. 如果 Pandoc 不可用或转换失败，用 `python-docx` 按原顺序提取段落和表格，同时明确报告降级及可能遗漏的图片、公式、链接和格式。对照原件检查；依赖这些内容的交付不能标为完整成功。
4. 对提取出的普通正文做结构清理；fenced 和 indented code blocks 保持原文：
   - 中文正文中的英文直引号改成中文引号，清理 `\"...\"` 这类 Word 转换转义。
   - Word 粗体章节标题改成 Markdown heading，例如 `**一、提案背景**` -> `## 一、提案背景`。
   - 中文小节标题改成 Markdown heading，例如 `（一）提案背景` -> `### （一）提案背景`。
   - 中文编号列表改成标准 Markdown ordered list，例如 `1、低速` → `1. 低速`。数字之间的全角点保留，例如行首的 `0．15 m/s`。
   - 列表条目下的 tab 缩进改成稳定空格缩进，避免 Obsidian 渲染不一致。
   - 如果正文开头重复了 Material H1 标题，删除重复标题，避免一个 note 里出现两个主标题。
5. 生成 Purple Sys Material frontmatter：
   - `type: material`
   - `material_type: <用户确认值，默认 note>`
   - `status: <用户确认值，默认 inbox>`
   - `project: <用户确认值，可空>`
   - `created: <用户确认值，默认当天>`
6. 写入 `03 Material/<title>.md` 或用户确认的 Material 子路径；脚本拒绝写到 `03 Material/` 之外。
7. 如用户确认保留原文件，复制 DOCX 到 `03 Material/attachments/` 并在正文中添加来源链接。
8. 如用户确认 daily backlink，只追加短链接，不把全文复制进 daily。

### 推荐命令

```bash
python scripts/import_docx_to_material.py \
  --docx "/path/to/input.docx" \
  --title "Material 标题" \
  --material-type note \
  --status inbox \
  --project "" \
  --vault "/path/to/current/Purple Sys"
```

从 `purple-doc-bridge/` skill 目录运行。仅替换已批准的笔记时加 `--force`。仅为保留原件加 `--attach-original` 时，同名同内容直接复用，内容不同时停止并报告。确认附件也可替换后再加 `--force-attachment`。目标写入失败时先核对哪些已落盘，重试时复用相同内容，避免重复回链。

## 验收标准

- Export 产物必须是真实 `.docx` 文件，且最终路径存在。
- Export 的普通正文不应出现 YAML frontmatter、原始 wikilink 语法或未展平 callout 标记。代码中的示例原样保留。
- Export 中可解析的相对图片应进入 DOCX；无法解析的资源必须报告。
- Import 产物必须落在 `03 Material/` 或用户确认的 Material 子路径。
- Import 产物必须包含 H1 标题和 Purple Sys Material frontmatter。
- Import frontmatter 必须继承当前 Material 模板的字段契约，而不是只检查模板存在。
- Import 中的 DOCX 内嵌媒体必须复制到目标 note 同级 `images/`，Markdown 中不得保留临时绝对路径。
- Import 正文应尽量是原生 Markdown：章节用 `##` / `###`，列表用 `1.` 或 `-`，中文上下文使用中文引号。
- Import 普通正文不应残留 Word 转换痕迹；代码示例中的章节、编号、缩进和引号保持原样。
- 任何回填 daily / log / project 的行为都必须来自用户明确授权。
- 读回笔记、嵌入媒体、获准复制的附件和已授权的 Daily 回链。核对数值、单位与列表，核实获准覆盖的具体文件。

脚本修改后，从本 skill 目录运行 `python -m unittest discover -s tests -v`。这些测试只使用临时目录，覆盖真实 DOCX、图片归属、字段类型、代码块、覆盖保护和回链去重。

## 典型触发语句

- `把这个 Purple Sys note 转成 Word`
- `按课题组模板导出 docx`
- `这个备忘录转为 word，落到 Downloads`
- `把这个 Word 文档写入 Purple Sys material`
- `docx 转成 Material note`
- `把 Word 里的内容落到 03 Material`
