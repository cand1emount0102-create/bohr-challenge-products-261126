# -*- coding: utf-8 -*-
"""Q9 v4 editorial compiler: story -> native, editable, art-directed PPTX.

No screenshots of slide mock-ups are used.  Every slide is composed from native
PowerPoint shapes and text; quantitative figures are redrawn as native shapes
with explicit data labels, while source micrographs/schematics remain pictures.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE, PP_ALIGN
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Inches, Pt

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))

SW, SH = 13.333, 7.5
MX, CW = 0.63, 12.073

PAPER = "F7F4EC"
WHITE = "FFFFFF"
INK = "102A2E"
MUTED = "5D726F"
LINE = "D8DED4"
TEAL = "0E7C74"
TEAL_DARK = "0B5954"
MINT = "62D6C3"
MINT_LIGHT = "DDF3ED"
AMBER = "D98E2B"
AMBER_LIGHT = "FCEFD8"
AMBER_TEXT = "8A520C"
DARK = "0B2529"
DARK_CARD = "12383D"
OFF_WHITE = "F4F7F3"

LATIN = "Arial"
EA = "Microsoft YaHei"


def rgb(hexstr):
    return RGBColor.from_string(str(hexstr).lstrip("#").upper())


def _set_font(run, size, color=INK, bold=False, font=LATIN, ea=EA, italic=False):
    run.font.name = font
    run.font.size = Pt(size)
    run.font.bold = bool(bold)
    run.font.italic = bool(italic)
    run.font.color.rgb = rgb(color)
    rPr = run._r.get_or_add_rPr()
    for tag in ("a:ea", "a:cs"):
        el = rPr.find(tag, rPr.nsmap)
        if el is None:
            el = OxmlElement(tag)
            rPr.append(el)
        el.set("typeface", ea if tag == "a:ea" else font)
    # Declare the East Asian language explicitly so PowerPoint applies CJK
    # kinsoku rules (no closing punctuation at the start of a wrapped line).
    lang = rPr.find("a:lang", rPr.nsmap)
    if lang is None:
        lang = OxmlElement("a:lang")
        rPr.append(lang)
    lang.set("val", "zh-CN")
    lang.set("eastAsia", "zh-CN")


def _no_line(shape):
    shape.line.fill.background()
    # Disable inherited theme shadow on autoshapes.
    try:
        shape.shadow.inherit = False
    except Exception:
        pass


def rect(slide, x, y, w, h, fill=None, line=None, lw=1.0, rounded=False, radius=0.08, name=None):
    kind = MSO_SHAPE.ROUNDED_RECTANGLE if rounded else MSO_SHAPE.RECTANGLE
    sh = slide.shapes.add_shape(kind, Inches(x), Inches(y), Inches(w), Inches(h))
    if rounded:
        try:
            sh.adjustments[0] = float(radius)
        except Exception:
            pass
    if fill:
        sh.fill.solid()
        sh.fill.fore_color.rgb = rgb(fill)
    else:
        sh.fill.background()
    if line:
        sh.line.color.rgb = rgb(line)
        sh.line.width = Pt(lw)
    else:
        sh.line.fill.background()
    try:
        sh.shadow.inherit = False
    except Exception:
        pass
    if name:
        sh.name = name
    if sh.has_text_frame:
        sh.text_frame.text = ""
    return sh


def oval(slide, x, y, w, h, fill, line=None, lw=1.0):
    sh = slide.shapes.add_shape(MSO_SHAPE.OVAL, Inches(x), Inches(y), Inches(w), Inches(h))
    if fill:
        sh.fill.solid()
        sh.fill.fore_color.rgb = rgb(fill)
    else:
        sh.fill.background()
    if line:
        sh.line.color.rgb = rgb(line)
        sh.line.width = Pt(lw)
    else:
        sh.line.fill.background()
    try:
        sh.shadow.inherit = False
    except Exception:
        pass
    return sh


def line(slide, x1, y1, x2, y2, color=LINE, width=1.2, dash=None):
    cn = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(x1), Inches(y1), Inches(x2), Inches(y2))
    cn.line.color.rgb = rgb(color)
    cn.line.width = Pt(width)
    if dash:
        try:
            from pptx.enum.dml import MSO_LINE_DASH_STYLE
            cn.line.dash_style = dash
        except Exception:
            pass
    return cn


def text(slide, x, y, w, h, value, size=16, color=INK, bold=False, align=PP_ALIGN.LEFT,
         anchor=MSO_ANCHOR.TOP, line_spacing=1.06, space_after=0, font=LATIN, ea=EA,
         italic=False, name=None, wrap=True):
    """Add a native text box; newlines become separate paragraphs."""
    sh = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    if name:
        sh.name = name
    tf = sh.text_frame
    tf.clear()
    tf.word_wrap = bool(wrap)
    tf.auto_size = MSO_AUTO_SIZE.NONE
    tf.margin_left = 0
    tf.margin_right = 0
    tf.margin_top = 0
    tf.margin_bottom = 0
    tf.vertical_anchor = anchor
    lines = str(value).split("\n")
    for i, ln in enumerate(lines):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        p.line_spacing = line_spacing
        p.space_before = Pt(0)
        p.space_after = Pt(space_after if i < len(lines) - 1 else 0)
        r = p.add_run()
        r.text = ln
        _set_font(r, size, color, bold, font, ea, italic)
    return sh


def page_base(prs, s, idx, total, dark=False):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    bg = DARK if dark else PAPER
    rect(slide, 0, 0, SW, SH, fill=bg, name="page-background")
    if not dark:
        rect(slide, MX, 0.34, 0.26, 0.085, fill=AMBER, name="eyebrow-mark")
        text(slide, MX + 0.38, 0.285, 8.5, 0.27, s.get("eyebrow", s.get("_label", "")),
             size=10.5, color=TEAL_DARK, bold=True, name="eyebrow")
        title = str(s.get("title") or "")
        tl = len(title)
        fs = 29 if tl <= 23 else 27 if tl <= 29 else 25 if tl <= 35 else 23
        text(slide, MX, 0.585, CW, 0.82, title, size=fs, color=INK, bold=True,
             line_spacing=1.0, name="slide-title")
        # restrained editorial footer
        rect(slide, MX, 7.02, 0.29, 0.035, fill=TEAL, name="footer-mark")
        text(slide, MX + 0.42, 6.965, 8.0, 0.20, "Q9 EDITORIAL  ·  证据驱动学术汇报",
             size=8.2, color=MUTED, bold=False, name="footer")
        text(slide, 11.22, 6.955, 1.48, 0.22, f"{idx:02d} / {total:02d}", size=9.3,
             color=TEAL_DARK, bold=True, align=PP_ALIGN.RIGHT, name="page-number")
    return slide


def add_notes(slide, s):
    slide.notes_slide.notes_text_frame.text = str(s.get("notes") or "")


def add_picture_contain(slide, path, x, y, w, h, name="source-figure"):
    from PIL import Image
    with Image.open(path) as im:
        iw, ih = im.size
    scale = min(w / iw, h / ih)
    pw, ph = iw * scale, ih * scale
    px, py = x + (w - pw) / 2, y + (h - ph) / 2
    pic = slide.shapes.add_picture(path, Inches(px), Inches(py), width=Inches(pw), height=Inches(ph))
    pic.name = name
    return pic, (px, py, pw, ph)


def pill(slide, x, y, w, h, value, fill=MINT_LIGHT, color=TEAL_DARK, size=11, bold=True, line_color=None):
    rect(slide, x, y, w, h, fill=fill, line=line_color, lw=0.8, rounded=True, radius=0.45)
    return text(slide, x + 0.07, y, w - 0.14, h, value, size=size, color=color, bold=bold,
                align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)


def icon_tag(slide, x, y, d, value, bg=TEAL, fg=WHITE, size=11.5):
    oval(slide, x, y, d, d, fill=bg)
    text(slide, x, y, d, d, value, size=size, color=fg, bold=True,
         align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)


# ---------------------------------------------------------------------------
# Cover
# ---------------------------------------------------------------------------
def draw_cover(slide, s, ctx):
    # Large low-contrast chemical wordmark: graphic, not data.
    text(slide, 8.28, 1.17, 4.65, 1.45, s.get("hero", "CH₄"), size=104, color="12383D",
         bold=True, align=PP_ALIGN.RIGHT, name="cover-watermark")
    # vertical amber rule and locus dot
    rect(slide, MX, 1.18, 0.10, 2.62, fill=AMBER)
    text(slide, 1.0, 1.12, 7.75, 0.34, s.get("eyebrow", ""), size=12.5, color=MINT, bold=True)
    lines = s.get("title_lines") or [s.get("title", "")]
    y = 1.72
    for i, ln in enumerate(lines):
        last = i == len(lines) - 1
        fs = 45 if last else 30
        col = MINT if last else "F7F4EC"
        text(slide, 1.0, y, 11.45, 0.82 if last else 0.58, str(ln), size=fs, color=col, bold=True,
             line_spacing=1.0, name=f"cover-title-{i+1}")
        y += 0.82 if last else 0.61
    # authors / venue
    line(slide, 1.0, 4.78, 7.55, 4.78, color="2F5558", width=1.0)
    text(slide, 1.0, 5.03, 8.0, 0.36, s.get("authors", ""), size=17, color="F7F4EC", bold=True)
    text(slide, 1.0, 5.49, 8.0, 0.32, s.get("affiliation", ""), size=12.8, color="B8D5D0")
    if s.get("venue"):
        text(slide, 1.0, 5.92, 8.0, 0.30, s.get("venue", ""), size=11.3, color=MINT, bold=True)
    # right locus mark: concentric circles with copper-colour core
    cx, cy = 11.62, 4.78
    oval(slide, cx - 0.76, cy - 0.76, 1.52, 1.52, None, line="2D5C5F", lw=1.4)
    oval(slide, cx - 0.48, cy - 0.48, 0.96, 0.96, None, line="3E7976", lw=1.2)
    oval(slide, cx - 0.20, cy - 0.20, 0.40, 0.40, fill=AMBER)
    oval(slide, cx + 0.68, cy - 0.63, 0.13, 0.13, fill=MINT)
    oval(slide, cx - 0.90, cy + 0.41, 0.10, 0.10, fill="F7F4EC")
    if s.get("locus_label"):
        text(slide, 10.25, 5.83, 2.75, 0.32, s["locus_label"], size=10.5, color="B8D5D0", bold=True,
             align=PP_ALIGN.CENTER)
    text(slide, MX, 6.96, 9.0, 0.22, s.get("footer", "Q9 EDITORIAL  ·  EVIDENCE-DRIVEN ACADEMIC PRESENTATION"),
         size=8.5, color="7FA5A2")
    text(slide, 11.0, 6.96, 1.70, 0.22, "OPENING", size=8.5, color=MINT, bold=True, align=PP_ALIGN.RIGHT)


# ---------------------------------------------------------------------------
# Problem cards
# ---------------------------------------------------------------------------
def draw_problem_cards(slide, s, ctx):
    cards = s.get("cards") or []
    n = max(1, len(cards))
    gap = 0.22
    cw = (CW - gap * (n - 1)) / n
    y, h = 1.70, 2.92
    fills = [WHITE, WHITE, WHITE, WHITE]
    accents = [TEAL, TEAL, AMBER, TEAL_DARK]
    for i, c in enumerate(cards):
        x = MX + i * (cw + gap)
        rect(slide, x, y, cw, h, fill=fills[i % len(fills)], line=LINE, rounded=True, radius=0.055)
        # oversized index as quiet editorial marker
        text(slide, x + 0.24, y + 0.18, 1.0, 0.28, str(c.get("tag", f"{i+1:02d}")), size=11, color=accents[i % len(accents)], bold=True)
        oval(slide, x + cw - 0.62, y + 0.22, 0.22, 0.22, fill=None, line=accents[i % len(accents)], lw=1.7)
        oval(slide, x + cw - 0.54, y + 0.30, 0.06, 0.06, fill=accents[i % len(accents)])
        text(slide, x + 0.24, y + 0.64, cw - 0.48, 0.55, c.get("title", ""), size=24, color=INK, bold=True)
        rect(slide, x + 0.24, y + 1.32, 0.38, 0.045, fill=accents[i % len(accents)])
        text(slide, x + 0.24, y + 1.54, cw - 0.48, 1.10, c.get("detail", ""), size=14.2, color="344E50", line_spacing=1.18)
    if s.get("lead"):
        text(slide, MX, 4.82, CW, 0.36, s.get("lead"), size=13.3, color=MUTED)
    lens = s.get("lens")
    if lens:
        ly = 5.30 if s.get("lead") else 5.15
        rect(slide, MX, ly, CW, 1.02, fill=DARK, rounded=True, radius=0.07)
        rect(slide, MX + 0.28, ly + 0.27, 0.07, 0.48, fill=MINT)
        text(slide, MX + 0.52, ly + 0.16, CW - 0.82, 0.32, s.get("lens_label", "研究工作要回答的问题"),
             size=9.5, color=MINT, bold=True)
        text(slide, MX + 0.52, ly + 0.48, CW - 0.82, 0.40, lens, size=18, color=WHITE, bold=True)


# ---------------------------------------------------------------------------
# Process route (native editable schematic)
# ---------------------------------------------------------------------------
def draw_process_route(slide, s, ctx):
    steps = s.get("steps") or []
    n = max(1, len(steps))
    gap = 0.46
    cw = (CW - gap * (n - 1)) / n
    y, h = 1.88, 2.90
    for i, st in enumerate(steps):
        x = MX + i * (cw + gap)
        last = i == n - 1
        fill = TEAL_DARK if last else WHITE
        col = WHITE if last else INK
        sub = MINT if last else MUTED
        accent = MINT if last else AMBER
        rect(slide, x, y, cw, h, fill=fill, line=(None if last else LINE), rounded=True, radius=0.06)
        text(slide, x + 0.22, y + 0.20, cw - 0.42, 0.24, str(st.get("tag", f"STEP {i+1:02d}")),
             size=9.5, color=accent, bold=True)
        # simple editorial pictogram: circle encodes stage number
        oval(slide, x + 0.22, y + 0.62, 0.54, 0.54, fill=(MINT if last else MINT_LIGHT))
        text(slide, x + 0.22, y + 0.62, 0.54, 0.54, f"{i+1:02d}", size=12, color=TEAL_DARK, bold=True,
             align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)
        text(slide, x + 0.22, y + 1.34, cw - 0.42, 0.66, st.get("title", ""), size=18.5, color=col, bold=True, line_spacing=1.03)
        text(slide, x + 0.22, y + 2.10, cw - 0.42, 0.58, st.get("detail", ""), size=11.4, color=sub, line_spacing=1.12)
        if i < n - 1:
            ax = x + cw + 0.11
            # arrow made from native connector + chevron
            line(slide, ax, y + h / 2, ax + gap - 0.20, y + h / 2, color=AMBER, width=2.2)
            tri = slide.shapes.add_shape(MSO_SHAPE.CHEVRON, Inches(ax + gap - 0.29), Inches(y + h / 2 - 0.105), Inches(0.19), Inches(0.21))
            tri.fill.solid(); tri.fill.fore_color.rgb = rgb(AMBER); _no_line(tri)
    yb = 5.12
    if s.get("principle"):
        rect(slide, MX, yb, CW, 0.94, fill=AMBER_LIGHT, rounded=True, radius=0.08)
        rect(slide, MX + 0.24, yb + 0.22, 0.075, 0.50, fill=AMBER)
        text(slide, MX + 0.48, yb + 0.15, CW - 0.74, 0.27, s.get("principle_label", "设计逻辑"), size=9.5, color=AMBER_TEXT, bold=True)
        text(slide, MX + 0.48, yb + 0.42, CW - 0.74, 0.37, s["principle"], size=16.2, color=INK, bold=True)
    if s.get("footnote"):
        text(slide, MX, 6.27, CW, 0.28, s["footnote"], size=9.2, color=MUTED, italic=False)


# ---------------------------------------------------------------------------
# Experiment design
# ---------------------------------------------------------------------------
def draw_experiment_design(slide, s, ctx):
    samples = s.get("samples") or []
    n = max(1, len(samples))
    gap = 0.16
    cw = (CW - gap * (n - 1)) / n
    y, h = 1.72, 1.82
    for i, sm in enumerate(samples):
        x = MX + i * (cw + gap)
        hi = bool(sm.get("highlight"))
        fill = TEAL_DARK if hi else WHITE
        col = WHITE if hi else INK
        sub = MINT if hi else MUTED
        rect(slide, x, y, cw, h, fill=fill, line=None if hi else LINE, rounded=True, radius=0.065)
        text(slide, x + 0.20, y + 0.16, 0.58, 0.25, str(sm.get("tag", f"S{i}")), size=10, color=(MINT if hi else AMBER_TEXT), bold=True)
        text(slide, x + 0.20, y + 0.48, cw - 0.36, 0.42, sm.get("name", ""), size=17.0 if len(str(sm.get("name", ""))) < 20 else 14.8, color=col, bold=True)
        tags = sm.get("tags") or []
        if tags:
            text(slide, x + 0.20, y + 1.03, cw - 0.36, 0.36, "  ·  ".join(map(str, tags)), size=11.1, color=sub)
        if sm.get("role"):
            text(slide, x + 0.20, y + 1.42, cw - 0.36, 0.26, sm["role"], size=10.0, color=(MINT if hi else AMBER_TEXT), bold=True)
    # methods: three equal evidence rails
    methods = s.get("methods") or []
    my, mh = 3.92, 1.52
    gapm = 0.22
    nm = max(1, len(methods))
    mw = (CW - gapm * (nm - 1)) / nm
    for i, m in enumerate(methods):
        x = MX + i * (mw + gapm)
        rect(slide, x, my, mw, mh, fill=WHITE, line=LINE, rounded=True, radius=0.06)
        rect(slide, x + 0.21, my + 0.20, 0.38, 0.045, fill=AMBER)
        text(slide, x + 0.21, my + 0.35, mw - 0.42, 0.34, m.get("title", ""), size=15.2, color=INK, bold=True)
        text(slide, x + 0.21, my + 0.79, mw - 0.42, 0.29, m.get("methods", ""), size=11.6, color=TEAL_DARK, bold=True)
        text(slide, x + 0.21, my + 1.12, mw - 0.42, 0.27, m.get("detail", ""), size=10.3, color=MUTED)
    if s.get("conditions"):
        rect(slide, MX, 5.79, CW, 0.78, fill=MINT_LIGHT, rounded=True, radius=0.12)
        text(slide, MX + 0.26, 5.94, 1.22, 0.27, "性能测试", size=10.2, color=TEAL_DARK, bold=True)
        text(slide, MX + 0.26, 6.22, CW - 0.52, 0.28, s["conditions"], size=13.4, color=INK, bold=True)
    if s.get("footnote"):
        text(slide, MX, 6.62, CW, 0.24, s["footnote"], size=9.0, color=MUTED)


# ---------------------------------------------------------------------------
# Shared original-figure panel (white mat + restrained caption)
# ---------------------------------------------------------------------------
def draw_figure_panel(slide, s, x, y, w, h, ctx, extra_badge=""):
    rect(slide, x, y, w, h, fill=WHITE, line=LINE, lw=0.9, rounded=True, radius=0.045, name="figure-mat")
    title = s.get("figure_title") or "原始证据图"
    text(slide, x + 0.20, y + 0.14, w - 1.35, 0.26, title, size=9.4, color=TEAL_DARK, bold=True)
    ref = s.get("figure_ref") or extra_badge
    if ref:
        pill(slide, x + w - 0.94, y + 0.12, 0.72, 0.29, ref, fill=AMBER_LIGHT, color=AMBER_TEXT, size=9.4)
    path = ctx["work"].replace("\\", "/")
    figure_path = s.get("figure_path")
    if not figure_path:
        text(slide, x + 0.25, y + 0.65, w - 0.5, h - 1.25, "未提供可用原图；本页保留文字证据，不填充替代图片。",
             size=11, color=MUTED, italic=False)
        return None
    abs_path = figure_path if os.path.isabs(str(figure_path)) else os.path.join(path, str(figure_path))
    if not os.path.isfile(abs_path):
        allowed = (ctx.get("inp", {}).get("allowed_figure_dirs") or [ctx["work"], ctx.get("input_dir", "")])
        # Runtime bundles are relocatable: try work/figures, work/_imgs, or a matching basename.
        bn = os.path.basename(str(figure_path))
        for base in [ctx["work"], os.path.join(ctx["work"], "figures"), os.path.join(ctx["work"], "_imgs")]:
            for cand in (os.path.join(base, bn), os.path.join(base, os.path.splitext(bn)[0] + ".png")):
                if os.path.isfile(cand):
                    abs_path = cand
                    break
            if os.path.isfile(abs_path):
                break
    if not os.path.isfile(abs_path):
        text(slide, x + 0.25, y + 0.68, w - 0.5, h - 1.25, "原图文件未随材料提供；本页不编造图像，相关数值仍来自原文。",
             size=11, color=MUTED)
        return None
    # Reserve caption zone so the figure can never cover its evidence label.
    cap = s.get("figure_caption") or ""
    cap_h = 0.56 if len(str(cap)) < 54 else 0.76
    cap_y = y + h - cap_h - 0.06
    img_top = y + 0.48
    img_h = max(0.6, cap_y - img_top - 0.04)
    pic, box = add_picture_contain(slide, abs_path, x + 0.16, img_top, w - 0.32, img_h,
                                   name=f"source-figure-{s.get('figure_ref', '')}")
    if cap:
        text(slide, x + 0.19, cap_y, w - 0.38, cap_h - 0.02, cap, size=8.7, color="465D5C", line_spacing=1.08)
    return pic


# ---------------------------------------------------------------------------
# Evidence bento
# ---------------------------------------------------------------------------
def draw_evidence_bento(slide, s, ctx):
    metrics = s.get("metrics") or []
    gx, gy = 0.17, 0.15
    cw, ch = 2.82, 1.88
    styles = [
        (TEAL_DARK, MINT, "F7F4EC", "B8D5D0"),
        (MINT_LIGHT, TEAL_DARK, INK, "335051"),
        (WHITE, TEAL_DARK, INK, MUTED),
        (AMBER_LIGHT, AMBER_TEXT, INK, "4A5653"),
    ]
    for i, m in enumerate(metrics[:4]):
        x = MX + (i % 2) * (cw + gx)
        y = 1.68 + (i // 2) * (ch + gy)
        tone = str(m.get("tone") or "").lower()
        if tone == "dark":
            st = styles[0]
        elif tone == "mint":
            st = styles[1]
        elif tone == "amber":
            st = styles[3]
        else:
            st = styles[i % 4]
        bg, value_col, label_col, detail_col = st
        rect(slide, x, y, cw, ch, fill=bg, line=(None if bg in (TEAL_DARK, TEAL, AMBER) else LINE), rounded=True, radius=0.065)
        # small corner index
        text(slide, x + cw - 0.55, y + 0.15, 0.36, 0.22, f"{i+1:02d}", size=9, color=value_col, bold=True, align=PP_ALIGN.RIGHT)
        val = str(m.get("value", ""))
        fs = 31 if len(val) <= 9 else 25 if len(val) <= 13 else 21 if len(val) <= 18 else 18
        if any(ch in val for ch in ("→", "↑", "↓", "±")):
            fs = min(fs, 22)
        text(slide, x + 0.21, y + 0.22, cw - 0.70, 0.58, val, size=fs, color=value_col, bold=True, line_spacing=0.96)
        text(slide, x + 0.21, y + 0.88, cw - 0.40, 0.32, m.get("label", ""), size=12.0, color=label_col, bold=True)
        text(slide, x + 0.21, y + 1.28, cw - 0.40, 0.50, m.get("detail", ""), size=9.9, color=detail_col, line_spacing=1.10)
    draw_figure_panel(slide, s, 6.70, 1.66, 6.00, 4.72, ctx)
    if s.get("footnote"):
        rect(slide, MX, 5.89, 5.82, 0.52, fill=AMBER_LIGHT, rounded=True, radius=0.16)
        rect(slide, MX + 0.18, 6.03, 0.05, 0.23, fill=AMBER)
        text(slide, MX + 0.34, 5.985, 5.31, 0.35, s["footnote"], size=10.4, color=AMBER_TEXT, bold=True, line_spacing=1.05)


# ---------------------------------------------------------------------------
# Signal dashboard (stacked indicator rows)
# ---------------------------------------------------------------------------
def draw_signal_dashboard(slide, s, ctx):
    metrics = s.get("metrics") or []
    row_h, gap, yy = 0.75, 0.105, 1.69
    lw = 5.82
    tones = [
        (TEAL_DARK, MINT, "F7F4EC", "B8D5D0"),
        (WHITE, TEAL_DARK, INK, MUTED),
        (WHITE, AMBER_TEXT, INK, MUTED),
        (AMBER_LIGHT, AMBER_TEXT, INK, "4A5653"),
    ]
    for i, m in enumerate(metrics[:4]):
        y = yy + i * (row_h + gap)
        tone = str(m.get("tone") or "").lower()
        if tone == "dark": st = tones[0]
        elif tone == "amber": st = tones[3]
        elif tone == "mint": st = (MINT_LIGHT, TEAL_DARK, TEAL_DARK, "335051")
        else: st = tones[1] if i != 2 else tones[2]
        bg, vc, lc, dc = st
        rect(slide, MX, y, lw, row_h, fill=bg, line=(None if bg in (TEAL_DARK, AMBER) else LINE), rounded=True, radius=0.10)
        rect(slide, MX + 0.10, y + 0.16, 0.055, row_h - 0.32, fill=(AMBER if bg == TEAL_DARK else (TEAL if bg in (WHITE, AMBER_LIGHT) else TEAL_DARK)))
        val = str(m.get("value", ""))
        fs = 25 if len(val) <= 7 else 21 if len(val) <= 11 else 17.5 if len(val) <= 16 else 15
        text(slide, MX + 0.28, y + 0.09, 2.08, 0.54, val, size=fs, color=vc, bold=True, anchor=MSO_ANCHOR.MIDDLE, line_spacing=0.95)
        text(slide, MX + 2.42, y + 0.115, lw - 2.61, 0.25, m.get("label", ""), size=11.4, color=lc, bold=True)
        text(slide, MX + 2.42, y + 0.39, lw - 2.61, 0.25, m.get("detail", ""), size=9.4, color=dc, line_spacing=1.0)
    if s.get("takeaway"):
        ty = yy + 4 * (row_h + gap) + 0.035
        rect(slide, MX, ty, lw, 6.39 - ty, fill=DARK, rounded=True, radius=0.065)
        rect(slide, MX + 0.20, ty + 0.18, 0.06, 0.36, fill=AMBER)
        text(slide, MX + 0.38, ty + 0.105, lw - 0.56, 0.22, s.get("takeaway_label", "结论 / SO WHAT"), size=8.8, color=MINT, bold=True)
        text(slide, MX + 0.38, ty + 0.365, lw - 0.54, 0.50, s["takeaway"], size=13.5, color=WHITE, bold=True, line_spacing=1.06)
    draw_figure_panel(slide, s, 6.70, 1.66, 6.00, 4.73, ctx)


# ---------------------------------------------------------------------------
# Native performance chart + hero readout
# ---------------------------------------------------------------------------
def draw_performance_bar(slide, s, ctx):
    from pptx.chart.data import CategoryChartData
    from pptx.enum.chart import XL_CHART_TYPE, XL_LABEL_POSITION, XL_LEGEND_POSITION
    # Hero panel
    hx, hy, hw, hh = MX, 1.67, 3.57, 3.30
    rect(slide, hx, hy, hw, hh, fill=TEAL_DARK, rounded=True, radius=0.055, name="hero-readout")
    text(slide, hx + 0.26, hy + 0.21, hw - 0.52, 0.25, s.get("hero_title", "核心读数"), size=9.6, color=MINT, bold=True)
    hero = list(s.get("hero") or [])
    if not hero:
        hero = [{"value": "", "label": ""}]
    h0 = hero[0]
    val = str(h0.get("value", ""))
    text(slide, hx + 0.25, hy + 0.57, hw - 0.50, 0.88, val, size=(55 if len(val) <= 6 else 45 if len(val) <= 10 else 33),
         color=MINT, bold=True, line_spacing=0.88)
    if h0.get("unit"):
        text(slide, hx + 0.26, hy + 1.45, hw - 0.52, 0.29, h0["unit"], size=15.0, color=WHITE, bold=True)
    text(slide, hx + 0.26, hy + 1.79, hw - 0.52, 0.42, h0.get("label", ""), size=10.8, color="B8D5D0", bold=False)
    line(slide, hx + 0.26, hy + 2.23, hx + hw - 0.26, hy + 2.23, color="2D5C5F", width=0.9)
    for j, h in enumerate(hero[1:3]):
        xx = hx + 0.26 + j * (hw - 0.52) / 2
        cw = (hw - 0.52) / 2 - 0.1
        text(slide, xx, hy + 2.39, cw, 0.40, str(h.get("value", "")), size=25 if len(str(h.get("value", ""))) <= 8 else 19,
             color=(AMBER_LIGHT if j == 0 else WHITE), bold=True)
        text(slide, xx, hy + 2.82, cw, 0.34, h.get("label", ""), size=9.4, color="B8D5D0", line_spacing=1.0)
    # Native data panel
    cx, cy, cw, ch = 4.43, 1.69, 8.27, 3.29
    rect(slide, cx, cy, cw, ch, fill=WHITE, line=LINE, lw=0.9, rounded=True, radius=0.045)
    text(slide, cx + 0.23, cy + 0.15, cw - 1.27, 0.28, s.get("chart_title", "原始数据重绘"), size=10.0, color=TEAL_DARK, bold=True)
    if s.get("figure_ref"):
        pill(slide, cx + cw - 0.93, cy + 0.12, 0.71, 0.28, s["figure_ref"], fill=AMBER_LIGHT, color=AMBER_TEXT, size=9.2)
    series = s.get("series") or [{"name": "系列A", "color": TEAL}, {"name": "系列B", "color": AMBER}]
    groups = s.get("groups") or []
    cd = CategoryChartData()
    cats = []
    for g in groups:
        lab = str(g.get("label", ""))
        if g.get("selectivity") not in (None, ""):
            lab += f"\n选择性 {g.get('selectivity')}"
        cats.append(lab)
    cd.categories = cats
    for j, se in enumerate(series):
        cd.add_series(str(se.get("name", f"S{j+1}")), [g.get("values", [0, 0])[j] for g in groups])
    chart = slide.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(cx + 0.12), Inches(cy + 0.46),
                                   Inches(cw - 0.24), Inches(ch - 0.54), cd).chart
    slide.shapes[-1].name = "native-data-chart"
    chart.has_title = False
    chart.has_legend = True
    chart.legend.position = XL_LEGEND_POSITION.BOTTOM
    chart.legend.include_in_layout = False
    chart.legend.font.size = Pt(10.0)
    chart.legend.font.name = LATIN
    chart.legend.font.color.rgb = rgb(INK)
    plot = chart.plots[0]
    plot.gap_width = 88
    plot.overlap = -8
    plot.has_data_labels = True
    dl = plot.data_labels
    dl.show_value = True
    dl.show_series_name = False
    dl.show_category_name = False
    dl.position = XL_LABEL_POSITION.OUTSIDE_END
    dl.font.size = Pt(9.3)
    dl.font.bold = True
    dl.font.name = LATIN
    dl.font.color.rgb = rgb(INK)
    dl.number_format = "General"
    for j, se in enumerate(series):
        ser = chart.series[j]
        ser.format.fill.solid()
        ser.format.fill.fore_color.rgb = rgb(se.get("color", TEAL if j == 0 else AMBER))
        try:
            ser.format.line.fill.background()
        except Exception:
            pass
    try:
        chart.font.name = LATIN
        chart.font.size = Pt(10.0)
        chart.font.color.rgb = rgb(INK)
    except Exception:
        pass
    va = chart.value_axis
    va.visible = True
    va.has_major_gridlines = True
    va.major_gridlines.format.line.color.rgb = rgb("E6ECE8")
    va.major_gridlines.format.line.width = Pt(0.7)
    va.tick_labels.font.size = Pt(8.0)
    va.tick_labels.font.name = LATIN
    va.tick_labels.font.color.rgb = rgb(MUTED)
    vals = [float(v) for g in groups for v in g.get("values", []) if isinstance(v, (int, float))]
    if vals:
        va.minimum_scale = 0
        va.maximum_scale = max(vals) * 1.26
    va.has_title = False
    ca = chart.category_axis
    ca.tick_labels.font.size = Pt(9.2)
    ca.tick_labels.font.name = LATIN
    ca.tick_labels.font.color.rgb = rgb(INK)
    ca.format.line.color.rgb = rgb("B9C7C0")
    # Footnote / control band
    if s.get("footnote"):
        fy, fh = 5.21, 1.04
        rect(slide, MX, fy, CW, fh, fill=AMBER_LIGHT, rounded=True, radius=0.08)
        rect(slide, MX + 0.24, fy + 0.22, 0.07, 0.60, fill=AMBER)
        text(slide, MX + 0.47, fy + 0.15, 2.0, 0.24, s.get("footnote_label", "对照事实"), size=9.2, color=AMBER_TEXT, bold=True)
        text(slide, MX + 0.47, fy + 0.42, CW - 0.74, 0.48, s["footnote"], size=14.3, color=INK, bold=True, line_spacing=1.08)


# ---------------------------------------------------------------------------
# Mechanism board
# ---------------------------------------------------------------------------
def draw_mechanism_board(slide, s, ctx):
    lx, lw = MX, 5.91
    metrics = s.get("metrics") or []
    mw = (lw - 0.17) / 2
    for i, m in enumerate(metrics[:2]):
        x = lx + i * (mw + 0.17)
        bg = TEAL_DARK if i == 0 else AMBER_LIGHT
        vc = MINT if i == 0 else AMBER_TEXT
        lc = WHITE if i == 0 else INK
        dc = "B8D5D0" if i == 0 else "4A5653"
        rect(slide, x, 1.68, mw, 1.45, fill=bg, rounded=True, radius=0.07)
        text(slide, x + 0.19, 1.85, mw - 0.38, 0.45, str(m.get("value", "")), size=26 if len(str(m.get("value", ""))) <= 12 else 21, color=vc, bold=True)
        text(slide, x + 0.19, 2.39, mw - 0.38, 0.27, m.get("label", ""), size=11.1, color=lc, bold=True)
        text(slide, x + 0.19, 2.70, mw - 0.38, 0.25, m.get("detail", ""), size=9.3, color=dc)
    # Intermediate chain
    cy, ch = 3.31, 1.52
    rect(slide, lx, cy, lw, ch, fill=WHITE, line=LINE, rounded=True, radius=0.065)
    text(slide, lx + 0.19, cy + 0.13, lw - 0.38, 0.23, s.get("chain_title", "捕获的 C₁ 中间体"), size=9.5, color=TEAL_DARK, bold=True)
    chain = s.get("chain") or []
    nc = max(1, len(chain))
    gapc = 0.26
    tilew = (lw - 0.38 - gapc * (nc - 1)) / nc
    for i, chd in enumerate(chain):
        tx = lx + 0.19 + i * (tilew + gapc)
        ty = cy + 0.48
        bg = [MINT_LIGHT, "#EAF1F4", AMBER_LIGHT][i % 3]
        rect(slide, tx, ty, tilew, 0.86, fill=bg, rounded=True, radius=0.10)
        text(slide, tx + 0.05, ty + 0.13, tilew - 0.10, 0.34, chd.get("label", ""), size=17.0, color=INK, bold=True, align=PP_ALIGN.CENTER)
        text(slide, tx + 0.05, ty + 0.52, tilew - 0.10, 0.25, chd.get("detail", ""), size=10.1, color=MUTED, bold=True, align=PP_ALIGN.CENTER)
        if i < nc - 1:
            ax = tx + tilew + 0.055
            tri = slide.shapes.add_shape(MSO_SHAPE.CHEVRON, Inches(ax), Inches(ty + 0.36), Inches(0.14), Inches(0.16))
            tri.fill.solid(); tri.fill.fore_color.rgb = rgb(TEAL); _no_line(tri)
    # Native horizontal energy bars
    rx, ry, rw, rh = 6.70, 1.68, 6.00, 3.15
    rect(slide, rx, ry, rw, rh, fill=WHITE, line=LINE, rounded=True, radius=0.045)
    text(slide, rx + 0.23, ry + 0.16, rw - 1.12, 0.27, s.get("bars_title", "能垒 / 脱附代价（eV）"), size=10.0, color=TEAL_DARK, bold=True)
    if s.get("figure_ref"):
        pill(slide, rx + rw - 0.91, ry + 0.12, 0.69, 0.28, s["figure_ref"], fill=AMBER_LIGHT, color=AMBER_TEXT, size=9.0)
    bars = s.get("bars") or []
    maxv = max([float(b.get("value", 0)) for b in bars] + [1.0]) * 1.08
    colmap = {"teal": TEAL, "amber": AMBER, "muted": "8FA7A2", "mint": TEAL}
    for i, b in enumerate(bars[:3]):
        yy = ry + 0.57 + i * 0.79
        val = float(b.get("value", 0))
        label = str(b.get("label", ""))
        text(slide, rx + 0.23, yy, rw - 1.36, 0.30, label, size=11.0, color=INK, bold=True)
        text(slide, rx + rw - 1.17, yy - 0.025, 0.94, 0.34, f"{b.get('value', '')} {b.get('unit', 'eV')}", size=13.4, color=colmap.get(str(b.get("tone", "teal")), TEAL), bold=True, align=PP_ALIGN.RIGHT)
        rect(slide, rx + 0.23, yy + 0.36, rw - 0.46, 0.145, fill="E7ECE8", rounded=True, radius=0.45)
        fill = colmap.get(str(b.get("tone", "teal")), TEAL)
        bw = max(0.10, (rw - 0.46) * val / maxv)
        rect(slide, rx + 0.23, yy + 0.36, bw, 0.145, fill=fill, rounded=True, radius=0.45)
    if s.get("takeaway"):
        ty = 5.07
        rect(slide, MX, ty, CW, 0.87, fill=DARK, rounded=True, radius=0.075)
        rect(slide, MX + 0.23, ty + 0.20, 0.065, 0.46, fill=AMBER)
        text(slide, MX + 0.43, ty + 0.14, CW - 0.70, 0.23, s.get("takeaway_label", "机理结论 / WHY IT MATTERS"), size=8.8, color=MINT, bold=True)
        text(slide, MX + 0.43, ty + 0.40, CW - 0.70, 0.35, s["takeaway"], size=15.4, color=WHITE, bold=True)
    if s.get("footnote"):
        text(slide, MX, 6.16, CW, 0.52, s["footnote"], size=9.1, color=MUTED, line_spacing=1.08)


# ---------------------------------------------------------------------------
# Stability cycle + isotope card
# ---------------------------------------------------------------------------
def draw_stability_cycle(slide, s, ctx):
    hero = list(s.get("hero") or [{"value": "", "label": ""}])
    h0 = hero[0]
    rect(slide, MX, 1.67, 3.32, 2.32, fill=TEAL_DARK, rounded=True, radius=0.06)
    text(slide, MX + 0.24, 1.86, 0.34, 0.24, "01", size=9.2, color=AMBER_LIGHT, bold=True)
    text(slide, MX + 0.24, 2.15, 2.82, 0.86, str(h0.get("value", "")), size=49 if len(str(h0.get("value", ""))) <= 6 else 38, color=MINT, bold=True, line_spacing=0.86)
    text(slide, MX + 0.24, 3.05, 2.84, 0.30, h0.get("label", ""), size=12.4, color=WHITE, bold=True)
    text(slide, MX + 0.24, 3.43, 2.84, 0.34, h0.get("detail", ""), size=9.8, color="B8D5D0", line_spacing=1.05)
    # checks card
    checks = s.get("checks") or []
    sky = 4.15
    rect(slide, MX, sky, 3.32, max(1.26, 5.61 - sky), fill=WHITE, line=LINE, rounded=True, radius=0.06)
    text(slide, MX + 0.20, sky + 0.14, 2.94, 0.24, s.get("checks_title", "反应前后 · 稳定性证据"), size=9.4, color=TEAL_DARK, bold=True)
    for i, ck in enumerate(checks[:3]):
        yy = sky + 0.48 + i * 0.30
        oval(slide, MX + 0.21, yy + 0.045, 0.125, 0.125, fill=TEAL)
        text(slide, MX + 0.21, yy + 0.02, 0.125, 0.18, "✓", size=8, color=WHITE, bold=True, align=PP_ALIGN.CENTER, font=LATIN, ea=EA)
        text(slide, MX + 0.41, yy, 2.73, 0.26, str(ck), size=10.2, color=INK, bold=False)
    # line chart panel
    cx, cy, cw, ch = 4.13, 1.67, 4.51, 3.94
    rect(slide, cx, cy, cw, ch, fill=WHITE, line=LINE, rounded=True, radius=0.045)
    text(slide, cx + 0.23, cy + 0.16, cw - 0.46, 0.27, s.get("chart_title", "连续循环 · 相对产率"), size=10.0, color=TEAL_DARK, bold=True)
    if s.get("figure_ref"):
        pill(slide, cx + cw - 0.92, cy + 0.12, 0.70, 0.28, s["figure_ref"], fill=AMBER_LIGHT, color=AMBER_TEXT, size=9.0)
    cycles = s.get("cycles") or []
    if cycles:
        vals = [float(c.get("value", 0)) for c in cycles]
        n = len(cycles)
        x0, x1 = cx + 0.57, cx + cw - 0.33
        y0, y1 = cy + 1.06, cy + 3.12
        vmin = min(vals) - max(3.0, (max(vals) - min(vals)) * 0.35)
        vmax = max(vals) + max(1.5, (max(vals) - min(vals)) * 0.18)
        if vmax - vmin < 1: vmax = vmin + 1
        def yy(v): return y1 - (v - vmin) / (vmax - vmin) * (y1 - y0)
        for t in (vmax - (vmax - vmin) * .15, (vmax + vmin) / 2, vmin + (vmax - vmin) * .12):
            gy = yy(t)
            line(slide, x0 - 0.08, gy, x1, gy, color="E1E8E3", width=0.8)
            # Values are labelled at every point; omit numeric y tick labels to
            # avoid collision with the first data label on compact panels.
        xs = [x0 + i * (x1 - x0) / max(1, n - 1) for i in range(n)]
        for i in range(n - 1):
            line(slide, xs[i], yy(vals[i]), xs[i + 1], yy(vals[i + 1]), color=TEAL, width=3.0)
        for i, (xx, v) in enumerate(zip(xs, vals)):
            oval(slide, xx - 0.073, yy(v) - 0.073, 0.146, 0.146, fill=AMBER, line=WHITE, lw=1.2)
            text(slide, xx - 0.36, yy(v) - 0.43, 0.72, 0.29, f"{v:g}%", size=12.3, color=INK, bold=True, align=PP_ALIGN.CENTER)
            lab = str(cycles[i].get("label", f"{i+1}"))
            text(slide, xx - 0.42, y1 + 0.17, 0.84, 0.28, lab, size=9.3, color=MUTED, bold=True, align=PP_ALIGN.CENTER)
        text(slide, cx + 0.23, cy + ch - 0.33, cw - 0.46, 0.23, s.get("cycle_note", "纵轴：相对初始 CH₄ 产率（%）"), size=8.2, color=MUTED)
    # isotope dark card
    ix, iy, iw, ih = 8.85, 1.67, 3.85, 3.94
    iso = s.get("isotope") or {}
    rect(slide, ix, iy, iw, ih, fill=DARK, rounded=True, radius=0.06)
    # symbolic carbon dot: isotope tag
    oval(slide, ix + 0.24, iy + 0.24, 0.46, 0.46, fill=MINT)
    text(slide, ix + 0.24, iy + 0.24, 0.46, 0.46, "¹³C", size=10.5, color=DARK, bold=True, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)
    text(slide, ix + 0.85, iy + 0.225, iw - 1.05, 0.35, iso.get("title", "同位素标记 · 碳源追踪"), size=15.2, color=WHITE, bold=True)
    text(slide, ix + 0.85, iy + 0.63, iw - 1.05, 0.28, iso.get("source", ""), size=9.8, color="9CC4BF")
    line(slide, ix + 0.24, iy + 1.11, ix + iw - 0.24, iy + 1.11, color="2D5C5F", width=0.9)
    text(slide, ix + 0.24, iy + 1.28, iw - 0.48, 0.24, iso.get("products_label", "产物检测"), size=9.0, color=AMBER_LIGHT, bold=True)
    prods = iso.get("products") or []
    for i, pr in enumerate(prods[:3]):
        yy = iy + 1.62 + i * 0.50
        rect(slide, ix + 0.24, yy, iw - 0.48, 0.38, fill=DARK_CARD, rounded=True, radius=0.18)
        oval(slide, ix + 0.39, yy + 0.14, 0.10, 0.10, fill=AMBER)
        text(slide, ix + 0.61, yy + 0.045, iw - 1.02, 0.29, str(pr), size=12.0, color=WHITE, bold=True)
    if iso.get("conclusion"):
        text(slide, ix + 0.24, iy + ih - 0.79, iw - 0.48, 0.54, iso["conclusion"], size=11.0, color=MINT, bold=True, line_spacing=1.08)
    if s.get("footnote"):
        rect(slide, MX, 5.79, CW, 0.59, fill=MINT_LIGHT, rounded=True, radius=0.15)
        text(slide, MX + 0.23, 5.895, CW - 0.46, 0.38, s["footnote"], size=11.2, color=INK, bold=True, anchor=MSO_ANCHOR.MIDDLE)


# ---------------------------------------------------------------------------
# Boundary cards (2x2)
# ---------------------------------------------------------------------------
def draw_boundary_cards(slide, s, ctx):
    cards = s.get("cards") or []
    gx, gy = 0.22, 0.19
    cw, ch = (CW - gx) / 2, 2.12
    for i, c in enumerate(cards[:4]):
        col, row = i % 2, i // 2
        x, y = MX + col * (cw + gx), 1.68 + row * (ch + gy)
        dark = i == 3
        bg = DARK if dark else (WHITE if i != 1 else "FFFCF6")
        title_c = WHITE if dark else INK
        body_c = "C9E2DD" if dark else "344E50"
        accent = [AMBER, TEAL, AMBER, MINT][i]
        tagcol = MINT if dark else (AMBER_TEXT if i in (0, 2) else TEAL_DARK)
        rect(slide, x, y, cw, ch, fill=bg, line=None if dark else LINE, rounded=True, radius=0.055)
        rect(slide, x + 0.23, y + 0.22, 0.055, 0.99 if dark else 0.82, fill=accent)
        text(slide, x + 0.45, y + 0.20, 1.85, 0.25, str(c.get("tag", f"0{i+1}")), size=10.0, color=tagcol, bold=True)
        text(slide, x + 2.25, y + 0.20, cw - 2.50, 0.24, str(c.get("evidence", "")), size=9.2, color=(MINT if dark else MUTED), bold=(not dark), align=PP_ALIGN.RIGHT)
        text(slide, x + 0.45, y + 0.58, cw - 0.70, 0.47, c.get("title", ""), size=20.2, color=title_c, bold=True)
        text(slide, x + 0.45, y + 1.20, cw - 0.70, 0.75, c.get("detail", ""), size=13.0, color=body_c, line_spacing=1.13)
    if s.get("lens"):
        text(slide, MX, 6.33, CW, 0.29, s["lens"], size=11.2, color=TEAL_DARK, bold=True)


# ---------------------------------------------------------------------------
# Closing (dark editorial synthesis)
# ---------------------------------------------------------------------------
def draw_closing(slide, s, ctx):
    text(slide, MX, 0.36, 8.0, 0.27, s.get("eyebrow", "CONCLUSION / 结论"), size=10.5, color=MINT, bold=True)
    rect(slide, 11.73, 0.31, 0.97, 0.42, fill=DARK_CARD, rounded=True, radius=0.22)
    text(slide, 11.73, 0.31, 0.97, 0.42, "Q9", size=10.2, color=AMBER_LIGHT, bold=True, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)
    lines = s.get("title_lines") or [s.get("title", "")]
    y = 0.91
    for i, ln in enumerate(lines):
        last = i == len(lines) - 1
        text(slide, MX, y, CW, 0.72 if not last else 0.88, str(ln), size=(28 if not last else 36), color=(WHITE if not last else MINT), bold=True, line_spacing=0.95)
        y += 0.59 if not last else 0.82
    pillars = s.get("pillars") or []
    n = max(1, len(pillars))
    gap = 0.23
    cw = (CW - gap * (n - 1)) / n
    py, ph = 2.98, 1.80
    accents = [MINT, AMBER, "78CBE5", MINT]
    for i, p in enumerate(pillars):
        x = MX + i * (cw + gap)
        rect(slide, x, py, cw, ph, fill=DARK_CARD, line="21494D", rounded=True, radius=0.065)
        rect(slide, x + 0.23, py + 0.21, 0.38, 0.055, fill=accents[i % len(accents)])
        text(slide, x + 0.23, py + 0.38, cw - 0.46, 0.26, p.get("label", ""), size=10.0, color=accents[i % len(accents)], bold=True)
        title = str(p.get("title", ""))
        text(slide, x + 0.23, py + 0.68, cw - 0.46, 0.48, title, size=22 if len(title) <= 14 else 18.5, color=WHITE, bold=True)
        text(slide, x + 0.23, py + 1.23, cw - 0.46, 0.42, p.get("detail", ""), size=10.3, color="B8D5D0", line_spacing=1.08)
    if s.get("next"):
        ny, nh = 5.03, 0.92
        rect(slide, MX, ny, CW, nh, fill=AMBER, rounded=True, radius=0.09)
        oval(slide, MX + 0.27, ny + 0.21, 0.50, 0.50, fill=DARK)
        text(slide, MX + 0.27, ny + 0.21, 0.50, 0.50, "→", size=17, color=AMBER_LIGHT, bold=True, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)
        text(slide, MX + 0.97, ny + 0.125, 2.10, 0.23, s.get("next_label", "下一步 / OUTLOOK"), size=9.3, color="553303", bold=True)
        text(slide, MX + 0.97, ny + 0.385, CW - 1.25, 0.37, s["next"], size=15.2, color=DARK, bold=True)
    text(slide, MX, 6.92, 8.0, 0.22, s.get("footer", "Q9 EDITORIAL  ·  EVIDENCE-DRIVEN ACADEMIC PRESENTATION"), size=8.3, color="7FA5A2")
    text(slide, 10.50, 6.92, 2.2, 0.22, s.get("footer_right", "THANK YOU · Q&A"), size=8.3, color=MINT, bold=True, align=PP_ALIGN.RIGHT)


def special_note_cover(s):
    if s.get("archetype") == "cover":
        return "开场用一句话亮出中心论点；报出研究对象、策略和主要结果，不急着铺陈领域背景。"
    if s.get("archetype") == "closing":
        return "收束时沿结构—性能—机理三支柱各回扣一条证据，最后指出下一步最值得做的验证。"
    return ""


ARCH_LABEL = {
    "cover": "OPENING / 核心论点",
    "problem_cards": "01 / 问题景观",
    "process_route": "02 / 研究设计",
    "experiment_design": "03 / 对照与证据链",
    "evidence_bento": "04 / 结构证据",
    "signal_dashboard": "05 / 光物理证据",
    "performance_bar": "06 / 性能突破",
    "mechanism_board": "07 / 机理主线",
    "stability_cycle": "08 / 稳定性与碳源",
    "boundary_cards": "09 / 证据边界",
    "closing": "CONCLUSION / 结论",
}

DRAWERS = {
    "cover": draw_cover,
    "problem_cards": draw_problem_cards,
    "process_route": draw_process_route,
    "experiment_design": draw_experiment_design,
    "evidence_bento": draw_evidence_bento,
    "signal_dashboard": draw_signal_dashboard,
    "performance_bar": draw_performance_bar,
    "mechanism_board": draw_mechanism_board,
    "stability_cycle": draw_stability_cycle,
    "boundary_cards": draw_boundary_cards,
    "closing": draw_closing,
}


def _native_metrics(slide):
    text_chars, fonts = 0, []
    for sh in slide.shapes:
        if getattr(sh, "has_text_frame", False) and sh.has_text_frame:
            for p in sh.text_frame.paragraphs:
                for r in p.runs:
                    text_chars += len(r.text)
                    if r.font.size is not None:
                        fonts.append(float(r.font.size.pt))
    return {"shape_count": len(slide.shapes),
            "text_chars": text_chars,
            "min_text_pt": min(fonts) if fonts else None,
            "max_text_pt": max(fonts) if fonts else None,
            "has_chart": any(getattr(sh, "has_chart", False) for sh in slide.shapes),
            "picture_count": sum(1 for sh in slide.shapes if sh.shape_type == 13)}


def main():
    ap = argparse.ArgumentParser(description="Q9 v4 editorial compiler")
    ap.add_argument("--spec", default="work/editorial_spec.json")
    ap.add_argument("--work", default="work")
    ap.add_argument("--out", default="output/deck.pptx")
    ap.add_argument("--report", default="work/build_report.json")
    a = ap.parse_args()
    work = os.path.abspath(a.work)
    spec = json.load(open(a.spec, encoding="utf-8"))
    inp = {}
    for fn in ("01_inputs.json",):
        try:
            inp = json.load(open(os.path.join(work, fn), encoding="utf-8"))
        except Exception:
            pass
    ctx = {"work": work, "inp": inp}
    slidespec = spec.get("slides") or []
    if not slidespec:
        raise SystemExit("[build_editorial] empty slides spec")
    prs = Presentation()
    prs.slide_width = Inches(SW)
    prs.slide_height = Inches(SH)
    # Remove any inherited bullet artefacts from the default template's notes master? No:
    # all foreground objects are explicit, theme defaults do not add visible placeholders.
    total = len(slidespec)
    report_slides, warnings = [], []
    for idx, ss in enumerate(slidespec, 1):
        s = dict(ss.get("story") or {})
        a_type = ss.get("archetype") or s.get("archetype")
        if a_type not in DRAWERS:
            raise SystemExit(f"[build_editorial] unsupported archetype on slide {idx}: {a_type}")
        s["_label"] = ARCH_LABEL.get(a_type, "")
        dark = a_type in ("cover", "closing")
        slide = page_base(prs, s, idx, total, dark=dark)
        DRAWERS[a_type](slide, s, ctx)
        notes_text = str(s.get("notes") or ss.get("notes") or "").strip()
        if not notes_text:
            notes_text = special_note_cover(s) or "本页证据见页面图注与证据映射。"
        slide.notes_slide.notes_text_frame.text = notes_text
        nm = _native_metrics(slide)
        report_slides.append({"slide": idx, "role": ss.get("role", ""), "archetype": a_type,
                              "layout": f"v4 editorial / {a_type}",
                              "title": ss.get("title") or s.get("title") or "",
                              "text_chars": nm["text_chars"], "shape_count": nm["shape_count"],
                              "picture_count": nm["picture_count"], "has_native_chart": nm["has_chart"],
                              "notes_chars": len(notes_text), "min_text_pt": nm["min_text_pt"],
                              "max_text_pt": nm["max_text_pt"]})
    out = os.path.abspath(a.out)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    prs.save(out)
    import hashlib
    sha = hashlib.sha256(open(out, "rb").read()).hexdigest()
    report = {
        "deck": out, "sha256": sha, "bytes": os.path.getsize(out),
        "slide_count": len(prs.slides), "notes_count": sum(1 for sl in prs.slides if sl.has_notes_slide and sl.notes_slide.notes_text_frame.text.strip()),
        "parse_valid": True, "parse_error": "", "template": "v4-native-editorial (no external template dependency)",
        "inherits": {"note": "v4 deliberately uses an art-directed native editorial system; it does not inherit the v3 plain single-column look."},
        "slides": report_slides,
        "layout_mapping": {f"v4:{k}": f"v4 editorial / {k}" for k in ARCH_LABEL},
        "warnings": warnings, "generated_at": datetime.now().astimezone().replace(microsecond=0).isoformat(),
        "status": "success", "native_chart_slides": [x["slide"] for x in report_slides if x["has_native_chart"]],
        "picture_slides": [x["slide"] for x in report_slides if x["picture_count"]],
        "engine": "q9-editorial-compiler-v4",
    }
    os.makedirs(os.path.dirname(os.path.abspath(a.report)), exist_ok=True)
    with open(a.report, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(f"[build_editorial] {out}: slides={len(prs.slides)} notes={report['notes_count']} "
          f"native_charts={report['native_chart_slides']} pictures={report['picture_slides']} sha256={sha[:12]}")


if __name__ == "__main__":
    main()
