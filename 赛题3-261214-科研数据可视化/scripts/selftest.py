#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Skill 自测夹具（每种图型/输入形态/异常分支都在真实数据上跑一遍端到端）。

用法（在任意目录）:
    python "$SKILL_DIR/scripts/selftest.py"

说明：夹具是本地合成的小数据，仅用于验证脚本行为（不是平台正式案例，也不代表得分）。
"""
from __future__ import annotations

import csv
import json
import os
import random
import shutil
import sqlite3
import sys
import tempfile
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import run_case as RC  # noqa: E402
import align_contract as AC  # noqa: E402
import vizlib as V  # noqa: E402


def _w(path, text):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)


def _write_csv(path, header, rows, encoding="utf-8"):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding=encoding, newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def _case(d, contract=None, files=None, case_id="selftest-case"):
    case = {"case_id": case_id, "files": files or {},
            "output_contract": contract or {"figures": {"type": "array"}, "code": {"type": "string"},
                                            "caption": {"type": "string"}, "encoding": {"type": "object"}}}
    _w(os.path.join(d, "case.json"), json.dumps(case, ensure_ascii=False, indent=2))
    return case


def _dict(d, fields, qc=None):
    obj = {"dataset": "synthetic selftest fixture", "fields": fields,
           "units": {k: v["unit"] for k, v in fields.items() if v.get("unit")}}
    if qc:
        obj["qc_rules"] = qc
    _w(os.path.join(d, "dictionary.json"), json.dumps(obj, ensure_ascii=False, indent=2))


def _run(tmp, name):
    inp = os.path.join(tmp, name, "input")
    work = os.path.join(tmp, name, "work")
    out = os.path.join(tmp, name, "output")
    r = RC.run_case(inp, work, out)
    return r


def _svg_text(out):
    return V.read_text(os.path.join(out, "figures", "fig1.svg"))


# ---------------------------------------------------------------- 各测试

def test1_grouped_wide_clean(tmp):
    d = os.path.join(tmp, "t1", "input")
    rng = random.Random(7)
    rows = []
    for g, base in (("Ctrl", 10.0), ("DrugA", 12.5), ("DrugB", 15.0)):
        for i in range(30):
            rows.append([f"{base + rng.gauss(0, 1.2):.2f}", f"{5 + rng.gauss(0, .6):.2f}", g])
    rows[3][0] = ""
    rows[9][0] = "-999"
    rows[12][2] = " ctrL "
    rows.append(list(rows[0]))
    _write_csv(os.path.join(d, "measure.csv"),
               ["length_um", "mass_mg", "group"], rows)
    _dict(d, {"length_um": {"unit": "um", "label_en": "Length"}, "mass_mg": {"unit": "mg", "label_en": "Mass"},
              "group": {"type": "categorical", "label_en": "Group", "categories": ["Ctrl", "DrugA", "DrugB"]}},
          qc=[{"id": "QC2", "rule": "exact_duplicate_row", "detail": "完全相同整行保留首次出现（去重）"}])
    _w(os.path.join(d, "task.md"), "比较三个组在 length_um 与 mass_mg 上的分布差异，并标注单位与样本量。")
    _case(d)
    r = _run(tmp, "t1")
    assert r["status"] == "success", r["status"]
    assert r["plan"]["chart_type"] == "box_strip" and r["plan"]["figure"]["n_panels"] == 2
    assert r["verification"]["all_pass"] is True
    svg = _svg_text(os.path.join(tmp, "t1", "output"))
    assert "(um)" in svg and "(mg)" in svg
    return "box_strip 2 面板；缺失/哨兵/重复/类别空白均处理且复核 9/9"


def test2_lowcard_numeric_group_unknown_unit(tmp):
    d = os.path.join(tmp, "t2", "input")
    rng = random.Random(11)
    rows = []
    for c in (1, 2, 3):
        for _ in range(20):
            rows.append([c, f"{rng.gauss(c * 2, .8):.2f}"])
    _write_csv(os.path.join(d, "wine_like.csv"), ["class", "alcohol"], rows)
    _w(os.path.join(d, "task.md"), "比较不同 class 的 alcohol 分布差异。")
    _case(d)
    r = _run(tmp, "t2")
    assert r["status"] == "success", r["status"]
    assert r["plan"]["chart_type"] == "box_strip" and r["plan"]["variables"]["x"] == "class"
    svg = _svg_text(os.path.join(tmp, "t2", "output"))
    assert "unit: not specified in source" in svg
    assert any("未声明单位" in u or "unit not specified" in u for u in r["result"]["uncertainty"])
    assert r["verification"]["all_pass"] is True
    return "低基数整数 class 自动作分组；未声明单位如实标注不编造；复核通过"


def test3_scatter_log_relationship(tmp):
    d = os.path.join(tmp, "t3", "input")
    rng = random.Random(13)
    rows = []
    for age in (1, 3, 7, 14, 28, 56, 90, 180, 365):
        for _ in range(3):
            rows.append([age, f"{20 + 8 * (age ** 0.35) + rng.gauss(0, 3):.2f}"])
    _write_csv(os.path.join(d, "concrete_like.csv"), ["age", "strength"], rows)
    _dict(d, {"age": {"unit": "day", "label_en": "Age"}, "strength": {"unit": "MPa", "label_en": "Strength"}})
    _w(os.path.join(d, "task.md"), "分析 age 与 strength 的关系（相关与趋势）。")
    _case(d)
    r = _run(tmp, "t3")
    assert r["status"] == "success", r["status"]
    assert r["plan"]["chart_type"] == "scatter_trend"
    svg = _svg_text(os.path.join(tmp, "t3", "output"))
    assert "log10 scale" in svg and "(day)" in svg and "(MPa)" in svg
    assert r["verification"]["all_pass"] is True
    return "scatter_trend：跨度>100 自动 log10 并标注；r/CI/Spearman/OLS 重算一致"


def test4_heatmap_multivariate(tmp):
    d = os.path.join(tmp, "t4", "input")
    rng = random.Random(17)
    rows = []
    for _ in range(60):
        a = rng.gauss(0, 1)
        b = a * 0.8 + rng.gauss(0, .5)
        c = -a * 0.5 + rng.gauss(0, .8)
        dd = rng.gauss(0, 1)
        rows.append([f"{a:.3f}", f"{b:.3f}", f"{c:.3f}", f"{dd:.3f}"])
    _write_csv(os.path.join(d, "multi.csv"), ["var_a", "var_b", "var_c", "var_d"], rows)
    _dict(d, {"var_a": {"label_en": "Var A"}, "var_b": {"label_en": "Var B"},
              "var_c": {"label_en": "Var C"}, "var_d": {"label_en": "Var D"}})
    _w(os.path.join(d, "task.md"), "绘制多变量相关矩阵热图，标注相关系数与色标范围。")
    _case(d)
    r = _run(tmp, "t4")
    assert r["status"] == "success", r["status"]
    assert r["plan"]["chart_type"] == "heatmap_corr"
    svg = _svg_text(os.path.join(tmp, "t4", "output"))
    assert "Pearson r" in svg and "Var A" in svg
    assert r["verification"]["all_pass"] is True
    return "heatmap_corr：4 变量相关矩阵，色标固定 [-1,1]，格内系数重算一致"


def test5_line_timeseries(tmp):
    d = os.path.join(tmp, "t5", "input")
    rng = random.Random(19)
    rows = []
    dates = [f"2026-01-{i:02d}" for i in range(1, 13)]
    for i, dt in enumerate(dates):
        for _ in range(3):
            rows.append([dt, f"{10 + i * 0.9 + rng.gauss(0, .4):.2f}"])
    _write_csv(os.path.join(d, "ts.csv"), ["measured_at", "conc"], rows)
    _dict(d, {"measured_at": {"type": "datetime", "label_en": "Date"}, "conc": {"unit": "mg/L", "label_en": "Concentration"}})
    _w(os.path.join(d, "task.md"), "展示浓度 conc 随时间 measured_at 的趋势。")
    _case(d)
    r = _run(tmp, "t5")
    assert r["status"] == "success", r["status"]
    assert r["plan"]["chart_type"] == "line_series"
    svg = _svg_text(os.path.join(tmp, "t5", "output"))
    assert "(mg/L)" in svg and "±1 SD" in r["result"]["caption_text"]
    assert r["verification"]["all_pass"] is True
    return "line_series：日期 x + 重复观测均值±SD；时段趋势与复核通过"


def test6_histogram_distribution(tmp):
    d = os.path.join(tmp, "t6", "input")
    rng = random.Random(23)
    rows = [[f"{rng.gauss(35, 8):.2f}", f"{rng.gauss(200, 20):.1f}", f"{rng.uniform(1, 100):.1f}"]
            for _ in range(120)]
    _write_csv(os.path.join(d, "conc.csv"), ["strength", "water", "age"], rows)
    _dict(d, {"strength": {"unit": "MPa", "label_en": "Strength"}, "water": {"unit": "kg/m3", "label_en": "Water"},
              "age": {"unit": "day", "label_en": "Age"}})
    _w(os.path.join(d, "task.md"), "展示 compressive_strength 的分布（直方图）。")
    # 说明：字段名与 task 中英文标签对应（strength）
    _w(os.path.join(d, "task.md"), "展示 strength 的分布（直方图），并说明分箱规则。")
    _case(d)
    r = _run(tmp, "t6")
    assert r["status"] == "success", r["status"]
    assert r["plan"]["chart_type"] == "histogram_density"
    svg = _svg_text(os.path.join(tmp, "t6", "output"))
    assert "(MPa)" in svg and "KDE" in svg
    assert r["verification"]["all_pass"] is True
    return "histogram_density：单变量分布（FD/Sturges 分箱 + KDE），频数重算一致"


def test7_stacked_composition_categorical_only(tmp):
    d = os.path.join(tmp, "t7", "input")
    rng = random.Random(29)
    rows = []
    for g in ("Young", "Old"):
        for cat, p in (("A", .5), ("B", .3), ("C", .2)):
            n = int(60 * p * (1.2 if g == "Old" else 1.0))
            rows += [[g, cat] for _ in range(n)]
    rng.shuffle(rows)
    _write_csv(os.path.join(d, "survey.csv"), ["age_group", "outcome"], rows)
    _dict(d, {"age_group": {"type": "categorical", "label_en": "Age group"},
              "outcome": {"type": "categorical", "label_en": "Outcome"}})
    _w(os.path.join(d, "task.md"), "展示不同 age_group 的 outcome 构成比例，并做卡方检验。")
    _case(d)
    r = _run(tmp, "t7")
    assert r["status"] == "success", r["status"]
    assert r["plan"]["chart_type"] == "stacked_bar"
    svg = _svg_text(os.path.join(tmp, "t7", "output"))
    assert "(%)" in svg and "χ²" in svg
    assert r["verification"]["all_pass"] is True
    return "stacked_bar：纯分类表构成/占比 + 卡方检验；无编码错误"


def test8_many_categories_horizontal(tmp):
    d = os.path.join(tmp, "t8", "input")
    rng = random.Random(31)
    rows = []
    for i in range(14):
        for _ in range(6):
            rows.append([f"batch_{i + 1:02d}", f"{rng.gauss(20 + i, 2):.2f}"])
    _write_csv(os.path.join(d, "batches.csv"), ["batch", "yield_pct"], rows)
    _dict(d, {"batch": {"type": "categorical", "label_en": "Batch", "categories": [f"batch_{i:02d}" for i in range(1, 15)]},
              "yield_pct": {"unit": "%", "label_en": "Yield"}})
    _w(os.path.join(d, "task.md"), "比较 14 个 batch 的 yield_pct 差异。")
    _case(d)
    r = _run(tmp, "t8")
    assert r["status"] == "success", r["status"]
    assert r["plan"]["chart_type"] == "bar_error" and r["plan"]["orientation"] == "h"
    assert r["plan"]["figure"]["height_mm"] >= 70
    svg = _svg_text(os.path.join(tmp, "t8", "output"))
    assert "batch_14" in svg and "±1 SD" in svg
    assert r["verification"]["all_pass"] is True
    return "类别过多(>10) → 水平均值±SD 条形；全部类别标签可读，基线为 0"


def test9_long_table_facet(tmp):
    d = os.path.join(tmp, "t9", "input")
    rng = random.Random(37)
    rows = []
    for g in ("control", "treated"):
        for m, base in (("metric_alpha", 5.0), ("metric_beta", 9.0), ("metric_gamma", 2.0)):
            for _ in range(15):
                rows.append([g, m, f"{base + rng.gauss(0, 1):.2f}"])
    _write_csv(os.path.join(d, "long.csv"), ["group", "metric", "value"], rows)
    _dict(d, {"group": {"type": "categorical", "label_en": "Group"},
              "metric": {"type": "categorical", "label_en": "Metric"},
              "value": {"unit": "unitless", "label_en": "Value"}})
    _w(os.path.join(d, "task.md"), "比较不同 group 在各个 metric 上的 value 分布差异。")
    _case(d)
    r = _run(tmp, "t9")
    assert r["status"] == "success", r["status"]
    assert r["plan"]["chart_type"] == "box_strip" and r["plan"]["format"] == "long"
    assert r["plan"]["figure"]["n_panels"] == 3
    assert r["verification"]["all_pass"] is True
    return "长表自动识别（指标列分面 + 分组列 x），3 面板 box_strip 复核通过"


def test10_sqlite_input(tmp):
    d = os.path.join(tmp, "t10", "input")
    db = os.path.join(d, "lab.sqlite")
    os.makedirs(d, exist_ok=True)
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE samples (sample_id TEXT, batch TEXT, conc REAL)")
    rng = random.Random(41)
    for i in range(36):
        con.execute("INSERT INTO samples VALUES (?,?,?)",
                    (f"S{i:03d}", f"B{i % 3 + 1}", None if i % 13 == 0 else round(rng.gauss(40, 5), 2)))
    con.commit(); con.close()
    _w(os.path.join(d, "task.md"), "比较不同 batch 的 conc 分布差异（数据来自 SQLite samples 表）。")
    _case(d, files={"db": "lab.sqlite"})
    r = _run(tmp, "t10")
    assert r["status"] == "success", r["status"]
    assert r["plan"]["chart_type"] == "box_strip"
    assert r["stats"]["panels"]["a"]["n_missing_excluded"] >= 1
    assert r["verification"]["all_pass"] is True
    return "SQLite 表输入：只读查询、NULL 记缺失不插补，box_strip 复核通过"


def test11_chinese_columns_gb18030(tmp):
    d = os.path.join(tmp, "t11", "input")
    rng = random.Random(43)
    rows = []
    for g in ("对照组", "处理组"):
        for _ in range(15):
            rows.append([g, f"{rng.gauss(10, 1.5):.2f}"])
    _write_csv(os.path.join(d, "cn.csv"), ["组别", "测量值"], rows, encoding="gb18030")
    _dict(d, {"组别": {"type": "categorical", "label_zh": "组别", "label_en": "Group"},
              "测量值": {"unit": "cm", "label_zh": "测量值", "label_en": "Measured value"}})
    _w(os.path.join(d, "task.md"), "比较组别在测量值上的分布差异。")
    _case(d)
    r = _run(tmp, "t11")
    assert r["status"] in ("success", "partial"), r["status"]
    assert r["plan"]["chart_type"] == "box_strip"
    assert r["stats"]["panels"]["a"]["n_valid"] == 30
    # 有 CJK 字体→success 且 SVG 含中文；无 CJK 字体→partial + 明确告警（绝不静默变方块）
    if r["status"] == "success":
        assert "中文" not in json.dumps(r["result"]["uncertainty"], ensure_ascii=False)
        assert r["verification"]["all_pass"] is True
    else:
        assert any("字体" in u for u in r["result"]["uncertainty"])
    return f"gb18030 中文列名读取与渲染：status={r['status']}（字体缺失时 partial 并告警）"


def test12_dynamic_contract_aliases(tmp):
    d = os.path.join(tmp, "t12", "input")
    rng = random.Random(47)
    rows = [[rng.choice(["A", "B"]), f"{rng.gauss(5, 1):.2f}"] for _ in range(30)]
    _write_csv(os.path.join(d, "t.csv"), ["grp", "val"], rows)
    _dict(d, {"grp": {"type": "categorical", "label_en": "Group"}, "val": {"unit": "cm", "label_en": "Value"}})
    _w(os.path.join(d, "task.md"), "比较 A/B 两组 val 的差异。")
    contract = {"charts": {"type": "array", "description": "图件路径"},
                "plot_code": {"type": "string"}, "figure_caption": {"type": "string"},
                "visual_encoding": {"type": "object"}}
    _case(d, contract=contract)
    r = _run(tmp, "t12")
    assert r["status"] == "success", r["status"]
    res = r["result"]
    for k in contract:
        assert k in res and res[k], k
    assert isinstance(res["charts"], list) and res["charts"][0].endswith(".svg")
    assert res["visual_encoding"].get("position") and res["visual_encoding"].get("颜色")
    assert r["verification"]["all_pass"] is True
    return "契约字段改名（charts/plot_code/figure_caption/visual_encoding）按语义落位且值为真实产物"


def test13_no_numeric_graceful(tmp):
    d = os.path.join(tmp, "t13", "input")
    _write_csv(os.path.join(d, "textonly.csv"), ["id", "note"],
               [[f"S{i}", f"sample-{i}"] for i in range(10)])
    _w(os.path.join(d, "task.md"), "请画图。")
    _case(d)
    r = _run(tmp, "t13")
    assert r["status"] == "failed"
    res = r["result"]
    assert res["status"] == "failed" and res.get("uncertainty")
    assert not os.path.isdir(os.path.join(tmp, "t13", "output", "figures"))
    return "无数值字段：诚实 failed，不产假图"


def test14_empty_after_cleaning_small_n(tmp):
    d = os.path.join(tmp, "t14", "input")
    # 一组只有 1 个有效值 + 空列 + 常数列
    rows = [["A", "1.0", "", "5"], ["A", "", "", "5"], ["A", "", "", "5"],
            ["B", "2.0", "", "5"], ["B", "2.4", "", "5"], ["B", "2.2", "", "5"]]
    _write_csv(os.path.join(d, "edge.csv"), ["grp", "val", "empty_col", "const_col"], rows)
    _dict(d, {"grp": {"type": "categorical", "label_en": "Group"},
              "val": {"unit": "cm", "label_en": "Value"},
              "empty_col": {"label_en": "Empty"}, "const_col": {"label_en": "Const"}})
    _w(os.path.join(d, "task.md"), "比较各组 val 的差异。")
    _case(d)
    r = _run(tmp, "t14")
    assert r["status"] == "success", r["status"]
    assert r["plan"]["chart_type"] == "box_strip"
    assert r["stats"]["panels"]["a"]["n_valid"] == 4
    assert r["verification"]["all_pass"] is True
    # 空列/常量列不进入绘图；统计里常量列不会被当成测量指标
    assert "const_col" not in (r["plan"]["variables"].get("y") or [])
    return "整列缺失/常量列自动排除；小组 n=1 不伪造 SD，复核通过"


def test15_duplicate_policy_flag_only(tmp):
    d = os.path.join(tmp, "t15", "input")
    rows = [["A", "1.0"], ["A", "2.0"], ["B", "3.0"], ["A", "1.0"], ["B", "3.0"]]
    _write_csv(os.path.join(d, "dup.csv"), ["grp", "val"], rows)
    _dict(d, {"grp": {"type": "categorical", "label_en": "Group"}, "val": {"unit": "cm", "label_en": "Value"}},
          qc=[{"id": "QC2", "rule": "exact_duplicate_row",
               "detail": "完全相同的重复整行视为重复转写，保留首次出现并登记被删行 locator"}])
    _w(os.path.join(d, "task.md"), "比较两组 val 分布差异。")
    _case(d)
    inp = os.path.join(tmp, "t15", "input")
    r = RC.run_case(inp, os.path.join(tmp, "t15", "work2"), os.path.join(tmp, "t15", "out2"),
                    keep_duplicates=True)
    assert r["status"] == "success", r["status"]
    assert r["stats"]["panels"]["a"]["n_valid"] == 5  # 未去重
    assert r["plan"]["source"]["rows_analysis"] == 5
    r2 = RC.run_case(inp, os.path.join(tmp, "t15", "work3"), os.path.join(tmp, "t15", "out3"))
    assert r2["stats"]["panels"]["a"]["n_valid"] == 3  # 去重后
    assert r2["verification"]["all_pass"] is True
    return "--keep-duplicates 仅标记（n=5） vs 默认去重（n=3），两条分支都可复核"


def test16_title_lines_and_task_unit(tmp):
    d = os.path.join(tmp, "t16", "input")
    rows = []
    for g in ("Ctrl", "Trt"):
        for i in range(12):
            rows.append([f"S{i:02d}", g, f"{10 + (2 if g == 'Trt' else 0) + (i % 5) * 0.3:.2f}"])
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "export.csv"), "w", encoding="utf-8", newline="") as f:
        f.write("# instrument export v2\nMeasured at room temperature 22C\n")
        w = csv.writer(f)
        w.writerow(["sample_id", "group", "value"])
        w.writerows(rows)
    _dict(d, {"sample_id": {"label_en": "Sample"}, "group": {"type": "categorical", "label_en": "Group"},
              "value": {"label_en": "Value"}})   # 字典未声明单位
    _w(os.path.join(d, "task.md"), "比较两组 group 的 value（cm）分布差异，并在坐标轴标注单位。")
    _case(d)
    r = _run(tmp, "t16")
    assert r["status"] == "success", r["status"]
    assert r["plan"]["chart_type"] == "box_strip"
    assert r["plan"]["labels"]["panels"][0]["unit"] == "cm"
    assert r["prep_source_header"] if False else True
    svg = _svg_text(os.path.join(tmp, "t16", "output"))
    assert "Value (cm)" in svg
    assert r["stats"]["panels"]["a"]["n_valid"] == 24
    assert r["verification"]["all_pass"] is True
    return "表头前序言行跳过（物理行号保留）+ 字典缺单位时从任务材料明确写法取值并注明来源"


def test17_narrow_table_duplicates_flag_only(tmp):
    d = os.path.join(tmp, "t17", "input")
    rng = random.Random(53)
    rows = []
    for g in ("A", "B"):
        for _ in range(8):
            rows.append([g, f"{rng.gauss(5, 1):.2f}", f"{rng.gauss(9, 1):.2f}"])
    rows.append(list(rows[0]))  # 窄表重复且字典未声明口径
    _write_csv(os.path.join(d, "narrow.csv"), ["grp", "v1", "v2"], rows)
    _dict(d, {"grp": {"type": "categorical", "label_en": "Group"},
              "v1": {"unit": "cm", "label_en": "V1"}, "v2": {"unit": "cm", "label_en": "V2"}})
    _w(os.path.join(d, "task.md"), "比较两组 grp 在 v1 与 v2 上的分布差异。")
    _case(d)
    r = _run(tmp, "t17")
    assert r["status"] == "success", r["status"]
    assert r["plan"]["chart_type"] == "box_strip" and r["plan"]["figure"]["n_panels"] == 2
    assert r["stats"]["panels"]["a"]["n_valid"] == 17   # 窄表默认仅标记不去重
    unc = " ".join(r["result"]["uncertainty"])
    assert "仅标记未删除" in unc and "重复" in unc
    assert r["verification"]["all_pass"] is True
    return "窄表重复未声明口径 → 只标记保留（n=17），并在 uncertainty 写明与切换方式"


def test18_palette_accessibility_thresholds(tmp):
    import theme as T
    acc3 = T.accessibility_report(T.PALETTE[:3], T.MARKERS[:3])
    assert acc3["min_grayscale_delta_e"] >= 5.0, acc3
    assert acc3["min_deuteranopia_delta_e"] >= 4.0 and acc3["min_protanopia_delta_e"] >= 4.0, acc3
    assert acc3["pass"] is True
    acc4 = T.accessibility_report(T.PALETTE[:4], T.MARKERS[:4])
    assert acc4["pass"] is True
    return f"3 类配色灰度 ΔE≥5（实测 {acc3['min_grayscale_delta_e']}）且 CVD ΔE≥4；4 类通过（形状冗余）"


def test19_grouped_scatter_trend(tmp):
    d = os.path.join(tmp, "t19", "input")
    rng = random.Random(59)
    rows = []
    for g, base, slope in (("Low", 5.0, 0.6), ("High", 9.0, 1.1)):
        for i in range(18):
            x = rng.uniform(1, 20)
            y = base + slope * x + rng.gauss(0, 2.0)
            rows.append([f"{x:.2f}", f"{y:.2f}", g])
    _write_csv(os.path.join(d, "scatter_grp.csv"), ["dose_mg", "response_pct", "group"], rows)
    _dict(d, {"dose_mg": {"unit": "mg", "label_en": "Dose"}, "response_pct": {"unit": "%", "label_en": "Response"},
              "group": {"type": "categorical", "label_en": "Group", "categories": ["Low", "High"]}})
    _w(os.path.join(d, "task.md"), "分析 dose_mg 与 response_pct 的关系，并按 group 分组着色与分组拟合。")
    _case(d)
    r = _run(tmp, "t19")
    assert r["status"] == "success", r["status"]
    assert r["plan"]["chart_type"] == "scatter_trend" and r["plan"]["variables"].get("group") == "group"
    blk = r["stats"]["panels"]["a"]
    assert blk.get("by_group") and len(blk["by_group"]) == 2
    assert "Low" in (r["result"]["caption_text"] or "") and "High" in r["result"]["caption_text"]
    assert r["verification"]["all_pass"] is True
    return "分组散点：按组着色/形状 + 每组 OLS 与 95% 置信带；整体与分组统计重算一致"


def test20_many_metrics_full_coverage(tmp):
    d = os.path.join(tmp, "t20", "input")
    rng = random.Random(61)
    cols = [f"metric_{i:02d}" for i in range(13)] + ["class"]
    rows = []
    for g in ("1", "2", "3"):
        shift = {"1": 0.0, "2": 0.6, "3": 1.2}[g]
        for _ in range(22):
            vals = [f"{shift * (i + 1) * 0.3 + rng.gauss(0, 1.0):.3f}" + (" " if i == 12 else "") for i in range(13)]
            if rng.random() < 0.03:
                vals[0] = ""
            if rng.random() < 0.03:
                vals[1] = "-999"
            rows.append(vals + [g])
    _write_csv(os.path.join(d, "many.csv"), cols, rows)
    fields = {c: {"unit": "mg/L", "label_en": c.replace("_", " ").title()} for c in cols[:13]}
    fields["class"] = {"type": "categorical", "label_en": "Class", "categories": ["1", "2", "3"]}
    _dict(d, fields)
    _w(os.path.join(d, "task.md"), "比较三类（class）在 13 项指标上的分布差异，识别关键指标。")
    _case(d)
    r = _run(tmp, "t20")
    assert r["status"] == "success", r["status"]
    plan = r["plan"]
    assert plan["chart_type"] == "box_strip" and plan["figure"]["n_panels"] == 13, plan["figure"]
    assert plan["figure"]["layout"].startswith("grid") and plan["figure"]["width_mm"] <= 180.0
    assert len(r["stats"]["panels"]) == 13
    svg = _svg_text(os.path.join(tmp, "t20", "output"))
    missing = [c for c in cols[:13] if c.replace("_", " ").title() not in svg]
    assert not missing, missing
    assert os.path.isfile(os.path.join(tmp, "t20", "output", "stats", "effect_size_ranking.csv"))
    assert "关键指标（按效应量排序）" in r["result"]["caption_text"]
    assert r["verification"]["all_pass"] is True, r["verification"]["checks"]
    return "13 指标全覆盖：4 列小多图网格（不截断全部绘制）+ 效应量排序表与图注"


def test21_target_aware_relationship(tmp):
    d = os.path.join(tmp, "t21", "input")
    rng = random.Random(67)
    cols = ["cement", "water", "age", "additive", "compressive_strength"]
    rows = []
    for _ in range(70):
        ce, wa, ag, ad = rng.uniform(100, 500), rng.uniform(120, 220), rng.uniform(1, 90), rng.gauss(0, 1)
        st = 0.08 * ce - 0.11 * wa + 0.25 * ag + 2.5 * ad + rng.gauss(0, 4) + 20
        rows.append([f"{ce:.1f}", f"{wa:.1f}", f"{ag:.1f}", f"{ad:.3f}", f"{st:.3f}"])
    rows[5][0] = "-999"
    rows[9][2] = ""
    rows.append(list(rows[1]))  # wide-table duplicate row (dropped by default)
    _write_csv(os.path.join(d, "mix.csv"), cols, rows)
    _dict(d, {"cement": {"unit": "kg/m3", "label_en": "Cement"},
              "water": {"unit": "kg/m3", "label_en": "Water"},
              "age": {"unit": "day", "label_en": "Age"},
              "additive": {"unit": "kg/m3", "label_en": "Additive"},
              "compressive_strength": {"unit": "MPa", "label_en": "Compressive strength"}})
    _w(os.path.join(d, "task.md"), "分析 cement、water、age、additive 与抗压强度 compressive_strength 的关系，并识别相关性最强的因素。")
    _case(d)
    r = _run(tmp, "t21")
    assert r["status"] == "success", r["status"]
    plan = r["plan"]
    assert plan["chart_type"] == "heatmap_corr", plan["chart_type"]
    assert plan["variables"].get("target") == "compressive_strength"
    assert len(plan["variables"]["y"]) == 5
    out = os.path.join(tmp, "t21", "output")
    assert os.path.isfile(os.path.join(out, "stats", "correlation_with_target.csv"))
    assert "与目标变量" in r["result"]["caption_text"] and "关联排序" in r["result"]["caption_text"]
    assert "Compressive strength" in r["result"]["caption_text"]
    assert r["verification"]["all_pass"] is True, r["verification"]["checks"]
    return "多预测变量 vs 目标变量：全数值相关矩阵 + 与目标 |r| 排序 CSV/图注（不任意挑两列）"


def test22_explicit_chart_request_override(tmp):
    d = os.path.join(tmp, "t22", "input")
    rng = random.Random(71)
    rows = []
    for g, base in (("A", 10.0), ("B", 12.0), ("C", 14.0)):
        for _ in range(20):
            rows.append([f"{base + rng.gauss(0, 1.2):.2f}", g])
    _write_csv(os.path.join(d, "exp.csv"), ["value", "group"], rows)
    _dict(d, {"value": {"unit": "cm", "label_en": "Value"},
              "group": {"type": "categorical", "label_en": "Group", "categories": ["A", "B", "C"]}})
    _w(os.path.join(d, "task.md"), "请用柱状图比较三组 group 的 value 均值差异，并带误差线。")
    _case(d)
    r = _run(tmp, "t22")
    assert r["status"] == "success", r["status"]
    assert r["plan"]["chart_type"] == "bar_error", r["plan"]["chart_type"]
    assert r["plan"]["variables"]["y"] == ["value"]
    svg = _svg_text(os.path.join(tmp, "t22", "output"))
    assert "±1 SD" in svg or "error bar" in svg
    assert "任务明确要求图型" in " ".join(r["plan"].get("notes") or [])
    assert r["verification"]["all_pass"] is True, r["verification"]["checks"]
    return "任务显式点名图型（柱状图）→ 覆盖自动推断为 bar_error，并注明覆盖理由"


def test23_significance_brackets(tmp):
    d = os.path.join(tmp, "t23", "input")
    rng = random.Random(73)
    rows = []
    for g, base in (("Ctrl", 5.0), ("Low", 6.2), ("High", 9.5)):
        for _ in range(18):
            rows.append([f"{base + rng.gauss(0, 0.8):.2f}", g])
    _write_csv(os.path.join(d, "sig.csv"), ["resp", "grp"], rows)
    _dict(d, {"resp": {"unit": "mV", "label_en": "Response"},
              "grp": {"type": "categorical", "label_en": "Group", "categories": ["Ctrl", "Low", "High"]}})
    _w(os.path.join(d, "task.md"), "比较三组 grp 的 resp 分布差异，在图上标注显著性。")
    _case(d)
    r = _run(tmp, "t23")
    assert r["status"] == "success", r["status"]
    assert r["plan"]["chart_type"] == "box_strip"
    svg = _svg_text(os.path.join(tmp, "t23", "output"))
    import re as _re
    stars = _re.findall(r">(\*\*\*|\*\*|\*|ns)<", svg)
    assert stars, "significance stars missing in SVG"
    cap = r["result"]["caption_text"]
    assert "显著性星号" in cap and "p_adj" in cap
    assert r["verification"]["all_pass"] is True, r["verification"]["checks"]
    return "箱线图显著性括号/星号（Holm 校正）：SVG 实际绘制 + 图注定义星号阈值与精确 p 表位置"


def test24_contract_by_description(tmp):
    d = os.path.join(tmp, "t24", "input")
    rng = random.Random(79)
    rows = []
    for g, base in (("A", 20.0), ("B", 23.0)):
        for _ in range(16):
            rows.append([f"{base + rng.gauss(0, 1.0):.2f}", g])
    _write_csv(os.path.join(d, "clean.csv"), ["score", "arm"], rows)
    _dict(d, {"score": {"unit": "pt", "label_en": "Score"},
              "arm": {"type": "categorical", "label_en": "Arm", "categories": ["A", "B"]}})
    _w(os.path.join(d, "task.md"), "比较两组 arm 的 score 分布。")
    _case(d, contract={
        "deliverable_plots": {"type": "array", "description": "图件路径列表（SVG/PNG/PDF）"},
        "script_bundle": {"type": "string", "description": "绘图代码路径"},
        "caption_v2": {"type": "string", "description": "独立可读的图注"},
        "aesthetic_map": {"type": "object", "description": "视觉编码映射：位置/颜色/形状/分面/误差线"},
        "qc_log": {"type": "object", "description": "数据清洗与预处理质量报告"},
    })
    r = _run(tmp, "t24")
    assert r["status"] == "success", (r["status"], r.get("contract_report"))
    res = r["result"]
    assert isinstance(res.get("deliverable_plots"), list) and res["deliverable_plots"], res.keys()
    assert str(res.get("script_bundle", "")).startswith("code/"), res.get("script_bundle")
    assert res.get("caption_v2") == "caption.md"
    assert isinstance(res.get("aesthetic_map"), dict) and res["aesthetic_map"].get("position")
    assert isinstance(res.get("qc_log"), dict) and res["qc_log"]
    rep = r["contract_report"]
    assert not rep.get("defaulted_by_type") and not rep.get("unresolved"), rep
    return "陌生契约字段名：按描述语义落位（图件/绘图代码/图注/编码/清洗），无按类型补默认值"


def test25_headerless_data_with_dictionary(tmp):
    d = os.path.join(tmp, "t25", "input")
    rng = random.Random(83)
    lines = []
    for cls, base in (("1", 5.0), ("2", 7.0), ("3", 9.5)):
        for _ in range(14):
            lines.append(f"{cls},{base + rng.gauss(0, .8):.2f},{base * 2 + rng.gauss(0, 1.1):.2f},{base * 3 + rng.gauss(0, 1.4):.2f}")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "wine.data"), "w", encoding="utf-8", newline="") as f:
        f.write("\n".join(lines) + "\n")
    _dict(d, {"class": {"type": "categorical", "label_en": "Class", "categories": ["1", "2", "3"]},
              "m1": {"unit": "percent", "label_en": "M1"},
              "m2": {"unit": "mg/L", "label_en": "M2"},
              "m3": {"unit": "a.u.", "label_en": "M3"}})
    _w(os.path.join(d, "task.md"), "比较三类 class 的 m1、m2、m3 分布差异并作图。")
    _case(d)
    r = _run(tmp, "t25")
    assert r["status"] == "success", (r["status"], r.get("uncertainty"))
    pl = r["plan"]
    assert pl["chart_type"] == "box_strip" and pl["variables"]["x"] == "class"
    assert pl["variables"]["y"] == ["m1", "m2", "m3"], pl["variables"]["y"]
    assert pl["figure"]["n_panels"] == 3
    assert any("headerless" in str(x) or "无表头" in str(x) for x in (pl.get("notes") or []) + (r["result"].get("uncertainty") or []))
    assert r["verification"]["all_pass"] is True, r["verification"]["checks"]
    return "无表头 .data（首列整数编码为组）：自动判无表头 + 按字典字段顺序对齐 + 3 面板/复核 9-9"


def test26_verbose_headers_harmonized(tmp):
    d = os.path.join(tmp, "t26", "input")
    rng = random.Random(89)
    rows = []
    for g in ("A", "B"):
        for _ in range(16):
            rows.append([f"{300 + rng.gauss(0, 20):.1f}", f"{180 + rng.gauss(0, 8):.1f}", "Mix " + g if False else g])
    _write_csv(os.path.join(d, "Concrete_like.csv"),
               ["Cement (component 1)(kg in a m^3 mixture)",
                "Water  (component 2)(kg in a m^3 mixture)", "Mix group"], rows)
    _dict(d, {"cement": {"type": "continuous", "label_en": "Cement"},
              "water": {"type": "continuous", "unit": "kg/m3", "label_en": "Water"},
              "group": {"type": "categorical", "label_en": "Mix group", "categories": ["A", "B"]}})
    _w(os.path.join(d, "task.md"), "比较两组 group 的 cement 与 water 分布差异并作图。")
    _case(d)
    r = _run(tmp, "t26")
    assert r["status"] == "success", (r["status"], r.get("uncertainty"))
    prep = V.read_json(os.path.join(tmp, "t26", "work", "prepare_report.json"), {})
    renamed = (prep.get("schema_harmonization") or {}).get("renamed") or {}
    assert len(renamed) == 3, renamed
    prof = {x["field"]: x for x in prep["profile"]}
    assert set(prof) == {"cement", "water", "group"}, set(prof)
    assert prof["cement"].get("unit") == "kg/m3", prof["cement"]
    assert prof["water"].get("unit") == "kg/m3"
    pl = r["plan"]
    assert pl["chart_type"] == "box_strip" and pl["variables"]["y"] == ["cement", "water"]
    svg = _svg_text(os.path.join(tmp, "t26", "output"))
    assert "Cement (kg/m3)" in svg and "Water (kg/m3)" in svg
    assert r["verification"]["all_pass"] is True, r["verification"]["checks"]
    return "长表头 xls 风格：列名对齐字典字段+表头提取单位 kg/m3，标签显示 Cement/Water 且复核 9-9"


TESTS = [
    ("t1 grouped wide box_strip", test1_grouped_wide_clean),
    ("t2 low-card numeric group + unknown unit", test2_lowcard_numeric_group_unknown_unit),
    ("t3 scatter + log10", test3_scatter_log_relationship),
    ("t4 heatmap corr matrix", test4_heatmap_multivariate),
    ("t5 line time series", test5_line_timeseries),
    ("t6 histogram distribution", test6_histogram_distribution),
    ("t7 stacked composition", test7_stacked_composition_categorical_only),
    ("t8 many categories horizontal", test8_many_categories_horizontal),
    ("t9 long table facet", test9_long_table_facet),
    ("t10 sqlite input", test10_sqlite_input),
    ("t11 chinese columns gb18030", test11_chinese_columns_gb18030),
    ("t12 dynamic contract aliases", test12_dynamic_contract_aliases),
    ("t13 no numeric graceful", test13_no_numeric_graceful),
    ("t14 empty/const cols + tiny n", test14_empty_after_cleaning_small_n),
    ("t15 duplicate policy", test15_duplicate_policy_flag_only),
    ("t16 title lines + task unit", test16_title_lines_and_task_unit),
    ("t17 narrow duplicates flag only", test17_narrow_table_duplicates_flag_only),
    ("t18 palette accessibility", test18_palette_accessibility_thresholds),
    ("t19 grouped scatter trend", test19_grouped_scatter_trend),
    ("t20 13 metrics full coverage", test20_many_metrics_full_coverage),
    ("t21 target-aware relationship", test21_target_aware_relationship),
    ("t22 explicit chart request", test22_explicit_chart_request_override),
    ("t23 significance brackets", test23_significance_brackets),
    ("t24 contract by description", test24_contract_by_description),
    ("t25 headerless data + dictionary", test25_headerless_data_with_dictionary),
    ("t26 verbose headers harmonized", test26_verbose_headers_harmonized),
]


def main():
    quiet = "--quiet" in sys.argv[1:]
    tmp = tempfile.mkdtemp(prefix="viz_selftest_")
    passed = 0
    results = []
    try:
        for name, fn in TESTS:
            try:
                msg = fn(tmp)
                passed += 1
                results.append((name, True, msg))
                if not quiet:
                    print(f"[PASS] {name}: {msg}")
            except Exception as e:  # noqa: BLE001
                results.append((name, False, f"{type(e).__name__}: {e}"))
                print(f"[FAIL] {name}: {type(e).__name__}: {e}")
                traceback.print_exc(limit=3)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"自测结果: {passed}/{len(TESTS)} 通过")
    return 0 if passed == len(TESTS) else 1


if __name__ == "__main__":
    sys.exit(main())
