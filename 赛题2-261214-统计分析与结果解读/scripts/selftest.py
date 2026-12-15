#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Q2 Skill 自测夹具：一好一坏/边界场景，不上传平台、不花额度。

覆盖 15 项：
  1 Student t（正态+方差齐）
  2 Welch t（方差不齐）
  3 Mann-Whitney U（小样本非正态）
  4 三组 ANOVA + η² + Holm 事后比较
  5 三组 Kruskal-Wallis + ε²（非正态）
  6 配对 t / Wilcoxon 符号秩
  7 Pearson（正态）/ Spearman（偏态）+ CI 自洽
  8 清洗：哨兵/空白/空白污染/完全重复/真值0，不插补、行数守恒
  9 退化场景：零方差 / 样本量不足 / 空列 / 高缺失，不崩溃且如实降级
 10 设计识别：多组(category/数值低基数) 与 相关 两类任务文本
 11 列联表：卡方/Fisher + Cramér's V
 12 契约适配：嵌套/改名契约 + 语义槽位，全字段覆盖
 13 异常值只标记 + 剔除后敏感性对照 + 均值/配对效应量置信区间
 14 JSON-Schema 风格契约（type/properties/required）适配
 15 高缺失告警阈值 + SQLite 多表选择与只读连接
"""
from __future__ import annotations

import json
import os
import sys
import tempfile

import numpy as np
from scipy import stats

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import stats_core as sc  # noqa: E402
import contract_adapter as ca  # noqa: E402
import align_contract  # noqa: E402

RNG = np.random.default_rng(20261214)


def make_clean(records, coltypes, units=None, bounds=None, roles=None):
    header = list(coltypes)
    recs = []
    for i, r in enumerate(records, 1):
        d = {c: r.get(c) for c in header}
        d["__locator__"] = f"t#L{i}"
        d["__row__"] = i
        recs.append(d)
    return {
        "header": header, "col_types": coltypes, "records": recs,
        "out_header": header, "out_rows": [], "change_log": [], "missing_cells": [],
        "out_of_bounds": [], "header_changes": [], "dropped_rows": [], "field_profile": [],
        "meta": {}, "line_numbers": [], "table_label": "t",
        "row_accounting": {"raw_rows": len(recs), "kept_rows": len(recs), "dropped_rows": 0,
                           "conserved": True},
        "dictionary": {"units": units or {}, "bounds": bounds or {}, "roles": roles or {},
                       "notes": [], "raw_path": None, "tokens": {}, "qc_rules": []},
        "source_path": "",
    }


def two_group_data(seed, n1=50, n2=50, m1=10.0, m2=8.0, s1=2.0, s2=2.0, dist="normal"):
    r = np.random.default_rng(seed)
    if dist == "normal":
        a, b = r.normal(m1, s1, n1), r.normal(m2, s2, n2)
    elif dist == "skew":
        a, b = r.exponential(2.0, n1) + m1, r.exponential(1.0, n2) + m2
    else:
        raise ValueError(dist)
    recs = [{"group": "A", "value": float(v)} for v in a] + \
           [{"group": "B", "value": float(v)} for v in b]
    return recs, make_clean(recs, {"group": "category", "value": "numeric"},
                            units={"value": "MPa"})


def multi_group_data(seed, k=3, n=40, dist="normal", shift=0.5):
    r = np.random.default_rng(seed)
    recs = []
    for gi in range(k):
        if dist == "normal":
            arr = r.normal(gi * shift, 1.0, n)
        else:
            arr = r.exponential(1.0 + gi * 0.2, n)
        recs += [{"group": f"G{gi + 1}", "value": float(v)} for v in arr]
    return recs, make_clean(recs, {"group": "category", "value": "numeric"},
                            units={"value": "unit"}, roles={"value": "target_metric"})


def check(name, cond, detail=""):
    return {"name": name, "pass": bool(cond), "detail": detail}


# ------------------------------------------------------------ 1-3 两组
def test_student_t():
    recs, clean = two_group_data(11, dist="normal")
    d = {"type": "two_group", "group_col": "group", "value_col": "value"}
    res = sc.analyze_two_group(clean, d)
    a = np.array([r["value"] for r in recs if r["group"] == "A"])
    b = np.array([r["value"] for r in recs if r["group"] == "B"])
    t, p = stats.ttest_ind(a, b, equal_var=True)
    ok = (res["status"] == "success" and res["test_name"] == "student_t"
          and abs(res["test"]["statistic"] - float(t)) < 1e-9
          and abs(res["test"]["p_value"] - float(p)) < 1e-12
          and res["effect_size"]["type"] == "hedges_g"
          and res["confidence_interval"]["lower"] <= res["confidence_interval"]["estimate"]
          <= res["confidence_interval"]["upper"])
    return check("1 Student t(等方差) + Hedges g + 均值差CI", ok,
                 f"test={res['test_name']} t={res['test']['statistic']}")


def test_welch_t():
    recs, clean = two_group_data(12, n1=60, n2=60, s1=5.0, s2=1.0)
    d = {"type": "two_group", "group_col": "group", "value_col": "value"}
    res = sc.analyze_two_group(clean, d)
    a = np.array([r["value"] for r in recs if r["group"] == "A"])
    b = np.array([r["value"] for r in recs if r["group"] == "B"])
    t, p = stats.ttest_ind(a, b, equal_var=False)
    ok = (res["status"] == "success" and res["test_name"] == "welch_t"
          and res["assumptions"]["variance_homogeneity"]["equal_var"] is False
          and abs(res["test"]["statistic"] - float(t)) < 1e-9)
    return check("2 Welch t(方差不齐) + 稳健假设检验", ok, f"test={res['test_name']}")


def test_mann_whitney():
    recs, clean = two_group_data(13, n1=12, n2=14, dist="skew")
    d = {"type": "two_group", "group_col": "group", "value_col": "value"}
    res = sc.analyze_two_group(clean, d)
    ok = (res["status"] == "success" and res["test_name"] == "mann_whitney_u"
          and res["effect_size"]["type"] == "rank_biserial_r"
          and -1 <= res["effect_size"]["value"] <= 1
          and res["confidence_interval"]["lower"] <= res["confidence_interval"]["upper"]
          and res["sensitivity"].get("welch_t_sensitivity") is not None)
    return check("3 小样本非正态 → Mann-Whitney + rank-biserial", ok, f"test={res['test_name']}")


# ------------------------------------------------------------ 4-5 多组
def test_anova():
    recs, clean = multi_group_data(21, dist="normal", shift=0.8)
    d = {"type": "multi_group", "group_col": "group", "value_col": "value"}
    res = sc.analyze_multi_group(clean, d)
    groups = [np.array([r["value"] for r in recs if r["group"] == f"G{i + 1}"]) for i in range(3)]
    F, p = stats.f_oneway(*groups)
    pairs_ok = (not res["posthoc"]["performed"]) or len(res["posthoc"]["pairs"]) == 3
    if res["posthoc"]["pairs"]:
        pairs_ok = pairs_ok and all(
            pr["p_adj_holm"] >= pr["p_raw"] - 1e-12 for pr in res["posthoc"]["pairs"])
    ok = (res["status"] == "success" and res["test_name"] == "oneway_anova"
          and abs(res["test"]["statistic"] - float(F)) < 1e-9
          and res["effect_size"]["type"] == "eta_squared"
          and 0 <= res["effect_size"]["value"] <= 1
          and res["multiple_comparison"]["correction"] == "Holm" and pairs_ok)
    return check("4 三组正态等方差 → ANOVA + η² + Holm事后", ok,
                 f"F={res['test']['statistic']} eta2={res['effect_size']['value']}")


def test_kw():
    recs, clean = multi_group_data(22, dist="skew", shift=0.5)
    d = {"type": "multi_group", "group_col": "group", "value_col": "value"}
    res = sc.analyze_multi_group(clean, d)
    ok = (res["status"] == "success" and res["test_name"] == "kruskal_wallis"
          and res["effect_size"]["type"] == "epsilon_squared"
          and 0 <= res["effect_size"]["value"] <= 1
          and res["assumptions"]["normality"]["G1"]["pass"] is False)
    if res["posthoc"]["pairs"]:
        ok = ok and all(pr["p_adj_holm"] >= pr["p_raw"] - 1e-12
                        for pr in res["posthoc"]["pairs"])
    return check("5 三组偏态 → Kruskal-Wallis + ε² + Holm", ok,
                 f"test={res['test_name']} eps2={res['effect_size']['value']}")


# ------------------------------------------------------------ 6 配对
def test_paired():
    r = np.random.default_rng(31)
    n = 35
    x = r.normal(10, 2, n)
    y = x + r.normal(0.8, 1.0, n)
    recs = [{"before": float(x[i]), "after": float(y[i])} for i in range(n)]
    clean = make_clean(recs, {"before": "numeric", "after": "numeric"})
    d = {"type": "paired", "x": "before", "y": "after"}
    res = sc.analyze_paired(clean, d)
    t, p = stats.ttest_rel(x, y)
    ok1 = (res["status"] == "success" and res["test_name"] == "paired_t"
           and abs(res["test"]["statistic"] - float(t)) < 1e-9
           and res["effect_size"]["type"] == "cohens_dz"
           and res["confidence_interval"]["lower"] <= res["confidence_interval"]["estimate"]
           <= res["confidence_interval"]["upper"])
    # 偏态差值 → Wilcoxon
    r2 = np.random.default_rng(32)
    x2 = r2.exponential(2, 30)
    y2 = x2 + r2.exponential(1, 30)
    recs2 = [{"before": float(x2[i]), "after": float(y2[i])} for i in range(30)]
    clean2 = make_clean(recs2, {"before": "numeric", "after": "numeric"})
    res2 = sc.analyze_paired(clean2, d)
    ok2 = (res2["status"] == "success" and res2["test_name"] == "wilcoxon_signed_rank"
           and res2["effect_size"]["type"] == "rank_biserial_r")
    return check("6 配对：正态→配对t；偏态→Wilcoxon", ok1 and ok2,
                 f"{res['test_name']}/{res2['test_name']}")


# ------------------------------------------------------------ 7 相关
def test_correlation():
    r = np.random.default_rng(41)
    n = 120
    x = r.normal(0, 1, n)
    y = 0.6 * x + r.normal(0, 0.8, n)
    recs = [{"x": float(x[i]), "y": float(y[i])} for i in range(n)]
    clean = make_clean(recs, {"x": "numeric", "y": "numeric"})
    d = {"type": "correlation", "x": "x", "y": "y"}
    res = sc.analyze_correlation(clean, d)
    rr, pp = stats.pearsonr(x, y)
    ok1 = (res["status"] == "success" and res["test_name"] == "pearson_r"
           and abs(res["effect_size"]["value"] - float(rr)) < 1e-9
           and res["effect_size"]["ci_lower"] < rr < res["effect_size"]["ci_upper"])
    # 偏态 → Spearman
    r2 = np.random.default_rng(42)
    x2 = r2.exponential(1.0, 180)
    y2 = np.log1p(x2) * 2 + r2.normal(0, 0.4, 180)
    recs2 = [{"x": float(x2[i]), "y": float(y2[i])} for i in range(180)]
    clean2 = make_clean(recs2, {"x": "numeric", "y": "numeric"})
    res2 = sc.analyze_correlation(clean2, d)
    rho, ps = stats.spearmanr(x2, y2)
    ok2 = (res2["status"] == "success" and res2["test_name"] == "spearman_rho"
           and abs(res2["effect_size"]["value"] - float(rho)) < 1e-9
           and res2["effect_size"]["ci_lower"] <= rho <= res2["effect_size"]["ci_upper"]
           and abs(res2["pearson"]["r"] - float(stats.pearsonr(x2, y2)[0])) < 1e-9)
    return check("7 相关：正态→Pearson(Fisher CI)；偏态→Spearman(bootstrap CI)", ok1 and ok2,
                 f"{res['test_name']}/{res2['test_name']}")


# ------------------------------------------------------------ 8 清洗
def test_cleaning():
    content = ("x,y,group\n"
               " 1.5 ,10,A\n"
               "-999,20,A\n"
               ",30,B\n"
               "2.0,0,B\n"
               "2.0,0,B\n"          # 完全重复（清洗后）
               "oops,40,C\n"
               "3.5,50,C\n")
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "dirty.csv")
        open(p, "w", encoding="utf-8").write(content)
        dic = sc.load_dictionary(None)
        dic["bounds"] = {"x": [0, 100], "y": [0, 100]}
        clean = sc.clean_dataset(p, dic)
    ra = clean["row_accounting"]
    recs = clean["records"]
    ok = (ra["raw_rows"] == 7 and ra["kept_rows"] == 6 and ra["dropped_rows"] == 1 and ra["conserved"]
          and recs[0]["x"] == 1.5 and recs[1]["x"] is None and recs[2]["x"] is None
          and recs[3]["y"] == 0.0 and recs[3]["x"] == 2.0   # 真值0保留，不当作缺失
          and recs[4]["x"] is None
          and any(c["rule_id"] == "R05_sentinel_to_missing" for c in clean["change_log"])
          and any(d["rule_id"] == "R09_exact_duplicate" for d in clean["dropped_rows"]))
    # 数值列缺失格数 = x 的 3 个（-999/空/NA）+ 重复删除后的实际情况
    miss_states = sorted(m["state"] for m in clean["missing_cells"] if m["field"] == "x")
    ok = ok and miss_states == ["blank", "sentinel", "text"]
    return check("8 清洗：哨兵/空白/空白污染/重复/真值0（不插补且行数守恒）", ok,
                 f"raw={ra['raw_rows']} kept={ra['kept_rows']} dropped={ra['dropped_rows']} states={miss_states}")


# ------------------------------------------------------------ 9 退化场景
def test_degenerate():
    # 常数两组
    recs = [{"group": "A", "value": 5.0} for _ in range(5)] + [{"group": "B", "value": 5.0} for _ in range(5)]
    clean = make_clean(recs, {"group": "category", "value": "numeric"})
    d = {"type": "two_group", "group_col": "group", "value_col": "value"}
    r1 = sc.analyze_two_group(clean, d)   # 不应抛异常
    # 某组 n=1
    recs2 = [{"group": "A", "value": 1.0}] + [{"group": "B", "value": float(v)} for v in range(2, 8)]
    clean2 = make_clean(recs2, {"group": "category", "value": "numeric"})
    r2 = sc.analyze_two_group(clean2, d)
    # 多组全常数
    recs3 = [{"group": g, "value": 3.0} for g in ("A", "B", "C") for _ in range(5)]
    clean3 = make_clean(recs3, {"group": "category", "value": "numeric"})
    r3 = sc.analyze_multi_group(clean3, {"type": "multi_group", "group_col": "group", "value_col": "value"})
    # 全空/高缺失列
    recs4 = [{"x": None, "y": float(i)} for i in range(10)]
    clean4 = make_clean(recs4, {"x": "numeric", "y": "numeric"})
    r4 = sc.analyze_correlation(clean4, {"type": "correlation", "x": "x", "y": "y"})
    # 仅描述
    r5 = sc.run_analysis(clean4, {"type": "descriptive_only"})
    ok = (r1["status"] == "partial" and r1["warnings"]
          and r2["status"] == "partial" and r3["status"] == "failed" and r4["status"] == "partial"
          and r5["status"] == "partial"
          and all(x.get("warnings") is not None for x in (r1, r2, r3, r4, r5)))
    return check("9 退化：零方差/单样本组/常数多组/空列 → 不崩溃且如实降级", ok,
                 f"status={r1['status']}/{r2['status']}/{r3['status']}/{r4['status']}/{r5['status']}")


# ------------------------------------------------------------ 10 设计识别
def test_detect_design():
    r = np.random.default_rng(51)
    recs = []
    for sp in ("setosa", "versicolor", "virginica"):
        for _ in range(20):
            recs.append({"species": sp, "petal_length": float(r.normal(3, 1)),
                         "sepal_length": float(r.normal(5, 1))})
    clean = make_clean(recs, {"species": "category", "petal_length": "numeric", "sepal_length": "numeric"},
                       units={"petal_length": "cm", "sepal_length": "cm"})
    d1 = sc.detect_design(clean, "比较 species 三组的 petal_length 是否存在差异，先做前提检验。")
    ok1 = d1["type"] == "multi_group" and d1["group_col"] == "species" and d1["value_col"] == "petal_length"
    # wine 形态：class 为数值 1/2/3
    recs2 = [{"class": c, "alcohol": float(r.normal(12 + c, 0.5)), "ash": float(r.normal(2, 0.2))}
             for c in (1, 2, 3) for _ in range(30)]
    clean2 = make_clean(recs2, {"class": "numeric", "alcohol": "numeric", "ash": "numeric"},
                        units={"alcohol": "%", "ash": "%"})
    d2 = sc.detect_design(clean2, "比较不同 class 组之间的 alcohol 差异（多组比较）")
    ok2 = d2["type"] == "multi_group" and d2["group_col"] == "class" and d2["value_col"] == "alcohol"
    # 相关
    recs3 = [{"cement": float(r.uniform(100, 500)), "compressive_strength": float(r.normal(40, 10)),
              "age": float(r.choice([7, 28, 90]))} for _ in range(60)]
    clean3 = make_clean(recs3, {"cement": "numeric", "compressive_strength": "numeric", "age": "numeric"},
                        units={"cement": "kg/m3", "compressive_strength": "MPa", "age": "day"},
                        roles={"compressive_strength": "target_metric"})
    d3 = sc.detect_design(clean3, "研究 cement 与 compressive_strength 之间是否存在关联及相关强度。")
    ok3 = d3["type"] == "correlation" and {d3["x"], d3["y"]} == {"cement", "compressive_strength"}
    # 显式 spec 优先
    d4 = sc.detect_design(clean, "比较 species 组", {}, {"type": "two_group", "group_col": "species",
                                                         "value_col": "petal_length"})
    ok4 = d4["type"] == "two_group" and d4["approach"] == "explicit_spec"
    return check("10 设计识别：三组/数值分组/相关/显式spec", ok1 and ok2 and ok3 and ok4,
                 f"{d1['type']}|{d2['type']}({d2.get('group_col')},{d2.get('value_col')})|{d3['type']}|{d4['type']}")


# ------------------------------------------------------------ 11 列联表
def test_categorical():
    r = np.random.default_rng(61)
    rows = []
    for g, p in (("A", 0.2), ("B", 0.6)):
        for _ in range(80):
            rows.append({"group": g, "outcome": "yes" if r.random() < p else "no"})
    # make_clean 把两列当 category
    clean = make_clean(rows, {"group": "category", "outcome": "category"})
    res = sc.analyze_categorical_assoc(clean, {"type": "categorical_association", "x": "group", "y": "outcome"})
    # 小期望 2x2 → Fisher
    rows2 = [{"group": "A", "outcome": "yes"}] * 2 + [{"group": "A", "outcome": "no"}] * 10 + \
            [{"group": "B", "outcome": "yes"}] * 1 + [{"group": "B", "outcome": "no"}] * 11
    clean2 = make_clean(rows2, {"group": "category", "outcome": "category"})
    res2 = sc.analyze_categorical_assoc(clean2, {"type": "categorical_association", "x": "group", "y": "outcome"})
    ok = (res["status"] == "success" and res["test_name"] == "chi_square"
          and res["effect_size"]["type"] == "cramers_v"
          and res["confidence_interval"]["lower"] <= res["confidence_interval"]["estimate"]
          <= res["confidence_interval"]["upper"]
          and res2["test_name"] == "fisher_exact")
    return check("11 列联表：卡方/Fisher + Cramér's V + bootstrap CI", ok,
                 f"{res['test_name']}/{res2['test_name']} V={res['effect_size']['value']:.3f}")


# ------------------------------------------------------------ 12 契约适配
def test_contract():
    case = {"case_id": "c-demo", "output": {"outputContract": {"fields": [
        {"name": "summary_stats", "type": "object"},
        {"name": "methods", "type": "object"},
        {"name": "effect", "type": "object"},
        {"name": "ci_95", "type": "object"},
        {"name": "narrative", "type": "string"},
        {"name": "changes", "type": "array"},
    ]}}}
    values = {"descriptive": {"x": {"n": 10}}, "method": {"test": "t"}, "effect_size": {"value": 0.5},
              "confidence_interval": {"estimate": 0.5, "lower": 0.1, "upper": 0.9},
              "interpretation": "解释", "changes": [{"a": 1}]}
    contract, src = ca.find_contract(case)
    v2 = align_contract.enrich_values(contract or {}, values)
    result, rep = ca.build_result(case, v2, [], contract or {})
    ok = (bool(contract) and not rep["missing"] and not rep["defaulted_by_type"]
          and result["case_id"] == "c-demo" and result["summary_stats"]["x"]["n"] == 10
          and result["ci_95"]["lower"] == 0.1 and result["narrative"] == "解释")
    return check("12 契约适配：嵌套 outputContract + 语义槽位全覆盖", ok,
                 f"fields={list((contract or {}).keys())} defaulted={rep['defaulted_by_type']}")


def test_outliers_ci():
    recs, clean = two_group_data(71, n1=60, n2=60, m1=10, m2=8, s1=2, s2=2)
    recs[0] = {"group": "A", "value": 300.0}      # 极端伪异常值
    clean = make_clean(recs, {"group": "category", "value": "numeric"}, units={"value": "MPa"})
    d = {"type": "two_group", "group_col": "group", "value_col": "value"}
    res = sc.analyze_two_group(clean, d)
    flags = sc.detect_outliers(clean)
    summ = sc.outlier_summary(clean, flags)
    sens = sc.add_outlier_sensitivity(clean, d, res, flags)
    desc = sc.describe_array([1, 2, 3, 4, 5, 6, 7, 8, 9, 10])
    # 配对偏态 → Wilcoxon 且效应量有 CI
    r = np.random.default_rng(72)
    x = r.normal(10, 2, 30)
    y = x + r.normal(-0.5, 2.0, 30)
    y[0] = x[0] + 25.0                              # 一个极端差值使差值正态性不满足
    recs2 = [{"before": float(x[i]), "after": float(y[i])} for i in range(30)]
    clean2 = make_clean(recs2, {"before": "numeric", "after": "numeric"})
    rp = sc.analyze_paired(clean2, {"type": "paired", "x": "before", "y": "after"})
    eff = rp["effect_size"]
    ok = (len(flags) >= 1 and summ["removed_rows"] == 0
          and len(clean["records"]) == 120                      # 不删除
          and sens is not None and sens.get("test") in ("student_t", "welch_t", "mann_whitney_u")
          and desc["mean_ci95"][0] < desc["mean"] < desc["mean_ci95"][1]
          and rp["test_name"] == "wilcoxon_signed_rank"
          and eff["ci_lower"] is not None and eff["ci_lower"] <= eff["value"] <= eff["ci_upper"])
    return check("13 异常值只标记+敏感性对照；均值CI；Wilcoxon效应量CI", ok,
                 f"flags={len(flags)} removed=0 sens_test={sens.get('test') if sens else None} "
                 f"wilcoxon_rb_ci=[{eff.get('ci_lower')},{eff.get('ci_upper')}]")


def test_contract_json_schema():
    case = {"case_id": "c-schema", "output_contract": {
        "type": "object", "required": ["summary", "stats"],
        "properties": {
            "summary": {"type": "string"},
            "stats": {"type": "object"},
            "effect_size": {"type": "object"},
            "ci": {"type": "object"},
            "narration": {"type": "string"},
        }}}
    values = {"summary": "结论", "descriptive": {"x": {"n": 5}},
              "effect_size": {"value": 0.3},
              "confidence_interval": {"estimate": 0.3, "lower": 0.1, "upper": 0.5},
              "interpretation": "解释"}
    contract, src = ca.find_contract(case)
    v2 = align_contract.enrich_values(contract or {}, values)
    result, rep = ca.build_result(case, v2, [], contract or {})
    ok = (set((contract or {}).keys()) == {"summary", "stats", "effect_size", "ci", "narration"}
          and not rep["missing"] and not rep["defaulted_by_type"]
          and result["stats"]["x"]["n"] == 5 and result["ci"]["lower"] == 0.1
          and result["narration"] == "解释" and result["case_id"] == "c-schema")
    return check("14 JSON-Schema 契约(type/properties/required)适配", ok,
                 f"fields={list((contract or {}).keys())} defaulted={rep['defaulted_by_type']}")


def test_high_missing_and_sqlite():
    fake = {"field_profile": [
        {"field": "a", "missing_rate": 0.25, "n_missing": 25, "n_rows": 100},
        {"field": "b", "missing_rate": 0.60, "n_missing": 60, "n_rows": 100},
        {"field": "c", "missing_rate": 0.05, "n_missing": 5, "n_rows": 100},
    ]}
    hm = sc.high_missing_fields(fake)
    ok1 = ([x["field"] for x in hm] == ["a", "b"]
           and hm[0]["severity"] == "warn" and hm[1]["severity"] == "severe")
    import sqlite3
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "multi.sqlite")
        con = sqlite3.connect(p)
        con.execute("CREATE TABLE small (v REAL)")
        con.execute("INSERT INTO small VALUES (1.0)")
        con.execute("CREATE TABLE big (x REAL, y REAL)")
        con.executemany("INSERT INTO big VALUES (?, ?)", [(float(i), float(i * 2)) for i in range(15)])
        con.commit()
        con.close()
        tbl = sc.read_sqlite(p)
    ok2 = (tbl["meta"]["table_chosen"] == "big" and len(tbl["meta"]["tables"]) == 2
           and tbl["header"] == ["x", "y"] and len(tbl["rows"]) == 15)
    return check("15 高缺失告警阈值(20%/50%) + SQLite 多表选主表", ok1 and ok2,
                 f"hm={[(x['field'], x['severity']) for x in hm]} table={tbl['meta'].get('table_chosen')} tables={len(tbl['meta'].get('tables', []))}")


TESTS = [test_student_t, test_welch_t, test_mann_whitney, test_anova, test_kw, test_paired,
         test_correlation, test_cleaning, test_degenerate, test_detect_design,
         test_categorical, test_contract, test_outliers_ci, test_contract_json_schema,
         test_high_missing_and_sqlite]


def main():
    results = []
    for fn in TESTS:
        try:
            r = fn()
        except Exception as e:
            import traceback
            r = {"name": fn.__name__, "pass": False,
                 "detail": f"异常: {e} | {traceback.format_exc().splitlines()[-1]}"}
        results.append(r)
        print(f"[{'PASS' if r['pass'] else 'FAIL'}] {r['name']}  — {r['detail']}")
    n_pass = sum(1 for r in results if r["pass"])
    print(f"\n自测结果: {n_pass}/{len(results)} 通过")
    return 0 if n_pass == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
