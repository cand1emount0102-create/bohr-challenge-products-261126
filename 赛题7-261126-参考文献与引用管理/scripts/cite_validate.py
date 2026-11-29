#!/usr/bin/env python3
"""Deterministic checker for the citation-sync Skill (Q7 v4).

Design rule (v4): the case.json is the ONLY source of denominators. Every check
that depends on a case-supplied denominator (library / edit_ops / expected_order /
gold_groups / forbidden_merges / expected_cited_lib_ids) is SKIPPED when the case
does not declare it, and the skip is reported in `skipped`. A missing denominator
is never treated as an empty set that makes a correct answer look wrong. Universal,
case-independent invariants are always checked: contract fields, case_id/status,
numbering contiguity, two-way body/list sync, required bookkeeping fields, placement
rationale specificity and evidence anchoring.

Exit 0 pass, 1 fail. Prints one compact JSON object.
"""
import argparse
import json
import re
import sys

VAGUE_RATIONALES = {
    "citation needed", "citation", "need source", "reference needed", "see reference",
    "需要引用", "需要来源", "加引用", "support", "supported",
}
STOPWORDS = {
    "this", "that", "with", "from", "were", "was", "are", "the", "and", "for",
    "under", "limits", "central", "reached", "proposed", "recently",
    "device", "their", "which", "have", "has", "been", "into", "about",
}


def s(x):
    return x if isinstance(x, str) else ("" if x is None else str(x))


def load(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def nums_in(text):
    """Every citation number inside brackets; parses [3,4] and [3, 4]."""
    out = []
    for grp in re.findall(r"\[([^\]]*)\]", s(text)):
        out += [int(n) for n in re.findall(r"\d+", grp)]
    return out


def audit(result, case):
    errors, warnings, stats, skipped = [], [], {}, []
    if not isinstance(result, dict):
        return ["result not object"], [], {}, []
    case = case if isinstance(case, dict) else {}

    # 1. contract fields (denominator) -- always
    contract = case.get("output_contract")
    if isinstance(contract, list) and contract:
        miss = [k for k in contract if k not in result]
        if miss:
            errors.append("missing contract fields: " + ", ".join(map(str, miss)))
        stats["contract_fields"] = len(contract)
    else:
        skipped.append("output_contract (case did not declare one)")

    # 2. case_id / status -- always
    if s(result.get("case_id")) != s(case.get("case_id")):
        errors.append("case_id mismatch: %r vs %r" % (result.get("case_id"), case.get("case_id")))
    if s(result.get("status")) not in ("ok", "partial", "unreadable", "tool_missing"):
        errors.append("invalid status: %r" % result.get("status"))

    fm = result.get("final_manuscript")
    if not isinstance(fm, list) or not fm:
        errors.append("final_manuscript empty")
        fm = []
    order = [s(x.get("sentence_id")) for x in fm if isinstance(x, dict)]
    stats["manuscript_order"] = order

    # 3. edits -- only with a case-declared denominator
    exp_order = case.get("expected_order")
    if isinstance(exp_order, list) and exp_order:
        if order != [s(x) for x in exp_order]:
            errors.append("sentence order %s != expected %s" % (order, exp_order))
    else:
        skipped.append("expected_order (case did not declare it)")
    edit_ops = case.get("edit_ops")
    if isinstance(edit_ops, list) and edit_ops:
        for op in edit_ops:
            if isinstance(op, dict) and op.get("op") == "delete" and op.get("target") in order:
                errors.append("deleted sentence still present: " + op["target"])
    else:
        skipped.append("edit_ops (case did not declare it)")

    # 4. numbering contiguous -- always
    all_nums = []
    for row in fm:
        if isinstance(row, dict):
            all_nums += nums_in(row.get("text"))
    stats["manuscript_numbers"] = all_nums
    if all_nums and sorted(set(all_nums)) != list(range(1, max(all_nums) + 1)):
        errors.append("manuscript numbering not contiguous 1..N: %s" % sorted(set(all_nums)))

    # 5. two-way body/list sync -- always
    rl = result.get("reference_list")
    if not isinstance(rl, list) or not rl:
        errors.append("reference_list empty")
        rl = []
    rl_nums = []
    for e in rl:
        if isinstance(e, dict):
            try:
                rl_nums.append(int(e.get("number")))
            except (TypeError, ValueError):
                errors.append("reference_list bad number: %r" % e.get("number"))
    stats["reference_numbers"] = rl_nums
    if sorted(rl_nums) != list(range(1, len(rl_nums) + 1)):
        errors.append("reference_list numbering not contiguous 1..N: %s" % sorted(rl_nums))
    if set(all_nums) != set(rl_nums):
        errors.append("manuscript/reference number sets differ: %s vs %s"
                      % (sorted(set(all_nums)), sorted(rl_nums)))

    all_ref_ids = set()
    for e in rl:
        if isinstance(e, dict):
            for x in (e.get("ids") or []):
                all_ref_ids.add(s(x))

    # 6. merge decisions -- only with case-declared gold / forbidden sets
    merges = result.get("merges")
    if not isinstance(merges, list):
        merges = []
    merged_sets = [frozenset(s(x) for x in m.get("ids", [])) for m in merges
                   if isinstance(m, dict) and s(m.get("decision")) == "merged"]
    gold_groups = case.get("gold_groups")
    if isinstance(gold_groups, list) and gold_groups:
        for grp in gold_groups:
            if frozenset(s(x) for x in grp) not in merged_sets:
                errors.append("gold merge group not merged: %s" % grp)
    else:
        skipped.append("gold_groups (case did not declare it)")
    rejects = result.get("merge_rejects")
    if not isinstance(rejects, list):
        rejects = []
    rejected_sets = [frozenset(s(x) for x in r.get("ids", [])) for r in rejects
                     if isinstance(r, dict) and s(r.get("decision")) in ("not_merged", "not merged", "reject")]
    for i, r in enumerate(rejects):
        if isinstance(r, dict) and s(r.get("decision")) not in ("not_merged", "not merged", "reject"):
            errors.append("merge_rejects[%d] decision must be not_merged, got %r"
                          % (i, r.get("decision")))
    forbidden = case.get("forbidden_merges")
    if isinstance(forbidden, list) and forbidden:
        for pair in forbidden:
            fp = frozenset(s(x) for x in pair)
            if fp in merged_sets:
                errors.append("forbidden merge was performed: %s" % pair)
            if fp not in rejected_sets:
                errors.append("forbidden merge pair not listed in merge_rejects: %s" % pair)
    else:
        skipped.append("forbidden_merges (case did not declare it)")
    exp_cited = case.get("expected_cited_lib_ids")
    if isinstance(exp_cited, list) and exp_cited:
        for lid in exp_cited:
            if lid not in all_ref_ids:
                errors.append("expected cited lib id missing from reference_list: " + lid)
    else:
        skipped.append("expected_cited_lib_ids (case did not declare it)")

    # 7. metadata verbatim -- only with a case-declared library
    library = case.get("library")
    lib_by_id = {e["id"]: e for e in library if isinstance(e, dict)} if isinstance(library, list) else {}
    if lib_by_id:
        for e in rl:
            if not isinstance(e, dict):
                continue
            ids = [s(x) for x in (e.get("ids") or [])]
            canonical = s(e.get("canonical_id")) or (ids[0] if ids else "")
            rec = lib_by_id.get(canonical)
            if not rec:
                errors.append("reference_list canonical id not in library: %r" % canonical)
                continue
            for k in ("title", "authors", "year", "doi", "type", "venue"):
                if k in rec and s(e.get(k)) != s(rec[k]) and s(e.get(k)) != "":
                    errors.append("metadata drift on %s.%s: got %r expected %r"
                                  % (canonical, k, e.get(k), rec[k]))
        for i, p in enumerate(result.get("citation_placements") or []):
            if isinstance(p, dict) and s(p.get("lib_id")) not in lib_by_id:
                errors.append("citation_placements[%d] unknown lib_id %r" % (i, s(p.get("lib_id"))))
    else:
        skipped.append("library (case did not declare it) -> metadata/lib_id checks skipped")

    # 8. placement quality -- always when placements exist
    cp = result.get("citation_placements")
    sent_text = {s(x.get("sentence_id")): s(x.get("text"))
                 for x in fm if isinstance(x, dict)}
    if not isinstance(cp, list) or not cp:
        errors.append("citation_placements empty")
    else:
        for i, p in enumerate(cp):
            if not isinstance(p, dict):
                errors.append("citation_placements[%d] not object" % i)
                continue
            lid = s(p.get("lib_id"))
            rationale = s(p.get("rationale")).strip()
            if not rationale:
                errors.append("citation_placements[%d] empty rationale" % i)
            elif rationale.lower() in VAGUE_RATIONALES:
                errors.append("citation_placements[%d] vague rationale %r: name the claim and the match"
                              % (i, rationale))
            sid = s(p.get("sentence_id"))
            claim = sent_text.get(sid, "")
            if rationale and claim and rationale.lower() not in VAGUE_RATIONALES:
                words = [w for w in re.findall(r"[A-Za-z]{4,}", claim.lower()) if w not in STOPWORDS]
                if words and not any(w in rationale.lower() for w in words):
                    errors.append("citation_placements[%d] rationale names no claim word from %s"
                                  % (i, sid))
            quote = s(p.get("evidence_quote")).strip()
            if not quote:
                errors.append("citation_placements[%d] empty evidence_quote" % i)
            elif lib_by_id:
                # Only locate the quote when the case supplied a library to anchor against.
                rec = lib_by_id.get(lid, {})
                hay = s(rec.get("title")) + " || " + " || ".join(sent_text.values())
                if quote.lower() not in hay.lower():
                    errors.append("citation_placements[%d] evidence_quote not located in source/manuscript: %r"
                                  % (i, quote[:40]))

    # 9. required bookkeeping -- always
    for key in ("uncertain", "sources", "version_boundary", "change_records", "edit_log"):
        if key not in result:
            errors.append("missing field: " + key)
    if isinstance(result.get("uncertain"), list) and not result["uncertain"]:
        if rejects:
            errors.append("uncertain empty while merge_rejects exist (ambiguous same-title pairs "
                          "must be mirrored for author confirmation)")
        else:
            warnings.append("uncertain is empty")

    for m in merges:
        if not isinstance(m, dict):
            continue
        gids = [s(x) for x in (m.get("ids") or [])]
        if not s(m.get("reason")).strip():
            errors.append("merged group %s has empty reason" % gids)
        canon = s(m.get("canonical_id"))
        if canon and canon not in gids:
            errors.append("merged group %s canonical_id %r not in group" % (gids, canon))
    for r in rejects:
        if isinstance(r, dict) and not s(r.get("reason")).strip():
            errors.append("merge_reject %s has empty reason" % [s(x) for x in (r.get("ids") or [])])

    cp_by_sent = {}
    for p in (result.get("citation_placements") or []):
        if isinstance(p, dict):
            cp_by_sent.setdefault(s(p.get("sentence_id")), set()).add(s(p.get("lib_id")))
    for row in fm:
        if not isinstance(row, dict):
            continue
        sid = s(row.get("sentence_id"))
        declared = {s(x) for x in (row.get("citation_ids") or [])}
        placed = cp_by_sent.get(sid, set())
        if declared != placed:
            errors.append("%s citation_ids %s != placements %s"
                          % (sid, sorted(declared), sorted(placed)))

    stats["merged_groups"] = len(merged_sets)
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
                      "warnings": warnings, "stats": stats, "skipped": skipped},
                     ensure_ascii=False, indent=1))
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
