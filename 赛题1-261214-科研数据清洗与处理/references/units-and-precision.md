# 单位、写法与精度：可逆转换

## 1. 三类"格式故障"

| 类别 | 例子 | 风险 | 处置 |
|-|-|-|-|
| 数值写法 | `1,234.5`、`1 234,5`、`1.2e3`、`−0.5`（U+2212） | 被当文本 → 整列 dtype 变 object | 解析成 Decimal，输出纯十进制文本 |
| 单位后缀 | `12.5 mg/L`、`3 µg/mL` | 同一字段两种量纲混排 | 数值与单位分离，按映射换算或拒绝 |
| 空白/全角 | `" 212.52 "`、`１２３`（全角） | 同一取值被当成两个类别 | NFKC + 去首尾空白 + 压缩内部空白 |

## 2. 可逆换算

每条换算都要能"乘回去"：

```
new = old × factor      old' = new × inverse      inverse = 1 / factor
```

- 系数未登记 → **拒绝换算**，保留原值，登记 `unit_refused`（附 `src_unit/dst_unit/reason`）。
- 跨量纲（如 `%` ↔ `mg/L`）没有密度/摩尔质量就无法换算 → 一律拒绝，不猜。
- 精度：保留源小数位（`Decimal` 承载），换算后按源小数位量化；不做"看起来更整齐"的四舍五入。
- 输出：`unit_mapping.json`

```json
{"conversions": [{"row_id": 12, "field": "conc", "src_unit": "µg/mL", "dst_unit": "mg/L",
                  "factor": "1", "inverse": "1", "old": "3.2", "new": "3.2"}],
 "roundtrip": {"checked": 1, "passed": 1, "max_abs_error": 0.0},
 "refused": []}
```

## 3. 已登记的系数（摘录，见 `cleanlib.UNIT_FACTORS`）

| 源 → 目标 | 系数 | 备注 |
|-|-|-|
| `µg/mL` → `mg/L` | 1 | 1 µg/mL = 1 mg/L |
| `ng/mL` → `mg/L` | 0.001 | |
| `g/L` → `mg/L` | 1000 | |
| `kg/m3` → `mg/L` | 1000 | 1 kg/m³ = 1 g/L = 1000 mg/L（**易错，注意别写成 1**） |
| `kPa` → `MPa` | 0.001 | |
| `h` → `day` | 1/24 | 时间单位不要用整数除 |

> 反例警戒：把 `kg/m³` 当 `g/L`（系数 1）会让结果差 1000 倍，且表面数字"很正常"。
> 所以系数表必须显式登记 + 回滚校验，不能靠记忆。

## 4. 自检

1. `roundtrip.checked == roundtrip.passed`；
2. 每条 `factor × inverse ≈ 1`（容差 1e-9）；
3. 换算后不出现科学计数法（`1.2e3` → `1200`）；
4. 未换算的单元格保持原值并在 `refused`/`uncertainty` 中留痕。
