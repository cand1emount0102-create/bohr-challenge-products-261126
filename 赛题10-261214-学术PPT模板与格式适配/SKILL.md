---
name: academic-ppt-template-adapt
description: 学术 PPT 模板与格式适配：先抽取模板事实与论文证据，再由 Agent 亲笔主笔页级主张/要点/证据/讲稿，经硬校验后套进给定 PPT 模板（继承母版、版式与占位符，保留主题字体/主题色/页脚），在固定版心内排布标题与正文（字号不低于下限）、多图等比缩放不拉伸、整册页脚/标题位置/字号层级一致，并导出真实 PDF/PNG 预览与逐页偏差记录。适用于给定论文 PDF 与 template.pptx 的组会/答辩汇报、模板迁移、换模板重排或格式合规检查。
---

# 学术 PPT 模板与格式适配（v5 作者稿门）

把「论文 + 给定模板」变成**真正继承模板且讲得清主线**的可编辑 `.pptx`：内容写进版式占位符，母版页脚/主题字体/主题色/页面尺寸原样保留，字号有下限、图片等比缩放、整册批量一致，并且能被他人按记录复跑与逐页核对。

**本 Skill 的核心不是一键生成**：自动草稿只会把原文长句塞进幻灯片。v5 强制「证据 brief → Agent 主笔 → 硬校验 → 套版渲染 → 目检修订」三阶段，硬错误不清零拒绝交付。

## 何时使用 / 适用条件

满足任一条件即触发本 Skill：
- 输入里同时有论文（PDF/TXT）与一个**必须套用的模板** `template.pptx`，要求生成学术汇报幻灯片；
- 要求把已有内容迁移/重排到新模板，且强调母版继承、版式占位符、字号下限、字体配色或页脚一致；
- 要求交付可编辑 pptx + PDF/PNG 预览 + 模板套用记录/逐页偏差记录/结果 JSON。

**限制与边界**：不适用纯自由设计的创意幻灯（无模板约束）、只做图片重绘、或只写讲稿不产出 pptx。本 Skill 不编造数据、不伪造渲染来源、不替代人工学术判断；缺失的图/渲染器/证据一律如实写入 `uncertainty` 与 `status=partial`。

## 输入与输出

| 项 | 位置 | 说明 |
|-|-|-|
| 任务契约 | `/input/case.json`（`output_contract`、`constraints`） | **第一步必读**，字段名/页数上限/字号下限/页脚/语言以它为准，不硬编码 |
| 论文 | `inputs.paper`（默认 `input/paper.pdf`） | 文本抽取：pdftotext → PyMuPDF → pypdf → 同名 txt |
| 模板 | `inputs.template`（默认 `input/template.pptx`） | 只读解析，不覆盖主题/母版 |
| 图表 | `inputs.figures_dir`（默认 `input/figures/`） | 按图题注语义匹配文件名，写入时保持原始宽高比 |
| 输出目录 | `/app/output` | `deck.pptx`、`preview.pdf`、`preview_slideNN.png`、`result.json` |
| 中间产物 | `/app/work` | `evidence_brief.json`、`author_template.json`、`authored_deck.json`、`authored_validation.json`、`outline.json`、`paper.txt`、`build_report.json`、`render_log.json`、`audit` 报告 |

`result.json` 覆盖 `case.output_contract` 的全部字段（字段名动态取契约）：`editable_deck`、`slide_plan`、`evidence_map`、`speaker_notes`、`rendered_previews`、`render_log`、`template_used`、`template_audit`、`verification`（含 `content_quality`），并带 `case_id`、`status`、`summary`、`sources`、`uncertainty`、`changes`。

## 硬规则

- **H1 先读契约**：任何阈值（`slide_limit`、`min_body_pt`、`min_title_pt`、`footer_text`、`language`）从 `/input/case.json` 读，读不到才用 `assets/template_rules.json` 的默认值。
- **H2 模板是只读事实**：先解析版式清单、占位符结构、主题字体/配色、母版页脚、**页面尺寸（宽高）**；构建时复制模板包，只删样例页与重建 slide/notesSlide，不改母版与主题。**版心按模板页面宽高的固定比例计算（4:3、16:9 均不越界）**。
- **H3 占位符优先**：标题/正文写入版式 `<p:ph>`（标题用 `title`/`ctrTitle`，正文用 `body`）；只有版式确实没有对应占位符时才降级为文本框，并把偏差写进 `template_audit`。
- **H4 字号下限**：正文 ≥ `min_body_pt`（默认实测 18pt），标题 ≥ `min_title_pt`（28pt，封面 36pt）；整册正文净字号档 ≤2 档。**溢出时压缩要点或拆页，不靠缩字号硬塞**。
- **H5 图表等比**：图片按原宽高比装入容器（contain），偏差 ≤12%；题注含 schematic/illustration 的图必须标注为示意，不当实验数据解读。
- **H6 证据逐页可回查**：每页 `slide_plan` 有 role/claim，`evidence_map` 有定位（Fig./Table/Section/页码 + 原文短句），**数值与单位照录原文、必须能在 `work/paper.txt` 命中**，不编造；备注另起讲解，不复述页面文字（Jaccard < 0.62）。固定页标题语言以 `constraints.language` 为准，未指定时跟随模板/论文主体语言，不机械按 `language=en` 切换。
- **H7 预览必须真实且不伪造**：优先 LibreOffice → PowerPoint COM 真实渲染；均不可用时才用 `stdlib_preview.py` 从同一 `outline.json` + 图片生成同源轻量 PDF/PNG，并在 `render_log` 如实写 `backend=stdlib-layout-preview`、`native_render=false`、`tool_missing=true`，`status` 仍标 `partial`。
- **H8 作者稿门（v5 核心）**：`work/authored_deck.json` 必须由 Agent 亲笔撰写；`authoring_gate.py validate` 报任何 hard error 时，`--phase finish` 拒绝生成正式 deck。`--phase auto --allow-auto-draft` 仅为应急降级，结果必然 `partial`，不得当作最终交付。

## 标准流程（三阶段，不可跳过主笔）

**阶段 A · 证据就绪**（平台容器复制即用）：

```bash
bash /skills/weekly-skill/run.sh
# 等价于：python /skills/weekly-skill/scripts/run_pipeline.py --phase prepare \
#   --case /input/case.json --input /input --out /app/output --work /app/work \
#   --skill-dir /skills/weekly-skill
```

产出 `work/evidence_brief.json`（模板事实、章节、图表题注与页码、关键数字、素材匹配、作者规则）与 `work/author_template.json`（**空白骨架示例，不是答案**）。此时 `result.json` 为 `status=partial, code=PREPARE_READY`。

**阶段 B · Agent 主笔 + 硬校验**：Agent 阅读 `evidence_brief.json`、`work/paper.txt` 与论文原文，亲笔写 `work/authored_deck.json`（覆盖 `author_template.json` 的占位符）：

```json
{"case_id": "...", "language": "zh-CN", "title": "...", "slides": [
  {"role": "封面", "layout": "cover", "title": "论文标题", "subtitle": "作者 · 机构 · 汇报",
   "claim": "一句话概括", "bullets": [],
   "evidence": {"locator": "Title, p.1", "quote": "原文标题"}, "notes": "开场讲解逻辑"},
  {"role": "结果-图表", "layout": "figure", "title": "Fig. 2 原子结构", "claim": "一句话主张",
   "bullets": ["2–4 条中文要点，单条可见长度 ≤48，数字照录原文"],
   "figure": "fig2_structure.png", "figure_ref": "Fig. 2", "figure_type": "data",
   "evidence": {"locator": "Fig. 2, p.3", "section": "Results", "quote": "原文题注短句"},
   "notes": "讲解逻辑与证据解读，不复述页面文字"}
]}
```

随后运行硬校验（exit 5 = 硬错误，禁止继续）：

```bash
python /skills/weekly-skill/scripts/authoring_gate.py validate --work /app/work
```

硬门要求：页数 ≤ `slide_limit`；封面/背景/方法/结果/结论页型齐备；标题可见长度 ≤36（封面 ≤82）；每页 1–4 条要点、单条 ≤48；所有带单位数值命中原文；图表页 `figure_ref` 与 `evidence.locator` 图号一致且文件存在；每页有 `evidence.locator`；讲稿 ≥8 字且与页面文字 Jaccard < 0.62。

**阶段 C · 套版、渲染、目检、修订**：

```bash
Q10_PHASE=finish bash /skills/weekly-skill/run.sh
# 或 python /skills/weekly-skill/scripts/run_pipeline.py --phase finish \
#   --case /input/case.json --input /input --out /app/output --work /app/work \
#   --skill-dir /skills/weekly-skill
```

打开 `/app/output/preview_slideNN.png` 与 `preview.pdf` 逐页目检折行、孤字、图文冲突；把修订写回 `work/authored_deck.json`，重新 `validate` 并 `--phase finish`，所有改动自动记入 `result.json.changes`。

### 脚本清单

| 脚本 | 职责 |
|-|-|
| `pptx_lib.py` | 纯标准库 OOXML 解析（模板/幻灯片/占位符/字号/字体/颜色/图片尺寸/主题/备注/PDF 页数） |
| `inspect_template.py` | 模板事实抽取：版式、占位符、主题字体/配色、母版页脚、页面尺寸、样例页数 |
| `extract_paper.py` | 论文文本抽取（多工具回退）与结构解析：章节、图/表题注、关键数字、分页 |
| `authoring_gate.py` | **v5 作者稿门**：证据 brief、空白作者骨架、硬校验、质量审计、作者稿→outline |
| `draft_outline.py` | 仅应急降级使用的自动起草器（正常主路径不调用） |
| `build_deck.py` | 以模板包为骨架重建 slides/notesSlides：挑版式、写占位符、等比插图、写备注页 |
| `render_preview.py` | 真实渲染：LibreOffice → PowerPoint COM，输出 PDF/PNG；原生不可用时调用同源兜底 |
| `stdlib_preview.py` | 同源轻量预览兜底（Pillow 优先，纯标准库降级），诚实标注非原生渲染 |
| `audit_deck.py` | 独立审计：母版页脚、版式继承、主题字体/色、占位符、字号、越界、图片等比、备注分离 |
| `contract_adapter.py` | 读契约（递归/JSON 块），按精确/别名/语义词根填值，输出 `result.json` |
| `run_pipeline.py` | `--phase prepare|finish|auto` 编排 + 失败降级 + 复制 Skill 文本材料进产物目录 |
| `run.sh` | 入口：默认 prepare，可用 `Q10_PHASE=finish` 或 `--phase finish` 完成交付 |

## 关键决策依据（为后续迭代保留的可调点）

1. **版式选择**：按占位符结构选，不按版式名硬编码——封面优先含 `ctrTitle` + `subTitle`；内容页优先 `title` + 单 `body/obj`；对 `vertical / 竖排 / 垂直` 版式扣分，对 `Title and Content / 标题和内容` 加分。
2. **字号阶梯**：封面标题 36pt / 内容标题 28pt / 正文 18pt（≥ 契约下限 16pt），只保留两级正文档；阈值集中在 `assets/template_rules.json` 与 `constraints`，可单点修改。
3. **图表适配**：版心按页面宽高比例计算——16:9 时右侧图框 `(0.505W, 0.21H, 0.44W, 0.50H)`、左侧正文宽 `0.44W`；4:3 时同样按比例缩放，不越界。按原图宽高比 contain，不裁切不拉伸；素材按题注语义匹配，语义无命中时退回 `fig{N}/figure_N` 命名或顺序匹配。
4. **内容主笔与质量门**：`work/authored_deck.json` 是唯一内容入口，长度/数值/图号/讲稿分离阈值集中在 `assets/outline_schema.json` 与 `authoring_gate.py`；Agent 可改写措辞后只重跑 validate + finish。
5. **偏差与不确定透明**：`template_audit` 与 `verification.content_quality` 记录逐页偏差与内容质量；`uncertainty` 记录渲染降级、示意图、起始 deck 未迁移等真实边界；`status` 按实际降级为 `partial`。

## 异常处理

| 故障 | 识别 | 处置 |
|-|-|-|
| 缺图 / 位图不可读 | 无 figures 目录、媒体 <1KB、无法读宽高 | 不补造图片；保留文字页，`uncertainty` 记录 `figures_dir_missing`，`status=partial` |
| 模板缺版式 / 占位符不足 | 版式清单无合适占位符、模板解析失败 | 按 `fallback_order` 降级（Title Only/Section Header/文本框），偏差写入 `template_audit` 与 `changes` |
| 文本框溢出 / 页数超限 | 形状越出页面边界、页数 > `slide_limit` | 作者稿门先拦截超长，构建期仍按容器估算裁剪（不缩字号）；必要时拆页 |
| 字体缺失 | `render_log.fonts.found` 少于 requested | 回退到模板主题字体 Calibri/Microsoft YaHei 并写入 `render_log`，不改变主题 |
| 导出失败 / 渲染器不可用 | soffice 与 PowerPoint COM 均失败 | 保留 `deck.pptx`，启用 `stdlib_preview.py` 同源轻量 PDF/PNG，如实标注 `native_render=false`、`tool_missing=true`、`status=partial` |
| 论文文本抽取失败 | 所有 PDF 工具回退后仍为空 | `status=partial`，仅交付模板与空白结构，提示提供 `paper.txt` |
| 模板为 4:3 / 中文版式名 / 含竖排版式 | 读 `slide_width/height` 与版式名 | 版心按宽高比例计算；竖排版式被扣分不选中；记录 `build_report.params.slide_in/box_in` |
| 英文论文 / `language=en` | 读 `constraints.language` 或模板/论文主体语言 | 固定页标题、图表短标签、示意图说明与讲稿跟随语言；正文证据始终照录原文 |
| 契约字段名变化 / 新增未知字段 | 读 `output_contract` 原文 | 先按精确/别名匹配，再按语义词根加权模糊匹配；仍缺才按类型留空并标 partial |
| 论文无图无表（纯文字） | 大纲无 figure 页 | 审计对图片项记 n/a 而非失败；从摘要/结果句兜底生成"主要发现"页 |
| 作者稿不合格 | `authoring_gate.py validate` exit 5 | 按 `authored_validation.json` 修正 `work/authored_deck.json`；`--phase finish` 拒绝生成正式 deck |

## 自检与复跑

- 双审计：`audit_deck.py` 直接读产物 `.pptx` OOXML 核对页数/占位符/字号/字体/越界/主题继承/图片宽高比/备注相似度；`authoring_gate.quality_checks` 核对证据定位/原文引用/图号/讲稿分离/长度，两者并入 `result.json.verification`。
- 复跑确定性：同一作者稿重复运行结果一致（无随机数、无时间相关排序；渲染时间戳只写入 `render_log.timestamp`）。
- 复跑命令：`Q10_PHASE=finish bash /skills/weekly-skill/run.sh`（用同一 `work/authored_deck.json`）。

## 最小示例（示例，非正式案例结果）

输入：`input/paper.pdf`（示例论文）+ `input/template.pptx`（含 `Title Slide` 与 `Title and Content` 版式）+ `input/figures/*.png`。

```bash
bash /skills/weekly-skill/run.sh          # prepare: 生成 evidence_brief.json
# Agent 按 brief 写 work/authored_deck.json 并 validate
Q10_PHASE=finish bash /skills/weekly-skill/run.sh
```

示意输出：`outputs/deck.pptx`（8–12 页，封面 + 背景问题 + 方法 + 逐图结果页 + 参数表 + 局限 + 结论）、`outputs/preview.pdf` 与 `outputs/preview_slideNN.png`、`outputs/result.json`。

## 版本与维护

- 版本：v5.0（2026-12-26）。v1 模板继承与占位符正文；v2 精简图表页标题 + 规则资产 + 产物自包含打包；v3 题注分隔符/兜底抽取/容器估算防溢出/soffice 独立 profile；v4 版心比例化 + 英文语言包 + 素材命名兜底 + 契约模糊槽 + `run.sh`；**v5 平台 72/71.33 后的激进改造：从一键自动成稿改为「证据 brief → Agent 主笔 → 硬校验 → 套版渲染 → 目检修订」三阶段作者稿门，新增内容质量审计、同源轻量 PDF/PNG 渲染兜底，隔离 v4 的机械语言切换与模糊槽误映射**。
- 维护：改版式选择/字号/图表框 → 先改 `assets/template_rules.json`；改作者稿长度/数值/图号/讲稿规则 → 改 `assets/outline_schema.json` 与 `authoring_gate.py`；每次修改在 `changes`/版本记录里写明"改了什么、为什么"。
- 依赖：Python 3.10+ 标准库；可选 Pillow（轻量预览文字绘制）、`pdftotext`、`pdftoppm`、LibreOffice 或 Windows PowerPoint（原生预览）。
- 详细使用说明与参数见 `references/usage.md`。
