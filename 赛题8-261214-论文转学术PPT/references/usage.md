# Q8 使用说明（论文转学术 PPT）

## 适用
把给定论文（PDF / TeX / txt / docx）按给定学术模板组织成可听、可查、可编辑的汇报幻灯片：
输入含论文、模板 `.pptx`、受众/时长/页数上限/语言/字号下限等约束；输出可编辑 deck、逐页备注、
页级证据（含逐字引文）、证据闸门、渲染预览与动态对齐 `output_contract` 的 `result.json`。

## 依赖
- Python 3.9+，脚本只用标准库（不依赖 python-pptx / lxml / 第三方 pip 包）。
- 可选工具（逐级降级并如实记录）：
  - 文本：`--paper-text` 传入的纯文本 → `pdftotext -layout` → PyMuPDF → pypdf → 输入目录 txt 兜底；
  - 插图：PyMuPDF → `pdfimages` → `figures_dir` 模糊匹配；
  - 渲染：LibreOffice → PowerPoint COM → `--pre-rendered-pdf`（平台 office-renderer 产物）→ `no_renderer`。
- 字体：拉丁用模板主题 minor 字体，中文用 Microsoft YaHei（Office 未装时由查看器回退）。

## 输入与输出
| 输入 | 说明 |
|-|-|
| `/input/case.json` | `case_id`、`inputs`（paper/template/figures_dir/paper_text）、`constraints`、`output_contract` |
| `task.md` | 人读任务说明（受众、时长、页数、语言） |
| 论文文件 | PDF 优先；也支持 TeX/文本/docx；扫描件可 OCR 后用 `--paper-text` 传入 |
| 模板 pptx | 母版页脚、版式、主题字体/色、页面尺寸；样例页会被移除 |

| 输出（`/app/output`） | 说明 |
|-|-|
| `result.json` | 契约字段 + `case_id/status/sources/uncertainty/changes` + 证据包（`deliverable/gates/template_fit/gain_evidence/render/degrade_chain/changelog`） |
| `deck.pptx` | 可编辑演示稿（占位符标题/正文、图片等比、notesSlide 备注） |
| `preview.pdf`、`preview_slideNN.png` | 真实渲染预览（后端记在 `render_log`）；无渲染器时不存在，`render.status=no_renderer` |
| `slide_plan.json`、`evidence_map.json`、`speaker_notes.md` | 页级计划 / 证据映射 / 讲稿 |
| `usage_notes.md`、`reproduce.py`、`scripts/`、`assets/` | 使用说明、复跑入口、可复用脚本与配置 |
| `_contract_report.json` | 契约对齐报告（filled/defaulted/missing） |

## 流程（证据包 + 代理作者制）
0. `init_result.py`：按 `case.json` 的 `output_contract` 先写 `result.json` 骨架（`status=in_progress`）。
1. `inspect_inputs.py`：读契约/约束/模板/论文文本（`00_contract.json`、`01_inputs.json`、`02_template.json`、`paper_pages.json`）。
2. `analyze_paper.py`：标题/作者、章节树与角色、图/表题注、逐句语料、数值事实、表格事实、研究问题/局限/结论。
3. `extract_figures.py`：三档抽图（PyMuPDF → pdfimages → figures_dir），按 PDF 页序与题注对齐编号。
4. `draft_spec.py`：按主线九要素起草 `deck_spec.json`，每页附 `quotes[]`（原文句/表行/题注，逐字可验证）。
4b. `apply_narrative.py`：首次 `--init` 生成 `work/narrative.json`；Agent 只填 `title/claim/bullets/notes`，
   之后重跑合并回 spec、写前校验，并为改写后仍可在原文逐字命中的数字补上下文引文。
5. `evidence_gate.py`：引文回证 / 数值回证 / 覆盖率，四态显式 → `work/evidence_gate.json`。
6. `build_deck.py`：在模板包上生成可编辑 pptx（保留母版/版式/主题/尺寸；notesSlide；图片等比）。
7. `render_preview.py`：LibreOffice → PowerPoint COM → 外部 PDF → 无则 `no_renderer`（不伪造预览）。
8. `check_deck.py`：24 项自检（模板继承/字号/越界/备注/通用主线/关键数值/引用/定位/引文/语言提示）。
9. `gain_evidence.py`：机器统计增益数字（内部代理基线，标注 `baseline_type=internal_proxy`）。
10. `finalize_result.py`：动态对齐契约 + 内嵌逐页证据包 + 打包运行说明与复跑资源。

一键入口：`python scripts/run_pipeline.py --case /input/case.json --work /app/work --outdir /app/output`
（已存在的 `deck_spec.json`/`narrative.json` 不会被覆盖；要重新起草加 `--redraft`）。
常用可选参数：`--paper-text <txt>`、`--pre-rendered-pdf <pdf>`、`--paper/--template`、`--allow-fallback-pdf`（仅本地调试）。

## 最小示例（示意，非正式案例结果）
```bash
export SKILL_DIR=/skills/weekly-skill
python "$SKILL_DIR/scripts/init_result.py" --case /input/case.json --out /app/output/result.json
python "$SKILL_DIR/scripts/run_pipeline.py" --case /input/case.json --work /app/work --outdir /app/output
# → 改写 /app/work/narrative.json 的 title/claim/bullets/notes（保留数字/单位/图号；空字段沿用草稿）
python "$SKILL_DIR/scripts/run_pipeline.py" --case /input/case.json --work /app/work --outdir /app/output
```
也可分步：`inspect_inputs → analyze_paper → extract_figures → draft_spec → apply_narrative --init`
`→ (改写 narrative.json) → apply_narrative → evidence_gate → build_deck → render_preview → check_deck`
`→ gain_evidence → finalize_result`。

## 复跑（确定性）
```bash
python scripts/run_pipeline.py --case /input/case.json --work work --outdir output
```
脚本无随机数、无时间依赖评分逻辑；同一输入重复运行得到同一 `deck.pptx`（zip 时间戳除外）；
`reproduce.py` 提供同义入口。`seed` 不适用（无采样）。

## 限制与边界
- 不生成论文精读结论、不重绘论文插图；页面数值/图表编号来自论文原文。
- 草稿由规则生成，语言/措辞由 Agent 通过 `narrative.json` 改写；不得改变数字、单位、图表编号、定位与 quotes。
- 模板只继承不覆盖；版面观感（配色、动画）不在范围。
- 无渲染器时不输出占位 PDF；平台评审可在有渲染器环境复跑或自行打开 `deck.pptx`。

## 维护与版本
- 版本：`q8-paper-to-deck-v7`。
- 阈值与文案：`assets/deck_config.json`、`assets/slide_patterns.json`。
- 关键决策：模板只继承不覆盖；数值必须原文抽取；备注独立于页面文字；证据必须逐字引文可回证。
