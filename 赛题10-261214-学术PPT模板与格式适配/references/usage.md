# 使用说明 · 学术 PPT 模板与格式适配（academic-ppt-template-adapt）

版本：v4.0（2026-12-21）　适用 Skill：`SKILL.md`（本目录 `../SKILL.md`）

## 1. 适用场景

- 给定**论文 PDF/TXT** 与**必须套用的模板 `template.pptx`**（学术会议/组会/答辩模板），要求交付可编辑 `.pptx`、真实 PDF/PNG 预览、页级证据映射与模板套用/逐页偏差记录。
- 换模板重排、旧稿迁移到新模板、批量统一页脚/标题位置/字号层级等格式适配任务。
- 典型输入约束：`slide_limit`（页数上限）、`min_body_pt`（正文字号下限）、`min_title_pt`、`footer_text`、`language`、`audience`、`required_elements`，全部来自 `/input/case.json` 的 `constraints` 与 `output_contract`。

## 2. 边界与限制

- **只做模板适配与内容组织**：不重绘论文图表、不生成新科学数据、不做论文精读结论；示意图与实验数据严格区分。
- **不修改模板母版/主题**：仅复制模板包并重建 slide/notesSlide；版式不足时按规则降级并记录偏差。
- **数值照录**：要点与表格行来自原文/原表（保留数值与单位），改写措辞由上层在 `work/outline.json` 完成，脚本不臆造数值。
- **不保证观感完美**：版式只做结构合规（占位符、字号、越界、等比、一致），审美需人工复核。
- **不依赖 python-pptx**：纯标准库解析与生成 OOXML；预览渲染依赖本机渲染器（见依赖）。

## 3. 依赖与运行环境

| 依赖 | 必需 | 用途 | 缺失时行为 |
|-|-|-|-|
| Python 3.10+ 标准库 | 是 | 解析/构建/审计/契约适配 | 无法运行 |
| `pdftotext`（poppler，或 PyMuPDF / pypdf） | 二选一 | 论文文本抽取；都没有时可提供同名 `paper.txt` | `status=partial`，提示补充 `paper.txt` |
| Windows PowerPoint COM 或 LibreOffice (`soffice`) | 推荐 | 真实渲染 `preview.pdf` | `render_log.tool_missing=true`，只交付可编辑 pptx |
| `pdftoppm` | 可选 | PDF → PNG 预览页 | 仅缺 PNG，PDF 仍交付 |
| 字体 Calibri / Microsoft YaHei | 推荐 | 主题字体与中文回退 | `render_log.fonts` 如实记录缺失 |

安装提示：poppler 提供 `pdftotext`/`pdftoppm`；Windows 安装 Office 即具备 PowerPoint COM；Linux 安装 `libreoffice`。

## 4. 调用方式与目录

```bash
# 平台容器一键入口（推荐）：自动定位 Skill 根目录，默认 /input -> /app/output
bash /skills/weekly-skill/run.sh
# 或显式指定（Skill 安装在别处时把路径换成实际目录）：
python /skills/weekly-skill/scripts/run_pipeline.py \
    --case /input/case.json --input /input --out /app/output --work /app/work \
    --skill-dir /skills/weekly-skill
```

- 环境变量覆盖：`Q10_CASE` / `Q10_INPUT` / `Q10_OUT` / `Q10_WORK`；其余参数（`--outline/--template/--paper/--figures-dir`）原样透传给 `run_pipeline.py`。
- 仅依赖 Python 3.10+ 标准库；`python --version` 先确认版本。

可选参数：`--outline work/outline.json`（使用改写后的大纲）、`--template`/`--paper`/`--figures-dir`（覆盖自动发现）、`--skill-dir`（默认 `scripts` 的上级目录，用于把说明/规则/脚本复制进产物目录）。

运行后产物：

```
/app/output/
├── deck.pptx                 可编辑演示稿（继承模板母版/版式/占位符/主题）
├── preview.pdf              真实渲染 PDF（页数=幻灯片数）
├── preview_slide01.png …    逐页 PNG（pdftoppm, 60dpi）
├── result.json              覆盖 output_contract 的结构化结果
├── _contract_report.json    契约字段来源与默认值记录
├── SKILL.md / references/ / assets/ / scripts/   自包含 Skill 文本材料副本
/app/work/
├── 00_contract.json  01_inputs.json  02_template.json
├── outline.json      (内容唯一入口，可改写后 --outline 重跑)
├── build_report.json (版式选择、字号、图片位置、警告)
└── render_log.json   (渲染后端、尝试记录、字体、时间戳)
```

## 5. 关键方法与参数

- **版式选择**：按占位符结构（`ctrTitle+subTitle` → 封面版式；`title+body` → 内容版式），不硬编码版式名；`vertical/竖排/垂直` 版式扣分，`Title and Content/标题和内容` 加分。
- **字号阶梯**：封面标题 36pt、内容标题 28pt、正文 18pt（不低于契约 `min_body_pt`）；正文净字号档 ≤2 档。
- **版心与图表适配**：版心按模板页面宽高比例计算（封面/标题/正文/图框均为 `W,H` 的比例，4:3 与 16:9 均不越界）；图片 contain 等比缩放，偏差 ≤12%；媒体文件 ≥1KB 且可读宽高；素材按题注语义匹配，未命中退回 `fig{N}` 命名或顺序。
- **语言适配**：`constraints.language` 为 `en*` 时，固定页标题、图表短标签、示意图说明、讲稿备注切英文；`zh*` 用中文；正文证据始终照录原文。
- **批量一致性**：母版页脚继承、标题位置一致率 ≥99%、整册同一套字号/颜色/字体（Calibri + Microsoft YaHei）。
- **备注分离**：逐页备注另起讲解，与页面文字 Jaccard < 0.62；逐页 ≥8 字。
- **规则资产**：`assets/template_rules.json`（阈值/版式优先级/图表策略/异常策略）与 `assets/outline_schema.json`（大纲结构），可单点修改后复跑。

## 6. 最小示例

示例输入：4 页示例论文 + 含 `Title Slide`/`Title and Content` 的模板 + 2 张示例图（**以下为示例输出，非正式案例结果**）。

```bash
python scripts/run_pipeline.py --case input/case.json --input input \
    --out outputs --work work --skill-dir .
# [run_pipeline] status=success slides=10 render=powerpoint COM (Windows) audit_pass=True contract_filled=9 defaulted=[]
```

示例结果 `outputs/result.json` 字段结构：

```json
{
  "case_id": "local-q10-template-adapt",
  "status": "success",
  "editable_deck": "deck.pptx",
  "slide_plan": [{"slide": 1, "title": "…", "claim": "…", "role": "封面", "points": 0, "evidence": "Title, p.1"}],
  "evidence_map": [{"slide": 4, "claim": "…", "locator": "Fig. 1, p.3, Section 3.1", "figure": "Fig. 1", "quote": "…"}],
  "speaker_notes": {"1": "…", "4": "…"},
  "rendered_previews": ["preview.pdf", "preview_slide01.png"],
  "render_log": {"backend": "powerpoint COM (Windows)", "pages": 10, "output_files": ["preview.pdf"], "fonts": {"requested": ["Calibri", "Microsoft YaHei"], "found": ["Calibri", "Microsoft YaHei"]}},
  "template_used": {"template_file": "template.pptx", "layouts": ["Title Slide", "Title and Content"], "footer_text": "Lihua University · Annual Research Symposium 2026 · Track B"},
  "template_audit": {"aspects": {"footer": true, "layouts": true, "theme_fonts": true, "theme_colors": true, "slide_size": true}, "summary": {"min_body_pt": 18, "pictures": 2}},
  "verification": {"checks": [], "all_pass": true, "method": "audit_deck.py 直接解析 OOXML 实测"}
}
```

## 7. 异常处理

| 故障 | 识别方式 | 处置与记录 |
|-|-|-|
| 缺图 / 位图不可读 | `figures_dir` 缺失、图片无法读宽高或媒体 <1KB | 不补造图片，保留文字页；`uncertainty.figures_dir_missing`，`status=partial` |
| 模板版式不足 / 占位符缺失 | 版式清单无封面/内容占位符、模板解析失败 | 按 `fallback_order` 降级（Title Only / Section Header / 文本框），偏差写入 `template_audit` 与 `changes` |
| 文本溢出 / 页数超限 | 形状越出页面边界、幻灯片数 > `slide_limit` | 压缩要点或拆页，正文保持 ≥ `min_body_pt`；裁剪多余结果页，绝不靠缩小字号硬塞 |
| 字体缺失 | `render_log.fonts.found` 少于 requested | 回退主题字体 Calibri/Microsoft YaHei，记录在 `render_log`，不改主题 |
| 导出失败 / 渲染器不可用 | LibreOffice 与 PowerPoint COM 均失败或输出页数为 0 | 保留 `deck.pptx`，`render_log.backend=none`、`tool_missing=true`，不伪造 PDF/PNG |
| 论文抽取失败 | pdftotext/PyMuPDF/pypdf 全部失败且无 `paper.txt` | `status=partial`，交付模板骨架并提示补充文本 |

## 8. 自检、复跑与确定性

- 自检入口：`audit_deck.py` 对产物 pptx 实测页数、占位符标题比例、平均占位符数、正文字号、字体合规、越界、标题位置一致、正文净字号档、备注长度与相似度、图片真实性与等比；结果写入 `result.json.template_audit` 与 `verification`。
- 也可单独运行：`python scripts/audit_deck.py --deck output/deck.pptx --template input/template.pptx --out work/audit.json`。
- 复跑：同一输入重复执行 `run_pipeline.py`，`outline.json` 与 `deck.pptx` 的内容一致（无随机、无时间相关排序；只有 `render_log.timestamp`/`generated_at` 随时间变化）。改写大纲后重跑可复现同一版式规则。
- 核对清单：`verification.all_pass=true`、`status=success`、`preview.pdf` 页数=幻灯片数、`_contract_report.json.missing=[]`。

## 9. 维护与版本

- 维护入口：阈值与策略在 `assets/template_rules.json`（或直接由 `case.json.constraints` 覆盖）；版式/字号常量在 `build_deck.py`、`audit_deck.py`；图注语义匹配在 `draft_outline.py`。
- 修改后必须重跑 `run_pipeline.py` 并核对 `verification`；把"改了什么、为什么、回滚点"写进 `result.json.changes`。
- 版本记录：
  - v1.0：模板解析、论文抽取、大纲、占位符建 deck、PowerPoint COM 渲染、独立审计、契约适配。
  - v2.0：图表页标题改为短标签（防标题框截断）、新增 `assets/` 规则与大纲 schema、产物目录打包 Skill 材料（自包含复核）、预览绝对路径修复。
  - v3.0：题注分隔符兼容 `:`/`.`/`|`，支持未编号章节与缺方法/缺结果节的兜底抽取；标题与要点按容器估算换行（只裁文本不缩字号）；LibreOffice 独立配置目录重试与绝对路径渲染。
  - v4.0（2026-12-21，平台首轮 72/100 后第一次修改）：版心按页面宽高比例计算（4:3/16:9 通用）与竖排版式扣分；`language=en` 全链路英文标题/标签/讲稿；素材图号/顺序兜底；无图论文审计 n/a；契约字段语义词根模糊映射；`run.sh` 一键入口。
