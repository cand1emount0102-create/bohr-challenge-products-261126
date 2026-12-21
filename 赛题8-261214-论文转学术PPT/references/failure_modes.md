# 异常场景处置与诊断命令

| 场景 | 现象/检测 | 处置 |
|-|-|-|
| PDF 加密 | `pdftotext` 报错/输出空 | 尝试 PyMuPDF/pypdf；仍失败 → `status=partial`，uncertainty 写 `encrypted_pdf`，不编造正文 |
| 扫描件/无文字层 | `paper_pages.json` 每页字符极少（<100/页） | 记 `ocr_needed`；若装了 OCR 工具可先 OCR 再运行 `analyze_paper.py`，否则 partial 交付 |
| 论文是双栏/多栏 | 标题/章节识别乱序、章节文本串行 | 检查 `paper_analysis.json.sections`；在 `narrative.json`/`deck_spec.json` 手工修正要点与 evidence，写 uncertainty |
| 图片为矢量/未嵌入 | `pdfimages -list` 该页无 `image` 行 | `extract_figures.py` 记"未找到可用插图"；页面保留文字引用，不伪造图片 |
| 题注与位图数不一致 | `figures_map.warnings` 有"不一致" | 采用 `pdfimages-order` 结果并在 uncertainty 标注"编号按顺序配对，已人工核对题注"；不确定则只留文字引用 |
| 图表编号与文件名错位 | 图页图文不符 | 以 PDF 页序/题注为准；不按 `figN_*.png` 猜；核对 `figures_map.json` 的 `page` 与 `caption` |
| 模板无所需版式 | `build_report.warnings` 提示回退 | 回退 `Title and Content`/`Title Slide`，不改母版；如无标题占位符版式，仍优先用带 `title` 占位符的版式 |
| 模板缺 notesMaster | 模板包无 `ppt/notesMasters` | `build_deck.py` 复制内置 `assets/notes_master.json`（内含 notesMaster XML 字符串） 并建独立 `theme2.xml`（否则 PowerPoint 会报修复） |
| 标题过长 | `check_deck.font_title` / 预览标题挤占正文 | 标题自动 30→28→26pt（允许 2 行）；仍长则精简标题（保 `Fig. N` 与关键词） |
| 正文溢出 | `build_report.warnings` 有"可能溢出" | 删字/拆页/减条数；字号最低 `min_body_pt`（默认 16pt），不静默缩到更小 |
| 页数超限 | `check_deck.slide_count` 失败 | 先删 `data_summary`（数值并入结论页）→ 删 `schematic` → 合并相邻结果页；记录在 draft warnings |
| 字体缺失/替换 | 渲染预览字形回退 | 拉丁用模板主题 minor、中文 Microsoft YaHei；`render_log.fonts` 记录；不声称嵌入字体 |
| LibreOffice 缺失 | `render_preview` 提示"未找到 soffice" | 自动尝试 PowerPoint COM；再不行用内置兜底 PDF 并置 `render_log.status=partial` |
| PowerPoint COM 失败 | `render_log.warnings` 有 COM 错误 | 检查路径是否含非 ASCII（脚本会复制到临时 ASCII 目录）；重试一次；仍失败走兜底 |
| 渲染页数≠幻灯片 | `check_deck.preview_pages` 失败 | 检查是否模板残留旧页（build 已移除），重渲染；不得改 render_log 页数 |
| 契约字段缺失/未知 | `_contract_report.json.missing/defaulted_by_type` 非空 | 未识别字段按类型占位并 `status=partial`；能映射的字段在 values 里补真实值后重跑 finalize |
| 关键数值缺失 | `check_deck.key_numbers` 失败列缺值 | 在 `paper_analysis.json` 找该值原句与所在页，补成对应页要点或加 `data_summary`；不凭记忆补数 |
| 引用不存在 | `check_deck.refs_valid` 报 fabricated | 删除/更正编号；以 `paper_analysis.figures/tables` 为准 |
| 图表引用覆盖偏低 | `check_deck.refs_coverage` < 0.8（非 critical） | 页数允许时把被裁掉的图表补回某页要点；页数受限时在 uncertainty 说明 |
| 备注复述页面 | `check_deck.notes_separation` 列页号 | 改写为"讲法"（过渡/强调/追问），参考 `narrative_arc.md` 与 `narrative_writing.md` |
| 页面仍为英文/夹生（zh 任务） | `check_deck.language_style` critical fail | 改写 `work/narrative.json` 对应页为中文（保留术语/单位/数值），重跑 `run_pipeline.py` |
| 改写后丢了数值 | `narrative_report.json.missing_key_numbers` / `dropped_numbers` | 按 `keep_numbers` 补回对应页；再跑 `apply_narrative.py`/`run_pipeline.py` |
| 示意图页缺限定词 | `check_deck.schematic_qualified` | 在该页标题/要点加"示意图（非实验数据/不按比例）" |
| 无模板文件 | `01_inputs.template=""` | 用默认 16:9（`build_deck` 需要模板；可从内置最小模板或参考 `assets` 说明创建，记录在 uncertainty） |

诊断顺序：`work/01_inputs.json → 02_template.json → paper_analysis.json → figures_map.json → deck_spec.json →
build_report.json → render_log.json → verification.json → result.json`。
