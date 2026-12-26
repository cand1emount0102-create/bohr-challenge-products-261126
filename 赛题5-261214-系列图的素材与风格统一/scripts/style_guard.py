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
    lib = load_json(os.path.join(a.out, "assets", "asset_library.json"), {}) or \
        load_json(os.path.join(a.work, "asset_library.json"), {}) or {}
    placements = load_json(os.path.join(a.out, "audit", "placement_report.json"), []) or []
    figs = _figs(a.out)

    checks = []

    def add(name, ok, evidence):
        checks.append({"check": name, "pass": bool(ok), "evidence": evidence})

    # 图稿数量以案例为准：单图不判失败，只提示跨图一致性无法验证
    add("产出系列图", len(figs) >= 1, f"SVG 图稿 {len(figs)} 张")
    warnings = []
    if len(figs) == 1:
        warnings.append("仅 1 张图：跨图风格一致性无法验证，请在 uncertainty 如实说明；图稿数量以案例为准，不因单图判失败")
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
        if b.get("n_elements") != f.get("n_elements"):
            problems.append("元素总数改变")
        if sum((b.get("shapes") or {}).values()) != sum((f.get("shapes") or {}).values()):
            problems.append("图元总数改变")
        if b.get("shapes") != f.get("shapes"):
            placed = [p for p in placements if os.path.basename(str(p.get("figure", ""))) == name
                      and p.get("placement_mode") == "asset_vector_placed"]
            if not placed:
                problems.append("形状族改变但无素材 1:1 落地记录")
        if b.get("orientation") != f.get("orientation"):
            problems.append("画布方向改变")
        preserve.append({"figure": name, "pass": not problems, "reason": "; ".join(problems) or "逐字/元素总数/方向一致"})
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

    # --- v7 证据守门：真实资产引用 + 映射定位证据 + 形状保护/落地一致性 ---
    assets = lib.get("assets") or {}
    known_ids = set(assets.keys())
    bad_refs = [e.get("asset_id") for e in entries
                if e.get("asset_id") and e.get("asset_id") not in known_ids
                and not str(e.get("asset_id")).startswith("palette.")]
    add("资产引用真实存在", not bad_refs and (bool(known_ids) or not entries),
        f"资产库 {len(known_ids)} 项；无效引用 {bad_refs}")

    exact_loc = [str(e.get("locator", "")) for e in entries
                 if "#shape:" in str(e.get("locator", "")) or "#text:" in str(e.get("locator", ""))]
    if placements:
        expected_pairs = {(os.path.basename(str(t)), str(e.get("object")))
                          for e in entries for t in (e.get("target_figures") or [])}
        all_pairs = {(os.path.basename(str(p.get("figure", ""))), str(p.get("object")))
                     for p in placements}
        got_pairs = {(os.path.basename(str(p.get("figure", ""))), str(p.get("object")))
                     for p in placements if p.get("placement_mode") not in (None, "unlocated")}
        missing_pairs = sorted(expected_pairs - all_pairs)
        unlocated = [p.get("object") for p in placements if p.get("placement_mode") == "unlocated"]
        add("对象落地逐条留痕", not missing_pairs and bool(all_pairs),
            f"应核对 {len(expected_pairs)} 对，留痕 {len(all_pairs)} 对，已定位 {len(got_pairs)} 对；缺失 {missing_pairs}")
        if unlocated:
            warnings.append(f"{len(unlocated)} 处对象在输入 SVG 中无明确图元锚点，已记为 unlocated 而不猜测位置")
        by_obj = {}
        for p in placements:
            if p.get("placement_mode") in ("unlocated", None):
                continue
            by_obj.setdefault(str(p.get("object")), set()).add(
                (p.get("shape_family"), p.get("token"), p.get("placement_mode")))
        inconsistent = {k: sorted(v, key=str) for k, v in by_obj.items() if len(v) > 1}
        add("跨图对象画法一致", not inconsistent, f"不一致对象 {inconsistent}")
    else:
        add("映射含精确图元定位", bool(exact_loc),
            f"{len(exact_loc)}/{len(entries)} 个对象有 #shape/#text 定位；其余按 #object 语义记录，不猜位置")
        shape_changed = [p.get("figure") for p, f in figs
                         if (before_by_name.get(os.path.basename(p)) or {}).get("shapes") != f.get("shapes")]
        add("对象形状零改动（保护语义）", not shape_changed,
            f"形状族改变的图稿 {shape_changed}；默认只统一令牌色/字体/线宽")

    failed = [c for c in checks if not c["pass"]]
    payload = {
        "style_config_version": cfg.get("config_version"),
        "checks": checks,
        "failed": [c["check"] for c in failed],
        "warnings": warnings,
        "all_pass": not failed,
        "next_action": "全部通过后交付；失败则回 Step 2/3/4 修复并重跑，不得直接标 success",
    }
    with open(report_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    print(f"守门结果：{'通过' if payload['all_pass'] else '未通过'}（{len(checks)-len(failed)}/{len(checks)}）")
    for c in failed:
        print("  失败:", c["check"], "→", c["evidence"][:220])
    for w in warnings:
        print("  提示:", w)
    print("  审计:", report_path)
    sys.exit(0 if payload["all_pass"] else 1)


if __name__ == "__main__":
    main()
