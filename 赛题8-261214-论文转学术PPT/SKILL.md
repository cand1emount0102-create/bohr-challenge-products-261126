---
name: q8-paper-to-academic-deck
description: 论文转学术 PPT（Q8）。给定论文 PDF/TeX/文本与学术汇报模板，抽取主线与页级证据，按模板母版/版式/占位符生成可编辑 .pptx、逐页讲稿备注、页级证据映射、渲染预览与符合 output_contract 的 result.json。适用于组会/答辩/会议汇报的论文转幻灯片任务。
---

# 论文转学术 PPT（Paper → Academic Deck）

> 目标：把一篇论文变成**主线成立、页页可回溯、模板可继承、可编辑可放映**的学术汇报，
> 不是把摘要段落切块贴进页面。画面不是目的，**证据链与可核验性**才是。

## 0. 这个 Skill 什么时候用 / 不用

**用**：输入是论文（PDF/TeX/txt/docx）＋可选模板 `.pptx` ＋受众/时长/页数上限/语言等约束，
要求交付可编辑演示稿、页级证据映射、讲稿备注、渲染预览与结构化 `result.json`。

**不用**：
- 只要论文精读总结/写作润色（不做幻灯片）→ 不属本 Skill；
- 只要科研绘图美化/矢量图规范导出 → 属相邻课题；
- 只改已有 deck 的个别版式（Q9/Q10 类任务）→ 可复用 `check_deck.py`，但主流程不适用。

## 1. 运行时事实（每次先确认，不要凭记忆）

1. 输入在 `/input/case.json`（或当前任务给的路径）与 `task.md`；资源清单在 `environment/resources.yaml`。
2. **`result.json` 字段由 `case.json` 的 `output_contract` 运行时决定**——先用 `inspect_inputs.py`
   读出来（写入 `work/00_contract.json`），**禁止写死字段名**；最终由 `contract_adapter.py` 动态对齐。
3. 中间文件放 `/app/work`，交付物放 `/app/output`；运行时的 pptx/pdf/png 可以留在 `/app/output`，
   **提交包只收文本**（出现二进制整份不合法）。
4. 论文是唯一事实依据：先读真实 PDF/正文，不凭标题或文件名猜内容。预算有限（约 64 次请求 / 900 秒），
   确定性工作交给脚本，模型只做必须的判断与改写。
5. 先定位 Skill 目录：`SKILL_DIR` = 包含本 `SKILL.md` 的目录（平台通常 `/skills/weekly-skill`；
   找不到时 `ls /skills/*/SKILL.md` 或按安装说明）。下文的 `python scripts/...` 均指 `$SKILL_DIR/scripts/...`。

## 2. 硬规则（违反即扣分；编号供自查引用）

- **H1 契约先行**：Step 1 必读 `case.json` 的 `output_contract` 与约束（页数上限、时长、语言、受众、字号下限、页脚）。
  看不到契约字段就按通用字段交付并在 `uncertainty` 说明，不假设字段固定。
- **H2 一页一主张**：每页标题/claim 是一个可讲述的结论，不是"结果 1/结果 2"；主线按
  **封面 → 背景与问题 → 方法 → 结果（结构/性能/机理/稳定性）→ 局限 → 结论** 组织，不按论文章节顺序搬运段落。
- **H3 数值不改写**：页面上的数字、单位、有效数字必须与论文原文一致；单位照抄原文体系（如 `μmol g-1 h-1`、`eV`、`wt%`），
  不换算、不四舍五入、不补造；页面不出现论文里没有的数字（年份/页数等元数据除外）。
- **H4 图表引用不张冠李戴**：只引用论文真实存在的 `Fig. N` / `Table N`；编号以**论文 PDF 里的题注**为准
  （图号 ≠ 素材文件名，如 `fig2_structure.png` 可能是 `Figure 1`）。无法确认就不引。
- **H5 示意图不冒充数据**：带 Schematic/示意图/not to scale 的图必须在标题或要点中写明
  "示意图（非实验数据/不按比例）"；不得把示意图当实验测量展示。
- **H6 页页可回溯**：每页 `slide_plan` 与 `evidence_map` 至少给一个定位：`Fig. N / Table N / Section X.Y / Abstract / p.N`。
- **H7 备注不复述页面**：notes 写"怎么讲"——过渡、强调点、听众可能追问的补充证据；不得复述页面文字
  （与页面文本 Jaccard < 0.55），每页 ≥ 8 字。
- **H8 模板不覆盖**：继承模板的母版页脚、版式（layout 名）、主题字体/主题色、页面尺寸；不改 theme/master，
  不自建满页浮动文本框代替标题/正文占位符；正文字号 ≥ 约束值（默认 ≥16pt），标题 ≥ 26pt，不溢出页面。
- **H9 诚实状态**：`status ∈ {success, partial, failed, stuck}`；缺图、降级渲染、未补全字段、识别失败都写
  `uncertainty` 并把状态降为 `partial`；不写没跑过的检查、不写平台分数。
- **H10 交付即证据**：`rendered_previews` 必须是真实导出的 PDF/PNG，`render_log` 记录真实后端/工具/字体/时间；
  没有 Office/LibreOffice 时使用内置兜底并在 `render_log.status` 标 `partial`。
- **H11 可复跑**：把脚本与配置随产物打包（`/app/output/scripts`、`/app/output/assets`、`usage_notes.md`、`reproduce.py`），
  让评审能按命令复现同一版式；输出不含随机因素。
- **H12 不编造来源**：`sources`/`uncertainty`/`changes` 写真实内容；不把本地复刻说成平台案例，不写令牌/密钥。

## 3. 标准流程（Step 0 → Step 8）

> **最短路径（务必走完两步）**：
> 1) `python "$SKILL_DIR/scripts/run_pipeline.py" --case /input/case.json --work /app/work --outdir /app/output` 跑通全链路；
> 2) **打开 `/app/work/deck_spec.json`，把每页 bullets/notes 改写成目标语言（默认中文）**，再执行同一命令（已有 spec 不会被覆盖）。
> 只跑第 1 步交付的是"脚本草稿"，`check_deck` 的 `language_style` 会失败；**改写 Step 4 是拿分的关键步骤，不可跳过**。

### Step 0 定位输入（先看再动）
```bash
ls -la /input 2>/dev/null; ls -la /app 2>/dev/null
head -c 3000 /input/case.json 2>/dev/null; echo
[ -f /input/task.md ] && sed -n '1,80p' /input/task.md
```
记下：论文文件、模板 pptx、figures 目录、output_contract、约束（slide_limit / duration / language / min_body_pt / footer_text / required_elements）。

### Step 1 读契约 + 模板 + 论文文本（`inspect_inputs.py`）
```bash
python "$SKILL_DIR/scripts/inspect_inputs.py" --case /input/case.json --work /app/work
```
产出：`00_contract.json`（契约字段）、`01_inputs.json`（路径/约束/工具探测）、`paper_pages.json`（真实逐页文本）、
`02_template.json`（版式、占位符几何、母版页脚、主题字体/色、页面尺寸、样例页数）。
- 文本提取后端：`pdftotext -layout` → PyMuPDF/pypdf → 失败记 `partial`。**读一眼前 30 行确认标题/摘要提取正常**。
- 若 `paper` 或 `template` 未定位：用 `--paper/--template/--input-dir` 显式指定，不要猜内容。

### Step 2 抽主线证据（`analyze_paper.py`）
```bash
python "$SKILL_DIR/scripts/analyze_paper.py" --work /app/work
```
产出 `paper_analysis.json`：标题/作者/单位、章节树与角色、图/表题注（页码、是否 schematic）、
逐句语料、数值事实（value/unit/context/page）、高优先级数值、研究问题/背景缺口/局限/结论句。
**打开检查** `figures`/`tables` 的页码与题注、`high_priority_numbers` 是否覆盖摘要与结论的关键数字；
标题或章节识别异常时（如双栏 PDF 行序错乱）在 Step 4 手写/修正 spec，并记录到 `uncertainty`。

### Step 3 抽图并对齐编号（`extract_figures.py`）
```bash
python "$SKILL_DIR/scripts/extract_figures.py" --work /app/work
```
优先 `pdfimages` 按 PDF 页序 + 题注顺序对齐编号（产出 `work/figures/figNN_*.png` 与 `figures_map.json`）；
不可用时才用 `figures_dir` 文件名模糊匹配并在 `method` 标明。**禁止按文件名假设 Fig 编号**。

### Step 4 起草并审阅 `deck_spec.json`（唯一需要模型判断的步骤）
```bash
python "$SKILL_DIR/scripts/draft_spec.py" --work /app/work
```
脚本给出确定性草稿（结构、数值、定位、备注草稿都在）。然后**必须打开 `/app/work/deck_spec.json` 审阅改写**：
- **语言**：按 `constraints.language`（默认中文）把要点改写成听众能听懂的中文短句，保留英文术语/单位/化合物名；
  每条 ≤ 约 45 个中文字（或 90 个混合字符），每页 ≤ 4 条（数据备查页可 5 条）。
- **不得改动**：所有数字、单位、`Fig. N` / `Table N` / `Section` / `p.N` 定位；要删句子可以，但不能让关键数值消失
  （`check_deck.py` 会核对全部关键小数/百分数是否上屏）。
- **主线九要素**必须覆盖：封面标题 / 背景缺口 / 研究问题与思路 / 方法 / 结果-结构 / 结果-性能 / 结果-机理 /
  局限 / 结论。每页 `claim` 写成一句主张；`evidence` 给 `图/表, Section, p.N`；`role` 用词见 `references/narrative_arc.md`。
- **notes**：按 `references/narrative_arc.md` 的角色提示改写为具体讲法（过渡 + 强调点 + 可能追问），
  避免与页面相同的措辞和数字堆叠。
- **图片**：`figures[].path` 用 `work/figures/` 下的真实文件；示意图注明"示意图，非实验数据"。
- 页数超限：优先合并/删减支撑页（备查页 → 示意图页 → 合并相邻结果页），保主线页；不要缩小字号硬塞。

> v2/v3 增强：
> · `build_deck.py` 按"版式名精确/归一化匹配 → 占位符语义兜底"选择模板版式（支持中文/自定义版式名与 4:3 模板），
>   正文/副标题占位符 idx 从所选版式读取（不硬编码 `idx=1`），映射写入 `build_report.layout_mapping`；
> · `inspect_inputs.py` 按扩展名识别任意键名的论文/模板输入（paper_pdf / manuscript / template_pptx…）；
> · `analyze_paper.py` 题注兼容 `|`/全角冒号/中文图表题注无标点写法，作者行兼容角标数字与中文姓名；
> · `finalize_result.py` 按运行时契约声明的类型做形状适配（同一字段在不同案例可能是 string / array / object）；
> · `run_pipeline.py` 发现已有 `deck_spec.json` 的 case_id 与当前案例不一致时自动备份并重新起草，防跨案例串稿；
> · `check_deck.py` 增加证据-页面引文对齐检查（evidence 点名的图表必须在本页出现）。

### Step 4b 备稿清理（`polish_spec.py`，自动）
```bash
python "$SKILL_DIR/scripts/polish_spec.py" --work /app/work
```
去掉截断省略号/悬空连接词、合并重复要点、把示意图元说明条改为简短限定语、超长标题按安全位置压缩、按配置裁剪表格行列；
若备注与页面过于相似会追加讲解动作。**不改数字、单位、图号与定位**；改写前版本备份在 `deck_spec.pre_polish.json`，报告在 `polish_report.json`。

### Step 5 生成可编辑 pptx（`build_deck.py`）
```bash
python "$SKILL_DIR/scripts/build_deck.py" --spec /app/work/deck_spec.json \
  --template "$(python -c "import json;print(json.load(open('/app/work/01_inputs.json'))['template'])")" \
  --out /app/output/deck.pptx --report /app/work/build_report.json
```
在模板包上生成：移除模板样例页；每页用版式占位符（封面 `Title Slide`，内容页 `Title and Content`），
图片等比嵌入右侧版位（**支持同页 2 张图上下/并排**），**`table` 字段渲染为原生可编辑 PPT 表格**（按列宽/字号自适应，超界截断并告警），
备注写入 notesSlide（带独立 notes theme，PowerPoint/LibreOffice 可正常打开）；自动按版面计算 16–20pt 正文/26–30pt 标题；
Linux 上若模板主题中文字体缺失，正文改用 `fc-list` 找到的可用中文字体并在 `build_report.font_fallback` 记录（主题 part 不改）。

### Step 6 渲染预览（`render_preview.py`）
```bash
python "$SKILL_DIR/scripts/render_preview.py" --deck /app/output/deck.pptx \
  --spec /app/work/deck_spec.json --outdir /app/output --report /app/work/render_log.json
```
后端顺序：LibreOffice → PowerPoint COM（Windows）→ 内置兜底 PDF。产出 `preview.pdf` 与 `preview_slideNN.png`；
`render_log.json` 记录真实 backend/tool/files/fonts/时间/降级说明。**不要声称跑过未执行的渲染器。**

### Step 7 自检（`check_deck.py`）
```bash
python "$SKILL_DIR/scripts/check_deck.py" --deck /app/output/deck.pptx --spec /app/work/deck_spec.json \
  --work /app/work --render-log /app/work/render_log.json --out /app/work/verification.json
```
核对 20+ 项：deck 可解析、页数、模板五项继承、标题占位符、字号下限、无越界、备注齐全且不复述、**通用主线结构判据**
（按 role/证据/数值判定，不绑定任何具体论文领域）、**关键数值覆盖率 ≥ `key_number_coverage_min`（默认 0.85）**、无来源不明数值、
图表引用真实（0 编造）+ 覆盖率、证据映射逐页有效、slide_plan 完整、示意图限定语、图片嵌入、**原生表格内容抽检**、
**zh-CN 语言风格提示**（非 critical，不达标请在 Step 4 改写）、预览页数一致。
- 退出码 0=全过；3=有 critical 未过（看 `verification.json` 的 `checks[].pass=false`）。
- 修法：缺数值 → 从 `paper_analysis.json` 找到该值所在原句补回对应页；缺要素 → 补页/改 role/title；
  备注相似度高 → 改写 notes；溢出/字号 → 删字或拆页（不要低于 `min_body_pt`）。

### Step 8 交付结构化结果（`finalize_result.py`）
```bash
python "$SKILL_DIR/scripts/finalize_result.py" --work /app/work --outdir /app/output
```
生成：`result.json`（动态对齐 output_contract，带 case_id/status/sources/uncertainty/changes）、`_contract_report.json`、
`slide_plan.json`、`evidence_map.json`、`speaker_notes.md`、`usage_notes.md`、`reproduce.py`、`scripts/`、`assets/`。
- 看 `_contract_report.json`：`defaulted_by_type` 或 `missing` 非空 → 补真实值或如实标 `partial`。
- 交付前确认 `/app/output` 下 `deck.pptx`、`preview.pdf`、`result.json` 都存在；`uncertainty` 写清任何降级。

### 一步跑通（可选）
```bash
python "$SKILL_DIR/scripts/run_pipeline.py" --case /input/case.json --work /app/work --outdir /app/output
# 审阅改写 /app/work/deck_spec.json 后再次执行同一命令（已有 spec 不会被覆盖；要重起草加 --redraft）
```

## 4. 脚本表（失败时怎么办）

| 脚本 | 作用 | 失败/异常时 |
|-|-|-|
| `inspect_inputs.py` | 读契约/约束/模板/论文文本 | 找不到论文或模板 → `status=partial` 并写入 warnings；PDF 提取失败 → 尝试 tex/txt，仍无则如实报告 |
| `analyze_paper.py` | 抽章节/题注/数值/语义句 | 标题或章节识别差 → 在 spec 手动修正并在 uncertainty 记明 |
| `extract_figures.py` | 按页序题注对齐抽图 | 缺图/矢量图/扫描件 → 页面保留文字引用，不伪造图片 |
| `draft_spec.py` | 生成 spec 草稿（含原生表格页 / 双图合并） | 页数超限自动裁剪并记 warning；数值缺失进备查页或 `data_table` |
| `polish_spec.py` | 备稿清理（不改事实） | 改写前后均会运行；只做去重/去省略号/限定语/表格行列裁剪 |
| `build_deck.py` | 模板上生成 pptx + notes | 版式名不存在 → 回退 `Title and Content` 并记 warning；正文溢出 → 降字号到下限并告警 |
| `render_preview.py` | PDF/PNG 预览与 render_log | 无 Office/LibreOffice → 内置兜底 PDF，`render_log.status=partial` |
| `check_deck.py` | 20 项自检 | 任何 critical 未过 → 不宣称 success；按证据修正后重跑 |
| `finalize_result.py` | 契约对齐 + 运行包 | 契约字段缺失 → 按类型占位并强制 status=partial |
| `contract_adapter.py` | 动态契约对齐库 | 契约找不到 → 通用字段 + 说明 |
| `pptx_lite.py` | 纯标准库 OOXML 解析/审计 | 解析失败返回 error 字段，不抛异常 |

## 5. 异常处理（逐条有处置，不许沉默）

| 情况 | 处置 |
|-|-|
| PDF 加密/无法抽取文本 | 尝试 `pdftotext` 备用参数与其他库；仍失败则 `status=partial`，只输出可读部分并写 uncertainty |
| 扫描件/图片型 PDF（无文字层） | 记录 `ocr_needed`，不编造正文；提示需 OCR 工具，按已得内容交付 partial |
| 图表是矢量图/无嵌入位图 | 先 `pdfimages`；不足时按 `pdftotext -bbox` 定位题注行并 `pdftoppm` 裁切图区（`method=page_crop_bbox`，实测可抽）；仍失败才保留文字引用 |
| 输入没有模板 pptx | 用内置空白 16:9 模板兜底（`assets/default_template.json`），warnings 写明"非组织方模板" |
| 模板主题字体在渲染机缺失 | Linux 下 `fc-list` 找可用中文字体替换正文 run 字体并记录 `font_fallback`；主题 part 不改 |
| 图表编号与文件名不一致 | 一律以 PDF 题注页序为准（`pdfimages` 对齐），不按素材文件名猜 |
| 模板缺版式/占位符不足 | 回退 `Title and Content`/`Title Slide`，不新建母版；写 `build_report.warnings` |
| 长标题/正文溢出 | 标题自动 30→28→26pt 可两行；正文 20→16pt 自适应，仍溢出则提醒 Agent 删字或拆页，不静默溢出 |
| 页数超限 | 裁剪备查页 → 示意图页 → 合并相邻结果页；保封面/背景/方法/结果/局限/结论；记录裁剪 |
| 字体缺失/字体替换 | 拉丁用模板主题 minor 字体，中文用 Microsoft YaHei；渲染回退不崩版即可，写入 uncertainty 不谎称已嵌入 |
| 渲染/导出失败 | 保留 deck 源文件，`render_log` 记错误与后端，`status=partial`；不伪造预览文件 |
| 公式为图片/表格为图片 | 只做定位引用（Fig./Table + 页），不重绘、不改写数值 |
| 契约缺失或字段未知 | 用 `contract_adapter` 通用字段交付并 `status=partial`，在 uncertainty 列缺字段 |
| 关键数值缺失 | 从 `paper_analysis.json` 原句回溯补回对应页，不凭印象补数 |

## 6. 自查清单（交付前逐条打勾）

- [ ] `result.json` 含 `case_id` 且覆盖 `case.json.output_contract` 的全部字段（看 `_contract_report.json`）
- [ ] `status` 诚实：有降级/缺口写 `partial`；`uncertainty` 逐条写明
- [ ] `deck.pptx` 可在 PowerPoint/LibreOffice 打开、逐页可编辑；模板页脚/版式/主题字体/主题色/尺寸继承
- [ ] 页数 ≤ 上限且 ≥ 8；主线九要素齐全；每页一个 claim
- [ ] 所有关键小数/百分数上屏且与论文一致；页面无论文里没有的数值
- [ ] `Fig./Table` 引用真实存在、不张冠李戴；示意图注明示意
- [ ] 每页 `evidence_map` 有有效定位；`slide_plan` 逐页有 claim/role/evidence
- [ ] notes 每页 ≥8 字且不复述页面；notesSlide 真实写入 pptx
- [ ] `preview.pdf` 页数与 deck 一致；`render_log` 记录真实后端
- [ ] `usage_notes.md`/`reproduce.py`/脚本资源已随 `/app/output` 打包

## 7. 最小调用示例（示意，非真实案例结果）

输入（示意）：`case.json` 声明 `output_contract: {editable_deck, slide_plan, evidence_map, speaker_notes, rendered_previews, render_log, template_used, verification}`，
约束 `slide_limit=12, language=zh-CN, min_body_pt=16`。

```bash
export SKILL_DIR=/skills/weekly-skill
python "$SKILL_DIR/scripts/run_pipeline.py" --case /input/case.json --work /app/work --outdir /app/output
# → /app/work/deck_spec.json（审阅改写要点/notes）→ 再跑一次上条命令 → /app/output/result.json
```
示意输出（**示例，不是正式案例得分**）：
```json
{"case_id":"demo","status":"success","editable_deck":"deck.pptx",
 "slide_plan":[{"slide":1,"role":"title","claim":"…","evidence":"Title, Abstract, p.1"}],
 "evidence_map":[{"slide":1,"locator":"Title, Abstract, p.1"}],
 "rendered_previews":["preview.pdf"],"render_log":{"backend":"libreoffice"}}
```
完整示例 spec 见 `assets/example_spec.json`（字段示意）。

## 8. 可调参数与按评语快速迭代（为网站侧二次修改预留）

所有可调项集中在 `assets/deck_config.json`（版面/字号/阈值）与 `assets/slide_patterns.json`（角色文案/标题词表/页序）：

| 评语/问题 | 先改哪里 | 说明 |
|-|-|-|
| 页数太多/太少 | `deck_spec.json` 增删页 + `deck_config.json.min_slides` | 优先合并备查页/示意图页，保主线 |
| 字太小/溢出 | `deck_config.json.body_pt_candidates`、`build_deck.py` 的 `fit_body` | 下限 `min_body_pt` 不得降；优先删字/拆页 |
| 模板继承被扣 | 检查 `slide_patterns.json.roles` 的 layout 是否在模板 `available_layouts` 中 | 不改模板 theme/master |
| 备注像复述 | 改写 `deck_spec.slides[].notes`，阈值 `notes_jaccard_max` | 参照 `references/narrative_arc.md` |
| 某类页缺要素 | `draft_spec.py` 对应 role 分支 + `slide_patterns.json` 默认标题 | 重跑 `--redraft` 后合并 Agent 改写 |
| 数值/图号被质疑 | `analyze_paper.py` 的题注/数值正则，或直接在 spec 修正 evidence | 以 PDF 原文为准，不迎合错误判据 |
| 语言风格不符 | `deck_spec.json` 改写（Agent 侧），脚本只兜底 | 不改数字与单位 |

**决策依据记录**：每次改动写进 `report/阶段报告-Q8.md` 的"决策记录"表（改了什么/为什么/哪条评语触发/前后对比）；
运行时 `result.changes` 与 `verification.json` 是当次证据。**不要为了本地分去改评测器或写死判据。**

## 8b. 平台侧反馈迭代（首轮 75/100 后，v4）
- 平台评语："Received and graded in full. Solid — refine for a more complete and rigorous solution."（无分项明细）。
- v4 主假设：补齐"更完整/更严谨"的可见交付面——原生表格页、双图并以并排/上下排布、矢量图页区裁切、缺模板/字体兜底、
  通用自检（去掉写死化学论文关键词的旧判据）、可复现的最小示例与失败处置；并把 Step 4 改写写成硬性两步流程。
- 迭代记录与改动→得分对应见 `report/阶段报告-Q8.md` 与 `references/rubric_alignment.md`。

## 9. 参考文件

- `references/usage.md`：完整使用说明（适用/依赖/输入输出/复跑/最小示例/边界/维护）
- `references/deck_spec_schema.md`：deck_spec 字段与改写规则
- `references/narrative_arc.md`：主线九要素、页序模板、角色提示与讲稿写法
- `references/evidence_rules.md`：证据定位、图表编号、数值/单位、示意图规则
- `references/failure_modes.md`：异常场景处置与诊断命令
- `references/rubric_alignment.md`：与评分维度（40/25/15/10/10+5）的对应、验证方法与迭代记录模板
- `references/quickstart_example.md`：最小调用示例（虚拟数据，标明"示例"）
- `assets/deck_config.json`：可调阈值；`assets/slide_patterns.json`：角色文案与标题词表
- `assets/evidence_schema.json`：spec 结构示意；`assets/example_spec.json`：最小示例（示意）
