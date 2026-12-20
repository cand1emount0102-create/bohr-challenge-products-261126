# 好任务

- **面向什么**：Q9「学术 PPT 生成与编辑」——从论文正文/结果段落/提纲出发，先做**内容取舍与页序规划**（每页一个主张、明确叙事角色），再支持**多轮内容编辑**（压缩/扩写/换受众/换语言/图表插入/页序调整），要求**版本可比对**（改了什么、为什么、如何回退）、**模板约束继承**与**真实导出渲染**。
- **典型输入**：论文 PDF（或 TeX/文本）＋学术模板 `.pptx`（母版页脚/版式/主题字体与色/页面尺寸）＋（可选）既有 `starting_deck.pptx` ＋约束（`audience` / `duration_minutes` / `slide_limit` / `language` / `min_body_pt` / `footer_text` / `required_elements`）＋`case.json` 的 `output_contract`。
- **期望产出**：可编辑 `deck.pptx`、逐页 `slide_plan`（含叙事角色）、`evidence_map`、`speaker_notes`、真实 `rendered_previews`、`render_log`、`template_used`、`verification`，以及 Q9 专有的 `version_history`（每版 what/why/rollback）、`edit_log`（逐页 before/after/change/reason）、`edit_summary`（编辑不变量）；`result.json` 字段由运行时 `output_contract` 动态对齐。
- **明确不处理**：论文精读结论生成、科研插图的重新绘制与美化、论文写作润色；也不改模板母版/主题再设计。
- **为什么值得做**：通用 Agent 做"论文转 PPT + 改稿"常见失败——只出一版不记改动、说清不了"改了什么/为什么/怎么回退"；结构搬运而非叙事重写；图表编号与论文题注错位；示意图被当实验数据；编辑时把关键数值/引用弄丢；备注复述页面；模板页脚/配色被覆盖；导出字体崩版或无法打开。本作品把"契约读取 → 论文证据抽取 → 图表编号对齐 → 页级证据绑定 → 模板占位符生成 → 版本化编辑（v1→v2，快照/逐页 diff/回退）→ 真实渲染 → 26 项自检 → 动态契约交付"做成可复跑的确定性链路，把模型的判断集中在"页级主张、受众改写与编辑决策"。

# 好作品

- **入口与分工**
  - `SKILL.md`：H1–H12 硬规则（含 H11 版本可回退）、Step 0–9 流程、脚本失败处置表、异常处理表、自查清单、最小示例，以及**按评语快速迭代映射**（为网站出分后的二次修改预留）。
  - `scripts/inspect_inputs.py`：读 `case.json` 的 `output_contract`/约束，抽模板事实（版式/占位符几何/母版页脚/主题字体与色/页面尺寸/样例页）、论文逐页文本（`pdftotext`→PyMuPDF/pypdf 降级）与 `starting_deck`（若有）。
  - `scripts/analyze_paper.py`：抽章节树与角色、图/表题注（页码、是否 schematic）、逐句语料、数值事实（含表格数值）、高优先级数值、研究问题/局限/结论句，写 `paper_analysis.json`。
  - `scripts/extract_figures.py`：用 `pdfimages` 按 PDF 页序 + 题注顺序对齐图号（不按素材文件名猜），失败才退化模糊匹配并标 `method`。
  - `scripts/draft_spec.py`：按主线九要素起草 v1 `deck_spec.json`（claim/evidence/notes/figures；关键小数与百分数全覆盖；按原文句序排要点；页数超限时裁剪并保数值/引用）。
  - `scripts/import_deck.py`：就地编辑模式——把既有 `starting_deck` 解析为 spec（保留原母版/版式/备注/图片；图号按页面 `Fig. N` 引用绑定），供后续编辑与自检对照。
  - `scripts/edit_deck.py`（Q9 核心）：版本化编辑引擎。支持 `merge_figure`（示意图页并入方法页，保留 `Fig. N` 绑定与示意限定词）、`drop_slide`（删除备查页前把独有数据**以原句**并入结论页）、`compress`（压缩要点并保留数值/单位）、`rewrite`/`replace_bullets`/`set_title`（受众/语言改写）、`add_figure`（插入论文原图）。产出 `versions/v1|v2/deck_spec.json`、`edit_log.json`（逐页 before/after/change/reason）、`version_history.json`（what/why/rollback）、`edit_summary.json`（`invariants`：数值与图表引用编辑前后比对）；`--rollback vN` 从快照回退并记回退原因；结构编辑不适用时补做真实受众/节奏编辑而不是写空日志。
  - `scripts/build_deck.py`：纯标准库 OOXML 在模板包上生成可编辑 pptx：保留母版/主题/页面尺寸，移除样例页，标题/正文走版式占位符，图片等比嵌入右侧版位，真实 notesSlide（含独立 notes theme），16–20pt 正文 / 26–30pt 标题自适应，正文不溢出。
  - `scripts/render_preview.py`：LibreOffice → PowerPoint COM → 内置兜底 PDF；导出 `preview.pdf` 与逐页 PNG，如实记录 `render_log`（backend/tool/files/fonts/耗时/降级）。
  - `scripts/check_deck.py`：26 项自检——模板继承、占位符标题、字号、越界、备注齐全与 Jaccard 分离、主线要素、关键数值全覆盖、可疑数值、图表引用真实、证据映射逐页有效、证据与页面引文对齐、示意图标注、图片嵌入、预览页数，以及 Q9 专有的**叙事角色覆盖（narrative_roles）**、**版本记录（version_history）**、**逐页 diff（edit_diff）**、**编辑不变量（edit_invariants）**、**真实嵌图与图源绑定（chart_binding）**。
  - `scripts/finalize_result.py`：用 `contract_adapter.py` 动态对齐 `output_contract`；输出 `version_history` / `edit_log` / `slide_diff` / `edit_summary`、`slide_plan`（`role` 为叙事角色 + `page_diff`）、`usage_notes.md`、`reproduce.py`，并打包 `scripts/`、`assets/`、`versions/`。
  - `scripts/run_pipeline.py`：9 步一键流水线（inspect → analyze → figures → draft|import → **edit/version** → build → render → check → finalize）；已有 v2 交付版默认保留；`--redraft` 重置版本重来；`--edits` 指定编辑计划；自检 critical 未过也如实产出 `status=partial` 并提示回退命令。
  - `references/` 7 份（usage / deck_spec_schema / narrative_arc / evidence_rules / edit_ops / failure_modes / rubric_alignment）；`assets/` 可调阈值（`deck_config.json`）、角色映射（`slide_roles.json`）、文案与词表（`slide_patterns.json`）、编辑说明（`edit_playbook.json`）与示例（`example_spec.json`、`example_edit_plan.json`）。
- **主流程**：`inspect_inputs → analyze_paper → extract_figures → draft_spec（或 import_deck）→ [Agent 审阅改写 v1 spec：中文化要点/改写讲稿，不改数字/单位/图号/定位] → edit_deck（按 edit_plan.json 或 --auto 编辑为 v2，留版本记录/逐页 diff/回退说明）→ build_deck → render_preview → check_deck → finalize_result`。
- **判断规则**
  - 一页一主张；主线要素落到页（封面/背景与问题/方法/结果-结构/光学/性能/机理/稳定性/局限/结论）；`slide_plan.role` 写叙事角色。
  - 数值与图表编号只信论文原文：关键数值来自摘要/结果/局限/结论与表格中的小数/百分数；图号以 PDF 题注页序为准；示意图必须写"示意/非实验数据"。
  - 编辑必须可追溯：每次改动有 `before/after/change/reason`，每版有 `what/why/rollback`，快照可 `--rollback`；编辑前后数值与图表引用不丢失（`invariants`）。
  - 模板只继承不覆盖；备注写"怎么讲"（过渡/强调/追问）且不复述页面；渲染与自检如实记录，降级写 `partial`。
- **怎么复用**：换论文/模板/受众只需改输入；语言/受众/删并页等编辑写在 `work/edit_plan.json`（示例见 `assets/example_edit_plan.json`）；阈值在 `assets/deck_config.json`；角色名/文案在 `assets/slide_roles.json` 与 `slide_patterns.json`；脚本只用 Python 标准库。
- **边界**：不生成论文精读结论、不重绘插图；草稿语言改写依赖 Agent；无 Office/LibreOffice 时预览降级为内置轻量 PDF（`render_log.status=partial`）；视觉美观与动画不在范围。

# 好效果

- **验证环境**：Windows，Python 3.13（脚本只用标准库）；`pdftotext`/`pdfimages`/`pdftoppm` 与 PowerPoint COM 可用（真实渲染导出 PDF/PNG）；本地测评器 `evaluators/run_eval.py Q9`（40/25/15/10/10+5 口径）。
- **本地复刻案例（非平台正式案例）**：`cases/case_Q9.json` — 合成论文（7 页、6 图 2 表）＋模板（16:9、母版页脚、3 张样例页）＋约束（14 页上限、20 分钟、zh-CN、正文 ≥16pt）＋9 字段契约；本地分只用于防退步、找缺口、做 A/B，不预测平台分。
- **配对对照（同输入、同模板）**：无 Skill 基线（`runs/q9_baseline`，段落直贴 6 页、无角色/讲稿/图表/版本记录/预览，最小 `result.json`）vs 有 Skill 实验组（`runs/q9_v3`）：
  - 基线：配对口径本地 **14.81/105**（单独评测 13.01/105），实际效果 12.26/40（契约 2/9 字段、关键数值 11/20、图表引用 0/5、版本记录 0 条、无逐页 diff、无预览/备注/证据映射）。
  - v1（9 步流水线 + 版本化编辑）：实际效果 **40.0/40**、使用增益 **25.0/25**、创新 **15.0/15**、可靠 **10.0/10**、生态 **10.0/10**，合计 **100.0/105**（Δ +85.19）；缺的 5 分是本地评测器要求在运行产物目录出现 `GITHUB_URL.txt`——本作品不在运行产物伪造提交包文件。
  - v2（要点按原文句序 + 备查页数据以原句并入结论页而非裸数字）：主案例 **100.0/105** 无退步，生成内容可读性提升（局限页按 First/Second/Third 顺序、结论页保留数据上下文与单位）。
  - v3（鲁棒性加固：`starting_deck` 导入把图片按页内 `Fig. N` 引用绑定、文件名无法判断时不丢绑定；结构编辑不适用时补做真实编辑；页数收紧到 8 页时合并结果页保留数值与"另见 Fig. N"引用链、示意图裁剪保留图号与"示意"限定词）：主案例 **26/26 自检、100.0/105**；`starting_deck` 导入路径 **26/26**；8 页收紧案例 **26/26、100.0/105**；自定义 `edit_plan.json` 验证 6 条逐页 diff（数值/引用 0 丢失）与 `--rollback v1` 恢复 12 页并追加回退记录。
- **具体可核对的观察**
  - 论文 PDF 实际题注：Fig. 1=EXAFS/XPS、Fig. 2=schematic、Fig. 3=光学、Fig. 4=性能、Fig. 5=机理、Fig. 6=稳定性；`extract_figures.py` 用 `pdfimages` 页序对齐得到同样编号（6/6），页面引用未张冠李戴；示意图页/示意限定词均标注。
  - `deck.pptx` 10 页（v1 12 页 → 编辑后 10 页），预览 `preview.pdf` 10 页与幻灯片一致（PowerPoint COM 真实导出）；备注 10/10 写入 notesSlide。
  - `result.json` 9 个契约字段全齐、`_contract_report.json` 无 defaulted/missing；`slide_plan` 每页含叙事角色（封面/背景与问题/方法/结果-结构/结果-光学/结果-性能/结果-机理/结果-稳定性/局限/结论）与 `page_diff`；`version_history` v1/v2 各含 what/why/rollback；`edit_log` 4 条逐页 diff 带 reason；`invariants` 无丢失数值/引用；真实嵌图 6 张且图源绑定（≥1KB 媒体）。
- **已知失败/限制（如实）**
  - 本地案例是合成复刻，非平台正式案例；平台隐藏案例的论文/模板/受众可能不同，换模板后需重核版式名与版位阈值（脚本已做版式名归一化与占位符语义回退）。
  - 本地基线是模拟的朴素一次性产物，非平台真实无-Skill 基线；本地无"讲得好不好/美观度"评价。
  - 本地评测不把 GitHub 5 分计入运行产物（提交包根目录的 `GITHUB_URL.txt` 需先上传仓库后由 `工具/make_github_url.py Q9` 生成）。
  - 尚未做平台提交；网站侧出分后的修改按 `references/rubric_alignment.md` 的"评语→改动映射"与阶段报告决策表执行（编辑集中在 `edit_plan.json` 与 `assets/*.json`）。
