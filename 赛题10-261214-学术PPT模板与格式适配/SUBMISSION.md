# 提交说明 · Q10 学术 PPT 模板与格式适配

- 作品名：`academic-ppt-template-adapt`（学术 PPT 模板与格式适配 Skill）
- 版本：v4.0（2026-12-21，平台首轮 72/100 后的第一次修改）
- 提交目录：`261214_Q10/submission/`（内容与 `261214_Q10/v4/` 一致，共 16 个纯文本文件）
- GitHub：见 `GITHUB_URL.txt`（仓库 `bohr-challenge-products-261126` → `赛题10-261214-学术PPT模板与格式适配`）
- 运行入口：`bash run.sh`（默认 `/input/case.json`、`/input` → `/app/output`、`/app/work`）；等价于 `python scripts/run_pipeline.py --case /input/case.json --input /input --out /app/output --work /app/work --skill-dir <Skill 根目录>`

---

## 一、好任务

真实科研组的组会/答辩/会议汇报几乎都在**给定模板**里完成：校院模板、会议模板、课题组模板规定了母版页脚、版式、主题字体配色、页面尺寸与字号下限。裸模型或通用 PPT 工具最常见的交付问题是：论文原文整段粘进默认模板、母版与版式没有真正继承、文本框溢出后靠把字号压到不可读来硬塞、图片被拉伸变形、图号与正文引用错位、只改前三页后面还是旧模板、导出后字体替换或图片丢失。

这些问题的共同点是“看起来像一份 PPT，但进不了真实科研流程”。本题要求做一个可被 Agent 调用的 Skill：读论文与模板 → 真正套用模板（版式占位符 + 母版/主题继承 + 页脚规则）→ 受约束排版（字号下限、固定版心、多图等比缩放、整册一致）→ 交付可编辑 pptx、真实渲染预览、页级证据映射、模板套用与逐页偏差记录、覆盖运行时契约的 `result.json`。它值得做，是因为评测不看“生成了多少页”，而看三件事能否被他人复跑核对：模板是否真实套用、页内内容与源论文/图表是否对得上、整册版式与导出是否一致。

## 二、好作品

**方案**：纯 Python 3.10+ 标准库实现的 OOXML 适配层（不依赖 python-pptx），以“模板包只读 + 重建 slide/notesSlide”的方式保证继承关系真实发生；`run.sh` 一键入口自动定位 Skill 根目录。

| 步骤 | 脚本 | 做什么 |
|-|-|-|
| 1 契约与模板 | `run_pipeline.py` / `inspect_template.py` | 先读 `/input/case.json` 的 `output_contract` 与 `constraints`（页数上限、字号下限、页脚、语言）；解析模板版式清单、占位符结构、主题字体/配色、母版页脚、页面尺寸 |
| 2 论文抽取 | `extract_paper.py` | 文本抽取多级回退（pdftotext → PyMuPDF → pypdf → 同名 txt）；解析章节（含未编号常见节名）、图/表题注（兼容 `:` `.` `|`）、页码与关键数值候选 |
| 3 页级大纲 | `draft_outline.py` | 封面→背景与问题→方法→逐图结果页→参数表→局限→结论；图表素材按题注语义匹配（未命中退回 `fig{N}/figure_N` 或顺序）；示意图（schematic/illustration）明确标注；**`constraints.language=en` 时标题/标签/讲稿全链路切英文**；无方法/无结果节或无图表素材时有兜底页 |
| 4 建 deck | `build_deck.py` | 复制模板包并删除样例页，按占位符结构选封面/内容版式（竖排版式扣分，中文版式名可识别）；标题/正文写 `<p:ph>` 占位符；**版心矩形按模板页面宽高的固定比例计算（4:3 与 16:9 均不越界）**；标题 28pt（封面 36pt）、正文 18pt（≥ 下限 16pt）；图片按原宽高比 contain 装入右侧容器；写入真实备注页（独立 theme2 的 notesMaster）；按容器宽高估算换行，超限只裁文本**不缩字号** |
| 5 渲染与审计 | `render_preview.py` / `audit_deck.py` | LibreOffice（容器内独立 profile 重试）或 Windows PowerPoint COM 真实导出 PDF/PNG，不可用则如实 `tool_missing=true`、不伪造；审计脚本独立解析产物 OOXML，核对母版页脚、版式、主题字体/色、占位符比例、字号、字体合规、越界、标题位置一致、正文净字号档、备注分离度、图片真实性与等比（无图论文图片项记 n/a） |
| 6 契约结果 | `contract_adapter.py` | 动态读取 `output_contract`（不硬编码字段名）：别名/语义槽 + 语义词根兜底映射，按声明类型转形；缺值按类型留空并降级 `status=partial`，不拿空壳冒充成功；输出 `result.json`（含 `case_id/status/summary/sources/uncertainty/changes`）与 `_contract_report.json` |

**输入输出**：输入为 `case.json`（契约与约束）、`paper.pdf`/`paper.txt`、`template.pptx`、`figures/`；输出在 `/app/output`：`deck.pptx`、`preview.pdf`、`preview_slideNN.png`、`result.json`、`_contract_report.json`，并把 Skill 自身文本材料（`SKILL.md`、`references/`、`assets/`、`scripts/`、`run.sh`、`GITHUB_URL.txt`）一并打包进产物目录，形成可独立复核的自包含包。

**适用条件与边界**：适用于给定论文 + 必须套用模板的学术汇报/模板迁移/换模板重排；不重绘图表、不生成科学数据、不改模板母版主题；示意图与实验数据严格区分；所有数值照录原文/原表。

**可调结构与二次迭代空间**：阈值与策略集中在 `assets/template_rules.json`（或被 `constraints` 覆盖），版式选择/版心/字号在 `build_deck.py` 的 `box_rects` 与常量，内容唯一入口是 `work/outline.json`（Agent 可改写后 `--outline` 只重跑 4–6 步）；每次运行都在 `result.json.changes` 记录“改了什么、为什么”，`uncertainty` 记录降级事实，便于按平台评语单点调整并回滚。

**使用说明**：`SKILL.md`（快速开始、触发条件、硬规则 H1–H7、流程、脚本清单、异常处理、自检复跑、最小示例、版本维护）；`references/usage.md`（适用/限制/边界/依赖/示例/维护/版本、最小调用示例、异常处置表、复跑与确定性）。

## 三、好效果

**平台结果（第 1 轮，v3.0）**：已提交 attempt 172223 并出分 **72/100**（平台摘要：“Received and graded in full. Solid — refine for a more complete and rigorous solution.”）。评语未给出分项细目，按题面评分维度推断，最可能的失分点是**未知固定案例的通用性**（不同页面比例/中文版式名/英文论文/不同图表命名/不同契约字段名）与**真实执行环境的可用性**。因此 v4.0 做了一次目标明确的加固（见下），本地无退步。

**本地对照（同一案例输入，同一本地评测器口径 40/25/15/10/10+5，仅用于防退步与找缺陷，不代表平台分）**：

| 产物 | 实际效果 40 | 使用增益 25 | 创新 15 | 可靠 10 | 生态 10 | GitHub 5 | 合计 /105 |
|-|-:|-:|-:|-:|-:|-:|-:|
| 无 Skill 基线（默认空白稿、普通文本框 11pt、5 页、无备注/无图/无渲染、result 仅 4 字段） | 12.18 | — | 2.38 | 1.0 | 0 | 0 | 15.56（单独） / 17.36（配对） |
| v1（模板继承 + 占位符排版 + 渲染 + 审计 + 契约） | 40.0 | 0 | 10.75 | 4.0 | 1.4 | 0 | 56.15 |
| v2（+ 文档/规则/自包含打包/短标题，配对基线） | 40.0 | 25.0 | 15.0 | 10.0 | 10.0 | 5.0 | 105.0 |
| v3（+ 通用性加固与防溢出；首轮平台 72/100） | 40.0 | 25.0 | 15.0 | 10.0 | 10.0 | 5.0 | 105.0 |
| **v4（本轮；+ 4:3/中文版式、英文案例、图号兜底、契约模糊槽、run.sh）** | **40.0** | **25.0** | **15.0** | **10.0** | **10.0** | **5.0** | **105.0（Δ +87.64）** |

**本轮 v4.0 修改（对应假设 → 证据）**：

| # | 假设（为何会失分） | 修改 | 本地验证 |
|-|-|-|-|
| H1 | 平台固定案例可能含 4:3 或中文版式名/竖排版式的模板；v3 版心写死 16:9 英寸坐标，换比例会越界或选错竖排版式 | 版心全部改按页面宽高比例（`box_rects`，4:3/16:9 通用）；`vertical/竖排/垂直` 版式扣分，`Title and Content/标题和内容` 加分 | 自造 4:3 + 中文版式名 + 垂直干扰版式模板：选中『标题幻灯片/标题和内容』，10 页全部审计通过、0 越界 |
| H2 | 固定案例可能为英文论文/`language=en`；v3 页面标题与讲稿恒为中文，与语言约束冲突 | `draft_outline` 增加中/英语言包（页标题、图表短标签、示意图说明、讲稿备注、role） | 英文替代论文案例：10 页标题/notes 全英文，示意图说明英文，数值照录 |
| H3 | 图表素材命名规则未知；v3 语义匹配失败会漏图 | 语义打分未命中时退回 `fig{N}/figure_N` 命名或同序号文件 | 英文案例 4/4 图匹配成功（含 performance/stability 区分） |
| H4 | 论文可能无图无表；v3 审计硬要求 ≥1 图，会误判失败并降级 partial | 审计 `expect_figures`：大纲无图页时图片项记 n/a 并说明 | 缺图目录压力测试：仍诚实 `partial`（不补造、有 uncertainty）；无图大纲则不会因图片项失败 |
| H5 | 运行时契约字段名可能与本地样例不同；v3 别名未命中会留空 → partial | `contract_adapter` 增加语义词根兜底槽映射（notes/evidence/audit/verification/render_log/previews/slide_plan/deck/template…） | 9 个未知字段名（`slides_pptx_path`、`presentation_notes`、`deviation_log` 等）全部由真实值填充，0 缺失 |
| H6 | 平台由 Harness 以未知工作目录调用 Skill；相对入口可能找不到脚本 | 新增 `run.sh`（自动定位 Skill 根目录、默认 `/input`→`/app/output`、环境变量可覆盖），SKILL.md 增加绝对路径快速开始与 `python --version` 检查 | `bash 261214_Q10/v4/run.sh` 本地跑通（status=success, 12 页, 审计通过） |

**局限（如实说明）**：平台隐藏 rubric 未公开分项，72 分的扣分点无法逐项对应，上述为基于题面与运行方式的假设性加固；本地评测是结构/规则核验，不判断页面美观与讲述质量；本机预览为 PowerPoint COM，Linux 容器下依赖 LibreOffice（已加独立 profile 重试但未在本机实测）。
