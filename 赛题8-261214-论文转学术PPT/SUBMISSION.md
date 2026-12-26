# 好任务

- **面向什么**：Q8「论文转学术 PPT」——把一篇科研论文按给定学术模板组织成可讲、可查、可编辑的学术汇报幻灯片，而不是把摘要/正文段落切块贴进页面。
- **典型输入**：论文 PDF（或 TeX/文本/纯文本，`--paper-text` 可喂入平台文本工具结果）＋ 学术汇报模板 `.pptx`（母版页脚/版式/主题字体/主题色/页面尺寸/样例页）＋ 受众、时长、页数上限、语言、正文字号下限等约束（`case.json` 的 `constraints` 与 `output_contract`）。
- **期望产出**：可编辑 `deck.pptx`（标题/正文走版式占位符、图片等比、逐页 notesSlide 讲稿）、页级 `slide_plan` 与 `evidence_map`、真实渲染 `preview.pdf`/PNG、`render_log`、`template_used`、`verification`，以及运行时按 `output_contract` 动态对齐的 `result.json`；`result.json` 还内嵌**可核验证据包**（逐页逐字引文、数值回证、模板继承对账、增益数字、降级链）。
- **明确不处理**：论文精读结论生成、科研绘图的图形设计与美化、学术写作润色；不改模板母版/主题再设计。
- **为什么值得做**：通用 Agent 做"论文转 PPT"常见失败是结构搬运、主线丢失、图表编号与正文错位、示意图当实验数据、数值单位被改写、备注复述页面、模板被覆盖、伪造预览或假成功。本作品把"契约读取 → 骨架先行 → 论文证据抽取 → 逐字引文 → 证据闸门（引文/数值/覆盖，四态显式）→ 模板占位符生成 → 真实渲染（无则诚实 no_renderer）→ 24 项自检 → 动态契约 + 自包含证据包"做成可复跑的确定性链路，把模型判断集中在"页级主张与讲稿改写"。

# 好作品

- **入口与协议**
  - `SKILL.md`：**§0 执行协议**（先读契约 → `result.json` 骨架先行 → 每步落盘 → 广度优先 → 48 请求/700 秒熔断 → 写前 JSON 自检 → 不装包不编造）；§1 最短路径（2 次命令 + 1 次改写）与好/差对照；H1–H12 硬规则；10 步流水线表；证据闸门与四态；环境降级表；异常处理表；交付前清单。
  - `scripts/init_result.py`：按运行时 `output_contract` 先写 `result.json` 骨架（字段齐全、`status=in_progress`），中断时缺口一眼可见。
  - `scripts/inspect_inputs.py`：契约/约束/模板事实/论文文本；文本来源 `--paper-text` → `pdftotext -layout` → PyMuPDF → pypdf → 输入目录 txt 兜底，`backend` 如实记录。
  - `scripts/analyze_paper.py`：章节树与角色、图/表题注（页码、是否 schematic）、逐句语料、数值事实、**表格数值事实**、研究问题/背景缺口/局限/结论。
  - `scripts/extract_figures.py`：**PyMuPDF → pdfimages → figures_dir** 三档抽图，按 PDF 页序与题注对齐编号（不按素材文件名猜），`method`/`chain` 如实记录。
  - `scripts/draft_spec.py`：确定性草稿 `deck_spec.json`，每页附 **`quotes[]`**（原文句/表行/题注，逐字可在 `paper_pages.json` 命中）；关键小数与百分数全覆盖，表格参数按列归并成备查页。
  - `scripts/apply_narrative.py`：`work/narrative.json` 改写工作表（每页只暴露 `title/claim/bullets/notes`，其余为只读提示 `evidence/figures/keep_numbers/draft`）；填写后合并回 spec、写前校验（缺/丢数值、中文占比、备注复述、示意图限定、evidence 对齐、过长要点），并为改写后仍能在论文原文逐字命中的数字自动补上下文引文。
  - `scripts/evidence_gate.py`（新）：**三闸门**——`quote_gate`（引文逐字命中）、`numeric_gate`（页面小数/百分数/带单位数必须在本页 quotes 中逐字出现）、`coverage_gate`（有已验证引文的页占比）；四态显式 `enforced / skipped_not_provided / not_found / unreadable`。
  - `scripts/build_deck.py`：纯标准库 OOXML 在模板包上生成可编辑 pptx：移除样例页、保留母版/主题/页面尺寸；版式按"名称归一化 → 占位符语义"选择（兼容中文版式名与 4:3）；占位符 idx 取自所选版式；图片等比；真实 notesSlide（含独立 notes theme）；16–20pt 正文 / 26–30pt 标题自适应。
  - `scripts/render_preview.py`：LibreOffice → PowerPoint COM → 外部渲染器 PDF（`--pre-rendered-pdf` / `Q8_PRE_RENDERED_PDF`）→ 无则 `status=no_renderer`，**删除旧预览、不输出占用位假 PDF**；`attempts` / `degrade_chain` 逐级登记。
  - `scripts/check_deck.py`：24 项自检（模板五项继承、占位符标题、字号、越界、备注齐全与 Jaccard 分离、**通用结构主线**（不绑定具体领域）、标题匹配、关键数值全覆盖、可疑数值、引用 0 编造 critical / 覆盖率非 critical、证据定位、evidence-页面引文对齐、示意图限定、图片嵌入、预览页数或 no_renderer、语言提示非 critical、引文闸门结果）。
  - `scripts/gain_evidence.py`（新）：机器统计 `quote_verified_rate / numeric_backed_rate / slides_with_evidence / template_layout_match / manual_recheck_pages / reduction`；对照基线为 `naive_paste` 内部代理并明确 `baseline_type=internal_proxy`。
  - `scripts/finalize_result.py`：动态对齐 `output_contract`（含按声明类型转形、未知字段强降 `partial`）；在保留 8 个既有契约字段的同时增补 `deliverable`（逐页 `title/claim/bullets/figures/notes/evidence+quote/numeric_backed`、`slides_count`、`page_plan_summary`）、`gates`、`template_fit`（逐页 layout match + 5 项继承）、`gain_evidence`、`render`、`degrade_chain`、`changelog`；打包 `usage_notes.md`、`reproduce.py`、`scripts/`、`assets/`。
  - `scripts/run_pipeline.py`：一键 10 步（inspect → analyze → figures → draft → narrative → 证据闸门 → build → render → check → gain → finalize）；已有 `deck_spec.json`/`narrative.json` 不覆盖；`case_id` 变化自动备份并重起草；支持 `--paper-text` / `--pre-rendered-pdf`。
  - `references/` 9 份：usage、narrative_writing（逐字段写法+好/差对照）、evidence_and_gates（闸门/四态/修法）、quickstart_example（含新 result 结构）、deck_spec_schema（含 quotes）、narrative_arc、evidence_rules、failure_modes、rubric_alignment（维度落点+平台轨迹）；`assets/`：可调阈值、角色文案/标题词表、结构示意、最小示例、notesMaster。
- **判断规则**
  - 主线九要素落到页（封面/背景缺口/研究问题/方法/结果/局限/结论）；一页一个 claim；通用主线判据只看"角色+证据+数值"结构，换论文不误杀。
  - 数值与图表编号只信论文原文：关键数值 = 摘要/结果/局限/结论中的小数/百分数 ∪ 表格中的小数/百分数（`key_number_coverage_min=1.0` critical，不放宽）；图号以 PDF 题注页序为准。
  - 证据必须逐字：`quote_gate` 只归一化空白/断行连字符/标点旁空白；`numeric_gate` 要求页面数在本页 quote 中逐字出现；缺失如实 `unbacked`，不补造。
  - 示意图注明示意；备注写"怎么讲"（Jaccard < 0.55，≥8 字）；模板只继承不覆盖。
  - 诚实状态：无渲染器 → `render.status=no_renderer`；缺字段/关键自检失败 → `partial`；所有降级/提示写 `uncertainty` 与 `degrade_chain`。
- **怎么复用**：换论文/模板只换输入；阈值在 `assets/deck_config.json`（字号候选、页数、备注相似度、`evidence_coverage_min`、`zh_min_ratio`、`refs_coverage_min`），角色文案与标题词表在 `assets/slide_patterns.json`；脚本全标准库、无第三方依赖。

# 好效果

- **验证环境**：Windows，Python 3.13（脚本只用标准库）；`pdftotext`/`pdfimages`/`pdftoppm` 与 PowerPoint COM 可用（真实渲染）；PyMuPDF/pypdf 未安装时走 poppler 路径。本地评测器 `evaluators/run_eval.py`（Q8 口径 40/25/15/10/10+5）。
- **本地复刻案例（非平台正式案例）**：`261214_Q8/evaluation/case_local` 合成论文（7 页，6 图 2 表）＋模板（16:9、母版页脚、3 张样例页）＋示意 `output_contract`；本地分只用于防退步、找缺陷、做 A/B，不预测平台分。
- **做了什么对照**：同输入、同模板、同契约下，无 Skill 基线（段落直贴、纯文本框无占位符、删母版页脚并把主题字体改 Arial、无备注/无证据映射、最小 result.json，本地 23.24/105，配对 25.04）vs 加载 v7（Agent 按 SKILL 填写 `narrative.json` 后生成）。
- **v7 实测（主案例，改写后）**
  - `check_deck` **24/24**（critical 全过）；`status=success`；`template_fit.layout_match=12/12`，footer/layouts/theme_fonts/theme_colors/slide_size 全 true。
  - 证据闸门：`quote_gate` **58/58** 逐字命中（0 fails）；`numeric_gate` **72/72** 有据（`unbacked={}`）；`coverage_gate` **12/12**（ratio 1.0）。
  - `gain_evidence`：`quote_verified_rate=1.0`、`numeric_backed_rate=1.0`、`manual_recheck_pages=0`；内部代理基线 `naive_paste` 需人工核对 78 项 → 机器回证后 0 项（`reduction=1.0`，标注 `internal_proxy`）。
  - 渲染：PowerPoint COM 导出 `preview.pdf` 12 页与幻灯片一致、12 张 PNG；`degrade_chain` 记录 libreoffice 不可用 → 回退 COM。
  - 本地评测：**99.96/105**（实际效果 40/40、使用增益 24.96/25、创新 15/15、可靠 10/10、生态 10/10；GitHub 5 分未在运行产物伪造），见 `reports/q8_v7.md`。
- **v7 分场景验证**
  - 首遍（未改写）：`check_deck` **23/24**，唯一未过为 `language_style`（非 critical 提示），`status=success`；`evidence_gate` 51/51 quotes、`unbacked={}`。
  - 4:3 中文版式名 + 纯文本无图压力案例：8 页；`check_deck` 23/24（仅语言提示）、quotes 17/17、coverage 8/8、COM 渲染 8 页、`status=success`。
  - 无渲染器模拟（LibreOffice/COM 均不可用）：`render.status=no_renderer`、无 `preview.pdf`、旧 PNG 被清理；`check_deck` 24/24、`finalize` 仍 `status=success`，`uncertainty` 与 `degrade_chain` 说明；不输出占位假 PDF。
  - `--paper-text` 喂入纯文本：`paper_extract.backend=provided_text`、7 页与 PDF 一致。
  - `init_result.py`：骨架含契约 8 字段 + 增强块，`status=in_progress`，`_skeleton` 记契约来源。
- **可核对细节**
  - 论文 PDF 实际题注为 Figure 1=EXAFS/XPS 数据、Figure 2=schematic、Table 1 结构参数；`extract_figures.py` 按页序对齐，页面引用未张冠李戴；示意图页写明"示意图（非实验数据，not to scale）"。
  - 改写 narrative 后曾出现 7 个新数字不在本页原引文中（0.85/573/365/4/20/0.42 等）；`apply_narrative` 自动从论文原文补逐字上下文引文 7 条 → 闸门 58/58 通过；原文找不到的数字不会被补，留在 `unbacked`。
  - `result.json` 自包含 60KB+：逐页 `deliverable.slides[]` 含 `evidence[].quote` 与 `numeric_backed`，评审无需开附件即可核对；`value` 均机器生成，不手写。
- **已知失败/限制（如实）**
  - 本地案例是合成复刻，非平台正式案例；平台 3 个固定案例的论文/模板可能不同（双栏/扫描件/无渲染器），换环境需重核版式与降级路径。
  - 本地基线是内部代理（朴素直贴），非平台真实基线；`gain_evidence` 已标注 `internal_proxy`，不冒充分数。
  - 本地评测器未在运行产物计 GitHub 5 分；`GITHUB_URL.txt` 单独放在提交包根目录，需先上传仓库后链接才有效。
  - 证据闸门的"逐字"只接受排版层归一化：作者改写/取整合并的数字会被判未回证（这是有意的严格口径）。
