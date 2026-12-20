# 好任务

- **面向什么**：Q8「论文转学术 PPT」——把一篇科研论文按给定学术模板组织成**主线成立、页页可回溯、模板可继承、可编辑可放映**的学术汇报，而不是把摘要/正文按段落切块贴进页面。
- **典型输入**：论文 PDF（或 TeX/文本）＋ 学术汇报模板 `.pptx`（母版页脚/版式/主题字体/主题色/页面尺寸/样例页）＋ 受众、时长、页数上限、语言、正文字号下限等约束（`case.json` 的 `constraints` 与 `output_contract`）。
- **期望产出**：可编辑 `deck.pptx`（标题/正文走版式占位符、图片等比、原生表格、逐页 notesSlide 讲稿）、页级 `slide_plan` 与 `evidence_map`、真实渲染 `preview.pdf`/PNG、`render_log`、`template_used`、`verification`，以及运行时按 `output_contract` 动态对齐的 `result.json`。
- **明确不处理**：论文精读结论生成、科研绘图本身的图形设计与美化、学术写作润色；也不改模板母版/主题做再设计。
- **为什么值得做**：通用 Agent 做"论文转 PPT"常见失败是结构搬运而非重写——主线丢失、图表编号与正文错位、把示意图当实验数据、数值/单位被改写、备注复述页面、模板页脚/配色被覆盖、换机渲染字体崩版。本作品把"契约读取 → 论文证据抽取 → 图表编号对齐 → 页级证据绑定 → 模板占位符生成 → 真实渲染 → 自检 → 动态契约交付"做成可复跑链路，把模型判断集中在"页级主张与讲稿改写"。

# 好作品

- **入口与两步走**：`SKILL.md` 给出 H1–H12 硬规则、Step 0–8 流程、异常处置表、自查清单与"按评语快速迭代"映射。最短用法是：
  1) `run_pipeline.py` 一键跑通（草稿 → deck → 预览 → 自检 → result）；
  2) **打开 `work/deck_spec.json`，把每页 bullets/notes 改写成目标语言（默认中文）**，再跑同一命令（已有 spec 不被覆盖）。只跑第 1 步只是草稿，`check_deck.language_style` 会提示未完成 Step 4。
- **脚本分工（提交包 `scripts/` 11 个文件，纯标准库、无第三方依赖）**
  - `inspect_inputs.py`：读 `output_contract` 与约束；抽模板事实（版式/占位符几何/母版页脚/主题/页面尺寸/样例页）与论文逐页文本（`pdftotext`→PyMuPDF/pypdf→tesseract OCR 兜底）；无模板时用内置空白 16:9 模板兜底并如实记录。
  - `analyze_paper.py`：抽章节树/角色、图/表题注（页码、是否 schematic）、逐句语料、数值事实、**表格行列事实**、研究问题/背景缺口/局限/结论。
  - `extract_figures.py`：`pdfimages` 按页序＋题注顺序对齐图号；**无位图/矢量图时按 `pdftotext -bbox` 定位题注行并 `pdftoppm` 裁切图区**（`method=page_crop_bbox`）；最后才退化到 `figures_dir` 模糊匹配并标明 method。
  - `draft_spec.py`：按主线九要素起草（claim/evidence/notes/figures/**table**），自动生成**原生表格页**（`Table N` 的列/行直接进 PPT 表格），关键小数/百分数缺失时补备查页；页数超限按优先级裁剪并合并相邻结果页（合并时保留最多 2 张图）。
  - `polish_spec.py`：保守清理（去截断省略号/悬空词、去重、示意图限定语、标题压缩、备注相似度兜底、表格行列按配置裁剪），不改数字/引用/定位，保留改写前备份。
  - `build_deck.py`：纯标准库 OOXML 在模板包上生成可编辑 pptx：移除模板样例页，保留母版/主题/页面尺寸；版式按"名称归一化→占位符语义"选择（兼容中文/自定义版式名与 4:3）；标题/正文占位符 idx 取自所选版式；图片等比（同页 2 图支持上下/并排）；**原生可编辑表格**（按列宽/字号自适应、超界截断并告警）；写真实 notesSlide（独立 notes theme，PowerPoint 可打开）；Linux 下主题字体缺失时用 `fc-list` 选可用中文字体并记录 `font_fallback`（主题 part 不改）。
  - `render_preview.py`：LibreOffice → PowerPoint COM → 内置兜底 PDF；导出 PDF/逐页 PNG，如实记录 `render_log`（backend/tool/files/fonts/耗时/降级）。
  - `check_deck.py`：20+ 项自检：模板五项继承、占位符标题、字号下限、越界、备注齐全与 Jaccard 分离、**通用主线结构判据**（按 role/证据/数值，不绑定任何具体论文）、关键数值覆盖率、可疑数值、图表引用真实（0 编造）、证据映射、evidence-页面引文对齐、示意图限定语、图片嵌入、**原生表格内容抽检**、语言风格提示、预览页数一致。
  - `finalize_result.py` + `contract_adapter.py`：运行时动态对齐 `output_contract`；按契约声明类型做形状适配；缺失/未知字段诚实降级 `partial`；打包 `usage_notes.md`、`reproduce.py`、`scripts/`、`assets/`。
  - `run_pipeline.py`：一键流水线；`case_id` 不一致自动备份旧 spec 并重新起草，防跨案例串稿。
- **可复用资源**：`references/` 7 份（使用说明、spec 字段与改写规则、主线/页序/讲稿、证据与数值规则、异常处置、评分对齐与迭代记录、最小调用示例）；`assets/` 含可调阈值 `deck_config.json`、角色文案/词表 `slide_patterns.json`、`evidence_schema.json`、`example_spec.json`（示意）、`notes_master.json`、`default_template.json`（兜底模板）。
- **边界**：不生成论文精读结论、不重绘插图；语言改写由 Agent 在 Step 4 完成；无 Office/LibreOffice 时预览降级并标 partial；视觉美观/动画不在范围。

# 好效果

- **验证环境**：Windows + Python 3.13（脚本只用标准库）；`pdftotext`/`pdfimages`/`pdftoppm` 与 PowerPoint COM 可用；本地测评器 `evaluators/run_eval.py`（Q8 口径 40/25/15/10/10+5）。
- **本地复刻案例（非平台正式案例）**：`evaluation/case_local` 合成论文（7 页、6 图 2 表）＋模板（16:9、母版页脚、3 张样例页）＋示意 `output_contract`。本地分只用于防退步、找缺陷、做 A/B，不预测平台分。
- **对照**：同输入/同模板/同契约下，无 Skill 基线（段落直贴、纯文本框无占位符、删母版页脚/主题字体、无备注/证据映射/预览）vs 加载 Skill（按 Step 4 改写后生成）：

| 版本 | 实际效果 /40 | 使用增益 /25 | 创新 /15 | 可靠 /10 | 生态 /10 | 本地合计 /105 | 自检 |
|-:|-:|-:|-:|-:|-:|-:|-:|
| 基线 | 20.34 | 0 | 2.90 | 0 | 0 | 23.24 | — |
| v1–v3 | 40.00 | 24.96 | 15.00 | 10.00 | 10.00 | 99.96 | 20→21/21 |
| v4 | 40.00 | 24.96 | 15.00 | 10.00 | 10.00 | 99.96 | **24/24** |

  - v4 新增压力验证：矢量图 PDF（无位图）自动裁切抽图 1/1；无模板输入走内置 16:9 兜底并真实 COM 渲染；4:3+中文版式名模板 8 页渲染通过；原生 Table 1 表格页被 PowerPoint COM 正常打开导出（12 页/633KB）。
  - 本地 5 分之差是本地评测器要求在"运行产物目录"出现 `GITHUB_URL.txt`；按原则不在运行产物伪造提交包文件（GitHub 链接只在 `submission/GITHUB_URL.txt`）。
- **平台侧实测**：首轮提交 `attempt 172146`（v3）由 Harbor 重放执行成功，平台分 **75/100**（`harbor_errors=0`，`outcome=partial`，评语为通用句 "Received and graded in full. Solid — refine for a more complete and rigorous solution."）。
- **v4 针对性修正（按该评语"更完整、更严谨"）**：
  1) 自检去掉了绑定具体化学论文的旧主线关键词——改为通用 role/证据/数值结构判据，避免在平台 3 个不同领域案例上误报失败并把 `status` 压成 `partial`；关键数值覆盖率阈值改为可配置 0.85、引用覆盖与编造拆开（编造仍 critical）。
  2) 论文表格从"文字罗列"升级为**原生可编辑 PPT 表格**（真实行列表格页），并支持同页双图（上下/并排），直接覆盖"大表格/多图并列"。
  3) 矢量图（真实论文常见）补 `pdftotext -bbox + pdftoppm` 图区裁切，避免平台案例图全缺。
  4) 无模板、中文字体缺失、扫描/加密 PDF 均有可追踪兜底。
  5) 文档补齐"最小调用示例"（`references/quickstart_example.md`，虚拟数据、标明示例）与迭代记录。
- **已知限制（如实）**：平台 3 个固定案例不公开，以上泛化性靠本地压力案例与代码审查保证；本地基线是模拟朴素流程而非平台真实基线；本地无"讲得好不好/美观度"评分，仍需人工看预览；网站侧出分后按 `references/rubric_alignment.md` §4 的"评语→改动文件/参数"映射与 `report/阶段报告-Q8.md` 决策表继续迭代。
