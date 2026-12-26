# 提交说明 · Q4 多步骤数据分析 Agent（v7）

## 一、好任务

科研人员交给 Agent 的常常不是一道边界清楚的编程题，而是一批原始表、一个 SQLite 库和一句“帮我分析”。真实难点不在会写一行 `scipy` 调用，而在整条证据链：材料有没有读全？数据库里的规则和约束真的查了吗？哨兵值、空串、真值 0 和完全重复行有没有被混为一谈？凭什么选这个检验？显著是整体差异还是事后挑出来的一对？报告里的数能不能回到原始行？图是不是只画了真正被检验的观测？失败时有没有实话实说？

本题要的是一套能反复处理此类任务的科研数据分析 Skill。v7 的切口是：**有审计的统计证据链**——从只读数据库审计、透明清洗、前提驱动的统计与稳健性对照，到同口径的可复现图件、数字账本和诚实收口。

## 二、好作品

### 1. 一个入口，契约与状态不被写死

- `scripts/auto_run.py` 是零参数首选入口：自动定位 `case.json`、推断材料根、选可写的输出/工作目录并调用 `pipeline.py`，最后只打印一行 `[auto_run] DONE {...}` 摘要。也支持显式 `--case/--out/--work/--config/--seed`。找不到输入或空表/只有表头时显式失败并保留错误步骤与可读诊断，不静默退出或造表。
- `scripts/contract_adapter.py` 先按当次 `output_contract` 精确/别名匹配，再按字段名与描述填充语义槽位；`result.json` 除契约字段外保留通用完整结果，既适配 `steps/report/figures/traceability` 也适配 `figure_paths/stage_results/evidence_ledger/cleaned_data_path/statistical_results` 等自定义字段。缺失/默认值如实报告在 `_contract_report.json`。
- `scripts/verify.py` 以五项完整性检查收口：`contract / row_conservation / number_ledger / artifacts / status_consistency`。最终 `status` 由每步状态与自检共同决定；首轮失败留 `verification_attempt1.json` 并保持 `partial`，重建契约字段不会覆盖成 `success`。

### 2. v7 新增：通用、只读、可审计的 SQLite 查询引擎

`scripts/db_audit.py` 不依赖案例私有表名，自动发现用户表/视图、字段声明类型与约束、主键、行数、空值、不同值，并真实执行 SQLite 完整性、外键、主键唯一性等检查。对长表 QC 规则（测量名/参数 + lower/min + upper/max + 可选 unit）与同名测量列做规范化匹配，参数化查询越界记录并给出键定位；没有声明约束/无可匹配规则写 `not_applicable` 与理由，库损坏/锁住/查询失败保留失败证据且不丢其他已成功来源。

- 连接采用 `mode=ro` URI 与 `PRAGMA query_only=ON`，**绝不修改源库**。
- 每次审计输出 `output/db_audit.json` 并注入最终 `stats.json` 和报告：`engine` 声明只读开关；`sources[]` 存库/表/字段画像与真实 DDL；`queries[]` 逐条记 `purpose/sql/params/status/row_count/rows_sample`；`checks[]` 按同结构覆盖 QC 越界、主键重复、外键孤儿、可连接候选等，`not_applicable` 与“已执行且零违规”严格分开。`summary` 给出可核对的计数。
- 报告新增“SQLite 只读审计”章节与参数化 QC 表；Wine 本地复刻实跑审计了 1 个库、2 张用户表、10 个字段、27 条真实 SQL、2 条已评估 QC 规则（113 个 checked 值的 `conc_mg_per_L` 与 115 个 checked 值的 `ph`），0 条越界、0 条规则失败，2 个无法声称的项明确标 `not_applicable`。

### 3. 清洗：规则外置、只标缺失、逐条回查

- `profile_inputs.py` 按 `utf-8-sig → utf-8 → gb18030 → latin1` 试读并记录实际编码、输入哈希、行列画像；任务说明中明确点名的目标变量/分组列优先于配置 hints 与 dtype 推断。`clean_table.py` 把规则写进 `rules.json`，每行保留 `row_id/source_line`，逐格/逐行变更进 `change_log.csv`。
- 区分 `missing_sentinel`、`blank`、`true_zero`：哨兵与空串只标缺失不插补，真值 0 保留。宽表完全重复保留首行、窄表只标记；标签规范化记 `old → new`。`原始 = 保留 + 删除` 行守恒由报告与自检双重核对。

### 4. 统计：有前提的主检验，也有事后定位、稳健性与多重校正

- **主检验不追显著**：各组给 n/均值/标准差，先做 Shapiro-Wilk 与 Levene；满足前提用 Welch t / 单因素 ANOVA，否则用 Mann-Whitney U / Kruskal-Wallis H；效应量随方法选（Hedges' g、eta²、rank-biserial、epsilon²）。`comparison.n_total` 是进入检验的实际观测数，`excluded_groups` 记少样本组及 n，`overall/descriptive_all` 是独立描述口径。样本不足、零方差或不可定义时给 null+reason 并降 `partial`，不写 0 冒充。
- **v7 成对事后比较**：`scripts/posthoc.py` 对全部可检验组对（不按显著性挑对）计算。参数族用 Welch t + Hedges' g（正态近似 CI）+ 均值差 Welch-Satterthwaite CI；非参数族用 Mann-Whitney U + rank-biserial，区间用固定 seed 的 percentile bootstrap。同时输出原始 p、Holm step-down FWER p 与 BH-FDR q，分别汇总显著对数；缺失 p 原样 null。主检验不显著时不把事后显著包装成整体结论。
- **敏感性对照**：`comparison.sensitivity` 不论前提是否满足都跑另一族检验并如实报两个 p 与 `significance_agrees`，只作稳健性对照，不替换按前提选定的主方法。Wine 主 ANOVA p=3.32e-36 与替代 Kruskal-Wallis p=1.66e-24 同向；Concrete 主 Kruskal-Wallis 与替代 ANOVA 也同向。
- **相关全族 FDR 与影响诊断**：所有可检验数值列对给 Pearson r、n、Fisher z 95% CI、p、Spearman rho 及 BH-FDR q；对 Holm 显著组对做逐一剔除单个观测的确定性影响线索（参数重算 Hedges' g，非参数用 U 贡献恒等式），明确只是描述性稳健性信息，不改变预设主结论。

### 5. 图与数同源，首选真实标注图，降级如实

- `scripts/plot_figure.py` 用 matplotlib Agg 从 `work/06_stats.json` 与清洗表生成 `figure1.svg` + 默认 180 dpi 真 PNG；同时保存实际绘图源码 `figure_code.py`。箱线图有 IQR 箱体、中位暗线、均值菱形、确定性抖动散点与所绘观测的 `plotted mean` 参考线；副标题给方法/p/效应量/推断 n，标题、字段名轴标目、脚注、图例都来自同次结果。
- 图只画 `comparison.groups` 中达到 `min_group_n` 且真正进检验的组，数值组名升序；空分组不画成假类别，少样本组仅留描述统计。组多自动加宽并旋转多组刻度，长名字旋转并加高留白。Wine 三组 178 点；Iris 三组 149 点；Concrete 13 个检验组共 995 点，整体描述 n=1005、输入有效 n_total=997、被剔的 1.0 岁 n=2 分别报告，不再混口径。
- matplotlib 缺失或首选后端失败时，`pipeline.py` 调到 v7 `scripts/chart_engine.py`：纯标准库 zlib/struct 生成确定性简化 SVG + 真 PNG，manifest 写 `backend=stdlib_chart_engine`、`method=deterministic_svg_png`、`png_bytes`、`fallback_reason`，同步在步骤 `05_viz`、`result.json` 的 `uncertainty/limitations` 和 README 留痕。降级图只是几何预览，不声称有主后端的标注质量。

### 6. 报告是账本的视图，不是手写数字

- `scripts/build_report.py` 从同次 `stats.json` 与步骤记录回填 `analysis_report.md`：任务结论、步骤链、清洗与统计、分组表、前提、事后 Holm/BH 与影响诊断、敏感性、相关 FDR、图注、限制、SQLite 审计和参数化 QC 表都在一份报告里。每个报告数字登记到 `traceability.json`：数字 → step_id → 结果字段 → clean/original 文件行定位；自检核对坏链接与未登记数。
- 最终 `output/` 保留可复算的 `clean_table.csv / change_log.csv / rules.json / stats.json / steps.json / db_audit.json / traceability.json / verification.json / result.json / _contract_report.json`，以及真实图件、manifest、绘图代码与 pipeline 快照；`submission/` 只放文本源码与文档，不放 PNG、缓存或本地结果。

## 三、好效果（本地防退化实跑，不是网站正式评分）

### 1. 环境与方法

本地 Python 3.13，pandas/numpy/scipy/PyYAML 可用；matplotlib 3.11.2 Agg。数据是按 Q4 题面口径本地复刻的 Wine（180 行注入故障表 + `lab.sqlite`）、Iris（153 行故障标签/重复/哨兵）与 Concrete（1034 行宽表）。下表是本地复刻材料的软件回归观察，仅用于证明 Skill 的真实行为，**不是平台正式案例结果，也不代表网站得分**；提交文件不写平台分数。

| 案例 | 清洗守恒与统计 | 事后/稳健性 | 最终状态与图件 |
|-|-|-|-|
| Wine（+SQLite） | 180→178（删 2 完全重复、3 个哨兵/空白标缺失、5 条变更）；酒精 n=178，ANOVA p=3.3195e-36，eta²=0.6069；均值 13.0006，95% CI [12.8805,13.1207] | 3 对事后：原始/Holm/BH 分别 3/3/3 显著；替代 KW p=1.6600e-24 同向；相关 91 对，BH 后 73 对显著；DB 27 条 SQL、2 QC 规则、越界 0、not_applicable 2 | success，六步 ok，五项自检全过，账本 311 条；matplotlib SVG 48,827 B + PNG 95,269 B，3 组178点 |
| Iris | 153→149（删 4 重复、8 次文本规范化、4 格标缺失、16 条变更）；petal length n=149，Kruskal-Wallis p=7.4491e-29，epsilon²=0.8735 | 3 对事后全部 Holm/BH 显著；相关 6 对，BH 后 5 对显著；无 SQLite 时 db_audit=not_applicable，不报假零违规 | success，五步 ok，五项全过，账本 219 条；matplotlib SVG 42,631 B + PNG 94,500 B，3 组149点 |
| Concrete 宽表 | 1034→1005（删 29 完全重复、6 格标缺失、35 条变更）；overall n=1005；comparison n_total=997、n_tested=995、k=13（剔 1.0 岁 n=2），Kruskal-Wallis p=1.3692e-78，epsilon²=0.3972 | 78 对事后：原始 55、Holm 40、BH 53 显著；替代 ANOVA p=5.6439e-102 同向；相关 36 对，BH 后 30 对显著 | success，五步 ok，五项全过，账本 2290 条；matplotlib SVG 211,330 B + PNG 260,820 B，13 组995点 |
| 语义契约压力案例 Wine | 同一清洗/统计结果，但契约字段改为 `cleaned_data_path/statistical_results/figure_paths/evidence_ledger/quality_checks/data_driven_summary/stage_results` | `_contract_report` 无 missing，图件从 `figure_paths` 识别，账本与统计不被别名覆盖 | success，六步 ok，五项全过；PNG 95,269 B |
| 强制降级回归 | 用测试专用 `PYTHONPATH` shadow 让 matplotlib 导入抛 ImportError；同一 Wine 清洗/统计仍完整 | `backend=stdlib_chart_engine`、`method=deterministic_svg_png`、`fallback_reason=ImportError: simulated missing matplotlib for fallback test`，`result.uncertainty/limitations` 标 `plot_backend/fallback_used` | success（绘图已如实降级），五步 ok，五项全过；SVG 14,553 B + PNG 4,122 B（真实 PNG 签名），`figure_code.py` 为 chart_engine 源 12,139 B |

- **零参数/可复现**：随包 `tests/smoke_test.py` 用合成 30 行三组玩具数据连续两次调用 `auto_run.py`，断言 30 行、3 组、db_audit not_applicable、五项全过、真实 PNG 与 matplotlib 后端，并核对两次 SVG 与 clean_table 的 SHA256 完全一致。
- **诚实失败/降级回归**：缺文件与只有表头的空表在导入段明确 `failed`，写出可读错误与真实步骤，不产假结果；只有一组的常量数据只做描述统计、`04_stats=partial`、最终 `result.status=partial`。此时五项**完整性**检查可全过，因为产物如实声明了 partial；文档明确这绝不代表主检验可做或成功结论。若某步 partial/failed 或自检不过，最终状态不会被适配器默认值写回 success。
- **本机目视核查**：最终 Wine、Iris、Concrete 的 PNG 均真实渲染；Concrete 长组名与数值刻度按数值升序不重叠、不压脚注，标题/轴标/图例完整可读。主后端稳定产出，不依赖本机浏览器或外部服务。
- **本地调试中真实发现并修复的缺陷（保留教训）**：旧版在 GBK 默认代码页下读中文子进程输出解码失败 → 子进程统一 UTF-8；自检只认 `figures` 漏认自定义 `figure_paths` → 动态收集真实契约路径；首轮自检失败后重建 result 被默认 status 覆盖 → 保留原状态；旧版 Concrete 报告 n=997 而实际检验数组仅 995 → 拆清三种 n 口径；v7 初版降级分支只写 tool_missing 未真正调 chart_engine，产生损坏预览 → 改走真后端并回归验证。以上都在最终代码里修复并由最终实跑复核。

## 四、已知限制与复用

- 自动角色/意图推断依赖任务文字、hints 与数据类型；语义不明时应先问用户，不能把推断当事实。非参数 bootstrap 与效应量近似在小样本下应降低强度；未声明的数据库约束、无法连接的表只写 not_applicable/reason，绝不声称已检查并零违规。
- 本机复刻数据与本地防退化断言不是网站评测器，也不是平台出分证据；网站真实材料、契约和评审可能不同。平台取多次提交的最高分，因此每次改动先在独立版本做、以本地回归防退化，再把有验证假设的新版本提交；不重复提交无改动版本，不把历史分数写进提交包。
- 复用只需保持 `scripts/ configs/ references/ examples/ tests/ SKILL.md` 这组文本文件；换数据只需给 `case.json` 的材料路径与必要 `configs/defaults.yaml` 阈值。Python 3.13 + 必需四依赖，matplotlib 可选；无外部网络、无模型调用、无写死盘符。`references/usage.md` 给零参数/显式调用、环境依赖、产物位置、统计/SQLite 字段图与降级说明，`references/feedback_playbook.md` 给平台反馈后的修订纪律。
