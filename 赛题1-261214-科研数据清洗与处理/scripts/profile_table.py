#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""字段级盘点（只读）—— 先看清表长什么样，再决定怎么洗。

产出
----
    work/profile.json   字段级明细 + 全表汇总（供质量报告与规则推导复用）
    work/profile.csv    同内容的人读版（一行一个字段）

用法
----
    python scripts/profile_table.py --table /input/Table_3.csv \
        --dictionary /input/data_dictionary.json --metric-rules /input/metric_rules.yaml \
        --work /app/work
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cleanlib import (STATE_LABEL, classify_cell, read_table, robust_stats,  # noqa: E402
                      strip_text, write_csv, write_json)


def load_json_maybe(path: str | None) -> dict:
    if not path or not os.path.isfile(path):
        return {}
    try:
        return json.load(open(path, encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def load_yaml_maybe(path: str | None) -> dict:
    if not path or not os.path.isfile(path):
        return {}
    try:
        import yaml
    except ImportError:
        return {}
    try:
        return yaml.safe_load(open(path, encoding="utf-8")) or {}
    except Exception:
        return {}


def collect_bounds(dictionary: dict, metric_rules: dict) -> dict:
    """把两处来源的物理上下限合并：字典优先，指标规则补充。"""
    bounds: dict[str, list] = {}
    for k, v in (metric_rules.get("metrics") or {}).items():
        if isinstance(v, dict) and isinstance(v.get("bounds"), (list, tuple)) and len(v["bounds"]) == 2:
            bounds[str(k)] = [float(v["bounds"][0]), float(v["bounds"][1])]
    for k, v in (dictionary.get("physical_bounds") or {}).items():
        if isinstance(v, (list, tuple)) and len(v) == 2:
            bounds[str(k)] = [float(v[0]), float(v[1])]
    return bounds


def collect_units(dictionary: dict, metric_rules: dict) -> dict:
    units = {str(k): str(v) for k, v in (dictionary.get("units") or {}).items()}
    for k, v in (metric_rules.get("metrics") or {}).items():
        if isinstance(v, dict) and v.get("unit"):
            units.setdefault(str(k), str(v["unit"]))
    return units


def collect_tokens(metric_rules: dict) -> dict:
    t = metric_rules.get("fault_tokens") or {}
    return {k: [str(x) for x in v] for k, v in t.items() if isinstance(v, list) and k in
            ("sentinel", "blank", "nd", "lod")}


def profile(table_path: str, dictionary: dict, metric_rules: dict) -> dict:
    ds = read_table(table_path)
    header, rows = ds["header"], ds["rows"]
    header = [strip_text(h) for h in header]
    tokens = collect_tokens(metric_rules)
    bounds = collect_bounds(dictionary, metric_rules)
    units = collect_units(dictionary, metric_rules)

    fields = []
    for j, name in enumerate(header):
        states = Counter()
        numeric, dec_places, unit_variants = [], Counter(), Counter()
        pad = 0
        for r in rows:
            raw = r[j] if j < len(r) else ""
            if isinstance(raw, str) and raw != strip_text(raw) and strip_text(raw):
                pad += 1
            st, val, info = classify_cell(raw, tokens)
            states[st] += 1
            if val is not None:
                numeric.append(float(val))
                if info.get("decimals") is not None:
                    dec_places[info["decimals"]] += 1
                if info.get("unit"):
                    unit_variants[info["unit"]] += 1

        n = len(rows) or 1
        missing = states["blank"] + states["sentinel"] + states["nd"] + states["lod"]
        st = robust_stats(numeric)
        b = bounds.get(name)
        violation = [v for v in numeric if b and (v < b[0] or v > b[1])]
        row_j = {
            "field": name,
            "n_rows": len(rows),
            "n_number": states["number"] + states["true_zero"],
            "n_true_zero": states["true_zero"],
            "n_blank": states["blank"],
            "n_sentinel": states["sentinel"],
            "n_nd": states["nd"],
            "n_lod": states["lod"],
            "n_text": states["text"],
            "n_missing": missing,
            "missing_rate": round(missing / n, 6),
            "n_whitespace_padded": pad,
            "n_unit_suffix_cells": sum(unit_variants.values()),
            "unit_variants": dict(unit_variants),
            "unit_declared": units.get(name),
            "distinct": len({strip_text(r[j]) for r in rows if j < len(r)}),
            "decimal_places": {str(k): v for k, v in sorted(dec_places.items())},
            "numeric_median": st["median"],
            "mad": st["mad"],
            "robust_scale": st["scale"],
            "min": min(numeric) if numeric else None,
            "max": max(numeric) if numeric else None,
            "bounds": b,
            "n_out_of_bounds": len(violation),
            "state_counts": {STATE_LABEL.get(k, k): v for k, v in states.items() if v},
        }
        fields.append(row_j)

    keys = [tuple(strip_text(v) for v in r) for r in rows]
    dup_groups = {k: c for k, c in Counter(keys).items() if c > 1}
    summary = {
        "table": ds["meta"],
        "n_rows": len(rows),
        "n_cols": len(header),
        "fields": fields,
        "duplicate_groups": len(dup_groups),
        "duplicate_extra_rows": sum(c - 1 for c in dup_groups.values()),
        "total_out_of_bounds": sum(f["n_out_of_bounds"] for f in fields),
        "total_missing": sum(f["n_missing"] for f in fields),
        "total_whitespace_padded": sum(f["n_whitespace_padded"] for f in fields),
        "bounds_source": sorted(bounds),
        "has_dictionary": bool(dictionary),
        "has_metric_rules": bool(metric_rules),
    }
    return {"summary": summary, "fields": fields}


def main():
    ap = argparse.ArgumentParser(description="字段级盘点（只读，不改源文件）")
    ap.add_argument("--table", required=True)
    ap.add_argument("--dictionary", default=None)
    ap.add_argument("--metric-rules", default=None)
    ap.add_argument("--work", default="work")
    a = ap.parse_args()

    if not os.path.isfile(a.table):
        print(f"错误：找不到表文件 {a.table}", file=sys.stderr)
        sys.exit(2)
    dictionary = load_json_maybe(a.dictionary)
    metric_rules = load_yaml_maybe(a.metric_rules)
    prof = profile(a.table, dictionary, metric_rules)

    os.makedirs(a.work, exist_ok=True)
    write_json(os.path.join(a.work, "profile.json"), prof)
    cols = ["field", "n_rows", "n_number", "n_true_zero", "n_blank", "n_sentinel", "n_nd",
            "n_lod", "n_text", "missing_rate", "n_whitespace_padded", "unit_declared",
            "distinct", "min", "max", "bounds", "n_out_of_bounds"]
    write_csv(os.path.join(a.work, "profile.csv"), cols,
              [[f.get(c, "") for c in cols] for f in prof["fields"]])

    s = prof["summary"]
    print(f"表: {os.path.basename(a.table)}  {s['n_rows']} 行 × {s['n_cols']} 列")
    print(f"编码: {s['table'].get('encoding', {}).get('encoding')}  分隔符: {s['table'].get('delimiter')}")
    print(f"缺失: {s['total_missing']} 处  空白污染: {s['total_whitespace_padded']} 处  "
          f"越界: {s['total_out_of_bounds']} 处  重复多余行: {s['duplicate_extra_rows']}")
    print(f"字典: {'有' if s['has_dictionary'] else '缺'}  指标规则: {'有' if s['has_metric_rules'] else '缺'}")
    for f in prof["fields"]:
        if f["n_missing"] or f["n_out_of_bounds"] or f["n_whitespace_padded"]:
            print(f"  {f['field']:<22} 缺失 {f['n_missing']:>3}（{f['missing_rate']*100:>5.2f}%）"
                  f" 越界 {f['n_out_of_bounds']:>3}  空白 {f['n_whitespace_padded']:>2}")
    print(f"\n已写出 {os.path.join(a.work, 'profile.json')} 与 profile.csv")


if __name__ == "__main__":
    main()
