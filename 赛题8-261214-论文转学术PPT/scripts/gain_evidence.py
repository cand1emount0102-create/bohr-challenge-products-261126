# -*- coding: utf-8 -*-
"""Step 9 增益证据（gain_evidence）：把"这次比朴素做法省了多少人工核对"算成可核对数字。

原则：
  · 所有数字来自本次运行的真实产物（evidence_gate / verification / build_report / deck_spec），
    没有写死、没有估算分数；
  · 对照基线是**内部代理基线**（naive_paste：段落直贴、无引文回证、无证据映射），
    明确标注 baseline_type=internal_proxy，不冒充平台基准分或官方得分。

输出：work/gain_evidence.json（并入 result.json.gain_evidence）。
"""
from __future__ import annotations

import argparse
import json
import os
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))


def load_json(p, default=None):
    try:
        return json.load(open(p, encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def key_numbers(ana):
    out, seen = [], set()
    for n in (ana.get("high_priority_numbers") or []):
        v = str(n.get("value"))
        if ("." in v or str(n.get("unit", "")).strip() in ("%", "％")) and v not in seen:
            seen.add(v)
            out.append(v)
    return out


def build(work):
    gate = load_json(os.path.join(work, "evidence_gate.json"), {}) or {}
    spec = load_json(os.path.join(work, "deck_spec.json"), {}) or {}
    ana = load_json(os.path.join(work, "paper_analysis.json"), {}) or {}
    brep = load_json(os.path.join(work, "build_report.json"), {}) or {}
    ver = load_json(os.path.join(work, "verification.json"), {}) or {}
    rlog = load_json(os.path.join(work, "render_log.json"), {}) or {}
    tpl = load_json(os.path.join(work, "02_template.json"), {}) or {}
    slides = spec.get("slides") or []

    qg = gate.get("quote_gate") or {}
    ng = gate.get("numeric_gate") or {}
    cg = gate.get("coverage_gate") or {}

    def rate(a, b):
        return round(a / b, 4) if b else None

    quote_checked = int(qg.get("checked") or 0)
    quote_passed = int(qg.get("passed") or 0)
    num_checked = int(ng.get("checked_numbers") or 0)
    num_backed = int(ng.get("backed") or 0)

    slide_states = gate.get("slides") or []
    recheck_pages = []
    for x in slide_states:
        bad_q = any(q.get("result") != "verified" for q in (x.get("quotes") or []))
        bad_n = bool(x.get("numbers_unbacked"))
        no_ev = int(x.get("quotes_verified") or 0) == 0
        if bad_q or bad_n or no_ev:
            recheck_pages.append(x.get("slide"))

    # 模板版式对账（build_report 记录的实际使用版式 vs 模板可用版式）
    tpl_layouts = set(tpl.get("layout_names") or [])
    used_layouts = [x.get("layout") for x in (brep.get("slides") or []) if x.get("layout")]
    layout_match = sum(1 for x in used_layouts if (not tpl_layouts or x in tpl_layouts))
    layout_total = len(used_layouts)

    # 内部代理基线：朴素段落直贴（无引文、无证据映射）
    n_bullets = sum(len(s.get("bullets") or []) for s in slides)
    kn = key_numbers(ana)
    baseline_items = n_bullets + len(kn)
    current_items = sum(len(x.get("numbers_unbacked") or []) for x in slide_states) + \
        sum(1 for x in slide_states for q in (x.get("quotes") or []) if q.get("result") != "verified") + \
        sum(1 for x in slide_states if int(x.get("quotes_verified") or 0) == 0)

    out = {
        "generated_at": datetime.now().astimezone().replace(microsecond=0).isoformat(),
        "baseline_type": "internal_proxy",
        "baseline": "naive_paste（段落直贴：无引文回证、无数值回证、无证据映射）",
        "current": {
            "quote_verified_rate": rate(quote_passed, quote_checked),
            "quotes_checked": quote_checked,
            "quotes_verified": quote_passed,
            "numeric_backed_rate": rate(num_backed, num_checked),
            "numbers_checked": num_checked,
            "numbers_backed": num_backed,
            "slides_with_evidence": cg.get("slides_with_evidence"),
            "slides_total": len(slides),
            "template_layout_match": f"{layout_match}/{layout_total}" if layout_total else None,
            "manual_recheck_pages": len(recheck_pages),
            "manual_recheck_page_list": recheck_pages[:20],
            "render_status": rlog.get("status"),
            "self_check": f"{(ver.get('passed') or 0)}/{(ver.get('total') or 0)}",
        },
        "baseline_proxy": {
            "manual_items": baseline_items,
            "detail": f"每条要点 + 每个关键数值都需人工回论文核对：bullets={n_bullets} + key_numbers={len(kn)}",
        },
        "reduction": {
            "manual_items": current_items,
            "reduced_by": max(0, baseline_items - current_items),
            "rate": round(1 - current_items / baseline_items, 3) if baseline_items else None,
        },
        "note": ("内部对照代理基线（非平台基准分）；current 全部由本次运行产物机器统计："
                 "evidence_gate.json / verification.json / build_report.json / render_log.json"),
    }
    return out


def main():
    ap = argparse.ArgumentParser(description="Q8 Step9：增益证据（机器统计）")
    ap.add_argument("--work", default="work")
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    work = os.path.abspath(a.work)
    out = build(work)
    op = os.path.abspath(a.out or os.path.join(work, "gain_evidence.json"))
    json.dump(out, open(op, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    c = out["current"]
    print(f"[gain_evidence] quote_verified_rate={c['quote_verified_rate']} "
          f"numeric_backed_rate={c['numeric_backed_rate']} slides_with_evidence={c['slides_with_evidence']} "
          f"manual_recheck_pages={c['manual_recheck_pages']} reduction={out['reduction']['rate']} "
          f"(baseline_type=internal_proxy)")
    return 0


if __name__ == "__main__":
    main()
