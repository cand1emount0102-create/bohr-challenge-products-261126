---
name: multistep-research-analysis-ledger
description: 多步骤科研数据分析编排技能（v7）。当输入是科研表格、SQLite 库与任务说明，要求从只读数据库审计、导入、清洗、组间统计/事后比较、可复现作图到数字可回溯报告时使用。产出逐步状态记录、SQL 与数字证据账本、真实标注图与绘图代码、分析报告和满足 output_contract 的 result.json。
---

# 多步骤科研数据分析 · 证据账本 Skill（v7）

## 0. 定位与边界

**解决什么**：科研人员送来的是原始表、SQLite 库和一句需求，不是干净的编程题。常见失败是只读一半材料、把哨兵当真实值、静默删行、只报一个主 p 值、报告数字与结果不同源、失败后不知道断在哪。本 Skill 在同一环境内把“盘点 → 只读库审计 → 导入清洗 → 有前提的统计与稳健性对照 → 绘图 → 报告 → 自检”做成可复跑、逐步留痕、数字可回到数据行的工作流。

**适用**：CSV/TSV/XLSX、SQLite 数据库；任务含数据质量核查、清洗、描述/组间统计、相关、回归、可视化和文字报告中的一段或多段。

**不适用 / 需转人工**：问题定义不清且无法从字段字典/说明推断语义时只做盘点并列 `open_questions`；需要因果推断、外部补数或把缺失值推断成真实观测时保留缺失、不补造；需要出版级排版时本 Skill 只交付统计忠实的标注图，不冒充出版排版。

## 1. 运行时事实与入口

1. 常见位置是 `/input/case.json` 与人读 `task.md`；不要写死路径，自动入口兼容 `--case`、环境变量与当前目录。每次重新读取 `output_contract`，它决定 `result.json` 必须出现的字段。
2. 首选零参数入口 `python scripts/auto_run.py`：自动定位 case、推断材料根目录、选可写 output/work，再调用 `pipeline.py`，最后打印一行 `[auto_run] DONE {...}`。需要精确控制时用 `python scripts/pipeline.py --case ... --out ... --work ... --config configs/defaults.yaml --seed 20261214` 或给 `auto_run.py` 传 `--case/--out/--work/--seed/--config`。
3. 运行时中间产物在 `work/`，最终交付写到 `out/`。先落盘可交付的部分，再逐段改进；不把运行期二进制 PNG 或缓存打进提交源码包。
4. 平台预留预算为 64 次模型请求 / 900 秒 / 单次响应 16384 tokens；这套脚本的数据分析本身不调用外部模型或网络。

## 2. 硬规则

- **H1 契约先行**：先读 `output_contract`，由 `contract_adapter.py` 按当次真实字段输出；语义槽位也缺失的才用类型安全兜底并如实标注，保留 `_contract_report.json`。
- **H2 步骤留痕**：导入、SQLite 审计（有库时）、清洗、统计、作图、报告每一步写 `step_id / stage / status / input / rule / result / evidence`；状态只取 `ok / partial / failed / skipped`，证据必须指向实际写出的文件或真实执行的查询。
- **H3 数字同源**：报告数字由当次统计结果回填，并进入 `traceability` 账本，记录数字、步骤、结果字段与源文件行定位；不手改报告数字绕过账本。
- **H4 不静默改数**：哨兵、空串、非法值只标缺失不插补；去重、标签规范化逐条记 `old → new` 与行号；`原始行数 = 保留 + 删除` 必须成立。
- **H5 先前提后检验**：多组比较先报告各组 n、正态性与方差齐性，再选参数/非参数方法；同时报效应量与样本量，不只报 p 值；总体均值、相关与事后成对比较给各自可定义的区间，主检验未定义的区间如实写 null。主方法由前提决定，替代检验只作为敏感性对照。
- **H6 失败诚实**：某段失败只标该段 `failed/partial` 并写具体异常与仍未解决的问题；保留已完成段与其他可读输入，不把失败包装为 `success`，不编造未执行的查询或统计。
- **H7 图与统计同口径**：图中的分组、观测数 n、均值/中位数等线型与效应说明必须来自 `stats.json` 和清洗表；只画真正进入检验的组，少样本组/空分组仅留描述。绘图代码与图一起落盘。
- **H8 只读审计数据库**：连接用 `mode=ro` 并设 `PRAGMA query_only=ON`；不修改源库。每个结构、约束、QC 查询保留 SQL、绑定参数、返回行与状态；没声明 QC 规则时写 `not_applicable` 与原因，库损坏或锁住写 `failed/partial`，不外推。
- **H9 可复现**：固定 `seed=20261214`，所有随机用途（如 bootstrap、抖动散点）都消费同一可追溯 seed；相同输入、配置与代码重复运行得到相同数值与输出。
- **H10 交付前自检**：`verify.py` 实跑五项完整性检查并写 `verification.json`。自检通过只说明产物结构一致；只要任一步骤失败/部分完成或自检项失败，`result.status` 必须为 `failed` 或 `partial`，重建契约字段也不能覆盖回 `success`。

## 3. 主流程

### Step 0 · 启动与读契约
- `auto_run.py` 解析路径与可选配置，确保 out/work 存在；导入失败也尽量写带 `status=failed` 的 result 与可读诊断，不静默退出。
- `profile_inputs.py` 递归读 `output_contract`（支持 `fields/properties/items/required` 等包装）；读 task.md、字段字典与资源清单；从任务文字抽出意图与明确点名的目标/分组列，其优先级高于配置 hints 和纯 dtype 推断。记录输入文件绝对路径、大小、SHA256 到 `work/01_manifest.json`；未知进 `uncertainty`。

### Step 1 · 导入与材料盘点
- 编码依 `utf-8-sig → utf-8 → gb18030 → latin1` 试读，记录采用编码、行列数、dtype、缺失率、唯一值与角色推断理由，写 `work/02_profile.json`。
- 空表、只有表头或读不到材料时导入段明确 `failed`，保留失败证据，后续依赖步骤不得伪造。
- 数值列混入文本逐值记录并只把可解析的纳入分析；整列缺失/列不存在标 `unusable`，依赖它的方法降级为描述。

### Step 2 · SQLite 只读审计（有库时）
- `scripts/db_audit.py` 由 pipeline 自动对发现的 SQLite 材料运行：只读打开，依次查 `sqlite_master` 找表和视图，再查字段、主键/约束、行数、空值、不同值；所有结果落 `work/08_db_audit.json` 并进入 `stats.db_audit`、报告和步骤证据。
- 自动识别长表 QC 规则（如 measure/参数 + lower/min + upper/max + 可选 unit），与同名测量的上下限参数化匹配；不硬编码某数据库名或 `qc_limits/samples` 表名。越界记录保留键、测量值、界值与定位。
- 没有找到用户表/QC 声明时 `status=not_applicable` 并说明；损坏、缺失、只读权限失败或查询报错时如实记失败类型，保留其他已成功的表和结果，不抛空伪造成功。

### Step 3 · 规则外置与清洗
- `clean_table.py` 在 `work/03_rules.json` 记录每条 `rule_id / field / condition / action / rationale`；动作限 `flag_missing / normalize_text / dedup_keep_first / flag_duplicate / keep_original` 等已实现规则。
- 区分 `missing_sentinel`、`blank`、`true_zero`；不插补。每行保留 `row_id` 与 `source_line`，逐格/逐行变更写 `work/04_change_log.csv`；宽表（默认列数 ≥4）完全重复保留首行、窄表只标记并写 uncertainty。输出 `work/05_clean_table.csv` 与守恒计数。

### Step 4 · 统计、事后比较与稳健性
- 读默认配置：`alpha=0.05`、`min_group_n=3`、种子 20261214。先做全数值列描述统计、均值 CI、中位数/标准差、直方图区间与离群提示；相关分析给出 Pearson r、n、Fisher z 95% CI、p 与 Spearman 稳健对照，并在全部可检验相关对上做 Benjamini-Hochberg FDR 校正。
- 组间主检验：连续变量按组给 n/均值/标准差；各组 Shapiro-Wilk（n≥3）与 Levene；前提通过用 Welch t（两组）或单因素 ANOVA（多组），否则用 Mann-Whitney U 或 Kruskal-Wallis H。效应量分别用 Cohen's d / Hedges' g、eta²、rank-biserial、epsilon² 等，不把 undefined 写成 0；主检验的效应量给出可定义的点估计，均值与相关的区间分别见 `overall.mean_ci95`、相关 Fisher z CI，成对事后效应量的区间见 `posthoc.tests[].effect_size.ci95`。次数组（n<`min_group_n`）只描述并在 `excluded_groups` 列名与 n；`comparison.n_tested` 是实际进入检验的观测数，不是未筛前的清洗表行数。
- v7 事后成对比较在 `comparison.posthoc`：参数族用 Welch t + Hedges' g 及均值差/效应量 95% CI；非参数族用 Mann-Whitney U + rank-biserial，区间为固定 seed 的 percentile bootstrap。同时输出原始 p、Holm 校正 p 与 BH-FDR q，分别汇总显著对数；缺失/不可定义 p 原样为 null 不冒充 1。事后比较是主检验后的定位信息，若主检验不显著应在解释里明确不能把事后显著当整体主结论。
- v7 敏感性在 `comparison.sensitivity`：无前提满足与否都运行另一族方法作对照（不替换主 p），记录两族统计量、p、显著性是否一致；不一致必须如实报告。`posthoc` 的稳健性摘要（如影响/外点）同样只作辅助，不取代主分析。
- 任务要求回归/预测时跑 OLS；statsmodels 不可用可用 numpy 最小二乘并标注无 p 值。整体描述集合 `descriptive_all` 与进入检验的数组口径分开，避免把被剔组混进推断。
- 输出 `work/06_stats.json`，保留实际方法、统计量、p、效应量、CI、样本损失与来源；没有分组/样本不足只做描述并标 `partial`。

### Step 5 · 首选 matplotlib 标注图，失败可降级
- `scripts/plot_figure.py`（matplotlib Agg）从 `work/06_stats.json` 与清洗表生成 `out/figure1.svg` 与默认 180 dpi `out/figure1.png`。有分组画箱线图（IQR 箱、暗线中位数、菱形均值、确定性抖动散点、所绘观测的 `plotted mean` 参考线与图例）；无分组画带均值/中位数线的直方图。标题、字段名轴标目、分组 n、方法与统计量脚注均来自结果；单位未知如实标注。`figure_manifest.json` 另记分组、点数、副标题、后端、字节数等。
- 只画 `comparison.groups` 中 n≥`min_group_n` 的组；数值组名按数值升序，空分组不画成假类别。组多时自动加宽画布、长组名/多组刻度旋转、加高画布和底部留白，避免轴标题压脚注；生成后要目视核查重叠与完整性。
- 同时把实际生效的绘图源码复制为 `out/figure_code.py`，并将 `pipeline.py` 快照写为 `out/pipeline_snapshot.py`。`README.md` 记录实际后端与图件清单。
- 只有当 matplotlib 缺失或首选后端失败时才用 `scripts/chart_engine.py`：纯标准库确定性简化 SVG + 真 PNG，并在 manifest 的 `backend=stdlib_chart_engine / method=deterministic_svg_png / fallback_reason`、步骤 `05_viz`、`result.json` 的 `uncertainty/limitations` 与 README 如实标注。降级图只是几何形状预览，不宣称具备主后端完整标注质量；两后端使用同样的检验组范围与排序。

### Step 6 · 报告、数字账本、契约与自检
- `build_report.py` 只从同次 `stats.json` 与步骤记录用 f-string 回填 `out/analysis_report.md`；把每个报告数字登记到 `traceability.json`，链接对应步骤、结果字段、源文件与 row_id/source_line。报告含摘要、任务意图、数据质量、数据库审计（若有）、清洗、前提与主检验、效应量与 CI、事后比较、敏感性、相关/FDR、结论限制和数字出处。
- `contract_adapter.py` 按真实契约精确/别名匹配或按字段名+描述语义槽位填充：通用契约可填 `steps/report/figures/traceability/stats/...`，自定义契约如 `figure_paths/stage_results/evidence_ledger/cleaned_data_path/statistical_results` 也可被 `collect_figures` 等识别；保留 `result.json` 的完整通用字段（含 `stats/db_audit/quality_checks/artifacts`）供不同检查器读取。语义槽位未匹配的字段如实写 `_contract_report.json`，不假装填好。
- `verify.py` 五项：契约覆盖、行数守恒、报告数字账本、产物文件存在、状态一致；`collect_figures` 从当次真实契约字段按图像扩展名找路径并核对 SVG/PNG。任一项不过返回非零并把最终 `result.status` 降为 `partial`；若首次不过会保留 `verification_attempt1.json` 并重试，最终状态以实际步骤与自检为准。注意完整性五项可能对一份**如实声明 partial** 的结果全部通过（例如仅一组、统计段 partial）；这不等同于调查已经可推断，`result.status` 仍是 partial。
- 实际产物清单（按存在与否，不伪造缺项）：`output/` 中为 `result.json`、`analysis_report.md`、`steps.json`、`traceability.json`、`verification.json`、`stats.json`、`sqlite_checks.json`、`db_audit.json`、`clean_table.csv`、`change_log.csv`、`rules.json`、`figure1.svg`、`figure1.png`、`figure_manifest.json`、`figure_code.py`、`pipeline_snapshot.py`、`README.md`、`_contract_report.json`；完整逐项统计、描述表与数据驱动摘要内嵌于 `stats.json` 或保留在 `work/06_stats.json`。入口失败时只保留实际写出的失败结果、步骤与快照，不能要求不存在的图表。

## 4. 脚本与文件分工

| 文件 | 作用 | 失败时的行为 |
|-|-|-|
| `scripts/auto_run.py` | 零参数首选入口，路径发现与最终摘要 | 找不到 case/无 result → 写可读失败摘要，不静默 |
| `scripts/pipeline.py` | 编排、异常捕获、状态收口、生成 README/快照 | 导入失败终止并写失败证据；其他段失败保留并降级 |
| `scripts/profile_inputs.py` | 契约/任务/文件盘点、编码、角色推断 | 编码失败或空材料明确 failed/partial |
| `scripts/db_audit.py` | 只读 SQLite 结构、约束、QC 审计 | 无库/无规则 not_applicable；错误 failed/partial 留证 |
| `scripts/clean_table.py` | 外置规则、变更日志、行守恒 | 缺字段跳过该条并记 rule_skipped，不猜数 |
| `scripts/posthoc.py` | 成对事后比较、Holm/BH、效应量区间 | 缺失 p 原样 null；不可定义给 reason |
| `scripts/analyze.py` | 前提、主检验、效应量、事后/敏感、相关 FDR、描述 | 不足或退化时只描述并标 partial |
| `scripts/plot_figure.py` | 首选 matplotlib SVG+PNG 标注图与 manifest | 缺失/失败记 tool_missing，由 chart_engine 兜底 |
| `scripts/chart_engine.py` | 纯标准库确定性简化 SVG+真 PNG 降级后端 | 只作降级，manifest/uncertainty 透明标注 |
| `scripts/build_report.py` | 回填报告与数字账本 | 字段缺失写待核验，不造数 |
| `scripts/contract_adapter.py` | 动态契约对齐与语义槽位 | 未覆盖字段如实报告并降级状态 |
| `scripts/verify.py` | 五项完整性/状态自检 | 不过返回非零并保留失败证据 |
| `scripts/feedback.py` | 把平台评语整理为后续修订清单 | 仅修订用，不参与伪造评分或写分到提交包 |

## 5. 异常与降级速查

| 情况 | 动作 |
|-|-|
| 空表 / 只有表头 / 无表 | 导入 `failed`，不造数据，具体原因入 result；早退产物不含成功的统计图表 |
| 某列全缺失 / 不可解析 | `unusable` 或逐值记 type_mismatch，降级依赖方法并报样本损失 |
| 编码失败 / 乱码 | 试候选编码并记录实际编码与替换字符；全失败 `failed` |
| SQLite 缺失/只读失败/损坏 | 无库只是 `not_applicable`；异常写 `db_error` 类型与消息，保留其他结果 |
| 没有 QC 声明/无法匹配 | `not_applicable` 并解释，不把没有检查写成“0 违规” |
| 单组 / 每组太小 / 零方差 | 只描述统计；p、效应量、区间不可定义时 null+reason，状态 partial |
| 主检验与替代检验结论不同 | 两者都报，写敏感性 `significance_agrees=false`，不挑对自己方便的 |
| matplotlib 缺失或首选绘图失败 | 记 `tool_missing`/ImportError 原因，降级 chart_engine；PNG 缺失时只声明 SVG 预览 |
| 自检首轮失败 | 保留 `verification_attempt1.json`，结果状态保持 partial，不重建回 success |
| 步时长不足 | 先保留已得产物与明确 partial，不宣称未跑部分 |

## 6. 交付前自查清单

- [ ] `output_contract` 每个必填字段在 `result.json` 中有真实值或明确说明；`_contract_report.json` 的 missing 已审视。
- [ ] 步骤齐全且证据指向实际文件；数据库无声明时 not_applicable、查询有真实 SQL 审计。
- [ ] 报告/统计/图件同一 n 口径；被剔组和少样本组没有被画进检验图。
- [ ] 原始=保留+删除；变更与去重可回查行号；缺失未插补。
- [ ] 报告每个统计数字可在 traceability 找到步骤/字段/行定位；无坏链接或未登记。
- [ ] 主检验+效应量+区间、事后 Holm/BH、敏感性替代方法、相关 FDR 都在且解释不越界。
- [ ] 图件真实存在且能打开；标题/刻度/图例/脚注可读；实际绘图代码已落盘，降级原因如实。
- [ ] `status` 诚实：只有全部核心步骤 ok 且自检通过才 success；否则 partial/failed。
- [ ] 提交包仅文本源码/文档，不含 PNG/PDF/Office/压缩包/__pycache__/机密或本地绝对路径。

## 7. 最小调用示例（示意，非正式平台结果）

```bash
python scripts/auto_run.py --case /input/case.json --seed 20261214
# 等价显式入口
python scripts/pipeline.py --case /input/case.json --out /app/output --work /app/work \
  --config configs/defaults.yaml --seed 20261214
```

`examples/toy_case.json` 与 `examples/toy_data.csv` 是最小可复跑演示（30 行三组 yield，不是正式案例）；`python tests/smoke_test.py` 仅用标准库与随包合成玩具数据，经 `auto_run.py` 实跑并断言：30 行三组、状态 success、五项自检通过、db_audit 为 not_applicable、真实 PNG 与 matplotlib 后端、无库步骤数正确，再重复运行核对 SVG 与清洗表哈希一致。它不依赖本机 Wine/Iris/Concrete 私有材料，不联网。

## 8. 版本说明与后续修订

- v7 在本目录的 v4 稳定主流程上新增：只读 SQLite 审计、事后比较/Holm/BH/敏感性/相关 FDR、标注图主后端与 chart_engine 真降级、通用契约与自检状态修复。`references/usage.md` 给字段定位与运行说明，`references/feedback_playbook.md` 给平台评语修订流程。
- 平台取多次提交中的最高分；每次修订先在 `v(n+1)` 副本做、用本地复刻案例防退化，不把评分或评语原文写进提交源码包。最终以平台实际评测为准。
