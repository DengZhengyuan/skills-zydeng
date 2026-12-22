---
name: print-pdf
description: 将 Markdown、TXT 或粘贴文字完整排版成个人阅读用的打印 PDF，支持 Obsidian 链接与嵌入、来源表、批量和合订。适用于 Weekly、Monthly、笔记及其他文字资料的打印版制作。
---

# 通用打印 PDF

## 入口与默认值

用户要求“打印这篇笔记”“把 Weekly／Monthly 做成 PDF”“这些文字合订”时使用。接收用户指定的 MD、TXT 或粘贴内容，从本次上下文确定范围和顺序。多份资料默认分别输出，用户要求合订时按指定顺序合并。

交付范围为可直接打印的 PDF。保留正文内容、原有顺序、来源和重要格式，使用临时副本处理显示语法与分页。全文重写、提炼、翻译和源笔记编辑按用户另行提出的内容要求处理。LibVault 精读队列、文献卡片及实际打印后的归档由 `$lib-print` 处理。

默认输出目录为 `/Users/zydeng/Library/Mobile Documents/com~apple~CloudDocs/Projects/EIT Work/打印资料`，用户本次指定的位置优先。带有 weekly 或 monthly 周期属性的单篇回顾默认按截止日命名，周报用 YYYYMMDD-Www.pdf，月报用 YYYYMMDD-Mmm.pdf，例如 20261121-W47.pdf、20261031-M10.pdf。周号取截止日所在的 ISO 周，重复输出依次加 -02、-03。先看开头写明的实际覆盖截止日，再看 `period_end` 和文件名日期范围。缺少明确日期时，Purple Sys 自 2026-W47 起按周六回退，更早的周报沿用原周日回退。阶段稿和历史回顾核对真实截止日，勿用补写日替代。其他资料沿用“源文件名-打印版.pdf”，重名时追加 Asia/Shanghai 时区的时间戳。合订本使用指定标题，未指定时采用首篇标题及资料数量。

中文统一采用 `FZNewShuSong`（方正新书宋），西文为 Times New Roman，数学为 Latin Modern Math。A4 竖版、单栏、双面长边，正文 11.5 pt／19 pt，内外边距 28／18 mm、上下 20 mm。单面可用 `--sides simplex`。版式细节与输入处理见 [打印约定](references/printing.md)。

## Purple Sys 周报和月报的印前交接

收到 Purple Sys 的 Weekly 或 Monthly 时，在排版前接续 `purple-periodic` 的逐项内容核验。确认本次核验针对待印正文，取得该 Markdown 文件的 SHA-256。直接收到打印请求而当前版本尚未经核验时，先按该技能的质量检查对照库内来源。已有依据的修正在本次获授权的回顾稿或打印用草稿中完成，再复核受影响事项。只有影响结论且无法据源判明的问题才请用户裁决。

通过后直接构建，用 `build.json` 的 `inputs` 核对实际使用的 Markdown 路径和 SHA-256。检查后正文变动时，回到受影响条目的内容核验，随后重新构建、读回和逐页查看。其他资料沿用下方的通用打印流程。

## 工具与准备

读取当前可用的 PDF 技能，遵循其创建标记、渲染核验和交付要求。使用 `scripts/print_pdf.py`，需要 Python 3.10+、`requirements.txt` 中的包、Pandoc 3.14+、XeLaTeX 和 Poppler 的 `pdftoppm`。优先使用已核验依赖的本机或 Codex bundled Python。确实缺少依赖时，在任务环境安装所需包。

先检查方正新书宋是否可用，使用实际字体族名。用户指定的字体缺失时，需要取得该字体文件。保留指定字体选择并说明具体缺项。

## 制作与交付

1. 确定来源、标题、分别输出或合订，以及源文件所属 vault。脚本可从 `.obsidian` 自动识别 vault，也可显式传入 `--vault`。
2. 使用独立临时目录构建候选。解析失败时依据具体位置修正转换过程。动态查询、Mermaid、音视频等需要先取得可核验的静态文字或图像内容，再接续排版。
3. 读取 `quality-report.json` 和正文读回结果。检查标题、段落、顺序、数字、公式、来源对应关系以及目录页码。普通资料的潜在事实疑点沿用原表述，并向用户指出实际发现。Purple Sys 周月报涉及结论的出入按上方交接规则处理。
4. 渲染全部页面并逐页查看。联系表适合定位分页问题，具体页面用于核对文字、图表、缺字、字体、溢出、孤立标题和双面边距。宽表先调整列宽，必要时使用局部横向页。按实际缺陷调整临时渲染内容或模板后重新构建。
5. 检查通过后，以具体核验结论执行 `publish`。该步骤检查来源和候选校验值，以独占文件名提交成品并读回核对。正文或 PDF 在检查后变化时重新构建和查看。
6. 给出正式 PDF 链接、页数及“实际大小／100%、A4、双面长边”打印设置，并说明实际仍存在的限制。单面版本按其实际设置交付。

```sh
python scripts/print_pdf.py build \
  --source "/path/to/周回顾.md" \
  --work-dir "/tmp/print-pdf-本次唯一目录"

python scripts/print_pdf.py build \
  --source "/path/to/资料一.md" --source "/path/to/资料二.txt" \
  --combine --title "阅读资料合订本" \
  --work-dir "/tmp/print-pdf-另一次唯一目录"

python scripts/print_pdf.py render \
  --build "/tmp/print-pdf-本次唯一目录/document-01/build.json"

python scripts/print_pdf.py publish \
  --build "/tmp/print-pdf-本次唯一目录/document-01/build.json" \
  --verified "填写实际检查过的页面、内容与版式结论"
```

示例中的 `python` 表示已确认依赖齐全的解释器。脚本路径相对于本技能根目录，实际调用也可使用绝对路径。

重复 `--source` 并省略 `--combine` 可批量分别构建。粘贴文本可以通过 `--source -` 从标准输入读取，配合 `--title` 指定标题，`--text-format plain` 保留纯文本符号。也可先写入任务临时目录中的 `.md` 或 `.txt`。

## 维护与验收

修改后运行 `python -m unittest discover -s tests -v`，以及 skill-creator 的 `quick_validate.py`。测试覆盖代码保护、链接去重、嵌入范围和循环、图片归属、折叠内容、公式、HTML 表格、跨页表格、目录、合订、字体嵌入、文件重名及来源变化。

真实样张使用第 46 周回顾与 2026 年十月月回顾。样张核对与临时测试结果保存在本次工作目录，正式输出目录存放完成检查的 PDF。
