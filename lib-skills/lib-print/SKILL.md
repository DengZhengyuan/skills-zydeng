---
name: lib-print
description: 为 LibVault 的精读队列或指定资料制作经核验的打印 PDF，并在用户确认实际打印后移动归档、更新 RC 链接；支持论文全文和书籍手册学位论文章节，不执行物理打印。
---

# lib-print

## 入口与约定

用户说“制作待精读资料”“制作这篇打印版”“这些都打印了”或调用 `$lib-print` 时使用。先确认当前 vault；读取 `LIBVAULT-PROFILE.json`、`README.md` 和 `SYSTEM-CONVENTIONS.md`。当前引擎适用 `profile: print-reading-v1`，其他库不自动迁移。

RC 是唯一人工 metadata 主表：`reading_plan` 只有 `未筛选 / 暂存 / 精读`，`labels` 是文献集，`index` 是可选项目。PDF 生成和打印完成都不改变阅读安排。`04 Print/未打印/` 存放已核验待打印 PDF；`04 Print/` 根目录存放用户已确认打印的 PDF。

本技能依赖 `$lib-translate` 整理正文；新材料先由 `$lib-import` 入库。处理论文时读取 PDF 技能并遵守其创建标记、逐页视觉检查和交付引用规则。引擎不调用翻译服务，不调用打印机。

## 中文主读默认版式

制作 LibVault 打印版前读取 [中文主读版式规则](references/chinese-primary-layout.md)。用户于 2026-11-07 确认采用，此版式已启用为默认模板。复用已有译文，按规则设置正文、图注、双栏变量表和参考文献，结合原图逐图核验图组与物理尺寸。后续按用户反馈调整。

## 环境与命令

脚本：`scripts/lib_print.py`；依赖 Python 3.10+、PyYAML、markdown-it-py、lxml、pypdf、Pillow，及 Pandoc 3.13+、XeLaTeX、Poppler。当前模板使用 Times New Roman、Songti SC 和 Latin Modern Math。先选择含这些包的本地解释器；可优先探测 Codex bundled runtime 及本技能的 `.venv`。缺包时仅在任务环境或本技能环境安装所需依赖，不更改系统 Python。

下列 `python` 指已核验依赖的解释器，`VAULT` 代表已确认的库根路径，路径都作为独立引号参数传递。

```sh
python scripts/lib_print.py --vault "$VAULT" queue
python scripts/lib_print.py --vault "$VAULT" build --rc "01 Sources/.../RC - 文献.md" --work-dir "/tmp/本次独立构建目录"
python scripts/lib_print.py --vault "$VAULT" publish --build "/tmp/本次独立构建目录/build.json" --verified "具体内容与逐页视觉核验结论"
```

CLI输出JSON。`build` 仅生成候选；`publish` 才将文件与RC链接提交到正式库。指定单篇而未设置精读时，用户的这次明确制作指令允许 `build --allow-unselected`，但不要自行改阅读安排。不能用此开关批量处理未被用户选中的全库资料。

## 制作流程

1. `queue` 检查当前精读条目，区分待制作、需更新、待打印、已打印及需处理。只构建待制作/需更新的范围，重复执行无变化即跳过。单张卡片 YAML、图片或打印记录有问题时列出路径和原因，继续其余条目。总清单损坏时先核对记录，不能重建空清单覆盖。
2. paper 默认主 MD 全文；book/manual/thesis 必须读取 RC `## 精读范围` 节的真实同级 `chap.*` 链接并按章序处理。不把目录当全文，也不默认整本。范围不明确则列为需处理，继续其他明确条目。
3. 依 `$lib-translate` 补全译文到现有 MD，修改前备份、临时稿核验后原子回写。英文逐段对照，中文不重复翻译，其他语言叙述只保留中文；标题、图表文字、脚注和自带附录纳入，出处与参考题录保持原始信息。复用既有译文。按块核对新增、复用、豁免与待核对项，空的“译文：”不算完成。脚本抽查正文、短句、列表等，图表、混合语种、术语和未识别段落仍须核对。
4. 使用独立临时目录 `build`。渲染副本隐藏重复 OCR details，保留公式编号、图题关联和表格合并关系。构建失败读具体报告，修复有依据的问题；不降低内容验证以强行输出。
5. 对照源 PDF 抽查关键科学内容，逐页渲染检查字体、溢出、公式、图注、表格、双面边距和书签。核对分图标号与图例：MinerU 外置的 `(a)/(c)` 可能被 Markdown 当作列表重编号；如原图片已裁掉标号，优先从原 PDF 恢复完整图，记录页码、裁切边界和校验值，保留旧图，再将确实重复的外置 OCR 收入 details。英语段与中文相邻；任何影响理解且未解决的疑点阻止该篇发布。编译成功不等于内容正确。
6. 完成检查后用具体 `--verified` 说明发布。候选或来源在核验后变化会被拒绝；重新构建和检查。队列任务在构建结束和发布前均须仍为精读，撤回即停。仅明确点名单篇时用 `--allow-unselected` 并在候选中记录本次例外。发布更新 `98 Logs/Print/manifest.json` 与 RC 的 `<!-- lib-print:start -->` 自动区段，不改用户点评、选章或人工分类。

输出版本由 RC 身份、选章范围和递增版本号区分；内容/图片/模板改变时新版本进入“未打印”，已有版本保留。图片快照包含折叠区引用，代码示例除外。图组配置仅计公共设置和本篇覆盖项。`scripts/render-compat.json` 只允许本次已核对的新旧引擎与原模板配对，旧版来源、实际配置或 PDF 校验不符仍提示更新。勿为跳过重排而重写配对值。原始 PDF 始终留在 source folder。最终交付引用正式输出，不引用临时构建文件。

## 用户确认已打印后的归档

仅当用户明确说实际已打印时执行。若仅要求“制作/准备打印”，不得移动至已打印目录。

1. 收到“未打印里的都打印了”时，立即快照当时清单；若对应之前展示的一份明确清单，使用该清单。之后新生成文件不得加入这次确认。
2. 部分打印只选用户点名文件；模糊到不能唯一对应时仅澄清范围，不擅自移动其他文件。
3. 使用脚本移动与更新链接，避免手工移动后遗失制作记录：

```sh
python scripts/lib_print.py --vault "$VAULT" snapshot --out "$VAULT/98 Logs/Print/snapshots/本次唯一时间戳.json"
python scripts/lib_print.py --vault "$VAULT" confirm-printed --snapshot "$VAULT/98 Logs/Print/snapshots/本次唯一时间戳.json" --confirmed
# 部分打印：追加一个或多个 --file "清单中的PDF文件名或vault相对路径"
```

4. 核对目标文件、校验值、RC链接和打印日期；重复确认同一清单应无重复移动。未登记文件、内容变化或同名目标存在时不覆盖，报告并解决具体冲突。

## 制作记录与恢复

`98 Logs/Print/manifest.json` 保存文献、选章、版本、输入及PDF校验值、核验结论和打印日期。用户无需编辑。文件位置表示打印情况；记录缺损应报告，不能凭推测补造“已打印”。

写入/移动使用事务日志，失败回滚。若进程被中断，先检查 `98 Logs/Print/transactions/` 的未完成 journal，核对后执行：

```sh
python scripts/lib_print.py --vault "$VAULT" recover --journal "98 Logs/Print/transactions/.../journal.json"
```

不要覆盖用户在事务之后的新增修改；恢复发生冲突时保留证据并说明。常规执行不清空历史版本，不递归记录 Purple Sys AI Log。

## 验证与回报

运行依赖见 `requirements.txt`，测试另用 `requirements-test.txt`（含 pdfplumber）。新增/修改引擎后跑 `python -m unittest discover -s tests -v`，测试仅使用临时 vault。关键场景：完整中文及中英内容、公式与合并表格、缺译阻止发布、选章顺序、重复执行、输入变化、版本递增、确认清单隔离、链接更新和失败回滚。

交付简述生成/跳过/待核对的数量，给正式 PDF 和 RC/首页入口；确认打印后报告实际移动数量。不要声称执行了物理打印。
