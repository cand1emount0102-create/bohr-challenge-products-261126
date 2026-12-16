#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Step 5：由 stats.json 生成 SVG 图 + 可独立执行的绘图代码快照。

只画统计步骤算过的东西：分组数、均值、误差定义、n、p 值全部来自 stats.json。
"""
from __future__ import annotations

import argparse
import json
import os
import shutil

os.environ.setdefault("SOURCE_DATE_EPOCH", "1797000000")


def load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def fmt_p(v):
    return "not available" if v is None else f"{float(v):.4g}"


def draw(stats_path: str, clean_path: str, out: str, cfg: dict, seed: int) -> dict:
    stats = load_json(stats_path)
    value = stats.get("value") or "value"
    group = stats.get("group")
    comp = stats.get("comparison") or {}
    import csv

    rows = []
    with open(clean_path, encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            rows.append(r)
    groups, vals = [], []
    if group and group in (rows[0] if rows else {}):
        buckets = {}
        for r in rows:
            g = r.get(group, "")
            try:
                v = float(r[value])
            except (KeyError, TypeError, ValueError):
                continue
            buckets.setdefault(str(g), []).append(v)
        groups = sorted(buckets)
        vals = [buckets[g] for g in groups]
    else:
        for r in rows:
            try:
                vals.append(float(r[value]))
            except (KeyError, TypeError, ValueError):
                pass

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams["svg.fonttype"] = "none"
    plt.rcParams["pdf.fonttype"] = 42
    plt.rcParams["font.family"] = str((cfg.get("plot") or {}).get("font_family", "DejaVu Sans"))

    fig, ax = plt.subplots(figsize=(float((cfg.get("plot") or {}).get("width", 7.2)),
                                    float((cfg.get("plot") or {}).get("height", 4.6))))
    if groups:
        try:
            ax.boxplot(vals, tick_labels=groups, showmeans=True, widths=0.55)
        except TypeError:  # 旧版 matplotlib
            ax.boxplot(vals, labels=groups, showmeans=True, widths=0.55)
        if (cfg.get("plot") or {}).get("show_points", True):
            rng = __import__("numpy").random.default_rng(seed)
            for i, arr in enumerate(vals, 1):
                x = rng.normal(i, 0.045, len(arr))
                ax.scatter(x, arr, s=9, alpha=0.45, color="#4c78a8", zorder=3)
        ylabel = f"{value} (unit unknown)"
        subtitle = (f"{comp.get('method', 'descriptive')}; p={fmt_p(comp.get('p_value'))}; "
                    f"n={comp.get('n_total', sum(len(a) for a in vals))}")
    else:
        ax.hist(vals, bins=min(30, max(5, len(vals) // 8)), color="#4c78a8", edgecolor="white")
        ylabel = "count"
        subtitle = f"{value} (unit unknown); n={len(vals)}"
    ax.set_title(f"{value} by {group}" if groups else f"Distribution of {value}")
    if groups:
        ax.set_xlabel(str(group))
    ax.set_ylabel(ylabel)
    ax.text(0.01, -0.16, subtitle, transform=ax.transAxes, fontsize=9, color="#444")
    fig.subplots_adjust(left=0.12, right=0.96, top=0.88, bottom=0.24)
    os.makedirs(os.path.dirname(os.path.abspath(out)) or ".", exist_ok=True)
    meta = {"Date": None, "Creator": None}
    try:
        fig.savefig(out, format="svg", metadata=meta)
    except TypeError:
        fig.savefig(out, format="svg")
    plt.close(fig)
    return {"path": out, "groups": groups, "n_points": sum(len(a) for a in vals),
            "ylabel": ylabel, "subtitle": subtitle, "method": "matplotlib+saved_code"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stats", required=True)
    ap.add_argument("--clean", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--code-out", help="把本次执行的脚本复制到这里作为证据")
    ap.add_argument("--config", help="YAML 配置")
    ap.add_argument("--seed", type=int, default=20261214)
    a = ap.parse_args()
    cfg = {}
    if a.config and os.path.isfile(a.config):
        import yaml
        with open(a.config, encoding="utf-8") as f:
            cfg = yaml.safe_load(f) or {}
    info = draw(a.stats, a.clean, a.out, cfg, a.seed)
    if a.code_out:
        shutil.copyfile(os.path.abspath(__file__), a.code_out)
    print(json.dumps(info, ensure_ascii=False))


if __name__ == "__main__":
    main()
