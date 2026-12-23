---
name: research-table-cleaning-audit
description: 科研汇总表清洗与审核技能（数据字典 + 指标单位/QC 规则 + 清洗工单驱动）。当输入是带编码/存储故障的科研表格（CSV/TSV/XLSX 多 sheet/记录型 JSON/SQLite/UTF-16，可能多表），需要区分缺失四态、识别完全/近似重复与主键冲突、可逆单位转换（后缀/表头/单位列）、日期 ISO 归一、按分布标记异常，并产出与结果表逐数一致的字段级质量报告与可复核 result.json 时使用。不插补、不推断总体统计量。
---

# 科研汇总表清洗与审核

面向"公开汇总表转写件 + 数据字典 + 每指标单位/QC 规则 + 显式清洗工单"这一类输入：
把脏表整理成**可直接进下游统计**的干净表，并让每条改动、每个数字都能被别人复核。

## 0. 什么时候用 / 不用

**用**：给了数据字典（字段语义、单位、物理范围、QC 规则）与待清洗表格，要求
"按规则清洗 + 说清改了哪些记录 + 报告数字与结果表对得上 + 可复跑"。

**不用**：
- 统计建模与假设检验 → 本 Skill 只交"可进入统计的清洗后数据"，不做推断。
- 图表美化/出版排版、数据库运维、从原始仪器文件重建实验设计。
- 没有字典也拿不到字段语义 → 先按 Step 1 报告未知字段，不要靠猜填值。

## 1. 运行时事实（每次先确认，别凭记忆）

1. 输入在 `/input`：`case.json`（含 `output_contract`）、`task.md`、以及表/字典/规则/工单等文件。
2. `output_contract` **逐案例变化**，`result.json` 必须覆盖它列出的**全部字段**；
   字段名可能叫 `changes` 也可能叫 `transform_log` —— **不要写死字段名**，用脚本按语义落位。
3. 运行产物写 `/app/output`，中间件写 `/app/work`。提交包只收文本，图/PDF 留在 output 即可。
4. 预算：64 次模型请求 / 900 秒 / 单次响应 16384 tokens。**一条命令跑完**比逐步试错省预算。
5. **脚本位置与调用（照抄即可）**：脚本在**本 SKILL.md 同目录的 `scripts/`**；平台把本 Skill
   安装在 `/skills/weekly-skill`。在评测容器里直接执行固定路径（最稳，不依赖当前目录）：
   ```bash
   python /skills/weekly-skill/scripts/run_case.py --input /input --work /app/work --out /app/output
   ```
   若该路径在本机不存在，先定位本文件所在目录再调用：
   ```bash
   SKILL_DIR="$(dirname "$(find / -maxdepth 4 -name SKILL.md 2>/dev/null | head -1)")"
   python "$SKILL_DIR/scripts/run_case.py" --input /input --work /app/work --out /app/output
   ```
   不要假设 `scripts/` 就在当前工作目录，也不要把 `<...>` 占位符原样运行。

## 2. 硬规则（违反即扣分；编号供自查引用）

- **H1 不插补、不推断**：缺失/非法源值只转状态，绝不填均值/中位数/前值/回归值；
  不做总体统计量推断（均值、置信区间、显著性等都属下游任务）。
- **H2 缺失四态分列**：`未检测(ND)` / `低于检出限(<LOD)` / `录入缺失(blank)` / `真值0`
  是四种状态；`真值0` 是有效观测，不得当缺失。
- **H3 每条改动可回查**：任何被改/被删的单元格或行，都要有 `原值 → 新值 + rule_id + 源文件行号`。
- **H4 单位可逆**：同量纲单位双向换算（质量浓度/质量分数/时间/压力/长度/体积/质量等），
  留 `factor / inverse` 映射并做回滚校验；系数未登记、跨量纲**或目标单位未声明**就**拒绝换算**：
  清洗表**保留数值、去掉后缀**（保证数值列能直接进统计），原值与单位登记进 `unit_mapping.json#refused`
  与 `change_log.csv`，并在 `uncertainty` 说明——不许"看起来差不多"地换，也不许静默丢单位信息。
- **H5 报告与表同源**：质量报告的每个数字都由落盘后的清洗表重算得出，不允许另算一套。
- **H6 不静默丢行**：删除必须是"完全重复整行"或工单明确授权；删除条数、保留依据、
  被删行 locator 全部登记。近似重复与主键冲突**只标记不合并**（见 `approx_duplicates.csv` /
  `primary_key_conflicts.csv`）。表头前说明行与全空行不算数据行，跳过但登记物理行号。
- **H7 异常只标记不改值**：异常判据要与分布匹配（物理上下限 + 分位数/IQR），
  不删除、不盖帽、不改值；每条标记给依据。
- **H8 不确定就写不确定**：判不了的进 `uncertainty`，并把 `status` 降为 `partial`。
- **H9 不改源文件**：只在 `work/` 留副本，输出写 `output/`；源文件哈希入账。

## 3. 步骤

### Step 1 读契约 + 发现输入（必须先做）
```bash
python "$SKILL_DIR/scripts/discover_inputs.py" --input /input --work work
```
- 按**内容**认文件角色（table / dictionary / metric_rules / workorder / case / task / database），
  不依赖文件名；置信度 < 0.4 的文件要人工确认，判错用 `--set table=<文件名>` 覆盖。
- 编码按 BOM→UTF-16 启发→解码质量评分探测（utf-16/utf-8-sig/gb18030/cp1252/latin-1…），
  UTF-16（含无 BOM）与中文编码均可读；编码审计（BOM、替换字符、NUL 字节）写进报告与 manifest。
- 多个表文件都会被识别：主表走完整流程，其余表分别清洗到 `output/tables/<表名>/`（不跨表合并，除非有主键映射依据）。
- 没有单独工单文件时，回退读取 `task.md` 等说明文档中的工单段落。
- 读 `work/01_contract.json`：把契约字段名逐条列出，作为交付清单。
- 字典缺字段语义 → 记入 `uncertainty`，继续做能确定的部分。

### Step 2 字段盘点（先看清再动手）
```bash
python "$SKILL_DIR/scripts/profile_table.py" --table <表> --dictionary <字典> --metric-rules <规则> --work work
```
得到每字段：行数、四态计数、缺失率、写法变体、小数位数分布、越界数、重复组、物理范围、
日期列标记、主键声明。字典/指标规则支持 JSON 与 YAML（无 PyYAML 时内置解析器兜底），
字段名按大小写/下划线/空格归一匹配；指标规则兼容 `metrics` 为映射或列表；字典没写单位时
会从表头括号（如 `conc (mg/L)`）兜底提取已登记单位（不猜）。

### Step 3 清洗（规则外置 + 逐格留痕）
```bash
python "$SKILL_DIR/scripts/clean_pipeline.py" --table <表> --dictionary <字典> \
    --metric-rules <规则> --workorder <工单> --work work --out output
```
产出 `clean_table.csv`、`change_log.csv`、`dropped_rows.csv`、`duplicate_flags.csv`、
`approx_duplicates.csv`、`primary_key_conflicts.csv`、`missing_states.csv`、`outlier_flags.csv`、
`rules.yaml`（R01–R13，含 condition/action/rationale/clause）、`unit_mapping.json`、
`row_index_map.csv`、`work/row_accounting.json`、`work/parsed_inputs.json`。
- R07 单位：同量纲双向换算并回滚校验（来源可为单元格后缀、`12.5 (mg/L)` 括号单位、表头括号、或单测量列的 `unit` 单位列）；拒绝时保留数值、去后缀并登记原件（见 H4）。
- 标识列（`id/code/编号/序号` 或含前导零如 `001`）：只做空白归一，**保留前导零**，不做数值化/单位换算/异常诊断。
- 数值写法：千分位（逗号/空格）、小数逗号、`e` 与 Unicode 科学计数（`1.2×10⁻³`）、`±` 区间不硬解析。
- R12 日期/时间：无歧义格式归一为 ISO 8601（保留原时区、不假设时区）；日/月顺序有歧义则保留原文并登记拒绝。
- R13 近似重复/主键冲突：归一化后相同或主键重复但字段不同，只标记不删不合并。

### Step 4 字段级质量报告（数字从落盘表重算，含工单逐项核对）
```bash
python "$SKILL_DIR/scripts/quality_report.py" --work work --out output --case /input/case.json
```
报告含：输入哈希、字段级问题清单、四态分布、处理动作与影响范围、重复记录与主键冲突、
单位/日期格式转换、**工单逐项核对（5b）**、**下游交接（5c）**、一致性自检、未解决项、复现命令。
同时写 `field_issues.csv`、`descriptive_stats.csv`（仅观测值描述统计，不插补、不做总体推断）、
`figures/missing_rate_by_field.svg`（确定性概览图）。工单条目状态只有四种：
`covered / not_triggered / unmapped / no_evidence`，`unmapped` 一定要进 `uncertainty`，不许用"已完成"糊过去。

### Step 5 独立复核（换个视角再算一遍）
```bash
python "$SKILL_DIR/scripts/verify_cleaning.py" --out output --source <表>
```
不复用上一步结论：哨兵残留、重复残留、行数守恒、**逐条 locator 按源文件物理行号回查原值**、
报告数字一致、单位可逆、无插补。任一项不过 → `status=partial`，不许声称完成。

### Step 6 契约落位 + 交付
```bash
python "$SKILL_DIR/scripts/align_contract.py" --case /input/case.json --values work/values.json \
    --out output/result.json
```
按字段**语义**落位（`transform_log`/`changes` 同槽；统计/图表/代码清单/主键冲突等也有对应槽），
落不上的按类型补默认值并记 `defaulted`，无法解析的记 `unresolved` 且 `status=partial`。
运行说明写 `output/usage.md`（含适用/限制/依赖/维护与失败处置）；`output/run_manifest.json`
记录脚本哈希、Python/平台与输入哈希；`code_manifest` 进 result.json。

### Step 2b 输入是 SQLite 时
```bash
python "$SKILL_DIR/scripts/sqlite_source.py" --db /input/lab.sqlite --work work   # 只读导出，NULL→空
```
`run_case.py` 在找不到 CSV 但发现 `.sqlite/.db` 时会自动走这一步（可用 `--set table=` 覆盖选表）。

### 一步到位（推荐）
```bash
python "$SKILL_DIR/scripts/run_case.py" --input /input --work /app/work --out /app/output
```
串完 Step 1–6，并额外跑**第二遍**做确定性对比（关键产物逐字节比对），结果写进
`verification.json` 与 `result.json` 的 `determinism` 字段。表为空（仅表头）时直接写
`status=failed` 的 result.json，不产出假表。

```bash
python "$SKILL_DIR/scripts/run_case.py" --input /input --duplicate-policy flag_only   # 工单要求保留实验重复时
python "$SKILL_DIR/scripts/run_case.py" --input /input --outlier-iqr-multiplier 3.0   # 只影响标记阈值
python "$SKILL_DIR/scripts/selftest.py"                                              # 交付前跑一遍脚本自测
```

## 4. 脚本

| 脚本 | 作用 | 失败时 |
|-|-|-|
| `discover_inputs.py` | 按内容发现输入与角色，读契约 | 判不准 → 低置信度 + 提示 `--set` |
| `profile_table.py` | 字段级盘点（只读） | 文件损坏 → 报可读部分，状态 partial |
| `clean_pipeline.py` | 规则驱动清洗 + 逐格变更日志 + 近似重复/主键冲突/日期归一 | 规则字段不存在 → 跳过并记 `rule_skipped` |
| `quality_report.py` | 字段级报告 + 自检 + 描述统计/SVG 概览 | 自检不过 → status partial，列差异 |
| `verify_cleaning.py` | 独立复核（外部审计视角） | 退出码 1，明细入 `verification.json` |
| `workorder.py` | 工单逐项核对（条目→类别→规则→证据→状态） | 工单缺失 → 列入不确定项 |
| `sqlite_source.py` | 从 SQLite 只读导出表（NULL→空，原样保留） | 库损坏/无表 → 如实报错 |
| `selftest.py` | 18 个反面/边界夹具自测（单位/去重/编码/表头/空表/近似重复与主键/单位拒绝/日期/说明行空行/YAML 兜底/双向换算/输入发现/表头单位兜底/前导零标识列/UTF-16/Unicode 科学计数/单位列/契约 file_map） | 任一项失败 → 退出码 1 |
| `align_contract.py` | 按契约语义组装 result.json | 字段无法解析 → 记 `unresolved` |
| `run_case.py` | 端到端 + 确定性对比 | 无表 → `status=failed` 且不产出假表 |
| `contract_adapter.py` | 契约发现/归一化（被 align 复用） | 找不到契约 → 只写通用字段并注明 |

## 5. 异常处理（逐条给处置，不许沉默）

| 情况 | 处置 |
|-|-|
| 空表 / 只有表头 | `status=failed`，说明"无可处理数据"，不产出假表 |
| 整列缺失 | 保留列，整列登记缺失态，标注该列当前不可用 |
| 编码乱码 | 逐编码试读（utf-8-sig/utf-8/gb18030/cp1252/latin-1），报实际编码与替换字符数 |
| 表头重复/错位 | 报出重复列名，按位置重命名，记入变更日志 |
| 主键冲突 | 只在完全重复整行时删除并留 locator；近似重复只标记 |
| 单位不明 / 目标单位未声明 | 拒绝换算；清洗表保留数值、去后缀，原值与单位记 `unit_refused` + `change_log`（不静默改尺度） |
| 文件损坏 / 权限不足 | 如实报错 + `status=partial`，说明读到哪一步、缺什么 |
| 依赖缺失（pandas/yaml） | YAML 用内置解析器兜底；缺 pandas 读 xlsx 时如实报 `tool_missing` 并建议降级 CSV |
| UTF-16 / 无 BOM UTF-16 / 乱码 | BOM 优先 + NUL 比例启发 + 解码质量评分；报告写实际编码、替换字符与 NUL 字节数 |
| 前导零编号（`001`） | 标识列按文本保留原写法，不数值化、不进异常统计 |
| 标题/说明行在表头前 | 识别跳过（原文入 manifest/snapshot），locator 仍用源文件物理行号 |
| 全空行 | 跳过并登记行号，不计入 raw |
| 多个表文件 / 多 sheet | 主表走完整流程；其余表分别清洗到 `tables/<表名>/`，在 `additional_tables` 列出，不静默忽略 |

## 6. 交付前自查

- [ ] `output_contract` 的每个字段都在 `result.json` 里，且是真实值（不是类型默认值）
- [ ] `status` 诚实：有未解决项写 `partial`，完全无法处理写 `failed`
- [ ] `change_log.csv` 覆盖所有被改单元格；随机抽 5 条能对上源文件原值
- [ ] `dropped_rows.csv` 每行有 `kept_row_id` + `locator`，行数守恒 `raw = kept + dropped`
- [ ] 质量报告里的原始/保留/删除数与表重算一致（`verification.json` 全 pass）
- [ ] 缺失四态都有计数；没有对缺失值做任何插补
- [ ] 单位换算有 `factor/inverse` 且回滚通过；未登记/未声明目标单位的不换算、保留数值并登记原件
- [ ] `uncertainty` 非空当且仅当确有未决项
- [ ] 工单条目逐项有状态，`unmapped` 已写进 `uncertainty`
- [ ] 近似重复/主键冲突只标记未合并；日期歧义已保留原文并登记拒绝
- [ ] `python /skills/weekly-skill/scripts/selftest.py`（或 `"$SKILL_DIR/scripts/selftest.py"`）18/18 通过
- [ ] 标识列前导零未丢；UTF-16 文件可读；单位列/科学计数写法有记录（若出现）
- [ ] 提交包里没有任何二进制文件（pdf/docx/pptx/png…）

## 7. 最小调用示例（示意，非正式案例结果）

```bash
python "$SKILL_DIR/scripts/run_case.py" --input /input --work /app/work --out /app/output
python "$SKILL_DIR/scripts/verify_cleaning.py" --out output --source /input/Table_3_transcribed.csv
```

示意输出（**示例，不是本次或平台的得分**）：
```json
{"case_id": "<案例ID>", "status": "success",
 "cleaned_table": "clean_table.csv",
 "row_accounting": {"raw": 100, "kept": 96, "dropped": 4, "conserved": true}}
```

细节见 `references/`：输入与契约、缺失四态、单位与精度（含日期）、重复与异常、报告规范、示例；
可直接复用的配置模板见 `templates/`：`data_dictionary.template.json`、`metric_rules.template.yaml`、`workorder.template.md`。
