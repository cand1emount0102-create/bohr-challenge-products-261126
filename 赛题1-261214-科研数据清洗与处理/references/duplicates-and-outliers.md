# 重复记录与异常值：删什么、标什么

## 1. 重复的三种情况

| 类型 | 判据 | 处置 | 记录 |
|-|-|-|-|
| 完全重复整行 | 逐字段等于既有行（仅归一首尾/连续空白） | 保留首次出现，删其余 | `dropped_rows.csv`：`row_id, kept_row_id, locator, kept_locator` |
| 归一后重复 | 仅大小写/空格/单位写法/数值写法不同，语义相同 | **默认只标记**，不删除 | `uncertainty` + 报告"近似重复"节 |
| 主键重复但字段不同 | 主键相同、其余字段有差异（如不同批次/时间点） | **只能标记**，需工单/人工确认 | 报告列出冲突组 |

为什么默认不删近似重复：`0.5` 与 `.5`、`ND` 与空、`mg/L` 与 `µg/mL` 的差异里，
有的是格式噪声（可删），有的是不同批次（不可删）。没有工单授权就删 = 静默改变科学结论。

删行必须能回答三个问题：
1. **删了几行**（`dropped`）；
2. **为什么是这几行**（`reason` + `rule_id`）；
3. **保留的是哪一行**（`kept_row_id` + `locator`）。

行数守恒：`raw = kept + dropped`。守恒不成立 → 一定有行被静默丢掉。

## 1b. 近似重复与主键冲突（只标记，不合并）

归一化比较键（`canon_cell`）：数值按 Decimal 规范写法并换算到字典单位；缺失按状态归类；
文本去空白/NFKC 后大小写不敏感；日期先归一成 ISO。键相同但原始行不同的行组成**近似重复组**：

- 写入 `approx_duplicates.csv`：`group_id / kept_row_id / row_ids / fields_diff / differences / recommended_action=flag_only`；
- 不删除、不合并（`recommended_action=flag_only`），并进 `uncertainty`（除工单明确授权）。

主键（字典 `primary_key`，或由 `role=id` 字段推断）相同的行若其余字段有差异 → **主键冲突组**，
写入 `primary_key_conflicts.csv`（含 `key_value / row_ids / differing_fields`），只标记待人工确认。

## 2. 异常值：标记而不是清洗

异常值可能是真实高值（长尾分布、极端工况），也可能是加样失误。
**在清洗阶段删除异常值，等于替下游决定科学结论**，因此本 Skill 只标记：

| 判据 | 何时用 | 记录 |
|-|-|-|
| 物理上下限（字典 `physical_bounds` / 指标规则 `bounds`） | 硬边界，越界必然有问题 | `reason=out_of_physical_bounds` + `bounds` |
| Tukey 远端点 `Q1-3·IQR` / `Q3+3·IQR` | 分布未知、右偏、零膨胀时比"均值±3σ"稳 | `reason=far_out_of_distribution` + `fence` + `recommended_action=keep_flag` |
| 越界项建议动作 | 可能是录入/加样错误，保留原值待核 | `recommended_action=verify_source` |
| ID/分类角色列 | 不做数值异常诊断（`role=id/...`） | 不产生异常标记 |

为什么不用"均值 ± 3σ"：科研指标常常右偏（强度、龄期、浓度），
均值与标准差都被长尾拉动，会同时"漏掉真异常"和"标出一片正常高值"。
IQR 只依赖分位数，对偏态更稳；判据写进报告，才算"判据与分布匹配"。

零膨胀字段（例如某组分 45% 的样本为 0）要单独说明：
这类字段的 0 是结构性取值，不是异常，也不是缺失。

## 3. 自检

1. 清洗表内完全重复行数 = 0；
2. `dropped_rows.csv` 条数 + 清洗表行数 = 源表行数；
3. 每条异常标记都有 `reason` + 判据值（`bounds` 或 `fence`）；
4. 清洗表中被标记的异常值**原值未被改动**（对比 change_log 可验证）。
