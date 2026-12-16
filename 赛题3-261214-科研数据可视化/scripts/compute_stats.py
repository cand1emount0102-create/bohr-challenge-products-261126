#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Step 4 · 统计与注释依据（图上的每个数字都来自这里，验证脚本会独立重算）。

按图型计算：
  box_strip / bar_error → 每面板每组描述统计 + 前提检验 + 主检验 + 事后两两（Holm）
  scatter_trend         → Pearson r(+Fisher z 95%CI)、Spearman ρ、OLS 斜率/截距/R²
  heatmap_corr          → Pearson 相关矩阵（附 Spearman 对照、成对 n）
  line_series           → 每个 x 处（或每组每个 x）均值±SD 与重复数 + 趋势检验
  histogram_density     → 分箱频数（FD/Sturges）+ KDE 曲线
  stacked_bar           → 列联表 + 卡方检验 + Cramér's V

用法:
    python scripts/compute_stats.py --work work
产出 work/stats.json（renderer 与 verification 共用；verify 会从数据独立重算比对）
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import sys
from collections import OrderedDict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import vizlib as V  # noqa: E402
import theme as T  # noqa: E402

import numpy as np  # noqa: E402


def _scipy():
    try:
        from scipy import stats as ss
        return ss
    except ImportError:
        return None


def load_prepared(work_dir: str) -> tuple[list[str], list[dict]]:
    path = os.path.join(work_dir, "prepared_data.csv")
    with open(path, encoding="utf-8", newline="") as f:
        rd = csv.DictReader(f)
        rows = list(rd)
        cols = [c for c in (rd.fieldnames or []) if c != "_source_row"]
    return cols, rows


def col_float(rows: list[dict], field: str) -> list[float | None]:
    out = []
    for r in rows:
        v = V.parse_number(r.get(field, ""))
        if v is not None and V.is_sentinel_number(v):
            v = None
        out.append(v)
    return out


def desc(xs: list[float]) -> dict:
    a = np.asarray(xs, dtype=float)
    n = int(a.size)
    if n == 0:
        return {"n": 0, "mean": None, "sd": None, "sem": None, "median": None,
                "q1": None, "q3": None, "iqr": None, "min": None, "max": None}
    q1, med, q3 = np.percentile(a, [25, 50, 75])
    sd = float(a.std(ddof=1)) if n >= 2 else None
    return {"n": n, "mean": float(a.mean()), "sd": sd,
            "sem": (sd / math.sqrt(n)) if sd is not None else None,
            "median": float(med), "q1": float(q1), "q3": float(q3), "iqr": float(q3 - q1),
            "min": float(a.min()), "max": float(a.max())}


def _shapiro_p(xs: list[float]) -> float | None:
    ss = _scipy()
    if ss is None or len(xs) < 3:
        return None
    a = np.asarray(xs, dtype=float)
    if float(np.std(a)) == 0:
        return None
    if a.size > 5000:
        step = int(math.ceil(a.size / 5000))
        a = a[::step]
    try:
        return float(ss.shapiro(a).pvalue)
    except Exception:
        return None


def _wilcoxon_rank_sum(a: list[float], b: list[float]) -> tuple[float, float]:
    ss = _scipy()
    res = ss.mannwhitneyu(a, b, alternative="two-sided")
    return float(res.statistic), float(res.pvalue)


def _welch_ttest(a: list[float], b: list[float]) -> tuple[float, float]:
    ss = _scipy()
    res = ss.ttest_ind(a, b, equal_var=False)
    return float(res.statistic), float(res.pvalue)


def group_test(groups: "OrderedDict[str, list[float]]", alpha: float = 0.05) -> dict:
    """前提校验驱动的主检验选择；p 值与效应量在实际数据上计算。"""
    ss = _scipy()
    names = list(groups.keys())
    data = [groups[k] for k in names]
    k = len(names)
    allvals = [x for xs in data for x in xs]
    n_all = len(allvals)
    if ss is None:
        return {"name": "unavailable", "p": None, "statistic": None,
                "method_zh": "缺少 scipy，未做检验", "assumptions": {}, "effect_size": None}
    shapiro = {}
    for name, xs in zip(names, data):
        shapiro[name] = _shapiro_p(xs)
    normality_ok = all((p is not None and p > alpha) for p in shapiro.values() if p is not None) and all(
        len(xs) >= 3 for xs in data)
    # 方差齐性
    lev_p = None
    if len(data) >= 2 and all(len(x) >= 2 for x in data):
        try:
            lev_p = float(ss.levene(*data, center="median").pvalue)
        except Exception:
            lev_p = None
    assumptions = {
        "normality": {"test": "Shapiro-Wilk", "p_by_group": shapiro,
                      "passed_at_alpha_0.05": bool(normality_ok)},
        "variance_homogeneity": {"test": "Levene (median)", "p": lev_p,
                                 "passed_at_alpha_0.05": bool(lev_p is not None and lev_p > alpha)},
        "independence": "按独立观测假设（数据行）；不做统计独立性检验",
    }
    if k == 1:
        return {"name": "descriptive_only", "statistic": None, "p": None,
                "method_zh": "单组：只做描述统计，不做组间检验", "assumptions": assumptions,
                "effect_size": None}
    if k == 2:
        if normality_ok:
            stat, p = _welch_ttest(data[0], data[1])
            a, b = np.asarray(data[0], dtype=float), np.asarray(data[1], dtype=float)
            sp = math.sqrt(((len(a) - 1) * a.var(ddof=1) + (len(b) - 1) * b.var(ddof=1)) /
                           max(1, len(a) + len(b) - 2)) if len(a) > 1 and len(b) > 1 else 0
            d = float((a.mean() - b.mean()) / sp) if sp > 0 else None
            return {"name": "Welch t-test", "statistic": stat, "p": p,
                    "method_zh": "两独立组、各组近似正态 → Welch t 检验（不假设方差齐）",
                    "assumptions": assumptions,
                    "effect_size": {"name": "cohen_d", "value": d,
                                    "definition": "(mean1-mean2)/pooled SD"}}
        u, p = _wilcoxon_rank_sum(data[0], data[1])
        n1, n2 = len(data[0]), len(data[1])
        r_rb = float(1 - 2 * u / (n1 * n2)) if n1 and n2 else None
        return {"name": "Mann-Whitney U", "statistic": u, "p": p,
                "method_zh": "两独立组、正态性不满足 → Mann-Whitney U（Wilcoxon 秩和）",
                "assumptions": assumptions,
                "effect_size": {"name": "rank_biserial_r", "value": r_rb,
                                "definition": "1 - 2U/(n1*n2)，符号表示方向"}}
    # k >= 3
    if normality_ok and assumptions["variance_homogeneity"]["passed_at_alpha_0.05"]:
        f, p = ss.f_oneway(*[np.asarray(x, dtype=float) for x in data])
        grand = np.mean(allvals)
        ss_between = sum(len(x) * (np.mean(x) - grand) ** 2 for x in data)
        ss_total = sum((np.asarray(v) - grand) ** 2 for v in allvals)
        eta2 = float(ss_between / ss_total) if ss_total > 0 else None
        test = {"name": "One-way ANOVA", "statistic": float(f), "p": float(p),
                "method_zh": "多组独立、正态性与方差齐性均满足 → 单因素方差分析",
                "assumptions": assumptions,
                "effect_size": {"name": "eta_squared", "value": eta2, "definition": "SS_between/SS_total"}}
    else:
        h, p = ss.kruskal(*[np.asarray(x, dtype=float) for x in data])
        eps2 = float(max(0.0, (h - k + 1) / max(1, n_all - k))) if n_all > k else None
        test = {"name": "Kruskal-Wallis H", "statistic": float(h), "p": float(p),
                "method_zh": "多组独立、正态性/方差齐性不满足 → Kruskal-Wallis 非参数检验",
                "assumptions": assumptions,
                "effect_size": {"name": "epsilon_squared", "value": eps2,
                                "definition": "max(0,(H-k+1)/(N-k))，秩检验效应量（0–1）"}}
    # 事后两两：Mann-Whitney U + Holm 校正（不依赖正态假设）
    pairs = []
    for i in range(k):
        for j in range(i + 1, k):
            u, pp = _wilcoxon_rank_sum(data[i], data[j])
            pairs.append({"g1": names[i], "g2": names[j], "test": "Mann-Whitney U",
                          "statistic": u, "p": pp})
    if pairs:
        order = sorted(range(len(pairs)), key=lambda i: pairs[i]["p"])
        m = len(pairs)
        prev = 0.0
        for rank, i in enumerate(order):
            adj = min(1.0, max(prev, pairs[i]["p"] * (m - rank)))
            prev = adj
            pairs[i]["p_adj_holm"] = adj
            pairs[i]["reject_at_0.05"] = bool(adj < alpha)
    test["pairwise"] = pairs
    test["pairwise_method"] = "Mann-Whitney U, two-sided, Holm 校正"
    return test


def _panel_group_block(rows: list[dict], panel: dict, group_field: str, alpha: float) -> dict:
    j = None
    xs = col_float(rows, panel["variable"])
    gs = [str(r.get(group_field, "")).strip() for r in rows]
    groups: "OrderedDict[str, list[float]]" = OrderedDict()
    order = []
    for r in rows:
        g = str(r.get(group_field, "")).strip()
        if g and g not in order and g != "":
            order.append(g)
    # 类别顺序：按 prepared 表首次出现顺序（保持可解释；字典 categories 若在 plan 中已用）
    for g in order:
        groups[g] = []
    for v, g in zip(xs, gs):
        if v is None or not g:
            continue
        groups.setdefault(g, []).append(float(v))
    groups = OrderedDict((k, v) for k, v in groups.items() if v)
    blocks = []
    for g, vals in groups.items():
        d = desc(vals)
        d["group"] = g
        blocks.append(d)
    n_valid = sum(len(v) for v in groups.values())
    n_missing = sum(1 for v in xs if v is None)
    test = group_test(groups, alpha=alpha)
    return {"id": panel["id"], "variable": panel["variable"], "ylabel": panel.get("ylabel"),
            "groups": blocks, "group_order": list(groups.keys()),
            "n_valid": n_valid, "n_missing_excluded": n_missing,
            "n_groups": len(groups), "test": test}


def _corr_block(xs: list[float | None], ys: list[float | None], alpha: float = 0.05) -> dict:
    ss = _scipy()
    pairs = [(x, y) for x, y in zip(xs, ys) if x is not None and y is not None]
    out = {"n": len(pairs)}
    if len(pairs) < 3 or ss is None:
        out["note"] = "有效成对观测不足 3 或缺少 scipy，未计算相关"
        return out
    x = np.asarray([p[0] for p in pairs], dtype=float)
    y = np.asarray([p[1] for p in pairs], dtype=float)
    if np.std(x) == 0 or np.std(y) == 0:
        out["note"] = "自变量或因变量为常量，相关/回归无定义"
        return out
    pr = ss.pearsonr(x, y)
    sr = ss.spearmanr(x, y)
    r = float(pr.statistic)
    p = float(pr.pvalue)
    out.update({
        "pearson_r": r, "pearson_p": p,
        "spearman_rho": float(sr.statistic), "spearman_p": float(sr.pvalue),
        "shapiro_p_x": _shapiro_p(list(map(float, x))),
        "shapiro_p_y": _shapiro_p(list(map(float, y))),
    })
    n = len(x)
    if n > 3 and abs(r) < 1:
        z = math.atanh(r)
        se = 1.0 / math.sqrt(n - 3)
        zc = float(ss.norm.ppf(1 - alpha / 2))
        out["pearson_ci_low"] = float(math.tanh(z - zc * se))
        out["pearson_ci_high"] = float(math.tanh(z + zc * se))
        out["ci_level"] = 1 - alpha
    else:
        out["pearson_ci_low"] = out["pearson_ci_high"] = None
    # OLS
    slope, intercept, r_val, p_val, std_err = ss.linregress(x, y)
    yhat = slope * x + intercept
    resid = y - yhat
    dof = n - 2
    s_err = math.sqrt(float(np.sum(resid ** 2)) / dof) if dof > 0 else 0.0
    tcrit = float(ss.t.ppf(1 - alpha / 2, dof)) if dof > 0 else 0.0
    out.update({"ols_slope": float(slope), "ols_intercept": float(intercept),
                "r_squared": float(r_val ** 2), "s_err": s_err, "t_crit": tcrit,
                "residual_dof": dof})
    return out


def compute(work_dir: str) -> dict:
    work_dir = os.path.abspath(work_dir)
    plan = V.read_json(os.path.join(work_dir, "plot_plan.json"), {}) or {}
    prep = V.read_json(os.path.join(work_dir, "prepare_report.json"), {}) or {}
    if plan.get("status") != "ok":
        stats = {"status": "failed", "reason": plan.get("reason", "plan not ok")}
        V.write_json(os.path.join(work_dir, "stats.json"), stats)
        return stats
    cols, rows = load_prepared(work_dir)
    ct = plan["chart_type"]
    var = plan["variables"]
    alpha = float((plan.get("stats") or {}).get("alpha", 0.05))
    stats: dict = {"status": "ok", "chart_type": ct, "alpha": alpha, "seed": T.SEED,
                   "accounting": prep.get("row_accounting"),
                   "missing_total": prep.get("missing_total"),
                   "panels": {}, "tests_available": _scipy() is not None}
    for panel in var.get("panels", []):
        pid = panel["id"]
        if ct in ("box_strip", "bar_error"):
            sub = rows
            if panel.get("filter_field") is not None:
                sub = [r for r in rows if str(r.get(panel["filter_field"], "")).strip() == str(panel["filter_value"])]
            gfield = var.get("x") or var.get("group")
            blk = _panel_group_block(sub, panel, gfield, alpha)
            # 长表分面时把分面观测数也带上，便于 caption 解释
            if panel.get("filter_field"):
                blk["facet"] = {"field": panel["filter_field"], "value": panel["filter_value"]}
                blk["n_rows_in_facet"] = len(sub)
            stats["panels"][pid] = blk
        elif ct == "scatter_trend":
            xf = var["x"]
            yf = panel["variable"]
            xs, ys = col_float(rows, xf), col_float(rows, yf)
            blk = _corr_block(xs, ys, alpha)
            blk.update({"id": pid, "x": xf, "y": yf, "ylabel": panel.get("ylabel")})
            # 分组（若有）：每组单独相关
            gf = var.get("group")
            if gf:
                by = []
                seen = []
                for r in rows:
                    g = str(r.get(gf, "")).strip()
                    if g and g not in seen:
                        seen.append(g)
                for g in seen:
                    idx = [i for i, r in enumerate(rows) if str(r.get(gf, "")).strip() == g]
                    sub = _corr_block([xs[i] for i in idx], [ys[i] for i in idx], alpha)
                    sub["group"] = g
                    by.append(sub)
                blk["by_group"] = by
                blk["group_order"] = seen
            stats["panels"][pid] = blk
        elif ct == "heatmap_corr":
            fields = [yy for yy in var.get("y") or []]
            data = np.array([[np.nan if (col_float(rows, f)[i] is None) else col_float(rows, f)[i]
                              for f in fields] for i in range(len(rows))], dtype=float)
            mat = np.ones((len(fields), len(fields)))
            nmat = np.zeros((len(fields), len(fields)), dtype=int)
            for i in range(len(fields)):
                for j in range(len(fields)):
                    ok = ~np.isnan(data[:, i]) & ~np.isnan(data[:, j])
                    nmat[i, j] = int(ok.sum())
                    if ok.sum() >= 3 and np.std(data[ok, i]) > 0 and np.std(data[ok, j]) > 0:
                        mat[i, j] = float(np.corrcoef(data[ok, i], data[ok, j])[0, 1])
            blk_h = {"id": pid, "variables": fields, "matrix": mat.tolist(),
                     "n_pairs": nmat.tolist(), "method": "pearson", "color_range": [-1.0, 1.0]}
            tf = var.get("target")
            if tf in fields:
                ti = fields.index(tf)
                rk = []
                for j, v in enumerate(fields):
                    if j == ti:
                        continue
                    r = float(mat[ti, j])
                    if np.isfinite(r):
                        rk.append({"variable": v, "r": round(r, 6), "n_pair": int(nmat[ti, j])})
                rk.sort(key=lambda d: (-abs(d["r"]), d["variable"]))
                blk_h["target"] = tf
                blk_h["target_correlations"] = rk
            stats["panels"][pid] = blk_h
        elif ct == "line_series":
            xf = var["x"]
            yf = panel["variable"]
            gf = var.get("group")
            xs = col_float(rows, xf)
            ys = col_float(rows, yf)
            # x 可能是日期字符串
            xraw = [str(r.get(xf, "")).strip() for r in rows]
            is_date = bool(xraw and any(("-" in s and len(s) >= 8) for s in xraw[:20]))
            def xkey(i):
                if is_date:
                    return xraw[i]
                v = xs[i]
                return None if v is None else float(v)
            series = [None] if not gf else list(OrderedDict.fromkeys(str(r.get(gf, "")).strip() for r in rows if str(r.get(gf, "")).strip()))
            out_series = []
            for s in series:
                idx = [i for i in range(len(rows))
                       if (s is None or str(rows[i].get(gf, "")).strip() == s)]
                pts: "OrderedDict[object, list[float]]" = OrderedDict()
                for i in idx:
                    if ys[i] is None:
                        continue
                    k = xkey(i)
                    if k is None or k == "":
                        continue
                    pts.setdefault(k, []).append(float(ys[i]))
                arr = []
                for k in sorted(pts.keys()):
                    d = desc(pts[k])
                    arr.append({"x": k, "n": d["n"], "mean": d["mean"], "sd": d["sd"]})
                # 趋势（原始个体观测）
                valid_pairs = [(xkey(i), ys[i]) for i in idx if ys[i] is not None and xkey(i) not in (None, "")]
                trend = None
                if len(valid_pairs) >= 3 and not is_date:
                    xx = [float(p[0]) for p in valid_pairs]
                    yy = [float(p[1]) for p in valid_pairs]
                    c = _corr_block(xx, yy, alpha)
                    trend = {k: c.get(k) for k in ("n", "pearson_r", "pearson_p", "spearman_rho", "spearman_p", "ols_slope", "ols_intercept")}
                out_series.append({"series": s, "points": arr, "trend": trend,
                                   "n_valid": sum(p["n"] for p in arr),
                                   "n_missing_excluded": sum(1 for i in idx if ys[i] is None)})
            stats["panels"][pid] = {"id": pid, "x": xf, "y": yf, "x_is_date": is_date,
                                    "ylabel": panel.get("ylabel"), "series": out_series}
        elif ct == "histogram_density":
            yf = panel["variable"]
            ys = [v for v in col_float(rows, yf) if v is not None]
            a = np.asarray(ys, dtype=float)
            out = {"id": pid, "variable": yf, "ylabel": panel.get("ylabel"), "n_valid": len(a),
                   "n_missing_excluded": sum(1 for v in col_float(rows, yf) if v is None),
                   "desc": desc(ys)}
            if a.size >= 2:
                n = a.size
                q1, q3 = np.percentile(a, [25, 75])
                iqr = q3 - q1
                if iqr > 0:
                    bw = 2 * iqr / (n ** (1 / 3))
                    nb = int(math.ceil((a.max() - a.min()) / bw)) if bw > 0 else 10
                else:
                    nb = int(math.ceil(math.log2(n) + 1))
                nb = max(8, min(30, nb))
                counts, edges = np.histogram(a, bins=nb)
                out.update({"bins_rule": "Freedman-Diaconis" if iqr > 0 else "Sturges",
                            "n_bins": nb, "bin_edges": edges.tolist(), "counts": counts.tolist()})
                if n >= 10 and float(np.std(a)) > 0:
                    try:
                        from scipy.stats import gaussian_kde
                        kde = gaussian_kde(a)
                        grid = np.linspace(float(a.min()), float(a.max()), 160)
                        out["kde_x"] = grid.tolist()
                        out["kde_density"] = (kde(grid) * n * (edges[1] - edges[0])).tolist()
                        out["kde_note"] = "按箱宽缩放后的密度曲线（与直方图同一纵轴：观测数）"
                    except Exception:
                        out["kde_note"] = "KDE 计算失败，仅显示直方图"
            stats["panels"][pid] = out
        elif ct == "stacked_bar":
            gf = var.get("group") or var.get("x")
            cf = panel["variable"]
            cats = list(OrderedDict.fromkeys(str(r.get(cf, "")).strip() for r in rows if str(r.get(cf, "")).strip()))
            grps = list(OrderedDict.fromkeys(str(r.get(gf, "")).strip() for r in rows if str(r.get(gf, "")).strip()))
            table = [[0 for _ in cats] for _ in grps]
            for r in rows:
                g, c = str(r.get(gf, "")).strip(), str(r.get(cf, "")).strip()
                if g in grps and c in cats:
                    table[grps.index(g)][cats.index(c)] += 1
            arr = np.asarray(table, dtype=float)
            blk = {"id": pid, "group": gf, "category": cf, "groups": grps, "categories": cats,
                   "counts": table, "n_total": int(arr.sum())}
            ss = _scipy()
            if ss is not None and arr.shape[0] >= 2 and arr.shape[1] >= 2 and arr.sum() > 0:
                try:
                    chi2, p, dof, exp = ss.chi2_contingency(arr, correction=False)
                    min_exp = float(exp.min())
                    blk["chi2"] = {"statistic": float(chi2), "p": float(p), "dof": int(dof),
                                   "min_expected": min_exp,
                                   "cramers_v": float(math.sqrt(chi2 / (arr.sum() * (min(arr.shape) - 1)))),
                                   "note": "期望频数<5 时卡方近似可能不可靠" if min_exp < 5 else "期望频数满足卡方近似"}
                except Exception as e:
                    blk["chi2"] = {"error": str(e)}
            stats["panels"][pid] = blk
    V.write_json(os.path.join(work_dir, "stats.json"), _jsonable(stats))
    return stats


def _jsonable(obj):
    if isinstance(obj, dict):
        return {str(k): _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_jsonable(v) for v in obj]
    if isinstance(obj, (np.floating,)):
        return float(obj)
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, float) and (math.isnan(obj) or math.isinf(obj)):
        return None
    return obj


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    a = ap.parse_args()
    st = compute(a.work)
    if st.get("status") != "ok":
        print(f"[stats] 失败: {st.get('reason')}")
        sys.exit(3)
    for pid, blk in st["panels"].items():
        if "groups" in blk:
            t = blk["test"]
            print(f"[stats] 面板 {pid} {blk['variable']}: n={blk['n_valid']} "
                  f"组数={len(blk['groups'])} 检验={t['name']} {V.fmt_p(t.get('p'))} "
                  f"效应量={t.get('effect_size', {}).get('name') if t.get('effect_size') else None}")
        elif "pearson_r" in blk:
            print(f"[stats] 面板 {pid} {blk.get('y')} vs {blk.get('x')}: n={blk['n']} r={blk['pearson_r']:.3f} "
                  f"rho={blk['spearman_rho']:.3f} {V.fmt_p(blk['pearson_p'])}")
        else:
            print(f"[stats] 面板 {pid}: {st['chart_type']} 已计算")


if __name__ == "__main__":
    main()
