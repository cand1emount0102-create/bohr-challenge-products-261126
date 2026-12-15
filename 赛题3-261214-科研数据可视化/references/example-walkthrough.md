# 示例走查（合成数据 · 示意，非平台正式案例）

> 以下演示 Skill 在一种合成数据上的完整调用与产物结构，便于核对接口与文件清单。
> **所有数字均为合成夹具结果，仅作示意；不是平台固定案例，也不代表任何平台得分。**

## 1. 合成输入（2 组 × 3 指标，含 1 处空串、1 处 -999、1 行重复、1 处大小写/空白）

`/input/`：
```
case.json          {"case_id":"demo-viz", "files":{"table":"measure.csv","dictionary":"dictionary.json"},
                    "output_contract":{"charts":"array","plot_code":"string","figure_caption":"string","visual_encoding":"object"}}
task.md            "比较 Control 与 Treated 两组在 length_um、mass_mg 上的分布差异，标注单位与样本量。"
measure.csv        length_um,mass_mg,group   （60 行，含 "" 与 -999 故障与 1 行尾部重复）
dictionary.json    fields: length_um(unit=um), mass_mg(unit=mg), group(categories=[Control,Treated]);
                   qc_rules: 完全相同整行保留首次出现（去重）
```

## 2. 调用

```bash
SKILL_DIR="/skills/weekly-skill"
python "$SKILL_DIR/scripts/run_case.py" --input /input --work work --out output
```

内部实际执行（也可逐步手工跑）：
1. `discover_inputs.py`：契约 4 字段（charts/plot_code/figure_caption/visual_encoding），主表 61 行×3 列，字典 3 字段 2 单位；
2. `prepare_data.py`：空串→blank、-999→sentinel 判缺失不插补；`" control "`→`Control` 记入 change_log；重复 1 行按字典口径去重记 dropped_rows；
3. `plan_chart.py`：连续指标 × 2 组 → `box_strip`，2 面板（length_um、mass_mg），图幅 170×78 mm，输出推荐理由与被拒图型（饼图/均值柱/双轴/3D）；
4. `compute_stats.py`：每组 n/中位数/IQR + Shapiro-Wilk/Levene → 自动选择 Welch t 或 Mann-Whitney U（两面板各自判断），写 stats.json；
5. `render_figures.py`：SVG 文字层（`svg.fonttype=none`）+ PNG 300 dpi + PDF 字体嵌入；Okabe-Ito 配色 + 形状/散点冗余；
6. `make_caption.py`：caption.md（n、箱线/须线定义、检验 p、单位、清洗口径）、encoding.json、chart_selection.json、统计 CSV、data_prep_report.md、usage.md；
7. `align_contract.py`：把 figures/code/caption/encoding 按语义写入 `charts/plot_code/figure_caption/visual_encoding` 四个字段（+ case_id/status/sources/uncertainty/changes/artifacts）；
8. `verify_figure.py`：独立重算 + SVG 文字层 + 导出规格 + 可及性 + 契约 + 逐字节重跑 → `verification.json` 9/9。

## 3. 示意产物（目录结构与字段名，值为示意）

```
output/
├── result.json          {"case_id":"demo-viz","status":"success",
│                         "charts":["figures/fig1.svg","figures/fig1.png","figures/fig1.pdf"],
│                         "plot_code":"code/render_figures.py","figure_caption":"caption.md",
│                         "visual_encoding":{"position":{...},"color":{...},"shape":{...},"facet":{...},
│                                             "error_bar":{"type":"box_and_whisker",...},"位置":{...},...},
│                         "uncertainty":[...],"changes":[...],"sources":[...]}
├── figures/fig1.svg | fig1.png | fig1.pdf
├── caption.md          独立图注（含每组 n、箱线定义、检验 p、单位、清洗口径）
├── encoding.json       通道→字段映射（含中文镜像）
├── chart_selection.json 推荐理由 + 被拒图型原因
├── stats/summary_stats.csv | hypothesis_tests.csv | pairwise_tests.csv | summary_stats.json
├── data/plot_data.csv | change_log.csv | dropped_rows.csv | missing_report.csv | duplicate_flags.csv
├── code/render_figures.py | theme.py | plot_plan.json
├── data_prep_report.md  usage.md  figure_meta.json  verification.json  _contract_report.json
```

## 4. 常见改法（覆盖自动计划）

任务要求"单栏、600 dpi、只画 length_um"时写 `work/my_plan.json`：
```json
{"chart_type": "box_strip", "x": "group", "y": ["length_um"],
 "title": "Length by group", "figure": {"width_mm": 89}, "export": {"png_dpi": 600}}
```
然后：
```bash
python "$SKILL_DIR/scripts/run_case.py" --input /input --work work --out output --plan work/my_plan.json
```

## 5. 不适用与边界

- 本示例为合成数据，不代表平台案例的真实分布或金标准；
- 真实实验重复（同值允许重复观测）场景用 `--keep-duplicates` 只标记不去重；
- 没有数值字段的任务会 `failed` 并说明原因，不输出假图。
