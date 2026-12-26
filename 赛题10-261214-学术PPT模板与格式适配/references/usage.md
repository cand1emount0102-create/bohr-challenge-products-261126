# 使用说明 · 学术 PPT 模板与格式适配（academic-ppt-template-adapt）

版本：v5.0（2026-12-26）　适用 Skill：`SKILL.md`（本目录 `../SKILL.md`）

## 1. 适用场景

- 给定**论文 PDF/TXT** 与**必须套用的模板 `template.pptx`**（学术会议/组会/答辩模板），要求交付可编辑 `.pptx`、真实 PDF/PNG 预览、页级证据映射与模板套用/逐页偏差记录。
- 换模板重排、旧稿迁移到新模板、批量统一页脚/标题位置/字号层级等格式适配任务。
- 典型输入约束：`slide_limit`、`min_body_pt`、`min_title_pt`、`footer_text`、`language`、`audience`、`required_elements`，全部来自 `/input/case.json` 的 `constraints` 与 `output_contract`。

## 2. 边界与限制

- **只做模板适配与内容组织**：不重绘论文图表、不生成新科学数据、不做论文精读结论；示意图与实验数据严格区分。
- **不修改模板母版/主题**：仅复制模板包并重建 slide/notesSlide；版式不足时按规则降级并记录偏差。
- **数值照录且可回查**：Agent 主笔的要点与表格行必须保留原文数值与单位，所有带单位数值须命中 `work/paper.txt`；脚本不臆造数值。
- **不保证观感完美**：版式只做结构合规（占位符、字号、越界、等比、一致）与可执行长度约束，审美需渲染目检复核。
- **不依赖 python-pptx**：纯标准库解析与生成 OOXML；原生预览依赖渲染器，缺失时启用诚实标注的同源轻量兜底。

## 3. 依赖与运行环境

| 依赖 | 必需 | 用途 | 缺失时行为 |
|-|-|-|-|
| Python 3.10+ 标准库 | 是 | 解析/主笔门/构建/审计/契约适配/轻量预览 | 无法运行 |
| `pdftotext`（poppler，或 PyMuPDF / pypdf） | 二选一 | 论文文本抽取；都没有时可提供同名 `paper.txt` | `status=partial`，提示补充 `paper.txt` |
| Windows PowerPoint COM 或 LibreOffice (`soffice`) | 推荐 | 真实渲染 `preview.pdf` | 启用 `stdlib_preview.py` 同源轻量 PDF/PNG，`native_render=false`、`status=partial` |
| `pdftoppm` | 可选 | PDF → PNG 预览页 | 由同源轻量布局 PNG 补齐，记录 `png_backend` |
| Pillow | 可选 | 同源轻量预览的中英文字与图片绘制 | 纯标准库绘制布局与 PNG/PDF，仍可检 |
| 字体 Calibri / Microsoft YaHei | 推荐 | 主题字体与中文回退 | `render_log.fonts` 如实记录缺失 |

安装提示：poppler 提供 `pdftotext`/`pdftoppm`；Windows 安装 Office 即具备 PowerPoint COM；Linux 安装 `libreoffice`。

## 4. 调用方式与目录（v5 三阶段作者稿门）

```bash
# 阶段 A：证据就绪（默认 prepare）
bash /skills/weekly-skill/run.sh
# 或显式：
python /skills/weekly-skill/scripts/run_pipeline.py --phase prepare \
    --case /input/case.json --input /input --out /app/output --work /app/work \
    --skill-dir /skills/weekly-skill

# 阶段 B：Agent 阅读 work/evidence_brief.json 与 work/paper.txt，亲笔写 work/authored_deck.json
python /skills/weekly-skill/scripts/authoring_gate.py validate --work /app/work

# 阶段 C：套版、渲染、审计、交付；再目检 PNG 并按需修订作者稿重跑
Q10_PHASE=finish bash /skills/weekly-skill/run.sh
# 或 python /skills/weekly-skill/scripts/run_pipeline.py --phase finish ...
```

- 环境变量覆盖：`Q10_CASE` / `Q10_INPUT` / `Q10_OUT` / `Q10_WORK` / `Q10_PHASE`；其余参数（`--outline/--template/--paper/--figures-dir/--allow-auto-draft`）原样透传。
- `--phase auto` 是应急降级：有合格作者稿时走 finish；无作者稿且未加 `--allow-auto-draft` 时返回 `AUTHORING_REQUIRED`，绝不静默用自动草稿冒充正式交付。
- `authoring_gate.py validate` exit 5 = 硬错误，`--phase finish` 会拒绝生成正式 deck 并输出 `authored_validation.json`。

运行后产物：

```
/app/output/
├── deck.pptx                 可编辑演示稿（继承模板母版/版式/占位符/主题）
├── preview.pdf              原生渲染 PDF，或同源轻量 PDF（诚实标注）
├── preview_slide01.png …    逐页 PNG（pdftoppm 90dpi 或同源轻量渲染）
├── result.json              覆盖 output_contract 的结构化结果
├── _contract_report.json    契约字段来源与默认值记录
├── SKILL.md / references/ / assets/ / scripts/   自包含 Skill 文本材料副本
/app/work/
├── 00_contract.json  01_inputs.json  02_template.json  constraints.json  input_paths.json
├── evidence_brief.json    模板事实 + 论文证据 + 作者规则（阶段 A）
├── author_template.json    空白骨架示例（非正式答案）
├── authored_deck.json      Agent 亲笔主笔的唯一内容入口（阶段 B）
├── authored_validation.json  作者稿硬校验明细
├── outline.json            由 to_outline 规范化生成，交给 build_deck
├── build_report.json (版式选择、字号、图片位置、警告)
└── render_log.json   (渲染后端、是否原生、尝试记录、字体、时间戳)
```

## 5. 关键方法与参数

- **版式选择**：按占位符结构（`ctrTitle+subTitle` → 封面版式；`title+body` → 内容版式），不硬编码版式名；`vertical/竖排/垂直` 版式扣分，`Title and Content/标题和内容` 加分。
- **字号阶梯**：封面标题 36pt、内容标题 28pt、正文 18pt（不低于契约 `min_body_pt`）；正文净字号档 ≤2 档。
- **版心与图表适配**：版心按模板页面宽高比例计算（4:3 与 16:9 均不越界）；图片 contain 等比缩放，偏差 ≤12%；媒体文件 ≥1KB 且可读宽高；素材按题注语义匹配，未命中退回 `fig{N}` 命名或顺序。
- **作者稿门阈值**（`assets/outline_schema.json` / `authoring_gate.py`）：标题可见长度 ≤36（封面 ≤82），要点 1–4 条且单条 ≤48，带单位数值命中 `paper.txt`，`figure_ref` 与 `evidence.locator` 图号一致，讲稿 ≥8 字且与页面文字 Jaccard < 0.62。
- **语言适配**：`constraints.language` 显式优先；否则按模板页脚/版式名主语言，再退回论文主体语言；正文证据始终照录原文。
- **批量一致性**：母版页脚继承、标题位置一致率 ≥99%、整册同一套字号/颜色/字体（Calibri + Microsoft YaHei）。
- **双审计**：`audit_deck.py`（OOXML 结构）+ `authoring_gate.quality_checks`（内容质量），均并入 `result.json.verification`。
- **规则资产**：`assets/template_rules.json`（版式/字号/图表/渲染/作者策略）与 `assets/outline_schema.json`（作者稿与阈值），可单点修改后复跑。

## 6. 最小示例（示例，非正式案例结果）

示例输入：论文 PDF + 含 `Title Slide`/`Title and Content` 的模板 + 示例图目录；以下为**示意输出，非正式案例结果**。

```bash
bash /skills/weekly-skill/run.sh
# [run_pipeline] phase=prepare case=local-q10-template-adapt figures=6 sections=15 language=zh-CN
# Agent 写 work/authored_deck.json（10 页主笔稿）
python /skills/weekly-skill/scripts/authoring_gate.py validate --work /app/work
# [authoring_gate] AUTHORING_VALIDATED hard_errors=0 warnings=0
Q10_PHASE=finish bash /skills/weekly-skill/run.sh
# [run_pipeline] status=success slides=10 render=powerpoint COM (Windows) audit_pass=True quality_pass=True
```

示例结果 `outputs/result.json` 字段结构：

```json
{
  "case_id": "local-q10-template-adapt",
  "status": "success",
  "editable_deck": "deck.pptx",
  "slide_plan": [{"slide": 1, "title": "…", "claim": "…", "role": "封面", "points": 0, "evidence": "Title, p.1"}],
  "evidence_map": [{"slide": 4, "claim": "…", "locator": "Fig. 2, p.3, Section 3.1", "figure": "Fig. 2", "quote": "…"}],
  "speaker_notes": {"1": "…", "4": "…"},
  "rendered_previews": ["preview.pdf", "preview_slide01.png"],
  "render_log": {"backend": "powerpoint COM (Windows)", "native_render": true, "pages": 10, "output_files": ["preview.pdf"]},
  "template_used": {"template_file": "template.pptx", "layouts": ["Title Slide", "Title and Content"], "footer_text": "Lihua University · Annual Research Symposium 2026 · Track B"},
  "template_audit": {"aspects": {"footer": true, "layouts": true, "theme_fonts": true, "theme_colors": true, "slide_size": true}, "summary": {"min_body_pt": 18, "pictures": 2}},
  "verification": {"checks": [], "all_pass": true, "content_quality": {"all_pass": true, "checks": []}, "method": "audit_deck.py + authoring_gate.py"}
}
```

## 7. 异常处理

| 故障 | 识别方式 | 处置与记录 |
|-|-|-|
| 缺图 / 位图不可读 | `figures_dir` 缺失、图片无法读宽高或媒体 <1KB | 不补造图片，保留文字页；`uncertainty.figures_dir_missing`，`status=partial` |
| 模板版式不足 / 占位符缺失 | 版式清单无封面/内容占位符、模板解析失败 | 按 `fallback_order` 降级（Title Only / Section Header / 文本框），偏差写入 `template_audit` 与 `changes` |
| 文本溢出 / 页数超限 | 形状越出页面边界、幻灯片数 > `slide_limit` | 作者稿门先拦截超长，构建期按容器估算裁剪（不缩字号），必要时拆页 |
| 字体缺失 | `render_log.fonts.found` 少于 requested | 回退主题字体 Calibri/Microsoft YaHei，记录在 `render_log`，不改主题 |
| 导出失败 / 渲染器不可用 | LibreOffice 与 PowerPoint COM 均失败或输出页数为 0 | 保留 `deck.pptx`，启用 `stdlib_preview.py` 同源轻量 PDF/PNG；`native_render=false`、`tool_missing=true`、`status=partial`，不冒充原生渲染 |
| 论文抽取失败 | pdftotext/PyMuPDF/pypdf 全部失败且无 `paper.txt` | `status=partial`，交付模板骨架并提示补充文本 |
| 作者稿不合格 | `authoring_gate.py validate` exit 5 | `authored_validation.json` 列出硬错误；修正 `authored_deck.json` 后再 `validate` + `finish` |

## 8. 自检、复跑与确定性

- 自检入口：`audit_deck.py` 对产物 pptx 实测页数、占位符标题比例、平均占位符数、正文字号、字体合规、越界、标题位置一致、正文净字号档、备注长度与相似度、图片真实性与等比；`authoring_gate.quality_checks` 实测证据定位/原文引用/图号对应/讲稿分离/长度。
- 也可单独运行：`python scripts/audit_deck.py --deck output/deck.pptx --template input/template.pptx --out work/audit.json` 与 `python scripts/authoring_gate.py validate --work /app/work`。
- 复跑：同一 `authored_deck.json` 重复 `--phase finish`，`outline.json` 与 `deck.pptx` 内容一致（无随机、无时间相关排序；只有 `render_log.timestamp` 随时间变化）。
- 核对清单：`verification.all_pass=true`、`verification.content_quality.all_pass=true`、`status=success`、`preview.pdf` 页数=幻灯片数、`_contract_report.json.missing=[]`。

## 9. 维护与版本

- 维护入口：阈值与策略在 `assets/template_rules.json`，作者稿结构与硬门阈值在 `assets/outline_schema.json` 与 `authoring_gate.py`；版式/字号常量在 `build_deck.py`、`audit_deck.py`。
- 修改后必须重跑 `authoring_gate.py validate` 与 `--phase finish`，核对 `verification`；把"改了什么、为什么、回滚点"写进 `result.json.changes`。
- 版本记录：
  - v1.0：模板解析、论文抽取、大纲、占位符建 deck、PowerPoint COM 渲染、独立审计、契约适配。
  - v2.0：图表页标题改为短标签、新增 `assets/` 规则与大纲 schema、产物目录打包 Skill 材料、预览绝对路径修复。
  - v3.0：题注分隔符兼容 `:`/`.`/`|`，未编号章节与缺节兜底；标题与要点按容器估算换行（只裁文本不缩字号）；LibreOffice 独立配置目录重试。
  - v4.0（2026-12-21，平台首轮 72/100 后第一次修改）：版心按页面宽高比例计算（4:3/16:9）与竖排版式扣分；`language=en` 英文语言包；素材图号/顺序兜底；无图论文审计 n/a；契约语义词根模糊映射；`run.sh` 一键入口。
  - v5.0（2026-12-26，平台 72/71.33 后激进改造）：改为「证据 brief → Agent 主笔 → 硬校验 → 套版渲染 → 目检修订」三阶段作者稿门；新增 `authoring_gate.py`、内容质量审计并入 `verification`、同源轻量 PDF/PNG 渲染兜底；隔离 v4 机械语言切换与模糊槽误映射。
