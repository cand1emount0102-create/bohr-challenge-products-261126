# 最小调用示例（合成数据，**示例输出**，非正式结果）

> 本目录仅用于演示接口与完整使用流程：`input/` 是 12 行合成小表（2 个缺失格：哨兵 `-999` 与 `NA`）+
> 数据字典 + 研究问题 + 示意 `output_contract`。**不是**任何正式案例，结果数字不得当作平台答案或得分。

## 调用

```bash
SKILL_DIR="<SKILL.md 所在目录，通常 /skills/weekly-skill>"
python "$SKILL_DIR/scripts/run_case.py" --input "$SKILL_DIR/examples/input" \
    --work /app/work --out /app/output
# 可选：独立复核（run_case 已内置调用；单独跑时用）
python "$SKILL_DIR/scripts/verify_stats.py" --out /app/output --work /app/work
```

## 预期看到的流程

1. `case.json` 的 `output_contract` 6 个字段被读取并按语义落位（无字段写死）；
2. 清洗：`value` 列 2 个缺失格登记为 `sentinel`/`blank`（未插补），行数守恒 12 = 12 + 0；
3. 设计识别为两组独立比较（`group` × `value`）；Shapiro/Levene → Student t；
4. 效应量 Hedges' g + 95% CI、均值差 95% CI、可读解释（含不适用条件与剩余不确定性）；
5. 独立复核 14/14、第二遍复跑逐字节一致；
6. 输出 `result.json`（~38KB，可读优先：审计数组有上限与 `*_total/*_file` 指针）+ 其余审计/图表文件。

## 示例输出摘录（`expected_result_excerpt.json`，实际运行得到）

```json
{
  "case_id": "example-synthetic-two-group",
  "status": "success",
  "method": {"design": "two_group", "test_name": "student_t"},
  "effect_size": {"type": "hedges_g", "value": 5.232577414869733,
                  "ci_lower": 2.681, "ci_upper": 7.785},
  "confidence_interval": {"estimate": 3.06, "lower": 2.2896, "upper": 3.8304, "level": 0.95},
  "evidence_index": [{"topic": "缺失值", "handled": "yes", "evidence": ["missing_states.csv", "..."]}],
  "ci_test_consistency": {"applies": true, "p_value": 1.63e-05,
                          "ci_lower": 2.2896, "ci_upper": 3.8304, "consistent": true},
  "changes_total": 2
}
```

> 以上数值来自合成示例，仅说明字段与接口；完整字段见 `expected_result_excerpt.json`。
> 注意：该示例效应量很大是因为合成数据刻意把两组均值拉开，不代表真实研究结论。
