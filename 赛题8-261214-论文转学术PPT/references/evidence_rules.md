# 证据、图表编号与数值规则

## 1. 图表编号：以 PDF 题注为准，不按素材文件名猜

- 论文里 `Figure N:` / `Fig. N.` / `图 N` 的编号由 LaTeX/排版顺序决定，可能与 `figures/figN_xxx.png` 文件名错位
  （例如 `fig2_structure.png` 在实际 PDF 里可能是 `Figure 1`）。
- `extract_figures.py` 用 `pdfimages -list` 读取每页位图，按"同页题注顺序 ↔ 同页位图顺序"对齐，写入 `figures_map.json`：
  `{"ref":"Fig. 1","page":3,"file":"work/figures/fig01_data.png","method":"pdfimages"}`。
- 若同页题注数与位图数不一致、或位图缺失（矢量图/扫描件）：按 `method` 字段判断可信度，不可靠时只用文字引用，不张冠李戴。
- 页面与 `evidence_map` 里的 `Fig. N` / `Table N` 必须 ≤ 论文真实图表数（`paper_analysis.json` 的 figures/tables 计数）。

## 2. 定位语法（evidence / slide_plan）

推荐三段式：`<图表或章节>, <Section 名称/编号>, p.<页码>`

| 例子 | 含义 |
|-|-|
| `Fig. 1, Table 1, Section 3.1, p.2` | 结构证据页：图 1 + 表 1 + 章节 3.1 + 第 2 页 |
| `Fig. 4, Table 2, Section 3.3, p.3` | 性能页 |
| `Abstract, p.1` | 封面/背景（摘要） |
| `Section 4 Limitations, p.4` | 局限页 |
| `Section 5 Conclusion, p.4` | 结论页 |

- 页码以 `pdftotext` 分页 / PDF 实际页为准；`analyze_paper.py` 已把章节起始页、图题注页抽到 `paper_analysis.json`。
- 每条定位必须至少含 `Fig./Table/Section/Abstract/p.` 之一；不要写"见论文"这种无定位表述。

## 3. 数值与单位

- 关键数值 = 摘要/结果/局限/结论里带单位或小数的断言；`paper_analysis.json.high_priority_numbers` 给出
  `value / unit / context / page`，其中带小数点或 `%` 的进入 `check_deck.py` 的必上屏清单。
- 页面文字应保留原文数字写法（不四舍五入、不换单位、不对不同样品做心算换算）；例如：
  `18.6 μmol g-1 h-1`、`78.5%`、`1.96 Å`、`932.6 eV`、`0.62 eV vs 1.12 eV`、`92%`。
- 避免在页面写论文里没有的数字（包括小节号如 `3.1` 尽量放 evidence 而非 bulles；年份/页数除外）。
- 单位里的上标/负号在纯文本里写成 `g-1 h-1`、`cm-2`、`m-2` 等可读形式，全 deck 统一。
- 如果某数值只出现在表格里（`Table N`），可在性能页/结构页文字要点里直接引用表格值并标 `(Table N)`。

## 4. 示意图（schematic）处理

- 题注含 schematic/illustration/not to scale/示意图 的图，`type=schematic`。
- 若引用：标题或要点必须出现"示意图（非实验数据/不按比例）"之一；不得把示意图当实验曲线进结果页。
- 若某编号（如 Fig. 1）实际是数据图但正文任何位置出现"模型/示意"字样用于限定理论模型（如 DFT 简化模型），
  属于正常表述；不要让示意图和实验图混在同一结论句里。

## 5. 证据映射与 slide_plan 对齐

- `evidence_map` 每页一条（或按多证据展开多条）：`{slide, claim, locator, refs, source_type}`；
  `slide_plan` 每页一条：`{slide, title, claim, role, evidence, layout}`。
- `refs` 由脚本从 `evidence` 与 `figures` 自动汇总；手工改 evidence 后会自动更新。
- 页面 `claim` 必须能被该页 `evidence` 指向的图表/章节支撑——不能用摘要里的话去支撑只画了方法示意的页面。


## 逐字引文（quotes）规则（v7+）

- 每页至少 1 条可验证引文；引文是**论文原文的子串**，不是转述。只允许空白/断行连字符/标点旁空白的归一化。
- 引文类型：原文句（`quote`）、图注（`figure`）、表行/表题注（`table`）、标题/摘要（`section`）。
- 页面数值 → 逐字引文：`numeric_gate` 要求每个小数/百分数/带单位数在本页 quotes 里逐字出现；
  未覆盖会在 `result.json.gates.numeric_gate.unbacked` 列页与数字。
- 不编造引文、不补造原文没有的数字、不用换算后的数顶替原文数。
