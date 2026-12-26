# 使用与字段参考 · v7

## 1. 环境与运行

```bash
# 在随包根目录（含 SKILL.md、scripts/、configs/）执行
python scripts/auto_run.py --case path/to/case.json --seed 20261214
# 或显式指定产物目录、配置与材料相对根
python scripts/pipeline.py --case path/to/case.json --out path/to/output --work path/to/work \
  --config configs/defaults.yaml --seed 20261214
```

- Python 3.13；必需依赖 `pandas / numpy / scipy / PyYAML`，绘图首选 `matplotlib`（Agg）。matplotlib 只在运行时使用；缺失时自动降级到纯标准库 `chart_engine.py`，不写进提交包。
- 默认是本地/离线数据处理，不调用模型 API、不读网络。`auto_run.py` 会自动找 case、推断材料根与可写输出目录；参数可覆盖。
- 路径不要写死。脚本按 `--case`/配置相对位置解析材料，缺失或空表会落失败证据。相同 `seed=20261214` 下清洗表、统计数值、SVG 可重复。
- 玩具合成样例：`python tests/smoke_test.py`；它会跑 `auto_run.py` 两次并断言真实 PNG、五项自检、30 行三组、db_audit=not_applicable 及 SVG/清洗表哈希一致。合成数据仅用于软件测试，不是科学观察。

## 2. 产物位置

| 层 | 文件 | 内容 |
|-|-|-|
| `out/` | `result.json` | 契约字段 + 通用完整结果（含 `status / steps / report / statistics / stats / traceability / db_audit / artifacts` 等） |
| `out/` | `analysis_report.md` | 自动回填的分析报告与数字出处 |
| `out/` | `steps.json` | 六到七个逐步记录，状态/输入/规则/结果/证据 |
| `out/` | `verification.json` | 五项完整性检查；首轮未过时另存 `verification_attempt1.json` |
| `out/` | `stats.json` | 最终统计（含注入的 `db_audit`），`work/06_stats.json` 为绘图版 |
| `out/` | `db_audit.json`、`sqlite_checks.json` | 只读 SQLite 审计证据；无库时审计仍写 `not_applicable`，`sqlite_checks` 可为空/省略 |
| `out/` | `clean_table.csv`、`change_log.csv`、`rules.json` | 清洗表、逐格/逐行变更与规则外置 |
| `out/` | `figure1.svg`、`figure1.png`、`figure_manifest.json`、`figure_code.py` | 真实图件、后端/点数/组/字节 manifest、实际生效绘图源码 |
| `out/` | `README.md`、`pipeline_snapshot.py` | 本次输出清单/后端说明与 pipeline 快照 |
| `out/` | `_contract_report.json` | 契约字段精确/别名/语义/默认/缺失匹配报告 |
| `work/` | `00_contract.json`、`01_manifest.json`、`02_profile.json`、`03_rules.json`、`04_change_log.csv`、`05_clean_table.csv`、`06_stats.json`、`07_sqlite_checks.json`、`08_db_audit.json` | 中间证据链（文件名见实际实现；主要产物会复制到 `out/`） |

## 3. 状态与常见预期

- `success`：每步 ok、核心统计正常、自检全过。`partial`：已产出有用结果但统计仅描述/缺某步/自检不过等，仍保留全部已完成产物。`failed`：入口输入不可用、无表/空表或关键阶段无法继续，写可读错误和真实失败步骤，不生成假图。
- **只有一组或可用组太少**：comparison/stat_test 为 partial，只输出描述统计，`p/效应量` 为空而不是编造；仍可输出真实描述性图，最终 result 仍 partial。完整性五项检查可以对如实声明 partial 的产物全通过，不能把 `all_pass=true` 误读成主检验已完成。
- **组间 n 口径**：`comparison.n_total` 是实际进入检验的观测数，`excluded_groups` 为被剔除的小组（如 n<`min_group_n`），`n_tested` 与之对应；`overall`/`descriptive_all` 是独立描述集合。报告与图脚注必须取同一 comparison 口径。

## 4. 统计字段（v7）

| 路径 | 说明 |
|-|-|
| `stats.overall` | 清洗后目标变量的 n、mean、median、sd、均值 95% CI 等 |
| `stats.task_intent` / `task_source` | 任务文字抽取的意图与来源；优先于 hints |
| `stats.descriptive_all` | 全部数值列描述与离群提示 |
| `stats.correlation_pairs` / `correlation_fdr` | 按 \|r\| 排序的相关对：n、r、p、Fisher z 95% CI、Spearman rho、行定位；全部可检验对 BH-FDR q、`family_n`、显著计数 |
| `stats.comparison.method` / `statistic` / `p_value` / `effect_size` | 前提选定主检验；主效应量给 type/value（如 Wine 单因素 ANOVA eta²，Concrete Kruskal-Wallis H epsilon²）；均值/相关/成对事后比较的区间见各自字段，主检验未定义的区间不编造 |
| `stats.comparison.groups` / `excluded_groups` / `n_total` / `n_tested` / `k` | 实际检验组、被剔组、样本量口径 |
| `stats.comparison.assumptions` | 各组正态性、方差齐性等前提实际检验值与判定 |
| `stats.comparison.posthoc` | v7 成对事后比较：`tests[]` 中 `group_a/group_b/n_a/n_b/method/statistic/p_value/p_raw/effect_size/mean_diff/mean_diff_ci95/p_holm/q_bh_fdr` 等；汇总 `n_tests / n_significant_raw / n_significant_holm / n_significant_bh_fdr / influence_summary` |
| `stats.comparison.posthoc.influence_summary` | 对显著组对逐一剔除单个观测后的影响线索（描述性，不改变主检验/校正结论） |
| `stats.comparison.sensitivity` | 另一族替代方法的统计量/p、两族是否显著一致；只作稳健性对照，不改主方法 |
| `stats.comparison.interpretation` | 主检验解释文本 |
| `stats.data_driven_summary` / `uncertainty` | 自动发现的数据特征与未解决问题列表 |
| `stats.db_audit` | 只读 SQLite 审计完整结构（下节） |

- 事后参数族：Welch t（不假设方差齐）+ Hedges' g（正态近似 CI）+ 均值差 Welch-Satterthwaite CI。非参数族：Mann-Whitney U + rank-biserial，区间固定 seed percentile bootstrap。缺失 p 原样 null，不冒充 1。
- Holm 是逐步向下 FWER 校正，BH 是 FDR q；分别汇报显著对数。事后显著不能代替主检验结论；主检验不显著时必须在报告明确不断言整体差异。

## 5. 只读 SQLite 审计 `db_audit`（v7）

- `engine`: `name=db_audit.py, read_only=true, uri_mode="ro", pragma_query_only=true, sql_execution="每次审计真实执行并留痕"`。
- `status`: `ok / partial / not_applicable / failed`（视实际），`note / limitations / uncertainty` 说明边界。
- `sources[]`: 每个库的文件名、库内表/视图与列（声明类型、nullable、PK、row_count、distinct、空值统计及对应 query_id）；`tables[].sql` 保留真实 schema DDL。
- `queries[]`: `query_id / purpose / sql / params / status / row_count / rows_sample`；全部是真实执行的 PRAGMA/SELECT，样例只截前若干行且落盘有上限，完整计数保留。
- `checks[]`（以及 `qc_checks` / `constraints` / `joinability`）: 每项有 `check_id / check_kind / source_id / status / query_ids / sql`；QC 越界有界值、测量列、越界计数、ratio 与键定位；PK 重复有重复组；FK 有孤儿计数；无法判断的项写 `not_applicable` 与 reason。
- `summary`: 数据库/表/列/规则数量与 QC 违规数等汇总。没有声明约束/规则不能写成“零违规已检查”，只能区分“evaluated zero”与“not_applicable”。
- 只读保证：URI `mode=ro` + `PRAGMA query_only=ON`，运行前后不改写库。缺库/路径错误是输入失败；库损坏或锁住为 failed/partial，并保留其他成功来源。

## 6. 图件 manifest 与降级

- `figure_manifest.json`（matplotlib 成功）：`backend`（如 `matplotlib_agg`）、`png_bytes`、`groups`（仅检验组，数值升序）、`n_points`、副标题/图注、降级原因空。`figure1.svg` 与 `figure1.png` 都存在；PNG 是 180 dpi 真实位图。
- 主后端：箱线图 IQR 箱体、暗线中位数、均值菱形、确定性抖动散点、所绘观测均值虚线（标签 `plotted mean`）；无分组直方图带均值/中位数线。副标题 n 是图中进入检验的点数，不混用 `overall.n`。
- 组多自动加宽画布、长标签斜置与底部留白；渲染后应目视检查长刻度/轴题/脚注不重叠。图中标题/轴标目优先英文稳定字形，单位未知用 `unit not stated`.
- 降级：`backend=stdlib_chart_engine`、`method=deterministic_svg_png`、`png_bytes` 与 `fallback_reason` 如实记录 matplotlib 缺失/错误。降级图只是几何预览，不能宣称拥有主后端完整标注质量；`result.json` 的 `uncertainty/limitations`（`item=plot_backend`、`action=fallback_used`）、步骤 `05_viz`/README 同步标记。

## 7. 数字账本、契约与自检

- `traceability.json` 每条给出数字、来源 step_id、结果字段与 clean_table/original 的 row_id/source_line；`verify.py` 实测坏链接/未登记数量。报告数字只能由 `build_report.py` 从 stats 回填。
- `result.json` 保留契约必填字段的精确/语义匹配，同时保留完整通用字段；自定义契约的 `figure_paths` 也会被图件检查收集。契约缺失项在 `_contract_report.json` 中如实列出。
- `status` 规则：只要任何核心步骤 partial/failed 或自检不过，最终 `result.status` 就不能是 success；重建适配器结果时以原状态为准，不被默认模板覆盖。
- 五项检查 IDs：`contract`、`row_conservation`、`number_ledger`、`artifacts`、`status_consistency`。`verification.json` 有 `all_pass / checks / verified_outputs`。
- 提交源码包只含文本（Markdown/YAML/Python/CSV/JSON 示例），不含真实运行输出 PNG、缓存或本地绝对路径；运行期真实图件输出在 out，由运行时重建。

## 8. v7 本地防退化结果摘要（自测，不等于平台评分）

仅用于说明在本地复刻 Wine/Iris/Concrete 案例上的实际行为；输入由本地案例目录提供，不是正式平台测试结论。

- **Wine**：清洗 180→178（2 条完整重复去除、3 个哨兵/空白标缺失）；ANOVA F、p=3.3195e-36、eta²=0.6069；成对事后 3 对、Holm/BH 均 3 显著；相关 91 对、BH 后 73 对显著；敏感替代 Kruskal-Wallis p=1.66e-24 与主结论一致；SQLite 审计 1 库、2 用户表、10 列、27 条真实 SQL、2 条 QC 规则已评估、0 越界、2 个 not_applicable 项（无声明 FK/连接键）。最终 success、五检全过、matplotlib PNG 95,269 B。
- **Concrete**：清洗后 1005 行、数值有效分组输入 997 行；13 个检验组（剔除 1.0 岁 n=2），实际 n_tested=995，Kruskal-Wallis p=1.3692e-78、epsilon²=0.3972；成对事后 78 对，敏感性替代 ANOVA 同向；无 SQLite 源时 db_audit not_applicable，不报假零违规。matplotlib PNG 260,820 B。
- **Iris**：149 行三组，主检验 Kruskal-Wallis p=7.4491e-29、epsilon²=0.8735；自检全过。
- **降级回归**：用测试 shadow 令 matplotlib 导入抛 ImportError，回退 stdlib_chart_engine 产出真 SVG+PNG；fallback_reason 保留 ImportError，主流程状态仍如实记录绘图降级，不声称使用 matplotlib。
- **诚实失败回归**：缺文件/空表/只有表头导入阶段失败并留可读原因；仅一组时只描述统计，result 为 partial，五检可以全过但不能把统计说成成功。

## 9. 已知限制

- 自动角色推断依赖 hints/基数；语义不明任务需用户确认，不能把推断当事实。
- 非参数效应量/CI 与 bootstrap 固定 seed 可复现但不代替精确分布理论；极小样本或零方差给 null+reason。
- 数据复刻自测只是防退化代理，平台真实材料、评分与评语可能不同；以网站实际结果为准。提交文档与源码不写平台分数。
- 字体不含中文时图中文字使用英文标题/轴标签/脚注（字段名与方法保留稳定英文名），报告正文中文不受影响。
