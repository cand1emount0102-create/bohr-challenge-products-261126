# story.json 契约（q9-editorial-story/v4）

`work/story.json` 是**作者唯一需要写的文件**。它只描述论证与内容字段；字体、坐标、配色、notes 写入、图表数据绑定由 `build_editorial.py` 完成。最小运行模板由 `--phase prepare` 生成在 `work/story_template.json`；`editorial_brief.md` 是自动任务单。

## 顶层

```json
{
  "schema": "q9-editorial-story/v4",
  "meta": {"language":"zh-CN","audience":"…","duration_minutes":20,"title":"…","authors":"…","affiliation":"…"},
  "story": {"central_claim":"…","evidence_ids":["Fig. 1","Table 1"],"roadmap":["…","…"]},
  "slides": [ /* 10–13 页为目标，≤14；硬保护上限16 */ ]
}
```

每页（cover 亦同）必有：`archetype`（下面11种之一）、`title`、`claim`、`evidence`、`notes`。
- `claim`：一句完整句的页面结论（不能只是复制标题/占位）。
- `evidence`：源文定位，如 `Fig. 4, Table 2, Section 3.3, p.6`；Fig/Table 供 evidence_map 解析。不要伪造。
- `notes`：逐页讲稿（约120–220中文字符；硬下限45产生警告、审计要求真实 notes≥80字符且非复述）。讲清为何重要、哪条证据、边界、如何过渡。
- `role` 可选；通常由 archetype 推导。`derived_numbers` 可记录推算值及来源。

## 11 种 archetype 字段

1. **cover** — 深墨绿开场，不必强放 outline。
   `title_lines:[str]`（1–3行，深色底大字；通常两行：对象+发现）、`eyebrow`（小栏目）、`authors`、`affiliation`、`venue`、`hero`（右侧淡大字，如产物名/材料名）；可选 `locus_label`。
2. **problem_cards** — 问题景观/三重瓶颈，底部一句核心问题。
   `cards:[{tag,title,detail}]` 2–4（设计3）；`lens`（底部深色条上的问题句）。每卡：小标签、结论式标题、1–2行机理；可选 `lead`（卡上引导句）、`lens_label`。
3. **process_route** — 合成/研究设计路线，原生可编辑箭头/卡片。
   `steps:[{tag,title,detail}]` 3–5；`principle`（底部浅琥珀条一句话）。末步可强调为深绿；可选 `principle_label`。
4. **experiment_design** — 对照矩阵→证据链→条件。
   `samples:[{tag,name,tags,role,highlight?}]` 2–5（设计4；highlight 为 true 的目标样深绿）；`methods:[{title,methods,detail}]` 2–4（卡：看什么/用什么/回答什么）；`conditions`（如 `50 mg 催化剂 · 100 mL …`）；可选 `footnote`。
5. **evidence_bento** — 左侧4个数字证据卡（2×2），右侧原始数据图带图注/Fig. 标签。
   `figure_path`（相对 `work`，如 `figures/fig01_data.png` 或绝对）、`figure_ref`（如 `Fig. 1`）、`figure_caption`（可见解释，非逐字英文堆叠）、`metrics:[{value,label,detail,tone?}]` 4（value≤18字；label短；detail一句边界）；`footnote`（底部条一行）；可选 `figure_title`、`eyebrow`。
   `tone` 可 `deep|mint|amber|light`；建议 hero deep，其他 light/mint/amber，避免4张同色。
6. **signal_dashboard** — 左侧4行信号仪表+底部 so-what，右侧原图。
   `figure_path`, `figure_ref`, `figure_caption`, `metrics:[{value,label,detail,tone?}]` 4；`takeaway`（深色条一句话）；可选 `attribution_label` 类似“作者归因 / SO WHAT”。
   值可为 `3.18 → 2.84 eV`、`↓ 71%`、`2.6×` 等图表里直接可得的表述；不要过度解读为因果。
7. **performance_bar** — 真正的原生 PowerPoint 簇状柱图（不是原图截图），左/右 hero 数字面板，底脚注。
   `series:[{name,color}]` 两序列（如 CH₄ teal、CO amber）；`groups:[{label,values:[CH4值,CO值],selectivity}]` 2–4；`unit`（如 `µmol g⁻¹ h⁻¹`）；`hero:[{value,label,unit?},{value,label},{value,label}]`（首项主读数可带单位，其余两个次级 KPI）；`footnote`；`figure_ref`；可选 `hero_title`、`chart_title`、`footnote_label`、`eyebrow`。若页面用推算倍数（如4.2×），在 `derived_numbers:["4.2×"]` 登记，源值均由 groups 给出。
   柱高、数据标签、图例、坐标全从 `groups` 原生绑定；selectivity 放在组标签下方辅助读，不另画假数据。目标组留原值18.6；强调色可给目标组。
8. **mechanism_board** — 左上2指标卡 + 左下中间体证据链 + 右侧原生定量条形 + 底结论。
   `metrics:[{value,label,detail}]` 2；`chain:[{label,detail}]` 3（如 *COOH/*CO/*CHO + 波数）；`bars:[{label,value,unit,tone?}]` 3（原生比例条；label含样本/过程，value是能垒或脱附能等直接原文数；不要拿不可比值混单位。若混合能垒与脱附代价，明确条义且各数有来源）；`takeaway`；`footnote`；`figure_ref`；可选 `chain_title`、`bars_title`、`takeaway_label`、`eyebrow`。三根 bar 共用同一数值轴以便直读，各自单位仍写清。
   条形仅表示数值大小，不宣称原始谱图；在 chart_policy 与图注明确“自由能垒等数值的可编辑重绘/编辑性示意”。
9. **stability_cycle** — 左hero+3 checks，中折线数据点图，右深绿同位素卡，底条件条。
   `hero:[{value,label,detail?}]`（一个主指标）；`cycles:[{label,value}]`（如循环1–5、100/98/96/94/92；原生折线，y轴说明是相对产率非绝对值）；`checks:[str]` 3；`isotope:{title,source,products:[str],conclusion}`；`footnote`；`figure_ref`；可选 `chart_title`、`cycle_note`、`checks_title`、`isotope.products_label`、`eyebrow`。
   同位素产物每项一条（如 `¹³CH₄ · m/z 17`）；hero 与同位素是证据结论，不要与循环图数值强行混为同一坐标。
10. **boundary_cards** — 2×2 限制/验证门槛。
    `cards:[{tag,title,evidence,detail}]` 设计恰好4；`lens`（底一句话适用范围）。`evidence` 常是一个短事实（条件/数值），不是引用号；`detail`用一句说清不能外推什么。
11. **closing** — 深墨绿总结 + 琥珀行动条。
    `title_lines`（两行结论）、`eyebrow`、`pillars:[{label,title,detail}]` 3（结构/性能/机理各一，可对应研究问题三要素）；`next`（下一步一句）；可选 `next_label`、`footer_right`。

## 校验与编辑规则（validate_story/materialize）

- `archetype` 必须在11种内；cover须 title_lines(1–3)、authors、affiliation；problem/boundary/closing数组下限；process 3–5步；experiment samples2–5、methods2–4；evidence/signal/mechanism需 metrics；stability需hero+cycles；performance需series/groups/hero（groups2–4）。
- `bullets/takeaways`若存在必须是字符串数组；title >42字符仅警告但请遵守行动标题≤30（中文）。
- `figure_path` 仅在 evidence_bento / signal_dashboard / mechanism_board 可由证据使用；原图必须存在且来自 figures_map。图注可见中可保留原论文证据，而非假图。
- 数值保留原文有效数字/单位。脚本将可见文案提取个数字，与原文/seed/来源比对；无法溯源会写 `missing_untraced_numbers` 并门禁失败。`derived_numbers` 写清算法与基值，或者直接删去非必要推算。
- 质量审计是**硬门禁**：notes太短/与可见文案过度重合/关键数字缺失/故事与渲染不一致都应修 story，不修检查器。

## 写作清单（给模型的简短提示）

1. 先读 `authoring_brief.json`/`paper_analysis.json`/`figures_map.json`，列出中心论点、每页要证明的分句、源证据。
2. 为每个分句选最合适的视觉关系，不机械按论文图1..6顺序；如果某个结果适合原生柱图，保留原值但换更清晰编码。
3. 先写 title/claim/视觉字段，再写 notes；notes 讲解释，不用重复页面数字。
4. 保存为 UTF-8 JSON（不要Markdown代码围栏），跑 `run_pipeline.py --phase finish`。
5. 看 `editorial_validation.json/errors`，一次修一类；成功后再看 `verification.json` 与渲染 PNG。
