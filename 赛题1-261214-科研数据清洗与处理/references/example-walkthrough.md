# 最小示例（示意，非正式案例结果）

> 下面用一个 6 行 3 列的假数据说明接口与产物形态。
> 数字都是示意值，**不是任何正式案例或平台评分结果**。

## 1. 输入

`Table_demo.csv`
```
sample,conc,age
S1,12.5 mg/L,28
S2, 13.0 ,28
S3,-999,56
S4,,56
S5,14.2,56
S5,14.2,56
```

`data_dictionary.json`（节选）
```json
{"units": {"conc": "mg/L", "age": "day"},
 "physical_bounds": {"conc": [0, 500], "age": [1, 400]},
 "qc_rules": [{"rule": "sentinel_-999_is_missing"}]}
```

`metric_rules.yaml`（节选）
```yaml
fault_tokens:
  sentinel: ["-999"]
  blank:    ["", "NA"]
  nd:       ["ND"]
  lod:      ["<LOD"]
```

## 2. 运行

```bash
python scripts/run_case.py --input /input --work work --out output
```

## 3. 期望产物

`clean_table.csv`
```
sample,conc,age
S1,12.5,28
S2,13.0,28
S3,,56
S4,,56
S5,14.2,56
```

`change_log.csv`（节选，**脚本实测输出**）
```
row_id,field,old,new,rule_id,action,locator,note
1,conc,12.5 mg/L,12.5,R06,canonicalize_number,Table_demo.csv#L2#conc,去除单位后缀 mg/L（与字典声明一致）
2,conc, 13.0 ,13.0,R06,canonicalize_number,Table_demo.csv#L3#conc,写法归一（保留小数位）
3,conc,-999,,R03,set_missing,Table_demo.csv#L4#conc,状态=ND；未插补
```

`missing_states.csv`（只有真出问题才登记，分类字段的编号文本不算状态）
```
row_id,field,state,raw_value,kept_value,rule_id
3,conc,ND,-999,,R03
4,conc,blank,,,R11
```

`dropped_rows.csv`
```
row_id,kept_row_id,locator,kept_locator,reason,rule_id
6,5,Table_demo.csv#L7,Table_demo.csv#L6,duplicate_exact_row,R01
```

`row_accounting`：`{"raw": 6, "kept": 5, "dropped": 1, "conserved": true}`

`result.json`（字段名以该案例 `output_contract` 为准）
```json
{"case_id": "<案例ID>", "status": "success",
 "cleaned_table": "clean_table.csv",
 "quality_report": "quality_report.md",
 "transform_log": [ ... ], "field_issues": [ ... ],
 "row_accounting": {"raw": 6, "kept": 5, "dropped": 1, "conserved": true},
 "unit_mapping": {...}}
```

## 4. 这个示例想说明什么

1. `12.5 mg/L` 与 ` 13.0 ` 属于**格式**问题，不是缺失 → 归一后保留精度。
2. `-999` 属于**哨兵** → 置空 + `ND`，不进统计。
3. 空串属于**录入缺失** → 保持空，单独登记（与 `ND` 分开）。
4. 完全重复的第 6 行 → 删除并指出保留的是第 5 行。
5. 行数守恒 6 = 5 + 1；报告里的这三个数必须与表一致。
6. 若还有"单位写法不同但语义相同"的近似重复行，只进 `approx_duplicates.csv` 标记，不删除；
   日/月顺序有歧义的日期保留原文并登记拒绝（不猜）。
