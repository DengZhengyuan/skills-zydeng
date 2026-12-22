# 我的 Codex Skills

本地维护 12 个私人技能。系统、插件和第三方技能分别由各自的安装渠道维护。

## LibVault

| 技能 | 使用范围 |
|---|---|
| [lib-import](lib-skills/lib-import/SKILL.md) | 整理原件与 MinerU 输出，入库完成前用 `--strict` 校验原件、卡片、正文和图片。 |
| [lib-rc](lib-skills/lib-rc/SKILL.md) | 按库配置维护参考卡片、文献集、项目和阅读安排。只校验时不写库。 |
| [lib-translate](lib-skills/lib-translate/SKILL.md) | 试译在对话内返回。获授权后补齐论文全文或书籍、手册、学位论文的选章译文。 |
| [lib-print](lib-skills/lib-print/SKILL.md) | 为精读队列或点名材料制作、核验和发布 PDF。用户确认实际打印后才移动归档。 |

## Purple Sys

| 技能 | 使用范围 |
|---|---|
| [purple-action-board](purple-skills/purple-action-board/SKILL.md) | 审阅行动和学生沟通候选，按确认范围更新面板。 |
| [purple-ai-log](purple-skills/purple-ai-log/SKILL.md) | 按来源记录本机工作，按授权从 ChatGPT 和 Codex 补查实质进展。Obsidian 项目默认免记。 |
| [purple-doc-bridge](purple-skills/purple-doc-bridge/SKILL.md) | 在 Markdown 和 Word 之间转换，分别核对笔记和原始附件的覆盖范围。 |
| [purple-meeting-record](purple-skills/purple-meeting-record/SKILL.md) | 整理会议或报告、校订逐字稿，依事项选择和授权回填。 |
| [purple-periodic](purple-skills/purple-periodic/SKILL.md) | 整理 Daily、周报、月报与归档，核对周期覆盖和印前版本。 |

## 检索、写作与排版

| 技能 | 使用范围 |
|---|---|
| [weekly-papers](weekly-papers/SKILL.md) | 检索和筛选每周论文，核对摘要、同题记录和跨期留存。 |
| [writing-master](writing-master/SKILL.md) | 翻译、润色或重组学术英语，保持科学含义、既定术语和公式。 |
| [print-pdf](print-pdf/SKILL.md) | 制作普通 Markdown 和已核验的周月报打印稿。LibVault 精读稿交给 `$lib-print`。 |

## 维护

- 入口 `SKILL.md` 写明触发范围、关键步骤和边界。将详细契约及长样文放在 `references/`，可重复的确定性处理放在 `scripts/`。同步检查 `agents/openai.yaml` 的显示名、说明和示例。
- 在技能目录用对应环境运行 `python -m unittest discover -s tests -v`（有测试时），另用 `skill-creator/scripts/quick_validate.py` 校验入口。按真实使用场景验证相邻技能的交接。测试使用独立样本和临时目录。
- 在实际工作区运行 `skills-maintain` 检查发现状态。备份和换机前对照本表、实际文件及 Git 跟踪清单，单独核对未跟踪文件、个人配置与样文。勿包含虚拟环境、缓存、凭据或业务数据。

### 本机版本与自动检查

本机完整技能含个人样文、选文偏好和历史题录。当前工作分支为 `private/local`，对应的备份仓库在本机 `~/.agents/skill-backups/my-skills.git`。现有 `origin` 是公开仓库，`lab` 是另一处远端。两者都不用于保存私人修订。切换到旧的 `main` 会把当前安装切回旧版。请用单独目录比较旧版。

- 修改后运行 `./tools/check-skills`，在临时副本检查所有入口、界面、资源、Python、JSON 和已有测试。此命令不提交文件。
- 当前仓库已将 Git 的 `core.hooksPath` 设为 `.githooks`。正常提交前，`pre-commit` 对暂存版本单独运行检查。失败时保留现场并报告原因。通过后将该版本以树对象编号命名并保存到 `~/.agents/skill-backups/my-skills-<tree>.zip`，逐文件核对。未暂存的修改不会进入该快照。
- 本机备份仓库保存本轮提交及此前历史。之后的提交会生成 ZIP，需同步 Git 历史时先确认 `git remote get-url --push local-backup` 指向上面的本地目录，再运行 `git push local-backup private/local`。离机备份请使用个人受控存储。
- 换机时用 Git bundle 或本机备份仓库克隆到新目录，检查备份来源后在仓库内执行 `git config --local core.hooksPath .githooks`。ZIP 仅恢复文件。修复链接前核对真实目录与本地改动。

脚本优先选择 `SKILLS_PYTHON`，其次选择 `lib-skills/lib-print/.venv/bin/python`、Codex 自带环境或当前 Python。需要 Python 3.10+、`tools/requirements-test.txt`、本机 `skill-creator` 验证器、Pandoc、XeLaTeX、Poppler 及各打印技能列出的字体。脚本不会自行安装依赖。正常提交时执行检查，单纯保存文件不触发 Git。
