# 失败案例与避坑清单（来自真实开发与自测，持续补充）

> 每条都是“会发生/已在本机复现过的真实错误”，写明现象、后果、本 Skill 的处置与证据定位。
> 标注【本地复刻/合成】的为本地验证数据，不是平台正式案例；平台结果以平台评分为准。
> 目的：让其他科研人员/Agent 不必再踩同一批坑，也方便复核者直接检查这些点是否被处理。

## F1 缺失值被当成数值参与计算
- **现象**：`-999` / `-9999` / 空串 直接进均值、SD、相关；或整行删除却不报删了多少。
- **后果**：均值被拉低、样本量凭空变化、SD 失真，后续检验与 CI 全错。
- **处置**：R05/R06 把哨兵/空白/ND/`<LOD` 登记为缺失状态（`missing_states.csv`），`clean_table.csv` 保持空、**不插补**；
  行数守恒 `原始 = 保留 + 删除`；每格有 `rule_id + locator`。
- **证据**：`missing_states.csv`、`change_log.csv`、`row_accounting`；夹具自测 8、13。

## F2 用均值/中位数/前值填补缺失
- **现象**：为了让统计软件能跑，把缺失填成列均值或 0。
- **后果**：伪造观测、低估方差与不确定性，缺失机制被掩盖。
- **处置**：不插补是硬规则（H1）；缺失率 ≥20% 告警、≥50% 标 severe 并列入 `clarification_questions`；
  有效 n 逐字段报告，完整案例分析口径写入解释。
- **证据**：`verify_stats` 的 `clean_table.missing_not_imputed`（数值列缺失格数 = 登记数）；`field_profile.csv`。

## F3 重复记录没有去重 / 去重后不能回查
- **现象**：导出重复导致同一观测算两次；或去重后不知道删了哪几行。
- **后果**：样本量虚增、p 值偏小；审稿人无法复核。
- **处置**：R09 清洗后整行重复保留首条、其余删除并写 `dropped_rows.csv`（含 `kept_row` 与被删行 `locator`）；
  若可能是独立实验重复，提供 `--duplicate-policy flag_only` 并写入 `clarification_questions`。
- **证据**：本地复刻 Concrete 故障表：原始 1034 行 → 删除 29 → 1005 行，守恒；夹具自测 8。

## F4 分类标签大小写/空白污染导致组数虚增
- **现象**：【本地复刻/合成】Iris `species` 混入 `IRIS-SETOSA`、` Iris-setosa ` 等变体；只做 strip 不做大小写归一。
- **后果**：3 组被算成 5 组，Kruskal-Wallis 统计量、自由度、pairwise 全错。
- **处置**：R10 把大小写/空白同义变体归到出现最多的规范写法并逐条 `change_log`（可回查）；
  复刻数据组数 5 → 3，独立复核通过。数值低基数（如 Wine `class`=1/2/3）同样作分组水平。
- **证据**：`change_log.csv`（rule_id=R10）；夹具自测 13、设计识别 10；烟雾 A/B。

## F5 不做前提检验、三组塞两样本 t
- **现象**：直接对所有数据跑 t 检验/ANOVA，不报告正态性、方差齐性；或把 3 组两两 t 且不校正。
- **后果**：方法误用、I 类错误膨胀、结论不可信。
- **处置**：先 Shapiro-Wilk（n>5000 用确定性等距子样本并注偏度）、Levene（median 中心，正态时并报 Bartlett）；
  按预先规定规则选 Student/Welch t、ANOVA/Welch ANOVA/Kruskal-Wallis；仅总体显著才事后比较且用 Holm；
  同时给敏感性对照，禁止“反复换方法凑显著”。
- **证据**：`assumption_checks.csv`、`method.assumptions`、`method.rationale`；夹具自测 1–7。

## F6 异常值直接删掉/盖帽，或只靠单一 MAD 判据
- **现象**：遇到极端值就删/截尾且不说明；或仅用 `|x−median|/(1.4826·MAD)>3.5`。
- **后果**：删真实极端观测 → 低估变异、替领域做决定；【本地复刻 Concrete】零膨胀分布 MAD≈0，
  单判据把 301 个正常 `blast_furnace_slag` 上尾值误标（共 364 个）。
- **处置**：双条件——稳健 z>3.5 **且**越过 Tukey 1.5×IQR 内篱笆，或越过 3×IQR 远端点；Concrete 复刻表标记 364 → 65；
  **只标记不删不盖帽**，主结果保留全部有效观测，另给剔除标记行的敏感性对照；并提问确认是否录入错误。
- **证据**：`outlier_flags.csv`、`outliers_summary`、`analysis.sensitivity.without_flagged_outliers`；自测 13。

## F7 只有 p 值，没有效应量与置信区间
- **现象**：报告只写 `p<0.05`；或 CI 与检验结论方向矛盾却不说明。
- **后果**：无法判断实际重要性；边界样本下 p 与 CI 可能分歧，读者被误导。
- **处置**：所有设计必给匹配的效应量（Hedges' g、η²/ω²、ε²、Cohen's dz、rank-biserial r、r/ρ/R²、Cramér's V）
  与 95% CI，且 `lower ≤ estimate ≤ upper`；`ci_test_consistency` 检查 `p<0.05` 与关键估计 CI 是否跨 0 同向，
  不一致写入 `uncertainty` 并在解释中要求同时看效应量、CI 与 p。
- **证据**：`effect_size`、`confidence_interval`、`ci_test_consistency`；自测 22。

## F8 把统计显著写成“证明有效”、把 CI 当个体范围、把相关写成因果
- **现象**：`p=0.04` → “证明有效”；95% CI 被解读为“95% 的个体落在此范围”；观察性相关写“提高/导致”。
- **处置**：解释由实际数字生成，固定区分【结论】【解释】【实际意义】【不适用条件与限制】【剩余不确定性】；
  不显著写“未检出显著差异，CI 给出相容范围”，不写“证明无差异”；CIs 明确是估计的不确定性而非个体范围。
- **证据**：`result.interpretation`、`analysis_report.md §1`；`interpretation-limits.md`。

## F9 多重比较不校正 / 选择性报告
- **现象**：三组两两 t 不做校正；或从多个指标/相关对里只报显著的那一个。
- **处置**：主事后比较与补充分析（相关矩阵、全指标组间比较、单变量 OLS、时间趋势）各自 family 内 **Holm** 校正；
  补充结果一律标注“探索性、不替代主分析”；未校正的单个 p 不得单独作为结论。
- **证据**：`analysis.posthoc`、`supplementary.json` 中的 `*_p_holm` / `significant_holm`。

## F10 数字不可复算 / 换台机器重跑结果不同
- **现象**：报告数字与落盘表对不上；随机过程未固定种子；PNG 元数据带时间戳导致每次字节不同。
- **处置**：`verify_stats.py` 独立从 `clean_table.csv` 重算行数、缺失未插补、描述统计、检验统计量/p、
  效应量、CI 自洽、契约覆盖（本地复刻案例 14/14）；固定 `SEED=20261214`，记录依赖版本，
  第二遍复跑逐字节比对（含 PNG，`work/determinism.json`）。
- **证据**：`verification.json`、`run_manifest.json`、`work/determinism.json`。

## F11 输出契约写死字段名 / 类型错填
- **现象**：只按 `descriptive/method/...` 固定字段名输出；换案例 `output_contract` 叫 `summary_stats`/`visualizations` 就缺字段；
  或把对象填进标量字段（如 `sample_size` 填成 dict）。
- **处置**：运行时读取契约：`fields` 列表/字典、`outputContract` 驼峰、JSON-Schema `properties/required` 均支持；
  语义槽 + 别名 + 类型感知落位；`defaulted_by_type` 非空会把状态降为 `partial`。
- **证据**：`work/_contract_report.json`、`contract_adapter.py`、`align_contract.py`；自测 12、14、20。

## F12 `result.json` 过大导致评审读不到重点
- **现象**：把全部 `change_log`（数千条）、缺失格、异常标记都塞进 `result.json`；
  本地复刻案例 v4 达 1,025,387 字节（`changes` 一项 695KB）。
- **后果**：人/评审工具读取时截断，结论、效应量、证据定位被淹没。
- **处置**：v5 起 `result.json` 走可读优先：`changes` 内联 ≤120 条、`outlier_flags` ≤100、`missing_states`/`out_of_bounds` ≤100，
  带 `*_total`/`*_truncated`/`*_file` 指向完整 CSV/JSON；同一案例 `result.json` 降到约 123KB（−88%），完整审计不丢。
- **证据**：`verbose_fields_note`、`changes_total`、`change_log_file`；`example-walkthrough.md`。

## F13 SQLite 多表/单位不明被静默忽略或盲猜 JOIN
- **现象**：只取一张表不看其它表；字段单位/QC 限值在数据库辅助表里却不读取；或没有主键就硬 JOIN。
- **处置**：只读连接（`mode=ro`）列出全部表/视图/行数/字段类型（`db_profile.json`）；
  辅助表含 `lower/upper/unit` 且键值能匹配主表字段名 → 作为字段单位/物理域参与清洗并留痕；
  不能匹配 → `auxiliary_unlinked` 写入 `uncertainty` 与 `clarification_questions`，不猜测 JOIN；
  任务给出只读 SQL（`case.json` 的 `sql` / `.sql` 文件 / task 中 SELECT 块）则当表分析并记 `sql_evidence.json`，拒绝写语句。
- **证据**：`db_profile.json`、`sql_evidence.json`、`outlier`/越界登记；自测 15、19；烟雾 C/I/J。

## F14 单位不明时硬换算 / 把单位后缀当噪声
- **现象**：把 `12.3 mg/L` 当字符串丢失、或猜 μg→mg。
- **处置**：R02/R04 解析数值时记录并剥离与字典一致的单位后缀；不一致/未知 → `unit_unknown` 排除并列入
  `clarification_questions`；不做未声明的单位换算。
- **证据**：`change_log.csv`、`field_profile.csv`、`clarification_questions`。

## F15 任务意图误判与英文子串误伤
- **现象**：任务只要求描述统计却被强行做推断；或“**不要求**推断检验”被当成推断意图；
  ASCII 关键词 `pre` 命中 `com**pre**ssive` → 相关任务被误判为配对设计。
- **处置**：意图门控（明确否定的子句先剔除；纯描述→`descriptive_only`、`status=success`）；
  ASCII 关键词按词边界匹配；日期/趋势任务单列（见 method-selection §9）；
  设计识别依据写入 `method.rationale`，不确定时列 `clarification_questions`。
- **证据**：自测 16、21；烟雾 G、K。

## F16 真实数据自身带重复行（口径风险）
- **现象**：【本地】UCI Iris 原表含 1 对完全重复行，默认去重后 150 → 149。
- **后果**：若原表重复是独立重复/原数据如此，默认去重会少 1 行，与预期样本量不一致。
- **处置**：默认仍按题面“重复记录去重”处理，并在 `clarification_questions` 明示可切 `--duplicate-policy flag_only`；
  两种口径的行数差异都写入报告，便于人工确认。
- **证据**：`clarification_questions`、`dropped_rows.csv`、`row_accounting`。

---

**使用建议**：新数据接入时先看 `evidence_index` 与 `clarification_questions` 两节——它们直接列出
“哪些坑已被处理、还剩哪些需要人工确认”。若你的数据出现本清单之外的新坑，建议把它补进这里并附最小复现输入。
