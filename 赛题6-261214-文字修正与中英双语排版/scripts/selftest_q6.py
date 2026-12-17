#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Offline self-test for the Q6 skill scripts on synthetic SVG fixtures.

It does NOT call any model or the platform; it checks that the deterministic SVG
path behaves on shapes the single bundled example does not cover:
  1. several labels living in separate <text> nodes (positions must be kept),
  2. English-only output with a case-only scientific correction (mg/l -> mg/L),
  3. Chinese-only output (no English leaked in),
  4. long bilingual label in a narrow, short box (wrap + font shrink + overflow flag),
  5. a label absent from the figure (must be appended, not dropped),
  6. idempotency: running the fixer on its own output must not duplicate text.

Usage:  python selftest_q6.py [--keep]
Exit code 0 = all cases passed.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable or "python"

FRAME = '<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="none" stroke="#333" stroke-width="1"/>'
BG = '<rect x="0" y="0" width="{w}" height="{h}" fill="#ffffff"/>'
SHAPES = ('<circle cx="150" cy="180" r="30" fill="#4C78A8"/>'
          '<rect x="250" y="150" width="50" height="50" fill="#F58518"/>')


def svg(body: str, w: int, h: int) -> str:
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">'
            + BG.format(w=w, h=h) + body + "</svg>")


def run(script: str, *args: str) -> str:
    p = subprocess.run([PY, os.path.join(HERE, script), *args], capture_output=True, text=True, encoding="utf-8")
    if p.returncode != 0:
        raise RuntimeError(f"{script} failed: {p.stdout}\n{p.stderr}")
    return p.stdout


def fix_and_verify(work: str, name: str, figure_svg: str, labels: list, lang: str):
    src = os.path.join(work, f"{name}.svg")
    open(src, "w", encoding="utf-8").write(figure_svg)
    labs = os.path.join(work, f"{name}_labels.json")
    json.dump(labels, open(labs, "w", encoding="utf-8"), ensure_ascii=False)
    out = os.path.join(work, f"{name}_out.svg")
    plan = os.path.join(work, f"{name}_plan.json")
    run("fix_svg_labels.py", "--input", src, "--labels", labs, "--language", lang,
        "--out", out, "--layout-plan", plan)
    chk = os.path.join(work, f"{name}_check.json")
    rep = os.path.join(work, f"{name}_report.json")
    run("verify_figure.py", "--input", src, "--output", out, "--labels", labs, "--language", lang,
        "--check-out", chk, "--report-out", rep)
    return (out, open(out, encoding="utf-8").read(), json.load(open(plan, encoding="utf-8")),
            json.load(open(chk, encoding="utf-8")), json.load(open(rep, encoding="utf-8")))


def base_checks(report: dict, want_lang: bool) -> list[str]:
    errs = []
    c = report["checks"]
    m = report["metrics"]
    if not c.get("figure_readable"):
        errs.append("figure not readable")
    if m.get("wrong_residue"):
        errs.append(f"wrong residue: {m['wrong_residue']}")
    if m.get("shape_similarity", 1) < 0.99:
        errs.append(f"shape similarity {m.get('shape_similarity')}")
    if m.get("color_similarity", 1) < 0.99:
        errs.append(f"color similarity {m.get('color_similarity')}")
    if want_lang is not None and c.get("language_version") is not want_lang:
        errs.append(f"language expected {want_lang}, got {c.get('language_version')}")
    if c.get("labels_matched") != c.get("labels_total"):
        errs.append(f"labels matched {c.get('labels_matched')}/{c.get('labels_total')}")
    if not c.get("wrong_text_removed"):
        errs.append("wrong_text_removed is False")
    if not c.get("correct_text_present"):
        errs.append("correct_text_present is False")
    return errs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--keep", action="store_true", help="keep the temp working dir")
    a = ap.parse_args()
    work = tempfile.mkdtemp(prefix="q6_selftest_")
    results = []

    def record(name, errs):
        results.append((name, errs))
        print(("PASS " if not errs else "FAIL ") + name + ("" if not errs else " :: " + "; ".join(errs)))

    # 1) multi-node bilingual, non-target text must stay untouched
    fig = svg(FRAME.format(x=40, y=20, w=400, h=270)
              + '<text x="60" y="50" font-family="Arial" font-size="14">Temperture profile</text>'
              + '<text x="60" y="78" font-family="Arial" font-size="14">Absorbance (a.u.)</text>'
              + '<text x="250" y="150" font-family="Arial" font-size="14">conc.</text>'
              + '<text x="60" y="270" font-family="Arial" font-size="14">Samples: 12</text>'
              + SHAPES, 480, 320)
    labs = [{"id": "l1", "wrong": "Temperture", "correct": "Temperature", "zh": "温度"},
            {"id": "l2", "wrong": "conc.", "correct": "Concentration", "zh": "浓度"}]
    out, out_svg, plan, chk, rep = fix_and_verify(work, "multi", fig, labs, "bilingual")
    errs = base_checks(rep, True)
    joined = " | ".join(rep["metrics"]["out_texts"])
    for must in ("Temperature (温度) profile", "Concentration (浓度)", "Absorbance (a.u.)", "Samples: 12"):
        if must not in joined:
            errs.append(f"missing text: {must}")
    if "Temperture" in out_svg:
        errs.append("wrong text still in svg")
    if plan.get("edited_text_nodes") != 2:
        errs.append(f"expected 2 edited text nodes, got {plan.get('edited_text_nodes')}")
    if any(n.get("mode") != "inline" for n in plan.get("nodes", [])):
        errs.append("expected inline mode for nodes with surrounding words")
    record("T1 multi-node bilingual", errs)
    first_svg = out_svg

    # 6) idempotency on T1's own output
    out2, out2_svg, plan2, chk2, rep2 = fix_and_verify(work, "multi_again", first_svg, labs, "bilingual")
    joined2 = " | ".join(rep2["metrics"]["out_texts"])
    errs = base_checks(rep2, True)
    if joined2.count("温度") != 1 or joined2.count("浓度") != 1:
        errs.append(f"duplicated translations after re-run: {joined2}")
    if sorted(rep2["metrics"]["out_texts"]) != sorted(rep["metrics"]["out_texts"]):
        errs.append("second run changed the text")
    record("T6 idempotent re-run", errs)

    # 2) English-only + case-only scientific correction
    fig = svg(FRAME.format(x=30, y=20, w=260, h=160)
              + '<text x="50" y="80" font-family="Arial" font-size="14">Salinity 35 mg/l</text>'
              + SHAPES, 320, 200)
    labs = [{"id": "u1", "wrong": "mg/l", "correct": "mg/L", "zh": "毫克每升"}]
    out, out_svg, plan, chk, rep = fix_and_verify(work, "en", fig, labs, "en")
    errs = base_checks(rep, True)
    if "mg/L" not in out_svg or "mg/l" in out_svg:
        errs.append("mg/l not corrected to mg/L")
    if any("\u4e00" <= ch <= "\u9fff" for ch in " | ".join(rep["metrics"]["out_texts"])):
        errs.append("Chinese leaked into English-only output")
    record("T2 en-only case correction", errs)

    # 3) Chinese-only
    fig = svg(FRAME.format(x=30, y=20, w=260, h=160)
              + '<text x="50" y="80" font-family="Arial" font-size="14">温渡传感器读数</text>', 320, 200)
    labs = [{"id": "z1", "wrong": "温渡", "correct": "温度", "zh": "温度"}]
    out, out_svg, plan, chk, rep = fix_and_verify(work, "zh", fig, labs, "zh")
    errs = base_checks(rep, True)
    if "温度传感器读数" not in " | ".join(rep["metrics"]["out_texts"]):
        errs.append("zh correction not applied")
    record("T3 zh-only", errs)

    # 4) long bilingual label in a narrow, short box -> wrap + shrink + honest overflow flag
    fig = svg(FRAME.format(x=20, y=20, w=280, h=80)
              + '<text x="200" y="70" font-family="Arial" font-size="14">Visc.</text>'
              + '<circle cx="80" cy="70" r="18" fill="#4C78A8"/>', 320, 280)
    labs = [{"id": "v1", "wrong": "Visc.", "correct": "Viscosity", "zh": "黏度系数（修正后的长标签）"}]
    out, out_svg, plan, chk, rep = fix_and_verify(work, "long", fig, labs, "bilingual")
    errs = base_checks(rep, True)
    node = (plan.get("nodes") or [{}])[0]
    if not node.get("wrapped"):
        errs.append("long label was not wrapped")
    if not node.get("font_size_reduced"):
        errs.append("font was not reduced in short box")
    if not node.get("overflow_risk"):
        errs.append("overflow_risk should be True for this extreme box")
    if node.get("final_font_size", 14) < 14 * 0.8 - 1e-6:
        errs.append("font shrank below 0.8x floor")
    record("T4 long bilingual narrow box", errs)

    # 5) label absent from the figure must be appended, never dropped
    fig = svg(FRAME.format(x=30, y=20, w=260, h=160)
              + '<text x="50" y="60" font-family="Arial" font-size="14">Temperture</text>'
              + SHAPES, 320, 200)
    labs = [{"id": "l1", "wrong": "Temperture", "correct": "Temperature", "zh": "温度"},
            {"id": "l2", "wrong": "Frezze", "correct": "Freeze", "zh": "冷冻"}]
    out, out_svg, plan, chk, rep = fix_and_verify(work, "missing", fig, labs, "bilingual")
    errs = base_checks(rep, True)
    if "Freeze (冷冻)" not in " | ".join(rep["metrics"]["out_texts"]):
        errs.append("missing label was not appended")
    if "l2" not in plan.get("unmatched_labels", []):
        errs.append("layout_plan did not record the appended label")
    record("T5 absent label appended", errs)

    failed = [n for n, e in results if e]
    print(f"self-test: {len(results) - len(failed)}/{len(results)} passed")
    if not a.keep:
        shutil.rmtree(work, ignore_errors=True)
    else:
        print("kept:", work)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
