---
name: q8-paper-to-academic-deck
description: 论文转学术 PPT（Q8）。给定论文 PDF/TeX/文本与学术汇报模板，抽取主线与逐页逐字引文证据，按模板母版/版式/占位符生成可编辑 .pptx、逐页讲稿、证据闸门（引文/数值/覆盖）与自包含 result.json。适用于组会/答辩/会议汇报的论文转幻灯片任务。
---

# 论文转学术 PPT（Paper → Academic Deck）

> 目标：把一篇论文变成**主线成立、页页可回溯（逐字引文可核对）、模板可继承、可编辑可放映**的学术汇报，
> 不是把摘要段落切块贴进页面。交付的核心是**证据链与可核验性**，不是画面观感。

## 0. 执行协议（最高优先级，先照做再读别的）

1. **先读契约**：首个响应读 `case.json`（`/input/case.json` 或任务给的路径），原样抄下 `output_contract`
   全部字段名与 `case_id`；字段由运行时决定，**禁止写死**。
2. **骨架先行**：同响应立刻写 `result.json` 骨架（契约字段齐全、值占位、`status=in_progress`）：
   `python "$SKILL_DIR/scripts/init_result.py" --case /input/case.json --out /app/output/result.json`
3. **每步落盘**：脚本每步写 `work/` 或 `output/`；不要等最后一次性生成。
4. **广度优先**：先跑通全链拿到可评产物（`deck.pptx` + `result.json`），再回头改写与精修。
5. **预算熔断**：约 48 次请求 / 700 秒即停止新工作：保存已有、如实降级（写 `uncertainty`）后交付现状。
6. **写前自检**：写/改任何 JSON 后 `python -c "import json;json.load(open('路径'))"` 通过再继续。
7. **不装包、不编造**：不执行 `pip`；不编造数值、引文、预览、来源或分数；环境缺什么就如实登记。

## 1. 最短路径：2 次命令 + 1 次改写

```bash
export SKILL_DIR=/skills/weekly-skill        # 含本 SKILL.md 的目录；找不到就 ls /skills/*/SKILL.md
python "$SKILL_DIR/scripts/init_result.py" --case /input/case.json --out /app/output/result.json
python "$SKILL_DIR/scripts/run_pipeline.py" --case /input/case.json --work /app/work --outdir /app/output
# → 打开 /app/work/narrative.json：每页只填 title/claim/bullets/notes（空字段沿用草稿）
python "$SKILL_DIR/scripts/run_pipeline.py" --case /input/case.json --work /app/work --outdir /app/output
```

- **首遍**（未改写）：`check_deck` 预期 23/24（唯一未过是语言提示 `language_style`，非 critical）、
  `status=success`、`evidence_gate` 12/12 页有逐字引文。
- **改写后**（第二次命令）：`check_deck` 24/24、`gates.numeric_gate.unbacked={}`、`status=success`。
- 改写是**唯一需要模型判断的地方**（把规则草稿改成听众语言 + 具体讲法），逐字段写法与好/差对照见
  `references/narrative_writing.md`；完整示例见 `references/quickstart_example.md`。

| | 差（复述/口号） | 好（结论化 + 数字 + 讲法） |
|-|-|-|
| bullets | `该研究取得了较好的结果，性能显著提升` | `Cu1/OV-TiO2：CH4 产率 18.6 μmol g-1 h-1，选择性 78.5%，较 TiO2 提升 4.2 倍` |
| notes | `本页介绍了产率与选择性` | `先报主数和选择性，再给对照 TiO2 的 4.4 作参照；提醒听众比较口径是同一 AM 1.5G 下的 4 h 产率` |

**不得改动**：数字、单位、`Fig. N` / `Table N` / `Section` / `p.N` 定位、`quotes[]`；`narrative.json` 里的
`keep_numbers` 一个都不能少（缺了会被 `key_numbers` critical 拦下）。

## 2. 硬规则（违反即扣分）

- **H1 契约先行**：`output_contract` 与约束（页数上限、时长、语言、受众、字号下限、页脚）运行时读取。
- **H2 一页一主张**：主线 **封面 → 背景与问题 → 方法 → 结果（结构/性能/机理/稳定性）→ 局限 → 结论**；
  不按论文章节顺序搬运段落。
- **H3 数值不改写**：数字/单位/有效数字与论文原文一致，不换算、不取整、不补造；页面不出现论文里没有的数。
- **H4 图表引用不张冠李戴**：只引论文真实存在的 `Fig. N` / `Table N`；编号以 PDF 题注页序为准，不按素材文件名猜。
- **H5 示意图不冒充数据**：示意图页标题或要点写明"示意图（非实验数据/不按比例）"。
- **H6 页页可回溯**：每页有定位（`Fig./Table/Section/Abstract/p.N`）且挂**逐字引文** `quotes[]`；
  引文必须逐字存在于论文原文（只允许空白/断行连字符/标点旁空白的归一化）。
- **H7 备注不复述页面**：notes 写"怎么讲"（过渡 + 强调点 + 可能追问），与页面文字 Jaccard < 0.55，每页 ≥ 8 字。
- **H8 模板不覆盖**：继承母版页脚、版式、主题字体/色、页面尺寸；不改 theme/master；正文 ≥ `min_body_pt`（默认 16），
  标题 ≥ 26pt，不溢出页面。
- **H9 诚实状态**：`status ∈ {success, partial, failed, blocked}`；缺口/降级写 `uncertainty` 与 `degrade_chain`。
- **H10 不伪造预览**：有渲染器就导出真 PDF/PNG；没有就登记 `render.status=no_renderer`，**不写占位假 PDF**。
- **H11 可复跑**：脚本与配置随 `output/` 打包（`scripts/`、`assets/`、`usage_notes.md`、`reproduce.py`）；无随机因素。
- **H12 不编造来源**：`sources`/`uncertainty`/`changes` 写真实内容；不把本地复刻说成平台案例，不写密钥。

## 3. 流水线（`run_pipeline.py` 内部 10 步，也可单跑）

| 步 | 脚本 | 产出/作用 |
|-|-|-|
| 0 | `init_result.py` | 读契约写 `result.json` 骨架（in_progress） |
| 1 | `inspect_inputs.py` | `00_contract.json` / `01_inputs.json` / `02_template.json` / `paper_pages.json`；论文文本：`--paper-text` → pdftotext-layout → PyMuPDF → pypdf → 目录 txt 兜底 |
| 2 | `analyze_paper.py` | 章节/题注/数值事实/表格事实/研究问题/局限/结论 → `paper_analysis.json` |
| 3 | `extract_figures.py` | 按 PDF 页序与题注对齐抽图（PyMuPDF → pdfimages → figures_dir 三档，`method` 如实记录） |
| 4 | `draft_spec.py` | 确定性草稿 `deck_spec.json`，每页附 `quotes[]`（原文句/表行/题注，逐字可验证） |
| 4b | `apply_narrative.py` | 首次 `--init` 生成 `work/narrative.json`；填写后合并回 spec、写前校验、为原文可命中的新数字补上下文引文 |
| 5 | `evidence_gate.py` | 引文回证 + 数值回证 + 覆盖率 → `work/evidence_gate.json`（四态显式） |
| 6 | `build_deck.py` | 在模板包上生成可编辑 pptx（保留母版/主题/版式/尺寸，notesSlide，图片等比） |
| 7 | `render_preview.py` | LibreOffice → PowerPoint COM → 外部 PDF → 无则 `no_renderer`（不伪造） |
| 8 | `check_deck.py` | 24 项自检 → `work/verification.json`；退出码 3 = 有 critical 未过 |
| 9 | `gain_evidence.py` | 机器统计增益数字（内部代理基线）→ `work/gain_evidence.json` |
| 10 | `finalize_result.py` | 契约动态对齐 + 自包含证据包 + 运行说明/复跑包 → `output/result.json` |

已有 `deck_spec.json` 不会被覆盖（保护改写版）；要重新起草加 `--redraft`；`case_id` 变化会自动备份重起草。
可用参数：`--paper-text <txt>`（无 PDF 文本层时喂入平台文本工具结果）、`--pre-rendered-pdf <pdf>`（外部渲染器产物）、
`--allow-fallback-pdf`（**仅本地调试**）。

## 4. 证据闸门与四态（评审可直接核对）

`result.json` 的两个核心块（机器生成，不手写）：

- `deliverable.slides[]`：逐页 `title/claim/bullets/figures/notes` + `evidence[]`（每条含 `type/locator/quote/page`）
  + `numeric_backed`；一个文件就能逐页核对"主张→要点→图→讲稿→论文原文引文→数值有据"。
- `gates`：`quote_gate`（引文逐字命中：checked/passed/fails/fail_items）、`numeric_gate`（页面小数/百分数/带单位数
  必须在本页 quotes 中逐字出现，`unbacked` 列页与数字）、`coverage_gate`（有已验证引文的页占比）。
- 四态显式：`enforced` / `skipped_not_provided` / `not_found` / `unreadable`；**未运行 ≠ 通过**。
- 另有 `template_fit`（逐页 layout match + 页脚/主题/尺寸继承）、`gain_evidence`（标注 internal_proxy）、
  `render`（ok / no_renderer / partial）、`degrade_chain`、`changelog`。

## 5. 环境与降级（不靠运气）

| 情况 | 处理 |
|-|-|
| 没有 poppler / 没有 pdftotext | 自动走 PyMuPDF → pypdf；仍不行就 `--paper-text` 喂入文本（`backend=provided_text`） |
| 没有 PyMuPDF/pdfimages | 抽图退到 `figures_dir` 模糊匹配，`figures_map.method` 如实记录，页面保留文字引用 |
| 没有 LibreOffice/COM | `render.status=no_renderer`，删除旧预览、不伪造；有外部渲染器产物用 `--pre-rendered-pdf` 登记 |
| 扫描件/无文字层 | 记 `ocr_needed` 警告，不编造正文；可先 OCR 后 `--paper-text` 传入 |
| 模板缺版式/占位符不足 | 回退 `Title and Content`；`template_fit.per_slide` 可见实际使用版式 |
| 改写带入原文数字但本页 quotes 未覆盖 | `apply_narrative` 自动从原文补逐字上下文引文；原文找不到的数字留在 `numeric_gate.unbacked` 报出 |
| 页数超限 | 先裁备查页/示意图页，再合并相邻结果页；保封面/背景/方法/结果/局限/结论 |

## 6. 异常处理（逐条有处置，不许沉默）

| 情况 | 处置 |
|-|-|
| 缺图/矢量图/题注错位 | 不伪造图片，页面留 `Fig. N` 文字引用；在 `uncertainty` 说明（`extract_figures` 的 warnings） |
| 标题/章节识别异常（双栏乱序） | 在 `narrative.json` 改 title/claim/bullets，并在 `uncertainty` 记明；数值/定位仍以 `paper_analysis` 为准 |
| 关键数值缺失 | 从 `paper_analysis.json` 原句回溯补回对应页；不凭印象补数（`key_numbers` critical） |
| 引文未逐字命中 | 看 `evidence_gate.quote_gate.fail_items`；以原文为准改 `quotes` 或删掉不可核对的句子 |
| 渲染/导出失败 | 保留 deck 源文件，`render_log` 记 attempts 与 no_renderer；`status` 不虚报成功 |
| 契约缺失/字段未知 | `contract_adapter` 按类型占位并把 `status` 降为 `partial`，在 `uncertainty` 列缺字段 |

## 7. 交付前自查清单

- [ ] `result.json` 含 `case_id` 且覆盖 `output_contract` 全部字段（看 `_contract_report.json`）
- [ ] `status` 诚实：缺口/降级 → `partial`；无渲染器 → `render.status=no_renderer` + `uncertainty`
- [ ] `deliverable.slides` 逐页有 quote；`gates.quote_gate.fails=0`；`gates.numeric_gate.unbacked={}`
- [ ] `deck.pptx` 可打开、逐页可编辑；`template_fit.layout_match` 全 match、5 项继承为 true
- [ ] 页数 ≤ 上限且 ≥ 8；主线要素齐全；每页一个 claim
- [ ] 关键小数/百分数全部上屏且与论文一致；页面无论文里没有的数；示意图注明示意
- [ ] notes 每页 ≥ 8 字、不复述页面；`preview.pdf`（若有）页数一致
- [ ] `usage_notes.md`/`reproduce.py`/`scripts/`/`assets/` 已随 `output/` 打包

## 8. 可调参数与迭代

阈值集中在 `assets/deck_config.json`（字号/页数/备注相似度/`key_number_coverage_min`/`refs_coverage_min`/
`zh_min_ratio`/`evidence_coverage_min`）与 `assets/slide_patterns.json`（角色文案与标题词表）。
改判据的取舍写进 `report/阶段报告`；**不要为了分数改评测器或写死案例判据**。

| 问题 | 先改哪里 |
|-|-|
| 页数太多/太少 | `deck_spec.json` 增删页 + `deck_config.json.min_slides` |
| 字太小/溢出 | `body_pt_candidates` 与 `build_deck.py` 的 fit；不降 `min_body_pt`，优先删字/拆页 |
| 备注像复述 | `narrative.json` 的 notes；阈值 `notes_jaccard_max` |
| 数值/图号被质疑 | `quotes` 与 `paper_analysis.json`；以 PDF 原文为准 |
| 页面还是英文 | `narrative.json` 改中文要点（保留术语/单位/数字）；`language_style` 会提示 |

## 9. 参考文件

- `references/usage.md`：完整使用说明（依赖/输入输出/复跑/边界）
- `references/narrative_writing.md`：`narrative.json` 逐字段写法、三页好/差对照、notes 三句法
- `references/evidence_and_gates.md`：引文/数值/覆盖三闸门定义、四态、常见错误与修法
- `references/quickstart_example.md`：虚构输入的端到端示例（含新 result 结构）
- `references/deck_spec_schema.md`：`deck_spec.json` 字段（含 `quotes`）
- `references/narrative_arc.md`：主线九要素、页序、角色提示
- `references/evidence_rules.md`：定位、图表编号、数值/单位、示意图规则
- `references/failure_modes.md`：异常场景与诊断命令
- `references/rubric_alignment.md`：与评分维度的对应、平台分轨迹与改动→证据映射
- `assets/`：`deck_config.json`、`slide_patterns.json`、`evidence_schema.json`、`example_spec.json`、`notes_master.json`
