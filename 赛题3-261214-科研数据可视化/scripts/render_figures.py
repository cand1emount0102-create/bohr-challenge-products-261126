#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Step 5 · 渲染可发表图件（SVG/PNG/PDF），确定性、与统计结果同源。

只按 work/plot_plan.json 与 work/stats.json 执行；所有文字/数字来自统计数据与数据字典，
不硬编码任何具体案例的列名或结论。可独立复跑（复制到 output/code 后仍可直接运行）。

用法:
    python scripts/render_figures.py --data output/data/plot_data.csv \
        --plan output/code/plot_plan.json --stats output/stats/summary_stats.json \
        --out output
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
import theme as T  # noqa: E402

import numpy as np  # noqa: E402

SHORT_TEST = {
    "Kruskal-Wallis H": "Kruskal-Wallis",
    "One-way ANOVA": "ANOVA",
    "Welch t-test": "Welch t",
    "Mann-Whitney U": "Mann-Whitney",
    "descriptive_only": "",
    "unavailable": "",
}


# ---------------------------------------------------------------- 基础工具

def _read_json(path):
    with open(path, encoding="utf-8-sig") as f:
        return json.load(f)


def load_rows(path):
    with open(path, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    return rows


def _fnum(r, field):
    s = str(r.get(field, "")).strip()
    if s == "":
        return None
    try:
        v = float(s)
    except ValueError:
        return None
    return v


def _fmt_p(p):
    if p is None:
        return "p = NA"
    if p < 0.001:
        return "p < 0.001"
    if p > 0.999:
        return "p > 0.999"
    return f"p = {p:.3f}"


def _fmt_p_short(p):
    if p is None:
        return "p = NA"
    if p < 0.001:
        return "p < 0.001"
    if p > 0.999:
        return "p > 0.999"
    return f"p = {p:.3f}"


def _test_phrase(test):
    name = test.get("name")
    if name in ("descriptive_only", "unavailable", None):
        return ""
    short = SHORT_TEST.get(name, name)
    if short:
        return f"{short} {_fmt_p_short(test.get('p'))}"
    return ""


def _need_cjk(plan):
    import re
    lab = plan.get("labels") or {}
    parts = [str(lab.get("title") or ""), str(lab.get("x") or ""), str(lab.get("x_axis") or ""),
             str(lab.get("legend_title") or "")]
    for pl in lab.get("panels") or []:
        parts += [str(pl.get(k) or "") for k in ("display", "ylabel", "title_base")]
    parts += [str(v) for v in (lab.get("variable_labels") or {}).values()]
    parts += [str(v) for v in (plan.get("variable_labels") or {}).values()]
    return bool(re.search(r"[\u4e00-\u9fff]", " ".join(parts)))


def _insert_log_note(axis_label, note="log10 scale"):
    s = str(axis_label or "")
    if "(" in s:
        head, tail = s.rsplit("(", 1)
        return f"{head.rstrip()}, {note} ({tail}"
    return f"{s}, {note}" if s else note


def _tick_n(label, n):
    return f"{label}\n(n={int(n)})"


def _plabel(plan, pid):
    for p in plan["labels"]["panels"]:
        if str(p.get("id")) == str(pid):
            return p
    return {"id": pid, "title_base": "", "ylabel": "", "unit": None, "unit_unknown": False}


# ---------------------------------------------------------------- 各图型

def draw_box_strip(ax, panel, rows, plan, stats, channels, font_info):
    pid = panel["id"]
    blk = stats["panels"][pid]
    var = panel["variable"]
    groups = blk["group_order"]
    n_valid = blk["n_valid"]
    # 每组取值
    vals = []
    for g in groups:
        xs = []
        for r in rows:
            if panel.get("filter_field") is not None and str(r.get(panel["filter_field"], "")).strip() != str(panel["filter_value"]):
                continue
            if str(r.get(plan["variables"]["x"], "")).strip() != g:
                continue
            v = _fnum(r, var)
            if v is not None:
                xs.append(v)
        vals.append(xs)
    for gi, (g, xs) in enumerate(zip(groups, vals)):
        ch = channels[gi % len(channels)]
        color = ch["color"]
        ax.boxplot([xs], positions=[gi], widths=0.55, patch_artist=True, showfliers=False,
                   manage_ticks=False,
                   medianprops=dict(color="#222222", linewidth=T.LINEWIDTH["median"]),
                   whiskerprops=dict(color=color, linewidth=T.LINEWIDTH["error"]),
                   capprops=dict(color=color, linewidth=T.LINEWIDTH["error"]),
                   boxprops=dict(facecolor=T.mix_with_white(color, 0.72), edgecolor=color,
                                 linewidth=T.LINEWIDTH["error"]),
                   zorder=2)
        rng = np.random.default_rng(T.SEED + ord(pid) * 131 + gi * 17)
        jitter = rng.uniform(-0.13, 0.13, size=len(xs))
        ax.scatter(np.asarray([gi] * len(xs)) + jitter, xs, s=7, marker=ch["marker"],
                   color=color, alpha=0.58, linewidths=0, zorder=3)
    ax.set_xticks(range(len(groups)))
    ax.set_xticklabels([_tick_n(g, len(xs)) for g, xs in zip(groups, vals)])
    ax.set_xlim(-0.6, len(groups) - 0.4)
    allv = [v for xs in vals for v in xs]
    if allv:
        lo, hi = min(allv), max(allv)
        span = (hi - lo) or max(1e-9, abs(hi) * 0.1 or 1.0)
        ax.set_ylim(lo - 0.08 * span, hi + 0.10 * span)
    # 显著性括号：面板数 ≤6 且 2–5 组时，对两两比较（Holm 校正 p）绘制括号与星号；多面板不画以免遮挡
    n_panels_all = len(plan.get("variables", {}).get("panels") or [])
    test_blk = blk.get("test") or {}
    sig_pair = []
    if 2 <= len(groups) <= 5 and (test_blk.get("name") not in ("descriptive_only", "unavailable", None)):
        raw_pairs = test_blk.get("pairwise") or []
        if raw_pairs:
            for q in raw_pairs:
                if q.get("p_adj_holm") is not None:
                    sig_pair.append((q.get("g1"), q.get("g2"), float(q["p_adj_holm"])))
        elif len(groups) == 2 and test_blk.get("p") is not None:
            sig_pair.append((groups[0], groups[1], float(test_blk["p"])))
    draw_sig = bool(sig_pair) and n_panels_all <= 6
    if draw_sig and allv:
        def _gidx(g):
            return groups.index(g) if g in groups else None
        items = []
        for g1, g2, pv in sig_pair:
            i1, i2 = _gidx(g1), _gidx(g2)
            if i1 is None or i2 is None or i1 == i2:
                continue
            a, b = min(i1, i2), max(i1, i2)
            items.append((a, b, pv))
        items.sort(key=lambda t: (t[1] - t[0], t[0], t[1]))
        step = 0.105 * span
        cur = hi + 0.14 * span
        for a, b, pv in items:
            stars = "***" if pv < 0.001 else "**" if pv < 0.01 else "*" if pv < 0.05 else "ns"
            ax.plot([a, a, b, b], [cur - 0.02 * span, cur, cur, cur - 0.02 * span],
                    color="#444444", linewidth=0.6, clip_on=False, zorder=4)
            ax.text((a + b) / 2.0, cur + 0.008 * span, stars, ha="center", va="bottom",
                    fontsize=7.0, color="#222222", zorder=5)
            cur += step
        ax.set_ylim(lo - 0.08 * span, cur + 0.03 * span)
    pl = _plabel(plan, pid)
    dense = len(plan.get("variables", {}).get("panels") or []) > 6
    phrase = _test_phrase(blk.get("test") or {})
    line2 = f"n = {n_valid}" + (f"; {phrase}" if phrase else "")
    xlab = plan["labels"].get("x_axis") or plan["variables"].get("x") or ""
    if dense:
        # 紧凑小多图：字号保持 ≥7 pt，标目拆两行防重叠；检验名与 p 值分行可读
        yl = pl.get("ylabel") or var
        if " (" in yl and ")" in yl:
            head, tail = yl.split(" (", 1)
            yl = f"{head}\n({tail}"
        ax.set_ylabel(yl, fontsize=7.0, labelpad=1.5)
        ax.set_xlabel(xlab, fontsize=7.0, labelpad=1.5)
        ax.tick_params(axis="both", labelsize=7.0, pad=1.5)
        for lab in ax.get_xticklabels():
            lab.set_fontsize(7.0)
        title_txt = f"({pid}) {pl.get('title_base')}\nn = {n_valid}"
        if phrase:
            title_txt += f"\n{phrase}"
        ax.set_title(title_txt, pad=3.5, loc="left", fontsize=7.0)
    else:
        ax.set_ylabel(pl.get("ylabel") or var)
        ax.set_xlabel(xlab)
        ax.set_title(f"({pid}) {pl.get('title_base')}\n{line2}", pad=5, loc="left")
    ax.grid(axis="y", linestyle="-")
    ax.set_axisbelow(True)
    return {"legend_kind": "groups", "groups": groups}


def draw_bar_error(ax, panel, rows, plan, stats, channels, font_info):
    pid = panel["id"]
    blk = stats["panels"][pid]
    var = panel["variable"]
    groups = blk["group_order"]
    horizontal = plan.get("orientation") == "h"
    means, sds, ns = [], [], []
    gstats = {g["group"]: g for g in blk["groups"]}
    vals_by_g = {}
    for g in groups:
        xs = []
        for r in rows:
            if str(r.get(plan["variables"]["x"], "")).strip() != g:
                continue
            if panel.get("filter_field") is not None and str(r.get(panel["filter_field"], "")).strip() != str(panel["filter_value"]):
                continue
            v = _fnum(r, var)
            if v is not None:
                xs.append(v)
        vals_by_g[g] = xs
        d = gstats.get(g, {})
        means.append(d.get("mean") or 0.0)
        sds.append(d.get("sd"))
        ns.append(len(xs))
    if horizontal:
        order = sorted(range(len(groups)), key=lambda i: (means[i] if means[i] is not None else 0), reverse=True)
        groups = [groups[i] for i in order]
        means = [means[i] for i in order]
        sds = [sds[i] for i in order]
        ns = [ns[i] for i in order]
        vals_by_g = {g: vals_by_g[g] for g in groups}
    pos = np.arange(len(groups), dtype=float)
    for gi, g in enumerate(groups):
        ch = channels[gi % len(channels)]
        color = ch["color"]
        sd = sds[gi] if sds[gi] is not None else 0.0
        if horizontal:
            ax.barh(pos[gi], means[gi], height=0.62, color=T.mix_with_white(color, 0.55),
                    edgecolor=color, linewidth=0.8, zorder=2)
            if sd > 0:
                ax.errorbar(means[gi], pos[gi], xerr=sd, fmt="none", ecolor="#222222", elinewidth=0.9,
                            capsize=2.5, capthick=0.9, zorder=3)
            rng = np.random.default_rng(T.SEED + ord(pid) * 131 + gi * 19)
            xs = np.asarray(vals_by_g[g], dtype=float)
            if len(xs):
                jitter = rng.uniform(-0.16, 0.16, size=len(xs))
                ax.scatter(xs, np.asarray([pos[gi]] * len(xs)) + jitter, s=7, marker=ch["marker"],
                           color=color, alpha=0.6, linewidths=0, zorder=4)
        else:
            ax.bar(pos[gi], means[gi], width=0.62, color=T.mix_with_white(color, 0.55),
                   edgecolor=color, linewidth=0.8, zorder=2)
            if sd > 0:
                ax.errorbar(pos[gi], means[gi], yerr=sd, fmt="none", ecolor="#222222", elinewidth=0.9,
                            capsize=2.5, capthick=0.9, zorder=3)
            rng = np.random.default_rng(T.SEED + ord(pid) * 131 + gi * 19)
            xs = np.asarray(vals_by_g[g], dtype=float)
            if len(xs):
                jitter = rng.uniform(-0.16, 0.16, size=len(xs))
                ax.scatter(np.asarray([pos[gi]] * len(xs)) + jitter, xs, s=7, marker=ch["marker"],
                           color=color, alpha=0.6, linewidths=0, zorder=4)
    phrase = _test_phrase(blk.get("test") or {})
    line2 = f"n = {blk['n_valid']}; error bars = ±1 SD" + (f"; {phrase}" if phrase else "")
    if horizontal:
        pl = _plabel(plan, pid)
        line2_h = f"n = {blk['n_valid']}" + (f"; {phrase}" if phrase else "")
        ax.set_yticks(pos)
        ax.set_yticklabels([f"{g} (n={int(n)})" for g, n in zip(groups, ns)], fontsize=T.FONT_SIZES["n_label"])
        ax.set_xlim(0, max((m + (d or 0)) for m, d in zip(means, sds)) * 1.12 or 1.0)
        ax.set_xlabel((pl.get("ylabel") or var) + "\nbar = mean ±1 SD; dot = obs")
        ax.set_ylabel(plan["labels"]["x_axis"] or plan["variables"]["x"])
        ax.set_title(f"({pid}) {pl.get('title_base')}\n{line2_h}", pad=5, loc="left")
        ax.grid(axis="x", linestyle="-")
        ax.invert_yaxis()
    else:
        ax.set_xticks(pos)
        ax.set_xticklabels([_tick_n(g, n) for g, n in zip(groups, ns)])
        ax.set_ylim(0, max((m + (d or 0)) for m, d in zip(means, sds)) * 1.18 or 1.0)
        pl = _plabel(plan, pid)
        ax.set_ylabel(pl.get("ylabel") or var)
        ax.set_xlabel(plan["labels"].get("x_axis") or plan["variables"].get("x") or "")
        ax.set_title(f"({pid}) {pl.get('title_base')}\n{line2}", pad=5, loc="left")
        ax.grid(axis="y", linestyle="-")
    ax.set_axisbelow(True)
    if any(n < 2 for n in ns):
        ax.text(0.99, 0.98, "SD undefined for n<2 group", transform=ax.transAxes, ha="right", va="top",
                fontsize=T.FONT_SIZES["annot"], color="#8A3A00")
    return {"legend_kind": "none", "groups": groups}


def draw_scatter_trend(ax, panel, rows, plan, stats, channels, font_info):
    pid = panel["id"]
    blk = stats["panels"][pid]
    xf = plan["variables"]["x"]
    yf = panel["variable"]
    gf = plan.get("variables", {}).get("group")
    pairs_all = []
    for r in rows:
        x, y = _fnum(r, xf), _fnum(r, yf)
        if x is None or y is None:
            continue
        g = str(r.get(gf, "")).strip() if gf else None
        pairs_all.append((x, y, g))
    xs = [p[0] for p in pairs_all]
    log_x = False
    if xs and min(xs) > 0 and (max(xs) / min(xs)) > 100:
        log_x = True
    panel_note = {}
    # 分组或整体
    if gf:
        groups = blk.get("group_order") or list(OrderedDict.fromkeys(p[2] for p in pairs_all if p[2]))
        for gi, g in enumerate(groups):
            sub = [p for p in pairs_all if p[2] == g]
            ch = channels[gi % len(channels)]
            color = ch["color"]
            ax.scatter([p[0] for p in sub], [p[1] for p in sub], s=16, marker=ch["marker"],
                       color=color, alpha=0.72, linewidths=0.3, edgecolors="white", zorder=3, label=g)
            gstat = next((b for b in blk.get("by_group", []) if b.get("group") == g), None)
            if gstat and gstat.get("ols_slope") is not None and gstat.get("n", 0) >= 3:
                _draw_fit(ax, sub, gstat, color, log_x)
    else:
        ch = channels[0]
        color = ch["color"]
        ax.scatter(xs, [p[1] for p in pairs_all], s=16, marker=ch["marker"], color=color,
                   alpha=0.72, linewidths=0.3, edgecolors="white", zorder=3, label=f"Observations (n={blk.get('n', 0)})")
        if blk.get("ols_slope") is not None and blk.get("n", 0) >= 3:
            _draw_fit(ax, pairs_all, blk, color, log_x, label="OLS fit (95% CI)")
    if log_x:
        ax.set_xscale("log")
    # 轴标目保持与计划一致（含单位）；log10 尺度在统计注释框与图注/encoding 中明确标注
    ax.set_xlabel(plan["labels"].get("x_axis") or xf)
    pl = _plabel(plan, pid)
    ax.set_ylabel(pl.get("ylabel") or yf)
    title = f"({pid}) {pl.get('title_base')} vs {plan['labels'].get('x') or xf}"
    ax.set_title(title, pad=5, loc="left")
    ax.grid(True, linestyle="-", axis="both")
    ax.set_axisbelow(True)
    # 统计注释框
    lines = []
    if blk.get("note"):
        lines.append(blk["note"])
    else:
        r, p = blk.get("pearson_r"), blk.get("pearson_p")
        if r is not None:
            lines.append(f"n = {blk.get('n')}")
            lines.append(f"Pearson r = {r:.3f}, {_fmt_p(p)}")
            if blk.get("pearson_ci_low") is not None:
                lines.append(f"95% CI [{blk['pearson_ci_low']:.3f}, {blk['pearson_ci_high']:.3f}]")
            lines.append(f"Spearman ρ = {blk.get('spearman_rho', float('nan')):.3f}, {_fmt_p(blk.get('spearman_p'))}")
            if log_x:
                lines.append("x axis: log10 scale")
    if lines:
        ax.text(0.02, 0.98, "\n".join(lines), transform=ax.transAxes, va="top", ha="left",
                fontsize=T.FONT_SIZES["annot"],
                bbox=dict(boxstyle="round,pad=0.25", facecolor="white", edgecolor="none", alpha=0.82))
    panel_note["log_x"] = log_x
    return {"legend_kind": "groups" if gf else "series", "groups": blk.get("group_order") or [],
            "log_x": log_x}


def _draw_fit(ax, pts, cstat, color, log_x, label=None):
    xs = np.asarray([p[0] for p in pts], dtype=float)
    ys = np.asarray([p[1] for p in pts], dtype=float)
    slope, intercept = cstat["ols_slope"], cstat["ols_intercept"]
    x_sorted = np.sort(xs)
    if len(x_sorted) < 2:
        return
    grid = np.linspace(float(x_sorted[0]), float(x_sorted[-1]), 120)
    yhat = slope * grid + intercept
    s_err, tcrit, dof = cstat.get("s_err"), cstat.get("t_crit"), cstat.get("residual_dof", 0)
    if s_err is not None and tcrit is not None and dof and dof > 0:
        xbar = float(xs.mean())
        sxx = float(np.sum((xs - xbar) ** 2))
        n = len(xs)
        if sxx > 0:
            se_line = s_err * np.sqrt(1.0 / n + (grid - xbar) ** 2 / sxx)
            band = tcrit * se_line
            ax.fill_between(grid, yhat - band, yhat + band, color=color, alpha=0.15, linewidth=0, zorder=1)
    ax.plot(grid, yhat, color=color, linewidth=T.LINEWIDTH["data"], zorder=2, label=label)


def draw_heatmap(ax, panel, rows, plan, stats, channels, font_info):
    pid = panel["id"]
    blk = stats["panels"][pid]
    fields = blk["variables"]
    mat = np.asarray(blk["matrix"], dtype=float)
    from matplotlib.colors import LinearSegmentedColormap
    cmap = LinearSegmentedColormap.from_list("okabe_div", ["#0072B2", "#F7F7F7", "#D55E00"])
    im = ax.imshow(mat, cmap=cmap, vmin=-1, vmax=1, aspect="auto", interpolation="nearest")
    labels = []
    vlab = (plan.get("labels") or {}).get("variable_labels") or plan.get("variable_labels") or {}
    for f in fields:
        labels.append(vlab.get(f) or f)
    ax.set_xticks(range(len(fields)))
    ax.set_yticks(range(len(fields)))
    ax.set_xticklabels(labels, rotation=40, ha="right", rotation_mode="anchor")
    ax.set_yticklabels(labels)
    fs = 7.5 if len(fields) <= 10 else 7.0
    for i in range(len(fields)):
        for j in range(len(fields)):
            v = mat[i, j]
            txt_color = "white" if abs(v) >= 0.55 else "#222222"
            vtxt = "0.00" if abs(v) < 0.005 else f"{v:.2f}"
            ax.text(j, i, vtxt, ha="center", va="center", fontsize=fs, color=txt_color)
    cb = ax.figure.colorbar(im, ax=ax, fraction=0.046, pad=0.04, ticks=[-1, -0.5, 0, 0.5, 1])
    cb.set_label("Pearson r (dimensionless)", fontsize=T.FONT_SIZES["label"])
    cb.ax.tick_params(labelsize=T.FONT_SIZES["tick"])
    n_min = int(np.min(np.asarray(blk["n_pairs"])))
    n_max = int(np.max(np.asarray(blk["n_pairs"])))
    ax.set_title(f"({pid}) Correlation matrix (Pearson r; pairwise n = {n_min}–{n_max})", pad=6, loc="left")
    ax.set_xlabel("Variable (unit as in data dictionary)")
    ax.set_ylabel("Variable")
    return {"legend_kind": "colorbar", "groups": [], "color_range": [-1.0, 1.0],
            "colorbar_label": "Pearson r (dimensionless)", "vars": fields}


def draw_line_series(ax, panel, rows, plan, stats, channels, font_info):
    pid = panel["id"]
    blk = stats["panels"][pid]
    yf = panel["variable"]
    xf = plan["variables"]["x"]
    import datetime as dt
    for si, ser in enumerate(blk["series"]):
        ch = channels[si % len(channels)]
        color = ch["color"]
        pts = ser["points"]
        if not pts:
            continue
        if blk.get("x_is_date"):
            xs = [dt.datetime.fromisoformat(str(p["x"]).replace("Z", "+00:00")) for p in pts]
        else:
            xs = [float(p["x"]) for p in pts]
        means = np.asarray([p["mean"] for p in pts], dtype=float)
        sds = [p["sd"] if p["sd"] is not None else 0.0 for p in pts]
        label = ser["series"] if ser["series"] is not None else "Mean ± SD"
        if any(p["sd"] is not None and p["sd"] > 0 for p in pts):
            ax.errorbar(xs, means, yerr=sds, fmt=ch["marker"] + ch["linestyle"], color=color,
                        linewidth=T.LINEWIDTH["data"], markersize=4.2, capsize=2.5,
                        elinewidth=T.LINEWIDTH["error"], capthick=0.8, label=label, zorder=3)
        else:
            ax.plot(xs, means, marker=ch["marker"], linestyle=ch["linestyle"], color=color,
                    linewidth=T.LINEWIDTH["data"], markersize=4.2, label=label, zorder=3)
    ax.set_xlabel(plan["labels"].get("x_axis") or xf)
    pl = _plabel(plan, pid)
    ax.set_ylabel(pl.get("ylabel") or yf)
    n_valid = sum(s.get("n_valid", 0) for s in blk["series"])
    test_line = ""
    tr = (blk["series"][0].get("trend") if blk["series"] else None) or {}
    if tr.get("spearman_rho") is not None:
        test_line = f"; Spearman ρ = {tr['spearman_rho']:.3f}, {_fmt_p_short(tr.get('spearman_p'))}"
    ax.set_title(f"({pid}) {pl.get('title_base')} over {plan['labels'].get('x') or xf}\nn = {n_valid}{test_line}",
                 pad=5, loc="left")
    ax.grid(axis="y", linestyle="-")
    ax.set_axisbelow(True)
    if blk.get("x_is_date"):
        for lab in ax.get_xticklabels():
            lab.set_rotation(25)
            lab.set_ha("right")
    return {"legend_kind": "series", "groups": [s["series"] for s in blk["series"] if s["series"] is not None]}


def draw_histogram(ax, panel, rows, plan, stats, channels, font_info):
    pid = panel["id"]
    blk = stats["panels"][pid]
    color = channels[0]["color"]
    if not blk.get("bin_edges"):
        ax.text(0.5, 0.5, "Not enough valid observations to plot distribution",
                transform=ax.transAxes, ha="center", va="center")
        pl = _plabel(plan, pid)
        ax.set_title(f"({pid}) {pl.get('title_base')}\nn = {blk.get('n_valid', 0)}", pad=5, loc="left")
        return {"legend_kind": "none", "groups": []}
    edges = np.asarray(blk["bin_edges"], dtype=float)
    counts = np.asarray(blk["counts"], dtype=int)
    widths = np.diff(edges)
    ax.bar(edges[:-1], counts, width=widths, align="edge", color=T.mix_with_white(color, 0.55),
           edgecolor=color, linewidth=0.8, label=f"Histogram (n = {blk['n_valid']}, {blk.get('n_bins', len(counts))} bins)", zorder=2)
    if blk.get("kde_x"):
        ax.plot(blk["kde_x"], blk["kde_density"], color=channels[1]["color"], linewidth=1.3,
                label="KDE (scaled to count)", zorder=3)
    pl = _plabel(plan, pid)
    ax.set_xlabel(pl.get("ylabel") or panel["variable"])
    ax.set_ylabel("Number of observations")
    ax.set_title(f"({pid}) Distribution of {pl.get('title_base')}\nn = {blk['n_valid']} valid; "
                 f"excluded missing = {blk.get('n_missing_excluded', 0)}", pad=5, loc="left")
    ax.grid(axis="y", linestyle="-")
    ax.set_axisbelow(True)
    ymax = max(int(counts.max()) if len(counts) else 1, 1)
    ax.set_ylim(0, ymax * 1.18)
    return {"legend_kind": "series", "groups": []}


def draw_stacked_bar(ax, panel, rows, plan, stats, channels, font_info):
    pid = panel["id"]
    blk = stats["panels"][pid]
    groups = blk["groups"]
    cats = blk["categories"]
    counts = np.asarray(blk["counts"], dtype=float)
    row_sums = counts.sum(axis=1, keepdims=True)
    props = counts / np.where(row_sums == 0, 1, row_sums) * 100.0
    bottom = np.zeros(len(groups))
    for ci, c in enumerate(cats):
        ch = channels[ci % len(channels)]
        ax.bar(range(len(groups)), props[:, ci], bottom=bottom, width=0.62,
               color=T.mix_with_white(ch["color"], 0.35) if ci % 2 else ch["color"],
               edgecolor="white", linewidth=0.6, hatch=ch["hatch"], label=c, zorder=2)
        for gi in range(len(groups)):
            if props[gi, ci] >= 6.0:
                ax.text(gi, bottom[gi] + props[gi, ci] / 2, f"{props[gi, ci]:.0f}%", ha="center", va="center",
                        fontsize=T.FONT_SIZES["annot"], color="white" if ci % 2 == 0 and ci < 4 else "#222222")
        bottom += props[:, ci]
    ax.set_xticks(range(len(groups)))
    ax.set_xticklabels([_tick_n(g, int(row_sums[i, 0])) for i, g in enumerate(groups)])
    ax.set_ylim(0, 100)
    ax.set_ylabel("Percentage of samples (%)")
    ax.set_xlabel(plan["labels"].get("x_axis") or plan["variables"].get("group") or "")
    chi = blk.get("chi2") or {}
    line2 = f"n = {blk.get('n_total', 0)}"
    if chi.get("p") is not None:
        line2 += f"; χ² test {_fmt_p_short(chi.get('p'))}"
    pl = _plabel(plan, pid)
    ax.set_title(f"({pid}) {pl.get('title_base')} composition by {plan['labels'].get('x') or ''}\n{line2}",
                 pad=5, loc="left")
    ax.grid(axis="y", linestyle="-")
    ax.set_axisbelow(True)
    return {"legend_kind": "groups", "groups": cats, "fig_width_mm": plan["figure"]["width_mm"]}


# ---------------------------------------------------------------- 主流程

def render(data_path: str, plan_path: str, stats_path: str, out_dir: str) -> dict:
    plan = _read_json(plan_path)
    stats = _read_json(stats_path)
    rows = load_rows(data_path)
    out_dir = os.path.abspath(out_dir)
    fig_dir = os.path.join(out_dir, "figures")
    os.makedirs(fig_dir, exist_ok=True)
    if plan.get("status") != "ok":
        meta = {"status": "failed", "reason": plan.get("reason", "plan not ok"), "files": [],
                "warnings": ["计划失败，未渲染图件"]}
        with open(os.path.join(out_dir, "figure_meta.json"), "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=2)
        return meta

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch

    # 是否含中文：既看计划标签，也看数据单元格（分组名/中文列名值），避免用拉丁字体画中文变方块
    need_cjk = _need_cjk(plan)
    if not need_cjk:
        import re as _re
        scan_cols = [plan["variables"].get("x"), plan["variables"].get("group"),
                     plan["variables"].get("facet")] + list(plan["variables"].get("y") or [])
        scan_cols = [c for c in scan_cols if c]
        for r in rows[:500]:
            for c in scan_cols:
                if _re.search(r"[\u4e00-\u9fff]", str(r.get(c, ""))):
                    need_cjk = True
                    break
            if need_cjk:
                break
    font_info = T.discover_font(need_cjk=need_cjk)
    T.apply_style(font_info["font"])
    warnings = []
    if font_info.get("warn"):
        warnings.append(font_info["warn"])

    ct = plan["chart_type"]
    panels = plan["variables"]["panels"]
    W = float(plan["figure"]["width_mm"]) / 25.4
    H = float(plan["figure"]["height_mm"]) / 25.4
    dpi = int(plan["export"].get("png_dpi", 300))
    layout = plan["figure"].get("layout", "single")
    if layout.startswith("grid") and layout[4:].isdigit():
        ncols = int(layout[4:])
        nrows = int(math.ceil(len(panels) / float(ncols)))
    elif len(panels) <= 1:
        nrows, ncols = 1, 1
    elif len(panels) == 2:
        nrows, ncols = 1, 2
    elif len(panels) == 3:
        nrows, ncols = 1, 3
    elif len(panels) <= 4:
        nrows, ncols = 2, 2
    else:
        nrows, ncols = 2, 3
    fig, axes = plt.subplots(nrows, ncols, figsize=(W, H), squeeze=False)
    axes_flat = [a for row in axes for a in row]

    # 类别通道：box/bar 按分组类别数；stacked 按构成类别数；scatter 按分组数（否则 1）；line 按系列数
    groups_for_channels = []
    if ct in ("box_strip", "bar_error"):
        # 取第一面板的组顺序（或水平和排序前）
        first = stats["panels"].get(panels[0]["id"], {})
        groups_for_channels = first.get("group_order") or []
    elif ct == "stacked_bar":
        first = stats["panels"].get(panels[0]["id"], {})
        groups_for_channels = first.get("categories") or []
    elif ct == "scatter_trend":
        first = stats["panels"].get(panels[0]["id"], {})
        groups_for_channels = first.get("group_order") or ["obs"]
    elif ct == "line_series":
        first = stats["panels"].get(panels[0]["id"], {})
        groups_for_channels = [s["series"] for s in first.get("series", [])] or ["series"]
    elif ct == "histogram_density":
        groups_for_channels = ["hist", "kde"]
    else:
        groups_for_channels = ["default"]
    channels = T.assign_channels(max(1, len(groups_for_channels)))
    notes_fig = []
    if len(groups_for_channels) > len(T.PALETTE):
        notes_fig.append(f"类别数 {len(groups_for_channels)} 超过调色板容量 {len(T.PALETTE)}：颜色循环，"
                         "但每个类别都有直接标签（坐标轴刻度/图例）区分，不单独依赖颜色")

    if ct == "heatmap_corr":
        plan.setdefault("variable_labels", (plan.get("labels") or {}).get("variable_labels") or
                        {f: f for f in plan["variables"]["y"]})

    legend_spec = None
    panel_meta = {}
    for idx, panel in enumerate(panels):
        ax = axes_flat[idx]
        if ct == "box_strip":
            res = draw_box_strip(ax, panel, rows, plan, stats, channels, font_info)
        elif ct == "bar_error":
            res = draw_bar_error(ax, panel, rows, plan, stats, channels, font_info)
        elif ct == "scatter_trend":
            res = draw_scatter_trend(ax, panel, rows, plan, stats, channels, font_info)
        elif ct == "heatmap_corr":
            res = draw_heatmap(ax, panel, rows, plan, stats, channels, font_info)
        elif ct == "line_series":
            res = draw_line_series(ax, panel, rows, plan, stats, channels, font_info)
        elif ct == "histogram_density":
            res = draw_histogram(ax, panel, rows, plan, stats, channels, font_info)
        elif ct == "stacked_bar":
            res = draw_stacked_bar(ax, panel, rows, plan, stats, channels, font_info)
        else:
            res = {"legend_kind": "none", "groups": []}
        panel_meta[panel["id"]] = res
        if res.get("legend_kind") in ("groups", "series") and legend_spec is None:
            legend_spec = {"kind": res.get("legend_kind"), "labels": res.get("groups") or [], "panel": panel["id"]}
    for idx in range(len(panels), len(axes_flat)):
        axes_flat[idx].set_visible(False)

    # 边距（按布局给足留白，绝对不用 bbox_inches=tight，保证画布物理尺寸精确）
    if ct == "heatmap_corr":
        left, right, top, bottom = 0.22, 0.88, 0.88, 0.27
        wspace = hspace = 0.0
    elif layout in ("single",):
        if ct == "line_series":
            bottom = 0.30
        elif ct == "scatter_trend":
            bottom = 0.16 if not legend_spec else 0.24
        elif ct == "box_strip" or ct == "bar_error":
            bottom = 0.31 if legend_spec else 0.20
        elif ct == "stacked_bar":
            bottom = 0.27 if legend_spec else 0.20
        elif ct == "histogram_density":
            bottom = 0.25
        else:
            bottom = 0.24 if legend_spec else 0.18
        left, right, top = 0.155, 0.975, 0.87
        wspace = hspace = 0.0
    elif layout == "single_h":
        left, right, top, bottom = 0.30, 0.975, 0.90, 0.19
        wspace = hspace = 0.0
    elif nrows == 1:
        left, right, top, bottom = 0.065, 0.99, 0.84, (0.29 if legend_spec else 0.21)
        wspace, hspace = 0.30, 0.0
    elif layout.startswith("grid"):
        left, right, top, bottom = 0.062, 0.995, 0.955, 0.082
        wspace, hspace = 0.42, 0.78
    elif nrows == 2 and ncols == 2:
        left, right, top, bottom = 0.085, 0.985, 0.90, 0.175
        wspace, hspace = 0.27, 0.52
    else:
        left, right, top, bottom = 0.075, 0.99, 0.92, 0.14
        wspace, hspace = 0.30, 0.58
    fig.subplots_adjust(left=left, right=right, top=top, bottom=bottom, wspace=wspace, hspace=hspace)

    # 图例（统一放在底部居中，避免遮挡数据；标注误差线/箱体定义见 caption）
    if legend_spec:
        labels = legend_spec.get("labels") or []
        if ct in ("box_strip", "bar_error", "stacked_bar") and labels:
            handles = []
            for i, lab in enumerate(labels):
                ch = channels[i % len(channels)]
                if ct == "box_strip":
                    handles.append(Line2D([0], [0], marker=ch["marker"], color=ch["color"], linestyle="none",
                                          markersize=4.8, label=lab))
                elif ct == "bar_error":
                    handles.append(Patch(facecolor=T.mix_with_white(ch["color"], 0.55), edgecolor=ch["color"],
                                         label=lab))
                else:
                    handles.append(Patch(facecolor=T.mix_with_white(ch["color"], 0.35) if i % 2 else ch["color"],
                                         edgecolor="white", hatch=ch["hatch"], label=lab))
            title = plan["labels"].get("legend_title") or ""
            if ct in ("box_strip", "bar_error"):
                # 加入箱体/误差线说明手柄，让图例自身也说明编码含义（独立读图）
                if ct == "box_strip":
                    handles.append(Line2D([0], [0], color="#555555", lw=1.1, marker="s", markersize=6,
                                          markerfacecolor="white", label="box=IQR; whisker=1.5×IQR"))
                else:
                    handles.append(Line2D([0], [0], color="#222222", lw=0.9, marker="_", markersize=8,
                                          label="error bar = ±1 SD"))
            if ct == "stacked_bar" and W < 4.2:
                ncol = min(len(handles), 3)
            else:
                ncol = 2 if W < 4.2 else 4
            fig.legend(handles=handles, loc="lower center", ncol=min(len(handles), ncol), frameon=False,
                       bbox_to_anchor=(0.5, 0.012), handlelength=1.8, columnspacing=1.4,
                       fontsize=T.FONT_SIZES["legend"])
        elif ct == "scatter_trend" and labels:
            handles = []
            for i, lab in enumerate(labels):
                ch = channels[i % len(channels)]
                handles.append(Line2D([0], [0], marker=ch["marker"], color=ch["color"], linestyle="none",
                                      markersize=4.8, label=lab))
            if plan["variables"].get("group"):
                handles.append(Line2D([0], [0], color="#555555", lw=1.0, label="OLS fit per group (95% CI band)"))
            fig.legend(handles=handles, loc="lower center", ncol=min(len(handles), 4), frameon=False,
                       bbox_to_anchor=(0.5, 0.012), handlelength=1.6, fontsize=T.FONT_SIZES["legend"])
        elif ct in ("histogram_density", "line_series"):
            handles, labels2 = axes_flat[0].get_legend_handles_labels()
            if handles:
                fig.legend(handles, labels2, loc="lower center", ncol=min(len(handles), 3), frameon=False,
                           bbox_to_anchor=(0.5, 0.012), handlelength=1.6, fontsize=T.FONT_SIZES["legend"])

    fig_id = plan["figure"].get("id", "fig1")
    files = []
    # 固定元数据（固定 SOURCE_DATE_EPOCH + 去掉日期/创建者），保证重复运行逐字节一致（含 PDF CreationDate）
    os.environ["SOURCE_DATE_EPOCH"] = "1797000000"
    meta = {"Date": None, "Creator": None}
    svg_path = os.path.join(fig_dir, f"{fig_id}.svg")
    png_path = os.path.join(fig_dir, f"{fig_id}.png")
    pdf_path = os.path.join(fig_dir, f"{fig_id}.pdf")
    fig.savefig(svg_path, format="svg", metadata=meta)
    fig.savefig(png_path, format="png", dpi=dpi, metadata=meta)
    fig.savefig(pdf_path, format="pdf", metadata=meta)
    plt.close(fig)
    files = [f"figures/{fig_id}.svg", f"figures/{fig_id}.png", f"figures/{fig_id}.pdf"]

    out_meta = {
        "status": "ok", "chart_type": ct, "fig_id": fig_id,
        "figure_size_mm": [plan["figure"]["width_mm"], plan["figure"]["height_mm"]],
        "figure_size_in": [round(W, 4), round(H, 4)],
        "png_dpi": dpi, "formats": ["svg", "png", "pdf"],
        "font": font_info,
        "palette": T.PALETTE_NAME,
        "channels": {str(k): v for k, v in zip(groups_for_channels, channels)},
        "legend_labels": legend_spec["labels"] if legend_spec else [],
        "panels": panel_meta,
        "warnings": warnings, "notes": notes_fig,
        "files": files,
    }
    with open(os.path.join(out_dir, "figure_meta.json"), "w", encoding="utf-8") as f:
        json.dump(out_meta, f, ensure_ascii=False, indent=2)
    print(f"[render] {', '.join(files)}：图幅 {plan['figure']['width_mm']}×{plan['figure']['height_mm']} mm，"
          f"DPI {dpi}，字体 {font_info['font']}（CJK 可用={font_info['cjk_ok']}）")
    if warnings:
        print("[render] 警告: " + "; ".join(warnings))
    return out_meta


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--plan", required=True)
    ap.add_argument("--stats", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    meta = render(a.data, a.plan, a.stats, a.out)
    sys.exit(0 if meta.get("status") == "ok" else 3)


if __name__ == "__main__":
    main()
