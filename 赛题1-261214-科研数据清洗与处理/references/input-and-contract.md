# 输入、角色与 output_contract

## 1. 为什么不能写死文件名

平台每个案例的输入文件名不同（例如表可能叫 `Table_3_transcribed.csv`、`data.csv`、
`aggregate_table.xlsx`），字典可能叫 `data_dictionary.json` 或 `dictionary.yaml`，
清洗工单可能单独成文件，也可能写在 `task.md` 里。写死路径 → 换案例即崩。

`discover_inputs.py` 的做法：
1. 遍历输入目录（跳过 `.git`、`__pycache__` 等）；
2. 每个文件记录 `bytes / sha256 / 试读编码`；
3. 按**内容特征**打分判定角色：

| 角色 | 典型特征 |
|-|-|
| `table` | 扩展名 csv/tsv/xlsx/xls + 多行出现同一分隔符（小表也认） |
| `dictionary` | 含 `units`/`physical_bounds`/`字段`/`单位`/`primary_key` 等键 |
| `metric_rules` | 含 `qc_rules`/`fault_tokens`/`precision`/`metrics`/`检出限` |
| `workorder` | 含"工单/任务项/W1/交付/验收" |
| `case` | 文件名 `case.json` |
| `task` | 文件名 `task.md` / `task_zh.md` |
| `database` | 扩展名 sqlite/db |

4. 同一角色多个候选 → 主表取置信度最高/最大者，其余列入 `ambiguous`；`run_case.py` 会把其余表
   分别清洗到 `output/tables/<表名>/` 并在 `additional_tables` 列出（**不默默忽略、不擅自跨表合并**）；
5. `case.json` 里若有 `files` 映射，以映射为准（相对输入目录解析）；
6. 置信度 < 0.4 的文件进 `unknown_files`。

判错时的正确动作：**用 `--set table=<文件名>` 覆盖**，而不是改脚本。

## 2. output_contract 怎么用

- 契约只在 `/input/case.json` 里，`task.md` 通常不含正文；本机也拿不到平台侧的正式案例。
- 契约形态至少有三种：`{"字段": "类型"}`、`{"fields": [...]}`、`[ {"name":..,"type":..} ]`。
  `contract_adapter.py` 负责把三种都归一成 `{字段: {type, required, desc, enum}}`。
- 落位时按**语义**而不是名字：语义槽定义在 `align_contract.py` 的 `SLOTS`。
  例：`changes` / `transform_log` / `modification_log` 都落到 `changes` 槽。
- 落不上时：按类型补默认值 → 记 `defaulted_by_type`（交付前必须替换成真实值）；
  类型未知 → 记 `unresolved` 并把 `status` 降为 `partial`。

## 3. 产物位置约定

| 位置 | 内容 | 说明 |
|-|-|-|
| `/app/work` | 清单、契约、profile、中间件、输入副本 | 不要求提交，但保留可追溯 |
| `/app/output` | 清洗表、规则、变更日志、报告、`result.json` | 运行时产物，二进制可留在此 |
| 提交包 | 只有 `SKILL.md` + 脚本 + 说明（纯文本） | **不得含 pdf/docx/pptx/png** |

## 3b. 结构化输入与表格形态的兼容

- 数据字典/指标规则：JSON 与 YAML 都支持；**没有 PyYAML 时**内置缩进解析器兜底。
- 数据字典写法：顶层 `units` / `physical_bounds`，或 `fields`/`columns` 内逐字段写
  `unit` / `range` / `min` / `max` / `role`；`primary_key` 可顶层声明或字段级标记。
- 表形态：CSV/TSV/XLSX（多 sheet 自动选非空单元格最多的表）/记录型 JSON/SQLite（只读导出，NULL→空）。
- 编码：BOM 优先（UTF-32/UTF-16/UTF-8-SIG）→ 无 BOM UTF-16（NUL 比例启发）→ 按解码质量评分
  （NUL/替换符/C1 控制符）选最优；实际编码、BOM、替换字符与 NUL 字节数写入报告与 manifest。
- 契约写法：`output_contract` 兼容直接映射、`fields`/`properties` 包装、`file_map`+`fields` 组合；
  字段名按大小写/下划线语义槽（`cleaned_table`/`cleaned_dataset`/`transform_log` 等）落位。
- 表头前若有标题/说明行（首行仅 1 个非空单元格、之后出现多列），自动跳过并把原文记入
  `manifest/snapshot`；全空行跳过并登记。数据行 locator 仍用**源文件物理行号**。

## 4. 常见坑

1. **把 `result.json` 字段名写死** → 换案例缺字段，直接判不完整。
2. **只写 `result.json` 不写产物** → 契约里 `figures/cleaned_table` 指向的文件不存在。
3. **用通用字段凑数** → 字段名对上了但值是空壳/占位。
4. **忽略 unknown_files** → 漏读了真正的表或规则文件。
