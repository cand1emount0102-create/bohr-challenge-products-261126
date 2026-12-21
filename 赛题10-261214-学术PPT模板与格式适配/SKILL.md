---
name: academic-ppt-template-adapt
description: 学术 PPT 模板与格式适配：把论文/研究材料真正套进给定 PPT 模板（继承母版、版式与占位符，保留主题字体/主题色/页脚），在固定版心内排布标题与正文（字号不低于下限）、多图等比缩放不拉伸、整册页脚/标题位置/字号层级一致，并导出真实 PDF/PNG 预览、页级证据映射与逐页偏差记录。适用于给定论文 PDF 与 template.pptx 的组会/答辩汇报、模板迁移、换模板重排或格式合规检查。
---

# 学术 PPT 模板与格式适配

把「论文 + 给定模板」变成**真正继承模板**的可编辑 `.pptx`：内容写进版式占位符而不是浮在页面上的文本框，母版页脚/主题字体/主题色/页面尺寸原样保留，字号有下限、图片等比缩放、整册批量一致，并且能被他人按记录复跑与逐页核对。

## 何时使用

满足任一条件即触发本 Skill：
- 输入里同时有论文（PDF/TXT）与一个**必须套用的模板** `template.pptx`，要求生成学术汇报幻灯片；
- 要求把已有内容迁移/重排到新模板，且强调母版继承、版式占位符、字号下限、字体配色或页脚一致；
- 要求交付可编辑 pptx + PDF/PNG 预览 + 模板套用记录/逐页偏差记录/结果 JSON。

不适用：纯自由设计的创意幻灯（无模板约束）、只做图片重绘、或只写讲稿不产出 pptx。

## 输入与输出

| 项 | 位置 | 说明 |
|-|-|-|
| 任务契约 | `/input/case.json`（`output_contract`、`constraints`） | **第一步必读**，字段名/页数上限/字号下限/页脚文本以它为准，不硬编码 |
| 论文 | `inputs.paper`（默认 `input/paper.pdf`） | 文本抽取：pdftotext → PyMuPDF → pypdf → 同名 txt |
| 模板 | `inputs.template`（默认 `input/template.pptx`） | 只读解析，不覆盖主题/母版 |
| 图表 | `inputs.figures_dir`（默认 `input/figures/`） | 按图题注语义匹配文件名，写入时保持原始宽高比 |
| 输出目录 | `/app/output` | `deck.pptx`、`preview.pdf`、`preview_slideNN.png`、`result.json` |
| 中间产物 | `/app/work` | `00_contract.json`、`01_inputs.json`、`02_template.json`、`outline.json`、`build_report.json`、`audit` 报告等 |

`result.json` 覆盖 `case.output_contract` 的全部字段（字段名动态取契约）：`editable_deck`、`slide_plan`、`evidence_map`、`speaker_notes`、`rendered_previews`、`render_log`、`template_used`、`template_audit`、`verification`，并带 `case_id`、`status`、`summary`、`sources`、`uncertainty`、`changes`。

## 硬规则

- **H1 先读契约**：任何阈值（`slide_limit`、`min_body_pt`、`min_title_pt`、`footer_text`、`language`）从 `/input/case.json` 读，读不到才用 `assets/template_rules.json` 的默认值。
- **H2 模板是只读事实**：先解析模板的版式清单、占位符结构、主题字体/配色、母版页脚、**页面尺寸（宽高）**；构建时复制模板包，只删样例页与重建 slide/notesSlide，不改母版与主题。**版心矩形按模板页面宽高的固定比例计算（4:3、16:9 均不越界）**，不写死某一比例的绝对英寸。
- **H3 占位符优先**：标题/正文写入版式 `<p:ph>`（标题用 `title`/`ctrTitle`，正文用 `body`）；只有版式确实没有对应占位符时才降级为文本框，并把偏差写进 `template_audit`。
- **H4 字号下限**：正文 ≥ `min_body_pt`（默认实测 18pt），标题 ≥ `min_title_pt`（28pt，封面 36pt）；整册正文净字号档 ≤2 档。**溢出时压缩要点或拆页，不靠缩字号硬塞**。
- **H5 图表等比**：图片按原宽高比装入容器（contain），偏差 ≤12%；题注含 schematic/illustration 的图必须标注为示意，不当实验数据解读。
- **H6 证据逐页可回查**：每页 `slide_plan` 有 role/claim，`evidence_map` 有定位（Fig./Table/Section/页码 + 原文短句），数值只照录原文/原表，不编造；备注另起讲解，不复述页面文字（Jaccard < 0.62）。**页面标题、示意图说明与讲稿语言跟随 `constraints.language`（zh → 中文，en → 英文）**。
- **H7 预览必须真实**：pptx → PDF → PNG 由真实渲染器（PowerPoint COM 或 LibreOffice）生成；渲染不可用时 `render_log.tool_missing=true`、`status=partial`，**不伪造 PDF/PNG**。

## 标准流程（5 步，一条命令跑通）

**快速开始（平台容器，复制即用）**：

```bash
bash /skills/weekly-skill/run.sh          # 默认 /input/case.json /input /app/output /app/work
# 若 Skill 安装在别处，把上面的 /skills/weekly-skill 换成实际目录；等价命令：
python /skills/weekly-skill/scripts/run_pipeline.py \
    --case /input/case.json --input /input --out /app/output --work /app/work \
    --skill-dir /skills/weekly-skill
```

- 只用 Python 3.10+ 标准库（无需 pip 安装）；可选 `pdftotext` / `pdftoppm` / `soffice` 或 PowerPoint 用于取名与预览。
- 先 `python --version` 确认 ≥3.10；输入路径不存在时看 `/input` 下实际文件名，用 `--template/--paper/--figures-dir` 显式指定即可。
- 跑完先看 `/app/output/result.json` 的 `status` 与 `verification.all_pass`；`status=partial` 时读 `uncertainty` 了解降级原因，不要伪造预览或补造数据。

```bash
python scripts/run_pipeline.py --case /input/case.json --input /input \
    --out /app/output --work /app/work
```

内部顺序（也可逐步单独运行，便于定位）：

| 步骤 | 脚本 | 产物 | 自检 |
|-|-|-|-|
| 1 模板检查 | `inspect_template.py` | `work/02_template.json` | `valid=true`，版式/占位符/主题/页脚均非空 |
| 2 论文抽取 | `extract_paper.py` | `work/01_inputs.json(.sections.json)`、`work/paper.txt` | 章节数、图/表题注页码正确 |
| 3 大纲起草 | `draft_outline.py` | `work/outline.json` | 每页 role/title/claim/bullets/evidence/notes；页数 ≤ `slide_limit` |
| 4 建 deck + 渲染 | `build_deck.py` + `render_preview.py` | `out/deck.pptx`、`preview.pdf`、`preview_slideNN.png` | 占位符标题 100%，图片等比，PDF 页数=幻灯片数 |
| 5 审计 + 契约 | `audit_deck.py` + `contract_adapter.py` | `result.json`、`work/audit`、`_contract_report.json` | 审计 `all_pass=true`，契约字段无缺失 |

### 脚本清单

| 脚本 | 职责 |
|-|-|
| `pptx_lib.py` | 纯标准库 OOXML 解析（模板/幻灯片/占位符/字号/字体/颜色/图片尺寸/主题/备注/PDF 页数），无 python-pptx 依赖 |
| `inspect_template.py` | 模板事实抽取：版式、占位符、主题字体/配色、母版页脚、页面尺寸、样例页数 |
| `extract_paper.py` | 论文文本抽取（多工具回退）与结构解析：章节、图/表题注、关键数字、分页 |
| `draft_outline.py` | 从章节/题注生成页级大纲：封面→背景问题→方法→逐图结果页→参数表→局限→结论；图表与素材按题注语义匹配 |
| `build_deck.py` | 以模板包为骨架重建 slides/notesSlides：挑版式、写占位符、等比插图、写备注页（独立 theme2 的 notesMaster） |
| `render_preview.py` | 真实渲染：LibreOffice → PowerPoint COM，输出 `preview.pdf` 与 `preview_slideNN.png`，记录后端/字体/时间 |
| `audit_deck.py` | 独立审计：母版页脚、版式继承、主题字体/色、占位符、字号、越界、图片等比、备注分离、标题位置一致 |
| `contract_adapter.py` | 读契约（递归/JSON 块），按语义槽位填值，缺失/默认值如实标注，输出 `result.json` |
| `run_pipeline.py` | 端到端编排 + 失败降级 + 复制 Skill 文本材料进产物目录（自包含复核包） |
| `run.sh` | 一键入口：自动定位 Skill 根目录，默认 `/input` → `/app/output`，可用 `Q10_CASE/Q10_INPUT/Q10_OUT/Q10_WORK` 覆盖 |

## 关键决策依据（为后续迭代保留的可调点）

1. **版式选择**：按占位符结构选，不按版式名硬编码——封面优先含 `ctrTitle` + `subTitle`；内容页优先 `title` + 单 `body/obj`；对 `vertical / 竖排 / 垂直` 版式扣分，对 `Title and Content / 标题和内容` 加分（4:3、中文版式名、竖排版式混排也能选对）。
2. **字号阶梯**：封面标题 36pt / 内容标题 28pt / 正文 18pt（≥ 契约下限 16pt），只保留两级正文档；阈值集中在 `assets/template_rules.json` 与 `constraints`，可单点修改。
3. **图表适配**：版心按页面宽高比例计算——16:9 时右侧图框 `(0.505W, 0.21H, 0.44W, 0.50H)`、左侧正文宽 `0.44W`；4:3 时同样按比例缩放，不越界。按原图宽高比 contain，不裁切不拉伸；素材按题注语义匹配，语义无命中时退回 `fig{N}/figure_N` 命名或顺序匹配。
4. **内容可改写但不失真**：`work/outline.json` 是唯一内容入口；默认要点为原文/原表句子摘录（保留数值与单位），Agent 可改写措辞后只重跑第 4–5 步。
5. **偏差与不确定透明**：`template_audit` 记录逐页 `per_slide_deviations`、`summary`；`uncertainty` 记录渲染缺失、示意图、起始 deck 未迁移等真实边界；`status` 按实际降级为 `partial`。

## 异常处理

| 故障 | 识别 | 处置 |
|-|-|-|
| 缺图 / 位图不可读 | 无 figures 目录、媒体 <1KB、无法读宽高 | 不补造图片；保留文字页，`uncertainty` 记录 `figures_dir_missing`，`status=partial` |
| 模板缺版式 / 占位符不足 | 版式清单无合适占位符、模板解析失败 | 按 `fallback_order` 降级（Title Only/Section Header/文本框），偏差写入 `template_audit` 与 `changes` |
| 文本框溢出 / 页数超限 | 形状越出页面边界、页数 > `slide_limit` | 压缩要点或拆分页面，正文保持 ≥ `min_body_pt`；页数按上限裁剪结果页并记录 |
| 字体缺失 | `render_log.fonts.found` 少于 requested | 回退到模板主题字体 Calibri/Microsoft YaHei 并写入 `render_log`，不改变主题 |
| 导出失败 / 渲染器不可用 | soffice 与 PowerPoint COM 均失败 | 保留 `deck.pptx`，`render_log.backend=none`、`tool_missing=true`，不伪造 PDF/PNG |
| 论文文本抽取失败 | 所有 PDF 工具回退后仍为空 | `status=partial`，仅交付模板骨架与空白结构，提示提供 `paper.txt` |
| 模板为 4:3 / 中文版式名 / 含竖排版式 | 读 `slide_width/height` 与版式名 | 版心按宽高比例计算；竖排版式被扣分不选中；记录 `build_report.params.slide_in/box_in` |
| 英文论文 / `language=en` | 读 `constraints.language` | 固定页标题、图表短标签、示意图说明与讲稿切换英文；正文仍照录原文 |
| 契约字段名变化 / 新增未知字段 | 读 `output_contract` 原文 | 先按别名与语义槽匹配，再做语义词根兜底（deck/notes/evidence/audit…）；仍缺才按类型留空并标 partial |
| 论文无图无表（纯文字） | 大纲无 figure 页 | 审计对图片项记 n/a 而非失败；从摘要/结果句兜底生成"主要发现"页 |

## 自检与复跑

- 审计脚本独立于构建脚本：直接读产物 `.pptx` 的 OOXML，核对页数/占位符/字号/字体/越界/主题继承/图片宽高比/备注相似度；`result.json.template_audit` 与 `verification` 即审计结果。
- 复跑确定性：同一输入重复运行结果一致（无随机数、无时间相关排序；渲染时间戳只写入 `render_log.timestamp`）；对时间不敏感，可逐字节比对 `outline.json` 与 `deck.pptx` 的主要内容。
- 复跑命令：`python scripts/run_pipeline.py --case ... --out ... --work ...`；改写大纲时把 `work/outline.json` 回传 `--outline`。

## 最小示例

输入：`input/paper.pdf`（示例论文）+ `input/template.pptx`（含 `Title Slide` 与 `Title and Content` 版式）+ `input/figures/*.png`。

```bash
python scripts/run_pipeline.py --case input/case.json --input input \
    --out outputs --work work --skill-dir .
```

示意输出（示例，非正式案例结果）：`outputs/deck.pptx`（8–12 页，封面 + 背景问题 + 方法 + 逐图结果页 + 参数表 + 局限 + 结论）、`outputs/preview.pdf` 与 `outputs/preview_slideNN.png`、`outputs/result.json`（含 `slide_plan`/`evidence_map`/`speaker_notes`/`render_log`/`template_used`/`template_audit`/`verification`）。

## 版本与维护

- 版本：v4.0（2026-12-21）。v1 模板继承与占位符正文；v2 精简图表页标题 + 规则资产 + 产物自包含打包；v3 题注分隔符/兜底抽取/容器估算防溢出/soffice 独立 profile；**v4 平台首轮 72/100 后的第一次修改：① 版心改为按模板页面宽高比例计算（支持 4:3 与 16:9），竖排版式（vertical/竖排/垂直）扣分；② 增加 `constraints.language=en` 全链路英文标题/标签/讲稿；③ 图表素材语义未命中时按图号命名或顺序兜底；④ 审计对无图论文的图片项记 n/a；⑤ 契约适配器增加语义词根模糊槽映射；⑥ 新增 `run.sh` 一键入口与绝对路径快速开始**。
- 维护：改版式选择/字号/图表框 → 先改 `assets/template_rules.json` 或对应脚本常量，再重跑流水线并用 `audit_deck.py` 核对；每次修改在 `changes`/版本记录里写明"改了什么、为什么"。
- 依赖：Python 3.10+ 标准库；可选命令行 `pdftotext`、`pdftoppm`、LibreOffice 或 Windows PowerPoint（用于真实预览）。
- 详细使用说明与参数见 `references/usage.md`。
