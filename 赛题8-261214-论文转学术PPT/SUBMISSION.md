# 好任务

- **面向什么**：Q8「论文转学术 PPT」——把一篇科研论文按给定学术模板组织成可讲、可查、可编辑的学术汇报幻灯片，而不是把摘要/正文段落切块贴进页面。
- **典型输入**：论文 PDF（或 TeX/文本）＋ 学术汇报模板 `.pptx`（母版页脚/版式/主题字体/主题色/页面尺寸/样例页）＋受众、时长、页数上限、语言、正文字号下限等约束（`case.json` 的 `constraints` 与 `output_contract`）。
- **期望产出**：可编辑 `deck.pptx`（标题/正文走版式占位符、图片等比、逐页 notesSlide 讲稿）、页级 `slide_plan` 与 `evidence_map`、真实渲染 `preview.pdf`/PNG、`render_log`、`template_used`、`verification`，以及运行时按 `output_contract` 动态对齐的 `result.json`。
- **明确不处理**：论文精读结论生成、科研绘图的图形设计与美化、学术写作润色；也不改模板母版/主题再设计。
- **为什么值得做**：通用 Agent 做"论文转 PPT"常见失败是结构搬运而非重写——主线丢失、图表编号与正文错位、把示意图当实验数据、数值单位被改写、备注复述页面、模板页脚/配色被覆盖、导出字体崩版。本作品把"契约读取→论文证据抽取→图表编号对齐→页级证据绑定→模板占位符生成→真实渲染→自检→动态契约交付"做成可复跑的确定性链路，把模型的判断集中在"页级主张与讲稿改写"这一件事上。

# 好作品

- **设计原则（v6）**：Agent 的预算应花在"讲什么、怎么讲"，而不是装配 OOXML。
  确定性工作全部交给纯标准库脚本；**唯一必须由 Agent 做的判断被收敛成一张小而明确的改写工作表 `work/narrative.json`**，
  并且 zh 任务的页面语言由自检 critical 把关（没改写就不会被当成 success 交付）。
- **最短路径（2 次命令 + 1 次改写）**
  1. `run_pipeline.py`（inspect → analyze → extract_figures → draft_spec → **narrative 工作表** → build → render → check → finalize）一次跑通，产出 `deck_spec.json` 草稿、`narrative.json` 工作表、`preview.pdf`、`verification.json`、`result.json`。
  2. 打开 `work/narrative.json`：每页只有 4 个可写字段 `title/claim/bullets/notes`（空字段沿用草稿），按 `keep_numbers` 保留全部小数/百分数、`Fig. N`/`Table N` 与 `evidence` 定位；只改文字不改数。
  3. 再跑同一条命令：`apply_narrative.py` 把改写合并回 `deck_spec.json`（备份 `deck_spec.pre_narrative.json`）→ 重建 → 真实渲染 → 自检 → 交付。
- **脚本分工**
  - `inspect_inputs.py`：读 `case.json` 的 `output_contract` 与约束，抽模板事实（版式/占位符几何/母版页脚/主题字体与色/页面尺寸/样例页）与论文逐页文本（`pdftotext -layout`→PyMuPDF/pypdf 降级）；任意键名输入按扩展名识别。
  - `analyze_paper.py`：章节树与角色、图/表题注（页码、是否 schematic）、逐句语料、数值事实、**表格数值事实**、高优先级数值、研究问题/背景缺口/局限/结论。
  - `extract_figures.py`：`pdfimages` 按 PDF 页序与题注顺序对齐图号（不按素材文件名猜），失败才退化为 `figures_dir` 模糊匹配并标 `method`。
  - `draft_spec.py`：按主线九要素起草 `deck_spec.json`（每页 claim/evidence/notes；关键小数与百分数全覆盖，缺数进备查页；页数超限按"备查页→示意图页→合并相邻结果页"裁剪；示意图页自动加限定语）。
  - `apply_narrative.py`：① `--init` 由草稿生成 `narrative.json` 工作表（每页 `evidence/figures/keep_numbers/draft` 只读提示 + 4 个可写字段）；② 合并改写并写 `narrative_report.json`：缺哪些关键数值、每页丢了哪些数、中文占比、备注复述页、示意图限定词、evidence 与页面对齐、过长要点。
  - `build_deck.py`：纯标准库 OOXML 在模板包上生成可编辑 pptx：移除模板样例页，保留母版/主题/页面尺寸；版式按"名称归一化→占位符语义"选择（兼容中文/自定义版式名与 4:3）；占位符 idx 取自所选版式；图片等比；写入真实 notesSlide（含独立 notes theme）；字号 16–20pt 正文 / 26–30pt 标题自适应。
  - `render_preview.py`：LibreOffice → PowerPoint COM → 内置兜底 PDF；导出 PDF/PNG 并按真实后端记录 `render_log`。
  - `check_deck.py`：**23 项自检**，critical 项含：deck 可解析、模板五项继承、关键数值 100% 上屏、图表引用 0 编造、**通用主线结构判据（角色+证据+数值，不绑定任何具体论文）**、**zh 任务中文占比（`language_style`）**。其余非 critical 项（图表覆盖≥0.8、标题一致、备注不复述、evidence 与页面对齐、示意图限定、占位符标题、字号、越界、图片嵌入、预览页数）如实报告、不掩盖失败。
  - `finalize_result.py` + `contract_adapter.py`：按运行时 `output_contract` 动态对齐 `result.json`（含类型形状适配），未知/缺失字段强制 `status=partial`；打包 `usage_notes.md`、`reproduce.py`、`scripts/`、`assets/`。
  - `run_pipeline.py`：一键入口；已有 `deck_spec.json`/`narrative.json` 不被覆盖；跨案例 `case_id` 不一致自动备份重起草。
- **硬规则落点**：H1 契约先行；H2 一页一主张；H3 数值不改写；H4 图号以 PDF 题注为准；H5 示意图必须标注；H6 每页可回溯；H7 备注不复述（Jaccard<0.55）；H8 模板不覆盖；H9 诚实状态；H10 预览为真实导出；H11 脚本/配置随产物打包可复跑；H12 不编造来源。
- **怎么复用**：换论文/模板只改输入；阈值在 `assets/deck_config.json`（字号候选、页数、备注相似度、`refs_coverage_min`、`zh_min_ratio`），角色文案/标题词表在 `assets/slide_patterns.json`；脚本无第三方依赖。
- **边界**：不生成论文精读结论、不重绘插图；草稿语言/讲法依赖 Agent 改写 `narrative.json`（不改数）；无 Office/LibreOffice 时预览降级为内置轻量 PDF（`render_log.status=partial`）；视觉美观/动画不在范围。

# 好效果

- **验证环境**：Windows，Python 3.13（脚本只用标准库）；`pdftotext`/`pdfimages`/`pdftoppm` 与 PowerPoint COM 可用（真实渲染导出 PDF/PNG）；本地测评器 `evaluators/run_eval.py`（Q8 口径 40/25/15/10/10+5）。
- **本地复刻案例（非平台正式案例）**：`261214_Q8/evaluation/case_local` 合成论文（7 页，6 图 2 表）＋模板（16:9、母版页脚、3 张样例页）＋示意 `output_contract`；本地分只用于防退步、找缺陷、做 A/B，不预测平台分。
- **对照（同输入、同模板、同契约）**：无 Skill 基线（段落直贴、纯文本框无占位符、删母版页脚并把主题字体改 Arial、无备注/无证据映射、最小 result.json）vs 加载本 Skill（Agent 填 `narrative.json` 后由脚本合并生成）。
  - 基线：本地 23.24/105（配对模式 25.04）；实际效果 20.34/40（2/8 契约、16/20 关键数值、缺 Fig. 2、无备注/无证据映射/无预览/模板继承 0）。
  - 本 Skill：实际效果 **40.00/40**、使用增益 **24.96/25**、创新 15/15、可靠 10/10、生态 10/10，合计 **99.96/105**（Δ +74.92）。缺的 5 分是本地评测器要求在运行产物目录出现 `GITHUB_URL.txt`；本作品不在运行产物伪造提交包文件。
- **v6 的两次命令行为（本地实测）**
  - 第 1 遍（未填 `narrative.json`）：`check_deck` **22/23**，唯一 critical 失败 `language_style`（草稿要点还是论文原句英文），`result.json.status=partial`——自检如实反映"还没改写"。
  - 填 `narrative.json` 后重跑：`apply_narrative` 合并 12/12 页并报告 `key_numbers: OK 全覆盖`、`ratio_zh=0.85`；`check_deck` **23/23**、`status=success`；`deck.pptx` 12 页、PowerPoint COM 导出 12 页 `preview.pdf`/PNG；本地 **99.96/105**。
  - 压力案例（4:3 页面、中文版式名"封面页/标题和内容"、纯文本无图论文）：第 1 遍同样只有 `language_style` 未过，构建/渲染/自检正常，无模板或版式误判。
- **具体可核对的观察**
  - 论文 PDF 实际题注为 Figure 1=EXAFS/XPS 数据图、Figure 2=schematic、Table 1 结构参数；本地金标把两者记反。`extract_figures.py` 以 PDF 页序对齐得到实际编号，页面引用未张冠李戴；示意图页写明"示意图（非实验数据）"。
  - Table 1 的 `3.18 eV` 只在表格出现；表格数值解析后关键数值 20/20 上屏（含 `52.3/59.8/61.7`、`2.91` 等进备查页）。
  - `deck.pptx` 可被 PowerPoint 与 python-pptx 打开；备注 12/12 页写入 notesSlide 且与页面文字 Jaccard < 0.55。
- **已知失败/限制（如实）**
  - 本地案例是合成复刻，非平台正式案例；平台固定案例的论文/模板不同，需重核版位与阈值。
  - 本地基线是模拟朴素流程（非平台真实基线）；本地无"讲得好不好/美观度"评价，需人工看 `preview.pdf`。
  - 关键数值覆盖率保持 1.0（critical）：若某数值在论文中极难上屏，会如实 `partial` 而非放宽标准。
  - 矢量图/扫描件不抽图（页面保留文字引用并注明）；本版不自动生成原生幻灯片表格（表格参数进备查页要点）。
  - GitHub 链接见提交包根 `GITHUB_URL.txt`（上传后以未登录窗口确认可访问）。
