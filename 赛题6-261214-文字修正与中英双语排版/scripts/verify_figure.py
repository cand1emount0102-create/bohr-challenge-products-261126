#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Q6 independent verification: read the FINAL figure, compare text and shapes.

Outputs:
  --check-out   label_check.json (actual strings taken from the final figure)
  --report-out  verification.json (pass flags + measured evidence)

v3 fixes:
  * Wrong-text residue is checked AFTER masking every label's correct text and given
    Chinese translation out of the figure text. This keeps case-only scientific
    corrections (e.g. `mg/l` -> `mg/L`) from being reported as residue.
  * `match` is decided by the measured presence of the correct text (and required
    translation) on the final figure plus absence of the wrong residue -- not by
    whether a single contiguous candidate string happens to survive line wrapping.
No claims are made about checks that were not run.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import datetime, timezone

CJK = re.compile(r"[\u4e00-\u9fff]")
HEX = re.compile(r"#([0-9a-fA-F]{3}|[0-9a-fA-F]{6})\b")
RGB = re.compile(r"rgba?\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)", re.I)
NAMED = {"red": "#ff0000", "blue": "#0000ff", "green": "#008000", "black": "#000000",
         "white": "#ffffff", "gray": "#808080", "grey": "#808080"}


def strip(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _hex(c: str) -> str:
    c = c.lower()
    return "#" + "".join(ch * 2 for ch in c[1:]) if len(c) == 4 else c


def svg_info(path: str) -> dict:
    out = {"ok": False, "texts": [], "shapes": Counter(), "colors": set(), "error": None}
    try:
        root = ET.fromstring(open(path, encoding="utf-8").read())
    except (OSError, ET.ParseError) as e:
        out["error"] = f"{type(e).__name__}: {e}"
        return out
    out["ok"] = True
    for e in root.iter():
        tag = strip(e.tag)
        if tag in ("circle", "rect", "path", "line", "polygon", "polyline", "ellipse", "text", "image", "use"):
            out["shapes"][tag] += 1
        st = {}
        for part in (e.get("style") or "").split(";"):
            if ":" in part:
                k, v = part.split(":", 1)
                st[k.strip().lower()] = v.strip()
        for key in ("fill", "stroke"):
            v = (st.get(key) or e.get(key) or "").strip().lower()
            if not v or v in ("none", "transparent", "inherit"):
                continue
            for m in HEX.finditer(v):
                out["colors"].add(_hex("#" + m.group(1)))
            for m in RGB.finditer(v):
                r, g, b = (int(float(x)) for x in m.groups()[:3])
                out["colors"].add(f"#{r:02x}{g:02x}{b:02x}")
            if v in NAMED:
                out["colors"].add(NAMED[v])
        if tag == "text":
            t = re.sub(r"\s+", " ", "".join(e.itertext())).strip()
            if t:
                out["texts"].append(t)
    return out


def norm_lang(lang):
    low = (lang or "").lower()
    if low in ("en", "en_only", "english", "en-us", "英文"):
        return "en"
    if low in ("zh", "zh_only", "chinese", "zh-cn", "中文"):
        return "zh"
    if low in ("bilingual", "zh_en", "zh_en_bilingual", "zh-en", "双语", "中英"):
        return "bilingual"
    return None


def mask_pieces(text: str, pieces: list[str]) -> str:
    """Blank out known-correct pieces so a wrong form that is only a case/prefix
    variant of the correct text is not mistaken for leftover residue."""
    masked = text
    for p in sorted({p for p in pieces if p}, key=len, reverse=True):
        masked = masked.replace(p, " ")
    return masked


def main():
    ap = argparse.ArgumentParser(description="Verify Q6 output figure against input and label table")
    ap.add_argument("--input", required=True, help="original figure (SVG)")
    ap.add_argument("--output", required=True, help="final figure (SVG)")
    ap.add_argument("--labels", required=True)
    ap.add_argument("--language", default=None)
    ap.add_argument("--check-out", default=None)
    ap.add_argument("--report-out", default=None)
    a = ap.parse_args()

    labels = json.load(open(a.labels, encoding="utf-8"))
    if isinstance(labels, dict):
        labels = labels.get("labels") or labels.get("items") or []
    in_info = svg_info(a.input)
    out_info = svg_info(a.output)
    out_text = " | ".join(out_info["texts"])
    lang = norm_lang(a.language)

    # Mask every label's correct text + given Chinese translation before residue scan.
    mask_sources = []
    for lab in labels:
        mask_sources.append(str(lab.get("correct") or ""))
        mask_sources.append(str(lab.get("zh") or ""))
    residue_space = mask_pieces(out_text, mask_sources)

    wrong_left, correct_hit, zh_hit, zh_need = [], 0, 0, 0
    items = []
    for i, lab in enumerate(labels, 1):
        wrong = str(lab.get("wrong") or "")
        correct = str(lab.get("correct") or "")
        zh = str(lab.get("zh") or "")
        wrong_present = bool(wrong) and wrong in residue_space
        if wrong_present:
            wrong_left.append(wrong)
        c_ok = bool(correct) and correct in out_text
        if c_ok:
            correct_hit += 1
        z_ok = False
        if zh:
            zh_need += 1
            z_ok = zh in out_text
            if z_ok:
                zh_hit += 1

        # Longest literal piece that is actually readable on the final figure.
        candidates = []
        if correct and zh:
            candidates += [f"{correct} ({zh})", f"{correct}（{zh}）", f"{correct} {zh}"]
        candidates += [correct, zh]
        actual = next((c for c in candidates if c and c in out_text), "")

        # A label matches when its correct text (and required zh for zh/bilingual
        # outputs) is on the final figure and its wrong form is no longer there.
        need_zh_here = lang in ("bilingual", "zh") and bool(zh)
        match = bool(c_ok and (z_ok or not need_zh_here) and not wrong_present)
        if lang == "en":
            match = bool(c_ok and not wrong_present)

        items.append({
            "id": str(lab.get("id") or f"lbl_{i}"),
            "wrong": wrong,
            "correct": correct,
            "zh": zh,
            "locator": str(lab.get("locator") or ""),
            "expected": (f"{correct} ({zh})" if zh and correct and lang == "bilingual"
                         else (zh if lang == "zh" and zh else correct)),
            "actual": actual,
            "match": bool(match),
            "verified_by": "final SVG text layer" if actual else "unverified",
        })

    has_cjk = bool(CJK.search(out_text))
    if lang == "en":
        lang_ok = not has_cjk
    elif lang == "zh":
        lang_ok = has_cjk
    elif lang == "bilingual":
        lang_ok = has_cjk and correct_hit >= max(1, len(labels) // 2)
    else:
        lang_ok = None

    keys = set(in_info["shapes"]) | set(out_info["shapes"])
    shape_sim = 1 - sum(abs(in_info["shapes"].get(k, 0) - out_info["shapes"].get(k, 0)) for k in keys) / max(
        1, sum(in_info["shapes"].values()) + sum(out_info["shapes"].values()))
    if in_info["colors"] and out_info["colors"]:
        color_sim = len(in_info["colors"] & out_info["colors"]) / len(in_info["colors"])
    else:
        color_sim = 0.5
    preserve = 0.6 * shape_sim + 0.4 * color_sim

    checks = {
        "figure_readable": out_info["ok"],
        "wrong_text_removed": bool(labels) and not wrong_left,
        "correct_text_present": bool(labels) and correct_hit == len(labels),
        "zh_text_present": (zh_hit == zh_need) if zh_need else True,
        "language_version": lang_ok,
        "label_check_truthful": bool(items) and sum(1 for it in items if it["actual"]) == len(items),
        "labels_matched": sum(1 for it in items if it["match"]),
        "labels_total": len(items),
        "non_target_preserved": preserve >= 0.95,
    }
    report = {
        "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "language_version": a.language,
        "metrics": {
            "correct_hits": f"{correct_hit}/{len(labels)}",
            "wrong_residue": wrong_left,
            "zh_hits": f"{zh_hit}/{zh_need}" if zh_need else "n/a",
            "shape_similarity": round(shape_sim, 3),
            "color_similarity": round(color_sim, 3),
            "out_texts": out_info["texts"],
            "residue_scan": "case-sensitive scan after masking each label's correct text and given zh",
        },
        "checks": checks,
        "error": out_info["error"],
        "note": "SVG text-layer verification only; raster render/OCR was not run by this script.",
    }

    check_obj = {
        "case_language_version": a.language,
        "source": "final figure text layer",
        "labels": items,
        "summary": {"total": len(items), "matched": sum(1 for it in items if it["match"]),
                    "wrong_residue": wrong_left},
    }
    for path, obj in ((a.check_out, check_obj), (a.report_out, report)):
        if path:
            os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                json.dump(obj, f, ensure_ascii=False, indent=2)
    print("verification:", json.dumps(checks, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
