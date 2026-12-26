# 证据规则（evidence_rules）

## 1. 定位（页页可回溯）
- 每页 `evidence` 至少一个定位：`Fig. N` / `Table N` / `Section X.Y` / `Abstract` / `p.N`。
- `finalize_result.py` 生成 `evidence_map[]`（每页 `{slide, role, claim, locator, refs}`）。
- 定位必须能在 `paper_analysis.json` 的章节/题注/页码里找到；不写"文中提到"这类不可定位表述。

## 2. 图表编号以 PDF 题注为准
- 编号来源：`paper_analysis.json.figures[]`（`ref, page, caption, kind`）与 `tables[]`。
- `extract_figures.py` 用 `pdfimages` 按页抽图并按题注页序对齐；不可用时才用 `figures_dir` 文件名模糊匹配，
  并在 `figures_map.json.method` 记明。**不得按素材文件名猜 Fig 编号**（例：`fig02_schematic.png` 可能是 `Figure 1`）。
- 只引用论文真实存在的 `Fig. N` / `Table N`；引用一个不存在的编号会触发 `check_deck` 的引用检查。

## 3. 数值与单位
- 页面数字、单位、有效数字照抄论文原文；不换算（不把 eV 改 kJ/mol、不把 mol% 改 wt%）、不四舍五入、不补造。
- 关键数值来自 `paper_analysis.json.high_priority_numbers`（摘要/结果/结论/表格里的小数或百分数）；
  全部必须出现在 deck 文本里（`check_deck.py` 全量核对）。
- 页面无论文里没有的数字（年份/页码/页数/图上自带刻度等元数据除外）；未解释的数值会触发"可疑数值"检查。
- 编辑（`edit_deck.py`）前后核对 `edit_summary.invariants`：`decimal_or_percent_lost` 必须为空。

## 4. 图片与示意图
- 每个带图页在 spec `figures[]` 写 `{ref, path, caption, type}`；`path` 指向 `work/figures/` 真实位图。
- 真实嵌入：`build_deck.py` 把图片写入 pptx 媒体（≥1KB，实际像素嵌入，不是占位框）；
  `check_deck.py` 的 `chart_binding` 要求真实嵌图 ≥ `min_real_charts`（默认 3）且每张图有 `Fig./Table` 引用绑定。
- `type=schematic`（题注含 Schematic/not to scale/示意图）：该页标题或要点必须写"示意图（非实验数据/不按比例）"，
  不得当作实验测量展示。
- 图表本身是图/表：**不重绘**，引用原图或保留 `Fig./Table` 文字引用；`Table N` 数据以页面文字/表格形式给出，不编造格值。

## 5. 定位核验清单
- [ ] `evidence` 含真实 `Fig./Table` 或章节/页码
- [ ] deck 文本里每个 `Fig./Table` 都在论文题注表里
- [ ] `evidence_map` 覆盖全部页
- [ ] 图片文件存在、≥1KB、对应 `ref` 正确
- [ ] 示意图有"示意"标注
- [ ] 编辑后数值与引用无丢失（`edit_summary.invariants`）
