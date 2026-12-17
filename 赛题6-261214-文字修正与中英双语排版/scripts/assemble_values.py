# -*- coding: utf-8 -*-
"""Assemble values.json from the measured run artifacts of one local Q6 run."""
import json
import sys

r = sys.argv[1] if len(sys.argv) > 1 else "runs/q6_v3"
load = lambda p: json.load(open(p, encoding="utf-8"))
brief = load(f"{r}/work/case_brief.json")
plan = load(f"{r}/work/layout_plan.json")
ver = load(f"{r}/work/verification.json")
fonts = load(f"{r}/work/font_probe.json")
chk = load(f"{r}/output/label_check.json")
try:
    prev = load(f"{r}/work/preview_status.json")
except Exception:
    prev = {"rendered": False, "error": "not_run"}

vals = {
    "figures": ["figure1.svg"],
    "label_check": chk["labels"],
    "language_version": brief["language_version"],
    "layout_plan": plan,
    "font_probe": fonts,
    "verification": ver,
    "preview_status": prev,
    "status": "success" if all(v is True for v in ver["checks"].values() if isinstance(v, bool)) else "partial",
    "sources": [
        {"locator": "figure1.svg#text", "claim": "final on-figure text layer measured by verify_figure.py"},
        {"locator": "label_check.json", "claim": "per-label actual read from the final figure text layer"},
        {"locator": "layout_plan.json", "claim": "per-node anchor / font-size / wrap / shrink decisions of this run"},
    ],
    "uncertainty": [
        "SVG text-layer verification only: no raster render, OCR or platform image-generation channel was exercised by these scripts.",
        "preview_status: " + json.dumps(prev, ensure_ascii=False),
    ],
    "changes": [{
        "type": "label_text",
        "count": len(chk["labels"]),
        "nodes_edited": plan["edited_text_nodes"],
        "font_size_reduced": plan["font_size_reduced"],
        "overflow_risk": plan["overflow_risk"],
        "unmatched_labels": plan["unmatched_labels"],
    }],
    "case_id": brief["case_id"],
}
json.dump(vals, open(f"{r}/work/values.json", "w", encoding="utf-8"), ensure_ascii=False, indent=2)
print("values written; status =", vals["status"])
