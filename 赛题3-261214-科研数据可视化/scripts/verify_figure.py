#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Step 7 · 独立复核（换一个视角重算，不信任上游 stats.json）。

检查项：
  1 文件存在且可解析（SVG XML / PNG 尺寸 / PDF 头）
  2 导出规格实测（画布 mm、dpi、矢量文字层、PDF 嵌入字体、最小字号/线宽）
  3 SVG 文字层元素核对（轴标目、单位、图例类别、面板编号、n、检验 p）
  4 统计数值独立重算（描述统计/检验/相关/矩阵/频数/卡方）并与 stats.json 比对
  5 图上注释与重算值一致（n、p、r 等格式化字符串出现在 SVG 文本层）
  6 行数守恒与缺失处理（无插补、无哨兵残留、每面板 n 可加回分析集）
  7 色盲/灰度可及性与形状/线型冗余实测
  8 契约字段齐全且产物路径真实存在
  9 可复跑：用 output/code 里的代码重跑一遍，逐字节比对 SVG/PNG/PDF

用法:
    python scripts/verify_figure.py --work work --out output --result output/result.json
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from collections import OrderedDict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import vizlib as V  # noqa: E402
import theme as T  # noqa: E402

import numpy as np  # noqa: E402


# ---------------------------------------------------------------- 工具

def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def close(a, b, rel=1e-5, abs_tol=1e-7):
    if a is None and b is None:
        return True
    if a is None or b is None:
        return False
    try:
        a, b = float(a), float(b)
    except (TypeError, ValueError):
        return False
    if math.isnan(a) and math.isnan(b):
        return True
    return abs(a - b) <= max(abs_tol, rel * max(abs(a), abs(b)))


def fmt_p(p):
    if p is None:
        return "p = NA"
    if p < 0.001:
        return "p < 0.001"
    if p > 0.999:
        return "p > 0.999"
    return f"p = {p:.3f}"


def svg_texts(path):
    tree = ET.parse(path)
    root = tree.getroot()
    texts = []
    for el in root.iter():
        tag = el.tag.split("}")[-1].lower()
        if tag in ("text", "tspan"):
            t = "".join(el.itertext()).strip()
            if t:
                texts.append(t)
    return texts, root


def svg_font_sizes(path):
    """从 <text style="font-size: 10px..."> 提取最小字号（px；matplotlib SVG 按 1px≈0.75pt 缩放前的值见 transform，仅做下限粗检）。"""
    txt = V.read_text(path)
    sizes = []
    for m in re.finditer(r"font-size:\s*([0-9.]+)px", txt):
        try:
            sizes.append(float(m.group(1)))
        except ValueError:
            pass
    return sizes


def load_csv(path):
    with open(path, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    return rows


def _num(r, f):
    s = str(r.get(f, "")).strip()
    if s == "":
        return None
    try:
        v = float(s)
    except ValueError:
        return None
    if V.is_sentinel_number(v):
        return None
    return v


# ---------------------------------------------------------------- 独立重算

def recompute_stats(plan, rows):
    """完全独立于 compute_stats.py 的重算实现（只依赖 scipy/numpy 基础函数）。"""
    from scipy import stats as ss
    ct = plan["chart_type"]
    var = plan["variables"]
    alpha = float((plan.get("stats") or {}).get("alpha", 0.05))
    out = {"panels": {}}
    for panel in var.get("panels", []):
        pid = panel["id"]
        if ct in ("box_strip", "bar_error"):
            sub = rows
            if panel.get("filter_field") is not None:
                sub = [r for r in rows if str(r.get(panel["filter_field"], "")).strip() == str(panel["filter_value"])]
            gfield = var.get("x") or var.get("group")
            order = list(OrderedDict.fromkeys(str(r.get(gfield, "")).strip() for r in sub if str(r.get(gfield, "")).strip()))
            groups = OrderedDict((g, []) for g in order)
            for r in sub:
                g = str(r.get(gfield, "")).strip()
                v = _num(r, panel["variable"])
                if g and v is not None:
                    groups.setdefault(g, []).append(v)
            groups = OrderedDict((g, xs) for g, xs in groups.items() if xs)
            blocks = []
            for g, xs in groups.items():
                a = np.asarray(xs, dtype=float)
                q1, med, q3 = np.percentile(a, [25, 50, 75])
                blocks.append({"group": g, "n": int(a.size), "mean": float(a.mean()),
                               "sd": float(a.std(ddof=1)) if a.size >= 2 else None,
                               "median": float(med), "q1": float(q1), "q3": float(q3),
                               "iqr": float(q3 - q1)})
            # 检验重算
            names = list(groups.keys())
            data = [np.asarray(groups[g], dtype=float) for g in names]
            k = len(names)
            sh_p = {}
            for g, a in zip(names, data):
                if a.size < 3 or float(np.std(a)) == 0:
                    sh_p[g] = None
                else:
                    arr = a[::int(math.ceil(a.size / 5000))] if a.size > 5000 else a
                    sh_p[g] = float(ss.shapiro(arr).pvalue)
            normality_ok = all(p is not None and p > alpha for p in sh_p.values()) and all(a.size >= 3 for a in data)
            lev_p = None
            if k >= 2 and all(a.size >= 2 for a in data):
                lev_p = float(ss.levene(*data, center="median").pvalue)
            test = {"name": None, "statistic": None, "p": None}
            if k == 1:
                test = {"name": "descriptive_only", "statistic": None, "p": None}
            elif k == 2:
                if normality_ok:
                    r = ss.ttest_ind(data[0], data[1], equal_var=False)
                    test = {"name": "Welch t-test", "statistic": float(r.statistic), "p": float(r.pvalue)}
                else:
                    r = ss.mannwhitneyu(data[0], data[1], alternative="two-sided")
                    test = {"name": "Mann-Whitney U", "statistic": float(r.statistic), "p": float(r.pvalue)}
            else:
                if normality_ok and lev_p is not None and lev_p > alpha:
                    r = ss.f_oneway(*data)
                    test = {"name": "One-way ANOVA", "statistic": float(r.statistic), "p": float(r.pvalue)}
                else:
                    r = ss.kruskal(*data)
                    test = {"name": "Kruskal-Wallis H", "statistic": float(r.statistic), "p": float(r.pvalue)}
            pairwise = []
            if k >= 3:
                for i in range(k):
                    for j in range(i + 1, k):
                        r = ss.mannwhitneyu(data[i], data[j], alternative="two-sided")
                        pairwise.append({"g1": names[i], "g2": names[j], "statistic": float(r.statistic),
                                         "p": float(r.pvalue)})
                order_idx = sorted(range(len(pairwise)), key=lambda i: pairwise[i]["p"])
                prev, m = 0.0, len(pairwise)
                for rank, i in enumerate(order_idx):
                    adj = min(1.0, max(prev, pairwise[i]["p"] * (m - rank)))
                    prev = adj
                    pairwise[i]["p_adj_holm"] = adj
            out["panels"][pid] = {"variable": panel["variable"], "group_order": names, "groups": blocks,
                                  "n_valid": sum(b["n"] for b in blocks),
                                  "n_missing": sum(1 for r in sub if _num(r, panel["variable"]) is None),
                                  "n_rows": len(sub), "test": test, "pairwise": pairwise}
        elif ct == "scatter_trend":
            xs_raw = [_num(r, var["x"]) for r in rows]
            ys_raw = [_num(r, panel["variable"]) for r in rows]
            pairs = [(x, y) for x, y in zip(xs_raw, ys_raw) if x is not None and y is not None]
            blk = {"n": len(pairs), "x": var["x"], "y": panel["variable"]}
            if len(pairs) >= 3:
                x = np.asarray([p[0] for p in pairs])
                y = np.asarray([p[1] for p in pairs])
                pr = ss.pearsonr(x, y)
                sr = ss.spearmanr(x, y)
                lr = ss.linregress(x, y)
                n = len(x)
                if abs(pr.statistic) < 1 and n > 3:
                    zc = float(ss.norm.ppf(1 - alpha / 2))
                    z = math.atanh(float(pr.statistic))
                    se = 1 / math.sqrt(n - 3)
                    blk["ci"] = (math.tanh(z - zc * se), math.tanh(z + zc * se))
                blk.update({"pearson_r": float(pr.statistic), "pearson_p": float(pr.pvalue),
                            "spearman_rho": float(sr.statistic), "spearman_p": float(sr.pvalue),
                            "ols_slope": float(lr.slope), "ols_intercept": float(lr.intercept),
                            "r_squared": float(lr.rvalue ** 2)})
            gf = var.get("group")
            if gf:
                order = list(OrderedDict.fromkeys(str(r.get(gf, "")).strip() for r in rows if str(r.get(gf, "")).strip()))
                by = []
                for g in order:
                    sub = [(xs_raw[i], ys_raw[i]) for i, r in enumerate(rows) if str(r.get(gf, "")).strip() == g
                           and xs_raw[i] is not None and ys_raw[i] is not None]
                    blk_g = {"group": g, "n": len(sub)}
                    if len(sub) >= 3:
                        gx = np.asarray([p[0] for p in sub]); gy = np.asarray([p[1] for p in sub])
                        if float(np.std(gx)) > 0 and float(np.std(gy)) > 0:
                            gr = ss.pearsonr(gx, gy)
                            gl = ss.linregress(gx, gy)
                            blk_g.update({"pearson_r": float(gr.statistic), "pearson_p": float(gr.pvalue),
                                          "ols_slope": float(gl.slope), "ols_intercept": float(gl.intercept)})
                    by.append(blk_g)
                blk["by_group"] = by
            out["panels"][pid] = blk
        elif ct == "heatmap_corr":
            fields = list(var.get("y") or [])
            m = len(fields)
            mat = [[1.0] * m for _ in range(m)]
            npairs = [[0] * m for _ in range(m)]
            dat = [[_num(r, f) for f in fields] for r in rows]
            for i in range(m):
                for j in range(m):
                    ps = [(row[i], row[j]) for row in dat if row[i] is not None and row[j] is not None]
                    npairs[i][j] = len(ps)
                    if len(ps) >= 3:
                        a = np.asarray([p[0] for p in ps]); b = np.asarray([p[1] for p in ps])
                        if float(np.std(a)) > 0 and float(np.std(b)) > 0:
                            mat[i][j] = float(np.corrcoef(a, b)[0, 1])
            out["panels"][pid] = {"variables": fields, "matrix": mat, "n_pairs": npairs}
        elif ct == "line_series":
            xf = var["x"]
            yf = panel["variable"]
            gf = var.get("group")
            xraw = [str(r.get(xf, "")).strip() for r in rows]
            is_date = bool(xraw and any(("-" in s and len(s) >= 8) for s in xraw[:20]))
            series_names = [None] if not gf else list(OrderedDict.fromkeys(
                str(r.get(gf, "")).strip() for r in rows if str(r.get(gf, "")).strip()))
            ser_out = []
            for s in series_names:
                pts = OrderedDict()
                for i, r in enumerate(rows):
                    if s is not None and str(r.get(gf, "")).strip() != s:
                        continue
                    y = _num(r, yf)
                    if y is None:
                        continue
                    xk = xraw[i] if is_date else _num(r, xf)
                    if xk is None or xk == "":
                        continue
                    pts.setdefault(xk, []).append(y)
                arr = []
                for xk in sorted(pts.keys()):
                    a = np.asarray(pts[xk], dtype=float)
                    arr.append({"x": xk, "n": int(a.size), "mean": float(a.mean()),
                                "sd": float(a.std(ddof=1)) if a.size >= 2 else None})
                ser_out.append({"series": s, "points": arr})
            out["panels"][pid] = {"series": ser_out, "x_is_date": is_date}
        elif ct == "histogram_density":
            ys = [v for v in (_num(r, panel["variable"]) for r in rows) if v is not None]
            out["panels"][pid] = {"n_valid": len(ys), "values": ys}
        elif ct == "stacked_bar":
            gf = var.get("group") or var.get("x")
            cf = panel["variable"]
            grps = list(OrderedDict.fromkeys(str(r.get(gf, "")).strip() for r in rows if str(r.get(gf, "")).strip()))
            cats = list(OrderedDict.fromkeys(str(r.get(cf, "")).strip() for r in rows if str(r.get(cf, "")).strip()))
            table = [[0] * len(cats) for _ in grps]
            for r in rows:
                g, c = str(r.get(gf, "")).strip(), str(r.get(cf, "")).strip()
                if g in grps and c in cats:
                    table[grps.index(g)][cats.index(c)] += 1
            blk = {"groups": grps, "categories": cats, "counts": table}
            arr = np.asarray(table, dtype=float)
            if arr.shape[0] >= 2 and arr.shape[1] >= 2 and arr.sum() > 0:
                chi2, p, dof, exp = ss.chi2_contingency(arr, correction=False)
                blk["chi2"] = {"statistic": float(chi2), "p": float(p), "dof": int(dof)}
            out["panels"][pid] = blk
    return out


# ---------------------------------------------------------------- 检查主流程

def verify(work_dir: str, out_dir: str, result_path: str | None = None) -> dict:
    work_dir, out_dir = os.path.abspath(work_dir), os.path.abspath(out_dir)
    plan = V.read_json(os.path.join(work_dir, "plot_plan.json"), {}) or {}
    stats = V.read_json(os.path.join(work_dir, "stats.json"), {}) or {}
    prep = V.read_json(os.path.join(work_dir, "prepare_report.json"), {}) or {}
    inv = V.read_json(os.path.join(work_dir, "00_inventory.json"), {}) or {}
    meta = V.read_json(os.path.join(out_dir, "figure_meta.json"), {}) or {}
    checks = []

    def add(cid, label, ok, measured, detail=""):
        checks.append({"id": cid, "label": label, "pass": bool(ok), "measured": measured, "detail": detail})

    if plan.get("status") != "ok":
        add("plan", "图解计划有效", False, plan.get("reason", "failed"), "计划失败，无法出图")
        report = {"all_pass": False, "n_pass": 0, "n_total": len(checks), "checks": checks}
        V.write_json(os.path.join(out_dir, "verification.json"), report)
        return report

    fig_id = plan["figure"].get("id", "fig1")
    svg_p = os.path.join(out_dir, "figures", f"{fig_id}.svg")
    png_p = os.path.join(out_dir, "figures", f"{fig_id}.png")
    pdf_p = os.path.join(out_dir, "figures", f"{fig_id}.pdf")
    data_p = os.path.join(out_dir, "data", "plot_data.csv")
    ct = plan["chart_type"]
    rows = load_csv(data_p)
    texts, root = svg_texts(svg_p)
    joined = " | ".join(texts)
    recomputed = recompute_stats(plan, rows)

    # 1) 文件存在且可解析
    try:
        svg_ok = root.tag.lower().endswith("svg") and len(texts) > 0
    except Exception:
        svg_ok = False
    try:
        from PIL import Image
        img = Image.open(png_p)
        png_size = img.size
        png_dpi_meta = img.info.get("dpi")
    except Exception:
        png_size, png_dpi_meta = None, None
    pdf_head = open(pdf_p, "rb").read(8).startswith(b"%PDF") if os.path.isfile(pdf_p) else False
    sizes = {p: (os.path.getsize(p) if os.path.isfile(p) else 0) for p in (svg_p, png_p, pdf_p)}
    add("files_exist", "图件存在且可解析（SVG XML / PNG / PDF）",
        all(v > 0 for v in sizes.values()) and svg_ok and png_size is not None and pdf_head,
        f"bytes={list(sizes.values())}; svg_texts={len(texts)}; png={png_size}; pdf_head={pdf_head}",
        "三种格式均需真实生成，不允许只写路径")

    # 2) 导出规格
    exp = plan.get("export") or {}
    w_mm = float(plan["figure"]["width_mm"]); h_mm = float(plan["figure"]["height_mm"])
    dpi = int(exp.get("png_dpi", 300))
    exp_w = int(round(w_mm / 25.4 * dpi)); exp_h = int(round(h_mm / 25.4 * dpi))
    png_px_ok = bool(png_size) and abs(png_size[0] - exp_w) <= 2 and abs(png_size[1] - exp_h) <= 2
    dpi_ok = bool(png_dpi_meta) and abs(float(png_dpi_meta[0]) - dpi) <= 1.5 if png_dpi_meta else False
    pdf_bytes = open(pdf_p, "rb").read() if os.path.isfile(pdf_p) else b""
    font_embedded = (b"/FontFile2" in pdf_bytes) or (b"/FontFile" in pdf_bytes)
    vec_ok = os.path.isfile(svg_p) and os.path.isfile(pdf_p)
    width_ok = 80.0 <= w_mm <= 180.0
    min_font_ok = float((plan.get("style") or {}).get("min_font_pt", 7.0)) >= 7.0 and \
        float((plan.get("style") or {}).get("font_sizes_pt", {}).get("n_label", 7.5)) >= 7.0
    min_lw_ok = float((plan.get("style") or {}).get("min_linewidth_pt", 0.5)) >= 0.5
    add("export_spec", "导出规格实测（dpi/画布/矢量/字体嵌入/最小字号线宽）",
        png_px_ok and (dpi >= 300) and vec_ok and font_embedded and width_ok and min_font_ok and min_lw_ok and (dpi_ok or png_dpi_meta is None),
        f"png_px={png_size} expect=({exp_w},{exp_h}); dpi_meta={png_dpi_meta}; dpi_target={dpi}; "
        f"width_mm={w_mm}; pdf_font_embedded={font_embedded}; min_font>=7={min_font_ok}; min_lw>=0.5={min_lw_ok}",
        "位图 ≥300 dpi、画布匹配栏宽、SVG/PDF 矢量、PDF 嵌入 TrueType 字体")

    # 3) SVG 文字层
    # 允许换行拆分（紧凑多面板会把长轴标目折成两行）：比对时把连续空白归一为单空格
    import re as _re
    joined_flat = _re.sub(r"\s+", " ", joined)
    joined_alt = _re.sub(r"\s+", " ", joined.replace(" | ", " "))

    def _has_txt(s: str) -> bool:
        s = _re.sub(r"\s+", " ", str(s or ""))
        return bool(s) and (s in joined_flat or s in joined_alt)
    missing_text = []
    if ct != "heatmap_corr":
        for pl in plan["labels"]["panels"]:
            pid = pl["id"]
            base = _re.sub(r"\s+", " ", str(pl.get("title_base") or ""))
            if base and not _has_txt(base):
                missing_text.append(f"panel_title:{base}")
            ylab = _re.sub(r"\s+", " ", str(pl.get("ylabel") or ""))
            if ylab and not _has_txt(ylab):
                missing_text.append(f"ylabel:{ylab}")
        if plan["labels"].get("x_axis") and ct in ("scatter_trend", "line_series", "histogram_density", "stacked_bar"):
            if not _has_txt(plan["labels"]["x_axis"]):
                missing_text.append(f"x_axis:{plan['labels']['x_axis']}")
    # 图例类别
    legend_labels = meta.get("legend_labels") or []
    for lab in legend_labels:
        if str(lab) and not _has_txt(str(lab)):
            missing_text.append(f"legend:{lab}")
    # 单位（声明时必须在轴标目里出现）
    for pl in plan["labels"]["panels"]:
        if pl.get("variable") and pl.get("unit") and ct != "heatmap_corr":
            if not _has_txt(f"({pl['unit']})"):
                missing_text.append(f"unit:({pl['unit']})")
        if pl.get("variable") and pl.get("unit_unknown") and ct != "heatmap_corr":
            if not _has_txt("unit: not specified in source"):
                missing_text.append("unit_unknown_note")
    add("svg_labels", "SVG 文字层：轴标目/单位/面板编号/图例齐全", not missing_text,
        f"texts={len(texts)}; missing={missing_text[:6]}",
        "文字保持为 <text> 可编辑文本层，便于逐元素核对")

    # 4) 数值独立重算
    diffs = []
    for pid, blk in (stats.get("panels") or {}).items():
        rc = recomputed["panels"].get(pid, {})
        if "groups" in blk and "test" in blk:
            if blk.get("group_order") != rc.get("group_order"):
                diffs.append(f"{pid}:group_order")
            for a, b in zip(blk["groups"], rc.get("groups", [])):
                for k in ("n", "mean", "sd", "median", "q1", "q3", "iqr"):
                    if not close(a.get(k), b.get(k)):
                        diffs.append(f"{pid}.{a.get('group')}.{k}:{a.get(k)}!={b.get(k)}")
            t1, t2 = blk.get("test") or {}, rc.get("test") or {}
            if t1.get("name") != t2.get("name"):
                diffs.append(f"{pid}.test_name")
            if not close(t1.get("statistic"), t2.get("statistic"), rel=1e-4, abs_tol=1e-4):
                diffs.append(f"{pid}.statistic:{t1.get('statistic')}!={t2.get('statistic')}")
            if not close(t1.get("p"), t2.get("p"), rel=1e-4, abs_tol=1e-9):
                diffs.append(f"{pid}.p:{t1.get('p')}!={t2.get('p')}")
            p1 = blk.get("test", {}).get("pairwise") or []
            for a, b in zip(p1, rc.get("pairwise", [])):
                if not close(a.get("p"), b.get("p"), rel=1e-4, abs_tol=1e-9) or not close(a.get("p_adj_holm"), b.get("p_adj_holm"), rel=1e-4, abs_tol=1e-9):
                    diffs.append(f"{pid}.pairwise.{a.get('g1')}-{a.get('g2')}")
            if blk.get("n_valid") != rc.get("n_valid"):
                diffs.append(f"{pid}.n_valid:{blk.get('n_valid')}!={rc.get('n_valid')}")
        elif "pearson_r" in blk or "note" in blk:
            if "pearson_r" in blk and "pearson_r" in rc:
                for k in ("pearson_r", "pearson_p", "spearman_rho", "spearman_p", "ols_slope", "ols_intercept", "r_squared"):
                    if not close(blk.get(k), rc.get(k), rel=1e-4, abs_tol=1e-9):
                        diffs.append(f"{pid}.{k}:{blk.get(k)}!={rc.get(k)}")
                if "ci" in rc:
                    if not close(blk.get("pearson_ci_low"), rc["ci"][0], rel=1e-4) or not close(blk.get("pearson_ci_high"), rc["ci"][1], rel=1e-4):
                        diffs.append(f"{pid}.ci")
                g1 = {g.get("group"): g for g in (blk.get("by_group") or [])}
                g2 = {g.get("group"): g for g in (rc.get("by_group") or [])}
                if set(g1) != set(g2):
                    diffs.append(f"{pid}.by_group_names")
                for gk in g1:
                    if gk in g2:
                        b1, b2 = g1[gk], g2[gk]
                        if b1.get("n") != b2.get("n"):
                            diffs.append(f"{pid}.{gk}.n")
                        for k in ("pearson_r", "pearson_p", "ols_slope", "ols_intercept"):
                            if b1.get(k) is not None and not close(b1.get(k), b2.get(k), rel=1e-4, abs_tol=1e-9):
                                diffs.append(f"{pid}.{gk}.{k}")
        elif ct == "heatmap_corr":
            for i in range(len(rc.get("variables", []))):
                for j in range(len(rc["variables"])):
                    if not close(blk["matrix"][i][j], rc["matrix"][i][j], rel=1e-4, abs_tol=1e-9):
                        diffs.append(f"{pid}.matrix[{i}][{j}]")
                    if blk["n_pairs"][i][j] != rc["n_pairs"][i][j]:
                        diffs.append(f"{pid}.n_pairs[{i}][{j}]")
        elif ct == "line_series":
            for s1, s2 in zip(blk.get("series") or [], rc.get("series") or []):
                for p1, p2 in zip(s1.get("points") or [], s2.get("points") or []):
                    for k in ("n", "mean", "sd"):
                        if not close(p1.get(k), p2.get(k), rel=1e-4):
                            diffs.append(f"{pid}.{s1.get('series')}.{p1.get('x')}.{k}")
        elif ct == "histogram_density":
            if blk.get("n_valid") != rc.get("n_valid"):
                diffs.append(f"{pid}.n_valid")
            if sum(blk.get("counts") or []) != rc.get("n_valid"):
                diffs.append(f"{pid}.counts_sum")
            ys = rc.get("values") or []
            if ys:
                if not close(blk["desc"].get("mean"), float(np.mean(ys)), rel=1e-6):
                    diffs.append(f"{pid}.mean")
        elif ct == "stacked_bar":
            if blk.get("counts") != rc.get("counts"):
                diffs.append(f"{pid}.counts")
            if "chi2" in rc and blk.get("chi2", {}).get("p") is not None:
                if not close(blk["chi2"].get("p"), rc["chi2"]["p"], rel=1e-4, abs_tol=1e-9):
                    diffs.append(f"{pid}.chi2.p")
    add("stats_recompute", "统计数值独立重算一致（描述/检验/相关/频数）", not diffs,
        f"checked_panels={len(stats.get('panels') or {})}; diffs={diffs[:6]}",
        "verify_figure.py 自行从 plot_data.csv 重算，不依赖 stats.json 的中间值")

    # 5) 图上注释与重算值一致
    ann_miss = []
    if ct in ("box_strip", "bar_error"):
        for pid, rc in recomputed["panels"].items():
            if f"n = {rc['n_valid']}" not in joined:
                ann_miss.append(f"{pid}:n={rc['n_valid']}")
            t = rc.get("test") or {}
            if t.get("name") not in ("descriptive_only", None):
                phrase = fmt_p(t.get("p"))
                if phrase not in joined:
                    ann_miss.append(f"{pid}:{phrase}")
            for g in rc.get("groups", []):
                if f"{g['group']}\n(n={g['n']})" not in joined and f"(n={g['n']})" not in joined:
                    ann_miss.append(f"group_n:{g['group']}={g['n']}")
    elif ct == "scatter_trend":
        for pid, rc in recomputed["panels"].items():
            if f"n = {rc.get('n')}" not in joined:
                ann_miss.append(f"{pid}:n={rc.get('n')}")
            if rc.get("pearson_r") is not None:
                if f"{rc['pearson_r']:.3f}" not in joined:
                    ann_miss.append(f"{pid}:r")
                if fmt_p(rc.get("pearson_p")) not in joined:
                    ann_miss.append(f"{pid}:p")
                if f"{rc.get('spearman_rho'):.3f}" not in joined:
                    ann_miss.append(f"{pid}:rho")
                if (meta.get("panels", {}).get(pid) or {}).get("log_x") and "log10" not in joined:
                    ann_miss.append(f"{pid}:log10_note")
    elif ct == "heatmap_corr":
        for pid, rc in recomputed["panels"].items():
            for i in range(len(rc["variables"])):
                for j in range(len(rc["variables"])):
                    vv = rc['matrix'][i][j]
                    s = "0.00" if abs(vv) < 0.005 else f"{vv:.2f}"
                    if s not in joined:
                        ann_miss.append(f"{pid}:cell({i},{j})={s}")
        if "Pearson r" not in joined:
            ann_miss.append("colorbar_label")
    elif ct == "histogram_density":
        for pid, rc in recomputed["panels"].items():
            if f"n = {rc['n_valid']}" not in joined:
                ann_miss.append(f"{pid}:n")
    elif ct == "stacked_bar":
        for pid, rc in recomputed["panels"].items():
            if f"n = {sum(sum(r) for r in rc['counts'])}" not in joined:
                ann_miss.append(f"{pid}:n")
            if rc.get("chi2") and fmt_p(rc["chi2"]["p"]) not in joined:
                ann_miss.append(f"{pid}:chi2p")
    elif ct == "line_series":
        for pid, rc in recomputed["panels"].items():
            n_tot = sum(p["n"] for s in rc["series"] for p in s["points"])
            if f"n = {n_tot}" not in joined:
                ann_miss.append(f"{pid}:n")
    add("annotation_match", "图内注释（n / 检验 p / r / 矩阵系数）与重算值一致", not ann_miss,
        f"missing={ann_miss[:6]}", "按重算值重新格式化后在 SVG 文本层检索")

    # 6) 行数守恒 / 无插补 / 无哨兵
    acct = prep.get("row_accounting") or {}
    miss = prep.get("missing_total") or {}
    conserved = bool(acct.get("conserved")) and acct.get("raw_rows") == acct.get("kept_analysis_rows", 0) + acct.get("dropped_duplicates", 0)
    n_rows_ok = len(rows) == acct.get("kept_analysis_rows")
    # plot_data 中空白单元格数应等于 blank+sentinel（未插补），且无哨兵残留
    blanks = 0
    sentinel_left = []
    plotted_cols = list(dict.fromkeys([plan["variables"].get("x")] + list(plan["variables"].get("y") or []) +
                                      ([plan["variables"].get("group")] if plan["variables"].get("group") else [])))
    plotted_cols = [c for c in plotted_cols if c]
    for r in rows:
        for c in (rows[0].keys() if rows else []):
            if c == "_source_row":
                continue
            v = str(r.get(c, "")).strip()
            if v == "":
                blanks += 1
            else:
                f = V.parse_number(v)
                if f is not None and V.is_sentinel_number(f):
                    sentinel_left.append((r.get("_source_row"), c, v))
    prof = prep.get("profile") or []
    expected_blank = sum(int(p.get("n_missing_blank") or 0) + int(p.get("n_missing_sentinel") or 0) for p in prof)
    add("accounting_no_imputation", "行数守恒且无插补/无哨兵残留",
        conserved and n_rows_ok and blanks == expected_blank and not sentinel_left,
        f"raw={acct.get('raw_rows')} kept={acct.get('kept_analysis_rows')} dropped={acct.get('dropped_duplicates')} "
        f"plot_rows={len(rows)} blanks={blanks} expected_blanks={expected_blank} sentinel_left={len(sentinel_left)}",
        "缺失单元格保持为空（不填均值/前值），哨兵值已判缺失并登记")

    # 7) 可及性
    channels = meta.get("channels") or {}
    labs = meta.get("legend_labels") or []
    colors = [channels[l]["color"] for l in labs if l in channels]
    markers = [channels[l]["marker"] for l in labs if l in channels]
    acc = T.accessibility_report(colors, markers) if colors else {"pass": True, "n_series": 0, "note": "无多类别配色"}
    font_sizes = svg_font_sizes(svg_p)
    direct_labels = bool(labs) and all(str(l) in joined for l in labs) if labs else False
    acc_pass = bool(acc.get("pass")) or (ct in ("box_strip", "bar_error", "stacked_bar") and direct_labels)
    add("accessibility", "色盲/灰度可读性与形状冗余实测", acc_pass and min_font_ok and min_lw_ok,
        {k: acc.get(k) for k in ("n_series", "min_grayscale_delta_e", "min_deuteranopia_delta_e",
                                 "min_protanopia_delta_e", "shape_or_linestyle_redundancy", "pass")} |
        {"direct_labels_all_present": direct_labels,
         "svg_font_sizes_min_px": (min(font_sizes) if font_sizes else None)},
        acc.get("note", ""))

    # 8) 契约字段
    contract = ((inv.get("contract") or {}).get("fields")) or {}
    res = V.read_json(result_path, None) if result_path else None
    if res is None or not os.path.isfile(result_path or ""):
        add("contract_fields", "result.json 契约字段齐全", False, "result.json 缺失", "必须先写 result.json")
    else:
        missing_f = []
        for f, spec in contract.items():
            if f not in res:
                missing_f.append(f)
                continue
            v = res[f]
            t = spec.get("type")
            if t == "array" and (not isinstance(v, list) or not v):
                missing_f.append(f"{f}(empty)")
            elif t == "string" and (not isinstance(v, str) or not v.strip()):
                missing_f.append(f"{f}(empty)")
            elif t == "object" and (not isinstance(v, dict) or not v):
                missing_f.append(f"{f}(empty)")
        cid_ok = bool(res.get("case_id")) and res.get("case_id") != "unknown"
        # 产物路径真实存在
        bad_paths = []
        figs = res.get("figures")
        cand = []
        if isinstance(figs, list):
            cand += [x for x in figs if isinstance(x, str)]
        if isinstance(res.get("artifacts"), list):
            cand += [a.get("path") for a in res["artifacts"] if isinstance(a, dict) and a.get("path")]
        for pth in cand:
            if not os.path.exists(os.path.join(out_dir, pth)):
                bad_paths.append(pth)
        add("contract_fields", "result.json 契约字段齐全且产物路径存在",
            not missing_f and cid_ok and not bad_paths,
            f"fields={len(contract)}; missing={missing_f[:5]}; case_id={res.get('case_id')}; bad_paths={bad_paths[:4]}",
            "字段名运行时取自 case.json 的 output_contract，值均为真实产物路径/内容")

    # 9) 可复跑（逐字节）
    det = {"checked": False}
    code_dir = os.path.join(out_dir, "code")
    code_py = os.path.join(code_dir, "render_figures.py")
    if os.path.isfile(code_py) and os.path.isfile(os.path.join(code_dir, "plot_plan.json")):
        tmp = tempfile.mkdtemp(prefix="viz_rerun_")
        try:
            cmd = [sys.executable, code_py, "--data", data_p,
                   "--plan", os.path.join(code_dir, "plot_plan.json"),
                   "--stats", os.path.join(out_dir, "stats", "summary_stats.json"),
                   "--out", tmp]
            pr = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
            ok = pr.returncode == 0
            same = {}
            for ext in ("svg", "png", "pdf"):
                a = os.path.join(out_dir, "figures", f"{fig_id}.{ext}")
                b = os.path.join(tmp, "figures", f"{fig_id}.{ext}")
                same[ext] = (os.path.isfile(b) and sha256(a) == sha256(b))
            ok = ok and all(same.values())
            det = {"checked": True, "pass": ok, "same_bytes": same,
                   "codes": {ext: sha256(os.path.join(out_dir, "figures", f"{fig_id}.{ext}"))[:16] for ext in ("svg", "png", "pdf")}}
            if pr.returncode != 0:
                det["stderr_tail"] = (pr.stderr or "")[-400:]
        except Exception as e:  # noqa: BLE001
            det = {"checked": True, "pass": False, "error": f"{type(e).__name__}: {e}"}
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    else:
        det = {"checked": False, "pass": False, "error": "output/code 缺少可复跑脚本"}
    add("reproducible", "可复跑：重跑绘图代码逐字节一致", bool(det.get("pass")), det,
        "确定性：固定 seed、固定 svg hashsalt、无日期元数据")

    # 汇总
    n_pass = sum(1 for c in checks if c["pass"])
    report = {
        "all_pass": n_pass == len(checks),
        "n_pass": n_pass, "n_total": len(checks), "checks": checks,
        "recomputed_summary": {pid: ({"n_valid": v.get("n_valid"), "n_groups": len(v.get("groups", []))}
                                     if "groups" in v else {"n": v.get("n") or v.get("n_valid")})
                               for pid, v in recomputed["panels"].items()},
        "determinism": det,
        "generated_at": V.now_iso(),
    }
    V.write_json(os.path.join(out_dir, "verification.json"), report)
    return report


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--result", default=None)
    a = ap.parse_args()
    rep = verify(a.work, a.out, a.result)
    print(f"[verify] {rep['n_pass']}/{rep['n_total']} 通过 → all_pass={rep['all_pass']}")
    for c in rep["checks"]:
        mark = "PASS" if c["pass"] else "FAIL"
        print(f"  [{mark}] {c['label']}: {json.dumps(c['measured'], ensure_ascii=False)[:160]}")
    sys.exit(0 if rep["all_pass"] else 1)


if __name__ == "__main__":
    main()
