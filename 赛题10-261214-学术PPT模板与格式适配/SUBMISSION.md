# 提交说明 · Q10 学术 PPT 模板与格式适配

- 作品名：`academic-ppt-template-adapt`（学术 PPT 模板与格式适配 Skill）
- 版本：v3.0（2026-12-20）
- 提交目录：`261214_Q10/submission/`（内容与 `261214_Q10/v3/` 一致）
- GitHub：见 `GITHUB_URL.txt`（仓库 `bohr-challenge-products-261126` → `赛题10-261214-学术PPT模板与格式适配`）
- 运行入口：`python scripts/run_pipeline.py --case /input/case.json --input /input --out /app/output --work /app/work --skill-dir .`

---

## 一、好任务

真实科研组的组会/答辩/会议汇报几乎都在**给定模板**里完成：校院模板、会议模板、课题组模板规定了母版页脚、版式、主题字体配色、页面尺寸与字号下限。裸模型或通用 PPT 工具最常见的交付问题是：论文原文整段粘进默认模板、母版与版式没有真正继承、文本框溢出后靠把字号压到不可读来硬塞、图片被拉伸变形、图号与正文引用错位、只改前三页后面还是旧模板、导出后字体替换或图片丢失。

这些问题的共同点是“看起来像一份 PPT，但进不了真实科研流程”。本题要求做一个可被 Agent 调用的 Skill：读论文与模板 → 真正套用模板（版式占位符 + 母版/主题继承 + 页脚规则）→ 受约束排版（字号下限、固定版心、多图等比缩放、整册一致）→ 交付可编辑 pptx、真实渲染预览、页级证据映射、模板套用与逐页偏差记录、覆盖运行时契约的 `result.json`。它值得做，是因为评测不看“生成了多少页”，而看三件事能否被他人复跑核对：模板是否真实套用、页内内容与源论文/图表是否对得上、整册版式与导出是否一致。

## 二、好作品

**方案**：纯 Python 标准库实现的 OOXML 适配层（不依赖 python-pptx），以“模板包只读 + 重建 slide/notesSlide”的方式保证继承关系真实发生。

| 步骤 | 脚本 | 做什么 |
|-|-|-|
| 1 契约与模板 | `run_pipeline.py` / `inspect_template.py` | 先读 `/input/case.json` 的 `output_contract` 与 `constraints`（页数上限、字号下限、页脚、语言）；解析模板版式清单、占位符结构、主题字体/配色、母版页脚、页面尺寸 |
| 2 论文抽取 | `extract_paper.py` | 文本抽取多级回退（pdftotext → PyMuPDF → pypdf → 同名 txt）；解析章节、图/表题注（兼容 `:` `.` `|`）、页码与关键数值候选 |
| 3 页级大纲 | `draft_outline.py` | 按“封面→背景与问题→方法→逐图结果页→参数表→局限→结论”组织；图表素材按题注语义匹配文件名；示意图（schematic/illustration）明确标注不作为实验数据；无方法/无结果节时用摘要兜底 |
| 4 建 deck | `build_deck.py` | 复制模板包并删除样例页，按占位符结构选封面/内容版式（不硬编码版式名）；标题/正文写入 `<p:ph>` 占位符；标题 28pt（封面 36pt）、正文 18pt（≥ 下限 16pt）；图片按原宽高比 contain 装入右侧容器；写入真实备注页（独立 theme2 的 notesMaster）；按容器宽高估算换行，超限只裁文本**不缩字号** |
| 5 渲染与审计 | `render_preview.py` / `audit_deck.py` | LibreOffice（容器内独立 profile 重试）或 Windows PowerPoint COM 真实导出 PDF/PNG，不可用则如实 `tool_missing=true`、不伪造；审计脚本独立解析产物 OOXML，核对母版页脚、版式、主题字体/色、占位符比例、字号、字体合规、越界、标题位置一致、正文净字号档、备注分离度、图片真实性与等比 |
| 6 契约结果 | `contract_adapter.py` | 动态读取 `output_contract`（不硬编码字段名），按语义槽位填值并按声明类型转形；缺值按类型留空并降级 `status=partial`，不拿空壳冒充成功；输出 `result.json`（含 `case_id/status/summary/sources/uncertainty/changes`）与 `_contract_report.json` |

**输入输出**：输入为 `case.json`（契约与约束）、`paper.pdf`、`template.pptx`、`figures/`；输出在 `/app/output`：`deck.pptx`、`preview.pdf`、`preview_slideNN.png`、`result.json`、`_contract_report.json`，并把 Skill 自身文本材料（`SKILL.md`、`references/`、`assets/`、`scripts/`、`GITHUB_URL.txt`）一并打包进产物目录，形成可独立复核的自包含包。

**适用条件与边界**：适用于给定论文 + 必须套用模板的学术汇报/模板迁移/换模板重排；不重绘图表、不生成科学数据、不改模板母版主题；示意图与实验数据严格区分；所有数值照录原文/原表。

**可调结构与二次迭代空间**：阈值与策略集中在 `assets/template_rules.json`（或被 `constraints` 覆盖），版式选择/字号/图表容器在 `build_deck.py` 常量，内容唯一入口是 `work/outline.json`（Agent 可改写后 `--outline` 只重跑 4–6 步）；每次运行都在 `result.json.changes` 记录“改了什么、为什么”，`uncertainty` 记录降级事实，便于按平台评语单点调整并回滚。

**使用说明**：`SKILL.md`（触发条件、硬规则 H1–H7、流程、脚本清单、异常处理、自检复跑、最小示例、版本维护）；`references/usage.md`（适用/限制/边界/依赖/示例/维护/版本、最小调用示例、异常处置表、复跑与确定性）。

## 三、好效果

**本地对照（同一案例输入，同一本地评测器口径 40/25/15/10/10+5，仅用于迭代找缺陷，不代表平台分）**：

| 产物 | 实际效果 40 | 使用增益 25 | 创新 15 | 可靠 10 | 生态 10 | GitHub 5 | 合计 /105 |
|-|-:|-:|-:|-:|-:|-:|-:|
| 无 Skill 基线（默认空白稿、普通文本框 11pt、5 页、无备注/无图/无渲染、result 仅 4 字段） | 12.18 | 0 | 2.38 | 1.0 | 0 | 0 | 15.56 |
| v1（模板继承 + 占位符排版 + 渲染 + 审计 + 契约，尚无文档/规则/基线） | 40.0 | 0 | 10.75 | 4.0 | 1.4 | 0 | 56.15 |
| v2（+ SKILL.md/usage.md/规则资产/自包含打包/短标题，配对基线） | 40.0 | 25.0 | 15.0 | 10.0 | 10.0 | 5.0 | 105.0 |
| **v3（+ 通用性加固与防溢出；含基线对照）** | **40.0** | **25.0** | **15.0** | **10.0** | **10.0** | **5.0** | **105.0** |

- 有基线对照的 v3：基线 17.36 → v3 105.0（Δ +87.64，本地分）；实际效果 12.18/40 → 40/40。
- 关键差异：基线占位符标题 0/5、正文 11pt、主题字体与配色不继承、缺 5 个契约字段、无预览；v3 占位符标题 12/12、正文实测 18pt、母版页脚/版式/主题字体/主题配色/页面尺寸 5 项全继承、审计 `all_pass=true`、PDF 12 页与幻灯片一致、契约 9 字段全部真实值填充。
- 通用性压力测试（本地）：另造一篇**无编号章节、竖线题注**的英文替代论文并故意传入**不存在的 figures 目录**，v3 正常产出 10 页、不崩溃、缺图不补造，状态如实降级 `partial` 并在 `uncertainty` 记录 `figures_dir_missing` 与审计未过项。
- 局限（如实说明）：本地评测是结构/规则核验，不判断页面美观与讲述质量；本地案例为自建复刻案例，平台 3 个固定案例的模板/论文不同，最终以平台评分为准；Linux 容器下预览依赖 LibreOffice（本机实测为 Windows PowerPoint COM，LibreOffice 分支已加独立 profile 重试但未在本机实测）。
