#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""一致性守门：核对"内容没改"与"样式统一"。

这是主流程 Step 5，不是额外挂一层审查：任何失败都要求回 Step 2/3/4 修复。
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from svg_utils import fingerprint, load_json  # noqa: E402


def _figs(out_dir: str):
    files = sorted(glob.glob(os.path.join(out_dir, "**", "*.svg"), recursive=True))
    return [(f, fingerprint(open(f, encoding="utf-8", errors="replace").read())) for f in files]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default="/app/output")
    ap.add_argument("--case", help="可选：case.json，用于核对对象覆盖")
    ap.add_argument("--report", help="审计 JSON 输出，默认 <out>/audit/style_audit.json")
    a = ap.parse_args()

    report_path = a.report or os.path.join(a.out, "audit", "style_audit.json")
    os.makedirs(os.path.dirname(os.path.abspath(report_path)) or ".", exist_ok=True)
    before = load_json(os.path.join(a.work, "inventory_before.json"), {}) or {}
    before_by_name = {}
    for rec in before.get("figures", []):
        name = os.path.basename(str(rec.get("path", "")))
        if name:
            before_by_name[name] = rec
    cfg = load_json(os.path.join(a.work, "style_config.json"), {}) or {}
    mapping = load_json(os.path.join(a.work, "asset_mapping.json"), {}) or {}
    lib = load_json(os.path.join(a.work, "asset_library.json"), {}) or {}
    obj_report = load_json(os.path.join(a.out, "audit", "object_color_report.json"), {}) or {}
    figs = _figs(a.out)

    checks = []

    def add(name, ok, evidence):
        checks.append({"check": name, "pass": bool(ok), "evidence": evidence})

    add("产出系列图", len(figs) >= 2, f"SVG 图稿 {len(figs)} 张")
    add("图稿可编辑", all(f["n_text"] > 0 for _, f in figs),
        "；".join(f"{os.path.basename(p)} text={f['n_text']}" for p, f in figs))
    add("输入图稿指纹存在", bool(before_by_name), f"记录 {len(before_by_name)} 张输入指纹")

    preserve = []
    for p, f in figs:
        name = os.path.basename(p)
        b = before_by_name.get(name)
        if not b:
            preserve.append({"figure": name, "pass": False, "reason": "找不到改动前指纹"})
            continue
        problems = []
        if b.get("texts") != f.get("texts"):
            problems.append("文本改变")
        if b.get("shapes") != f.get("shapes"):
            problems.append("图元计数改变")
        if b.get("orientation") != f.get("orientation"):
            problems.append("画布方向改变")
        preserve.append({"figure": name, "pass": not problems, "reason": "; ".join(problems) or "逐字/逐图元一致"})
    add("科学内容逐图保留", all(x["pass"] for x in preserve), json.dumps(preserve, ensure_ascii=False))

    tokens = cfg.get("tokens") or {}
    palette = tokens.get("palette") or tokens.get("color") or {}
    struct = tokens.get("structure") or {}
    allowed = {str(v).lower() for v in list(palette.values()) + list(struct.values()) if isinstance(v, str)}
    used = set()
    for _, f in figs:
        used |= {c.lower() for c in f["colors"]}
    stray = sorted(used - allowed)
    add("所有颜色来自令牌", bool(allowed) and not stray, f"令牌 {sorted(allowed)}；游离色 {stray}")

    fonts = set()
    widths = set()
    for _, f in figs:
        fonts |= set(f["fonts"])
        widths |= set(f["stroke_widths"])
    add("字体族统一", len(fonts) <= 1, f"字体种类 {sorted(fonts)}")
    add("线宽档位受控", len(widths) <= 2, f"线宽 {sorted(widths)}")

    raw_entries = mapping.get("asset_mapping") or []
    if isinstance(raw_entries, dict):
        entries = [dict(v, object=str(k)) if isinstance(v, dict) else {"object": str(k)}
                   for k, v in raw_entries.items()]
    else:
        entries = [e for e in raw_entries if isinstance(e, dict)]
    if a.case and os.path.isfile(a.case):
        case = load_json(a.case, {}) or {}
        need = [str(x) for x in (case.get("objects") or [])]
    else:
        need = [str(x) for x in (mapping.get("objects") or [])]
    covered = {str(e.get("object")) for e in entries}
    missing = [x for x in need if x not in covered]
    add("素材映射覆盖对象", not missing and bool(entries), f"对象 {len(need)}，映射 {len(entries)}，缺失 {missing}")
    add("映射逐条已核对", all(e.get("status") == "reviewed" for e in entries),
        f"未核对 {[e.get('object') for e in entries if e.get('status') != 'reviewed']}")

    # --- v8 新增 2 项：对象锚定着色一致 + 真实资产引用（不因 unlocated 判失败） ---
    obj_colors = obj_report.get("object_colors") or {}
    inconsistent = {obj: sorted({c for cs in by_fig.values() for c in cs})
                    for obj, by_fig in obj_colors.items()
                    if len({c for cs in by_fig.values() for c in cs}) > 1}
    add("对象着色跨图一致", not inconsistent,
        f"锚定对象 {len(obj_colors)} 个；着色不一致 {inconsistent}")
    known_ids = set((lib.get("assets") or {}).keys())
    bad_refs = [e.get("asset_id") for e in entries
                if e.get("asset_id") and str(e.get("asset_id")) not in known_ids
                and not str(e.get("asset_id")).startswith("palette.")]
    has_refs = any(e.get("asset_id") for e in entries)
    add("映射资产引用真实", not bad_refs and (bool(known_ids) or not has_refs),
        f"真实资产库 {len(known_ids)} 项；无效引用 {bad_refs}")

    failed = [c for c in checks if not c["pass"]]
    payload = {
        "style_config_version": cfg.get("config_version"),
        "checks": checks,
        "failed": [c["check"] for c in failed],
        "all_pass": not failed,
        "next_action": "全部通过后交付；失败则回 Step 2/3/4 修复并重跑，不得直接标 success",
    }
    with open(report_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    print(f"守门结果：{'通过' if payload['all_pass'] else '未通过'}（{len(checks)-len(failed)}/{len(checks)}）")
    for c in failed:
        print("  失败:", c["check"], "→", c["evidence"][:220])
    print("  审计:", report_path)
    sys.exit(0 if payload["all_pass"] else 1)


if __name__ == "__main__":
    main()
