#!/usr/bin/env python3
"""Deterministic checker for the method/experiment Skill (Q9 v2).

v2 changes: (a) repro fields that the material does not supply (code_version,
environment, command, data_access) must be "not reported" — a concrete value is
treated as fabrication (Q1 lesson + Q2 blind spot); (b) material_gaps and
open_questions must be consistent; (c) corrections must use an arrow showing
draft -> correct. v1 only checked non-empty and let an invented command pass.
v3 changes: (d) experiment_setup must separate train/validation/test with each
phase marked; (e) at least one method step must carry a non-empty judgment
(decision point), so the method is executable rather than a flat list.

Checks only rule-decidable properties:
  1. output_contract fields (denominator from case.json)
  2. case_id / status
  3. parameter_table covers ALL required_param_keys; each value verbatim from
     the named source (config/log) or explicitly manual_confirm
  4. dataset_table.version equals dataset_card.version (draft error corrected)
  5. version_boundary.corrections records the draft value errors
  6. repro_checklist has all fields; missing material -> open_questions
  7. baseline_comparison fields match case baseline
  8. open_questions / uncertain / sources / version_boundary present
Exit 0 pass, 1 fail. Prints one compact JSON object.
"""
import argparse
import json
import sys


def s(x):
    return x if isinstance(x, str) else ("" if x is None else str(x))


def load(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def audit(result, case):
    errors, warnings, stats, skipped = [], [], {}, []
    if not isinstance(result, dict):
        return ["result not object"], [], {}, []
    case = case if isinstance(case, dict) else {}
    gold = case.get("gold", {}) if isinstance(case, dict) else {}
    cfg = case.get("source_config", {})
    log = case.get("source_log", {})
    sources = {"config": cfg, "log": log}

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

    # v3 P1: experiment_setup must separate train/validation/test.
    setup = s(result.get("experiment_setup")).lower()
    phase_marks = {
        "train": ("training", "train", "训练"),
        "val": ("validation", "val ", "valid", "验证"),
        "test": ("testing", "test ", "测试"),
    }
    for phase, marks in phase_marks.items():
        if not any(m in setup for m in marks):
            errors.append("experiment_setup does not mark the %s phase" % phase)

    # v3 P2: at least one method step must have a non-empty judgment.
    steps = result.get("method_steps")
    if not isinstance(steps, list) or not steps:
        errors.append("method_steps must be a non-empty list")
    elif not any(s(st.get("judgment")).strip().lower() not in ("", "none", "无")
                 for st in steps if isinstance(st, dict)):
        errors.append("method_steps has no decision point (all judgment='none')")

    # 3. parameter table
    pt = result.get("parameter_table")
    if not isinstance(pt, list) or not pt:
        errors.append("parameter_table empty")
        pt = []
    pmap = {}
    for i, row in enumerate(pt):
        if not isinstance(row, dict):
            errors.append("parameter_table[%d] not object" % i)
            continue
        key = s(row.get("key"))
        pmap[key] = row
        src = s(row.get("source"))
        val = s(row.get("value"))
        if not key:
            errors.append("parameter_table[%d] empty key" % i)
        if not val:
            errors.append("parameter_table[%d] empty value for %s" % (i, key))
        if src in sources and sources[src]:
            if key not in sources[src]:
                errors.append("parameter_table[%d] key %r not in source %s" % (i, key, src))
            elif val != s(sources[src][key]):
                errors.append("parameter_table[%d] %s value %r != source %s value %r"
                              % (i, key, val, src, s(sources[src][key])))
        elif (cfg or log) and src not in ("manual_confirm", "code", "not reported"):
            errors.append("parameter_table[%d] invalid source %r for %s" % (i, src, key))
    if not (cfg or log):
        skipped.append("source_config/source_log (case did not declare them) -> value binding skipped")
    required = case.get("required_param_keys")
    if isinstance(required, list) and required:
        miss_keys = [k for k in required if k not in pmap]
        if miss_keys:
            errors.append("parameter_table missing required keys: %s" % miss_keys)
    else:
        skipped.append("required_param_keys (case did not declare it)")
    stats["param_keys"] = sorted(pmap.keys())

    # 4. dataset version
    dt = result.get("dataset_table")
    dc = case.get("dataset_card", {})
    if not isinstance(dt, dict):
        errors.append("dataset_table must be object")
    elif dc:
        if s(dt.get("version")) != s(dc.get("version")):
            errors.append("dataset_table.version %r != dataset_card.version %r (draft error not corrected)"
                          % (dt.get("version"), dc.get("version")))
        for k in ("name", "size", "split", "split_method", "preprocess"):
            if k in dc and s(dt.get(k)) != s(dc[k]):
                errors.append("dataset_table.%s %r != card %r" % (k, dt.get(k), dc[k]))
    else:
        skipped.append("dataset_card (case did not declare it) -> dataset alignment skipped")

    # 5. corrections for draft value errors
    vb = result.get("version_boundary")
    if not isinstance(vb, dict):
        errors.append("version_boundary must be object")
        vb = {}
    corrections = vb.get("corrections")
    corr_text = json.dumps(corrections, ensure_ascii=False) if isinstance(corrections, list) else ""
    for de in gold.get("draft_value_errors", []):
        key = s(de.get("key"))
        correct = s(de.get("correct"))
        if correct and correct not in corr_text:
            errors.append("version_boundary.corrections missing fix for %s -> %s" % (key, correct))

    # 6. repro checklist
    rc = result.get("repro_checklist")
    if not isinstance(rc, dict):
        errors.append("repro_checklist must be object")
        rc = {}
    missing_repro = []
    # v4: the set of material-supplied repro fields comes from the case (never hardcoded).
    # Fields the material does not supply must be "not reported" + an open question.
    material_supplied = set(gold.get("material_supplied_repro", ["seed"]))
    repro_fields = gold.get("repro_fields", [])
    if not repro_fields:
        skipped.append("repro_fields (case did not declare it) -> repro fabrication check skipped")
    for f in repro_fields:
        if f not in rc or not s(rc.get(f)).strip():
            errors.append("repro_checklist missing field: %s" % f)
            missing_repro.append(f)
        elif s(rc.get(f)) == "not reported":
            missing_repro.append(f)
        elif f not in material_supplied:
            errors.append("repro_checklist.%s = %r is fabricated: material does not supply it; "
                          "use 'not reported' and raise an open question"
                          % (f, rc.get(f)))
            missing_repro.append(f)
    oq = result.get("open_questions")
    min_oq = int(gold.get("min_open_questions", 1))
    if not isinstance(oq, list) or len(oq) < min_oq:
        errors.append("open_questions has < %d items" % min_oq)
    else:
        oq_text = json.dumps(oq, ensure_ascii=False)
        for f in missing_repro:
            if f not in oq_text:
                errors.append("open_questions missing追问 for repro gap: %s" % f)

    # 7. baseline comparison
    bc = result.get("baseline_comparison")
    base = case.get("baseline", {})
    ev = {e["id"] for e in case.get("evidence", []) if isinstance(e, dict)}
    if not isinstance(bc, dict):
        errors.append("baseline_comparison must be object")
    elif base:
        for k, bk in (("baseline_name", "name"), ("baseline_version", "version"),
                      ("metric", "metric"), ("baseline_value", "baseline_mae")):
            if s(bc.get(k)) != s(base.get(bk)):
                errors.append("baseline_comparison.%s %r != case %r" % (k, bc.get(k), base.get(bk)))
        if bc.get("same_budget") != base.get("same_budget"):
            errors.append("baseline_comparison.same_budget mismatch")
        if ev and s(bc.get("evidence_id")) not in ev:
            errors.append("baseline_comparison.evidence_id %r not in evidence whitelist" % bc.get("evidence_id"))
    else:
        skipped.append("baseline (case did not declare it) -> baseline comparison skipped")
    if not ev:
        skipped.append("evidence (case did not declare it) -> evidence whitelist check skipped")

    # v2 P2: material_gaps and open_questions must be consistent — a repro gap
    # cannot be silently dropped from material_gaps.
    mg = vb.get("material_gaps")
    if isinstance(mg, list) and isinstance(oq, list):
        oq_text = json.dumps(oq, ensure_ascii=False)
        for g in mg:
            if s(g) not in oq_text:
                errors.append("material_gaps item %r not raised in open_questions" % g)
        for f in missing_repro:
            if f not in [s(g) for g in mg]:
                errors.append("repro gap %s not listed in material_gaps" % f)

    # v2 P3: each correction must show draft -> correct with an arrow.
    if isinstance(corrections, list):
        for i, c in enumerate(corrections):
            ct = s(c) if isinstance(c, str) else json.dumps(c, ensure_ascii=False)
            if "->" not in ct and "→" not in ct:
                errors.append("corrections[%d] lacks draft->correct arrow: %r" % (i, c))

    for key in ("uncertain", "sources"):
        if key not in result:
            errors.append("missing field: " + key)
    stats["open_questions"] = len(oq) if isinstance(oq, list) else 0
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
