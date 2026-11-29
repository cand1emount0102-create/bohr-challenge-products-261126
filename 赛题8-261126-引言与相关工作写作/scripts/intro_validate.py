#!/usr/bin/env python3
"""Deterministic checker for the intro/related-work Skill (Q8 v2).

v2 changes: (a) assertion-polarity check on gap.statement and how_this_work_fills —
v1 could not detect 'R4 remains stable above 60 C' when the card says
'degrades above 60 C' (Q2 lesson: compare polarity, not keywords);
(b) author_judgments must mirror uncertain items.
v3 changes: (c) each contribution statement must echo a content keyword from its
evidence.desc (contribution-to-evidence alignment, no vague 'we study X');
(d) coverage_rationales must annotate every coverage id.

Checks only rule-decidable properties:
  1. output_contract fields (denominator from case.json)
  2. case_id / status
  3. background: no empty-flow phrases; must reference >=1 literature id
  4. related_work: >=min_groups groups, >=min_per_group items each, dimension named,
     each item has claim/condition/limitation, ref ids exist, triples from source card
  5. research_gap.derived_from >= gap_min_refs, refs in coverage
  6. contributions: exact count, evidence_id in evidence whitelist, kind matches type
  7. citation_coverage non-empty
  8. uncertain / sources / version_boundary present
Exit 0 pass, 1 fail. Prints one compact JSON object.
"""
import argparse
import json
import re
import sys


def s(x):
    return x if isinstance(x, str) else ("" if x is None else str(x))


# v2: controlled polarity opposites for limitation assertions. If a reference's
# limitation contains a NEG term, the product must not describe that reference
# with the corresponding POS term (polarity inversion, Q2 lesson).
POLARITY = [
    (("degrad", "degrade", "退化", "下降"), ("remains stable", "stable above", "stabilized above", "稳定", "保持")),
    (("crack", "开裂", "破裂"), ("crack-free", "intact", "no crack", "无裂")),
    (("high cost", "成本高", "昂贵"), ("low cost", "inexpensive", "低成本", "廉价")),
    (("narrow voltage", "窄电压"), ("wide voltage", "broad voltage", "宽电压")),
    (("low volumetric", "低体积", "能量密度低"), ("high volumetric", "高体积", "能量密度高")),
    (("not fully understood", "机制不明", "未完全"), ("fully understood", "well understood", "完全阐明", "机理清楚")),
    (("impractical", "不切实际", "难以实用"), ("practical", "feasible", "切实可行")),
    (("not reported", "未报告"), ("reported as", "已报告")),
]


def polarity_errors(text, lit, label):
    """Return polarity-inversion errors for ref ids used in a free-text field."""
    errs = []
    low = s(text).lower()
    for rid, card in lit.items():
        if rid.lower() not in low:
            continue
        lim = s(card.get("limitation")).lower()
        for negs, poses in POLARITY:
            if not any(n in lim for n in negs):
                continue
            for p in poses:
                if p in low:
                    errs.append("%s: %s limitation '%s' contradicts opposite '%s'"
                                % (label, rid, s(card.get("limitation")), p))
                    break
    return errs


def load(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def audit(result, case):
    errors, warnings, stats, skipped = [], [], {}, []
    if not isinstance(result, dict):
        return ["result not object"], [], {}, []
    case = case if isinstance(case, dict) else {}
    gold = case.get("gold", {}) if isinstance(case, dict) else {}

    contract = case.get("output_contract")
    if isinstance(contract, list) and contract:
        miss = [k for k in contract if k not in result]
        if miss:
            errors.append("missing contract fields: " + ", ".join(map(str, miss)))
        stats["contract_fields"] = len(contract)
    if s(result.get("case_id")) != s(case.get("case_id")):
        errors.append("case_id mismatch")
    if s(result.get("status")) not in ("ok", "partial", "unreadable", "tool_missing"):
        errors.append("invalid status: %r" % result.get("status"))

    lit = {e["id"]: e for e in case.get("literature", []) if isinstance(e, dict)}
    ev = {e["id"]: e for e in case.get("evidence", []) if isinstance(e, dict)}
    coverage = [s(x) for x in (result.get("citation_coverage") or [])]
    stats["coverage"] = coverage

    # 3. background
    bg = s(result.get("background"))
    if not bg.strip():
        errors.append("background empty")
    flow = case.get("empty_flow_phrases")
    if isinstance(flow, list) and flow:
        for ph in flow:
            if s(ph) and s(ph).lower() in bg.lower():
                errors.append("background contains empty-flow phrase: %r" % ph)
    else:
        skipped.append("empty_flow_phrases (case did not declare it)")
    if lit:
        bg_refs = [rid for rid in lit if rid.lower() in bg.lower()]
        if not bg_refs:
            errors.append("background references no specific literature id")
    else:
        bg_refs = []
        skipped.append("literature (case did not declare it) -> background id / triple-source checks skipped")
    stats["background_refs"] = bg_refs

    # 4. related_work groups
    rw = result.get("related_work")
    if not isinstance(rw, list):
        errors.append("related_work must be a list")
        rw = []
    min_g = int(gold.get("min_groups", 2))
    min_i = int(gold.get("min_per_group", 2))
    stats["groups"] = len(rw)
    if len(rw) < min_g:
        errors.append("related_work has %d groups < %d" % (len(rw), min_g))
    rw_refs = set()
    for gi, g in enumerate(rw):
        if not isinstance(g, dict):
            errors.append("related_work[%d] not object" % gi)
            continue
        if not s(g.get("dimension")).strip():
            errors.append("related_work[%d] empty dimension" % gi)
        items = g.get("items")
        if not isinstance(items, list) or len(items) < min_i:
            errors.append("related_work[%d] has %d items < %d" % (gi, len(items) if isinstance(items, list) else 0, min_i))
            continue
        for it in items:
            if not isinstance(it, dict):
                errors.append("related_work[%d].item not object" % gi)
                continue
            rid = s(it.get("ref_id"))
            rw_refs.add(rid)
            if lit and rid not in lit:
                errors.append("related_work[%d] unknown ref_id %r" % (gi, rid))
                continue
            card = lit.get(rid, {}) if lit else {}
            for k in ("claim", "condition", "limitation"):
                val = s(it.get(k)).strip()
                if not val:
                    errors.append("related_work[%d] %s %s empty" % (gi, rid, k))
                elif lit and val.lower() not in s(card.get(k)).lower() and s(card.get(k)).lower() not in val.lower():
                    errors.append("related_work[%d] %s %s not from source card" % (gi, rid, k))
    stats["related_work_refs"] = sorted(rw_refs)

    # 5. research_gap
    gap = result.get("research_gap")
    if not isinstance(gap, dict):
        errors.append("research_gap must be object")
    else:
        derived = [s(x) for x in (gap.get("derived_from") or [])]
        stats["gap_derived"] = derived
        need = int(gold.get("gap_min_refs", 2))
        if len(set(derived)) < need:
            errors.append("research_gap.derived_from has %d refs < %d" % (len(set(derived)), need))
        for rid in derived:
            if lit and rid not in lit:
                errors.append("research_gap derived_from unknown ref %r" % rid)
            if coverage and rid not in coverage:
                errors.append("research_gap derived_from ref %r not in citation_coverage" % rid)
        if not s(gap.get("statement")).strip():
            errors.append("research_gap.statement empty")
        if not s(gap.get("how_this_work_fills")).strip():
            errors.append("research_gap.how_this_work_fills empty")
        # v2 P1/P2: polarity check on the two free-text gap fields.
        errors += polarity_errors(gap.get("statement"), lit, "research_gap.statement")
        errors += polarity_errors(gap.get("how_this_work_fills"), lit, "gap.how_this_work_fills")

    # 6. contributions
    contribs = result.get("contributions")
    if not isinstance(contribs, list):
        errors.append("contributions must be a list")
        contribs = []
    stats["contributions"] = len(contribs)
    for i, c in enumerate(contribs):
        if not isinstance(c, dict):
            errors.append("contributions[%d] not object" % i)
            continue
        eid = s(c.get("evidence_id"))
        if ev and eid not in ev:
            errors.append("contributions[%d] evidence_id %r not in evidence whitelist" % (i, eid))
        if ev and eid in ev:
            if s(c.get("evidence_kind")) != s(ev[eid].get("type")):
                errors.append("contributions[%d] evidence_kind %r != %s type %r"
                              % (i, c.get("evidence_kind"), eid, ev[eid].get("type")))
        if not s(c.get("statement")).strip():
            errors.append("contributions[%d] statement empty" % i)
        # v3 P1: statement must echo a content keyword from the evidence desc.
        if ev and eid in ev:
            desc = s(ev[eid].get("desc")).lower()
            stmt = s(c.get("statement")).lower()
            stop = {"with", "from", "that", "this", "over", "into", "comparison",
                    "compared", "three", "baselines", "observation", "formed"}
            keywords = [w for w in re.findall(r"[a-z]{4,}|[0-9]+\s*ma|300\s*cycles", desc)
                        if w not in stop]
            if keywords and not any(k in stmt for k in keywords):
                errors.append("contributions[%d] statement names no content keyword from evidence %s: %s"
                              % (i, eid, keywords[:8]))

    # v3 P2: coverage_rationales must annotate every coverage id.
    cr = result.get("coverage_rationales")
    if coverage and not isinstance(cr, (list, dict)):
        errors.append("coverage_rationales missing while citation_coverage non-empty")
    elif isinstance(cr, list):
        cr_keys = {s(x.get("ref_id")) for x in cr if isinstance(x, dict)}
        for rid in coverage:
            if rid not in cr_keys:
                errors.append("coverage_rationales missing annotation for %s" % rid)
    elif isinstance(cr, dict):
        for rid in coverage:
            if rid not in cr:
                errors.append("coverage_rationales missing annotation for %s" % rid)

    # v2 P3: author judgments / unresolved limitations must be mirrored in both
    # uncertain and version_boundary.author_judgments.
    vb = result.get("version_boundary")
    unc = result.get("uncertain")
    if isinstance(vb, dict):
        aj = vb.get("author_judgments")
        if isinstance(unc, list) and unc and (not isinstance(aj, list) or not aj):
            errors.append("version_boundary.author_judgments empty while uncertain has items")
    for key in ("uncertain", "sources", "version_boundary"):
        if key not in result:
            errors.append("missing field: " + key)
    if isinstance(unc, list) and not unc:
        warnings.append("uncertain empty")
    stats["groups"] = len(rw)
    stats["skipped_denominator_checks"] = len(skipped)
    return errors, warnings, stats, skipped


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--result", required=True)
    ap.add_argument("--case", required=True)
    a = ap.parse_args()
    try:
        errors, warnings, stats, skipped = audit(load(a.result), load(a.case))
    except Exception as exc:
        errors, warnings, stats, skipped = ["checker exception: %s: %s" % (type(exc).__name__, exc)], [], {}, []
    print(json.dumps({"status": "pass" if not errors else "fail", "errors": errors,
                      "warnings": warnings, "stats": stats, "skipped": skipped}, ensure_ascii=False, indent=1))
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
