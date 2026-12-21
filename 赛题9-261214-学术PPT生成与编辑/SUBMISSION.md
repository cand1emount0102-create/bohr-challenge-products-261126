# 好任务

- **面向什么**：Q9「学术 PPT 生成与编辑」——从论文正文/结果段落/提纲出发，先做**内容取舍与页序规划**（每页一个主张、明确叙事角色），再支持**多轮内容编辑**（压缩/扩写/换受众/换语言/图表插入/页序调整），要求**版本可比对**（改了什么、为什么、如何回退）、**模板约束继承**与**真实导出渲染**。
- **典型输入**：论文 PDF（或 TeX/文本）＋（可选）学术模板 `.pptx` ＋（可选）既有 `starting_deck.pptx` ＋约束（`audience` / `duration_minutes` / `slide_limit` / `language` / `min_body_pt` / `footer_text` / `required_elements`）＋`case.json` 的 `output_contract`。
- **期望产出**：可编辑 `deck.pptx`、逐页 `slide_plan`（含叙事角色与 `time_sec`）、`evidence_map`、`speaker_notes`、真实 `rendered_previews`、`render_log`、`template_used`、`verification`（含 `per_slide` 逐页核对），以及 Q9 专有的 `version_history`（每版 what/why/rollback）、`edit_log`（逐页 before/after/change/reason）、`edit_summary`（编辑不变量）、`slide_gold`（页级金标准）、`chart_policy`（图表插入策略）、`run_log`（流水线步骤日志）；`result.json` 字段由运行时 `output_contract` 动态对齐。
- **明确不处理**：论文精读结论生成、科研插图的重新绘制与美化、论文写作润色；也不改模板母版/主题再设计。
- **为什么值得做**：通用 Agent 做"论文转 PPT + 改稿"常见失败——只出一版不记改动、说不清"改了什么/为什么/怎么回退"；结构搬运而非叙事重写；图表编号与论文题注错位；示意图被当实验数据；编辑时把关键数值/引用弄丢；备注复述页面；模板页脚/配色被覆盖；导出字体崩版或无法打开；换到英文/非化学论文就中英混排或误报关键检查。本作品把"契约读取 → 论文证据抽取 → 图表编号对齐 → 页级证据绑定 → 模板占位符生成 → 版本化编辑（v1→v2，快照/逐页 diff/回退）→ 真实渲染 → 26 项自检 → 动态契约交付"做成可复跑的确定性链路，**并对中/英与任意学科、缺失模板、缺 Office 渲染等隐藏差异做了通用化与降级防护**。

# 好作品

- **入口与分工**
  - `SKILL.md`：H1–H15 硬规则（契约先行/一页一主张/数值不改写/图表不张冠李戴/示意不冒充数据/页页可回溯/备注不复述/模板不覆盖/诚实状态/交付即证据/版本可回退/可复跑不编造/**语言与学科无关**/**页级核对与时间分配**/**渲染跨平台**）、Step 0–9 流程、脚本失败处置表、异常处理表、自查清单、最小示例，以及**按评语快速迭代映射**。
  - `scripts/inspect_inputs.py`：读 `case.json` 的 `output_contract`/约束（兼容 paper/pdf/manuscript、template/template_pptx、starting_deck/existing_deck 等多套键名与自动扫描），抽模板事实、论文逐页文本与 `starting_deck`；**无可用模板时调用 `mini_template.py` 合成默认 16:9 模板兜底并如实记录降级**。
  - `scripts/analyze_paper.py`：抽章节树与角色、图/表题注（页码、是否 schematic）、逐句语料、数值事实（含表格数值）、高优先级数值、研究问题/局限/结论句。
  - `scripts/extract_figures.py`：用 `pdfimages` 按 PDF 页序 + 题注顺序对齐图号（不按素材文件名猜），失败才退化模糊匹配并标 `method`。
  - `scripts/draft_spec.py`：按主线要素起草 v1 `deck_spec.json`；**按 `constraints.language` 生成中/英文案**（`slide_patterns` 的 `*_en` 字段、标题/讲稿/图注前缀、结果角色归类均为通用双语句表，不写死某学科关键词）；未引用章节/图表以"另见/See also"挂到方法或背景页；关键数值优先上屏（阈值 0.85、引用覆盖 0.70 可调）。
  - `scripts/import_deck.py`：就地编辑模式——把既有 `starting_deck` 解析为 spec。
  - `scripts/edit_deck.py`（Q9 核心）：版本化编辑引擎：`merge_figure`（示意图页并入方法页，保留图号绑定与示意限定词）、`drop_slide`（删备查页前把独有数据以原句并入结论页）、`compress`（保留数值/单位）、`rewrite`/`replace_bullets`/`set_title`（受众/语言改写，文案随语言切换）、`add_figure`；产出 `versions/v1|v2/deck_spec.json`、`edit_log.json`、`version_history.json`、`edit_summary.json`（`invariants`）；`--rollback vN` 回退。
  - `scripts/build_deck.py`：纯标准库 OOXML 在模板包上生成可编辑 pptx：保留母版/主题/尺寸，移除样例页，占位符标题/正文，图片等比嵌入右侧版位并加**可见图注**（`图注 | Fig. N 短题注` / `Caption | …`，截断在词边界），真实 notesSlide（含独立 notes theme），16–20pt 正文 / 26–30pt 标题自适应；**东亚字体跨平台探测**（模板 ea → Windows Microsoft YaHei 或 Linux/macOS `fc-list` 选 Noto/WenQuanYi 等）。
  - `scripts/mini_template.py`：无模板时合成最小 16:9 模板（`Title Slide` + `Title and Content`，1 张样例页），避免"无模板即无交付"。
  - `scripts/render_preview.py`：LibreOffice → PowerPoint COM → 内置兜底 PDF；导出 `preview.pdf` 与逐页 PNG，如实记录 `render_log`（backend/tool/files/fonts_used/耗时/降级）。
  - `scripts/check_deck.py`：26 项自检——模板继承、占位符标题、字号、越界、备注齐全与 Jaccard 分离、**主线要素（按结构角色 + 通用双语关键词判定，不绑定学科）**、关键数值覆盖（阈值可调）、可疑数值、图表引用真实、证据映射逐页有效、证据与页面引文对齐、示意图标注、图片嵌入、预览页数，以及 Q9 专有的**叙事角色覆盖（按语言选 `plan_role/plan_role_en`）**、**版本记录**、**逐页 diff**、**编辑不变量**、**真实嵌图与图源绑定（按 `n_fig_files` 取期望，不误杀）**；并输出 `verification.per_slide` 逐页审计与 `critical_failed`。
  - `scripts/finalize_result.py`：用 `contract_adapter.py` 动态对齐 `output_contract`；输出 `version_history`/`edit_log`/`slide_diff`/`edit_summary`、`slide_plan`（叙事角色 + `time_sec` 时间分配 + `page_diff`）、`slide_gold.json`、`chart_policy.json`、`run_log.json`、`usage_notes.md`、`reproduce.py`，并打包 `scripts/`、`assets/`、`versions/`。
  - `scripts/run_pipeline.py`：9 步一键流水线（**鲁棒版**）：任一步失败不中止，记录 rc/耗时/日志到 `work/pipeline_log.json`（→ `run_log.json`）；spec 不可用时 `fallback_spec` 生成 8 页诚实占位骨架；**最后总是执行 finalize**，缺 deck/verification 时写 `critical_failed` 并标 `status=partial`。
  - `references/` 7 份（usage / deck_spec_schema / narrative_arc / evidence_rules / edit_ops / failure_modes / rubric_alignment）；`assets/` 可调阈值（`deck_config.json`，含 `key_number_coverage_min`/`refs_coverage_min`/`show_figure_caption`/`caption_pt`/`ea_fallbacks_cross_platform`）、角色映射（`slide_roles.json` 中英 `plan_role`/`plan_role_en`）、文案与词表（`slide_patterns.json` 中英 `default_title*/notes*_en`）、编辑说明与示例。
- **主流程**：`inspect_inputs → analyze_paper → extract_figures → draft_spec（或 import_deck）→ [Agent 审阅改写 v1 spec] → edit_deck（按 edit_plan.json 或 --auto 编辑为 v2，留版本记录/逐页 diff/回退说明）→ build_deck → render_preview → check_deck → finalize_result`。
- **判断规则**
  - 一页一主张；主线要素落到页（封面/背景与问题/方法/结果主题页/局限/结论）；`slide_plan.role` 写叙事角色（随语言）。
  - 数值与图表编号只信论文原文；图号以 PDF 题注页序为准；示意图必须写"示意/非实验数据"；图表插入策略写进 `chart_policy.json`（示意图/数据图原图引用，表格数值可作重绘数据源）。
  - 编辑必须可追溯：每次改动有 `before/after/change/reason`，每版有 `what/why/rollback`，快照可 `--rollback`；编辑前后数值与引用不丢失（`invariants`）。
  - 模板只继承不覆盖（缺失时合成兜底并标 `partial`）；备注写"怎么讲"且不复述页面；渲染与自检如实记录，降级写 `partial`。
- **怎么复用**：换论文/模板/受众只需改输入；语言/受众/删并页等编辑写在 `work/edit_plan.json`；阈值在 `assets/deck_config.json`；角色名/文案在 `slide_roles.json` 与 `slide_patterns.json`；脚本只用 Python 标准库。
- **边界**：不生成论文精读结论、不重绘插图；草稿语言改写依赖 Agent；无 Office/LibreOffice 时预览降级为内置轻量 PDF（`render_log.status=partial`）；无模板时使用合成默认模板（`template_used.synthetic=true`、`status=partial`）；视觉美观与动画不在范围。

# 好效果

- **验证环境**：Windows，Python 3.13（脚本只用标准库）；`pdftotext`/`pdfimages`/`pdftoppm` 与 PowerPoint COM 可用（真实渲染导出 PDF/PNG）；本地测评器 `evaluators/run_eval.py Q9`（40/25/15/10/10+5 口径）。
- **本地复刻案例（非平台正式案例）**：`cases/case_Q9.json` — 合成论文（7 页、6 图 2 表）＋模板（16:9、母版页脚、3 张样例页）＋约束（14 页上限、20 分钟、zh-CN、正文 ≥16pt）＋9 字段契约；本地分只用于防退步、找缺口、做 A/B，不预测平台分。
- **配对对照（同输入、同模板）**：无 Skill 基线（`runs/q9_baseline`，段落直贴 6 页、无角色/讲稿/图表/版本记录/预览）**14.81/105**；本 Skill 主案例 **实际效果 40.0/40、使用增益 25.0/25、创新 15.0/15、可靠 10.0/10、生态 10.0/10，合计 100.0/105（Δ +85.19）**；缺的 5 分是本地评测器要求在运行产物目录出现 `GITHUB_URL.txt`——本作品不在运行产物伪造提交包文件。
- **v2 通用化回归（本地，均 26/26 自检、9/9 契约字段齐全）**
  - 主案例（zh-CN）：`status=success`，10 页 deck、PowerPoint COM 渲染 10 页 PDF+10 PNG，100.0/105。
  - 英文案例（`language=en`）：全部英文文案、无中英混排（`slide_plan` 无 CJK 字符）、26/26、`status=success`。
  - 页数收紧（`slide_limit=8`）：自动压到 8 页，数值/引用不丢，26/26、`status=success`。
  - 既有 deck 导入（`starting_deck` 给定）：走 `import_deck` 路径，26/26、`status=success`。
  - 无模板（仅论文 PDF）：合成默认 16:9 模板兜底，仍产出 10 页 deck 与 10 页预览，`template_used.synthetic=true`、`status=partial`（如实降级）。
  - 无论文（仅模板）：`fallback_spec` 产出 3 页诚实骨架，`status=partial`；流水线 9 步全部记账（失败步骤写 `failed_steps`，仍执行 finalize）。
- **具体可核对的观察**
  - 论文 PDF 实际题注：Fig. 1=EXAFS/XPS、Fig. 2=schematic、Fig. 3=光学、Fig. 4=性能、Fig. 5=机理、Fig. 6=稳定性；`extract_figures.py` 用 `pdfimages` 页序对齐得到同样编号（6/6），页面引用与可见图注一致；示意图页标注"示意"限定词。
  - `deck.pptx` 10 页（v1 12 页 → 编辑后 10 页），`preview.pdf` 10 页与幻灯片一致；备注 10/10 写入 notesSlide；图片页右下有可见图注（`图注 | Fig. N 短题注`）。
  - `result.json` 9 个契约字段全齐、`_contract_report.json` 无 defaulted/missing；`slide_plan` 每页含叙事角色、`time_sec`（合计 ≈ 1200 秒）与 `page_diff`；`version_history` v1/v2 各含 what/why/rollback；`edit_log` 4 条逐页 diff 带 reason；`invariants` 无丢失数值/引用；真实嵌图 6 张且图源绑定。
  - 新增证据文件：`slide_gold.json`（10 页逐页 claim / must_numbers / must_refs / source_locator / figures_embedded / verified）、`chart_policy.json`（8 个图表项：示意图与数据图 `reference_original_only`，`Table 1` `redrawable_from_table`）、`run_log.json`（9 步 rc/耗时/日志）、`verification.per_slide`（10 页逐项核对）。
- **平台检验记录（如实）**：v1 提交平台 attempt 172192 得 **69.33/100（partial，通用评语）**，与本地 100/105 存在明显落差 → 判定 v1 过拟合本地化学论文/Windows Office/固定阈值，v2 按上述 8 项做了通用化与鲁棒性加固；v2 平台分待出分后补记。
- **已知失败/限制（如实）**
  - 本地案例是合成复刻，非平台正式案例；平台隐藏案例的论文/模板/受众可能不同，换模板后需重核版式名与版位阈值（脚本已做版式名归一化与占位符语义回退）。
  - 本地基线是模拟的朴素一次性产物，非平台真实无-Skill 基线；本地无"讲得好不好/美观度"评价。
  - 本地评测不把 GitHub 5 分计入运行产物（提交包根目录的 `GITHUB_URL.txt` 需先上传仓库后由 `工具/make_github_url.py Q9` 生成）。
  - 无模板时合成的默认模板仅含两种版式、无原模板页脚；无 LibreOffice/Office 时渲染为内置轻量 PDF（不含中文与图片，仅保证可打开与页数），两种降级均会写 `status=partial`。
