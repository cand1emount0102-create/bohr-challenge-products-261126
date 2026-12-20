# Q8 使用说明（论文转学术 PPT）

## 适用
把给定论文（PDF / TeX / txt / docx）按给定学术模板组织成可听、可查、可编辑的汇报幻灯片：
输入含论文、模板 `.pptx`、受众/时长/页数上限/语言/字号下限等约束；输出可编辑 deck、逐页备注、
页级证据映射、渲染预览与动态对齐 `output_contract` 的 `result.json`。

## 依赖
- Python 3.9+，脚本只用标准库（不依赖 python-pptx / lxml / 第三方 pip 包）。
- 可选命令行工具：`pdftotext`（含 `-bbox` 版面坐标）、`pdfimages`（按页抽位图）、`pdftoppm`（PDF→PNG / 图区裁切）、
  `tesseract`（无文本层扫描件 OCR，限前 12 页）、`fc-list`（Linux 中文字体探测）、
  `soffice`/`libreoffice` 或 Windows PowerPoint（真实渲染 PDF）。缺失时自动降级并在 `render_log` 如实记录。
- 字体：拉丁用模板主题 minor 字体（如 Calibri），中文用模板主题 ea；Linux 上主题字体缺失时用 `fc-list` 找可用中文字体并在 `build_report.font_fallback` 记录（主题 part 不改）。
- 模板：输入未给模板时用内置 `assets/default_template.json` 物化空白 16:9 模板兜底，并在 warnings 写明"非组织方模板"。

## 输入与输出
| 输入 | 说明 |
|-|-|
| `/input/case.json` | 含 `case_id`、`inputs`（paper/template/figures_dir）、`constraints`、`output_contract` |
| `task.md` | 人读任务说明（受众、时长、页数、语言） |
| 论文文件 | PDF 优先；也支持 TeX/文本；加密或扫描件按失败模式处置 |
| 模板 pptx | 提供母版页脚、版式、主题字体/色、页面尺寸；样例页会被移除 |

| 输出（`/app/output`） | 说明 |
|-|-|
| `deck.pptx` | 可编辑演示稿（占位符标题/正文、图片等比、notesSlide 备注） |
| `preview.pdf`、`preview_slideNN.png` | 真实渲染预览（后端记在 `render_log`） |
| `result.json` | 契约字段 + `case_id` + `status` + `sources` + `uncertainty` + `changes` |
| `slide_plan.json`、`evidence_map.json`、`speaker_notes.md` | 页级计划 / 证据映射 / 讲稿 |
| `usage_notes.md`、`reproduce.py`、`scripts/`、`assets/` | 使用说明、复跑入口、可复用脚本与配置 |
| `_contract_report.json` | 契约对齐报告（filled/defaulted/missing） |

## 流程（主线 → 页级规划 → 证据映射 → 讲稿 → 模板约束 → 导出渲染）
1. `inspect_inputs.py`：读 `case.json` 契约/约束、模板事实、论文逐页文本（输出 `00_contract.json`、`01_inputs.json`、`02_template.json`）。
2. `analyze_paper.py`：抽标题/作者、章节树与角色、图/表题注与页码、逐句语料、数值事实、研究问题/局限/结论（`paper_analysis.json`）。
3. `extract_figures.py`：`pdfimages` 按页序与题注对齐插图编号（`figures_map.json`）；不可用时才退化为文件名模糊匹配。
4. `draft_spec.py`：按主线九要素起草 `deck_spec.json`（数值、引用、定位、角色化讲稿提示）；
   自动生成**原生表格页** `data_table`（列/行取自论文表格），页数超限时合并相邻结果页并保留最多 2 张图。
   **Agent 必须在不改数字/单位/图表编号/定位的前提下，按受众语言改写要点与讲稿（这是拿分关键步骤，不可跳过）。**
4b. `polish_spec.py`：保守清理（去截断省略号/悬空词/重复要点、示意图限定语、标题压缩、备注相似度兜底、表格行列裁剪），
   不改事实与定位；改写前备份 `deck_spec.pre_polish.json`。
5. `build_deck.py`：在模板包上生成可编辑 pptx（保留母版/版式/主题/尺寸；写标题/正文占位符与 notesSlide；
   图片等比；同页 2 图上下/并排；`table` 字段渲染为**原生可编辑 PPT 表格**并按列宽/字号自适应）。
6. `render_preview.py`：LibreOffice → PowerPoint COM → 内置兜底 PDF；写 `render_log.json`。
7. `check_deck.py`：20+ 项自检（模板继承/字号/越界/备注分离/**通用主线结构**/关键数值覆盖率≥0.85/引用真实性/证据定位/
   原生表格抽检/zh-CN 语言风格提示/预览页数）。
8. `finalize_result.py`：用 `contract_adapter.py` 动态对齐 `result.json`，并打包运行说明与复跑资源。

一键入口：`python scripts/run_pipeline.py --case /input/case.json --work /app/work --outdir /app/output`
（已存在的 `deck_spec.json` 不会被覆盖；要重新起草加 `--redraft`）。

## 最小示例（示意，非正式案例结果）
```bash
export SKILL_DIR=/skills/weekly-skill
python "$SKILL_DIR/scripts/inspect_inputs.py" --case /input/case.json --work /app/work
python "$SKILL_DIR/scripts/analyze_paper.py" --work /app/work
python "$SKILL_DIR/scripts/extract_figures.py" --work /app/work
python "$SKILL_DIR/scripts/draft_spec.py" --work /app/work
# 审阅改写 /app/work/deck_spec.json（要点中文化、讲稿改写）
python "$SKILL_DIR/scripts/build_deck.py" --spec /app/work/deck_spec.json --out /app/output/deck.pptx
python "$SKILL_DIR/scripts/render_preview.py" --deck /app/output/deck.pptx --outdir /app/output
python "$SKILL_DIR/scripts/check_deck.py" --deck /app/output/deck.pptx --work /app/work
python "$SKILL_DIR/scripts/finalize_result.py" --work /app/work --outdir /app/output
```
示意输出（示例，不是得分）：`{"case_id":"demo","status":"success","editable_deck":"deck.pptx","slide_plan":[…],"evidence_map":[…]}`。

## 复跑（确定性）
- 脚本无随机采样（无 seed 依赖）；同一输入重复运行得到同一 deck 内容（zip 时间戳除外）。
- `python reproduce.py --case /input/case.json --work ./work --outdir ./output` 可端到端复跑。
- `check_deck.py` 的 `verification.json` 记录 deck 的 sha256，便于核对复跑一致性。

## 边界与限制
- 不生成论文精读结论、不重绘论文插图、不做学术写作润色；只负责"论文 → 可讲页级 deck + 证据映射"。
- 页面数字与引用来自论文原文抽取与自检；不杜撰数值/图号，找不到图时保留文字引用并写 `uncertainty`。
- 草稿是规则生成，语言改写依赖 Agent；改写不得改动数字、单位、图表编号与定位。
- 视觉美观、动画、母版重设计不在范围内（不改模板主题与母版）。
- 内置兜底 PDF 仅保证可打开与页数一致（不含中文与图片），此时 `render_log.status=partial`。

## 异常处理
- 缺图 / 图表为矢量：先 `pdfimages`；无位图或尺寸过小时按 `pdftotext -bbox` 定位题注行并 `pdftoppm` 裁切图区；仍失败才保留文字引用，不伪造图片。
- 扫描件 / 无文本层：`pdftoppm + tesseract` OCR 兜底（限 12 页，误差写入 uncertainty）；OCR 也不可用则 partial。
- PDF 加密 / 无法抽取文本：尝试备用库/OCR，仍失败则 `partial`，只交付可读部分并写 `uncertainty`。
- 模板缺失：内置空白 16:9 模板兜底（记录"非组织方模板"）；模板缺版式 / 占位符不足：回退 `Title and Content`，写入 `build_report.warnings`，不新建母版。
- 长标题 / 正文溢出 / 页数超限：标题 30→26pt、正文 20→16pt 自适应；仍溢出提示删字或拆页；页数超限按优先级裁剪。
- 字体缺失 / 字体替换：拉丁用模板主题字体、中文 Microsoft YaHei，渲染回退记录在 `render_log`。
- 导出失败 / 渲染失败：保留 pptx，`render_log.status=partial`，不伪造预览。

## 维护与版本
- 版本：`q8-paper-to-deck-v4`。配置集中在 `assets/deck_config.json`（字号候选/页数/阈值/版位）与
  `assets/slide_patterns.json`（角色文案/标题词表/角色布局）。
- 修改顺序：先调配置 → 再改脚本 → 跑 `check_deck.py` → 用本地测评器对照"实际效果/使用增益"两数。
- 每次变更记录在 `report/阶段报告-Q8.md` 的决策表（改了什么/为什么/哪条评语触发/前后对比）。
- 已知测试边界：本地复刻案例为合成的论文+模板（非平台正式案例），模板与金标准换新后需重核阈值。
- v4 新增可调参数：`key_number_coverage_min`(0.85)、`refs_coverage_min`(0.6)、`zh_min_ratio`(0.35)、
  `max_table_rows`(8)、`max_table_cols`(5)。
