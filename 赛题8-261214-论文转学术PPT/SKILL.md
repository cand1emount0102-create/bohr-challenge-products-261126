---
name: q8-paper-to-academic-deck
description: 论文转学术 PPT（Q8）。给定论文 PDF/TeX/文本与学术汇报模板，抽取主线与页级证据，按模板母版/版式/占位符生成可编辑 .pptx、逐页讲稿备注、页级证据映射、渲染预览与符合 output_contract 的 result.json。适用于组会/答辩/会议汇报的论文转幻灯片任务。
---

# 论文转学术 PPT（Paper → Academic Deck）

> 目标：把一篇论文变成**主线成立、页页可回溯、模板可继承、可编辑可放映**的学术汇报，
> 不是把摘要段落切块贴进页面。画面不是目的，**证据链与可核验性**才是。

## 0. 什么时候用 / 不用

**用**：输入是论文（PDF/TeX/txt/docx）＋可选模板 `.pptx` ＋受众/时长/页数上限/语言等约束，
要求交付可编辑演示稿、页级证据映射、讲稿备注、渲染预览与结构化 `result.json`。

**不用**：只要论文精读总结/写作润色；只要科研绘图美化（相邻课题）；只改已有 deck 的个别版式（Q9/Q10 类）。

## 1. 先看这里：2 次命令 + 1 次改写即可交付

> 全流程只有一处需要模型判断：**把 `work/narrative.json` 里的每页文字改写成听众语言**。
> 其余（读契约、抽题注/数值、选版式、排字、渲染、自检、契约对齐）都是确定性脚本。
> 预算参考：64 次模型请求 / 900 秒；按下面 3 步通常 6–10 次工具调用即可完成。

**第 1 步｜一键跑通（产出草稿、预览、自检、narrative 工作表）**
```bash
export SKILL_DIR=/skills/weekly-skill        # 以实际安装目录为准：含本 SKILL.md 的目录
python "$SKILL_DIR/scripts/run_pipeline.py" --case /input/case.json --work /app/work --outdir /app/output
```
这一步会生成 `/app/work/deck_spec.json`（真实草稿）与 `/app/work/narrative.json`（改写工作表）。
- 若 `constraints.language` 为中文，第 1 遍自检会是 `22/23`、唯一 critical 失败 `language_style`
  （页面还是英文草稿）——**这是预期的**，去第 2 步改写即可，不要把它当失败交付。

**第 2 步｜改写 `/app/work/narrative.json`（唯一必做的模型步骤）**
每页只有 4 个可写字段：`title` / `claim` / `bullets` / `notes`；空字段沿用草稿。
- 改成 `narrative.json.language` 对应的听众语言（默认中文），保留英文术语/化合物名/单位/缩写；
- **不得改动** `keep_numbers` 里的数值、单位、`Fig. N`/`Table N` 编号与 `evidence` 定位；
- `claim`：一句可讲述的结论（≤ 约 35 字）；`title`：图页建议 `Fig. N｜<结论短语>`；
- `bullets`：≤ 4 条（备查页 ≤ 5），每条 ≤ 约 45 个中文字（90 混合字符），一条只讲一件事；
- `notes`：写"怎么讲"（开场过渡 + 强调点 + 可能被追问时的补充证据），≥ 8 字，
  **不要复述页面原句**（与页面文字 Jaccard < 0.55），可参照 `references/narrative_writing.md`；
- `figures[].type=schematic` 的页：标题或要点必须写明"示意图（非实验数据/不按比例）"。

改写示例（**示意**：左差右好）：

| 差（直搬/空洞） | 好（结论+证据+讲法） |
|-|-|
| bullets: `XPS shows a Cu 2p3/2 peak at 932.6 eV assigned to Cu+` | claim: `Cu 以孤立 Cu⁺ 单原子锚定在富氧空位 TiO₂ 上` |
| notes: `这一页讲 XPS 的结果。` | bullets: `EXAFS：只见 Cu–O 壳层（1.96 Å、配位 3.9），2.55 Å 无 Cu–Cu 散射`；`XPS：Cu 2p3/2 在 932.6 eV，归属 Cu⁺` |
| | notes: `先给结论再上证据：有人质疑单分散时，指 EXAFS 的两点——只有 Cu–O 键、没有 Cu–Cu 峰。下一页用性能对照说明这个位点值不值。` |

**第 3 步｜再跑同一条命令（自动合并改写 → 重建 → 渲染 → 自检 → 交付）**
```bash
python "$SKILL_DIR/scripts/run_pipeline.py" --case /input/case.json --work /app/work --outdir /app/output
```
脚本会把 `narrative.json` 合并回 `deck_spec.json`（自动备份 `deck_spec.pre_narrative.json`），
并在 `/app/work/narrative_report.json` 给出写前校验：缺哪些关键数值、每页丢了哪些数、中文占比、
备注复述页、示意图限定词、evidence 与页面对齐。按提示补齐后再重跑同一条命令即可。
目标：`check_deck` 全部通过、`result.json.status=success`、`/app/output/deck.pptx` 与 `preview.pdf` 存在。

> 只改个别页时也可以只跑 Step 4b + 5–8（见 §4）；也可以直接编辑 `work/deck_spec.json`（旧路径仍兼容，
> `narrative.json` 全空时不覆盖 spec）。改页数/加页需直接改 `deck_spec.json`。

## 2. 运行时事实（每次先确认，不要凭记忆）

1. 输入在 `/input/case.json`（或任务给的路径）与 `task.md`；资源清单在 `environment/resources.yaml`。
2. **`result.json` 字段由 `case.json` 的 `output_contract` 运行时决定**——`inspect_inputs.py` 会写出
   `work/00_contract.json`，**禁止写死字段名**；最终由 `contract_adapter.py` 动态对齐。
3. 中间文件放 `/app/work`，交付物放 `/app/output`；运行时 pptx/pdf/png 可以留在 `/app/output`，
   **提交包只收文本**。
4. 论文是唯一事实依据：先读真实 PDF/正文，不凭标题或文件名猜内容。
5. 先定位 Skill 目录：`SKILL_DIR` = 包含本 `SKILL.md` 的目录（平台通常 `/skills/weekly-skill`；
   找不到时 `ls /skills/*/SKILL.md`）。下文的 `python scripts/...` 均指 `$SKILL_DIR/scripts/...`。

## 3. 硬规则（违反即扣分；编号供自查引用）

- **H1 契约先行**：Step 1 必读 `case.json` 的 `output_contract` 与约束（页数上限、时长、语言、受众、
  字号下限、页脚）。看不到契约字段就按通用字段交付并在 `uncertainty` 说明，不假设字段固定。
- **H2 一页一主张**：每页 `claim`/标题是一个可讲述的结论，不是"结果 1/结果 2"；主线按
  **封面 → 背景与问题 → 方法 → 结果（结构/性能/机理/稳定性）→ 局限 → 结论** 组织，不按论文章节顺序搬运。
- **H3 数值不改写**：页面上的数字、单位、有效数字必须与论文原文一致；单位照抄原文体系（如 `μmol g-1 h-1`、`eV`、`wt%`），
  不换算、不四舍五入、不补造；页面不出现论文里没有的数字（年份/页数等元数据除外）。
- **H4 图表引用不张冠李戴**：只引用论文真实存在的 `Fig. N` / `Table N`；编号以**论文 PDF 里的题注**为准
  （图号 ≠ 素材文件名，如 `fig2_structure.png` 可能是 `Figure 1`）。无法确认就不引。
- **H5 示意图不冒充数据**：带 Schematic/示意图/not to scale 的图必须在本页写明
  "示意图（非实验数据/不按比例）"；不得把示意图当实验测量展示。
- **H6 页页可回溯**：每页 `slide_plan` 与 `evidence_map` 至少给一个定位：`Fig. N / Table N / Section X.Y / Abstract / p.N`；
  `evidence` 点名的图表编号必须在本页标题/要点/claim 中出现。
- **H7 备注不复述页面**：notes 写"怎么讲"——过渡、强调点、听众可能追问的补充证据；不得复述页面文字
  （与页面文本 Jaccard < 0.55），每页 ≥ 8 字，写入真实 notesSlide。
- **H8 模板不覆盖**：继承模板的母版页脚、版式（layout 名）、主题字体/主题色、页面尺寸；不改 theme/master，
  不自建满页浮动文本框代替标题/正文占位符；正文字号 ≥ 约束值（默认 ≥16pt），标题 ≥ 26pt，不溢出页面。
- **H9 诚实状态**：`status ∈ {success, partial, failed, stuck}`；缺图、降级渲染、未补全字段、识别失败都写
  `uncertainty` 并把状态降为 `partial`；不写没跑过的检查、不写平台分数。
- **H10 交付即证据**：`rendered_previews` 必须是真实导出的 PDF/PNG，`render_log` 记录真实后端/工具/字体/时间；
  没有 Office/LibreOffice 时使用内置兜底并在 `render_log.status` 标 `partial`。
- **H11 可复跑**：脚本与配置随产物打包（`/app/output/scripts`、`assets`、`usage_notes.md`、`reproduce.py`），
  让评审能按命令复现同一版式；输出不含随机因素。
- **H12 不编造来源**：`sources`/`uncertainty`/`changes` 写真实内容；不把本地复刻说成平台案例，不写令牌/密钥。

## 4. 标准流程（Step 0 → 8）

> 最省事路径：跑 `run_pipeline.py` → 改 `work/narrative.json` → 再跑 `run_pipeline.py`（§1）。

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
- 文本后端：`pdftotext -layout` → PyMuPDF/pypdf → 失败记 `partial`。**读一眼前 30 行确认标题/摘要提取正常**。
- 若 `paper` 或 `template` 未定位：用 `--paper/--template/--input-dir` 显式指定，不要猜内容。

### Step 2 抽主线证据（`analyze_paper.py`）
```bash
python "$SKILL_DIR/scripts/analyze_paper.py" --work /app/work
```
产出 `paper_analysis.json`：标题/作者/单位、章节树与角色、图/表题注（页码、是否 schematic）、逐句语料、
数值事实、表格数值事实、高优先级数值、研究问题/背景缺口/局限/结论句。
打开检查 `figures`/`tables` 的页码与题注、`high_priority_numbers` 是否覆盖摘要与结论的关键数字；
识别异常时（如双栏读序错乱）在 narrative/spec 修正并记录到 `uncertainty`。

### Step 3 抽图并对齐编号（`extract_figures.py`）
```bash
python "$SKILL_DIR/scripts/extract_figures.py" --work /app/work
```
优先 `pdfimages` 按 PDF 页序 + 题注顺序对齐编号（产出 `work/figures/figNN_*.png` 与 `figures_map.json`）；
不可用时才用 `figures_dir` 文件名模糊匹配并在 `method` 标明。**禁止按文件名假设 Fig 编号**。

### Step 4 起草（`draft_spec.py`）+ 4b 改写工作表（`apply_narrative.py`）
```bash
python "$SKILL_DIR/scripts/draft_spec.py" --work /app/work
python "$SKILL_DIR/scripts/apply_narrative.py" --work /app/work --init   # 仅首次
# 改写 /app/work/narrative.json 后：
python "$SKILL_DIR/scripts/apply_narrative.py" --work /app/work
```
草稿包含：页序（主线九要素：封面/背景缺口/研究问题/方法/示意图/结果-结构·光学·性能·机理·稳定性/局限/结论/备查）、
每页 claim/evidence/notes、关键小数与百分数与表格参数全覆盖、示意图限定语。
`apply_narrative.py` 合并改写并报告：`key_numbers` 覆盖、每页丢数、`zh` 占比、备注复述页、示意图限定词、
evidence-页面对齐、过长要点（`work/narrative_report.json`）。**按其提示补齐后再重跑**。
- 页数超限：草稿已按"备查页 → 示意图页 → 合并相邻结果页"裁剪并记 warning；不要缩字号硬塞。

### Step 5 生成可编辑 pptx（`build_deck.py`）
```bash
python "$SKILL_DIR/scripts/build_deck.py" --spec /app/work/deck_spec.json \
  --template "$(python -c "import json;print(json.load(open('/app/work/01_inputs.json'))['template'])")" \
  --out /app/output/deck.pptx --report /app/work/build_report.json
```
在模板包上生成：移除模板样例页；每页走版式占位符（封面 `Title Slide`，内容页 `Title and Content`，
版式名不存在时按"名称归一化→占位符语义"回退）；图片等比嵌入右侧版位；备注写入 notesSlide（独立 notes theme）；
正文字号 20→16pt 自适应，标题 30→26pt。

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
23 项检查（critical 标在 `verification.json.checks[].critical`）：deck 可解析、页数与 spec 一致、模板五项继承、
标题走占位符、字号下限、无越界、备注齐全/不复述、主线要素（**通用结构判据**，不绑定具体论文）、
首屏标题与论文一致、关键数值全覆盖、无来源不明数值、图表引用 0 编造、图表覆盖、证据映射逐页有效、
slide_plan 完整、evidence 与页面引文对齐、示意图限定词、图片嵌入、预览页数一致、**zh 任务中文占比**。
- 退出码 0=全过；3=有 critical 未过（看 `verification.json` 的 `checks[].pass=false` 与 `detail` 的修法）。
- 修法：缺数值/缺语言 → 改 `work/narrative.json` 对应页后重跑；缺要素 → 改 role/title/补页；
  备注复述 → 改写 notes；溢出/字号 → 删字或拆页（不低于 `min_body_pt`）。

### Step 8 交付结构化结果（`finalize_result.py`）
```bash
python "$SKILL_DIR/scripts/finalize_result.py" --work /app/work --outdir /app/output --spec /app/work/deck_spec.json
```
生成：`result.json`（动态对齐 `output_contract`，带 case_id/status/sources/uncertainty/changes）、`_contract_report.json`、
`slide_plan.json`、`evidence_map.json`、`speaker_notes.md`、`usage_notes.md`、`reproduce.py`、`scripts/`、`assets/`。
- 看 `_contract_report.json`：`defaulted_by_type` 或 `missing` 非空 → 如实标 `partial`。
- 交付前确认 `/app/output` 下 `deck.pptx`、`preview.pdf`、`result.json` 存在；`uncertainty` 写清任何降级。

### 一步跑通（推荐）
```bash
python "$SKILL_DIR/scripts/run_pipeline.py" --case /input/case.json --work /app/work --outdir /app/output
# → 改 /app/work/narrative.json → 再执行同一命令（已有 spec/narrative 不会被草稿覆盖；重新起草加 --redraft）
```

## 5. 脚本表（失败时怎么办）

| 脚本 | 作用 | 失败/异常时 |
|-|-|-|
| `inspect_inputs.py` | 读契约/约束/模板/论文文本 | 找不到论文或模板 → `status=partial` 并写 warnings；PDF 提取失败 → 尝试 tex/txt，仍无则如实报告 |
| `analyze_paper.py` | 抽章节/题注/数值/语义句 | 标题或章节识别差 → 在 narrative/spec 修正并在 uncertainty 记明 |
| `extract_figures.py` | 按页序题注对齐抽图 | 缺图/矢量图/扫描件 → 页面保留文字引用，不伪造图片 |
| `draft_spec.py` | 生成 spec 草稿 | 页数超限自动裁剪并记 warning；数值缺失进备查页 |
| `apply_narrative.py` | 生成/合并改写工作表 + 写前校验 | 未填写 → 保留草稿并提示；字段非法/超限 → 告警并截尾 |
| `build_deck.py` | 模板上生成 pptx + notes | 版式名不存在 → 回退 `Title and Content` 并记 warning；正文溢出 → 降字号到下限并告警 |
| `render_preview.py` | PDF/PNG 预览与 render_log | 无 Office/LibreOffice → 内置兜底 PDF，`render_log.status=partial` |
| `check_deck.py` | 23 项自检 | 任何 critical 未过 → 不宣称 success；按 `detail` 修正后重跑 |
| `finalize_result.py` | 契约对齐 + 运行包 | 契约字段缺失 → 按类型占位并强制 `status=partial` |
| `contract_adapter.py` | 动态契约对齐库 | 契约找不到 → 通用字段 + 说明 |
| `pptx_lite.py` | 纯标准库 OOXML 解析/审计 | 解析失败返回 error 字段，不抛异常 |

## 6. 异常处理（逐条有处置，不许沉默）

| 情况 | 处置 |
|-|-|
| PDF 加密/无法抽取文本 | 尝试 `pdftotext` 备用参数与其他库；仍失败则 `status=partial`，只输出可读部分并写 uncertainty |
| 扫描件/图片型 PDF（无文字层） | 记录 `ocr_needed`，不编造正文；按已得内容交付 partial 并提示需 OCR |
| 图表在 PDF 中缺失/为矢量图 | `extract_figures.py` 记录缺图；页面保留 `Fig. N` 文字引用并注明"原图未随 PDF 提供可抽取位图" |
| 图表编号与文件名不一致 | 一律以 PDF 题注页序为准（`pdfimages` 对齐），不按素材文件名猜 |
| 模板缺版式/占位符不足 | 按"名称归一化→占位符语义"回退 `Title and Content`/`Title Slide`，不新建母版；写 `build_report.warnings` |
| 长标题/正文溢出 | 标题 30→26pt 可两行；正文 20→16pt 自适应，仍溢出则提醒删字或拆页，不静默溢出 |
| 页数超限 | 裁剪备查页 → 示意图页 → 合并相邻结果页；记裁剪 |
| 字体缺失/字体替换 | 拉丁用模板主题 minor 字体，中文用 Microsoft YaHei；渲染回退不崩版即可，写入 uncertainty 不谎称已嵌入 |
| 渲染/导出失败 | 保留 deck 源文件，`render_log` 记错误与后端，`status=partial`；不伪造预览文件 |
| 公式/表格为图片 | 只做定位引用（Fig./Table + 页），不重绘、不改写数值 |
| 契约缺失或字段未知 | 用 `contract_adapter` 通用字段交付并 `status=partial`，在 uncertainty 列缺字段 |
| 关键数值缺失 | 从 `paper_analysis.json` 原句回溯补回对应页，不凭印象补数 |
| 语言未改写（`language_style` critical） | 改 `work/narrative.json` 对应页为中文（保留术语/单位/数值）后重跑 |

## 7. 自查清单（交付前逐条打勾）

- [ ] `result.json` 含 `case_id` 且覆盖 `case.json.output_contract` 全部字段（看 `_contract_report.json`）
- [ ] `status` 诚实：有降级/缺口写 `partial`；`uncertainty` 逐条写明
- [ ] `deck.pptx` 可打开、逐页可编辑；模板页脚/版式/主题字体/主题色/尺寸继承
- [ ] 页数 ≤ 上限且 ≥ 8；主线要素齐全；每页一个 claim；zh 任务页面为中文
- [ ] 所有关键小数/百分数上屏且与论文一致；页面无论文里没有的数值
- [ ] `Fig./Table` 引用真实存在、不张冠李戴；示意图注明示意
- [ ] 每页 `evidence_map` 有有效定位；`slide_plan` 逐页有 claim/role/evidence；evidence 点名的图表在本页出现
- [ ] notes 每页 ≥8 字且不复述页面；notesSlide 真实写入 pptx
- [ ] `preview.pdf` 页数与 deck 一致；`render_log` 记录真实后端
- [ ] `usage_notes.md`/`reproduce.py`/脚本资源已随 `/app/output` 打包

## 8. 最小调用示例（示意，非真实案例结果）

输入（示意）：`case.json` 声明 `output_contract: {editable_deck, slide_plan, evidence_map, speaker_notes, rendered_previews, render_log, template_used, verification}`，
约束 `slide_limit=12, language=zh-CN, min_body_pt=16`。

```bash
export SKILL_DIR=/skills/weekly-skill
python "$SKILL_DIR/scripts/run_pipeline.py" --case /input/case.json --work /app/work --outdir /app/output
# → 改 /app/work/narrative.json（每页 title/claim/bullets/notes）→ 再跑同一条命令 → /app/output/result.json
```
示意输出（**示例，不是正式案例得分**）：
```json
{"case_id":"demo","status":"success","editable_deck":"deck.pptx",
 "slide_plan":[{"slide":1,"role":"title","claim":"…","evidence":"Title, Abstract, p.1"}],
 "evidence_map":[{"slide":1,"locator":"Title, Abstract, p.1"}],
 "rendered_previews":["preview.pdf"],"render_log":{"backend":"libreoffice"}}
```
完整示例见 `references/quickstart_example.md` 与 `assets/example_spec.json`（均标明示例）。

## 9. 可调参数与按评语快速迭代

可调项集中在 `assets/deck_config.json`（版面/字号/阈值/zh_min_ratio/refs_coverage_min）与
`assets/slide_patterns.json`（角色文案/标题词表/页序）：

| 评语/问题 | 先改哪里 | 说明 |
|-|-|-|
| 内容还是英文/夹生 | `work/narrative.json` + `narrative_writing.md` | 改写不改数；`language_style` 会把关 |
| 页数太多/太少 | `deck_spec.json` 增删页 + `deck_config.json.min_slides` | 优先合并备查页/示意图页，保主线 |
| 字太小/溢出 | `deck_config.json.body_pt_candidates`、`build_deck.py` 的 `fit_body` | 下限 `min_body_pt` 不得降；优先删字/拆页 |
| 模板继承被扣 | 检查 `slide_patterns.json.roles` 的 layout 是否在模板 `available_layouts` 中 | 不改模板 theme/master |
| 备注像复述 | 改 `narrative.json.notes`，阈值 `notes_jaccard_max` | 参照 `references/narrative_arc.md` |
| 某类页缺要素 | `draft_spec.py` 对应 role 分支 + `slide_patterns.json` | 重跑 `--redraft` 后合并改写 |
| 数值/图号被质疑 | `analyze_paper.py` 的题注/数值正则，或直接改 spec/narrative 的 evidence | 以 PDF 原文为准，不迎合错误判据 |
| 语言风格不符 | `work/narrative.json` 改写（Agent 侧），脚本只兜底 | 不改数字与单位 |

**决策依据记录**：每次改动写进 `report/阶段报告-Q8.md` 的"决策记录"表（改了什么/为什么/哪条评语触发/前后对比）；
运行时 `result.changes` 与 `verification.json` 是当次证据。**不要为了本地分去改评测器或写死判据。**

## 10. 参考文件

- `references/narrative_writing.md`：narrative.json 改写规则、好/差对照、常见错误（**改写前先看**）
- `references/quickstart_example.md`：最小调用示例（虚构数据，含 narrative.json 写法）
- `references/usage.md`：完整使用说明（适用/依赖/输入输出/复跑/最小示例/边界/维护）
- `references/deck_spec_schema.md`：deck_spec 字段与改写规则
- `references/narrative_arc.md`：主线九要素、页序模板、角色提示与讲稿写法
- `references/evidence_rules.md`：证据定位、图表编号、数值/单位、示意图规则
- `references/failure_modes.md`：异常场景处置与诊断命令
- `references/rubric_alignment.md`：与评分维度（40/25/15/10/10+5）的对应、验证方法与迭代记录
- `assets/deck_config.json`：可调阈值；`assets/slide_patterns.json`：角色文案与标题词表
- `assets/evidence_schema.json`：spec 结构示意；`assets/example_spec.json`：最小示例（示意）
