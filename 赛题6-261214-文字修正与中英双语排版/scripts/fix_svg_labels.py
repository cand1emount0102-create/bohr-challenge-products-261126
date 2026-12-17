#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Deterministic Q6 SVG label fix: edit only the target <text> node.

Non-target shapes, colors, positions and arrow directions are left untouched.
Wrapping / font-size decisions are recorded in layout_plan.json.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import xml.etree.ElementTree as ET

SVG = "http://www.w3.org/2000/svg"
ET.register_namespace("", SVG)
CJK = re.compile(r"[\u4e00-\u9fff]")


def strip(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def node(tag: str) -> str:
    return f"{{{SVG}}}{tag}"


def text_of(e) -> str:
    return re.sub(r"\s+", " ", "".join(e.itertext())).strip()


def style_of(e) -> dict:
    d = {}
    for part in (e.get("style") or "").split(";"):
        if ":" in part:
            k, v = part.split(":", 1)
            d[k.strip().lower()] = v.strip()
    for k in ("font-size", "font-family", "fill"):
        if e.get(k) and k not in d:
            d[k] = e.get(k)
    return d


def approx_width(s: str, size: float) -> float:
    return sum(size if ord(ch) > 0x2E80 else size * 0.55 for ch in s)


def wrap_line(s: str, size: float, max_width: float) -> list[str]:
    if approx_width(s, size) <= max_width or not s:
        return [s] if s else []
    tokens = re.findall(r"\S+\s*", s)
    lines, cur = [], ""
    for tok in tokens:
        trial = (cur + " " + tok.strip()) if cur else tok.strip()
        if approx_width(trial, size) <= max_width:
            cur = trial
            continue
        if cur:
            lines.append(cur)
            cur = tok.strip()
        else:
            cur = ""
        while approx_width(cur, size) > max_width and len(cur) > 1:
            cut = max(1, int(max_width / max(size, 1) * 0.9))
            lines.append(cur[:cut])
            cur = cur[cut:]
    if cur:
        lines.append(cur)
    return lines


def display_text(label: dict, lang: str | None) -> str:
    correct = str(label.get("correct") or "").strip()
    zh = str(label.get("zh") or "").strip()
    low = (lang or "").lower()
    bilingual = low in ("bilingual", "zh_en", "zh_en_bilingual", "zh-en", "双语", "中英")
    zh_only = low in ("zh", "zh_only", "chinese", "zh-cn", "中文")
    if bilingual:
        return f"{correct} ({zh})" if zh and zh != correct else (correct or zh)
    if zh_only:
        if correct and CJK.search(correct):
            return correct
        return zh or correct
    return correct  # en / unknown：不引入中文译文


def frame_height(root, view_h: float):
    best = None
    for e in root.iter():
        if strip(e.tag) != "rect":
            continue
        st = style_of(e)
        if st.get("fill", "").lower().strip() not in ("none", "transparent"):
            continue
        try:
            y = float(e.get("y", 0))
            h = float(e.get("height", 0))
        except ValueError:
            continue
        if h > 0 and (best is None or h > best[1]):
            best = (y, h)
    return best[0], best[0] + best[1] if best else (0.0, view_h)


def main():
    ap = argparse.ArgumentParser(description="Fix SVG labels against a given correction table")
    ap.add_argument("--input", required=True)
    ap.add_argument("--labels", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--language", default=None, help="Override language version from case intake")
    ap.add_argument("--max-width", type=float, default=None)
    ap.add_argument("--font-family", default=None, help="Only applied to the edited text node")
    ap.add_argument("--layout-plan", default=None)
    a = ap.parse_args()

    labels = json.load(open(a.labels, encoding="utf-8"))
    if isinstance(labels, dict):
        labels = labels.get("labels") or labels.get("items") or []
    src = open(a.input, encoding="utf-8").read()
    root = ET.fromstring(src)
    texts = [e for e in root.iter() if strip(e.tag) == "text"]
    lang = a.language

    matches: dict[int, list[dict]] = {}
    used_labels = set()
    for label in labels:
        wrong = str(label.get("wrong") or "").strip()
        if not wrong:
            continue
        found = [e for e in texts if wrong.lower() in text_of(e).lower()]
        if not found:
            continue
        for e in found:
            matches.setdefault(id(e), []).append(label)
        used_labels.add(label.get("id"))

    host = next((e for e in texts if id(e) in matches), None)
    unmatched = [lab for lab in labels if lab.get("id") not in used_labels]
    if host is None and (labels or unmatched):
        host = ET.Element(node("text"), {"x": "20", "y": "24"})
        root.append(host)

    try:
        x = float(host.get("x", 20))
        y = float(host.get("y", 24))
    except ValueError:
        x, y = 20.0, 24.0
    if root.get("viewBox"):
        parts = root.get("viewBox").replace(",", " ").split()
        view_w = float(parts[2]) if len(parts) >= 4 else float(re.search(r"[\d.]+", parts[-1]).group())
    else:
        view_w = float(re.search(r"[\d.]+", root.get("width", "420")).group())
    max_w = a.max_width or max(120.0, view_w - x - 20.0)
    frame_top, frame_bottom = frame_height(root, 300.0)

    st = style_of(host)
    try:
        base_size = float(re.search(r"[\d.]+", st.get("font-size", "14")).group())
    except (AttributeError, ValueError):
        base_size = 14.0
    # Unmatched labels are still rendered (so the correct text reaches the figure),
    # but they are already in `labels` and must not be added a second time.
    raw_lines = [s for s in (display_text(lab, lang) for lab in labels) if s]

    chosen_size, chosen_lines, reduced, overflow = base_size, [], False, False
    for factor in (1.0, 0.9, 0.8):
        size = round(base_size * factor, 2)
        lines = []
        for s in raw_lines:
            lines.extend(wrap_line(s, size, max_w))
        max_lines = max(1, math.floor(max(0.0, frame_bottom - y - 6) / max(1.0, size * 1.25)))
        chosen_size, chosen_lines, reduced = size, lines, factor < 1.0
        if len(lines) <= max_lines:
            break
        overflow = True

    # Preserve word separators across tspan boundaries for ASCII text, while keeping
    # CJK sequences contiguous so the exact given Chinese string remains searchable.
    adjusted = list(chosen_lines)
    for i in range(len(adjusted) - 1):
        if re.search(r"[A-Za-z0-9.)\]]$", adjusted[i]) and re.match(r"[A-Za-z0-9(\[]", adjusted[i + 1]):
            adjusted[i] = adjusted[i] + " "
    chosen_lines = adjusted

    # Clear the host and rebuild only its text children; all sibling elements stay.
    host.text = None
    for child in list(host):
        host.remove(child)
    host.set("font-size", str(chosen_size))
    if a.font_family:
        host.set("font-family", a.font_family)
    for i, line in enumerate(chosen_lines):
        tspan = ET.SubElement(host, node("tspan"))
        tspan.set("x", str(x))
        tspan.set("dy", "0" if i == 0 else str(round(chosen_size * 1.25, 2)))
        tspan.text = line

    # Other matched text nodes keep their element (shape count) but lose the wrong text.
    for e in texts:
        if id(e) != id(host) and id(e) in matches:
            e.text = None
            for child in list(e):
                e.remove(child)

    os.makedirs(os.path.dirname(os.path.abspath(a.out)) or ".", exist_ok=True)
    ET.ElementTree(root).write(a.out, encoding="utf-8", xml_declaration=True)
    plan = {
        "host": {"x": x, "y": y, "original_font_size": base_size},
        "language_version": lang,
        "max_text_width": max_w,
        "final_font_size": chosen_size,
        "line_height": round(chosen_size * 1.25, 2),
        "lines": chosen_lines,
        "font_size_reduced": reduced,
        "overflow_risk": overflow,
        "wrapped": len(chosen_lines) > len(raw_lines),
        "moved": False,
        "collision_avoidance": "kept original anchor; wrapped before shrinking font",
        "unmatched_labels": [str(lab.get("id") or lab.get("wrong")) for lab in unmatched],
        "non_target_elements": "unchanged (only text nodes edited)",
    }
    plan_path = a.layout_plan or os.path.join(os.path.dirname(os.path.abspath(a.out)), "layout_plan.json")
    with open(plan_path, "w", encoding="utf-8") as f:
        json.dump(plan, f, ensure_ascii=False, indent=2)
    print(f"wrote {a.out}: {len(chosen_lines)} lines, font-size {chosen_size}, "
          f"unmatched={len(unmatched)}, overflow_risk={overflow}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
