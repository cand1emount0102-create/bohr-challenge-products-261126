#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Deterministic Q6 SVG label fix: edit only the target <text> nodes, in place.

Design (v3):
  * Each label is matched against every <text> element and rewritten where it occurs;
    labels living in different text elements stay in their own elements/positions.
  * A text element whose content is only matched label(s) plus separators renders one
    label per line (clean bilingual stacking); a text element with surrounding context
    is edited inline so untouched words in the same node are preserved.
  * Labels that are not found anywhere are appended to the primary text node (best
    effort, recorded in layout_plan.json as `unmatched_labels`), never silently dropped.
  * Wrapping / font-size decisions are recorded per node in layout_plan.json.

Non-target shapes, colours, positions and arrow directions are left untouched.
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
SEP_ONLY = re.compile(r"^[\s/|,;:·•\-–—()\[\]{}。、]+$")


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


def _num(v, default):
    try:
        return float(re.search(r"[-+]?[\d.]+", str(v)).group())
    except Exception:
        return default


def approx_width(s: str, size: float) -> float:
    return sum(size if ord(ch) > 0x2E80 else size * 0.55 for ch in s)


def _split_token(tok: str, size: float, max_width: float) -> list[str]:
    """Break a too-long token only where it is legitimate: CJK runs may break
    between characters; a Latin/number word is never cut mid-word (kept whole and
    flagged as overflow risk instead, so scientific terms stay searchable)."""
    if approx_width(tok, size) <= max_width:
        return [tok]
    if not CJK.search(tok):
        return [tok]
    chunks, cur = [], ""
    for ch in tok:
        if cur and approx_width(cur + ch, size) > max_width:
            chunks.append(cur)
            cur = ch
        else:
            cur += ch
    if cur:
        chunks.append(cur)
    return chunks


def wrap_line(s: str, size: float, max_width: float) -> list[str]:
    if not s:
        return []
    tokens = re.findall(r"\S+\s*", s)
    lines, cur = [], ""
    for tok in tokens:
        word = tok.strip()
        if not word:
            continue
        trial = (cur + " " + word) if cur else word
        if approx_width(trial, size) <= max_width:
            cur = trial
            continue
        if cur:
            lines.append(cur)
            cur = ""
        pieces = _split_token(word, size, max_width)
        if len(pieces) == 1:
            cur = pieces[0]
        else:
            lines.extend(pieces[:-1])
            cur = pieces[-1]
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


def frame_box(root, view_w: float, view_h: float):
    """Largest unfilled <rect> = plotting frame; falls back to the canvas."""
    best = None
    for e in root.iter():
        if strip(e.tag) != "rect":
            continue
        st = style_of(e)
        if st.get("fill", "").lower().strip() not in ("none", "transparent"):
            continue
        try:
            x, y = float(e.get("x", 0)), float(e.get("y", 0))
            w, h = float(e.get("width", 0)), float(e.get("height", 0))
        except ValueError:
            continue
        if w > 0 and h > 0 and (best is None or w * h > best[2] * best[3]):
            best = (x, y, w, h)
    if best:
        return best[0], best[1], best[0] + best[2], best[1] + best[3]
    return 0.0, 0.0, view_w, view_h


def _replace_ci(text: str, old: str, new: str) -> str:
    return re.sub(re.escape(old), lambda _m: new, text, flags=re.I)


def _replace_cs(text: str, old: str, new: str) -> str:
    return text.replace(old, new)


def main():
    ap = argparse.ArgumentParser(description="Fix SVG labels against a given correction table (in place, per text node)")
    ap.add_argument("--input", required=True)
    ap.add_argument("--labels", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--language", default=None, help="Override language version from case intake")
    ap.add_argument("--max-width", type=float, default=None)
    ap.add_argument("--font-family", default=None, help="Only applied to edited text nodes")
    ap.add_argument("--layout-plan", default=None)
    a = ap.parse_args()

    labels = json.load(open(a.labels, encoding="utf-8"))
    if isinstance(labels, dict):
        labels = labels.get("labels") or labels.get("items") or []
    src = open(a.input, encoding="utf-8").read()
    root = ET.fromstring(src)
    texts = [e for e in root.iter() if strip(e.tag) == "text"]

    if root.get("viewBox"):
        parts = root.get("viewBox").replace(",", " ").split()
        view_w = _num(parts[2], 420.0) if len(parts) >= 4 else _num(parts[-1], 420.0)
        view_h = _num(parts[3], 300.0) if len(parts) >= 4 else 300.0
    else:
        view_w = _num(root.get("width", "420"), 420.0)
        view_h = _num(root.get("height", "300"), 300.0)
    fx0, fy0, fx1, fy1 = frame_box(root, view_w, view_h)
    lang = a.language

    node_texts = [text_of(e) for e in texts]

    # ---- match every label against every text node -------------------------
    # per_node[i] = list of (position, order, label, case_insensitive)
    per_node: list[list[tuple]] = [[] for _ in texts]
    matched_ids = set()
    case_insensitive_ids = []
    for order, lab in enumerate(labels):
        wrong = str(lab.get("wrong") or "").strip()
        if not wrong:
            continue
        hits, ci = [], False
        for i, t in enumerate(node_texts):
            if wrong in t:
                hits.append(i)
        if not hits:
            low = wrong.lower()
            hits = [i for i, t in enumerate(node_texts) if low in t.lower()]
            ci = bool(hits)
        if hits and ci:
            case_insensitive_ids.append(str(lab.get("id") or wrong))
        for i in hits:
            t = node_texts[i]
            pos = t.lower().find(wrong.lower()) if ci else t.find(wrong)
            per_node[i].append((max(pos, 0), order, lab, ci))
            matched_ids.add(id(lab))

    original_text = " | ".join(node_texts)
    satisfied = [lab for lab in labels
                 if id(lab) not in matched_ids and str(lab.get("wrong") or "").strip()
                 and str(lab.get("correct") or "").strip()
                 and str(lab.get("correct") or "") in original_text]
    satisfied_ids = {id(lab) for lab in satisfied}
    unmatched = [lab for lab in labels if id(lab) not in matched_ids and id(lab) not in satisfied_ids
                 and str(lab.get("wrong") or "").strip()]

    # ---- pick the primary node that receives unmatched labels --------------
    primary = next((i for i, m in enumerate(per_node) if m), None)
    if primary is None and unmatched:
        # No text node matched anything: reuse an empty first node, else create one.
        if texts and not node_texts[0]:
            primary = 0
        else:
            new_el = ET.Element(node("text"), {"x": str(round(fx0 + 20, 1)), "y": str(round(fy0 + 30, 1)),
                                               "font-family": a.font_family or "Arial", "font-size": "14"})
            root.append(new_el)
            texts.append(new_el)
            node_texts.append("")
            per_node.append([])
            primary = len(texts) - 1
    if primary is not None and unmatched:
        # appended lines go last inside the primary node
        for order, lab in enumerate(unmatched):
            per_node[primary].append((10 ** 9, 10 ** 6 + order, lab, False))

    plans = []
    edited = 0
    for i, el in enumerate(texts):
        entries = per_node[i]
        if not entries:
            continue  # untouched text node
        entries.sort(key=lambda x: (x[0], x[1]))
        t = node_texts[i]
        unique_entries = []
        seen = set()
        for pos, order, lab, ci in entries:
            key = (id(lab), order >= 10 ** 6)
            if key in seen:
                continue
            seen.add(key)
            unique_entries.append((pos, order, lab, ci))

        x = _num(el.get("x", None), fx0 + 20) if el.get("x") is not None else fx0 + 20
        y = _num(el.get("y", None), fy0 + 30) if el.get("y") is not None else fy0 + 30
        st = style_of(el)
        base_size = _num(st.get("font-size", "14"), 14.0)
        right_limit = max(x + 40.0, fx1 - 8.0)
        max_w = a.max_width or max(40.0, min(right_limit, view_w - 6.0) - x)

        # --- decide mode: label-only node vs node with surrounding context ---
        matched_labels = [lab for _, order, lab, _ in unique_entries if order < 10 ** 6]
        residual = t
        for lab in matched_labels:
            w = str(lab.get("wrong") or "").strip()
            if w:
                residual = residual.replace(w, " ")
        label_only = bool(matched_labels) and bool(SEP_ONLY.match(residual.strip() or ""))
        if label_only:
            mode = "label_only"
            sources = [display_text(lab, lang) for lab in matched_labels]
            sources += [display_text(lab, lang) for _, order, lab, _ in unique_entries if order >= 10 ** 6]
        else:
            mode = "inline"
            new_text = t
            # replace longer wrong strings first to avoid partial overlap
            repl_list = sorted(unique_entries, key=lambda e: -len(str(e[2].get("wrong") or "")))
            for _, order, lab, ci in repl_list:
                if order >= 10 ** 6:
                    continue
                w = str(lab.get("wrong") or "").strip()
                if not w:
                    continue
                # a case-only pair whose correct form is already in this node needs no rewrite
                if ci and w.lower() == str(lab.get("correct") or "").strip().lower() \
                        and str(lab.get("correct") or "").strip() in t:
                    continue
                rep = display_text(lab, lang)
                new_text = _replace_ci(new_text, w, rep) if ci else _replace_cs(new_text, w, rep)
            sources = [new_text]
            # primary node: append unmatched labels as extra lines after the inline text
            sources += [display_text(lab, lang) for _, order, lab, _ in unique_entries if order >= 10 ** 6]

        # --- wrap / shrink to fit ---
        chosen_size, chosen_lines, reduced, overflow = base_size, [], False, False
        avail_h = max(base_size * 1.25, (fy1 - y - 6.0) if fy1 > y else view_h - y - 6.0)
        for factor in (1.0, 0.9, 0.8):
            size = round(base_size * factor, 2)
            lines = []
            for s in sources:
                lines.extend(wrap_line(s, size, max_w))
            max_lines = max(1, math.floor(avail_h / max(1.0, size * 1.25)))
            chosen_size, chosen_lines, reduced = size, lines, factor < 1.0
            if len(lines) <= max_lines:
                overflow = False
                break
            overflow = True

        # Preserve the ASCII word separator across tspan boundaries; keep CJK contiguous.
        adjusted = list(chosen_lines)
        for j in range(len(adjusted) - 1):
            if re.search(r"[A-Za-z0-9.)\]]$", adjusted[j]) and re.match(r"[A-Za-z0-9(\[]", adjusted[j + 1]):
                adjusted[j] = adjusted[j] + " "
        chosen_lines = adjusted

        # rewrite only this text node, keeping all sibling elements untouched
        el.text = None
        for child in list(el):
            el.remove(child)
        el.set("font-size", str(chosen_size))
        if a.font_family:
            el.set("font-family", a.font_family)
        for j, line in enumerate(chosen_lines):
            tspan = ET.SubElement(el, node("tspan"))
            tspan.set("x", str(x))
            tspan.set("dy", "0" if j == 0 else str(round(chosen_size * 1.25, 2)))
            tspan.text = line

        plans.append({
            "node_index": i,
            "mode": mode,
            "x": x, "y": y,
            "original_font_size": base_size,
            "final_font_size": chosen_size,
            "line_height": round(chosen_size * 1.25, 2),
            "max_text_width": round(max_w, 1),
            "lines": chosen_lines,
            "wrapped": len(chosen_lines) > len(sources),
            "font_size_reduced": reduced,
            "overflow_risk": overflow,
            "moved": False,
            "labels": [str(lab.get("id") or lab.get("wrong")) for _, order, lab, _ in unique_entries if order < 10 ** 6],
            "appended_labels": [str(lab.get("id") or lab.get("wrong")) for _, order, lab, _ in unique_entries if order >= 10 ** 6],
        })
        edited += 1

    os.makedirs(os.path.dirname(os.path.abspath(a.out)) or ".", exist_ok=True)
    ET.ElementTree(root).write(a.out, encoding="utf-8", xml_declaration=True)

    first = plans[0] if plans else {}
    plan = {
        "language_version": lang,
        "canvas": {"width": view_w, "height": view_h, "frame": [fx0, fy0, fx1, fy1]},
        "nodes": plans,
        "edited_text_nodes": edited,
        # aggregate fields (also for single-node cases)
        "host": {"x": first.get("x"), "y": first.get("y"), "original_font_size": first.get("original_font_size")},
        "max_text_width": first.get("max_text_width"),
        "final_font_size": first.get("final_font_size"),
        "line_height": first.get("line_height"),
        "lines": [ln for p in plans for ln in p["lines"]],
        "font_size_reduced": any(p["font_size_reduced"] for p in plans) if plans else False,
        "overflow_risk": any(p["overflow_risk"] for p in plans) if plans else False,
        "wrapped": any(p["wrapped"] for p in plans) if plans else False,
        "moved": False,
        "collision_avoidance": "kept each node's original anchor; wrapped before shrinking font (floor 0.8x); no node was moved",
        "unmatched_labels": [str(lab.get("id") or lab.get("wrong")) for lab in unmatched],
        "already_satisfied_labels": [str(lab.get("id") or lab.get("wrong")) for lab in satisfied],
        "unmatched_placement": ("appended to primary text node %s as extra line(s)" % primary)
        if (unmatched and primary is not None) else ("none" if not unmatched else "not placed (no text node available)"),
        "case_insensitive_matches": case_insensitive_ids,
        "non_target_elements": "unchanged (only target text nodes edited)",
    }
    plan_path = a.layout_plan or os.path.join(os.path.dirname(os.path.abspath(a.out)), "layout_plan.json")
    with open(plan_path, "w", encoding="utf-8") as f:
        json.dump(plan, f, ensure_ascii=False, indent=2)
    print(f"wrote {a.out}: nodes edited {edited}, lines {len(plan['lines'])}, "
          f"unmatched={len(unmatched)}, overflow_risk={plan['overflow_risk']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
