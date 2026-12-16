#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""抽取输入图稿的"改动前指纹"，供后续内容保留核对使用。

用法:
  python scripts/inventory_figures.py --case /input/case.json --json work/inventory_before.json
  python scripts/inventory_figures.py --input a.svg b.svg --json work/inventory_before.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from svg_utils import case_paths, fingerprint  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", help="案例 case.json")
    ap.add_argument("--input", nargs="*", default=[], help="直接给出 SVG 路径")
    ap.add_argument("--json", required=True, help="输出指纹 JSON")
    a = ap.parse_args()

    paths = []
    if a.case:
        case = json.load(open(a.case, encoding="utf-8"))
        for f in case_paths(case, a.case)["figures"]:
            paths.append(f["path"] or f["raw"])
    paths.extend(a.input)
    seen = set()
    out = {"source": a.case or "cli", "figures": []}
    for p in paths:
        if p in seen:
            continue
        seen.add(p)
        try:
            text = open(p, encoding="utf-8", errors="replace").read()
        except OSError as e:
            out["figures"].append({"path": p, "readable": False, "error": str(e),
                                   **fingerprint("")})
            continue
        rec = {"path": os.path.abspath(p), "readable": True, **fingerprint(text)}
        out["figures"].append(rec)
    os.makedirs(os.path.dirname(os.path.abspath(a.json)) or ".", exist_ok=True)
    with open(a.json, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    bad = [x["path"] for x in out["figures"] if not x.get("valid")]
    print(f"指纹已写入 {a.json}：{len(out['figures'])} 张图，解析失败 {len(bad)} 张")
    for p in bad:
        print("  解析失败:", p)


if __name__ == "__main__":
    main()
