# 异常场景处置与诊断命令

| 场景 | 现象/检测 | 处置 |
|-|-|-|
| PDF 加密 | `pdftotext` 报错/输出空 | 尝试 PyMuPDF/pypdf；仍失败 → `status=partial`，uncertainty 写 `encrypted_pdf`，不编造正文 |
| 扫描件/无文字层 | `paper_pages.json` 每页字符极少（<100/页） | `inspect_inputs.extract_pages` 自动 `pdftoppm+tesseract` OCR 前 12 页（`backend=tesseract-ocr`）；不可用则记 `pdf_text_empty` 并 partial |
| 论文是双栏/多栏 | 标题/章节识别乱序、章节文本串行 | 检查 `paper_analysis.json.sections`；在 `deck_spec.json` 手工修正要点与 evidence，写 uncertainty |
| 图片为矢量/未嵌入 | `pdfimages -list` 该页无 `image` 行或位图过小 | 自动按 `pdftotext -bbox` 题注行坐标 + `pdftoppm -x/-y/-W/-H` 裁切图区（`method=page_crop_bbox`）；已用 LaTeX 矢量图 PDF 实测 1/1 正确裁出；仍失败才留文字引用 |
| 题注与位图数不一致 | `figures_map.warnings` 有"不一致" | 采用 `pdfimages-order` 结果并在 uncertainty 标注"编号按顺序配对，已人工核对题注"；不确定则只留文字引用 |
| 图表编号与文件名错位 | 图页图文不符 | 以 PDF 页序/题注为准；不按 `figN_*.png` 猜；核对 `figures_map.json` 的 `page` 与 `caption` |
| 模板无所需版式 | `build_report.warnings` 提示回退 | 回退 `Title and Content`/`Title Slide`，不改母版；如无标题占位符版式，仍优先用带 `title` 占位符的版式 |
| 模板缺 notesMaster | 模板包无 `ppt/notesMasters` | `build_deck.py` 复制内置 `assets/notes_master.json`（内含 notesMaster XML 字符串） 并建独立 `theme2.xml`（否则 PowerPoint 会报修复） |
| 标题过长 | `check_deck.font_title` / 预览标题挤占正文 | 标题自动 30→28→26pt（允许 2 行）；仍长则精简标题（保 `Fig. N` 与关键词） |
| 正文溢出 | `build_report.warnings` 有"可能溢出" | 删字/拆页/减条数；字号最低 `min_body_pt`（默认 16pt），不静默缩到更小 |
| 页数超限 | `check_deck.slide_count` 失败 | 先删 `data_summary` → 删 `schematic` → 删 `data_table`（数值并入结论页）→ 合并相邻结果页（合并时保留最多 2 张图）；记录在 draft warnings |
| 字体缺失/替换 | 渲染预览字形回退 | 拉丁用模板主题 minor、中文 Microsoft YaHei；`render_log.fonts` 记录；不声称嵌入字体 |
| LibreOffice 缺失 | `render_preview` 提示"未找到 soffice" | 自动尝试 PowerPoint COM；再不行用内置兜底 PDF 并置 `render_log.status=partial` |
| PowerPoint COM 失败 | `render_log.warnings` 有 COM 错误 | 检查路径是否含非 ASCII（脚本会复制到临时 ASCII 目录）；重试一次；仍失败走兜底 |
| 渲染页数≠幻灯片 | `check_deck.preview_pages` 失败 | 检查是否模板残留旧页（build 已移除），重渲染；不得改 render_log 页数 |
| 契约字段缺失/未知 | `_contract_report.json.missing/defaulted_by_type` 非空 | 未识别字段按类型占位并 `status=partial`；能映射的字段在 values 里补真实值后重跑 finalize |
| 关键数值覆盖不足 | `check_deck.key_numbers` 失败列缺值（阈值 `key_number_coverage_min` 默认 0.85） | 在 `paper_analysis.json` 找该值原句与所在页，补成对应页要点或加 `data_summary`；不凭记忆补数 |
| 引用不存在 | `check_deck.refs_valid` 报 fabricated | 删除/更正编号；以 `paper_analysis.figures/tables` 为准 |
| 备注复述页面 | `check_deck.notes_separation` 列页号 | 改写为"讲法"（过渡/强调/追问），参考 `narrative_arc.md` |
| 无模板文件 | `01_inputs.template=""` | 自动用内置 `assets/default_template.json` 物化空白 16:9 模板（2 张样例页，build 时移除）；warnings 记"非组织方模板"，不冒充原模板 |
| 表格放不下/列太多 | `build_report.slides[].table` 行数小于原表或 `warnings` 截断 | `_fit_table` 先降字号（14→9pt）再裁尾行（截断写 warning）；`deck_config.max_table_rows/cols` 可调；完整数据仍在论文表格与 evidence 定位 |
| 中文字体缺失（Linux） | 预览中文方框/回退 | `build_deck` 用 `fc-list` 选可用 CJK 字体替换 run 字体（主题 part 不改），写 `build_report.font_fallback` 与 `render_log` |

诊断顺序：`work/01_inputs.json → 02_template.json → paper_analysis.json → figures_map.json → deck_spec.json →
build_report.json → render_log.json → verification.json → result.json`。
