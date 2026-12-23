# 使用与方法说明

## 适用
- 输入：`case.json`（含材料路径与当次 `output_contract`）、`task.md`、可选数据字典/QC 规则、CSV/TSV/XLSX 表格、可选 SQLite 库。
- 任务：导入 → 清洗 → 统计 → 作图 → 报告中的一段或多段；要求结果可复核、数字能回到数据行。
- 不适用：无材料的纯问答；需要外部知识补数或因果推断；把缺失值推断成真实观测；出版级排版。

## 依赖与安装
- Python 3.12+（实测 3.13）；统计必需 `pandas`、`numpy`、`scipy`、`pyyaml`；绘图首选 `matplotlib`（Agg backend，DejaVu Sans 字体，默认 180 dpi）。
- 无需要联网的组件。matplotlib 缺失/失败时 `plot_figure.py` 返回 `tool_missing`，pipeline 自动改用纯标准库 `chart_engine.py` 生成 SVG+真 PNG，并在 `uncertainty` 与 `figure_manifest.json` 如实记录降级原因，不声称用了不存在的后端。
- 所有相对路径用 `pathlib` / `os.path` 解析，不写死盘符；容器内路径为 `/input`、`/app/work`、`/app/output`。

## 完整调用步骤
```bash
# 容器内
python scripts/pipeline.py --case /input/case.json --out /app/output --work /app/work \
  --config configs/defaults.yaml --seed 20261214

# 单项脚本（调试用，不替代主入口）
python scripts/profile_inputs.py ...   # 若直接调用，请用 pipeline.py 的 import 方式；此模块被主入口调用
python scripts/verify.py --output /app/output --work /app/work
python scripts/feedback.py --feedback /app/work/feedback.md --out /app/work/feedback_plan.md
```
`--data-root` 只在本地复刻、材料的相对路径不是相对 `case.json` 时需要。

## 输入输出解释
- `result.json`：字段由**当次** `case.json` 的 `output_contract` 决定；`_contract_report.json` 记录哪些字段由真实值填充、哪些按类型补默认值（defaulted_by_type 必须在交付前换成真实值，否则状态 partial）。
- `steps.json`：五段步骤记录，字段 `step_id / stage / status / input / rule / result / evidence`；状态为 `ok / partial / failed / skipped`。
- `traceability.json`：账本，键是报告里出现的数字，值含 `step_id / field / source_file / locator / row_ids`。
- `analysis_report.md`：正文数字只由 `scripts/build_report.py` 从统计结果回填。
- `clean_table.csv`：带 `_row_id`（数据行号）与 `_source_line`（源文件行号）两列，便于回到原始行。
- `change_log.csv`：`row_id / source_line / field / old_value / new_value / rule_id / action / rationale`。
- `stats.json`：前提校验、方法选择、效应量、CI、分组描述与行定位。
- `verification.json`：契约/行守恒/账本/图文件/状态一致五项自检。

## 关键方法与判断规则
1. 字段角色：先看配置 `analysis.group_hints / value_hints`，再看基数与 dtype；选择理由写进步骤证据。
2. 缺失四态：哨兵（-999 等）→ `missing_sentinel`；空串/录入缺失 → `blank`；真值 0 保留；低于检出限只有数据字典明示时才单列。任何一类都不插补。
3. 重复：业务列完全相同的行；宽表（默认 ≥4 列）保留首行并记录被删行号；窄表只标记不删除，因为可能是真实重复观测。
4. 统计前提：Shapiro-Wilk（各组 n≥3、零方差记为 undefined）、Levene（中位数中心）；两组 Welch t / Mann-Whitney，多组 ANOVA / Kruskal-Wallis；同时报效应量与 n。
5. 图与报告同源：图注的 n、p、误差定义都从 `stats.json` 取；绘图代码快照为 `figure_code.py`。

## 最小示例（示意，非平台正式案例结果）
输入（示意）：
```json
{"case_id":"demo","files":{"table":"data.csv","db":"lab.sqlite"},
 "output_contract":{"steps":{"type":"array"},"report":{"type":"string"},
                    "figures":{"type":"array"},"traceability":{"type":"object"}}}
```
调用（示意）：`python scripts/pipeline.py --case demo_case.json --out /app/output --work /app/work`
示意输出：`result.json` 中 `status="success"`、`steps` 五条、`figures=["figure1.svg"]`、`traceability` 里 `{"13.0":{"step_id":"04_stats","field":"overall.mean"}}`。
**以上字段与数值都是示意，不代表任何平台案例的真实结果。**

## 异常处理（按现象查动作）
| 现象 | 动作 |
|-|-|
| 空表 / 只有表头 | 导入 failed，不造数据；报告写明无可用观测 |
| 列缺失 | 保留列标 unusable；依赖它的检验降级为描述统计 |
| 类型不符 | 逐格记 `type_mismatch`，可解析值才进统计并报 n 的损失 |
| 编码错误 / 乱码 | 逐编码试读并记实际编码；全失败标 failed |
| 数据库连接失败 / 权限不足 | 记 `db_error` 与异常类型，跳过库段，不虚构查询 |
| 除零 / 零方差 | 统计量置 null 并写 `undefined_reason`，不写 0 冒充 |
| 单段超时 | 已完成段先落盘，当前段标 partial |

## 边界与维护
- 不推断缺失值、不补造科学数据、不宣称未实际运行的检查。
- 规则阈值（哨兵、去重最小列宽、alpha、字体、预算）集中在 `configs/defaults.yaml`；修改配置后重跑即可，不必改脚本。
- 平台评语回来后按 `feedback_playbook.md` 处理：复制新版本 → 定点修改 → 本地复刻复跑 → 更新 SUBMISSION.md 的"好效果"，分数和评语原文不进入提交包。

## v4 增强（2026-12-20，按平台评语方向）
- **任务意图门控**：`profile_inputs.py` 会查找 task.md/task_zh.md/task_Qn.md，抽取意图（清洗/比较/相关/回归/作图/报告/数据库）与被点名的目标变量、分组列；点名字段优先于 hints 与 dtype 推断。
- **配置自定位**：从 `/app/work` 等任意目录启动时，找不到 `--config` 会自动回退到 Skill 自带 `configs/defaults.yaml`。
- **覆盖度提升**：`stats.json` 新增 `descriptive_all`（所有数值列）、`correlation_pairs`（按 |r| 排序）、按需 `regression`（OLS / numpy 最小二乘）、`data_driven_summary`。
- **图组**：除 SVG 主图外生成 PNG 预览与 `figure_manifest.json`；二进制只在 `/app/output`。
- **语义契约填充**：`contract_adapter.py` 按字段名与 description 关键词把真实产物填进契约槽位（steps/report/figures/traceability/stats/descriptive/correlation/regression/quality_checks 等），`_contract_report.json` 会列出 `semantic_filled`。

## v6 增强（2026-12-23）
- **首选标注图**：`plot_figure.py` 以 matplotlib 生成箱线图（IQR、中位线、均值菱形、确定性抖动散点、所绘观测的均值参考线）或直方图（均值/中位数线），带标题、字段名轴标目、分组 n、统计方法/p 值/效应量说明与图例文字；同时保存可编辑 SVG 与高分辨率 PNG。参考线图例写 `plotted mean`，不把全表均值误当成图中样本均值。
- **分组与版式**：分组图只画 `comparison.groups` 中 n≥`min_group_n` 且真正进入检验的组，数值组名按数值排序；分组为空的行只进入有定义的总体描述，n 不足组只做描述统计。13 组的 Concrete 最终图有 995 个散点，副标题 n=995，报告另列整体描述 n=1005。组多时自动加宽并旋转 42° 的刻度，长组名旋转 15° 并增高画布、加大底部留白，避免轴标题压住脚注；降级 `chart_engine.py` 使用同一分组范围与排序。
- **降级透明**：无 matplotlib 的本地环境自动落到 `chart_engine.py`，图和 PNG 仍真实可看；manifest 写明 backend/method/fallback_reason。
- **结果精简**：`result.json` 不再把 stats/traceability 以十余个别名重复展开，仅保留契约字段与 summary/source/uncertainty/changes/quality_checks 等通用元数据；完整中间结果在同目录独立 JSON 中。自定义契约的图字段如 `figure_paths` 也能被 `verify.py` 的 `collect_figures` 和 `auto_run` 摘要识别；最终 `status` 由步骤和自检共同决定，重建契约字段不会覆盖失败状态。
- **检验 n 可审计**：`stats.json` 的 `comparison.n_total` 是实际进入检验的观测数（Concrete 995），`n_input` 是有效分组输入数（997），`excluded_groups` 列少样本组（`["1.0"]`），报告、副标题与图形同源。
