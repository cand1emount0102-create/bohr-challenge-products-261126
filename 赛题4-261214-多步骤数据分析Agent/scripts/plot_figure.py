#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Step 5：由 stats.json + 清洗表生成可发表风格的 SVG 主图和 PNG 预览。

首选 matplotlib（带完整标题、刻度、图例说明与统计注释）；若运行环境没有
matplotlib，则退回只依赖标准库的简化 SVG，并在返回值里如实标记 tool_missing。
图里的每个数字（n、p 值、效应量）都取自 stats.json，不在绘图阶段重新计算推断。
"""
from __future__ import annotations

import argparse
import csv
import html
import json
import math
import os
import shutil

os.environ.setdefault("SOURCE_DATE_EPOCH", "1797000000")


def load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def fmt_p(v):
    return "not available" if v is None else f"{float(v):.4g}"


def _disp(name):
    return str(name).replace("_", " ")


def _method_en(method):
    """Figure labels stay ASCII so a minimal matplotlib install needs no CJK font."""
    m = str(method or "")
    ml = m.lower()
    if "kruskal" in ml or "克鲁斯" in m:
        return "Kruskal-Wallis H"
    if "welch" in ml:
        return "Welch t-test"
    if "anova" in ml or "方差" in m:
        return "One-way ANOVA"
    if "mann" in ml or "曼" in m:
        return "Mann-Whitney U"
    if "t检验" in m or "t-test" in ml or "ttest" in ml:
        return "t-test"
    if "卡方" in m or "chi" in ml:
        return "Chi-square test"
    if "相关" in m or "correlation" in ml:
        return "Correlation test"
    if "descriptive" in ml or not m:
        return "descriptive statistics"
    return "".join(ch if ord(ch) < 128 else " " for ch in m).strip() or "group comparison"


def _stats_line(stats, n_points):
    comp = stats.get("comparison") or {}
    # 推断 n 取实际进入检验的观测数；总描述 n 在 stats.json / 报告正文单独给出。
    bits = [_method_en(comp.get("method")), f"p = {fmt_p(comp.get('p_value'))}",
            f"n = {comp.get('n_tested', n_points)}"]
    eff = comp.get("effect_size") or {}
    if eff.get("value") is not None:
        etype = str(eff.get("type") or "effect")
        etype = etype.replace("eta_squared", "eta^2").replace("epsilon_squared", "epsilon^2")
        bits.insert(2, f"{etype} = {float(eff['value']):.3g}")
    return "; ".join(bits)


def _load_rows(clean_path):
    with open(clean_path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def _matplotlib_draw(stats, rows, value, group, comp, out, png_out, cfg, seed):
    import numpy as np
    import matplotlib
    matplotlib.use("Agg", force=True)
    import matplotlib.pyplot as plt
    from matplotlib.ticker import MaxNLocator

    plot_cfg = cfg.get("plot") or {}
    plt.rcParams.update({
        "font.family": str(plot_cfg.get("font_family", "DejaVu Sans")),
        "font.size": 10,
        "axes.titlesize": 13,
        "axes.titleweight": "bold",
        "axes.titlepad": 14,
        "axes.labelsize": 11,
        "axes.labelcolor": "#1F2937",
        "axes.edgecolor": "#475569",
        "axes.linewidth": 0.8,
        "xtick.color": "#334155",
        "ytick.color": "#334155",
        "xtick.labelsize": 10,
        "ytick.labelsize": 9.5,
        "svg.fonttype": "none",
        "svg.hashsalt": "q4-analysis-figure",
        "axes.unicode_minus": False,
    })
    base_width = float(plot_cfg.get("width", 7.2))
    base_height = float(plot_cfg.get("height", 4.6))
    fig, ax = plt.subplots(figsize=(base_width, base_height))
    palette = ["#3B6FB6", "#D97706", "#2A9D8F", "#7C5CBF", "#C2415D", "#4D7C0F"]
    rng = np.random.default_rng(seed)
    xlabel = _disp(value) + " (unit not stated)"
    if group:
        buckets = {}
        for r in rows:
            g = r.get(group, "")
            try:
                v = float(r[value])
            except (KeyError, TypeError, ValueError):
                continue
            if not math.isfinite(v):
                continue
            buckets.setdefault(str(g), []).append(v)
        def _group_order(g):
            try:
                return (0, float(g))
            except (TypeError, ValueError):
                return (1, str(g))
        groups = sorted(buckets, key=_group_order)
        # 推断检验只使用 comp["groups"] 中且 n >= min_group_n 的组；
        # 缺失分组的行仍可进入整体描述统计，但不应该被画成一个假的类别。
        # 图只画真正进入比较的组，使图中的点/组/n 与检验口径一致；
        # 被排除组的描述统计与行定位仍完整保留在 stats.json 和报告里。
        comp_groups = comp.get("groups") or {}
        min_group_n = int((cfg.get("analysis") or {}).get("min_group_n", 3))
        if comp_groups:
            eligible = [g for g in groups if g in comp_groups and len(buckets[g]) >= min_group_n]
            if eligible:
                groups = eligible
        vals = [buckets[g] for g in groups]
        many_groups = len(groups) > 6
        long_labels = any(len(_disp(g)) > 12 for g in groups)
        if many_groups:
            fig.set_size_inches(max(base_width, 0.62 * len(groups) + 2.2), max(base_height, 5.2))
        elif long_labels:
            # 长组名需要旋转；加一点画布高度与底部留白，避免 x 轴标题压到脚注。
            fig.set_size_inches(base_width, max(base_height, 5.2))
        show_points = bool(plot_cfg.get("show_points", True))
        for i, (g, arr) in enumerate(zip(groups, vals), 1):
            color = palette[(i - 1) % len(palette)]
            bp = ax.boxplot([arr], positions=[i], widths=0.50, showmeans=True, showfliers=False,
                            patch_artist=True, whis=1.5, zorder=2,
                            boxprops={"facecolor": color, "alpha": 0.22, "edgecolor": color, "linewidth": 1.5},
                            medianprops={"color": "#0F172A", "linewidth": 1.9},
                            whiskerprops={"color": color, "linewidth": 1.3},
                            capprops={"color": color, "linewidth": 1.3},
                            meanprops={"marker": "D", "markerfacecolor": "#D9480F", "markeredgecolor": "white",
                                       "markeredgewidth": 0.9, "markersize": 7.5, "zorder": 5})
        if show_points:
            for i, arr in enumerate(vals, 1):
                color = palette[(i - 1) % len(palette)]
                a = np.asarray(arr, dtype=float)
                x = i + rng.uniform(-0.155, 0.155, len(a))
                if len(a) > 2000:
                    ax.scatter(x, a, s=8, alpha=0.25, color=color, linewidths=0, zorder=3, rasterized=True)
                else:
                    ax.scatter(x, a, s=18, alpha=0.55, color=color, edgecolors="white", linewidths=0.35, zorder=3)
        # 主图只画实际进入检验的观测；n 用检验口径，不把仅描述的小组混入推断图。
        total = comp.get("n_tested", sum(len(a) for a in vals))
        ticklabels = [f"{g}\n(n = {len(a)})" for g, a in zip(groups, vals)]
        ax.set_xticks(range(1, len(groups) + 1))
        ax.set_xticklabels(ticklabels)
        if many_groups:
            for t in ax.get_xticklabels():
                t.set_rotation(42)
                t.set_rotation_mode("anchor")
                t.set_ha("right")
        elif long_labels:
            for t in ax.get_xticklabels():
                t.set_rotation(15)
                t.set_ha("right")
        ax.set_xlim(0.45, len(groups) + 0.55)
        ax.set_xlabel(_disp(group))
        ax.set_ylabel(xlabel)
        ax.set_title(f"{_disp(value)} by {_disp(group)}")
        stats_line = _stats_line(stats, total)
        sub1 = "Box = interquartile range; dark line = median; diamond = mean; dots = observations (jittered)."
        sub2 = stats_line
        # 参考线取“被画出的观测”的均值，确保图例/参考线/点数同口径；
        # 全清洗表的 overall 统计（可能含被排除的少样本组）仍只在 stats.json 与报告里报告。
        if vals:
            plotted_mean = float(np.mean(np.concatenate([np.asarray(a, dtype=float) for a in vals])))
            ax.axhline(plotted_mean, color="#64748B", linestyle=(0, (2, 4)), linewidth=1.0, zorder=1,
                       label=f"plotted mean = {plotted_mean:.4g}")
            ax.legend(loc="upper right", frameon=True, facecolor="white", framealpha=0.88, edgecolor="none",
                      fontsize=8.5)
        n_points = sum(len(a) for a in vals)
        ylabel = xlabel
    else:
        arr = []
        for r in rows:
            try:
                v = float(r[value])
            except (KeyError, TypeError, ValueError):
                continue
            if math.isfinite(v):
                arr.append(v)
        a = np.asarray(arr, dtype=float)
        bins = int(max(8, min(30, round(2 * len(a) ** (1 / 3)))))
        ax.hist(a, bins=bins, color="#3B6FB6", alpha=0.78, edgecolor="white", linewidth=0.8, zorder=2)
        overall = stats.get("overall") or {}
        mean_v = overall.get("mean", float(a.mean()) if len(a) else None)
        median_v = overall.get("median", float(np.median(a)) if len(a) else None)
        if median_v is not None:
            ax.axvline(float(median_v), color="#0F172A", linewidth=1.9, linestyle="-", zorder=4, label="median")
        if mean_v is not None:
            ax.axvline(float(mean_v), color="#D9480F", linewidth=1.7, linestyle=(0, (4, 2)), zorder=5, label="mean")
        ax.legend(frameon=False, fontsize=8.5, loc="upper right")
        ax.set_xlabel(xlabel)
        ax.set_ylabel("Frequency (count)")
        ax.set_title(f"Distribution of {_disp(value)}")
        ax.yaxis.set_major_locator(MaxNLocator(integer=True))
        groups = []
        n_points = len(a)
        sub1 = f"Histogram: {bins} equal-width bins; solid line = median; dashed line = mean."
        sd = overall.get("sd")
        sub2 = f"n = {overall.get('n', len(a))}; mean = {float(mean_v):.4g}; median = {float(median_v):.4g}; SD = {float(sd):.4g}" if mean_v is not None and median_v is not None and sd is not None else f"n = {len(a)}"
        ylabel = "Frequency (count)"

    ax.grid(axis="y", color="#CBD5E1", linestyle="--", linewidth=0.6, alpha=0.8)
    if not group:
        ax.grid(axis="x", visible=False)
    ax.set_axisbelow(True)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.tick_params(length=3.5, width=0.8)
    if group and (len(groups) > 6 or any(len(_disp(g)) > 12 for g in groups)):
        fig.subplots_adjust(left=0.085, right=0.975, top=0.89, bottom=0.29)
        fig.text(0.085, 0.087, sub1, fontsize=8.2, color="#475569", ha="left", va="center")
        fig.text(0.085, 0.036, sub2, fontsize=8.8, color="#1F2937", ha="left", va="center")
    else:
        fig.subplots_adjust(left=0.115, right=0.965, top=0.875, bottom=0.255)
        fig.text(0.115, 0.112, sub1, fontsize=8.2, color="#475569", ha="left", va="center")
        fig.text(0.115, 0.052, sub2, fontsize=8.8, color="#1F2937", ha="left", va="center")
    os.makedirs(os.path.dirname(os.path.abspath(out)) or ".", exist_ok=True)
    meta = {"Date": None, "Creator": None}
    try:
        fig.savefig(out, format="svg", metadata=meta)
    except TypeError:
        fig.savefig(out, format="svg")
    if png_out:
        try:
            os.makedirs(os.path.dirname(os.path.abspath(png_out)) or ".", exist_ok=True)
            dpi = int(plot_cfg.get("dpi", 180))
            fig.savefig(png_out, format="png", dpi=dpi, metadata=meta)
        except Exception:
            png_out = ""
    plt.close(fig)
    png_bytes = os.path.getsize(png_out) if png_out and os.path.isfile(png_out) else 0
    return {"path": out, "png": png_out, "groups": groups, "n_points": n_points,
            "ylabel": ylabel, "subtitle": sub2, "caption": sub1,
            "stats_line": sub2, "method": "matplotlib+saved_code", "backend": "matplotlib",
            "matplotlib_version": matplotlib.__version__, "png_bytes": png_bytes}


def _fallback_svg(stats, rows, value, group, comp, out, seed):
    """Dependency-free minimal SVG fallback; pipeline may replace it with chart_engine."""
    subtitle = _stats_line(stats, comp.get("n_tested", len(rows)))
    ylabel = f"{value} (unit not stated)"
    w, h = 720, 460
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">',
             '<rect width="100%" height="100%" fill="#ffffff"/>',
             '<g font-family="DejaVu Sans, Arial, sans-serif" font-size="13" fill="#1F2937">',
             f'<text x="{w // 2}" y="32" text-anchor="middle" font-weight="bold">{html.escape(f"{_disp(value)} by {_disp(group)}" if group else f"Distribution of {_disp(value)}")}</text>',
             f'<text x="{w // 2}" y="{h - 18}" text-anchor="middle" font-size="11">{html.escape(subtitle)}</text>',
             f'<text x="18" y="{h // 2}" transform="rotate(-90 18 {h // 2})" text-anchor="middle">{html.escape(ylabel)}</text>']
    if group:
        buckets = {}
        for r in rows:
            try:
                buckets.setdefault(str(r.get(group, "")), []).append(float(r[value]))
            except (KeyError, TypeError, ValueError):
                continue
        def _group_order(g):
            try:
                return (0, float(g))
            except (TypeError, ValueError):
                return (1, str(g))
        groups = sorted(buckets, key=_group_order)
        min_group_n = int((comp.get("min_group_n") or 3))
        comp_groups = comp.get("groups") or {}
        if comp_groups:
            eligible = [g for g in groups if g in comp_groups and len(buckets[g]) >= min_group_n]
            if eligible:
                groups = eligible
        drawn_groups = list(groups)
        allv = [v for g in groups for v in buckets[g]]
        lo, hi = min(allv), max(allv)
        span = max(1e-9, hi - lo)
        for i, g in enumerate(groups, 1):
            x = 80 + (i - 0.5) * (560 / max(1, len(groups)))
            arr = sorted(buckets[g])
            def yy(v):
                return 355 - (v - lo) / span * 260
            q1 = arr[int(0.25 * (len(arr) - 1))]
            med = arr[int(0.5 * (len(arr) - 1))]
            mean = sum(arr) / len(arr)
            parts.append(f'<line x1="{x:.1f}" y1="{yy(med):.1f}" x2="{x:.1f}" y2="{yy(med):.1f}" stroke="#3B6FB6"/>')
            parts.append(f'<circle cx="{x:.1f}" cy="{yy(mean):.1f}" r="5" fill="#D9480F"/>')
            parts.append(f'<text x="{x:.1f}" y="375" text-anchor="middle">{html.escape(str(g))}</text>')
    else:
        arr = []
        for r in rows:
            try:
                arr.append(float(r[value]))
            except (KeyError, TypeError, ValueError):
                pass
        lo, hi = min(arr), max(arr)
        for v in arr[:200]:
            x = 80 + (v - lo) / max(1e-9, hi - lo) * 560
            parts.append(f'<circle cx="{x:.1f}" cy="220" r="3" fill="#3B6FB6"/>')
    parts.append('</g></svg>')
    os.makedirs(os.path.dirname(os.path.abspath(out)) or ".", exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write("\n".join(parts))
    return {"path": out, "png": "", "groups": (drawn_groups if group else []), "n_points": (len(allv) if group else len(arr)), "ylabel": ylabel,
            "subtitle": subtitle, "stats_line": subtitle, "method": "pure_svg_fallback",
            "backend": "stdlib_svg_fallback", "png_bytes": 0}


def draw(stats_path: str, clean_path: str, out: str, cfg: dict, seed: int, png_out: str = "") -> dict:
    stats = load_json(stats_path)
    value = stats.get("value") or "value"
    group = stats.get("group")
    comp = stats.get("comparison") or {}
    rows = _load_rows(clean_path)
    try:
        return _matplotlib_draw(stats, rows, value, group, comp, out, png_out, cfg, seed)
    except Exception as e:  # missing optional dependency or backend failure -> honest fallback
        info = _fallback_svg(stats, rows, value, group, comp, out, seed)
        info["tool_missing"] = f"{type(e).__name__}: {e}"
        return info


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stats", required=True)
    ap.add_argument("--clean", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--png-out", help="PNG 预览路径")
    ap.add_argument("--code-out", help="把本次执行的脚本复制到这里作为证据")
    ap.add_argument("--config", help="YAML 配置")
    ap.add_argument("--seed", type=int, default=20261214)
    a = ap.parse_args()
    cfg = {}
    if a.config and os.path.isfile(a.config):
        try:
            import yaml
            with open(a.config, encoding="utf-8") as f:
                cfg = yaml.safe_load(f) or {}
        except Exception:
            cfg = {}
    info = draw(a.stats, a.clean, a.out, cfg, a.seed, a.png_out or "")
    if a.code_out:
        shutil.copyfile(os.path.abspath(__file__), a.code_out)
    print(json.dumps(info, ensure_ascii=False))


if __name__ == "__main__":
    main()
