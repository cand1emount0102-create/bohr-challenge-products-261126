# Q3 科研数据可视化 · 作品说明

> 提交包只含文本：`SKILL.md`、`scripts/`（13 个 Python，含公共库与主题）、`references/`（7 篇说明）、`templates/`（3 个可复用模板/配置）、`usage.md`、本文件、`GITHUB_URL.txt`。
> 运行时的图件（SVG/PNG/PDF）、CSV、`result.json` 全由 Skill 在 `/app/output` 现场生成，不进提交包。

## 好任务

科研数据可视化不是"把图画漂亮"，而是**一条从原始表到可投稿图件的证据链**：
先确认数据口径（空串/`-999` 哨兵/重复行/类别写法不一致怎么处理），再按"数据结构 × 分析目的"选图型、
定视觉编码（位置/颜色/形状/面积/分面/误差线/色标），补上样本量、误差线定义、统计检验与单位，
最后导出矢量/≥300 dpi 图件并保证换台机器能逐字节重跑。链条上任何一环糊弄，图仍漂亮但结论可能已经被改掉。

这道题的判分点不是"图多"，而是：图上的每个数值/坐标轴/单位/图例/误差线/显著性/色标是否与源数据一一对应，
图注能否脱离正文读懂，以及从数据到成图的过程能否被独立复核。我们把这几件事做成可复跑的流程。

## 好作品

一条命令跑完一个案例（脚本在 `SKILL.md` 同目录 `scripts/` 下，统一用绝对路径调用）：

```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"   # 装在别处时改成 SKILL.md 实际目录
python "$SKILL_DIR/scripts/run_case.py" --input /input --work /app/work --out /app/output
# 可选：--plan my_plan.json 覆盖自动计划；--keep-duplicates 仅标记重复行
# 正常案例交付不必跑 selftest（省时间/上下文）；改过脚本时再本地运行 selftest.py --quiet
```

内部固定顺序：**发现输入/契约/字典 → 数据口径确认（逐格留痕） → 图型计划（推荐理由+被拒图型） →
统计与前提检验 → 确定性渲染 SVG/PNG/PDF → 独立图注/编码/文档 → 9 类独立复核 → 契约语义落位 result.json**。
LLM 负责 Step 1–2 的审阅（任务问题、指标/分组/单位/图型是否合理，可用 `--plan` 覆盖），
脚本负责所有确定性计算、渲染与自证。

### 关键设计（每条对应题面一个失分点）

| 设计 | 对应问题 |
|-|-|
| 图型由"数据结构 × 分析目的"规则决定，输出推荐理由 + 被拒图型原因（饼图/均值柱/双轴/3D/并列柱等） | 图型选错/只给图不给依据；评审可查 `chart_selection.json` |
| 7 种图型：`box_strip`（多指标分面）、`bar_error`（>10 类自动水平）、`scatter_trend`（OLS+95%CI，跨度大自动 log10）、`heatmap_corr`（r 矩阵+固定 [-1,1] 色标+格内数值）、`line_series`（日期/有序 x+均值±SD）、`histogram_density`（FD/Sturges+KDE）、`stacked_bar`（构成+卡方） | 不同数据结构×目的都能落到合适图型，不用一张柱状图打天下 |
| 缺失两态（blank 空串 / sentinel 哨兵如 -999）判缺失、按变量成对排除、**不插补**；异常值只按 IQR 标记不删不盖帽 | 把缺失当真实值/均值填补/删异常都会改变分布与检验 |
| 分类写法空白/大小写按字典标准类别归一，逐格 `old→new+rule_id+locator`；重复整行按材料口径（未声明时宽表默认去重/窄表仅标记），逐行登记 | 类别变体导致 7 个物种、静默删重复观测都是真实失分点 |
| 单位只取字典 `units/unit` 或任务材料明确写法；两边都没有时轴标目写 `unit: not specified in source` + `uncertainty` | 不编造单位；评审可核对来源 |
| 误差线定义写死且写清：箱线=中位线/IQR/1.5×IQR/全观测散点；条形=±1 SD；折线=±1 SD；散点=95% CI band；不适用时空缺明说 | 误差线不写含义或把 SD 写成 SEM 是题面点名失败 |
| 前提检验驱动统计：Shapiro-Wilk 正态性 + Levene 方差齐性 → Welch t / Mann-Whitney U / ANOVA / Kruskal-Wallis；≥3 组附 Mann-Whitney U + Holm 事后两两；效应量（η²/ε²/Cohen's d/r_rb）+ Pearson r（Fisher z 95% CI）+ Spearman ρ | 方法-设计不匹配、只给 p 不给效应量/CI 都会扣分 |
| 可及性：Okabe-Ito 配色（顺序经实测优化，前 3 类仅靠颜色即满足灰度 ΔE≥5 与红绿色觉障碍模拟 ΔE≥4）+ 形状/线型/纹理冗余；最小字号 ≥7 pt、线宽 ≥0.5 pt | 灰度打印/色觉障碍不可辨、缩放后不可读 |
| 导出：SVG 保留可编辑文字层（`svg.fonttype=none`）+ PNG 300 dpi + PDF TrueType 嵌入（`pdf.fonttype=42`）；画布 89/170 mm 匹配栏宽；不做 `bbox_inches=tight` | 字体未嵌入/中文乱码/尺寸不符栏宽/低分辨率 |
| 确定性：固定 seed、`svg.hashsalt`、`SOURCE_DATE_EPOCH`、无日期元数据；`output/code` 自带绘图代码/主题/数据/计划/统计，可独立重跑并**逐字节一致** | "换一台机器重跑得到另一张图"；过程可复核 |
| 独立复核 9 项：SVG 文字层（面板编号/轴标目/单位/图例/每组 n/检验 p）、统计独立重算、注释一致、行数守恒与无插补/无哨兵、导出实测、色差、契约字段、逐字节复跑 | 自证不算证；换视角重算才发现不一致 |
| 动态契约：运行时读 `case.json.output_contract`，按语义槽落位（figures/charts、code/plot_code、caption/figure_caption、encoding/visual_encoding…），不写死字段名；`status` 诚实（success/partial/failed） | 换案例字段名不同就缺字段/交空壳 |
| 异常处置：空表/整列缺失/无数值、样本量不足（n<2 不画 SD、n<3 跳正态检验）、类别过多、字体缺失回退并告警、导出失败逐格式登记、表头前序言/注释行、SQLite/长表/宽表/中文列名 gb18030 | 只写正例的 Skill 换个形态就崩或静默做错 |
| 多指标全覆盖：7–16 个连续指标做分组比较时用 3/4 列紧凑小多图网格（170 mm 双栏宽、字号 ≥7 pt、长标目折两行、面板标题分行给 n 与检验），**全部指标绘制不截断**；另出 `stats/effect_size_ranking.csv` 并在图注给出效应量前 3 关键指标 | 只画前几个指标会漏掉关键差异；13 项指标硬塞 2 列会挤到不可读 |
| 目标变量感知：关系类任务先识别因变量（列名线索 strength/target/response/… 或语境"预测/对…的影响"）；≥3 个预测变量 → 全数值相关矩阵热图 + `stats/correlation_with_target.csv` + 图注按 \|r\| 排序；1–2 个预测变量 → 散点+OLS（目标为 y） | 任意挑两个被提到的变量画散点（如把 cement 与 slag 当主关系）会答非所问 |
| 显式图型要求优先：任务文本点名箱线图/柱状图/散点图/热图/折线图/直方图/堆叠图（含英文同义词）且数据支持时覆盖自动推断并记 `notes` 理由；不支持时保留自动图型并在 `uncertainty` 写明冲突 | 只看"目的"可能违背任务明确指定的图型 |
| 显著性标注：箱线图（面板 ≤6、2–5 组）画两两比较括号与星号（*** p_adj<0.001 / ** <0.01 / * <0.05 / ns；Holm 校正，两组用主检验 p），图注定义阈值与精确 p 表位置；>6 面板小多图不画括号并说明 | 题面评分点含"显著性标记"；不画会被判要素缺失，乱画/不定义会误导 |
| 结果摘要给数据驱动"主要发现"（各组中位数最高/最低、相关方向与 R²、目标 |r| 排序），仅描述事实不宣称因果 | 评审读 `result.json` 即能看到可核对的结论而非只有流程 |
| 输入形态兜底：无表头 `.data/.dat`（首行 ≥60% 为数值→按数据行，列名 `column_1..N`，字典字段数相同按顺序对齐）；长/冗长表头（`Cement (component 1)(kg in a m^3 mixture)`）按词元对齐字典字段并提取表头括号内单位（`kg/m3`/`day`/`MPa`）；只有 `units` 映射的字典不再把单位当字段标签；热图按最长变量名动态加宽画布/留白防截断 | 隐藏案例若用 UCI 原生 `.data`/`xls` 风格长表头，之前会直接读不出或单位/标签丢失；单位被当标签会让图注排序显示 `kg/m3` 而非变量名 |
| 任务用"各成分/各因素/各指标"等泛指时，预测变量取全部非目标数值字段（不只看被点名字段）→ 全变量相关矩阵+目标 \|r\| 排序；否则才走显式/点名字段 | 只看点名字段会把"各成分与强度关系"退化成单个 age–strength 散点，答不全问题 |
| `SKILL.md` 每个 bash 块自包含 `SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"` + 绝对 `/app/work`、`/app/output`；一条命令优先；selftest 移为"仅改脚本后本地调试（`--quiet`）" | Agent 直接复制命令即可执行；不再每案例浪费约 35s 与 ~18KB 输出上下文 |

### 输入输出

- 输入：`/input` 下 `case.json`（含 `output_contract`）、`task.md`、数据表（CSV/TSV/TXT/无表头 `.data/.dat`、XLS/XLSX、SQLite、记录 JSON）、数据字典（JSON/YAML/MD）、SQLite 库。
- 输出（`/app/output`）：`figures/fig1.{svg,png,pdf}`、`caption.md`、`encoding.json`、`chart_selection.json`、
  `stats/{summary_stats.json,summary_stats.csv,hypothesis_tests.csv,pairwise_tests.csv,correlation_matrix.csv}`、
  `stats/{effect_size_ranking.csv,correlation_with_target.csv}`（按图型生成）、
  `data/{plot_data.csv,change_log.csv,dropped_rows.csv,missing_report.csv,duplicate_flags.csv}`、
  `code/{render_figures.py,theme.py,plot_plan.json}`、`data_prep_report.md`、`usage.md`、`figure_meta.json`、
  `verification.json`、`_contract_report.json`、`result.json`。
- 可复用：`theme.py`（配色/字体/字号/线宽/可及性实测可被任意-matplotlib 脚本 import）、`templates/`（计划模板、图注模板、主题配置）。

### 适用与不适用

- **适用**：有数值字段的科研表格按任务问题出可发表图 + 代码 + 图注 + 编码说明，要求可复核可复跑。
- **不适用**：统计方法学创新、实验设计、论文写作、图像后期美化；没有数值字段且非构成描述的任务会诚实 `failed`，不产假图。

## 好效果

**边界说明（必读）**：平台 3 个固定案例与基线由 Harbor worker 在评测容器现场运行，本机拿不到；
下面的对照是**本地复刻评测**：同一份本地复刻输入（UCI Iris 150 行 bezdek 版 + 按题面口径注入的故障：
`iris_faulty.csv` 153 行、3 行尾部重复、6 处空白、4 处 `-999`、3 处物种大小写/空白变体；数据字典声明 cm 单位、
标准类别与去重/缺失/异常 QC 规则、示意契约 4 字段），一边跑本 Skill，一边跑按题面点名失败模式复刻的基线
（`-999` 当数值参与均值、类别不归一、只交默认 PNG 柱状图、不交代码/编码/独立图注）。
**这不是平台分数，也不是平台正式案例结果。**

| 维度（本地口径 40/25/15/10/10 + GitHub 5） | 复刻基线 | 本作品（v7） |
|-|-:|-:|
| 实际效果（40） | 低（只交 1 张 PNG、无代码/单位/统计） | 40.0 |
| 使用增益（25） | 0（无对照口径记 0） | 25.0 |
| 创新增益（15） | 无 | 15.0 |
| 可靠体验（10） | 低 | 10.0 |
| 生态贡献（10） | 低 | 10.0 |
| GitHub 附加（5） | 本地不计 | 0（本地不计，属提交包） |
| 本地合计 | 16.97 / 105 | **100.0 / 105（95.24%）** |

> 本地分只用于防退步/找缺陷；GitHub 5 分故意**不**在运行产物里伪造 `GITHUB_URL.txt` 去刷（那是提交包文件），因此本地上限 100/105。

逐轮（v1→v7 本地分持平 100/105，是评测器已触顶；迭代按题面自审补真实缺口，不刷本地指标）：

| 轮 | 版本 | 本地总分 | 真实改动（面向网站侧评分） |
|-|-|-:|-|
| 0 | 基线（复刻） | 16.97 | 典型失败模式（不读字典/不归一/不交代码与编码） |
| 1 | v1 | 100.0 | 核心流水线：7 图型、数据口径留痕、统计、渲染、图注、独立复核 9 项、动态契约；`selftest` 15/15 |
| 2 | v2 | 100.0 | 图注去掉"星号/括号标记"的未实际声明；窄表重复保留（仅标记）写进 `uncertainty`；字典缺单位时从任务材料明确写法提取并注明来源；表头前序言/注释行跳过且保留物理行号；整列缺失字段显式记录；配色顺序优化（前 3 类仅靠颜色即过灰度/色觉障碍阈值，实测灰度 ΔE 6.57）；`selftest` 18/18 |
| 3 | v3 | 100.0 | 图注效应量符号（η²/ε²/Cohen's d/r_rb）与措辞修正；`result.summary` 用 `p < 0.001` 可读格式；分组散点每组 OLS/统计也纳入独立重算比对；新增分组散点端到端夹具；`selftest` 19/19 |
| 4 | v4 | 100.0 | **多指标不截断**：去掉 6 面板上限，7–16 指标用 3/4 列紧凑网格全覆盖（Wine 式 13 指标本地复刻数据实测 9/9 复核通过）；新增效应量排序表与图注前 3 关键指标；**目标变量感知**：多预测变量 vs 单一因变量改出全数值相关矩阵 + 与目标 \|r\| 排序表/图注（Concrete 式 9 变量本地复刻数据实测 9/9），1–2 预测变量仍走散点+OLS；图注重复口径按实际策略动态表述（区分去重/仅标记）；校验器兼容折行轴标目与分段文本；`selftest` 21/21 |
| 5 | v5 | 100.0（本地复刻） | **按题面显式要求与评审可读性再补三处**：①任务点名图型（箱线图/柱状图/散点图/热图/折线图/直方图/堆叠图）时在数据支持前提下覆盖自动推断并在 `notes`/`uncertainty` 说明；②箱线图（≤6 面板、2–5 组）绘制显著性括号+星号（Holm 校正 p，图注定义阈值与精确 p 表位置）；③`result.json` 摘要新增数据驱动"主要发现"（中位数最高/最低组、相关方向与 R²、目标 \|r\| 排序）；④契约字段名陌生时按 `description` 语义兜底（新增 t22/t23/t24）；`selftest` 24/24 |
| 6 | v6 | 100.0 | 提交包 21/26 文件 CRLF → 统一 LF（不改语义；bundle 409.6KB）；`selftest` 24/24 |
| 7 | v7 | 100.0（本地复刻） | **输入形态与提示可靠性**：①支持无表头 `.data/.dat`（首行多数数值判无表头、字典顺序对齐）与 UCI 原生 `wine.data`/`bezdekIris.data` 实测 9/9；②长表头按字典字段对齐并从表头括号提取单位（Concrete_Data.xls 实测 9×9 热图 9/9，标签变 Cement/Water…+kg/m3）；③修复只有 `units` 映射的字典把单位当字段标签的 bug（图注目标排序不再显示 kg/m3）；④"各成分/各因素/各指标"泛指时预测变量取全部非目标数值字段；热图按最长标签动态加宽 170×130mm/留白；⑤`SKILL.md` 命令块自包含默认 `SKILL_DIR` + 绝对 `/app/work`/`/app/output`，一条命令优先、selftest 改为可选 `--quiet`；⑥新增根目录 `usage.md` 完整说明；图注明示线性/log10 刻度与空间比例尺不适用；⑦新增 t25/t26 → `selftest` 26/26 |

### 本地复刻案例的实测事实（本次运行，非平台评分）

- 图件：`figures/fig1.svg`（保留 `<text>` 文字层，63 个文本元素）+ `fig1.png`（2007×1559 px ≈ 300 dpi，170×132 mm）+ `fig1.pdf`（嵌入 TrueType `/FontFile2`）；
- 数据口径：原始 153 行 → 去重 4 行（字典 QC2 要求保留首次）→ 分析 149 行；缺失 `blank=6 / sentinel=4` 格逐格登记、**未插补**；类别归一 3 格逐条 `old→new+locator`；异常值 IQR 只标记不删未盖帽；
- 统计：4 面板各自 Shapiro-Wilk+Levene 后自动选择（(b) 满足前提 → One-way ANOVA，η²=0.399；其余 Kruskal-Wallis，p<0.001，ε²=0.650/0.874/0.879），事后 Mann-Whitney U+Holm 逐对写入 CSV；图上 n 与 p 全部被独立重算核对通过；
- 复核：`verification.json` **9/9 全过**（文件/导出规格/SVG 文字层/统计重算/注释一致/行数守恒无插补/可及性/契约字段/逐字节复跑 SVG+PNG+PDF 一致）；
- 自测：`scripts/selftest.py --quiet` **26/26**（7 种图型 + 长表/宽表 + 中文列名 gb18030 + SQLite + 表头序言行 + 任务材料单位提取 + 动态契约改名/描述语义 + 窄表重复仅标记 + 空列/常量列/小组 n=1 + 无数值字段诚实 failed + 分组散点 + 13 指标全覆盖网格 + 目标变量相关热图 + 显式图型要求覆盖 + 显著性括号 + 无表头 `.data`+字典顺序 + 长表头对齐与表头单位 + 配色阈值实测）。

### 已知局限（如实写）

1. 平台正式 3 个案例的 `output_contract` 字段名未知 → 靠 `discover_inputs.py` 运行时读取 + `align_contract.py` 语义槽落位；若出现完全陌生的字段词，会按类型补默认值并如实 `status=partial`（`_contract_report.json` 列出 `defaulted_by_type`），不伪造内容；
2. 本地对照是复刻基线（非平台白板）；本地分不预测平台分，本地满分也不等于平台高评（第一期经验：本地满分平台可能 73）；
3. 重复行口径：字典/材料明确声明时严格遵循；材料未声明时宽表（≥4 列）默认去重、窄表（≤3 列）默认仅标记，避免两种错误——把转写重复计入 n，或把真实重复观测误删。UCI Iris 自带 1 行完全重复观测，因此本地去重后 n=149 而非 150，已在图注与 `uncertainty` 写明并提供 `--keep-duplicates` 复跑切换；
4. 组间散点/多面板下用整体相关可能受组间均值差异影响（Simpson 效应），图注已提示结合分组统计解读；不据此宣称因果；
5. 本地案例只触发部分分支（cm 单位、box_strip 4 面板）；Wine 式 13 指标网格与 Concrete 式 9 变量目标相关图由本地复刻数据实测（均 9/9 复核通过），Wine 无表头 `.data`、Iris `.data`、Concrete 长表头 `.xls` 与 SQLite 由本地原始格式实测（均 9/9），其余图型/输入形态/中文列名/动态契约/失败分支由 `selftest.py` 26 项夹具实测，不在正式案例上声明"已验证"；
6. 若运行环境无中文字体：会回退并写入 `warnings` 与 `status=partial`，不会静默变方块；图内标签优先用字典英文标签降低该风险。

## 复现

```bash
# 用本 Skill 从本地复刻输入一键重跑（评测容器把 /path/to/input 换成 /input）
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
python "$SKILL_DIR/scripts/run_case.py" --input /input --work /app/work --out /app/output
# 独立复核
python "$SKILL_DIR/scripts/verify_figure.py" --work /app/work --out /app/output --result /app/output/result.json
# 26 项夹具自测（仅改脚本后本地回归；--quiet 只输出失败与汇总）
python "$SKILL_DIR/scripts/selftest.py" --quiet
```
