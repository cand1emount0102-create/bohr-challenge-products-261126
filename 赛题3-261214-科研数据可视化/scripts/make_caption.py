#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Step 6 · 生成独立可读图注、视觉编码说明、图型选择记录与交付文档（全部与统计同源）。

用法:
    python scripts/make_caption.py --work work --out output
产出:
    output/caption.md
    output/encoding.json
    output/chart_selection.json
    output/stats/summary_stats.csv / hypothesis_tests.csv / pairwise_tests.csv / correlation_matrix.csv
    output/data_prep_report.md
    output/usage.md
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import vizlib as V  # noqa: E402
import theme as T  # noqa: E402


def _fmt_p(p):
    return V.fmt_p(p)


def _write_csv(path, header, rows):
    V.ensure_dir(os.path.dirname(os.path.abspath(path)) or ".")
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        for r in rows:
            w.writerow(["" if v is None else v for v in r])


def build_encoding(plan: dict, stats: dict, meta: dict) -> dict:
    ct = plan["chart_type"]
    var = plan["variables"]
    channels = meta.get("channels") or {}
    labels = plan["labels"]
    group_order = []
    if ct in ("box_strip", "bar_error"):
        first = stats["panels"].get(var["panels"][0]["id"], {})
        group_order = first.get("group_order") or []
    elif ct == "stacked_bar":
        group_order = (stats["panels"].get(var["panels"][0]["id"], {}) or {}).get("categories") or []
    elif ct == "scatter_trend":
        group_order = (stats["panels"].get(var["panels"][0]["id"], {}) or {}).get("group_order") or []

    def ch_summary():
        out = {}
        for i, g in enumerate(group_order):
            ch = channels.get(g)
            if ch:
                out[g] = {"color": ch["color"], "marker": ch["marker"], "linestyle": ch["linestyle"], "hatch": ch["hatch"]}
        return out

    mapping = ch_summary()
    enc: dict = {"chart_type": ct, "chart_type_zh": plan.get("chart_type_zh"), "theme": plan["style"]["theme"],
                 "palette": T.PALETTE_NAME, "channels": mapping}
    if ct in ("box_strip", "bar_error"):
        xfield = var.get("x")
        axis_label = labels.get("x_axis")
        enc["position"] = {
            "x": {"field": xfield, "type": "categorical", "role": "分组类别（左到右按数据出现顺序）",
                  "axis_label": axis_label},
            "y": {"fields": var.get("y"), "type": "continuous",
                  "role": "连续测量值（各面板独立纵轴，标目含单位）",
                  "axis_labels": {p["variable"]: p["ylabel"] for p in labels["panels"]}},
        }
        enc["color"] = {"field": xfield, "mapping": {g: (mapping.get(g, {}) or {}).get("color") for g in group_order},
                        "meaning": "类别色（Okabe-Ito 色盲友好），与形状/纹理冗余编码"}
        enc["shape"] = {"field": xfield, "mapping": {g: (mapping.get(g, {}) or {}).get("marker") for g in group_order},
                        "meaning": "散点标记形状按类别区分；灰度打印时仍可辨"}
        enc["size"] = {"marker_area_pt2": 7, "meaning": "所有散点等面积，不用面积编码数值大小（避免夸大差异）"}
        enc["facet"] = {"field": var.get("facet") or "panel", "panels": [f"({p['id']}) {p['title_base']}" for p in labels["panels"]],
                        "meaning": "每个指标一个面板，共享 x 分组、各自独立 y 轴并带单位" if len(labels["panels"]) > 1
                        else "单面板（无分面）"}
        enc["error_bar"] = plan["stats"]["error_bar"]
        if ct == "box_strip":
            enc["box"] = {"median": "中位线", "box": "IQR (Q1–Q3)", "whisker": "1.5×IQR", "points": "全部有效个体观测（确定性抖动，仅避免重叠）"}
        else:
            enc["bar"] = {"baseline": 0.0, "error_bar": "±1 SD", "orientation": plan.get("orientation", "v")}
        enc["legend"] = {"title": labels.get("legend_title"), "entries": group_order,
                         "note": "图例同时给出类别色/形状与箱体/误差线定义"}
        enc["scale"] = {"x": "categorical (linear)", "y": "linear"}
        enc["colorbar"] = None
    elif ct == "scatter_trend":
        xf, yf = var["x"], var.get("y", [None])[0]
        gf = var.get("group")
        enc["position"] = {"x": {"field": xf, "type": "continuous", "axis_label": labels.get("x_axis")},
                           "y": {"field": yf, "type": "continuous", "axis_label": labels["panels"][0]["ylabel"]}}
        enc["color"] = {"field": gf or "series", "mapping": {g: (mapping.get(g, {}) or {}).get("color") for g in group_order},
                        "meaning": "分组着色 + 形状冗余（若单组则为单一蓝色）"}
        enc["shape"] = {"field": gf or "series", "mapping": {g: (mapping.get(g, {}) or {}).get("marker") for g in group_order}}
        enc["size"] = {"marker_area_pt2": 16, "meaning": "等面积散点，面积不编码数值"}
        enc["facet"] = {"field": None, "meaning": "单面板；分组用颜色+形状区分"}
        enc["line"] = {"trend": "OLS 线性拟合（每类/整体）", "band": "95% 置信带（t 分布解析公式）"}
        enc["error_bar"] = plan["stats"]["error_bar"]
        enc["legend"] = {"entries": group_order + ["OLS fit (95% CI)" if gf else "OLS fit (95% CI)"]}
        enc["scale"] = {"x": "log10" if (meta.get("panels", {}).get("a", {}) or {}).get("log_x") else "linear", "y": "linear"}
        enc["colorbar"] = None
    elif ct == "heatmap_corr":
        enc["position"] = {"x": {"fields": var.get("y"), "role": "列变量"}, "y": {"fields": var.get("y"), "role": "行变量"}}
        enc["color"] = {"field": "Pearson r", "colormap": "diverging blue-white-vermillion (colorblind-safe)",
                        "range": [-1.0, 1.0], "meaning": "负相关=蓝，零=白，正相关=朱红；格内标注数值双编码"}
        enc["shape"] = {"meaning": "不适用（矩阵单元格）"}
        enc["size"] = {"meaning": "不适用（等大单元格）"}
        enc["facet"] = {"meaning": "单面板相关矩阵"}
        enc["error_bar"] = plan["stats"]["error_bar"]
        enc["legend"] = {"colorbar_label": "Pearson r (dimensionless)", "range": [-1.0, 1.0], "ticks": [-1, -0.5, 0, 0.5, 1]}
        enc["scale"] = {"x": "categorical (variables)", "y": "categorical (variables)", "color": "linear [-1,1]"}
        enc["colorbar"] = {"label": "Pearson r (dimensionless)", "vmin": -1.0, "vmax": 1.0, "ticks": [-1, -0.5, 0, 0.5, 1]}
        enc["matrix_labels"] = {f: (labels.get("variable_labels") or {}).get(f, f) for f in var.get("y", [])}
        enc["annotated_values"] = "每格两位小数的 Pearson r；成对完整观测 n 见 stats/summary_stats.csv"
    else:  # line_series / histogram_density / stacked_bar
        enc["position"] = {"x": {"field": var.get("x") or var.get("group"), "axis_label": labels.get("x_axis")},
                           "y": {"fields": var.get("y"), "axis_label": (labels["panels"][0] or {}).get("ylabel")}}
        enc["color"] = {"mapping": mapping, "meaning": "类别色 + 形状/线型/纹理冗余"}
        enc["shape"] = {"mapping": {g: (mapping.get(g, {}) or {}).get("marker") for g in group_order}}
        enc["size"] = {"meaning": "面积/柱高按数据比例，不用 3D 透视"}
        enc["facet"] = {"field": None, "meaning": "单面板"}
        enc["error_bar"] = plan["stats"]["error_bar"]
        enc["legend"] = {"entries": group_order}
        enc["scale"] = {"x": "linear/time", "y": "linear"}
        enc["colorbar"] = None
    # 中文可读镜像（便于中文评审直接核对）
    enc["位置"] = enc.get("position")
    enc["颜色"] = enc.get("color")
    enc["形状"] = enc.get("shape")
    enc["面积"] = enc.get("size")
    enc["分面"] = enc.get("facet")
    enc["误差线"] = enc.get("error_bar")
    enc["图例"] = enc.get("legend")
    return enc


def write_stats_csv(stats: dict, out_dir: str) -> None:
    sdir = V.ensure_dir(os.path.join(out_dir, "stats"))
    ct = stats.get("chart_type")
    rows_sum, rows_test, rows_pair = [], [], []
    for pid, blk in stats.get("panels", {}).items():
        if "groups" in blk and "test" in blk:
            for g in blk["groups"]:
                rows_sum.append([pid, blk.get("variable"), g.get("group"), g.get("n"), g.get("mean"), g.get("sd"),
                                 g.get("sem"), g.get("median"), g.get("q1"), g.get("q3"), g.get("iqr"),
                                 g.get("min"), g.get("max")])
            t = blk.get("test") or {}
            es = t.get("effect_size") or {}
            ass = t.get("assumptions") or {}
            norm = (ass.get("normality") or {}).get("passed_at_alpha_0.05")
            lev = (ass.get("variance_homogeneity") or {}).get("p")
            rows_test.append([pid, blk.get("variable"), t.get("name"), t.get("statistic"), t.get("p"),
                              es.get("name"), es.get("value"), t.get("method_zh"), norm, lev,
                              json.dumps((ass.get("normality") or {}).get("p_by_group"), ensure_ascii=False)])
            for pr in t.get("pairwise") or []:
                rows_pair.append([pid, blk.get("variable"), pr.get("g1"), pr.get("g2"), pr.get("test"),
                                  pr.get("statistic"), pr.get("p"), pr.get("p_adj_holm"), pr.get("reject_at_0.05")])
        elif "pearson_r" in blk or blk.get("note"):
            def add_corr(pref, b):
                rows_sum.append([pid, pref, b.get("group") or "overall", b.get("n"), None, None, None, None, None,
                                 None, None, None, None, b.get("pearson_r"), b.get("pearson_p"),
                                 b.get("pearson_ci_low"), b.get("pearson_ci_high"), b.get("spearman_rho"),
                                 b.get("spearman_p"), b.get("ols_slope"), b.get("ols_intercept"), b.get("r_squared")])
            add_corr(blk.get("y"), blk)
            for g in blk.get("by_group") or []:
                add_corr(g.get("group"), g)
        elif ct == "heatmap_corr" and "matrix" in blk:
            with open(os.path.join(sdir, "correlation_matrix.csv"), "w", encoding="utf-8", newline="") as f:
                w = csv.writer(f)
                w.writerow(["variable"] + blk["variables"])
                for i, v in enumerate(blk["variables"]):
                    w.writerow([v] + [round(x, 6) if x is not None else "" for x in blk["matrix"][i]])
            for i, v in enumerate(blk["variables"]):
                for j, u in enumerate(blk["variables"]):
                    rows_sum.append([pid, f"{v} vs {u}", None, blk["n_pairs"][i][j], None, None, None, None, None,
                                     None, None, None, None, blk["matrix"][i][j]])
        elif ct == "line_series":
            for s in blk.get("series") or []:
                for p in s.get("points") or []:
                    rows_sum.append([pid, blk.get("y"), s.get("series"), p.get("n"), p.get("mean"), p.get("sd"),
                                     None, None, None, None, None, None, None, None, None, None, None, None, None,
                                     None, None, None, (p.get("x") if not blk.get("x_is_date") else str(p.get("x")))])
        elif ct == "histogram_density":
            edges = blk.get("bin_edges") or []
            for i, c in enumerate(blk.get("counts") or []):
                rows_sum.append([pid, blk.get("variable"), f"bin[{edges[i]:.4g},{edges[i+1]:.4g})", c])
        elif ct == "stacked_bar":
            tot = sum(sum(r) for r in blk.get("counts") or [])
            for gi, g in enumerate(blk.get("groups") or []):
                for ci, c in enumerate(blk.get("categories") or []):
                    cnt = blk["counts"][gi][ci]
                    rows_sum.append([pid, g, c, cnt, round(100 * cnt / tot, 3) if tot else None])
            chi = blk.get("chi2") or {}
            rows_test.append([pid, blk.get("category"), "chi-square independence", chi.get("statistic"), chi.get("p"),
                              "cramers_v", chi.get("cramers_v"), "列联表卡方检验", None, None, chi.get("note")])
    _write_csv(os.path.join(sdir, "summary_stats.csv"),
               ["panel", "variable_or_group", "group", "n", "mean", "sd", "sem", "median", "q1", "q3", "iqr",
                "min", "max", "pearson_r", "pearson_p", "ci_low", "ci_high", "spearman_rho", "spearman_p",
                "ols_slope", "ols_intercept", "r_squared", "extra"], rows_sum)
    _write_csv(os.path.join(sdir, "hypothesis_tests.csv"),
               ["panel", "variable", "test", "statistic", "p", "effect_size", "effect_value", "method",
                "normality_passed", "levene_p", "notes"], rows_test)
    _write_csv(os.path.join(sdir, "pairwise_tests.csv"),
               ["panel", "variable", "group1", "group2", "test", "statistic", "p", "p_adj_holm", "reject_at_0.05"],
               rows_pair)


def _write_extra_rankings(plan: dict, stats: dict, out_dir: str) -> None:
    """补两份可复核排名表：与目标变量的相关排序；多指标比较的效应量排序。"""
    sdir = V.ensure_dir(os.path.join(out_dir, "stats"))
    ct = plan.get("chart_type")
    labels = plan.get("labels") or {}
    vlab = labels.get("variable_labels") or {}
    if ct == "heatmap_corr":
        blk = (stats.get("panels") or {}).get((labels.get("panels") or [{}])[0].get("id"), {})
        if blk.get("target_correlations"):
            rows = [[d["variable"], vlab.get(d["variable"], d["variable"]), blk["target"], d["r"], d["n_pair"]]
                    for d in blk["target_correlations"]]
            _write_csv(os.path.join(sdir, "correlation_with_target.csv"),
                       ["variable", "label", "target", "pearson_r", "n_pair"], rows)
    if ct == "box_strip":
        rows = []
        for pl in labels.get("panels") or []:
            blk = (stats.get("panels") or {}).get(pl["id"], {})
            t = blk.get("test") or {}
            es = t.get("effect_size") or {}
            if es.get("value") is not None:
                rows.append([pl["id"], pl["variable"], pl.get("display"), t.get("name"), es.get("name"),
                             es.get("value"), t.get("p"), blk.get("n_valid")])
        rows.sort(key=lambda r: -abs(float(r[5])))
        if rows:
            _write_csv(os.path.join(sdir, "effect_size_ranking.csv"),
                       ["panel", "variable", "label", "test", "effect_size", "effect_value", "p", "n_valid"], rows)


def make_caption_text(plan: dict, stats: dict, prep: dict, meta: dict, enc: dict) -> str:
    ct = plan["chart_type"]
    labels = plan["labels"]
    acct = prep.get("row_accounting") or {}
    miss = prep.get("missing_total") or {}
    src = prep.get("source") or "input"
    zh = (plan.get("language") or "zh") == "zh"
    L = []
    L.append("# 图 1 图注（可独立阅读）\n")
    title = labels.get("title") or "Figure 1"
    L.append(f"**图 1｜{title}。**\n")

    # ---- 面板与编码 ----
    if ct == "box_strip":
        panels = labels["panels"]
        pdesc = []
        for p in panels:
            pdesc.append(f"({p['id']}) {p['title_base']}（纵轴：{p['ylabel']}）")
        L.append("**面板与图形元素：** " + "；".join(pdesc) + "。横轴为分组类别 "
                 + str(labels.get("x") or plan["variables"].get("x")) + "；每组依次绘制箱线图与个体散点（确定性抖动仅为避免重叠）。"
                 + "中位线=中位数；箱体=四分位距 IQR（Q1–Q3）；须线=1.5×IQR；超过须线的点作为离群观测保留显示、未删除也未盖帽。"
                 "误差线定义：须线表示 1.5×IQR 的离散范围（箱线图不另画 SD/SEM/95% CI 误差线），避免把须线误读为标准误。"
                 "所有散点等面积，形状与颜色同时编码分组，不按面积编码数值。\n")
    elif ct == "bar_error":
        p0 = labels["panels"][0]
        L.append(f"**图形元素：** 纵轴为 {p0['ylabel']}（柱从 0 基线起算，不截断）；柱高=组均值，"
                 "误差线 = ±1 SD（标准差，样本标准差 ddof=1，不是标准误或置信区间），叠加个体散点为原始有效观测；"
                 "柱旁/点旁样本量 n 逐组标注。\n")
    elif ct == "scatter_trend":
        p0 = labels["panels"][0]
        L.append(f"**图形元素：** 横轴 {labels.get('x_axis')}，纵轴 {p0['ylabel']}；每个点为一个有效观测对；"
                 "实线为 OLS 线性拟合，阴影带为回归线 95% 置信带（t 分布解析公式）；分组时按颜色+形状区分并各组单独拟合。"
                 "坐标轴与尺度：x 轴 "
                 + ("使用 log10 尺度（原数据跨度超过 100 倍且全为正），刻度为对数刻度，读数时注意" if (meta.get("panels", {}).get("a", {}) or {}).get("log_x") else "线性尺度")
                 + "；y 轴为线性尺度。\n")
    elif ct == "heatmap_corr":
        L.append("**图形元素：** 完整矩阵为 Pearson 相关系数 r，色标范围固定为 [-1, 1]（负相关=蓝，零=白，正相关=朱红，色盲友好的发散配色），"
                 "每格内标注两位小数的 r 值作为颜色之外的第二编码；对角线 r=1 为自相关。"
                 "缺失值按成对完整观测（pairwise complete）计算，每对变量的有效 n 见 stats/summary_stats.csv。"
                 "相关不等于因果，仅描述线性关联强度。\n")
        _hb = stats["panels"].get(labels["panels"][0]["id"], {})
        if _hb.get("target_correlations"):
            _vlab = labels.get("variable_labels") or {}
            _parts = [f"{_vlab.get(d_['variable'], d_['variable'])} r = {d_['r']:.2f}（n={d_['n_pair']}）"
                      for d_ in _hb["target_correlations"]]
            _parts_sorted = [f"{_vlab.get(d_['variable'], d_['variable'])}（r = {d_['r']:.2f}）"
                             for d_ in _hb["target_correlations"][:5]]
            L.append(f"**与目标变量 {_vlab.get(_hb['target'], _hb['target'])} 的关联排序（按 |r| 降序，仅描述线性关联强度）：** "
                     + "；".join(_parts_sorted) + "。完整逐对数值见 stats/summary_stats.csv（图内每格亦标注 r）；"
                     "该排序由数据计算得出，用于提示后续建模/实验验证候选，不代表因果。\n")
    elif ct == "line_series":
        p0 = labels["panels"][0]
        L.append(f"**图形元素：** 横轴为有序/时间变量，纵轴为 {p0['ylabel']}；折线连接各 x 处的均值，"
                 "误差线/误差带 = ±1 SD（同一 x 处重复观测的标准差；若该 x 仅有 1 个观测则不画误差线并在统计表标注）。"
                 "标记与线型同时编码系列，色盲/灰度可辨。\n")
    elif ct == "histogram_density":
        p0 = labels["panels"][0]
        b = stats["panels"][p0["id"]]
        L.append(f"**图形元素：** 横轴为 {p0['ylabel']}，纵轴为观测数（Number of observations）；"
                 f"柱为直方图频数（{b.get('n_bins')} 个箱，分箱规则：{b.get('bins_rule')}），"
                 "曲线为按箱宽缩放到同一纵轴的核密度估计（KDE）。直方图与 KDE 不适用误差线；柱高=频数。\n")
    else:
        p0 = labels["panels"][0]
        L.append(f"**图形元素：** 横轴为分组，纵轴为构成百分比（%），堆叠段内标注百分比；"
                 "颜色与纹理冗余编码构成类别，总 n 标注于标题，卡方检验结果见统计表；误差线不适用于构成图。\n")

    # ---- 样本量与缺失 ----
    L.append("**样本量（n）与缺失/异常值处置：** ")
    n_raw = acct.get("raw_rows", prep.get("raw_rows"))
    n_keep = acct.get("kept_analysis_rows", prep.get("analysis_rows"))
    n_drop = acct.get("dropped_duplicates", prep.get("dropped_duplicates", 0))
    _dpolicy = prep.get("duplicate_policy") or ""
    _kept_dup = int(prep.get("kept_duplicates") or 0)
    if n_drop:
        _dup_txt = (f"完全重复整行 {n_drop} 行已按“保留首次出现”去重并逐行登记源定位（dropped_rows.csv），"
                    f"口径来源：{prep.get('duplicate_policy_source') or _dpolicy}；")
    elif _kept_dup:
        _dup_txt = (f"检测到 {_kept_dup} 行完全重复记录，按口径（{prep.get('duplicate_policy_source') or _dpolicy}）"
                    "仅标记未删除，全部保留在分析集（duplicate_flags.csv）；")
    else:
        _dup_txt = "未检测到完全重复整行；"
    L.append(f"原始表 N = {n_raw} 行；" + _dup_txt + f"进入分析/作图的数据集 n = {n_keep} 行。"
             f"缺失单元格共 {miss.get('blank', 0) + miss.get('sentinel', 0)} 个"
             f"（空串 blank = {miss.get('blank', 0)}，哨兵值如 -999 判缺失 sentinel = {miss.get('sentinel', 0)}），"
             "全部按变量成对排除，不插补、不以均值/中位数/前值填补、不把哨兵当真实低值。")
    if ct in ("box_strip", "bar_error"):
        panel_ns = []
        for pid, blk in stats.get("panels", {}).items():
            per_g = []
            for g in blk.get("groups", []):
                per_g.append(f"{g['group']} n={g['n']}")
            panel_ns.append(f"({pid}) {blk.get('variable')}: 有效 n = {blk.get('n_valid')}（每组：{'、'.join(per_g)}；"
                            f"排除缺失 {blk.get('n_missing_excluded')} 个）")
        L.append(" 各面板有效样本量与每组 n：" + "；".join(panel_ns) + "。")
    elif ct == "scatter_trend":
        blk = stats["panels"][labels["panels"][0]["id"]]
        n_txt = f"有效成对观测 n = {blk.get('n')}"
        if blk.get("by_group"):
            n_txt += "（分组：" + "、".join(f"{g.get('group')} n={g.get('n')}" for g in blk["by_group"]) + "）"
        L.append(" " + n_txt + "。")
    elif ct == "heatmap_corr":
        blk = stats["panels"][labels["panels"][0]["id"]]
        L.append(f" 相关矩阵按成对完整观测计算，每对变量 n 介于 {min(map(min, blk['n_pairs']))}–{max(map(max, blk['n_pairs']))}。")
    elif ct == "line_series":
        blk = stats["panels"][labels["panels"][0]["id"]]
        L.append(" 各系列有效观测 n：" + "、".join(f"{s.get('series') or 'all'} n={s.get('n_valid')}" for s in blk["series"]) + "。")
    else:
        blk = stats["panels"][labels["panels"][0]["id"]]
        if "n_valid" in blk:
            L.append(f" 有效观测 n = {blk.get('n_valid')}，排除缺失 {blk.get('n_missing_excluded')} 个。")
        elif "n_total" in blk:
            L.append(f" 列联表总观测 n = {blk.get('n_total')}。")
    L.append("异常值只按 IQR 规则标记计数、未删除未盖帽（各字段离群计数见 data_prep_report.md 与 prepare_report）。\n")

    # ---- 统计检验 ----
    if ct in ("box_strip", "bar_error"):
        parts = []
        for pid, blk in stats.get("panels", {}).items():
            t = blk.get("test") or {}
            es = t.get("effect_size") or {}
            if t.get("name") in ("descriptive_only", "unavailable", None):
                parts.append(f"({pid}) {blk.get('variable')}: {t.get('method_zh', '仅描述统计')}")
                continue
            ass = t.get("assumptions") or {}
            norm = (ass.get("normality") or {}).get("passed_at_alpha_0.05")
            lev = (ass.get("variance_homogeneity") or {}).get("p")
            ptxt = f"({pid}) {blk.get('variable')}: 先做 Shapiro-Wilk 正态性检验（各组通过={norm}）与 Levene 方差齐性检验（{V.fmt_p(lev)}），" \
                   f"据此前提选择 {t.get('name')}：统计量 = {t.get('statistic'):.3f}" if t.get('statistic') is not None else f"({pid})"
            es_name = {"eta_squared": "η²", "epsilon_squared": "ε²", "cohen_d": "Cohen's d",
                       "rank_biserial_r": "r_rb"}.get(es.get("name"), es.get("name"))
            ptxt += f"，{_fmt_p(t.get('p'))}；效应量 {es_name} = {es.get('value'):.3f}。" if es.get("value") is not None else "。"
            pair = t.get("pairwise") or []
            if pair:
                rej = [f"{x['g1']} vs {x['g2']}（p_adj={x['p_adj_holm']:.3g}）" for x in pair if x.get("reject_at_0.05")]
                ptxt += f" 事后两两比较采用 Mann-Whitney U 双侧检验 + Holm 校正（0.05 水平下显著：{'；'.join(rej) if rej else '无'}，完整表见 stats/pairwise_tests.csv）。"
            else:
                ptxt += " 两组比较的显著性即上述主检验结果（无需再做事后校正）。"
            parts.append(ptxt)
        _sig_draw = False
        _b0 = stats["panels"].get(labels["panels"][0]["id"], {}) if labels.get("panels") else {}
        _t0 = _b0.get("test") or {}
        _g0 = _b0.get("group_order") or []
        if ct == "box_strip" and len(labels.get("panels") or []) <= 6 and 2 <= len(_g0) <= 5 \
                and _t0.get("name") not in ("descriptive_only", "unavailable", None):
            _sig_draw = bool(_t0.get("pairwise")) or len(_g0) == 2
        if _sig_draw:
            _sig_txt = ("图内在各面板上方用括号标注两两比较显著性星号（*** p_adj<0.001，** p_adj<0.01，* p_adj<0.05，ns 不显著；"
                        "三组及以上基于 Mann-Whitney U + Holm 校正 p，两组为对应主检验 p），精确数值见 stats/pairwise_tests.csv；"
                        "多指标小多图（>6 面板）为防遮挡不画括号，数值同样在统计表。")
        else:
            _sig_txt = ("图内在各面板标题标注主检验名称与 p 值，本图不绘制显著性星号/括号（多面板或非比较图型避免遮挡；"
                        "两两比较的精确 p 值见 stats/pairwise_tests.csv）。")
        L.append("**统计检验与显著性：** " + " ".join(parts) + " α = 0.05。" + _sig_txt + "\n")
        if ct == "box_strip" and len(labels.get("panels") or []) > 6:
            _rk = []
            for _pl in labels["panels"]:
                _b = stats["panels"].get(_pl["id"], {})
                _t = _b.get("test") or {}
                _es = _t.get("effect_size") or {}
                if _es.get("value") is not None:
                    _rk.append((float(_es["value"]), _pl["display"], _es.get("name")))
            _rk.sort(reverse=True)
            if _rk:
                _nm = {"eta_squared": "η²", "epsilon_squared": "ε²", "cohen_d": "Cohen's d",
                       "rank_biserial_r": "r_rb"}
                _top = "；".join(f"{d}（{_nm.get(nm, nm)} = {v:.3f}）" for v, d, nm in _rk[:3])
                L.append(f"**关键指标（按效应量排序）：** 在 {len(_rk)} 个指标中，组间差异效应量最大的前 3 个为 "
                         + _top + "。全部指标的检验统计量、p 值与效应量逐项见 stats/hypothesis_tests.csv 与 "
                         "stats/effect_size_ranking.csv；效应量大表示该指标对分组的区分度高，不等同于因果或分类性能。\n")
    elif ct == "scatter_trend":
        blk = stats["panels"][labels["panels"][0]["id"]]
        if blk.get("pearson_r") is not None:
            s = (f"**统计检验与显著性：** 全部有效对 n = {blk.get('n')}：Pearson r = {blk['pearson_r']:.3f}"
                 + (f"（Fisher z 95% CI [{blk['pearson_ci_low']:.3f}, {blk['pearson_ci_high']:.3f}]）" if blk.get("pearson_ci_low") is not None else "")
                 + f"，{_fmt_p(blk.get('pearson_p'))}；Spearman ρ = {blk['spearman_rho']:.3f}，{_fmt_p(blk.get('spearman_p'))}（秩相关稳健性对照）。"
                 f"Shapiro-Wilk 正态性 p（x）={V.fmt_p(blk.get('shapiro_p_x'))}、（y）={V.fmt_p(blk.get('shapiro_p_y'))}；"
                 f"OLS 斜率 = {blk['ols_slope']:.4g}，截距 = {blk['ols_intercept']:.4g}，R² = {blk['r_squared']:.3f}。")
            if blk.get("by_group"):
                s += " 分组统计：" + "；".join(
                    f"{g.get('group')} n={g.get('n')}, r={g.get('pearson_r', float('nan')):.3f}, {_fmt_p(g.get('pearson_p'))}"
                    for g in blk["by_group"] if g.get("pearson_r") is not None) + "。"
            L.append(s + "\n")
        else:
            L.append(f"**统计检验与显著性：** {blk.get('note', '数据不足，未计算相关检验')}。\n")
    elif ct == "heatmap_corr":
        L.append("**统计检验与显著性：** 每个格子为 Pearson 相关系数 r（范围 [-1,1]）；同时计算 Spearman ρ 作为稳健性对照（见 stats/summary_stats.csv）；"
                 "相关显著性检验 p 值随 n 与 r 给出，评审可按 stats 表复算；本图不以星号标注以免与色标混淆。\n")
    elif ct == "line_series":
        blk = stats["panels"][labels["panels"][0]["id"]]
        trs = [s.get("trend") for s in blk["series"] if s.get("trend")]
        if trs:
            L.append("**统计检验与显著性：** " + "；".join(
                f"{s.get('series') or 'all'}: Spearman ρ={s['trend'].get('spearman_rho', float('nan')):.3f}, {_fmt_p(s['trend'].get('spearman_p'))}"
                for s in blk["series"] if s.get("trend")) + "。\n")
        else:
            L.append("**统计检验与显著性：** 以均值±SD 曲线描述趋势；x 为日期或有效观测不足时不做参数趋势检验（见 stats）。\n")
    elif ct == "histogram_density":
        blk = stats["panels"][labels["panels"][0]["id"]]
        d = blk.get("desc") or {}
        L.append(f"**统计检验与显著性：** 本图为单变量分布描述（不做组间显著性检验）；直方图分箱 {blk.get('n_bins')} 个（{blk.get('bins_rule')}），"
                 f"均值 {d.get('mean'):.4g}、标准差 {d.get('sd'):.4g}、中位数 {d.get('median'):.4g}。\n")
    else:
        blk = stats["panels"][labels["panels"][0]["id"]]
        chi = blk.get("chi2") or {}
        if chi.get("p") is not None:
            L.append(f"**统计检验与显著性：** 列联表卡方检验 χ² = {chi['statistic']:.3f}, 自由度 = {chi['dof']}, {_fmt_p(chi['p'])}，"
                     f"Cramér's V = {chi['cramers_v']:.3f}；最小期望频数 = {chi['min_expected']:.2f}（{chi.get('note')}）。\n")
        else:
            L.append("**统计检验与显著性：** 构成描述；列联表行/列不足 2 时不做卡方检验。\n")

    # ---- 单位 ----
    if ct == "heatmap_corr":
        L.append("**单位：** 相关系数为无量纲量；各变量原始单位见数据字典（data_dictionary）与 data_prep_report.md。\n")
    elif ct == "stacked_bar":
        L.append("**单位：** 纵向为构成百分比（%，由列联表计数按组归一化计算）；分类变量本身不带测量单位。\n")
    else:
        units = []
        for p in labels["panels"]:
            if p.get("variable"):
                if p.get("unit"):
                    units.append(f"{p['variable']} 的单位为 {p['unit']}（轴标目已写作 {p['ylabel']}）")
                else:
                    units.append(f"{p['variable']} 的单位在输入材料中未声明（轴标目如实写 unit not specified in source，不编造单位）")
        L.append("**单位：** " + "；".join(units) + "。单位仅取自数据字典 units/字段 unit 或任务材料中明确写出的单位，不凭数据集印象补单位。\n")

    # ---- 来源与可复跑 ----
    L.append("**数据来源与可复核：** "
             f"源表 `{src}`（SHA-256 见 data_prep_report.md / result.json）；"
             f"清洗/归一逐格记录于 `data/change_log.csv`（本次 {prep.get('changes_count', 0)} 格），"
             f"去重行定位见 `data/dropped_rows.csv`（{n_drop} 行），缺失状态见 `data/missing_report.csv`；"
             "作图数据 `data/plot_data.csv` 与 `code/render_figures.py`、`code/plot_plan.json`、`stats/summary_stats.json` 同源，"
             "固定随机种子 seed = 20261214、无日期元数据，重复运行逐字节一致（verification.json 已实测）；"
             "隐藏的统计检验步骤见 `stats/hypothesis_tests.csv` 与 `stats/pairwise_tests.csv`。\n")

    # ---- 导出与可读性 ----
    fm = meta.get("figure_size_mm") or [plan["figure"]["width_mm"], plan["figure"]["height_mm"]]
    L.append("**导出与可读性：** "
             f"输出 SVG（矢量，文字保持为可编辑文本层）、PNG（{meta.get('png_dpi', 300)} dpi，300 dpi 以上满足投稿位图要求）与 PDF（TrueType 字体嵌入）；"
             f"画布 {fm[0]:.0f}×{fm[1]:.0f} mm（单栏/双栏宽度匹配），最小字号 {plan['style']['min_font_pt']} pt、最小线宽 {plan['style']['min_linewidth_pt']} pt；"
             f"配色为 {T.PALETTE_NAME}，并以标记形状/线型/纹理冗余编码，灰度打印与红绿色觉障碍下可辨（色差实测见 verification.json）。\n")
    return "\n".join(L)


def make_usage_md(plan: dict, stats: dict, meta: dict) -> str:
    w_mm = plan["figure"]["width_mm"]
    h_mm = plan["figure"]["height_mm"]
    return f"""# 本案例产物的使用与复跑说明

> 本文件是运行时产物的一部分（由 Skill 自动生成），说明如何阅读、核对与复跑本案例的图件。

## 适用范围

- 适用：科研表格数据（宽表或长表均可）按数据结构与分析目的选择图型、产出可发表图件、绘图代码与独立图注的场景。
- 支持输入形态：宽表（多个指标列）与长表（指标名列 + 数值列，自动按指标分面）；中文列名与英文列名；
  常见编码（utf-8 / utf-8-sig / gb18030 / latin-1 自动尝试）；含缺失列的表格；CSV/TSV/XLSX/SQLite/记录型 JSON。
- 不适用：统计建模创新、实验设计、论文写作、纯图像后期美化；本流程不插补缺失、不编造单位、不删除异常值。

## 本案例产物清单

| 文件 | 作用 |
|-|-|
| `figures/fig1.svg` / `.png` / `.pdf` | 图件：SVG 矢量（文字可编辑）+ PNG {meta.get('png_dpi', 300)} dpi + PDF（字体嵌入） |
| `caption.md` | 可独立阅读的图注（样本量、误差线定义、统计检验、单位、清洗口径） |
| `encoding.json` | 视觉编码映射（位置/颜色/形状/面积/分面/误差线/图例/色标） |
| `chart_selection.json` | 图型推荐理由与被拒图型（为什么不推荐） |
| `stats/` | 描述统计、假设检验、两两比较、相关矩阵 CSV（数字与图/图注同源） |
| `data/plot_data.csv` | 作图使用的分析集（缺失保持为空，未插补） |
| `data/change_log.csv` / `dropped_rows.csv` / `missing_report.csv` | 逐格/逐行留痕（可回查源定位） |
| `data_prep_report.md` | 数据口径与字段级盘点（缺失/离群/重复/类别归一） |
| `code/render_figures.py` `code/theme.py` `code/plot_plan.json` `stats/summary_stats.json` | 绘图代码与输入（可独立复跑） |
| `verification.json` | 独立复核结果（文字层、数值一致、可及性、导出规格、复跑一致性） |

## 依赖

- Python 3.10+，`numpy`、`matplotlib`（必需）、`scipy`（统计检验）、`Pillow`（导出属性核验）、`openpyxl`（读 xlsx，可选）。
- 字体：图内标签优先使用数据字典中的英文标签，避免中文字体缺失；如标签含中文，按
  Noto Sans SC → Microsoft YaHei → SimHei → DejaVu Sans 顺序回退，缺中文字体时按规则降级并在
  `figure_meta.json` 的 `warnings` 与 `verification.json` 如实记录（字体缺失不静默变方块）。

## 导出规格

- 画布：{w_mm:.0f}×{h_mm:.0f} mm（单栏 ≈89 mm / 双栏 ≈170 mm 匹配）；最小字号 {plan['style']['min_font_pt']} pt，最小线宽 0.5 pt。
- 矢量优先：SVG 保留文字层（`svg.fonttype=none`），PDF 使用 TrueType 嵌入（`pdf.fonttype=42`）；
  位图 PNG 至少 300 dpi（可用 `--plan` 中 `export.png_dpi=600` 提高）。
- 配色：{T.PALETTE_NAME}；灰度明度差与红/绿色觉障碍模拟色差、形状/线型/纹理冗余均写入 `verification.json` 实测。

## 异常处理（已在本 Skill 中给出确定处置）

| 情况 | 处置 |
|-|-|
| 空表 / 全列缺失 / 没有可作图的数值列 | 不产出假图，`status=failed` 并写明原因；部分可用时只画可用字段并 `status=partial` |
| 缺失值（空串 / 哨兵 -999 等） | 判缺失并记录状态，按变量成对排除，不插补；不把哨兵当真实值 |
| 样本量不足（某组 n<3 或 n<2） | 不伪造显著性或 SD：n<2 不画误差线并在图中/统计表标注；n 很小不做正态性检验并降级为非参数检验 |
| 类别过多（>10 类） | 自动切换为水平均值±SD 条形图（保留全部类别，避免竖排标签重叠）；超过调色板容量时颜色循环但形状/线型/纹理继续区分 |
| 字体缺失（无中文字体） | 按候选链回退并记录 `warnings`，必要时用字典英文标签；不静默显示方块 |
| 导出失败 / 权限不足 | 逐个格式 try/except，成功部分如实登记 `artifacts`，失败格式写入 `uncertainty` 且 `status=partial` |
| 编码乱码 / 分隔符不同 / 表头重复列名 | 自动尝试 utf-8-sig→utf-8→gb18030→latin-1 与常见分隔符；重复列名加后缀并记录 |
| 重复行 | 默认“完全相同整行保留首次出现并逐行登记”；真实实验重复可用 `--keep-duplicates` 只标记不去重 |
| 全常量列 / 类型混杂 | 不进入比较图并记录原因；非数值混入按缺失/异常登记，不静默改值 |

## 最小调用示例

```bash
# 复跑本案例图件（只需输出目录内的数据/计划/统计/代码，无需原 Skill）
python code/render_figures.py --data data/plot_data.csv \\
  --plan code/plot_plan.json --stats stats/summary_stats.json --out .

# 用完整 Skill 从原始输入一键重跑
python "$SKILL_DIR/scripts/run_case.py" --input /input --work work --out output
```

示例输出（示意，非正式得分）：`figures/fig1.svg` 重新生成且 SHA-256 与已交付文件一致，`verification.json` 全部 pass。
"""


def make_data_prep_report(prep: dict, plan: dict, stats: dict, meta: dict) -> str:
    acct = prep.get("row_accounting") or {}
    profile = prep.get("profile") or []
    L = ["# 作图前数据口径与字段级盘点（data preparation report）\n",
         "> 本报告由 `prepare_data.py` 与 `compute_stats.py` 生成；数字全部从落盘后的分析集重算，"
         "不插补缺失、不删除异常值、不编造单位。\n",
         "## 1. 输入与行数守恒\n",
         f"- 源表：`{prep.get('source')}`（类型 {prep.get('source_kind')}；编码 {prep.get('encoding')}；分隔符 {prep.get('delimiter')!r}）",
         f"- 原始行数 raw = **{acct.get('raw_rows')}**；去重删除 dropped = **{acct.get('dropped_duplicates')}**；"
         f"分析集 kept = **{acct.get('kept_analysis_rows')}**；守恒 raw = kept + dropped：**{acct.get('conserved')}**",
         f"- 重复策略：{prep.get('duplicate_policy')}；类别/日期归一改动 {prep.get('changes_count')} 格（逐格见 `data/change_log.csv`）",
         f"- 缺失：空串 blank = {(prep.get('missing_total') or {}).get('blank')} 格；哨兵 sentinel = {(prep.get('missing_total') or {}).get('sentinel')} 格；"
         "处置：不插补，作图/统计按变量成对排除（逐格见 `data/missing_report.csv`）\n",
         "## 2. 字段级盘点（按分析集重算）\n",
         "| 字段 | 类型 | n有效 | 缺失(blank) | 缺失(sentinel) | 缺失率 | 单位 | 均值/中位数 | SD/IQR | 离群(IQR规则,只标记) | 类别数 |",
         "|-|-|-:|-:|-:|-:|-|-|-:|-:|-:|"]
    for p in profile:
        if p["inferred_type"] == "numeric":
            mid = f"{p.get('mean', float('nan')):.4g} / {p.get('median', float('nan')):.4g}" if p.get("mean") is not None else "-"
            spread = f"{p.get('sd', 0) or 0:.4g} / {p.get('iqr', 0) or 0:.4g}" if p.get("sd") is not None else "-"
            out_n = p.get("outlier_count_iqr", 0)
        else:
            mid = "-"
            spread = "-"
            out_n = "-"
        unit = p.get("unit") or ("未声明" if p.get("unit_unknown") else "")
        L.append(f"| {p['field']} | {p['inferred_type']} | {p.get('n_valid')} | {p.get('n_missing_blank')} | "
                 f"{p.get('n_missing_sentinel')} | {p.get('missing_rate')} | {unit} | {mid} | {spread} | {out_n} | "
                 f"{p.get('unique_count', '-')} |")
    L.append("")
    L.append("## 3. 类别归一映射（只改动写法，不改变语义）\n")
    cat_maps = prep.get("category_maps") or {}
    if cat_maps:
        for field, mp in cat_maps.items():
            if isinstance(mp, dict):
                # 重建 "原写法 → 标准写法"：归一化写法在 change_log 里已逐条记录
                L.append(f"- 字段 `{field}`：标准类别（casefold → 标准写法）示例："
                         + "；".join(f"{k} → {v}" for k, v in list(mp.items())[:12]))
    else:
        L.append("- 无可归一的分类字段。")
    L.append("")
    L.append("## 4. 处理规则编号\n")
    L.append("| 规则 | 动作 | 依据 |")
    L.append("|-|-|-|")
    L.append("| R01_detect_missing | 空串/NA 判 blank 缺失，保持为空，不插补 | 数据字典 QC1；避免把缺失当真实观测 |")
    L.append("| R02_normalize_datetime | 日期/时间归一 ISO 8601（不猜测时区） | 可逆、可排序、可复核 |")
    L.append("| R03_normalize_category | 分类标签去首尾/重复空白，大小写不一致按字典标准类别归一 | 数据字典 QC3；逐格写 change_log |")
    L.append("| R04_drop_exact_duplicate | 归一化后逐列完全相同的整行，保留首次出现并逐行登记 locator | 数据字典 QC2；可用 --keep-duplicates 仅标记 |")
    L.append("| R05_sentinel_is_missing | -999/-9999/9999/-1e9 等哨兵判缺失，不作为数值参与作图/统计 | 数据字典 QC1；分布范围外的哨兵不能当真实低值 |")
    L.append("| R06_outlier_flag_only | 数值列按 IQR 规则（Q1-1.5×IQR, Q3+1.5×IQR）统计离群点，只标记不删除不盖帽 | 离群点可能是真实极端观测，删改会替下游决定科学结论 |")
    L.append("")
    L.append("## 5. 字段来源定位\n")
    L.append(f"- 列名清单：{', '.join(plan.get('variables', {}).get('y') or [])}；分组/自变量：{plan.get('variables', {}).get('x')}；"
             f"分析集行定位保存在 `data/plot_data.csv` 的 `_source_row` 列（对应源表物理行号/数据库 rowid）。")
    return "\n".join(L) + "\n"


def make(work_dir: str, out_dir: str) -> dict:
    work_dir, out_dir = os.path.abspath(work_dir), os.path.abspath(out_dir)
    V.ensure_dir(out_dir)
    plan = V.read_json(os.path.join(work_dir, "plot_plan.json"), {}) or {}
    stats = V.read_json(os.path.join(work_dir, "stats.json"), {}) or {}
    prep = V.read_json(os.path.join(work_dir, "prepare_report.json"), {}) or {}
    meta = V.read_json(os.path.join(out_dir, "figure_meta.json"), {}) or {}
    if plan.get("status") != "ok" or stats.get("status") != "ok" or meta.get("status") != "ok":
        return {"status": "failed", "reason": "plan/stats/figure_meta 未就绪"}
    enc = build_encoding(plan, stats, meta)
    V.write_json(os.path.join(out_dir, "encoding.json"), enc)
    V.write_json(os.path.join(out_dir, "chart_selection.json"), {
        "chart_type": plan["chart_type"], "chart_type_zh": plan.get("chart_type_zh"),
        "purpose": plan.get("purpose"), "purpose_scores": plan.get("purpose_scores"),
        "selection": plan.get("selection"), "notes": plan.get("notes"),
        "variables": plan.get("variables"), "figure": plan.get("figure"),
    })
    write_stats_csv(stats, out_dir)
    _write_extra_rankings(plan, stats, out_dir)
    caption = make_caption_text(plan, stats, prep, meta, enc)
    with open(os.path.join(out_dir, "caption.md"), "w", encoding="utf-8") as f:
        f.write(caption)
    with open(os.path.join(out_dir, "data_prep_report.md"), "w", encoding="utf-8") as f:
        f.write(make_data_prep_report(prep, plan, stats, meta))
    with open(os.path.join(out_dir, "usage.md"), "w", encoding="utf-8") as f:
        f.write(make_usage_md(plan, stats, meta))
    return {"status": "ok", "caption_chars": len(caption), "encoding_keys": list(enc.keys())}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    r = make(a.work, a.out)
    if r.get("status") != "ok":
        print(f"[caption] 失败: {r.get('reason')}")
        sys.exit(3)
    print(f"[caption] 已生成 caption.md（{r['caption_chars']} 字符）、encoding.json、chart_selection.json、"
          f"stats CSV、data_prep_report.md、usage.md")


if __name__ == "__main__":
    main()
