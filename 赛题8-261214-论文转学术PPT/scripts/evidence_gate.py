# -*- coding: utf-8 -*-
"""Step 5 证据闸门：逐字引文回证 + 数值回证 + 覆盖率，四态显式，不假装通过。

三件独立的事（各出状态，缺一不可）：
  1. quote_gate   —— 每页 quotes[] 的 quote 必须逐字出现在论文文本里
                     （归一化只做：空白折叠、PDF 断行连字符还原、标点旁空白收紧；
                       改写 / 取整 / 换算 / 换单位 一律判 not_found）。
  2. numeric_gate —— 页面（标题+副标题+要点）上的小数、百分数、带单位数，
                     必须在本页 quotes 里逐字出现；否则记 unbacked。
  3. coverage_gate—— 有已验证引文的页数占比。

四态（每个 quote 与每个闸门都显式标注，未跑 ≠ 通过）：
  enforced / skipped_not_provided / not_found / unreadable

输出：work/evidence_gate.json（供 check_deck、finalize_result 与评审查阅）。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))

NUM_RE = re.compile(r"(?<![\w.])(\d+\.\d+%?|\d+%)(?![\w.])")
UNIT_NUM_RE = re.compile(
    r"(?<![\w.])(\d+(?:\.\d+)?)\s*(?=(?:eV|keV|nm|Å|μm|um|mm|cm−?1|cm|mL|L|mg|g|kg|K|°C|"
    r"h|min|ppm|wt%|at%|mW|kW|mV|V|mA|A|mmol|mol|µmol|μmol|M|Hz|kHz|rpm|bar|MPa|Pa)\b)")
QUALIFIERS = ("示意", "schematic", "not to scale", "非实验", "模型")


def load_json(p, default=None):
    try:
        return json.load(open(p, encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def normalize_quote(t):
    """匹配用归一化：只接受排版层差异，不接受任何词句/数字改动。"""
    t = re.sub(r"\s+", " ", str(t or "")).strip()
    t = re.sub(r"(?<=[A-Za-z])-\s+(?=[a-z])", "", t)   # PDF 断行连字符 quan- tify → quantify
    t = re.sub(r"([(\[])\s+", r"\1", t)
    t = re.sub(r"\s+([.,;:)\]%])", r"\1", t)
    return t


def load_pages(work):
    d = load_json(os.path.join(work, "paper_pages.json"), {}) or {}
    raw = d.get("pages") or []
    return [normalize_quote(p) for p in raw], raw


def verify_quote(q, pages_norm):
    """返回 (page:int|None, status)；page=0 表示跨页拼接命中（无单一页码）。"""
    qn = normalize_quote(q)
    if not qn:
        return None, "not_found"
    for i, p in enumerate(pages_norm or [], 1):
        if qn in p:
            return i, "verified"
    if pages_norm and qn in " ".join(pages_norm):
        return 0, "verified"
    return None, "not_found"


def page_visible_text(s):
    parts = [str(s.get("title") or ""), str(s.get("subtitle") or "")]
    parts += [str(b) for b in (s.get("bullets") or [])]
    return " ".join(p for p in parts if p)


def slide_numbers(text):
    """页面需回证的数字：小数 / 百分数 / 带单位数（返回展示用 token 列表）。"""
    out, seen = [], set()
    for m in NUM_RE.finditer(text or ""):
        tok = m.group(1)
        if tok not in seen:
            seen.add(tok)
            out.append(tok)
    for m in UNIT_NUM_RE.finditer(text or ""):
        tok = m.group(0).strip()
        val = m.group(1)
        if val in seen:
            continue
        # 小数/百分数已由 NUM_RE 覆盖，这里只补整数带单位
        if "." in val or tok.endswith("%"):
            continue
        seen.add(val)
        out.append(val)
    return out


def num_in_text(tok, text):
    val = str(tok).rstrip("%")
    if not val:
        return False
    return bool(re.search(r"(?<![\d.])" + re.escape(val) + r"(?![\d.])", text or ""))


def check(spec, pages_norm, cfg=None):
    cfg = cfg or {}
    slides = spec.get("slides") or []
    paper_ok = bool(pages_norm)
    quotes_provided = any("quotes" in s and s.get("quotes") is not None for s in slides)

    quote_items, per_slide = [], []
    n_checked = n_passed = 0
    for i, s in enumerate(slides, 1):
        no = s.get("slide", i)
        qlist = s.get("quotes") or []
        q_texts, q_res = [], []
        for qi, q in enumerate(qlist):
            if isinstance(q, dict):
                text = q.get("quote", "")
                meta = {"type": q.get("type", ""), "locator": q.get("locator", ""),
                        "page_hint": q.get("page")}
            else:
                text, meta = str(q), {}
            if not paper_ok:
                pg, st = None, "unreadable"
            else:
                pg, st = verify_quote(text, pages_norm)
            n_checked += 1
            ok = st == "verified"
            if ok:
                n_passed += 1
                q_texts.append(normalize_quote(text))
            item = {"slide": no, **meta, "quote": text, "page_found": pg, "result": st}
            if ok and meta.get("page_hint") and pg not in (0, meta.get("page_hint")):
                item["page_mismatch"] = True
            q_res.append(item)
            quote_items.append(item)
        nums = slide_numbers(page_visible_text(s))
        joined = " ".join(q_texts)
        unbacked = [t for t in nums if not num_in_text(t, joined)]
        per_slide.append({
            "slide": no,
            "role": s.get("role", ""),
            "quotes_total": len(qlist),
            "quotes_verified": sum(1 for x in q_res if x["result"] == "verified"),
            "numbers_total": len(nums),
            "numbers_unbacked": unbacked,
            "numeric_backed": (len(unbacked) == 0) if (quotes_provided or qlist) else None,
            "quotes": q_res,
        })

    if not paper_ok:
        q_status = n_status = c_status = "unreadable"
    elif not quotes_provided:
        q_status = n_status = c_status = "skipped_not_provided"
    else:
        q_status = n_status = c_status = "enforced"

    fails = [q for q in quote_items if q["result"] != "verified"]
    unbacked_map = {str(x["slide"]): x["numbers_unbacked"] for x in per_slide if x["numbers_unbacked"]}
    total_nums = sum(x["numbers_total"] for x in per_slide)
    unbacked_n = sum(len(x["numbers_unbacked"]) for x in per_slide)
    with_ev = sum(1 for x in per_slide if x["quotes_verified"] > 0)
    n_slides = len(per_slide)
    cov_ratio = (with_ev / n_slides) if n_slides else 0.0
    cov_min = float(cfg.get("evidence_coverage_min", 0.8))

    gate = {
        "generated_at": datetime.now().astimezone().replace(microsecond=0).isoformat(),
        "paper_chars": sum(len(p) for p in (pages_norm or [])),
        "quote_gate": {
            "status": q_status,
            "checked": n_checked,
            "passed": n_passed,
            "fails": len(fails),
            "fail_items": [{k: q.get(k) for k in ("slide", "quote", "locator", "result")} for q in fails[:20]],
            "page_mismatches": sum(1 for q in quote_items if q.get("page_mismatch")),
            "note": "quote 必须逐字出现在论文文本（只归一化空白/断行连字符/标点旁空白）；改写或取整判 not_found",
        },
        "numeric_gate": {
            "status": n_status,
            "checked_numbers": total_nums,
            "backed": total_nums - unbacked_n,
            "unbacked": unbacked_map,
            "note": "页面上的小数/百分数/带单位数必须在本页 quotes 中逐字出现",
        },
        "coverage_gate": {
            "status": c_status,
            "slides_with_evidence": f"{with_ev}/{n_slides}",
            "ratio": round(cov_ratio, 3),
            "threshold": cov_min,
            "pass": (cov_ratio >= cov_min) if c_status == "enforced" else None,
            "slides_without_evidence": [x["slide"] for x in per_slide if x["quotes_verified"] == 0],
        },
        "slides": per_slide,
        "summary": (f"quotes {n_passed}/{n_checked} verified; numbers backed {total_nums - unbacked_n}/{total_nums}; "
                    f"slides_with_evidence {with_ev}/{n_slides}"),
        "warnings": [],
    }
    if not quotes_provided:
        gate["warnings"].append("deck_spec 未提供 quotes[]：闸门未运行（skipped_not_provided，未运行不等于通过）")
    if unbacked_map:
        gate["warnings"].append(f"有页面数值未回证: {unbacked_map}")
    if fails:
        gate["warnings"].append(f"{len(fails)} 条引文未逐字命中（见 quote_gate.fail_items）")
    return gate


def main():
    ap = argparse.ArgumentParser(description="Q8 Step5：证据闸门（引文/数值/覆盖）")
    ap.add_argument("--work", default="work")
    ap.add_argument("--spec", default=None)
    ap.add_argument("--config", default=None)
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    work = os.path.abspath(a.work)
    cfg = load_json(a.config or os.path.join(HERE, "..", "assets", "deck_config.json"), {}) or {}
    spec = load_json(os.path.abspath(a.spec) if a.spec else os.path.join(work, "deck_spec.json"), {}) or {}
    pages_norm, _ = load_pages(work)
    gate = check(spec, pages_norm, cfg)
    op = os.path.abspath(a.out or os.path.join(work, "evidence_gate.json"))
    json.dump(gate, open(op, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    qg, ng, cg = gate["quote_gate"], gate["numeric_gate"], gate["coverage_gate"]
    print(f"[evidence_gate] quote_gate={qg['status']} {qg['passed']}/{qg['checked']} verified, fails={qg['fails']}; "
          f"numeric_gate={ng['status']} unbacked_slides={len(ng['unbacked'])}; "
          f"coverage={cg['slides_with_evidence']}")
    for w in gate["warnings"]:
        print("   note:", w)
    return 0


if __name__ == "__main__":
    main()
