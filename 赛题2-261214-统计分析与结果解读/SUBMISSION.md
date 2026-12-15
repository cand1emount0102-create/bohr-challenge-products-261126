# Q2 统计分析与结果解读 · 作品说明

> 提交包只含文本：`SKILL.md`、`scripts/`（8 个 Python）、`references/`（6 篇）、`templates/`（2 个可复用模板）、
> `requirements.txt`、本文件、`GITHUB_URL.txt`。运行时的表、报告、图/结果与代码快照由 Skill 在 `/app/output` 现场生成，不进提交包。

## 好任务

科研人员拿到的常是带故障的测量表：缺失被写成 `-999` 或空串、同一行被重复导出、分类标签大小写/空白不一、
某个字段单位不明，然后被要求"做统计并解释"。常见失败不是不会算，而是：

1. **把缺失/哨兵当数值算、或静默插补** → 均值、样本量、相关全偏；
2. **不检验前提就套参数方法**（三组塞两样本 t、非正态小样本用 ANOVA）→ 方法与设计不匹配；
3. **只有 p 值，没有效应量/置信区间**，把 `p<0.05` 写成"证明有效"、把相关写成因果；
4. **异常值被直接删/盖帽而没有说明**；多重比较不校正、事后挑显著配对；
5. **数字不可复算**：代码换台机器因版本/种子不同结果变，报告数字与落盘表对不上；
6. **契约字段写死**：换一个案例的 `output_contract` 就缺字段。

这道题值得做，是因为它把"统计正确性 + 方法规范 + 可复算 + 结果解读"同时变成可检查、可交付的工作流。

## 好作品

一条命令跑完一个案例（脚本在 `SKILL.md` 同目录 `scripts/` 下，用绝对路径避免 cwd 不同）：

```bash
SKILL_DIR="<SKILL.md 所在目录，通常 /skills/weekly-skill>"
python "$SKILL_DIR/scripts/run_case.py" --input /input --work work --out output
python "$SKILL_DIR/scripts/verify_stats.py" --out output --work work
```

内部顺序固定：**发现输入 → 读 `case.json` 的 `output_contract` → 读数据字典 → 不插补清洗（逐格留痕）
→ 描述统计 → 识别设计（两组/多组/配对/相关/列联）→ 前提检验 → 按先验规则选方法 → 效应量 + 95% CI
→ 仅总体显著才做 Holm 事后比较 → 可读解释 → 独立复核 → 契约落位 → 第二遍逐字节复跑比对**。

### 关键设计（每项对应题面点名的失败模式）

| 设计 | 对应问题 |
|-|-|
| Step 1 运行时读 `output_contract`，按语义槽 + 别名 + JSON-Schema(`properties/schema`) 落位 | 契约字段逐案例变化，写死字段名会判字段不全 |
| 按内容/角色认输入（CSV/TSV/XLSX/JSON 记录/SQLite；JSON/YAML 字典），不认文件名 | 隐藏案例文件名形态不同，写死路径即崩 |
| R01–R10 外置规则：哨兵/空白/ND/`<LOD`/越界/文本/单位后缀/空白归一/整行重复/分类标签规范化 | 缺失不当 0、真值 0 不误删；`IRIS-SETOSA` 不把 3 组算成 5 组 |
| 重复行保留首条删除其余并登记 kept_row + locator；`--duplicate-policy flag_only` 可切 | 样本量守恒且可回查，不静默丢行 |
| **不插补**：缺失在 `clean_table.csv` 保持空，`missing_states.csv` 逐格登记 | 不给缺失填均值/中位数伪造观测 |
| 缺失率 ≥20% 告警、≥50% 标 severe；多表/SQLite 多表未分析部分写入 `uncertainty` | "缺失比例过高""多表"不被静默忽略 |
| 异常值双条件只标记（稳健 z>3.5 且越过 Tukey 1.5×IQR 内篱笆，或 3×IQR 远端点），**不删不盖帽**；另给剔除标记行的敏感性对照 | 零膨胀/强偏态下不误标一片正常上尾值；异常可能是真实极端观测 |
| 前提检验（Shapiro-Wilk / Levene / 独立性说明）先于方法选择；规则写死在 `stats_core.py` 并同时报告敏感性对照 | 防止"三组套两样本 t""非正态小样本套参数""换方法凑显著" |
| 规则化方法选择：Student/Welch t、Mann-Whitney；ANOVA/Welch ANOVA/Kruskal-Wallis + Holm 事后；配对 t/Wilcoxon；Pearson(Fisher z)/Spearman(bootstrap)；卡方/Fisher + Cramér's V | 方法由分布与设计决定，不是拍脑袋 |
| 效应量与 CI 必给且 `lower ≤ estimate ≤ upper`：Hedges' g、η²/ω²、ε²、Cohen's dz、rank-biserial、r/ρ/R²、Cramér's V；每列/每组均值 95% CI | 只给 p 值 = 未完成；CI 不当作个体范围 |
| 解释由实际数字生成：区分统计显著与实际意义、不做因果/证明化表述、不显著不说"证明无差异"、写不适用条件与剩余不确定性 | 防止 p 值误读与越界结论 |
| `verify_stats.py` 独立复核：从 `clean_table.csv` 重算行数/哨兵残留/未插补/描述统计/主检验统计量与 p/效应量/CI 自洽/契约覆盖/异常值只标记 | 报告数字与落盘表同源、可复算；不过则降级 `partial` |
| 固定种子 `SEED=20261214`、记录依赖版本（`requirements.txt`）、第二遍复跑逐字节比对（`work/determinism.json`） | "换台机器/重跑就变"的复现问题 |
| 退化场景：空表/无表/损坏 SQLite → `failed` 不造假表；零方差/小样本/单样本组/未识别设计/高缺失 → `partial` 并写明 | 异常有确定处置，不掩盖、不编造 |

### 输入与输出

- 输入：`/input` 下的 `case.json`（`output_contract`）、表（CSV/TSV/XLSX/JSON/SQLite）、可选数据字典（JSON/YAML）、
  任务说明；可用 `--spec` 显式声明设计（模板见 `templates/analysis_spec.template.json`）。
- 输出（`/app/output`）：`clean_table.csv`、`change_log.csv`、`dropped_rows.csv`、`missing_states.csv`、
  `field_profile.csv`、`outlier_flags.csv`、`descriptive_stats.csv`、`assumption_checks.csv`、
  `stats_results.json`、`analysis_report.md`、`usage.md`、`verification.json`、`run_manifest.json`、
  `code/`（本次运行脚本快照）、`result.json`（+ `_contract_report.json` 在 `work/`）。

### 适用与不适用

- **适用**：有表（可选字典）的科研数据描述统计、两组/多组/配对比较、连续变量相关、分类变量列联关联，
  要求效应量、95% CI、可读解释与可复算。
- **不适用**：实验方案设计、样本量估算、论文写作、机器学习预测建模；没有数据不编造。
  仅做统计前的最小清洗，不替代完整数据清洗课题；观察性数据只做关联、不作因果推断。

## 好效果

**说明边界**：平台侧"无 Skill 基线"与 3 个正式案例由 Harbor worker 运行，本机拿不到。
下面是**本地复刻案例**（UCI Concrete 1030 行转写件 + `cases/_faults.json` 注入的哨兵/空白/重复故障 + 字典 +
本地仿写的 `output_contract`）上的同输入对照；**不是平台分数，也不是正式案例结果**。

| 本地评测维度（本地口径） | 无 Skill 基线（按题面失败模式复刻） | 本 Skill（v3） |
|-|-:|-:|
| 实际效果（40） | 15.4 | **40.0** |
| 使用增益（25） | 0（单跑无对照，口径记 0） | **25.0** |
| 创新增益（15） | 4.0 | **15.0** |
| 可靠体验（10） | 2.1 | **10.0** |
| 生态贡献（10） | 0.6 | **10.0** |
| GitHub 附加（5） | 0（本地不计） | 0（链接在提交包 `GITHUB_URL.txt`，按诚实性不放进运行产物） |
| 合计（/105） | 18.41 | **100.0** |

差异来自**产物结构与统计规范**，不是文字量：基线把 `-999` 当真实值、按列均值填补、只删字符串完全相同行、
不做前提检验、只报 Pearson r 与 p 值并写成"证明水泥用量提高抗压强度"；本 Skill 对同一份输入：

- 行数守恒 `1034 = 1005 + 29`，29 行重复全部有 `kept_row + locator`；缺失 14 格按状态登记、**未插补**；
  异常值双条件只标记 65 个（不删/不盖帽）；
- 设计识别为相关分析；Shapiro-Wilk 显示两变量正态性不满足 → 主方法 Spearman ρ=0.4614
  （bootstrap 95% CI [0.4141, 0.5093]，p<0.001），Pearson r=0.4883（Fisher z CI [0.4397, 0.5340]，R²=0.213）
  作为预先规定的敏感性对照；解释区分统计显著与实际意义、不做因果表述；
- 独立复核 12/12、第二遍复跑逐字节一致；脚本自测 **15/15**；
- 泛化烟雾测试 **6/6**（均为本地复刻/合成输入，非平台案例）：Iris 三组+改名嵌套契约、
  Wine 三组（class 为数值 1/2/3）+别名契约、SQLite 只读输入+相关、配对设计、空表→failed、损坏 SQLite→failed。

### 已知局限（如实写）

1. 本地复刻的 `output_contract` 是示意契约；正式契约字段以平台 `/input/case.json` 下发为准，
   本 Skill 靠运行时读取 + 语义/别名/JSON-Schema 解析适配，未在平台正式 3 案例上实测；
2. 平台基线由 Harbor worker 生成，本地基线是按题面点名的失败模式复刻的对照，不等于平台基线；
   本地分只用于防退步与找缺陷，**不预测平台分**；
3. 重复行口径：默认删除清洗后整行完全重复（保留首条），33 题面中"重复记录"要求去重；
   若隐藏案例的重复是独立实验重复，应改用 `--duplicate-policy flag_only`（已在 `uncertainty` 明示）；
4. 异常值只标记不删除，敏感性对照可能显示不稳健，此时解释会明说"需人工复核"；
5. 未做单位换算（统计环节只核对单位后缀是否与字典一致，不一致按 `unit_unknown` 排除并记不确定）；
   未做因果关系推断、样本量计算与多变量回归/混合模型。

## 复现

```bash
python scripts/selftest.py                                        # 15 项夹具自测
python scripts/run_case.py --input /input --work work --out output
python scripts/verify_stats.py --out output --work work
```
