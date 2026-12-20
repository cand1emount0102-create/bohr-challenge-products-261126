# 好任务

- **面向什么**：Q8「论文转学术 PPT」——把一篇科研论文按给定学术模板组织成可讲、可查、可编辑的学术汇报幻灯片，而不是把摘要/正文段落切块贴进页面。
- **典型输入**：论文 PDF（或 TeX/文本）＋ 学术汇报模板 `.pptx`（母版页脚/版式/主题字体/主题色/页面尺寸/样例页）＋受众、时长、页数上限、语言、正文字号下限等约束（`case.json` 的 `constraints` 与 `output_contract`）。
- **期望产出**：可编辑 `deck.pptx`（标题/正文走版式占位符、图片等比、逐页 notesSlide 讲稿）、页级 `slide_plan` 与 `evidence_map`、真实渲染 `preview.pdf`/PNG、`render_log`、`template_used`、`verification`，以及运行时按 `output_contract` 动态对齐的 `result.json`。
- **明确不处理**：论文精读结论生成、科研绘图的图形设计与美化、学术写作润色；也不改模板母版/主题再设计。
- **为什么值得做**：通用 Agent 做"论文转 PPT"常见失败是结构搬运而非重写——主线丢失、图表编号与正文错位、把示意图当实验数据、数值单位被改写、备注复述页面、模板页脚/配色被覆盖、导出字体崩版。本作品把"契约读取→论文证据抽取→图表编号对齐→页级证据绑定→模板占位符生成→真实渲染→自检→动态契约交付"做成可复跑的确定性链路，把模型的判断集中在"页级主张与讲稿改写"，其余交给脚本与校验。

# 好作品

- **入口与分工**
  - `SKILL.md`：H1–H12 硬规则、Step 0–8 流程、脚本失败处置表、自查清单、最小示例、**按评语快速迭代映射**（为网站出分后的二次修改预留）。
  - `scripts/inspect_inputs.py`：读 `case.json` 的 `output_contract` 与约束，抽取模板事实（版式/占位符几何/母版页脚/主题字体与色/页面尺寸/样例页）与论文逐页文本（`pdftotext`→PyMuPDF/pypdf 降级），写 `00_contract.json`、`01_inputs.json`、`02_template.json`、`paper_pages.json`。
  - `scripts/analyze_paper.py`：抽章节树与角色、图/表题注（页码、是否 schematic）、逐句语料、数值事实、**表格数值事实**、研究问题/背景缺口/局限/结论，写 `paper_analysis.json`。
  - `scripts/extract_figures.py`：用 `pdfimages` 按 PDF 页序与题注顺序对齐图号（不按素材文件名猜），失败才退化为 `figures_dir` 模糊匹配并标明 method。
  - `scripts/draft_spec.py`：按主线九要素起草 `deck_spec.json`（每页 claim/evidence/notes/figures；关键小数与百分数全覆盖，表格参数按列归并成备查页）。
  - `scripts/build_deck.py`：纯标准库 OOXML 在模板包上生成可编辑 pptx：移除模板样例页，保留母版/主题/页面尺寸；版式按"名称归一化→占位符语义"选择（兼容中文/自定义版式名与 4:3）；标题/正文占位符 idx 取自所选版式；图片等比；写入真实 notesSlide（含独立 notes theme，PowerPoint 可打开）；字号 16–20pt 正文 / 26–30pt 标题自适应。
  - `scripts/render_preview.py`：LibreOffice → PowerPoint COM → 内置兜底 PDF；导出 PDF 与逐页 PNG，如实记录 `render_log`（backend/tool/files/fonts/耗时/降级）。
  - `scripts/check_deck.py`：20+ 项自检（模板五项继承、占位符标题、字号、越界、备注齐全与 Jaccard 分离、主线九要素、关键数值覆盖、可疑数值、图表引用不编造、证据映射逐页有效、evidence 与页面引文对齐、示意图标注、图片嵌入、预览页数）。
  - `scripts/finalize_result.py`：用 `contract_adapter.py` 动态对齐 `output_contract`；按契约声明类型做形状适配；未知/缺失字段诚实降级 `partial`；打包 `usage_notes.md`、`reproduce.py`、`scripts/`、`assets/`。
  - `scripts/run_pipeline.py`：一键流水线；已有 `deck_spec.json` 不覆盖（保护 Agent 改写版）；`case_id` 不一致自动备份并重起草。
  - `references/` 6 份：使用说明、spec 字段与改写规则、主线/页序/讲稿写法、证据定位与数值规则、异常处置、评分对齐与迭代记录模板；`assets/` 可调阈值与角色文案/标题词表/最小示例。
- **主流程**：`inspect_inputs → analyze_paper → extract_figures → draft_spec → (Agent 审阅改写 deck_spec：中文化要点/改写讲稿，不改数字/单位/图号/定位) → build_deck → render_preview → check_deck → finalize_result`。
- **判断规则**
  - 主线九要素必须落到页（封面/背景缺口/研究问题/方法/结果-结构/结果-性能/结果-机理/局限/结论）；一页一个 claim。
  - 数值与图表编号只信论文原文：关键数值 = 摘要/结果/局限/结论中的小数/百分数 ∪ 表格中的小数/百分数；图号以 PDF 题注页序为准。
  - 示意图必须标注"示意图/非实验数据"；备注写"怎么讲"（过渡/强调/追问）且 Jaccard < 0.55；模板只继承不覆盖。
- **怎么复用**：换论文/模板只需改输入；阈值在 `assets/deck_config.json`（字号候选、页数、备注相似度、版位），角色文案与标题词表在 `assets/slide_patterns.json`；脚本无第三方依赖。
- **边界**：不生成论文精读结论、不重绘插图；草稿语言改写依赖 Agent；无 Office/LibreOffice 时预览降级为内置轻量 PDF（`render_log.status=partial`）；视觉美观/动画不在范围。

# 好效果

- **验证环境**：Windows，Python 3.13.14（脚本只用标准库）；`pdftotext`/`pdfimages`/`pdftoppm` 与 PowerPoint COM 可用（真实渲染导出 PDF/PNG）；本地测评器 `evaluators/run_eval.py`（Q8 口径 40/25/15/10/10+5）。
- **本地复刻案例（非平台正式案例）**：`261214_Q8/evaluation/case_local` 合成论文（7 页，6 图 2 表）＋模板（16:9、母版页脚、3 张样例页）＋示意 `output_contract`；本地分只用于防退步、找缺陷、做 A/B，不预测平台分。
- **做了什么对照**：同输入、同模板、同契约下，无 Skill 基线（`finalize` 前的朴素产物：段落直贴、纯文本框无占位符、删母版页脚并把主题字体改 Arial、无备注/无证据映射、最小 result.json）vs 加载 v1/v2/v3 Skill（Agent 按 SKILL Step 4 把草稿改写为中文要点与具体讲稿后生成）。
  - 基线：本地 23.24/105（配对模式 25.04）；实际效果 20.34/40（2/8 契约、16/20 关键数值、缺 Fig. 2、无备注/无证据映射/无预览/模板继承 0）。
  - v1：实际效果 **40.00/40**、使用增益 **24.96/25**、创新 15/15、可靠 10/10、生态 10/10，合计 **99.96/105**（Δ +74.92）。缺的 5 分是本地评测器要求在运行产物目录出现 `GITHUB_URL.txt`；本作品不在运行产物伪造提交包文件。
  - v2（版式名归一化 + 占位符语义选版式、作者/标题抽取增强）：主案例 99.96/105 无退步；压力案例（4:3 页面 + 中文版式名"封面页/标题和内容" + 纯文本无图论文 + 页数上限 10）真实渲染成功、自检 20/20。
  - v3（契约类型形状适配、未知字段强制 partial、跨案例 spec 守卫、任意键名输入识别、题注容错、evidence-页面引文对齐）：主案例自检 **21/21**、本地 **99.96/105** 无退步；压力案例 21/21；契约变形测试中 `speaker_notes(array)`/`rendered_previews(string)` 自动转形、追加未知字段 `extra_score` 时 `status=partial`；跨案例守卫触发备份并重新起草。
- **具体可核对的观察**
  - 论文 PDF 实际题注为 Figure 1=EXAFS/XPS 数据、Figure 2=schematic、Table 1 结构参数；金标把两者记反。`extract_figures.py` 用 `pdfimages` 页序对齐得到同样的实际编号，页面引用未张冠李戴；示意图页写明"示意图（非实验数据）"。
  - Table 1 的 `3.18 eV` 只在表格出现；加入表格解析后关键数值 20/20 上屏（含 `52.3/59.8/61.7`、`2.91` 等表格参数在备查页）。
  - `deck.pptx` 可被 PowerPoint 与 python-pptx 打开；`preview.pdf` 12 页与幻灯片一致（真实 COM 导出）；备注 12/12 页写入 notesSlide 且与页面文字可区分。
- **已知失败/限制（如实）**
  - 本地案例是合成复刻，非平台正式案例；平台 3 个固定案例的论文/模板可能不同，换模板后需重核版位与阈值。
  - 本地基线是模拟朴素流程（非平台真实基线）；本地无"讲得好不好/美观度"评价。
  - 本地评测器未在运行产物计 GitHub 5 分（提交包根目录的 `GITHUB_URL.txt` 单独提供，需先上传仓库后链接才有效）。
  - 未在平台提交；网站侧出分后按 `references/rubric_alignment.md` 的"评语→改动映射"与阶段报告决策表快速修订。
