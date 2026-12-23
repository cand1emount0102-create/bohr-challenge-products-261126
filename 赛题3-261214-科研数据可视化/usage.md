# 科研数据可视化 Skill · 使用与方法说明

> 版本：v7（2026-12-23）｜入口：`scripts/run_case.py`｜自测：`scripts/selftest.py`
> 本文件是提交包根目录的完整使用说明；`SKILL.md` 是给 Agent 的运行指令，`references/` 是细则，`templates/` 是可复用模板。

## 1. 用途与边界

**用途**：输入一张科研数据表（宽表/长表）+ 任务说明（+ 数据字典/材料）+ 输出契约，自动完成
「数据口径确认 → 图型选择（7 种）→ 统计与前提检验 → 确定性渲染 SVG/PNG/PDF →
独立图注/视觉编码/文档 → 9 类独立复核 → 按 `output_contract` 落位 `result.json`」。

**适用**：分组比较、分布、相关/多变量、时间趋势、构成占比；CSV/TSV/TXT/`.data`（无表头自动识别）、
XLS/XLSX、SQLite、记录型 JSON；中英文列名与常见编码（utf-8-sig/utf-8/gb18030/latin-1）。

**不适用**：统计方法学创新、实验设计、论文写作、图像后期美化；没有数值字段且非构成描述的任务会诚实
`status=failed`（不产假图）。缺失不插补、异常值只按 IQR 标记不删除、单位不编造。

## 2. 目录与依赖

| 路径 | 说明 |
|-|-|
| `SKILL.md` | Agent 运行说明书（可触发描述、硬规则、步骤、异常处置、自查清单） |
| `scripts/run_case.py` | 一键入口（discover → prepare → plan → compute_stats → render → caption/encoding → verify → contract） |
| `scripts/` 其余 12 个 | `discover_inputs` / `prepare_data` / `plan_chart` / `compute_stats` / `render_figures` / `make_caption` / `verify_figure` / `align_contract` / `contract_adapter` / `theme` / `vizlib` / `selftest` |
| `references/`（7 篇） | 图型决策表、数据口径、编码与可及性、图注规范、导出规格、输入与契约、示例走查 |
| `templates/`（3 个） | `plot_plan.template.json`（自定义计划）、`caption.template.md`、`style.palette.json`（主题/配色/字号） |
| `usage.md` | 本文件 |

**依赖**（评测容器 `scientific-python` 预装；缺失时脚本给出诚实降级说明而不是静默失败）：

| 依赖 | 版本 | 必需 | 用途 |
|-|-|-|-|
| Python | ≥3.10 | 是 | 运行脚本（标准库 `csv/json/sqlite3/zipfile` 等） |
| numpy | ≥1.24 | 是 | 数值计算 |
| matplotlib | ≥3.6 | 是 | SVG/PNG/PDF 渲染（`svg.fonttype=none`、`pdf.fonttype=42`） |
| scipy | ≥1.10 | 推荐 | Shapiro-Wilk / Levene / Mann-Whitney / Kruskal / 相关 p 值；缺失时统计降级并写 `uncertainty` |
| Pillow | ≥9 | 推荐 | PNG/PDF 导出属性与 dpi 核验；缺失时跳过相应核验并注明 |
| pandas + openpyxl / xlrd | 任意较新版 | 可选 | 仅读取 XLSX（openpyxl）与旧版 XLS（xlrd）；CSV/SQLite 不需要 |

文件上限（Harbor 约定）：≤50 个 UTF-8 文本文件，单文件 ≤500KB，总量 ≤2MB，无符号链接、无二进制。

## 3. 快速开始

```bash
# Agent 在评测容器内的推荐调用（一条命令出全部产物）
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
python "$SKILL_DIR/scripts/run_case.py" --input /input --work /app/work --out /app/output
```

本地复跑（把 `/input` 换成本地输入目录，输入目录含 `case.json` / `task.md` / 数据表与可选字典）：

```bash
python scripts/run_case.py --input /path/to/input --work work --out output
# 可选：--plan my_plan.json（覆盖自动图型/字段/标题）  --keep-duplicates（重复行只标记不去重）
```

运行后查看 `output/result.json`（契约字段 + `status` + `uncertainty` + `sources` + `verification`）与
`output/verification.json`（9 类独立复核逐项 pass/fail）。`status=success` 当且仅当复核 9/9 通过、
无字体告警且契约无未解析/默认占位字段；否则为 `partial`（写明原因）或 `failed`。

## 4. 输入与输出

**输入**（`/input`）：

- `case.json`：含 `case_id` 与 `output_contract`（字段名逐案例变化，运行时读取，不写死）；
- `task.md`（可选 `case.json` 的 `task/question/prompt` 字段）：分析目的与任务要求；
- 数据表：CSV/TSV/TXT（自动编码/分隔符/表头前序言行）、无表头 `.data/.dat`（列名暂记 `column_1..N`，
  字典字段数相同则按字段顺序对齐）、XLS/XLSX、SQLite（任务点名表优先，否则行数×列数最大）、记录型 JSON；
- 数据字典（JSON/YAML/MD）：`fields/columns/variables/units/unit_map`、字段 `unit/label_en/label_zh/
  categories/type`、`qc_rules`；长/冗长表头（如 `Cement (component 1)(kg in a m^3 mixture)`）按词元对齐
  字典字段并提取表头括号内明确单位（如 `kg/m3`），显示名取表头前缀或字典 `label_en`。

**输出**（`/app/output`）：

- `figures/fig1.svg`（保留 `<text>` 可编辑文字层）、`fig1.png`（300 dpi）、`fig1.pdf`（TrueType 嵌入）；
- `caption.md`（可独立阅读的图注：面板/ n / 误差线定义 / 前提检验与主检验+效应量+事后校正 / 单位 /
  数据口径 / 来源 locator / 导出与可读性；含坐标轴尺度与"空间比例尺不适用"说明）；
- `encoding.json`（位置/颜色/形状/大小/分面/误差线/色标/尺度 → 源字段映射，含中文镜像）；
- `chart_selection.json`（推荐理由 + 被拒图型及原因）、`figure_meta.json`；
- `stats/{summary_stats.json,summary_stats.csv,hypothesis_tests.csv,pairwise_tests.csv,correlation_matrix.csv}`
  以及按图型生成的 `effect_size_ranking.csv` / `correlation_with_target.csv`；
- `data/{plot_data.csv,change_log.csv,dropped_rows.csv,missing_report.csv,duplicate_flags.csv}`、
  `data_prep_report.md`、`code/{render_figures.py,theme.py,plot_plan.json}`、`usage.md`（案例级复跑说明）；
- `verification.json`、`_contract_report.json`、`result.json`（含契约全部字段、`case_id`、`status`、
  `sources`、`uncertainty`、`changes`、`artifacts` 与校验和）。

## 5. 方法要点

1. **数据口径先行**：缺失分 `blank`（空串/NA）与 `sentinel`（-999/-9999/9999/-1e9）两态，逐格登记
   `missing_report.csv`，按变量成对排除、不插补；类别写法按字典标准类别或最高频写法归一，逐格 `change_log.csv`；
   完全重复整行按 `qc_rules`/cli 口径处理（未声明时宽表去重保留首次、窄表仅标记），逐行 `dropped_rows.csv`；
   异常值只按 Tukey IQR 标记、不删不盖帽。
2. **图型选择**：`box_strip`（分组多指标分面）、`bar_error`（>10 类自动水平均值±1 SD）、
   `scatter_trend`（OLS+95% 置信带，跨度大自动 log10）、`heatmap_corr`（Pearson r 完整矩阵，色标固定 [-1,1]，
   格内标数）、`line_series`（有序 x 均值±1 SD）、`histogram_density`（FD/Sturges 分箱+KDE）、
   `stacked_bar`（构成+卡方）。任务显式点名图型且数据支持时覆盖自动推断；低基数整数列仅在字典
   `categories`/列名线索/无分类列且唯一整数编码列时作分组，否则保持连续测量。
3. **统计**：Shapiro-Wilk 正态性 + Levene 方差齐性 → Welch t / Mann-Whitney U / One-way ANOVA /
   Kruskal-Wallis；≥3 组给 Mann-Whitney U + Holm 校正逐对 p；效应量 η²/ε²/Cohen's d/r_rb；
   Pearson r（Fisher z 95% CI）+ Spearman ρ；卡方 + Cramér's V；箱线图（2–5 组、≤6 面板）绘显著性括号与星号；
   所有数值与图注/CSV 同源。
4. **渲染与导出**：固定随机种子、`svg.hashsalt`、`SOURCE_DATE_EPOCH`、无日期元数据，保证 SVG/PNG/PDF
   **逐字节可重跑一致**；画布 89/120/140/170 mm 按面板与栏宽；Okabe-Ito 色盲友好顺序 + 形状/线型/纹理冗余，
   前 3 类仅靠颜色即满足灰度 ΔE≥5 与色觉障碍模拟 ΔE≥4；最小字号 ≥7 pt、线宽 ≥0.5 pt；字体自动探测
   （Microsoft YaHei / SimHei / Noto / PingFang / DejaVu Sans 等）与缺失告警。
5. **独立复核 `verify_figure.py`**：9 类检查——产出文件齐全/导出规格实测/ SVG 文字层（面板编号、轴标目、单位、
   图例、每组 n、检验与 p）/统计独立重算（n、均值、中位数、IQR、检验统计量与 p、效应量、相关系数）/
   图注与图一致/行数守恒且无插补无哨兵/可及性色差/契约字段齐全/逐字节复跑一致。

## 6. 失败处理与排查

| 现象 | 处置 / 原因 |
|-|-|
| `主表 <无>` 或 `status=failed` | 检查 `/input` 是否有可读数据表（扩展名/编码/分隔符）；无任何数值字段且非构成任务会如实失败 |
| 缺 `matplotlib` | 渲染无法完成：安装 matplotlib 后重跑；脚本不会伪造图件或 verification 通过 |
| 缺 `scipy` | 统计自动降级为描述统计并标 `unavailable`、`status=partial`、`uncertainty` 说明 |
| `.xls` 读取失败 | 需 `xlrd`（`.xlsx` 需 `openpyxl`）；失败信息写入 `prepare_report.json` 的 `notes`，可先转 CSV 重跑 |
| 无表头 `.data` 列名仍是 `column_1..N` | 在输入目录提供字段顺序一致的字典（`fields` 数量=列数），或改用带表头 CSV |
| 数值列为 `unit: not specified in source` | 输入材料未声明单位：在字典加 `units/unit` 或任务材料写 `字段名（单位）` 后重跑 |
| 图表被长标签挤压 | 已按最长变量名动态加宽热图画布（170mm）与留白；如仍偏长可在字典 `label_en` 提供短名 |
| `status=partial` | 打开 `verification.json` 看 `failed_checks`，按 `uncertainty` 指出的项目修正后重跑 |

## 7. 验证记录与维护

- **端到端自测**：`python scripts/selftest.py --quiet` → **26/26** 通过（7 种图型、长/宽表、中文列名 gb18030、
  SQLite、表头前序言行、任务材料单位提取、动态契约改名与描述语义落位、低基数整数分组、窄表重复仅标记、
  空列/常量列/小组 n=1、无表头 `.data`+字典顺序对齐、长/冗长表头对齐+单位提取、分组散点、13 指标全覆盖网格、
  目标变量相关热图、显式图型覆盖、显著性括号、配色可及性阈值）。
- **本地复刻评测**（`evaluators/run_eval.py Q3`，仅在本地复刻的 Iris 故障输入上，**不是平台正式案例分数**）：
  综合 100.0/105（39.42–40 的实际效果等各维度均接近满分；GitHub 5 分为提交包附加项，不在本地运行产物里计）。
- **真实格式实测**（本地 2026-12-23）：UCI 原始 `Concrete_Data.xls`（长表头→字典字段对齐，9×9 热图，
  复核 9/9）、`wine.data`（无表头，13 面板网格，复核 9/9）、`bezdekIris.data`（无表头，4 面板，复核 9/9）、
  `lab.sqlite`（SQLite 读取，复核 9/9）。
- **确定性**：重复运行 SVG/PNG/PDF 逐字节一致由 `verify_figure.py` 实测并在 `verification.json` 记录。
- **维护建议**：改配色/字号/线宽改 `templates/style.palette.json` 或 `scripts/theme.py`；新增图型在 `plan_chart.py`
  决策表与 `render_figures.py` 对应 `draw_*` 中扩展，并在 `selftest.py` 添夹具；改动脚本后跑 `selftest.py --quiet`
  应保持 26/26；提交包保持纯文本、无二进制。

## 8. 使用条件与来源

- 本作品随赛事提交包提供，供评审、复跑与科研绘图流程复用；再分发请保留本说明与数据来源注记。
- 示例/本地复刻使用的 UCI Iris / Wine / Concrete 数据来源与许可见原数据集页面；运行时以输入目录实际数据为准，
  Skill 不内置任何训练/答案数据，不提交预生成结果。
