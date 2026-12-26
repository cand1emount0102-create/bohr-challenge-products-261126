# v5 作者主笔与质量门（authoring_quality）

> 这份说明解决一个具体问题：论文抽取器可以给出事实，但“把哪些事实放上这一页、先说什么、听众为什么要在意”
> 是写作决策。v5 把这些决策交给执行 Agent，让规则脚本只做证据抽取、契约校验和版式组装。
> **v5 的主路径不是运行一次就得到成稿，而是 `prepare → 主笔 → validate → finish → 目检 → 有记录的修订`。**

## 1. 何时使用哪条路径

| 输入 | 路径 | 说明 |
|---|---|---|
| 论文，无 `starting_deck` | v5 主笔路径 | 默认；不写 `authored_deck.json` 会停在 `AUTHORING_REQUIRED` |
| 已有 `starting_deck` | `import_deck.py` → `edit_deck.py` | 就地编辑并保留原内容结构；不走主笔门 |
| 显式 `--legacy-auto` | 旧规则自动摘句 | 仅兼容旧实验；不是 v5 默认成稿方式 |

`AUTHORING_REQUIRED` 和 `AUTHORING_VALIDATION_FAILED` 是质量门的正常返回，不应绕过或用空稿冒充交付。
`run_pipeline.py --phase finish` 只有在作者稿通过校验后才会组装 v1、执行 v2 编辑、构建与渲染。

## 2. 先读什么

`prepare` 后打开：

- `work/authoring_brief.md`：人类可读的作者任务书（目标语言、受众、时长/页数、叙事设计、每页证据、schema）。
- `work/authoring_brief.json`：机器可读证据，主要看 `evidence.sentence_bank`（带页面的原文句）、`figures`、
  `tables`、`high_priority_numbers`、`research_questions`、`limitations`、`conclusions`、`allowed_roles`。
- `work/figures_map.json` 与 `work/figures/`：确认真实图表路径；有图页只引用实际抽出的 `Fig. N`，不要补造图号。
- `work/paper_pages.json` 或 `paper.txt`：校验原文、单位与化学式；数字以论文正文为准，不自行换算或补造。

先读摘要/关键结果与逐字证据，形成一条主线：**背景缺口 → 研究问题/设计 → 怎么检验 → 结果（由结构到性能再到机理）→
可信度与边界 → 结论/下一步**。再选能支撑这条主线的 6 张左右关键图表和 9–12 页叙事；不要平均分配论文中每一个子图。

## 3. `work/authored_deck.json` 契约

顶层：

```json
{"schema": "q9-authored-deck/v1", "slides": [ /* 第一页必须是唯一 title，共 min_slides..slide_limit 页 */ ]}
```

一般页（字段按角色使用；封面 `role="title"`，`bullets=[]`、`source_quotes=[]` 可有 `subtitle`）：

```json
{
  "role": "results_performance",
  "title": "性能突破：Cu₁/OV–TiO₂ 的 CH₄ 产率达到 18.6 µmol g⁻¹ h⁻¹",
  "claim": "氧空位与 Cu 单原子协同把主要产物转向 CH₄，而非只提高总转化率。",
  "bullets": ["每条是一句自包含的发现，而不是论文目录小标题。"],
  "notes": "2–4 句口语讲稿：为什么重要、如何从图读出、过渡到哪里、可能被追问什么。",
  "evidence": "Section 2.3 Photocatalytic tests, p.2; Fig. 4",
  "source_quotes": ["从 sentence_bank 或原文逐字复制的完整句子（不是半句或转述）。"],
  "figures": [{"ref": "Fig. 4", "caption": "中文短图注：图号/对象/关键比较/条件。"}]
}
```

- **角色**取 brief 的 `allowed_roles`：`title/background/question/methods/schematic/results_structure/results_optical/
  results_performance/results_mechanism/results_stability/results_other/data_summary/limitations/conclusion`。
  必要角色：title、background、methods、limitations、conclusion；title 唯一且第一；至少有一个结果/数据/示意角色。
- **title/claim**：标题是结论，claim 是一句“所以呢”；不要用“结果展示”“结果与讨论”这类空标题。
- **bullets**：非封面每页 1–4 条，推荐每条 ≤46 个汉字（约 92 混合字符；硬上限 110）。优先一个证据块一条：
  对照关系/关键数值/机制结论/边界条件各有独立位置，避免把仪器清单堆满。允许重要页有 4 条，但也要考虑真实渲染密度。
- **notes**：中文 ≥60 字符、英文 ≥120 字符，推荐中文 90–240 字；用口头连接词把本页与下一页接起来。
  不能只是抄屏幕（与可见文字高度重合会被判硬错误或 warning）；解释证据强弱、对照含义、限制与追问。
- **evidence**：可见的依据定位（章节/页码/`Fig. N`/`Table N`）；不要填不存在的图表编号。
- **source_quotes**：非封面必填，每页 1–3 条完整原句；每句 ≥26 字符且能在原文/清洗句库逐字找到（空白、连字符差异会归一化）。
  这是溯源，不是直接粘贴到屏幕；中文汇报也可以引用英文原句，再自己用中文解释。
- **figures**：只引用实际抽取的图。每图有 `ref` 与 `caption`；数据图标注原图号、对象、关键条件，
  示意图需明确“示意/schematic/not to scale”，必要时注明非实验数据。是否要给某页配图先看 brief 的图与题注。

## 4. 怎么写而不是怎么“凑过检查”

1. **先立主张再选证据**：为每页写一句 claim；只保留直接支撑它的数值/对照/机制，其他放讲稿备答或不放。
2. **数字有上下文**：不只写“18.6”，写清对象与单位（如 `Cu₁/OV–TiO₂ 的 CH₄ 产率 18.6 µmol g⁻¹ h⁻¹`）；
   比较要带基准（`TiO₂ 的 4.2 倍` 或 `由 4.4 升至 18.6`），百分比说明分母（本工作是 CH₄/(CH₄+CO) 选择性）。
3. **把证据说成因果链而非清单**：如“EXAFS 无 Cu–Cu 峰 → 原子级分散；氧空位增强 CO₂ 吸附并延长载流子寿命；
   原位 DRIFTS 捕获 *CO/*CHO → DFT 比较加氢能垒与脱附能 → 动力学上更倾向 CH₄”。
4. **控制信息密度**：一般页面 3 条，每条只承担一个功能；单位/比例与比较对象完整，不写半句或省略号；
   如果标题+3 条在 16:9 中文模板会挤到正文下方，先把 title 缩到一行、要点按“证据块”重写。
5. **局限不是套话**：从论文实际条件提炼可验证的边界（光源/反应器/时间/量子产率/分离成本/模型近似/检测限），
   至少有一条与你的结论直接相关的边界说明，不编造论文没做的实验。
6. **讲稿用于口头**：第一句给听众路标，第二句解释图或证据，最后一句过渡；不写“本页要点如下”。
7. **交付前自问**：若听众只记得每页标题，是否已经得到“问题—发现—为什么可信—所以呢”的完整论证？
   若删掉某条要点，下一句是否无法成立？若不能，可能是不必要的细节。

## 5. 校验、报错和修正

```bash
python scripts/content_studio.py validate --work /app/work
python scripts/content_studio.py assemble --work /app/work
```

`validate` 写 `work/authored_validation.json`，含 `ok/errors/warnings/stats`。逐条修正硬错误再组装：
- **schema/role**：顶层 schema 名、slides 数、title 唯一且第一、必要角色、非封面 1–4 条、封面不得有 bullets。
- **长度/残缺句**：标题/要点/claim/caption 无 `……`、`...`、无残缺连词/介词开头；bullet ≤110 字符、title ≤112。
  推荐 bullet ≤46 汉字、中文 title ≤42 字符内，但更长也可先 build 后用真实渲染判断。
- **数字**：可见文案（title/claim/bullets/caption）中的每个数字必须出现在论文抽取数字池（含百分比语境规则）；
  小数、单位、数值不要因“语言学改写”而丢失；不确定就回原 PDF 核对，不要为过门删证据。
- **notes**：不足最低字符/过度复述可见文案/混杂语言会给错误或 warning；改成解释、比较、过渡与回答问题。
- **source_quotes**：逐字复制完整句（允许空白/连字符标准化），不能自己概括半句；不存在就给真实原文句。
- **图表**：图号必须在 `figures_map` 中存在；caption 必须 ≥8 字符，示意图必须有示意限定词。
- **warnings 不等于可忽略**：长的 bullet/title/caption 需实际渲染确认折行、孤字、是否挤压图；校验通过也不等于美观。

## 6. finish 后：用真实渲染而不是猜测做最后收敛

`--phase finish` 产物：`work/authored_deck.accepted.json`、`versions/v1/deck_spec.json`（作者稿组装）、
`versions/v2/deck_spec.json`（编辑后）、`edit_log.json`、`version_history.json`、
`outdir/deck.pptx`、`outdir/preview_slideNN.png`、`work/verification.json`、`outdir/result.json`。

1. 打开**全部**预览图（PPT 渲染后端优先 PowerPoint COM；LibreOffice 是后备；无字体/无 Office 时如实降级）。
2. 检查：标题是否压边/最后一个词孤行；同一数值和单位、化学式/上下标是否被拆开；图注是否只留一两字在下一行；
   短句是否变成“孤行”；多栏页的正文是否越过配图列/页脚；notes 是否在 PPT 备注窗格可见。
3. 只在确有可读性收益时改：在 `work/edit_plan.json` 写小粒度 `rewrite`（改 title/claim/bullets/notes 等，保留数字引用）
   或 `set_caption`（只改指定图注），每条都写具体 `reason`。修改必须是从 v1 重放的版本化编辑，不能绕过。
4. 重跑 `--phase finish`，重新看受影响页的 PNG，直到 26 项验证全部通过（至少 `critical_failed=[]`）并且目检无遮挡/孤字。
5. 记录 `edit_summary.json.invariants`：不应丢失小数/百分数和图表引用。若必须删去一个关键数字，先确认该数字在别页已有
   同等语境，或改到讲稿/图注中，不能静默丢失。

## 7. 常见失败与对应处理

| 症状 | 根因 | 修正 |
|---|---|---|
| `AUTHORING_REQUIRED` | 没写作者稿 / 用 `prepare` 只停在证据阶段 | 读 brief 写 `work/authored_deck.json`，`validate` 再 `finish` |
| `AUTHORING_VALIDATION_FAILED` | 作者稿字段、数字、引文、notes 等 hard error | 看 `authored_validation.json.errors` 逐条改作者稿；不要改评测器 |
| 初稿像半句话/标题无主线/notes 像摘抄 | 走了旧自动摘句或没有以 claim 组织 | v5 主笔；每页 conclusion-first，notes 解释与过渡 |
| 正文压图/折行难看 | 文本太长、单位在窄列被拆、图注太长 | `rewrite` 去停用词/合并证据块；`set_caption` 收短图注；不要缩到无法阅读 |
| `edit_invariants` 失败 | 编辑丢小数/百分数/`Fig./Table` 引用 | 保留原数字与引用；修订文案而非删除证据；重放从 v1 的 edit_plan |
| 无 PowerPoint 预览颜色/字体与目标不同 | 渲染后端/字体退化 | 记录真实 `render_log` 与降级原因，检查最坏情况版式；优先有 PowerPoint 的本机渲染 |
| 只有本地验证分 100，平台分仍低 | 本地评测算术/证据面有限，跨平台案例与受众不同 | 以真实渲染、底层证据门与平台独立反馈为准，不硬编码当前化学论文或本轮数字 |

## 8. 交付自查

- [ ] `authoring_brief.md/json`、`authored_deck.json`、`authored_validation.json`、`authored_deck.accepted.json` 存在且可追溯。
- [ ] `ok=true` 且 errors 为空；warnings 已结合真实 PNG 处理或解释。
- [ ] 11 页（或约束页数）每页讲稿可口头朗读；结论页能独立成立。
- [ ] 所有数据图/关键数字原图可对应；没有凭空造图号/数值；局限与总结一致。
- [ ] `check_deck` 全绿/关键失败为空；`result.json` 契约完整；版本 v1→v2 的证据文件齐全且 `--rollback v1` 可用。
- [ ] 提交包不含 `__pycache__`、旧 work 或临时预览之外的历史大文件；发布说明如实写明本地与平台验证来源。
