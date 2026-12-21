# narrative.json 改写指南（Step 4b，唯一必须的模型步骤）

> 适用：`work/narrative.json`（由 `draft_spec.py` + `apply_narrative.py --init` 生成）。
> 目标：把自动草稿里"论文原句/截断英文"改写成**听众能跟着听懂的中文汇报**，
> 同时保持数值、单位、图表编号与证据定位一字不改。

## 1. 工作表结构

```json
{"how_to": "...", "language": "zh-CN", "slides": [
  {"slide": 5, "role": "results_structure", "evidence": "Fig. 1, Section 3.1, p.2",
   "figures": ["Fig. 1"], "keep_numbers": ["1.96", "3.9", "2.55", "932.6", "0.85", "18", "34"],
   "draft": {"title": "...", "claim": "...", "bullets": ["..."], "notes": "..."},
   "title": "", "claim": "", "bullets": [], "notes": ""}
]}
```

- **只写 4 个字段**：`title`、`claim`、`bullets`、`notes`；没写的字段沿用 `draft`（空字符串 / 空数组即沿用）。
- 只读提示：`role`（页角色）、`evidence`（证据定位，不要改）、`figures`（本页已挂的图）、
  `keep_numbers`（本页草稿里的小数/百分数，改写后仍须在本页或全篇出现）。
- 页数/页序不改（要加页/删页请直接改 `deck_spec.json`）；`figures` 不改。
- 改完直接重跑 `run_pipeline.py` 同一条命令：`apply_narrative.py` 合并回 `deck_spec.json` → `narrative_report.json` 校验 → 重建 → 渲染 → `check_deck` → `result.json`。

## 2. 逐字段写法

| 字段 | 写法 | 约束（`check_deck` / `build_deck` 会把关） |
|-|-|-|
| `claim` | 一句话讲清"这一页要让听众记住什么"（不是"结果 1"） | ≤ 约 35 字；与论文事实一致 |
| `title` | 页标题；图页建议 `Fig. N｜<结论短语>`；不写"结果/分析/讨论"空词 | 建议 ≤ 约 24 字，可 2 行 |
| `bullets` | 每条一个事实/对比/机制链，3–4 条；数字与单位原样 | ≤ 4 条（备查页 ≤ 5）；每条 ≤ 约 45 中文字（90 混合字符）；`keep_numbers` 不丢 |
| `notes` | 讲法：过渡一句 + 强调点一句 + 可能追问的补充证据一句 | 60–120 字；≥ 8 字；与页面文字 Jaccard < 0.55（不复述） |

**数值与引用**：① 不改任何数字/小数位/单位/上下标写法；② 不新增论文里没有的数；
③ `Fig. N` / `Table N` 只引 `paper_analysis.json` 里真实存在的编号；④ `evidence` 点名的图表要真的在本页出现；
⑤ 示意图页保留"示意图（非实验数据/不按比例）"。

## 3. 好 / 差对照（以本地复刻案例为例，仅示意）

### 3.1 结果页（结构表征）

差（自动草稿直搬，截断英文，无主张）：
```
title: Fig. 1｜结构与 Cu 配位环境
bullets: ["O 1s component at 531.4 eV increases from 18% to 34%...", "a single Cu–O shell at 1.96 A with a coordination number of 3.9..."]
notes: 这一页让听众相信活性位点的存在形式。
```
好（结论先行，证据分点，单位统一）：
```
claim: Cu 以孤立 Cu⁺ 单原子锚定在富氧空位的 TiO₂ 上
title: Fig. 1｜EXAFS 与 XPS 证实原子级分散的 Cu⁺
bullets:
  - Cu 负载 0.85 wt%；HAADF-STEM 只见孤立亮点、无纳米颗粒
  - EXAFS：Cu–O 键长 1.96 Å、配位数 3.9；2.55 Å 处无 Cu–Cu 散射，证实原子级分散
  - XPS：Cu 2p3/2 位于 932.6 eV 归属 Cu⁺；O 1s 缺陷峰 531.4 eV 占比 18%→34%
  - 氧空位浓度 1.6→4.9×10¹⁴ spins g-1；XRD 保持锐钛矿相（Table 1）
notes: 这一页回答"铜是否真的单分散、价态是什么"。先看 EXAFS：只有 Cu–O 壳层、没有金属键信号；
       再看 XPS 峰位定价态。被追问灵敏度时承认 EXAFS 不能排除极少量团簇，局限页会再提。
```

### 3.2 性能页

```
claim: Cu1/OV-TiO₂ 的 CH₄ 产率 18.6 μmol g-1 h-1、选择性 78.5%，较 TiO₂ 提升 4.2 倍
bullets:
  - Cu1/OV-TiO₂：CH₄ 18.6、CO 5.1 μmol g-1 h-1，CH₄ 选择性 78.5%
  - 对照 TiO₂ 仅 4.4（CO 3.1，58.7%）；Cu1/TiO₂ 为 9.8（CO 4.6，68.1%）
  - 物理混合 Cu 纳米颗粒仅 7.2 μmol g-1 h-1；无光/无催化剂时未检出 CH₄
notes: 这是核心结果页。先报主产率与选择性，再给两个对照：无氧空位样说明缺陷的作用，
       物理混合样排除纳米颗粒主导。提醒选择性是 C1 产物内部口径，再过渡到机理页。
```

### 3.3 示意图页

```
title: Fig. 2｜合成路线与构型设计（示意图，非实验数据）
bullets:
  - 路线：TiO₂ 经 H₂ 还原造氧空位，再 365 nm 光沉积 Cu 单原子
  - 构型：孤立 Cu⁺ 锚定在氧空位相邻位点（模型示意，不按比例）
notes: 先说明这是设计示意图、不是测量结果；用一句话串起路线，再过渡到下一页谱学证据。
```

## 4. 备注（notes）写法：三句法

1. **怎么开场**："先看…" / "这一页要回答…"（点出听众该关注什么）。
2. **强调什么**：这一页最该被记住的对比/因果（不要重复念数字）。
3. **可能追问**：口径、误差、对照、模型假设；或"如果时间紧，只讲第 X 条"。

反例：`这一页讲了性能和选择性，产率 18.6，选择性 78.5，提升了 4.2 倍，对照是 TiO₂。`（复述页面 → Jaccard 过高，判 fail）
正例见上。

## 5. 常见错误与修法（`narrative_report.json` 会提示）

| 提示 | 含义 | 修法 |
|-|-|-|
| `key_numbers 缺 …` | 某关键小数/百分数全篇不见了 | 在该数值原页补回，数字照抄 `draft`/`paper_analysis` |
| `DROP slide N: …` | 改写后本页丢了草稿里的这些数 | 补回本页要点；若挪到其他页了可忽略 |
| `language: ratio_zh 不足` | 页面仍以英文为主 | 把英文要点改写为中文，保留术语/单位/缩写 |
| `NOTES slide N 重复度过高` | 讲稿在复述页面文字 | 改写为"怎么讲"（开场/强调/追问） |
| `SCHEMATIC slide N` | 示意图页没有限定词 | 标题或要点加"示意图（非实验数据/不按比例）" |
| `EVIDENCE slide N: Fig. X 未出现` | evidence 点名的图表没在本页上屏 | 在要点中补引该编号，或改 evidence 为实际定位 |
| `bullets=n 超上限` | 条数超限被截尾 | 合并同类项到 4 条内（备查页 5 条） |

## 6. 改写前后自检（30 秒）

- [ ] 每页 `claim` 是主张不是栏目名；`title` 能独立读懂
- [ ] `keep_numbers` 都在 `bullets`/`title` 里；没有新造数字
- [ ] 每条 bullet 一条一层意思，不带"…"截断残句
- [ ] notes 与页面几乎不重字，能直接照着讲
- [ ] 示意图页有"示意/非实验/不按比例"限定
- [ ] 重跑 `run_pipeline.py` 后 `check_deck` 23/23、`result.json.status=success`
