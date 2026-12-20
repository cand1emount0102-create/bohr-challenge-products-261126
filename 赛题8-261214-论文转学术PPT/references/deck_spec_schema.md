# deck_spec.json 字段与改写规则

`deck_spec.json` 是"论文 → 幻灯片"的唯一内容输入，位于 `work/deck_spec.json`。`draft_spec.py` 生成草稿，
**Agent 审阅改写后** 由 `build_deck.py` 读取。结构示意见 `assets/evidence_schema.json`，最小示例见 `assets/example_spec.json`。

## 顶层

```json
{
  "meta": {"case_id": "...", "language": "zh-CN", "audience": "...", "duration_minutes": 20,
            "slide_limit": 14, "title": "...", "paper": "...", "template": "..."},
  "slides": [ { /* slide */ } ]
}
```

## 单页字段

| 字段 | 必填 | 说明 |
|-|-|-|
| `slide` | 是 | 1 起始页序；`build_deck.py` 按数组顺序输出 |
| `role` | 建议 | `title/background/question/methods/schematic/results_structure/results_optical/results_performance/results_mechanism/results_stability/results_other/data_table/data_summary/limitations/conclusion`；写入 slide_plan 与备注模板 |
| `layout` | 否 | 模板版式名，默认封面 `Title Slide`、内容页 `Title and Content` |
| `title` | 是 | 一句话主张；图页建议 `Fig. N｜<结论短语>`；≤约 45 中文字，标题字号自动 30→26pt |
| `subtitle` | 仅封面 | 作者 · 单位 · 时长 |
| `bullets` | 内容页 | ≤4 条（备查页 ≤5）；每条 ≤ 约 45 中文字或 90 混合字符；**保留全部数字/单位/图表编号** |
| `figures` | 图页 | `[{"ref":"Fig. 1","path":"work/figures/fig01_data.png","caption":"...","type":"data"}]`；`path` 必须真实存在；**每页 1–2 张**（2 张时自动上下或并排等比排版，无正文页并排） |
| `table` | 表格页 | `{"ref":"Table 1","caption":"...","columns":["Sample","Band gap (eV)"],"rows":[["TiO2","3.18"]]}`；`build_deck` 渲染为原生可编辑 PPT 表格（列宽/字号自适应，放不下从尾部截断并告警）；`data_table` 页通常无 bullets |
| `notes` | 是 | 讲稿：过渡 + 强调点 + 可能追问的补充证据；≥8 字；不得复述页面文字（Jaccard < 0.55） |
| `claim` | 是 | 本页一句话结论，写入 `slide_plan[].claim` |
| `evidence` | 是 | 论文定位，如 `Fig. 1, Table 1, Section 3.1, p.2` 或 `Abstract, p.1` |

## 改写规则（Agent 审阅草稿时逐条执行）

1. **语言**：按 `meta.language` / `constraints.language` 改写为听众语言（默认中文），保留英文术语、化合物名、单位。
2. **数值保真**：数字、小数位、单位、正负号、上标写法按论文；不换算、不四舍五入、不合并两个不同条件下的数值。
   删句子前先看 `verification.json` 的 `key_numbers` 是否仍覆盖全部关键小数/百分数。
3. **一页一主张**：标题写成可讲述的结论（如"Cu 单原子 + 氧空位把 CH₄ 选择性推到 78.5%"），而非"结果 1"。
4. **证据定位**：`evidence` 用 `图表, Section, p.N` 三段式；`p.N` 以 PDF 实际页码为准（`analyze_paper.py` 已抽好）。
5. **备注分离**：notes 用"这一页先……再……如果被追问……"的讲法，不要抄 bullets；避免与页面重复堆数字。
6. **示意图**：`type=schematic` 的图，标题或要点必须出现"示意图（非实验数据/不按比例）"。
7. **页数**：超过 `meta.slide_limit` 时按"备查页 → 示意图页 → 合并相邻结果页"顺序裁剪，保留九要素主线页。
8. **不新增页**：除非自检显示缺主线要素；新增页也要给 `claim/evidence/notes` 并确保关键数值与引用完整。
9. **表格页**：`data_table` 的 `table.columns/rows` 必须逐字取自论文表格（不改数字/单位）；不要为了放满而编造数据。
10. **二轮清理**：改完可跑 `polish_spec.py`（run_pipeline 会自动执行）——只做去省略号/去重/限定语/行列裁剪，不改事实。

## 最小示例（单个内容页，示意）

```json
{
  "slide": 4,
  "role": "results_performance",
  "layout": "Title and Content",
  "title": "Fig. 4｜CH₄ 产率 18.6 μmol g-1 h-1，选择性 78.5%",
  "bullets": [
    "Cu1/OV-TiO2：CH₄ 产率 18.6 μmol g-1 h-1，CO 5.1 μmol g-1 h-1，CH₄ 选择性 78.5%",
    "对照：TiO2 仅 4.4 μmol g-1 h-1；Cu1/TiO2 为 9.8 μmol g-1 h-1（Table 2）",
    "较 TiO2 提升 4.2 倍；物理混合 Cu 纳米颗粒仅 7.2 μmol g-1 h-1"
  ],
  "figures": [{"ref": "Fig. 4", "path": "work/figures/fig04_data.png", "type": "data"}],
  "notes": "这是核心结果页：先报主产率和选择性，再给对照样品作为参照。提醒听众选择性的比较口径，并指出物理混合对照排除了颗粒混杂的可能。",
  "claim": "Cu1/OV-TiO2 的 CH4 产率 18.6、选择性 78.5%，较 TiO2 提升 4.2 倍",
  "evidence": "Fig. 4, Table 2, Section 3.3, p.3"
}
```
