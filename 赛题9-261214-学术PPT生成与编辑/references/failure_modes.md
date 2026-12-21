# 异常场景、处置与诊断命令（failure_modes）

| 情况 | 识别 | 处置 | 记录位置 |
|-|-|-|-|
| PDF 加密/无法抽文本 | `inspect_inputs.py` warnings / `pdf_backend` 为空 | 试 `pdftotext` 备用参数与 PyMuPDF/pypdf；仍失败用 `paper.txt`/tex；都无 → `status=partial` | `01_inputs.json.warnings`、`result.uncertainty` |
| 扫描件（无文字层） | `paper_pages.json` 文本近乎为空 | 记 `ocr_needed`，不编造正文；用已有内容交付 partial | `uncertainty` |
| 缺图/矢量图无法抽位图 | `extract_figures.py` `matched < figures` | 页面保留 `Fig. N` 文字引用并注明"原图未随 PDF 提供可抽取位图"，不伪造图片 | `figures_map.json.method`、`uncertainty` |
| 图表编号与文件名不一致 | 题注页码 ≠ 文件名序号 | 以 PDF 题注页序为准（`pdfimages` 对齐）；不按素材文件名猜 | `figures_map.json` |
| 模板缺失/无法解析 | `inspect_inputs` warnings"未找到可用模板" / `01_inputs.template_info.synthetic=true` | `mini_template.py` 合成默认 16:9 模板（Title Slide / Title and Content）兜底，不中止；`status=partial`，`template_used.synthetic=true` | `01_inputs.json`、`template_used`、`uncertainty` |
| 模板缺版式/占位符不足 | `build_report.warnings` 含 fallback | 回退 `Title and Content` / `Title Slide`，不新建母版 | `build_report.json` |
| 论文缺失/抽取失败导致 spec 不可用 | `draft_spec` rc≠0 或 spec 无 slides | `run_pipeline.fallback_spec` 生成 8 页诚实占位骨架（不编造内容，注明需人工补全）；仍执行 build/render/check/finalize | `run_log.steps`、`uncertainty` |
| 某一步失败（脚本异常/超时） | `run_log.failed_steps` 非空 | 不中止流水线，后续步骤按依赖跳过并记录 rc=-2；finalize 总是执行并写 `critical_failed` | `run_log.json`、`verification.critical_failed` |
| 语言与案例不符（中英混排） | `result` 文本含非约束语言字符 | `draft_spec` 按 `meta.language` 用 `*_en` 文案；检查 `result` 文本语言一致 | `deck_spec.meta.language` |
| 长标题/正文溢出 | `check_deck` `no_overflow` / `min_font` | 标题 30→28→26pt 两行；正文 20→16pt 自适应；仍溢出则删字或拆页 | `build_report.warnings` |
| 页数超限 | `len(slides) > slide_limit` | 编辑裁剪备查页 → 示意图页 → 合并相邻结果页；保封面/背景/方法/结果/局限/结论 | `edit_log.json`、`version_history.json` |
| 字体缺失/替换 | `render_log.fonts_used` / `uncertainty` | 拉丁用模板主题字体；东亚字体优先模板 `ea`，缺失时按平台探测（Windows: Microsoft YaHei；Linux/macOS: `fc-list` 选候选）；不声称已嵌入 | `render_log.json` |
| 导出失败/渲染失败 | `render_preview.py` 非 0 / `render_log.status=partial` | 保留 deck 源文件，记错误与后端；不伪造预览 | `render_log.json`、`uncertainty` |
| 编辑丢失数值/引用 | `edit_summary.invariants.*_lost` 非空 | 从原文/备查页补回后重跑 Step 5；或 `--rollback vN` | `edit_summary.json`、`verification.json` |
| 版本记录/逐页 diff 不足 | `check_deck` `version_history`/`edit_diff` critical 失败 | 在 `edit_plan.json` 增加真实 op（每条带 `reason`）重跑；不要手写假日志 | `verification.json`、`version_history.json` |
| 单页图注/示意未标注 | `check_deck` 示意图检查失败 | 在标题或要点写"示意图（非实验数据/不按比例）" | `verification.json` |
| 契约缺失/字段未知 | `_contract_report.json.missing/defaulted_by_type` 非空 | `contract_adapter.py` 通用字段 + `status=partial`，列缺字段 | `result.json` |
| 关键数值缺失 | `check_deck` `q9.c.numbers` 失败 | 从 `paper_analysis.json` 原句回溯补回对应页，不凭印象补数 | `verification.json` |

## 诊断命令
```bash
# 看契约与输入
python -c "import json;d=json.load(open('work/00_contract.json'));print(list(d))"
python -c "import json;d=json.load(open('work/01_inputs.json'));print(d.get('warnings'),d.get('pdf_backend'))"
# 看自检哪项 critical 未过
python -c "import json;v=json.load(open('work/verification.json'));[print(c['id'],c.get('pass'),c.get('detail','')) for c in v.get('checks',[]) if not c.get('pass')]"
# 看编辑不变量
python -c "import json;print(json.load(open('work/edit_summary.json'))['invariants'])"
# 看构建/渲染降级
python -c "import json;print(json.load(open('work/build_report.json')).get('warnings'))"
python -c "import json;d=json.load(open('work/render_log.json'));print(d.get('backend'),d.get('status'),d.get('pages'))"
# 回退到上一版
python scripts/edit_deck.py --work work --rollback v1 --reason "…"
```
