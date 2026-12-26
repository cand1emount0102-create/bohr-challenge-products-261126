# 失败模式与诊断（failure_modes）

每个异常都要有处置：不沉默、不伪造、如实写进 `uncertainty` / `degrade_chain`。
先看 `result.json` → `gates` / `render` / `degrade_chain` / `uncertainty`，再按下面定位。

| 情况 | 现象/判定 | 处置 |
|-|-|-|
| 缺 poppler / 无 `pdftotext` | `01_inputs.paper_extract.backend` 不是 `pdftotext-layout` | 自动走 PyMuPDF → pypdf；仍不行用 `--paper-text input/paper.txt`；backend 如实记录 |
| 扫描件/无文字层 | `paper_pages.pages` 为空，warnings 含 `ocr_needed` | 不编造正文；先 OCR 再 `--paper-text`；否则交付 partial 并写 uncertainty |
| 缺图 / 矢量化插图 | `figures_map.figures[].file` 为空，warnings 列出 | 页面只保留 `Fig. N` 文字引用，不伪造图片；`degrade_chain` 记 figures 降级 |
| 抽图方法降级 | `figures_map.method` 非 `pdfimages`/`pymupdf`（如 `figures_dir_fuzzy`） | 人工核对 `figures_map` 的配对；确实错配则修正 `figures_map` 或 spec 的 `figures[].path` |
| 图表编号与文件名不一致 | 论文题注与素材名不同 | 一律以 PDF 题注页序为准；不按素材文件名猜 |
| 模板缺版式/占位符不足 | `template_fit.per_slide[].match=false` 或 `build_report.warnings` | 回退 `Title and Content`；不要新建母版；在 uncertainty 说明 |
| 模板缺失 | `01_inputs.template` 为空，template_inherit fail | 如实标 partial；用显式 `--template` 重跑 |
| 页数超限 | draft warnings 含裁剪 | 裁备查页 → 示意图页 → 合并相邻结果页；保主线；不要缩字号硬塞 |
| 长标题/正文溢出 | `check_deck` 的 `no_overflow`/`font_*` fail | 删字或拆页；正文不得低于 `min_body_pt` |
| 备注复述页面 | `notes_separation` 列复述页 | 改写 `narrative.json.notes` 为"过渡+强调+可能追问"（见 `narrative_writing.md`） |
| 页面仍为英文（zh 任务） | `language_style` 非 critical 提示（`ratio_zh<0.35`） | 改写 `narrative.json` 对应页为中文（保留术语/单位/数值）后重跑 |
| 关键数值缺失 | `key_numbers` critical fail，`detail` 列缺值 | 从 `paper_analysis.json` 原句回溯补回对应页；不凭印象补数 |
| 页面出现可疑数字 | `no_suspicious_numbers` 非 critical | 检查是否换算/取整/编造；论文里没有的数删掉 |
| 引文未逐字命中 | `evidence_gate.quote_gate.fail_items` 或 `fails>0` | 以 `paper_pages.json` 原文替换；无法逐字核对就删该句；不把改写当引文 |
| 数值未回证 | `gates.numeric_gate.unbacked={"7":["4.2"]}` | 原文本有该数 → `apply_narrative` 已自动补上下文引文；手动改 spec 则需自己给该页加 `quotes`；原文没有 → 删数 |
| 引文/数值闸门 skipped | `gates.*.status=skipped_not_provided` | 说明 spec 没带 `quotes`：重跑 `draft_spec`（`--redraft`，会保留旧 spec 备份）再合并改写 |
| 闸门 unreadable | 论文文本为空 | 先解决文本提取（见前两行）；闸门没跑不能算通过 |
| 无渲染器 | `render.status=no_renderer`、无 `preview.pdf` | 诚实登记，不伪造预览；有外部渲染器用 `--pre-rendered-pdf`；其余产物照常交付 |
| 渲染失败 | `render_log.attempts` 有 `ok=false` 项 | 保留 deck；`degrade_chain` 已登记；在装有 Office/LibreOffice 的环境复跑 |
| 契约字段缺失/未知 | `_contract_report.json.missing/defaulted_by_type` 非空 | 按类型占位并把 `status=partial`；在 uncertainty 列明；不要改字段名 |
| 契约字段类型不同 | 例如 `speaker_notes` 为 array、`rendered_previews` 为 string | `finalize_result` 按声明类型自动转形（不手写死形状） |
| 跨案例串稿 | 已有 `deck_spec.json` 的 case_id 与当前不一致 | `run_pipeline` 自动备份并重新起草；确认 `work/` 用的是本案例输入 |
| 双栏/多栏论文乱序 | `paper_analysis.sections` 行序错乱 | 在 `narrative.json` 修正标题/要点；数值与定位仍以原文为准；uncertainty 记明 |

## 诊断命令速查
```bash
python -c "import json;d=json.load(open('work/evidence_gate.json'));print(d['summary'])"
python -c "import json;d=json.load(open('work/verification.json'));print(d['summary']);[print(c['id'],c['detail']) for c in d['checks'] if not c['pass']]"
python -c "import json;d=json.load(open('output/result.json'));print(d['status'],d['render']['status'],d['gates'])"
```
