#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""交付前五项自检：契约 / 行守恒 / 账本 / 图文件 / 状态一致。

不做"看起来像"的判断：每条检查都给证据路径；任一项不过 all_pass=false。
"""
from __future__ import annotations

import json
import os
import re
import sys


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--output", required=True)
    ap.add_argument("--work", required=True)
    a = ap.parse_args()
    out, work = a.output, a.work
    checks = []

    contract = load(os.path.join(out, "_contract_report.json")) or {}
    miss = contract.get("missing") or []
    defaulted = contract.get("defaulted_by_type") or []
    checks.append({"id": "contract", "pass": not miss and not defaulted,
                   "evidence": f"missing={miss}; defaulted_by_type={defaulted}"})

    summary = load(os.path.join(work, "05_clean_summary.json")) or {}
    raw, kept, dropped = (summary.get(k, 0) for k in ("raw_rows", "kept_rows", "dropped_rows"))
    checks.append({"id": "row_conservation", "pass": bool(summary) and raw == kept + dropped and summary.get("row_conservation") is True,
                   "evidence": f"raw={raw}, kept={kept}, dropped={dropped}"})

    ledger = load(os.path.join(out, "traceability.json")) or {}
    report_path = os.path.join(out, "analysis_report.md")
    report = ""
    if os.path.isfile(report_path):
        report = open(report_path, encoding="utf-8").read()
    tokens = {t for t in re.findall(r"(?<![\w.])[-+]?\d+\.?\d*(?:[eE][-+]?\d+)?\b", report) if len(t) >= 2}
    unmapped = sorted(t for t in tokens if t not in ledger)
    steps = load(os.path.join(out, "steps.json")) or []
    step_ids = {s.get("step_id") for s in steps if isinstance(s, dict)}
    bad_links = [k for k, v in ledger.items()
                 if not isinstance(v, dict) or v.get("step_id") not in step_ids or not v.get("locator")]
    checks.append({"id": "number_ledger", "pass": not unmapped and not bad_links,
                   "evidence": f"报告数值 {len(tokens)} 个；未登记 {unmapped[:10]}；坏链接 {bad_links[:10]}"})

    result = load(os.path.join(out, "result.json")) or {}
    figs = result.get("figures") or []
    missing_figs = [f for f in figs if isinstance(f, str) and not os.path.isfile(os.path.join(out, os.path.basename(f)))]
    checks.append({"id": "artifacts", "pass": bool(figs) and not missing_figs,
                   "evidence": f"figures={figs}; missing={missing_figs}"})

    bad_steps = [s.get("step_id") for s in steps if isinstance(s, dict) and s.get("status") not in ("ok",)]
    status = result.get("status")
    ok_status = (status == "success" and not bad_steps) or (status == "partial" and bool(bad_steps))
    checks.append({"id": "status_consistency", "pass": ok_status,
                   "evidence": f"result.status={status}; 非 ok 步骤={bad_steps}"})

    payload = {"all_pass": all(c["pass"] for c in checks), "checks": checks,
               "verified_outputs": sorted(os.listdir(out)) if os.path.isdir(out) else []}
    with open(os.path.join(out, "verification.json"), "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    print(json.dumps({"all_pass": payload["all_pass"],
                      "failed": [c["id"] for c in checks if not c["pass"]]}, ensure_ascii=False))
    sys.exit(0 if payload["all_pass"] else 1)


if __name__ == "__main__":
    main()
