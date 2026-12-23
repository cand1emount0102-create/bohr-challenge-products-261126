---
name: multistep-research-analysis-ledger
description: 多步骤科研数据分析编排技能。当输入是科研表格、SQLite 库与任务说明，要求从导入、清洗、统计、作图到报告全程可复核、数字可回溯到数据行时使用。产出带状态/输入/规则/结果的步骤记录、数字证据账本、图表代码、分析报告与满足 output_contract 的 result.json。
---

# 多步骤科研数据分析 · 证据账本 Skill

## 0. 定位与边界

**解决什么**：科研人员给的是原始表 + 一句需求，而不是干净的编程题。裸 Agent 常见失败是：只读一半材料、静默丢行、报告数字与结果表不同源、失败后不知道在哪一步断掉。本 Skill 把这条链做成**同一环境内可复跑、逐步留痕、数字可回溯**的流程。

**适用**：CSV/TSV/XLSX 表格、SQLite 数据库，任务含清洗、描述/组间统计、可视化和文字报告中的一段或多段。

**不适用 / 需转人工**：
- 问题定义不清且材料里没有字段字典或可推断语义 → 只做盘点，列 `open_questions`，不要硬猜分析目标。
- 需要因果推断、外部知识补数、把缺失值"推断"成真实观测 → 明确拒绝该动作，保留缺失状态。
- 需要出版级排版或图像美化 → 本 Skill 只保证图与数字同源、可复核。

## 1. 运行时事实（每次执行先确认）

1. 原始输入在 `/input/case.json`，人读任务在 `task.md`，资源清单在 `environment/resources.yaml`。
2. `case.json` 的 `output_contract` **定义 `result.json` 必须出现的字段**，字段名随案例变；每次重新读取，禁止写死。
3. 中间产物放 `/app/work/`；实际结果与可编辑产物放 `/app/output/`。提交包只收文本，运行时二进制图表留在 output，不进提交包。
4. 预算：64 次模型请求 / 900 秒 / 单次响应 16384 tokens。**先落盘可交付的 partial，再逐段改进**，不要等到最后一步才写文件。

## 2. 硬规则（违反即自查失败）

- **H1 契约先行**：Step 1 必须先读 `output_contract`；`result.json` 由适配器按当次契约生成，并保留 `_contract_report.json`。默认值字段必须在交付前换成真实计算值，否则标 `partial`。
- **H2 五段不断链**：导入、清洗、统计、作图、报告五段都要有步骤记录；每段记录 `step_id / status / input / rule / result / evidence`，状态取 `ok / partial / failed / skipped`。
- **H3 数字同源**：报告里的每个统计数字由同一次计算结果回填，并进入 `traceability` 账本：`数字 → step_id → 结果字段 → 源文件与行定位`。禁止手工改写报告数字后再声称可复算。
- **H4 不静默改数**：哨兵/空串/非法值只标缺失不插补；去重保留行号与判定依据；分类标签规范化要记录 `old → new`；行数守恒 `原始 = 保留 + 删除` 必须成立。
- **H5 先检查前提再选方法**：多组比较先报告正态性/方差齐性/样本量，再选参数或非参数方法；同时给效应量与样本量，不只报 p 值。
- **H6 失败就地留痕**：某段失败只把该段标 `failed/partial` 并写清原因，保留已完成段；不得把失败包装成 `success`，不得编造未跑过的检查或未查到的工具输出。
- **H7 图与结论一致**：图上的点数、分组、误差定义、单位必须与统计步骤一致；图注可独立阅读；绘图代码与图一起保存。
- **H8 交付前自检**：行守恒、账本覆盖、契约覆盖、图文件存在、状态一致性五项由 `scripts/verify.py` 实跑，结果落 `verification.json`；任一项不过就把 `status` 降为 `partial`。

## 3. 主流程

### 首选：零参数一键运行
平台容器里 Agent 只需运行一条命令即可跑完全链，不必记路径与参数顺序：

```bash
python scripts/auto_run.py
```

`auto_run.py` 自动定位 `case.json`（优先 `/input/case.json`，其次环境变量 `CASE_JSON`、当前目录）、
从 case 的文件路径推断材料根目录、选 `/app/output` 与 `/app/work`（不可写则退回用户目录），
调用 `pipeline.py` 五段编排，落盘 `result.json` 后打印一行 `DONE` 摘要。
任何失败都写 `status=failed` 的 `result.json` 并打印诊断，不静默退出。
需要精确控制时才用下面带参数的 `pipeline.py`（二者产出同一套产物）。

### Step 1 · 读契约与材料（必须先做）
- 读 `case.json` → 递归定位 `output_contract`（支持 `fields/properties/items/required` 等包装）。
- 读 `task.md`、数据字典（若存在）、资源清单，列出字段语义、单位、QC 规则、主键和未知项。
- **任务意图门控**：从 task.md 抽取意图（清洗/组间比较/相关/回归/作图/报告/数据库查询）与被点名的目标变量、分组列；它们优先于配置 hints 和纯 dtype 推断。
- 记录所有输入文件（含 SQLite 库）的绝对路径、大小与 SHA256 到 `work/01_manifest.json`。
- 未知字段进 `uncertainty`，继续执行能确定的部分。

### Step 2 · 导入与盘点
- 按材料实际编码试读（utf-8-sig → utf-8 → gb18030 → latin-1），记下采用编码与替换字符数。
- 表：行列数、dtype、缺失率、唯一值、疑似主键；库：表名、字段、行数、外键/约束摘要。
- 选分析角色：优先用配置里的 `group_hints / value_hints`，其次按基数与 dtype 推断；记录选择理由到步骤证据。
- 输出 `work/02_profile.json`；空表、整列缺失、类型不符在此步标 `partial` 并继续。

### Step 3 · 规则外置与清洗
- 把规则写成 `work/03_rules.json`：`rule_id / field / condition / action / rationale`；`action ∈ {flag_missing, normalize_text, dedup_keep_first, flag_duplicate, keep_original}`。
- 三类状态分开：`missing_sentinel`（-999 等哨兵）、`blank`（空串/录入缺失）、`true_zero`（真值 0）；低于检出限若有字典依据则另记 `below_lod`。**禁止把它们合并插补**。
- 每行带 `row_id`（数据行号）与 `source_line`（源文件行号）。变更逐条写 `work/04_change_log.csv`。
- 输出 `work/05_clean_table.csv`；删行/保留数量写进步骤结果。窄表（≤3 列）的完全重复只标记不删除，并写 `uncertainty`。

### Step 4 · 统计与前提校验
- 连续变量按组比较：各组 n/均值/标准差；Shapiro-Wilk（各组，n≥3）与 Levene 方差齐性；两组通过前提用 Welch t，否则用 Mann-Whitney；三组及以上通过前提用 ANOVA，否则 Kruskal-Wallis。
- 给效应量（eta² / epsilon² / Cohen's d / rank-biserial）与 95% CI；样本太小时只出描述统计并标 `partial`。
- 无论有无分组列，都对**所有数值列**做描述统计，并给出按 |r| 排序的相关对（含 n 与 Spearman 稳健对照）。
- 任务意图含回归/预测时，跑 OLS（statsmodels 可用则用，否则 numpy 最小二乘并如实标注无 p 值）。
- 相关系数必须附 n 与 CI；样本不足时只给描述统计并标 `partial`。
- SQLite 的材料若带 `qc_limits` 等规则表，单独执行查询并把越界记录及行定位写入 `work/07_sqlite_checks.json`。
- 输出 `work/06_stats.json`，`sources` 指向清洗表与具体行。

### Step 5 · 作图（可复核）
- **首选 `scripts/plot_figure.py`（matplotlib Agg 后端）**：由统计结果生成有标题、y 轴刻度与网格、分组 n、方法/p 值/效应量注释、图例说明的箱线图（无分组时直方图）；同时保存可编辑 SVG 与高分辨率真 PNG（默认 180 dpi）。分组箱线图叠加确定性抖动散点、中位线与均值菱形，全部从 `work/06_stats.json` 与清洗表读取，不在绘图阶段重新做推断。
- **只画真正进入检验的观测**：分组范围取 `comparison.groups` 中 `n >= min_group_n` 的组，数值组名按数值升序；分组为空的行不得画成假类别，少样本组只保留在描述统计与 `excluded_groups` 中。副标题 n、散点数、箱体与参考线同口径：参考线取所绘观测的均值并标 `plotted mean`，全清洗表 `overall` 均值只在统计结果和报告中另报。组数多于 6 时加宽画布并旋转 42° 刻度，组长超过 12 字符时旋转 15° 并增高画布、加大底部留白；出图后核查刻度、轴标题、图例与脚注不重叠，不把标签糊成一团的 PNG 当作合格预览。
- **matplotlib 不可用时自动降级**：pipeline 捕获 `tool_missing` 后调用 `scripts/chart_engine.py`（纯标准库 zlib/struct）生成确定性 SVG + 真 PNG，并在 `uncertainty` 记 `plot_backend`、在 `figure_manifest.json` 记后端和降级原因。不能把降级图说成 matplotlib 产物。
- `output/figure_manifest.json` 记录实际后端、方法、点数、n/统计注释、SVG/PNG 字节数；`output/figure_code.py` 是本次实际生效后端的脚本快照，`pipeline.py` 快照写到 `output/pipeline_snapshot.py`，保证他人可重跑。
- 若 PNG 未产出或过小，补真实预览仍失败则记 `uncertainty=figure_png` 并保留 SVG，不虚构 PNG；PNG 是运行时预览产物，不进 Skill 源码包。

### Step 6 · 报告、账本与交付
- `scripts/build_report.py` 只用 `work/06_stats.json` + 步骤记录生成 `output/analysis_report.md`；正文数字由代码 f-string 回填，不手敲。
- 同一过程生成 `output/traceability.json`：每个数字 → `step_id` → 结果字段 → `source_file#row_id/source_line`；报告末尾附"数字出处"小节。
- 用 `scripts/contract_adapter.py` 对齐真实契约：先精确/别名匹配，再按字段名+description 做语义槽位填充（steps/report/figures/traceability/stats/descriptive/correlation/regression/quality_checks 等），最后按类型安全兜底；写 `/app/output/result.json` 与 `_contract_report.json`，空缺字段如实标注。
- `scripts/verify.py` 跑五项自检 → `output/verification.json`；图件检查通过 `collect_figures` 从当次契约结果的真实字段（如 `figures` 或语义槽位 `figure_paths`）按扩展名收集路径并验证文件存在。最终状态由步骤状态和自检共同决定；任一步 failed/partial 或自检不过，重建契约字段后仍必须写 `partial`，不得被默认值或覆盖写回 `success`。
- 输出清单：`result.json` / `analysis_report.md` / `clean_table.csv` / `figure1.svg` / `figure1.png` / `figure_manifest.json` / `figure_code.py` / `pipeline_snapshot.py` / `steps.json` / `traceability.json` / `verification.json` / `README.md` / `change_log.csv` / `rules.json` / `stats.json` / `sqlite_checks.json`（无库时省略）。`result.json` 只保留契约字段与少量通用元数据，避免同一大对象以多个别名重复。

## 4. 脚本与文件分工

| 文件 | 作用 | 失败时的行为 |
|-|-|-|
| `scripts/pipeline.py` | 五段编排入口，逐段落盘、捕获异常 | 单段失败写 `failed` 步骤，其余段继续；导入失败才终止 |
| `scripts/profile_inputs.py` | 文件盘点、编码探测、角色推断 | 编码全失败 → `failed` 步骤 + `uncertainty` |
| `scripts/clean_table.py` | 规则执行 + 变更日志 + 行数守恒 | 规则字段不存在 → 跳过该条并记 `rule_skipped` |
| `scripts/analyze.py` | 前提校验、统计、效应量与 CI | 样本不足/除零 → 只出描述统计并标 `partial` |
| `scripts/chart_engine.py` | 纯标准库降级后端：确定性生成 SVG + 真 PNG，使用与主后端相同的检验组范围与数值排序 | 仅在 matplotlib 不可用/失败时由 pipeline 调用；PNG 未生成 → 记 `uncertainty`，保留 SVG |
| `scripts/auto_run.py` | 零参数一键入口：自动定位 case/材料/输出并编排 | case 找不到 → 写 `status=failed` 的 result + 诊断 |
| `scripts/plot_figure.py` | **首选** matplotlib 标注图后端，输出 SVG + 高分辨率 PNG，只绘实际检验组并自动适配多组/长标签 | matplotlib 缺失 → 如实记 `tool_missing`，由 chart_engine 兜底 |
| `scripts/build_report.py` | 数字回填报告 + 证据账本 | 账本字段缺失 → 对应句子改为"待核验"，不填猜测数 |
| `scripts/contract_adapter.py` | 动态对齐 output_contract | 契约缺失 → 只写通用字段 + 报告注明 |
| `scripts/verify.py` | 五项交付前自检，图件路径从真实契约字段动态收集 | 任一项不过 → 返回非零，pipeline 将状态降为 partial |

## 5. 异常处理（逐条给动作，不许沉默）

| 情况 | 动作 |
|-|-|
| 空表 / 只有表头 | 导入段 `status=failed`，不造表；其余段标 `skipped` |
| 整列缺失 / 列缺失 | 保留列并标 `unusable`；依赖该列的方法降级为描述统计，写 `uncertainty` |
| 类型不符 / 数值列混入文本 | 逐值记录 `type_mismatch`，只把可解析值纳入统计并报 n 的损失 |
| 编码错误 / 乱码 | 按候选编码试读，记录实际编码与替换字符数；全失败则 `failed` |
| 数据库连接失败 / 权限不足 | 记 `db_error` 与异常类型，跳过库段，不虚构查询结果 |
| 除零 / 零方差 | 相关系数或效应量置 `null`，写 `undefined_reason`，不得写 0 冒充 |
| 单段超时 | 保留已完成段，当前段标 `partial`，先交付已有产物 |

## 6. 交付前自查

- [ ] `output_contract` 的每个字段都在 `result.json` 中且是真实值；`_contract_report.json` 无 `missing`
- [ ] 五段步骤记录齐全，每段有状态、输入、规则、结果、证据
- [ ] 报告每个统计数字都能在 `traceability.json` 找到 step_id 与行定位
- [ ] `原始行数 = 保留 + 删除`；所有 `old → new` 改动在 change_log 里可查
- [ ] 图文件存在且绘图代码与图同源；图注说明 n / 误差 / 单位
- [ ] `status` 诚实：有未解决项就是 `partial`，失败段不写成 success
- [ ] 提交包只有文本，不含 png/pdf/docx/pptx/zip

## 7. 最小调用示例（示意，非平台正式案例结果）

```bash
# 首选：零参数一键运行
python scripts/auto_run.py
# 或带参数精确控制
python scripts/pipeline.py --case /input/case.json --out /app/output --work /app/work \
  --config configs/defaults.yaml --seed 20261214
```

示意 `case.json`：
```json
{"case_id":"demo","files":{"table":"data.csv"},
 "output_contract":{"steps":{"type":"array"},"report":{"type":"string"},
                    "figures":{"type":"array"},"traceability":{"type":"object"}}}
```

示意输出（**示例，不是正式案例结果**）：
```json
{"case_id":"demo","status":"success","steps":[{"step_id":"02_import","status":"ok",
 "input":"data.csv","rule":"按表头映射字段","result":"读入 180 行","evidence":"manifest#data.csv"}],
 "report":"output/analysis_report.md","figures":["output/figure1.svg"],
 "traceability":{"13.0":{"step_id":"04_stats","field":"overall.mean_alcohol",
 "locator":"clean_table.csv#row_0001..row_0178"}}}
```

## 8. 平台出分后的修订（见 `references/feedback_playbook.md`）

网站侧评分与评语回来后：**不改评测器、不猜分、不把分数写进提交文件**。按"评语 → 具体缺口 → 修改哪段 → 重跑哪段证据"的顺序处理：把评语原文存到工作区的 `report/platform_feedback.md`（不进提交包），用 `scripts/feedback.py` 生成修订清单，先在 v(n+1) 副本上改，再用本地复刻案例确认没有退步，最后更新 `SUBMISSION.md` 的"好效果"。细节与常见评语映射见 `references/feedback_playbook.md`。
