# 字段级质量报告规范

## 1. 必须回答的六个问题

| 问题 | 报告小节 | 数据结构 |
|-|-|-|
| 处理了哪些字段、问题多少？ | 字段级问题清单 | `field_issues.csv` / `field_issues` 数组 |
| 缺失到底分几种？ | 缺失四态分布 | `missing_states.csv` + 计数 |
| 每条规则改了哪些记录？ | 处理动作与影响范围 | `rules.yaml` + `change_log.csv` |
| 删了哪些行、凭什么？ | 重复记录 | `dropped_rows.csv` |
| 数字对不对得上？ | 一致性自检 | `verification_report.json` |
| 还有什么没解决？ | 未解决项与不确定性 | `result.json.uncertainty` |
| 工单每一条都回应了吗？ | 工单逐项核对（5b） | `result.json.workorder_coverage` |
| 下游能不能直接用？ | 下游交接（5c） | `result.json.downstream_handoff` |
| 近似重复/主键冲突有哪些？ | 重复记录与主键冲突（4） | `approx_duplicates.csv` / `primary_key_conflicts.csv` |
| 有没有图表辅助核对？ | 确定性 SVG 概览 | `figures/missing_rate_by_field.svg` |
| 仅观测值的描述统计？ | 描述统计 | `descriptive_stats.csv` / `result.json.descriptive_stats` |

## 2. "同源"的硬要求

报告里的每个数字都必须能由**落盘后的清洗表**重算出来；描述统计只对观测值计算（不插补、不做总体推断）：

```
raw    = 清洗表行数 + dropped_rows 行数
kept   = 清洗表行数
dropped= dropped_rows 行数
缺失率 = 四态记录数 / 该字段行数
```

不允许：
- 报告用清洗过程中的内存值、表用另一遍算（两遍结果可能不同）；
- 报告写"共删除 12 行"而 `dropped_rows.csv` 有 29 行；
- 报告只给自然语言描述，不给可复算的数。

## 3. 一致性自检清单（脚本自动跑）

| 检查 | 判据 |
|-|-|
| `row_conservation` | `raw == kept + dropped` |
| `kept_matches_disk` | 清洗阶段 kept == 落盘重算 kept |
| `empty_cells_consistent` | 表中空单元 == sidecar 三态记录，且逐格对应 |
| `no_imputation` | 标为缺失的格子仍为空（被填值的个数 = 0） |
| `unit_roundtrip` | `checked == passed` |
| `sentinel_cleared` | 表中残留哨兵 = 0 |

任一项失败：`status=partial`，并在 `uncertainty` 里写明是哪一项、差多少。

## 3b. 工单逐项核对的四种状态

| 状态 | 含义 | 处理 |
|-|-|-|
| `covered` | 有对应规则，且本次运行有非空证据（计数 > 0） | 报告里给出证据数 |
| `not_triggered` | 有规则，但本案例数据没触发（如无跨单位单元格） | 如实写"未触发"，不算完成 |
| `unmapped` | 工单提到但管线没有对应规则 | **必须**写进 `uncertainty` |
| `no_evidence` | 声明了规则但产物缺失 | 视为缺陷，先补产物 |

四种状态都不许写成"已完成"糊过去；`not_triggered` 和 `unmapped` 是最容易被评审抓住的地方。

## 4. 报告写作要点

1. **先给结论数**（行数、缺失、改动、异常），再给字段明细。
2. 四态分开列，`真值0` 不计入缺失率。
3. 规则表带 `rationale` 与 `clause`（对应工单 W1–W5），让人知道"为什么这么处理"。
4. 不确定项要写**影响**（影响行数？影响哪个字段？），不能只写"存在不确定性"。
5. 结尾给复现命令与确定性证据（两遍运行逐字节一致）。
