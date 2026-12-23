# 作图前的数据口径（缺失两态 / 重复 / 类别归一 / 异常只标记）

> 对应 `scripts/prepare_data.py`。目标不是"把数据洗得最干净"，而是**让进入图件的每个数字都有可回查的口径**。
> 硬约束：不插补、不把哨兵当真实值、不删除/盖帽异常值、不编造单位；所有改动逐格/逐行留 locator。

## 1. 字段类型推断

- 非空值中 ≥85% 能被解析为数值（支持千分位逗号、科学计数法、前后空白、Unicode 负号）→ `numeric`；
- 否则 ≥85% 可解析为无歧义日期格式（ISO 8601 扩展 / `YYYY-MM-DD` / `YYYY/MM/DD` 等）→ `datetime`；
- 否则 `categorical`；整列为空 → `empty`（不进入图型候选）。
- 数据字典声明优先（`type: categorical/continuous/date`）；声明 `categorical` 且有 `categories` 的整数列按分类处理。

## 2. 缺失两态（不做四态细分，因为作图表的缺失来源只有两类可观测证据）

| 状态 | 判定 | 处置 | 记账 |
|-|-|-|-|
| `blank` | 空串、`NA/N/A/NaN/null/none/-/—` 等 | 保持为空，按变量成对排除，**不插补** | `missing_report.csv`（row_id/locator/field/state/raw_value） |
| `sentinel` | 数值解析后落在 `{-999, -9999, 9999, -1e9}` | 判缺失（通常超出物理范围），不作真实值参与统计/作图 | 同上，state=sentinel；图中该点不出现 |

为什么不做"均值填补"：填补会把"未测"变成伪观测，直接改变均值/方差/检验 p 值与图形分布；题目要求口径可复核，
而不是让图"看起来完整"。缺失排除后每个面板的 n 会减少，标题与图注逐面板标注 n 与排除数，统计按实际 n 重算。

## 3. 分类标签归一（只改写法，不改语义）

- 只对低/中基数分类列（去空白后唯一值数 ≤ min(80, max(30, 0.6×非空数))）执行；高基数列（ID/自由文本）跳过并记 notes。
- 去首尾空白、压缩内部连续空白；
- 大小写不一致按折叠后映射：若字典 `categories` 有标准写法则用之，否则取该折叠组内出现次数最多的写法（并列取字典序最小，保证确定性）；
- 每一格变化写 `change_log.csv`：`row_id, locator, field, old, new, rule_id=R03_normalize_category, reason`；
- 归一后的类别计数应恢复字典标准类别（例如全大写/带空白的物种名回到标准名）。

## 4. 完全重复整行

- 判定：归一化后的整行逐列同值（数值按 `%.10g` 比较，日期按 ISO，缺失按同一占位）。
- 口径优先级：
  1. `--keep-duplicates` 命令行显式指定 → `flag_only`（只写 `duplicate_flags.csv`，不删）；
  2. 数据字典/材料 `qc_rules` 明确"去重/保留首次/drop duplicate/keep first/保留一条" → `drop_exact_keep_first`；
  3. 材料明确"仅标记/保留全部/flag only" → `flag_only`；
  4. 材料未声明：宽表（≥4 列）默认 `drop_exact_keep_first`；窄表（≤3 列）默认 `flag_only`
     （2–3 列频数表/长表里完全相同的行可能是真实重复观测，误删会改变 n）。
- 删除时保留首次出现（最小行号/rowid），被删行写 `dropped_rows.csv`（kept/dropped 的 row_id 与 locator）；
  两种口径都会把重复组数、删除数、采用的策略与来源写入 `prepare_report.json`、`caption.md` 的样本量段与 `result.json.uncertainty`。
- 行数守恒：`raw_rows = kept_analysis_rows + dropped_duplicates`（`verify_figure.py` 复核）。

## 5. 异常值

- 数值列按 Tukey IQR 规则统计离群个数（`< Q1-1.5×IQR` 或 `> Q3+1.5×IQR`），写入字段 profile 的 `outlier_count_iqr`；
- **只标记不删除、不盖帽、不改值**：离群点可能是真实极端观测；
- 在箱线图中以须线外的散点原样显示（`showfliers=False` 但全观测散点覆盖所有点，不重复绘制），
  图注说明"超过须线的点保留显示、未删除未盖帽"。

## 6. 单位来源与诚实标注

- 单位来自数据字典 `units`/字段 `unit`、表头括号中明确单位（`table_header`）或任务材料（`task_text`）；长表头额外对齐字典字段名并取表头前缀为显示名；图内轴标目写作 `Label (unit)`；
- 材料未声明单位的数值字段：轴标目写 `Label (unit: not specified in source)`，`plan.uncertainty` 增加
  "字段 X 未声明单位，不编造单位"，图注同样写明；绝不凭数据集印象补 `cm/MPa`。
- 日期/时间轴不强制单位后缀（轴标目用字典标签，如 `Date`）；归一只保留无歧义 ISO 格式，不猜测时区。

## 7. 输入形态支持

| 形态 | 读取方式 | 备注 |
|-|-|-|
| CSV / TSV / TXT / `.data` / `.dat` | 自动编码（utf-8-sig→utf-8→gb18030→latin-1）与分隔符（`, \t ; |`）；表头前序言/`#` 注释行跳过并记 preamble；首行 ≥60% 单元格可解析为数值 → 判无表头（`.data`），列名 `column_1..N`、首行作为数据 | 跳过空行/注释行但 locator 用物理行号 `L<n>`；无表头与表头-字典对齐写入 `prepare_report.schema_harmonization` |
| XLSX / XLS | openpyxl/pandas，多 sheet 选行数最多者 | locator `Sheet!R<n>` |
| SQLite | 只读 URI，列出所有表，按任务点名或 行数×min(列数,12) 选表 | locator `table::row<n>`，NULL→空串按 blank 缺失 |
| 记录型 JSON | list[dict] 或 `{"records"/"rows"/"data"/"items": [...]}` | locator `rec<n>` |
