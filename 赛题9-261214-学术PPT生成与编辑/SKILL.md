---
name: q9-academic-deck-edit
description: 学术 PPT 生成与迭代编辑（Q9）v5。给定论文 PDF/TeX/文本与学术汇报模板，先抽取逐篇证据库并由执行 Agent 以学术作者身份撰写完整讲述稿，再经原文逐字引用、数值、角色、篇幅校验后组装为可编辑 .pptx，产出逐页讲稿、证据映射、可见图注、真实渲染预览、页级金标准（slide_gold）、图表策略（chart_policy）与运行日志（run_log）；随后按受众/时长/页数评语做有快照、逐页 before/after diff 与回退记录的版本化编辑，包括按真实渲染修正标题/要点/图注折行，最终交付符合 output_contract 的 result.json。兼容既有 starting_deck 导入与上游失败时的诚实降级。
---

# 学术 PPT 生成与编辑（Paper → Authored Deck → Edited v5）

> **版本说明（v5）**：v5 延续 v3 的「证据 brief → 模型主笔 → 校验 → 版本化编辑 → 真渲染交付」
> 稳定主干，仅新增**只读模板保真审计**（`scripts/template_fidelity.py`，写入
> `output/template_fidelity.json` 并汇总到 `result.json`）。报告只陈述主题/母版/版式部件是否保持，
> 不参与生成算法，也不以报告改写模板。变更范围、已知边界与回退见 `references/version_notes.md`。
> 若 `template_fidelity.status = rewritten`，须披露为“检测到模板部件改写”，不能声称“完全未改”。
>
> 目标：交付一份**主线成立、数字与图表引用可回溯、模板可继承、可编辑可放映**的学术汇报，
> 并且**能说清每一版改了什么、为什么改、怎么回退**。
> 不是把摘要切块贴上页面，也不是只出一版不记录改动的"一次性 deck"。
>
> **v5 的质量分水岭**：上游规则脚本只负责抽取与校验，不再直接决定幻灯片成稿文案。
> 执行 Agent 必须阅读 `authoring_brief.md/json` 后自己写出连贯、可朗读、结论先行的讲述稿；
> 自动摘句只保留为 `--legacy-auto` 兼容路径。

## 0. 这个 Skill 什么时候用 / 不用

**用**：输入含论文（PDF/TeX/txt/docx）＋（可选）模板 `.pptx` ＋（可选）既有 `starting_deck.pptx`
＋受众/时长/页数上限/语言/字号下限/页脚/必需要素等约束，要求交付：
可编辑 deck、页级叙事计划（slide_plan）、证据映射、讲稿备注、渲染预览、
**版本记录（version_history）**、**逐页 diff 与编辑日志（edit_log）**、自检记录与结构化 `result.json`。

**不用**：
- 只要论文精读总结/写作润色（不做幻灯片）→ 不属本 Skill；
- 只要科研绘图美化/矢量图规范导出 → 属相邻课题；
- 只做模板版式继承专项（不涉及内容编辑）→ 参考 `Q10` 类流程，但脚本可复用。

## 1. 运行时事实（每次先确认，不要凭记忆）

1. 输入在 `/input/case.json`（或任务给定的 `--case` 路径）与 `task.md`；运行资源清单在 `environment/resources.yaml`。
2. **`result.json` 字段由 `case.json` 的 `output_contract` 运行时决定**——先用 `inspect_inputs.py`
   读出来（写入 `work/00_contract.json`），**禁止写死字段名**；最终由 `contract_adapter.py` 动态对齐。
   Q9 常见字段：`editable_deck / slide_plan / evidence_map / speaker_notes / rendered_previews /
   version_history / render_log / template_used / verification`（以实际契约为准）。
3. 中间文件放 `/app/work`，交付物放 `/app/output`；运行时的 pptx/pdf/png 留在 `/app/output`，
   **提交包只收文本**（出现 pdf/docx/pptx/png 的整份提交不合法）。
4. 论文是唯一事实依据：先读真实 PDF/正文，不凭标题或文件名猜内容。预算有限（约 64 次请求 / 900 秒），
   确定性工作（抽文、对图号、建 deck、渲染、自检、写版本记录）交给脚本，模型只做必须的判断与改写。
5. 先定位 Skill 目录：`SKILL_DIR` = 包含本 `SKILL.md` 的目录（平台通常 `/skills/weekly-skill`；
   找不到时 `ls /skills/*/SKILL.md` 或按安装说明）。下文的 `python scripts/...` 均指 `$SKILL_DIR/scripts/...`。
6. v5 有两道内容门：`prepare` 后没有模型主笔文件会返回 `AUTHORING_REQUIRED`；
   `finish/auto` 遇到未通过 `authored_validation.json` 的稿会返回 `AUTHORING_VALIDATION_FAILED`，不会把坏稿做成 PPT。
   这不是崩溃，按输出中的 `instruction` 完成主笔/修正后复跑同一命令即可。

## 2. 硬规则（违反即扣分；编号供自查引用）

- **H1 契约先行**：Step 1 必读 `case.json` 的 `output_contract` 与约束（`slide_limit` / `duration_minutes` /
  `language` / `audience` / `min_body_pt` / `footer_text` / `required_elements`）。契约缺字段用通用字段并写 `uncertainty`。
- **H2 一页一主张**：每页标题/`claim` 是一句可讲述的结论，不是"结果 1/结果 2"；主线按
  **封面 → 背景与问题 → 方法 → 结果（按论文结果主题归类：结构/响应/性能/机理/稳定性等，学科无关）→ 局限 → 结论** 组织，不按论文章节顺序搬运段落。
- **H3 数值不改写**：页面数字、单位、有效数字必须与论文原文一致；不换算、不四舍五入、不补造；
  页面不出现论文里没有的数字（年份/页数等元数据除外）。**编辑合并/压缩后数值不得丢失**（`edit_deck.py` 的 `invariants` 强制核对）。
- **H4 图表引用不张冠李戴**：只引用论文真实存在的 `Fig. N` / `Table N`；编号以**论文 PDF 题注**为准
  （图号 ≠ 素材文件名，如 `fig02_schematic.png` 可能对应 `Fig. 2`）。无法确认就不引。
- **H5 示意图不冒充数据**：Schematic/示意图/not to scale 的图必须在标题或要点写明"示意图（非实验数据/不按比例）"。
- **H6 页页可回溯**：每页 `slide_plan` 与 `evidence_map` 至少给一个定位：`Fig. N / Table N / Section X.Y / Abstract / p.N`。
- **H7 备注不复述页面**：notes 写"怎么讲"——过渡、强调点、听众可能追问的补充证据；不得复述页面文字
  （与页面文本 Jaccard < 0.55），每页 ≥ 8 字。
- **H8 模板不覆盖**：继承模板母版页脚、版式名（layout）、主题字体/主题色、页面尺寸；不改 theme/master；
  标题/正文走版式占位符；正文字号 ≥ 约束值（默认 16pt），标题 ≥ 26pt，不溢出页面。
- **H9 诚实状态**：`status ∈ {success, partial, failed, stuck}`；缺图、降级渲染、未补全字段、识别失败都写
  `uncertainty` 并把状态降为 `partial`；不写没跑过的检查、不写平台分数。
- **H10 交付即证据**：`rendered_previews` 必须是真实导出的 PDF/PNG，`render_log` 记录真实后端/工具/字体/时间；
  无 Office/LibreOffice 时用内置兜底并在 `render_log.status` 标 `partial`。
- **H11 版本可回退**：每次内容编辑（修改/合并/删除/压缩/改写）都要：① 留快照 `work/versions/vN/deck_spec.json`；
  ② 在 `work/version_history.json` 记 `version/what/why/rollback`；③ 在 `work/edit_log.json` 记逐页
  `slide/action/before/after/change/reason`；④ 至少保留 2 条有 `what+why` 的版本记录与 ≥2 条带 `reason` 的逐页 diff；
  ⑤ 写明回退命令与快照路径。**没有版本记录/逐页 diff/回退说明的编辑不算完成 Q9。**
- **H12 可复跑、不编造**：脚本与配置随产物打包（`/app/output/scripts`、`/app/output/assets`、`usage_notes.md`、`reproduce.py`）；
  输出不含随机因素；不把本地复刻说成平台案例，不写令牌/密钥。
- **H13 语言与学科无关**：案例可能是英文或中文、可能是任意学科（化学/材料/生物/物理/计算机/社科…）。
  所有默认标题、要点兜底句、讲稿、图注前缀、章节/角色判据、主线关键词必须按 `constraints.language`
  （`meta.language`）与结构角色生成，**不得写死某一学科的关键词或数值**；不确定时保留原文语言，
  不出现中英混排（`draft_spec.py` 的 `T()/pick_lang`、`check_deck.py` 的通用 `_element_ok`、`slide_patterns.json` 的 `*_en` 字段）。
- **H14 页级核对与时间分配**：`slide_plan` 每页给 `time_sec`（按角色权重在 `duration_minutes*60` 内分配）；
  自检给出 `verification.per_slide` 逐页核对（标题占位符/最小字号/不溢出/备注/备注相似度/图片/证据引用），
  交付物含 `slide_gold.json`（每页 claim/必须有数字/引用/来源定位/图嵌入/是否核对通过）与
  `chart_policy.json`（每张图/表：原图引用 vs 可由表格重绘）、`run_log.json`（各步骤 rc/耗时/日志）。
- **H15 渲染跨平台**：渲染顺序 LibreOffice → PowerPoint COM → 内置兜底 PDF；中文/东亚字体优先模板主题 ea，
  缺失时按平台探测可用 CJK 字体（`fc-list`）；渲染失败也要保留 deck 并诚实标 `partial`。
  图片页必须在页面上带**可见图注**（`Fig. N + 短题注`，可读、不溢出）。

## 3. 标准流程（Step 0 → Step 9）

> **v5 主路径（无 starting_deck）**：① 同一命令跑 `--phase prepare`（或直接 `auto`，会停在作者门）
> → ② 读 `work/authoring_brief.md` 与 `authoring_brief.json`，亲自写 `work/authored_deck.json`
> → ③ `content_studio.py validate --work <work>` 清掉 hard errors
> → ④ 同一命令跑 `--phase finish`：作者稿校验并组装为 v1 → 编辑计划生成 v2 → 构建/真实渲染/自检/交付
> → ⑤ 打开**渲染后的逐页 PNG**目检折行/孤字，把能改善阅读的标题、要点、图注改动写进
> `work/edit_plan.json`（`rewrite`/`set_caption`），再跑 `--phase finish`；不要直接手改成稿后绕过版本记录。
>
> 有 `starting_deck` 时仍走 `import_deck.py` → `edit_deck.py`，在既有 deck 上做版本化编辑；`draft_spec.py` 仅作旧路径/兼容后备。

### Step 0 定位输入（先看再动）
```bash
ls -la /input 2>/dev/null; ls -la /app 2>/dev/null
head -c 3000 /input/case.json 2>/dev/null; echo
[ -f /input/task.md ] && sed -n '1,80p' /input/task.md
```
记下：论文文件、模板 pptx、figures 目录、是否有 `starting_deck`、`output_contract`、
约束（slide_limit / duration_minutes / language / audience / min_body_pt / footer_text / required_elements）。

### Step 1 读契约 + 模板 + 论文文本（`inspect_inputs.py`）
```bash
python "$SKILL_DIR/scripts/inspect_inputs.py" --case /input/case.json --work /app/work
```
产出：`00_contract.json`（契约字段）、`01_inputs.json`（路径/约束/工具探测/`starting_deck`）、
`paper_pages.json`（真实逐页文本）、`02_template.json`（版式、占位符几何、母版页脚、主题字体/色、页面尺寸）。
- 文本后端顺序：`pdftotext -layout` → PyMuPDF/pypdf → 失败记 `partial`。**读一眼前 30 行确认标题/摘要提取正常**。
- 若 `paper` / `template` / `starting_deck` 未定位：用 `--paper/--template/--starting-deck/--input-dir` 显式指定，不要猜内容。

### Step 2 抽主线证据（`analyze_paper.py`）
```bash
python "$SKILL_DIR/scripts/analyze_paper.py" --work /app/work
```
产出 `paper_analysis.json`：标题/作者/单位、章节树与角色、图/表题注（页码、是否 schematic）、
逐句语料、数值事实（value/unit/context/page）、高优先级数值、研究问题/背景缺口/局限/结论句。
**打开核对** `figures`/`tables` 页码与题注、`high_priority_numbers` 是否覆盖摘要与结论关键数字；
双栏 PDF 行序错乱等异常时在 Step 4 手改 spec 并记 `uncertainty`。

### Step 3 抽图并对齐编号（`extract_figures.py`）
```bash
python "$SKILL_DIR/scripts/extract_figures.py" --work /app/work
```
优先 `pdfimages` 按 PDF 页序 + 题注顺序对齐编号（产出 `work/figures/figNN_*.png` 与 `figures_map.json`）；
不可用时才按 `figures_dir` 文件名模糊匹配并在 `method` 标明。**禁止按文件名假设 Fig 编号**。

### Step 4 模型主笔 v1 初稿，或导入既有 deck（`content_studio.py` / `import_deck.py`）
```bash
# ① 无 starting_deck：抽取 + 生成逐篇证据 brief 后停下（这不是失败）
python "$SKILL_DIR/scripts/run_pipeline.py" --case /input/case.json --work /app/work --outdir /app/output --phase prepare
# ② 读 authoring_brief.md/json，写 authored_deck.json 后本地校验（可反复）
python "$SKILL_DIR/scripts/content_studio.py" validate --work /app/work
# ③ 校验通过后组装、编辑、构建、渲染、自检、交付（完整 v5 工作法见 references/authoring_quality.md）
python "$SKILL_DIR/scripts/run_pipeline.py" --case /input/case.json --work /app/work --outdir /app/output --phase finish
# 有 starting_deck（就地编辑场景）：解析已有 deck 为 spec（保留母版/版式/图片/引用），不走模型主笔门
python "$SKILL_DIR/scripts/import_deck.py" --work /app/work
```
**主笔稿不是改写自动摘句，也不是可选润色。** `authored_deck.json` 顶层为
`{"schema":"q9-authored-deck/v1","slides":[...]}`；每页按 brief 的 `allowed_roles` 选择角色并给
`title/claim/bullets/notes/evidence/source_quotes`，有图页在 `figures` 写 `{ref,caption}`。
- **先读懂再写**：从 `authoring_brief.json.evidence.sentence_bank` 的带页码原句、图表事实与高优先级数字提炼主线；
  `source_quotes` 每页 1–3 条**逐字完整原文**，这是可见解释的溯源，不是直接搬到屏幕的文案。
- **中文/英文都要自然**：目标语言为中文时写听众能懂的中文短句、保留术语/单位；英文时全英文。
  标题应是本页结论，背景用痛点/问题，结果用"发现是什么→证据多强→所以呢"，不机械照抄论文小标题。
- **约束**：一般 9–12 页且不超过 `slide_limit`；除封面外每页 1–4 条；标题/要点必须自包含，无省略号、无被截断半句；
  数值必须能在论文原文核对，不得换算/四舍五入/补造；`claim` 是一句核心结论；`notes` 写 2–4 句口头讲稿，
  解释意义、过渡与可能追问，不复述页面；有图要目标语言简洁图注，示意图显式标注示意/非实验数据。
- **写透再收敛**：v1 可先写清关键数值与机制，再在 `edit_plan.json` 做 v2 的结论先行标题、去孤行、压缩与收图注；
  不要在初稿就堆满所有数字，也不能编辑后丢失已上屏的关键数值/引用（`edit_invariants` 会核对）。
- **验证**：`content_studio.py validate` 的 hard error 必须清零（schema、角色、页数/条数/长度、原文引用、数字、真实图号、
  示意图标注、笔记质量等）；warnings 需结合真实渲染判断，不以"能通过校验"替代可读性。
- **手工处理少量例外**：确有上游识别错误时修正输入/spec 并在 `uncertainty` 记理由；不要修改评测器或写死当前论文。

### Step 5 编辑与版本化（`edit_deck.py`）—— Q9 核心步骤
```bash
# 方式 A：确定性结构编辑（合并示意图页进方法页、折叠数据备查页、压缩方法页）
python "$SKILL_DIR/scripts/edit_deck.py" --work /app/work --config "$SKILL_DIR/assets/deck_config.json" --auto
# 方式 B：Agent 编辑计划（改受众/换语言/改写页序/插入图表/压缩），每条带 reason
python "$SKILL_DIR/scripts/edit_deck.py" --work /app/work --edits /app/work/edit_plan.json
# 回退：从快照恢复并记录回退原因
python "$SKILL_DIR/scripts/edit_deck.py" --work /app/work --rollback v1 --reason "编辑导致…，回退"
```
产出：`work/deck_spec.json`（v2 交付版，`meta.version="v2"`）、`work/versions/v1|v2/deck_spec.json`、
`work/edit_log.json`（逐页 before/after/change/reason）、`work/version_history.json`（what/why/rollback）、
`work/edit_summary.json`（页数变化、`invariants`：数值/图表引用编辑前后比对）。
- **编辑计划格式**（`work/edit_plan.json`，见 `assets/edit_playbook.json` 与 `references/edit_ops.md`）：
  `{"ops": [{"op": "rewrite|compress|drop_slide|merge_figure|add_figure|replace_bullets|set_title|set_caption", ...}]}`
  每条 `op` 必须带 `reason`；`rewrite` 的 `bullets` 不得改数字/引用/定位。
- `rewrite` 可同时改 `title/claim/subtitle/bullets/notes/evidence`；`set_caption` 只改指定图的可见图注。
  v5 实际渲染后常见的有效修订：标题缩到一行、要点改为"证据块"每块一义、去掉短于约 4 字的孤行、
  图注缩到一行或两行均衡；保留图号、比较对象、关键条件与已有关键数值。
- **铁律**：编辑后 `edit_summary.invariants.decimal_or_percent_lost` 与 `refs_lost` 必须为空；
  有数值/引用丢失时不提交，补回再跑（`check_deck.py` 的 `edit_invariants` 为 critical）。

### Step 6 生成可编辑 pptx（`build_deck.py`）
```bash
python "$SKILL_DIR/scripts/build_deck.py" --spec /app/work/deck_spec.json \
  --template "$(python -c "import json;print(json.load(open('/app/work/01_inputs.json'))['template'] or json.load(open('/app/work/01_inputs.json'))['starting_deck'])")" \
  --out /app/output/deck.pptx --report /app/work/build_report.json
```
在模板包上生成：移除模板样例页；每页用版式占位符（封面 `Title Slide`，内容页 `Title and Content`）；
图片等比嵌入右侧版位，并在图下/右下 `figure_caption` 区域加**可见图注**（`图注 | Fig. N 短题注` / `Caption | Fig. N …`，
超长截断到约两行加 `…`，字号 `caption_pt=16`，颜色 `colors.caption`）；备注写入 notesSlide；按版面计算 16–20pt 正文 / 26–30pt 标题；
**真实嵌入图片**（媒体 ≥1KB），每张图绑定 `Fig. N`/`Table N` 引用。
东亚字体：模板主题 `ea` 缺失时 Windows 用 Microsoft YaHei；其他平台用 `fc-list` 在 `fonts.ea_fallbacks_cross_platform`
中选首个可用字体（失败回退首项并记 warning）。

### Step 7 渲染预览（`render_preview.py`）
```bash
python "$SKILL_DIR/scripts/render_preview.py" --deck /app/output/deck.pptx \
  --spec /app/work/deck_spec.json --outdir /app/output --report /app/work/render_log.json
```
后端顺序：LibreOffice → PowerPoint COM（Windows）→ 内置兜底 PDF。产出 `preview.pdf` 与 `preview_slideNN.png`；
`render_log.json` 记录真实 backend/tool/files/fonts/时间/降级说明。**不要声称跑过未执行的渲染器。**

### Step 8 自检（`check_deck.py`）
```bash
python "$SKILL_DIR/scripts/check_deck.py" --deck /app/output/deck.pptx --spec /app/work/deck_spec.json \
  --work /app/work --render-log /app/work/render_log.json --out /app/work/verification.json
```
核对 26 项（含 Q9 专有）：deck 可解析、页数、模板继承、标题占位符、字号下限、无越界、备注齐全且不复述、
主线要素、关键数值全覆盖、无来源不明数值、图表引用真实且覆盖、证据映射逐页有效、slide_plan 完整、
示意图标注、图片嵌入、预览页数一致、**叙事角色覆盖（narrative_roles）**、**版本记录（version_history）**、
**逐页 diff（edit_diff）**、**编辑不变量（edit_invariants）**、**真实嵌图与图源绑定（chart_binding）**。
- 退出码 0=全过；3=有 critical 未过（看 `verification.json` 的 `checks[].pass=false`）。
- 判据可调（`assets/deck_config.json`）：`key_number_coverage_min`（默认 0.85）、`refs_coverage_min`（默认 0.70），
  对数值/图表较多的论文不再要求 100%；`mainline` 按结构角色 + 通用双语关键词判定（不绑定学科）；
  `narrative_roles` 按 `spec.meta.language` 选 `plan_role`/`plan_role_en`；
  `chart_binding` 的 `expected_charts = min(min_real_charts, figures_map.n_fig_files)`（无数值图文件时不误杀）。
- `verification.per_slide`：逐页 `slide/title/role_code/claim/evidence/checks{title_placeholder,min_font_pt,no_overflow,notes_ok,notes_similarity,pictures,evidence_refs}`；
  `verification.critical_failed`：未过的 critical 检查 id 列表（空即通过）。
- 修法：缺数值 → 从 `paper_analysis.json` 找原句补回；缺要素 → 补页/改 role/title；
  版本记录缺 → 补 `edit_plan.json` 加一条真实编辑再跑 Step 5；备注相似 → 改写 notes；
  溢出/字号 → 删字或拆页（不低于 `min_body_pt`）。

### Step 8b 只读模板保真审计（`template_fidelity.py`，v5 新增）
```bash
python "$SKILL_DIR/scripts/template_fidelity.py" --template /input/template.pptx \
  --deck /app/output/deck.pptx --out /app/work/template_fidelity.json
```
比较模板与成品中 theme、slideMaster、slideLayout 及其 rels 的原始字节、SHA-256 与 XML 规范化结果。
`status` 可为 `preserved` / `preserved_with_serialization_only_changes` / `rewritten` /
`not_applicable` / `unverifiable`。**此步只读**：不改主题/母版/版式、不阻断交付、不替代 Step 8。
它不覆盖占位符布局、图片/字体嵌入或每个像素；没有模板时如实为 `not_applicable`，无法比较时为
`unverifiable`（≠ 通过）。`run_pipeline.py` 已自动执行并于 `finalize_result.py` 汇总。

### Step 9 交付结构化结果（`finalize_result.py`）
```bash
python "$SKILL_DIR/scripts/finalize_result.py" --work /app/work --outdir /app/output
```
生成：`result.json`（动态对齐 `output_contract`，含 `case_id/status/sources/uncertainty/changes/version_history/edit_log/slide_diff/edit_summary/slide_gold/chart_policy/run_log`，以及 v5 的只读模板保真摘要）、
`_contract_report.json`、`slide_plan.json`（role 为叙事角色，逐页含 `time_sec`）、`evidence_map.json`、`speaker_notes.md`、
`slide_gold.json`（页级金标准：每页 claim/must_numbers/must_refs/source_locator/figures_embedded/notes_present/verified）、
`chart_policy.json`（每图/表：`reference_original_only` 原图引用 或 `redrawable_from_table` 可重绘）、
`template_fidelity.json`（模板保真事实报告）、`run_log.json`（各步骤 rc/耗时/日志，schema `q9-pipeline-log/v2`）、
`usage_notes.md`、`reproduce.py`、`scripts/`、`assets/`、`versions/`、`edit_log.json`、`version_history.json`。
- 看 `_contract_report.json`：`defaulted_by_type` 或 `missing` 非空 → 补真实值或如实标 `partial`。
- 交付前确认 `/app/output` 下 `deck.pptx`、`preview.pdf`、`result.json` 都存在；`uncertainty` 写清任何降级。

### 一步跑通（可选）
```bash
python "$SKILL_DIR/scripts/run_pipeline.py" --case /input/case.json --work /app/work --outdir /app/output
# 审阅改写 /app/work/deck_spec.json（v1，或已有 v2 则保留）→ 写 edit_plan.json → 再跑同一命令
# 重起草 v1 并重新编辑：加 --redraft（会重置版本快照与编辑日志）
```

## 4. 脚本表（失败时怎么办）

| 脚本 | 作用 | 失败/异常时 |
|-|-|-|
| `run_pipeline.py` | 一键 9 步流水线（鲁棒版）：任一步失败不退出，记录 rc/耗时/日志；最后**总是**执行 finalize，缺 deck/verification 时写诚实降级结果 | 上游失败 → 自动 `fallback_spec`（8 页诚实占位骨架，不编造）；finalize 失败 → 看 `run_log.json` 的 `failed_steps` |
| `inspect_inputs.py` | 读契约/约束/模板/论文文本/starting_deck（兼容多套键名：paper/pdf/manuscript、template/template_pptx、starting_deck/existing_deck…） | 找不到论文或模板 → `status=partial` 并写 warnings；PDF 提取失败 → 尝试 tex/txt |
| `analyze_paper.py` | 抽章节/题注/数值/语义句 | 标题/章节识别差 → 在 spec 手改并在 uncertainty 记明 |
| `extract_figures.py` | 按页序题注对齐抽图 | 缺图/矢量图/扫描件 → 保留文字引用，不伪造图片 |
| `draft_spec.py` | 生成 v1 spec 草稿 | 页数超限自动裁剪并记 warning；数值缺失进备查页 |
| `content_studio.py` | v5 内容工作台：`prepare` 生成证据 brief；`validate` 校验 `authored_deck.json`；`assemble` 组装 v1 spec | hard error → 按 `authored_validation.json` 修正主笔稿；不得绕过校验冒充成功 |
| `import_deck.py` | 解析既有 starting_deck 为 spec | 无 starting_deck 则跳过；解析失败回退 draft 并记 warning |
| `edit_deck.py` | 编辑/版本快照/逐页 diff/回退 | 数值或引用丢失 → `invariants` 标出，补回后重跑；`--rollback vN` 恢复 |
| `build_deck.py` | 模板上生成 pptx + notes | 版式名不存在 → 回退 `Title and Content` 并记 warning；正文溢出 → 降字号到下限并告警 |
| `render_preview.py` | PDF/PNG 预览与 render_log | 无 Office/LibreOffice → 内置兜底 PDF，`render_log.status=partial`；无 pdftoppm → 仅 PDF |
| `check_deck.py` | 26 项自检（含 Q9 版本/编辑/叙事/页级审计） | critical 未过 → 不宣称 success；按证据修正后重跑；阈值在 `deck_config.json` |
| `template_fidelity.py`（v5） | 只读比较模板与成品的主题/母版/版式；写 `template_fidelity.json` | 坏文件/缺件 → `unverifiable` 或 `rewritten` 如实报告；不修改 deck，不当作通过 |
| `finalize_result.py` | 契约对齐 + 运行包 + 版本记录 + `slide_gold/chart_policy/run_log` | 契约字段缺失 → 按类型占位并强制 `status=partial` |
| `contract_adapter.py` | 动态契约对齐库 | 契约找不到 → 通用字段 + 说明 |
| `pptx_lite.py` | 纯标准库 OOXML 解析/审计 | 解析失败返回 error 字段，不抛异常 |

## 5. 异常处理（逐条有处置，不许沉默）

| 情况 | 处置 |
|-|-|
| PDF 加密/无法抽取文本 | 尝试 `pdftotext` 备用参数与其他库；仍失败则 `status=partial`，只输出可读部分并写 uncertainty |
| 扫描件/图片型 PDF（无文字层） | 记录 `ocr_needed`，不编造正文；按已得内容交付 partial |
| 图表在 PDF 中缺失/为矢量图 | `extract_figures.py` 记录缺图；页面保留 `Fig. N` 文字引用并注明"原图未随 PDF 提供可抽取位图" |
| 图表编号与文件名不一致 | 一律以 PDF 题注页序为准（`pdfimages` 对齐），不按素材文件名猜 |
| 模板缺版式/占位符不足 | 回退 `Title and Content`/`Title Slide`，不新建母版；写 `build_report.warnings` |
| 长标题/正文溢出 | 标题自动 30→28→26pt 可两行；正文 20→16pt 自适应，仍溢出则删字或拆页，不静默溢出 |
| 页数超限 | 编辑裁剪备查页 → 示意图页 → 合并相邻结果页；保封面/背景/方法/结果/局限/结论；记 `edit_log` |
| 字体缺失/字体替换 | 拉丁用模板主题字体；东亚字体优先模板主题 ea，缺失时 Windows 用 Microsoft YaHei、Linux/macOS 用 `fc-list` 选 `ea_fallbacks_cross_platform` 首个可用；渲染回退记 `render_log` 与 uncertainty |
| 导出失败/渲染失败 | 保留 deck 源文件，`render_log` 记错误与后端，`status=partial`；不伪造预览文件 |
| 编辑导致数值/引用丢失 | `invariants` 报 `decimal_or_percent_lost`/`refs_lost` → 从原文/备查页补回，或 `--rollback vN` 回退 |
| 编辑计划无 `reason` 或版本数 <2 | `check_deck.py` `edit_diff`/`version_history` critical 失败 → 补真实编辑与原因后重跑 Step 5 |
| 契约缺失或字段未知 | 用 `contract_adapter` 通用字段交付并 `status=partial`，在 uncertainty 列缺字段 |
| 关键数值缺失 | 从 `paper_analysis.json` 原句回溯补回对应页，不凭印象补数 |

## 6. 自查清单（交付前逐条打勾）

- [ ] `result.json` 含 `case_id` 且覆盖 `case.json.output_contract` 全部字段（看 `_contract_report.json`）
- [ ] v5 主路径已阅读 `authoring_brief.md/json`，`authored_validation.json.ok=true` 且 visible copy 是作者组织的完整短句，不是自动摘句/省略号残片
- [ ] `status` 诚实：有降级/缺口写 `partial`；`uncertainty` 逐条写明
- [ ] `deck.pptx` 可在 PowerPoint/LibreOffice 打开、逐页可编辑；模板页脚/版式/主题字体/主题色/尺寸继承
- [ ] 页数 ≤ 上限且 ≥ 8；主线要素齐全；每页一个 claim；`slide_plan` 每页有叙事角色（role/plan_role）
- [ ] 所有关键小数/百分数上屏且与论文一致；页面无论文里没有的数值
- [ ] `Fig./Table` 引用真实存在、不张冠李戴；示意图注明示意；真实图片已嵌入且绑定图源
- [ ] 每页 `evidence_map` 有有效定位；`slide_plan` 逐页有 claim/role/evidence
- [ ] notes 每页 ≥8 字且不复述页面；notesSlide 真实写入 pptx
- [ ] `version_history` ≥2 条有 `what+why+rollback`；`edit_log` ≥2 条有 `slide/before/after/change/reason`
- [ ] `edit_summary.invariants` 无 `decimal_or_percent_lost` / `refs_lost`；快照 `versions/vN` 存在
- [ ] `preview.pdf` 页数与 deck 一致；`render_log` 记录真实后端
- [ ] `slide_gold.json` 逐页有 claim/must_numbers/must_refs/verified；`chart_policy.json` 标注每图/表"原图引用/可重绘"；`run_log.json` 列齐各步骤 rc
- [ ] 图片页有可见图注（`Fig. N 短题注`）；`slide_plan` 逐页有 `time_sec` 且总时长 ≈ `duration_minutes*60`
- [ ] 已打开真实渲染的全部页面 PNG，检查标题是否孤字换行、正文单位/化学式/括号是否被拆开、图注是否孤行；修订经 `edit_plan` 可追溯
- [ ] 语言一致（无中英混排）、学科无关（无写死某学科关键词）、`min_body_pt` 与 `max_title_chars` 未突破
- [ ] `usage_notes.md`/`reproduce.py`/脚本资源已随 `/app/output` 打包

## 7. 最小调用示例（示意，非真实案例结果）

输入（示意）：`case.json` 声明 `output_contract: {editable_deck, slide_plan, evidence_map, speaker_notes,
rendered_previews, version_history, render_log, template_used, verification}`，
约束 `slide_limit=14, duration_minutes=20, language=zh-CN, min_body_pt=16`。

```bash
export SKILL_DIR=/skills/weekly-skill
python "$SKILL_DIR/scripts/run_pipeline.py" --case /input/case.json --work /app/work --outdir /app/output
# → 首次停在 AUTHORING_REQUIRED；读 /app/work/authoring_brief.md → 写 /app/work/authored_deck.json
# → content_studio.py validate → 同一命令加 --phase finish → 目检 PNG → 写 /app/work/edit_plan.json → 再 --phase finish
```
编辑计划示意（`work/edit_plan.json`，每条带 reason）：
```json
{"ops": [
  {"op": "rewrite", "slide": 2, "reason": "20 分钟组会，背景压到 3 条并加一句听众过渡",
   "title": "CO2 光还原为何难：活性位与选择性不可兼得", "bullets": ["…"], "notes": "…"},
  {"op": "compress", "slide": 3, "max_bullets": 4, "reason": "方法页压到 4 条，保留全部数值与单位"},
  {"op": "set_caption", "role": "results_performance", "caption": "四种催化剂的 CH₄/CO 产率与选择性；AM 1.5G，4 h。", "reason": "原图注折出孤行，以完整条件句收成一行"}
]}
```
示意输出（**示例，不是正式案例得分**）：
```json
{"case_id":"demo","status":"success","editable_deck":"deck.pptx",
 "slide_plan":[{"slide":1,"role":"封面","claim":"…","evidence":"Title, Abstract, p.1"}],
 "evidence_map":[{"slide":1,"locator":"Title, Abstract, p.1"}],
 "version_history":[{"version":"v1","what":"…","why":"…","rollback":"…"},
                    {"version":"v2","what":"…","why":"…","rollback":"…"}],
 "edit_log":[{"slide":3,"action":"merge_figure","before":"…","after":"…","change":"…","reason":"…"}],
 "rendered_previews":["preview.pdf"],"render_log":{"backend":"powerpoint-com"}}
```
完整示例 spec 见 `assets/example_spec.json`；编辑操作契约见 `assets/edit_playbook.json`。

## 8. 可调参数与按评语快速迭代（为网站侧二次修改预留）

所有可调项集中在四处，**不写死在脚本里**：
- `assets/deck_config.json`：版面几何（含 `figure_caption` 图注区）、字号档 `body_pt_candidates`、
  `min_body_pt/min_title_pt/max_title_chars`、`max_bullets_per_slide`、`methods_max_bullets_before_edit`、
  `notes_jaccard_max`、`key_number_coverage_min`、`refs_coverage_min`、`show_figure_caption`、`caption_pt`、
  `fonts.ea_fallbacks_cross_platform`、
  `edit_rules`（`min_versions` / `min_edit_log_entries` / `require_rollback_note` / `min_real_charts` / `min_chart_bytes`）。
- `assets/slide_roles.json`：spec `role` → `plan_role`（中文）/`plan_role_en`（英文）映射。
- `assets/slide_patterns.json`：各角色默认标题（`default_title/default_title_en`）、讲稿（`notes/notes_en`）、
  页序模板、术语对照表 `title_glossary`（仅中文且仅命中时使用，缺失不影响通用学科）。
- `work/edit_plan.json`（或 `--edits` 指定）：Agent 侧编辑动作清单（op/slide/reason/改写内容），**每轮迭代主要改这里**。

| 评语/问题 | 先改哪里 | 说明 |
|-|-|-|
| 页数太多/太少 | `edit_plan.json` 增删 `drop_slide`/`merge_figure` 或 `deck_config.min_slides` | 优先合并备查页/示意图页，保主线 |
| 叙事角色没标明/被扣 | `assets/slide_roles.json` 的 `plan_role` + `slide_patterns.json` 词表 | 改映射后重跑 finalize 即更新 `slide_plan.role` |
| 版本记录/逐页 diff 被扣 | `edit_plan.json` 增加真实编辑 ops（每条带 `reason`）；`edit_rules.min_*` | 每条 op 自动生 before/after/change 与快照 |
| 要换受众/换语言/改写 | `edit_plan.json` 的 `rewrite`/`replace_bullets`/`set_title` | 不得改数字/单位/引用/定位，`invariants` 会核对 |
| 初稿像论文摘句/读起来不连贯 | `work/authored_deck.json` 的 title/claim/bullets/notes/source_quotes，重跑 `content_studio.py validate` 与 `--phase finish` | v5 主路径；先写清叙事逻辑再追求信息密度，不靠旧 `draft_spec` 自动成稿 |
| 要补/换图 | `edit_plan.json` 的 `add_figure`（ref/path/caption/type）或 spec `figures` | 只用 PDF 真实图号对应的图 |
| 字太小/溢出 | `deck_config.body_pt_candidates`、`build_deck.py` 的 `fit_body` | 不低于 `min_body_pt`；优先删字/拆页 |
| 模板继承被扣 | 检查 `slide_patterns.json.roles` 的 layout 是否在模板 `available_layouts` 中 | 不改模板 theme/master |
| 备注像复述 | spec `notes` 或 `edit_plan.rewrite.notes`；阈值 `notes_jaccard_max` | 参照 `references/narrative_arc.md` |
| 某类页缺要素 | v5 先改 `work/authored_deck.json` 的对应角色与 title/claim/bullets/notes；模板默认标题词表仅作参考 | 重新 `validate` 后 `finish`；旧 `draft_spec.py` 分支仅 `--legacy-auto` 或 starting_deck 回退路径 |
| 数值/图号被质疑 | `analyze_paper.py` 题注/数值正则，或直接改 spec `evidence` | 以 PDF 原文为准，不迎合错误判据 |

**决策依据记录（强制）**：每次修改写进 `report/阶段报告-Q9.md` 的"决策记录"表
（触发评语 / 改动项 / 预期 / 复测得分 / 是否保留）；运行时 `result.changes`、`version_history.json`、
`edit_summary.json` 是当次证据。**不要为了本地分去改评测器或写死判据。**

## 9. 参考文件

- `references/usage.md`：完整使用说明（适用/依赖/输入输出/复跑/最小示例/边界/维护）
- `references/authoring_quality.md`：v5 作者主笔质量门、`authored_deck.json` 契约、证据 brief 读法、渲染驱动的文案收敛清单
- `references/deck_spec_schema.md`：deck_spec 字段与改写规则
- `references/narrative_arc.md`：主线要素、页序模板、角色提示与讲稿写法
- `references/evidence_rules.md`：证据定位、图表编号、数值/单位、示意图规则
- `references/edit_ops.md`：编辑操作契约、版本记录/逐页 diff/回退格式与不变量
- `references/failure_modes.md`：异常场景处置与诊断命令
- `references/rubric_alignment.md`：与评分维度（40/25/15/10/10+5）的对应、验证方法与迭代记录模板
- `assets/deck_config.json`：可调阈值；`assets/slide_roles.json`：叙事角色映射；
  `assets/slide_patterns.json`：角色文案与标题词表；`assets/edit_playbook.json`：编辑操作说明
- `assets/evidence_schema.json`：spec 结构示意；`assets/example_spec.json`：最小示例（示意）；
  `assets/example_edit_plan.json`：编辑计划示例（示意，改字段即可复用）
