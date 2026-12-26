# -*- coding: utf-8 -*-
"""Q9 v4 editorial audit: inspect the actual PPTX, not the source plan only.

Outputs work/verification.json with a stable summary contract consumed by
finalize_editorial.py. Critical checks cover rebuild integrity, notes, evidence
traceability, native chart data, embedded source figures, and render outputs.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from collections import Counter
from datetime import datetime

from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pptx.util import Emu


def load_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def dump_json(path, value):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(value, fh, ensure_ascii=False, indent=2)


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def shape_texts(slide):
    out = []
    for shape in slide.shapes:
        if getattr(shape, "has_text_frame", False) and shape.text_frame.text.strip():
            out.append(shape.text_frame.text.strip())
    return out


def visible_text(slide):
    return "\n".join(shape_texts(slide))


def bigrams(text):
    compact = re.sub(r"[\s\u3000，。；：、（）()“”\"'·,.;:]+", "", text or "")
    return {compact[i:i + 2] for i in range(max(0, len(compact) - 1))}


def main():
    ap = argparse.ArgumentParser(description="Q9 v4: audit rendered editorial deck")
    ap.add_argument("--deck", required=True)
    ap.add_argument("--spec", required=True)
    ap.add_argument("--work", required=True)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    deck_path = os.path.abspath(args.deck)
    work = os.path.abspath(args.work)
    spec = load_json(args.spec, {}) or {}
    brief_specs = spec.get("slides") or []
    inp = load_json(os.path.join(work, "01_inputs.json"), {}) or {}
    build = load_json(os.path.join(work, "build_report.json"), {}) or {}
    render_log = load_json(os.path.join(work, "render_log.json"), {}) or {}
    editorial_validation = load_json(os.path.join(work, "editorial_validation.json"), {}) or {}
    versions = load_json(os.path.join(work, "version_history.json"), []) or []
    edit_log = load_json(os.path.join(work, "edit_log.json"), []) or []
    figure_map = load_json(os.path.join(work, "figures_map.json"), {}) or {}
    checks = []
    per_slide = []

    def add(cid, ok, critical, detail):
        checks.append({"id": cid, "pass": bool(ok), "critical": bool(critical), "detail": detail})

    prs = None
    open_error = ""
    try:
        prs = Presentation(deck_path)
        actual_sha = sha256_file(deck_path)
    except Exception as exc:  # noqa: BLE001
        actual_sha = ""
        open_error = str(exc)
    add("pptx_opens", prs is not None, True, open_error or f"{len(prs.slides) if prs else 0} slides parsed by python-pptx")
    add("deck_sha_matches_build", bool(actual_sha and actual_sha == build.get("sha256")),
        True, f"actual={actual_sha[:16]} build={str(build.get('sha256', ''))[:16]}")

    if prs is not None:
        n = len(prs.slides)
        add("slide_count_matches_spec", n == len(brief_specs), True, f"pptx={n} spec={len(brief_specs)}")
        limit = (inp.get("constraints") or {}).get("slide_limit")
        add("slide_limit_respected", (not limit) or n <= int(limit), True, f"slides={n} limit={limit}")
        ratio_ok = abs(prs.slide_width / prs.slide_height - 16 / 9) < 0.01
        add("aspect_ratio_16_9", ratio_ok, True, f"{prs.slide_width} x {prs.slide_height} EMU")

        notes_info, notes_missing, notes_short, duplicates = [], [], [], []
        bounds_bad, empty_boxes, placeholder_hits, small_main = [], [], [], []
        evidence_missing, chart_detail = [], []
        picture_mismatch, picture_detail = [], []
        max_sizes = []
        placeholder_re = re.compile(r"TODO|TBD|lorem ipsum|\{\{|\[object|待补|占位符", re.I)
        chart_slides = 0
        for i, slide in enumerate(prs.slides, 1):
            st = (brief_specs[i - 1].get("story") or {}) if i - 1 < len(brief_specs) else {}
            txt = visible_text(slide)
            note = slide.notes_slide.notes_text_frame.text.strip() if slide.has_notes_slide else ""
            notes_info.append({"slide": i, "chars": len(note), "has_notes": bool(note)})
            if not note:
                notes_missing.append(i)
            elif len(note) < 80:
                notes_short.append(i)
            if note and txt:
                a, b = bigrams(txt), bigrams(note)
                overlap = len(a & b) / max(1, len(a | b))
                if overlap > 0.62:
                    duplicates.append({"slide": i, "jaccard": round(overlap, 3)})
            if not str(st.get("evidence") or brief_specs[i - 1].get("evidence") or "").strip():
                evidence_missing.append(i)
            # Bounds: allow tiny tolerance for rounding of right-edge boxes.
            for sh in slide.shapes:
                if sh.left is None or sh.width is None:
                    continue
                if sh.left < -12700 or sh.top < -12700 or sh.left + sh.width > prs.slide_width + 12700 or sh.top + sh.height > prs.slide_height + 12700:
                    bounds_bad.append({"slide": i, "shape": sh.name})
                if sh.shape_type == MSO_SHAPE_TYPE.TEXT_BOX and getattr(sh, "has_text_frame", False) and not sh.text_frame.text.strip():
                    empty_boxes.append({"slide": i, "shape": sh.name})
            if placeholder_re.search(txt + "\n" + note):
                placeholder_hits.append(i)
            sizes = []
            for sh in slide.shapes:
                if not getattr(sh, "has_text_frame", False):
                    continue
                for p in sh.text_frame.paragraphs:
                    for r in p.runs:
                        if r.text.strip() and r.font.size:
                            sizes.append(float(r.font.size.pt))
            max_sizes.append(max(sizes or [0]))
            if i > 1 and max(sizes or [0]) < 22:
                small_main.append({"slide": i, "max_pt": max(sizes or [0])})

            # Native chart binding to the authored data table.
            charts = [sh for sh in slide.shapes if getattr(sh, "has_chart", False)]
            if charts and st.get("groups"):
                chart_slides += 1
                chart = charts[0].chart
                cats = [str(c) for c in chart.plots[0].categories]
                expected_names = [x.get("name") for x in st.get("series") or []]
                actual_names = [s.name for s in chart.series]
                expected_rows = [[float(v) for v in g.get("values") or []] for g in st.get("groups") or []]
                actual_rows = [[float(v) for v in s.values] for s in chart.series]
                # series x groups -> groups x series
                transposed = [[round(actual_rows[s][g], 6) for s in range(len(actual_rows))] for g in range(len(cats))]
                cat_ok = len(cats) == len(expected_rows) and all(c.startswith(str(g.get("label"))) for c, g in zip(cats, st.get("groups") or []))
                values_ok = transposed == [[round(x, 6) for x in row] for row in expected_rows]
                chart_detail.append({"slide": i, "series": actual_names, "categories": [c.replace("\n", " / ") for c in cats],
                                     "values_by_group": transposed, "matches_story": bool(len(actual_names) == len(expected_names) and values_ok and cat_ok)})
            elif st.get("groups"):
                chart_detail.append({"slide": i, "matches_story": False, "error": "story declares groups but no native chart found"})

            # Embedded original figures must match the extracted source bytes.
            pics = [sh for sh in slide.shapes if sh.shape_type == MSO_SHAPE_TYPE.PICTURE]
            fig_path = brief_specs[i - 1].get("figure_path") if i - 1 < len(brief_specs) else ""
            if fig_path:
                if len(pics) != 1 or not os.path.isfile(fig_path):
                    picture_mismatch.append({"slide": i, "pictures": len(pics), "path": fig_path})
                else:
                    embedded = hashlib.sha256(pics[0].image.blob).hexdigest()
                    source = sha256_file(fig_path)
                    ok = embedded == source
                    picture_detail.append({"slide": i, "matches_source": ok, "sha256": embedded[:16], "source": os.path.basename(fig_path)})
                    if not ok:
                        picture_mismatch.append({"slide": i, "embedded": embedded[:16], "source": source[:16]})
            elif pics:
                picture_mismatch.append({"slide": i, "reason": "picture without declared figure_path", "pictures": len(pics)})

        add("notes_present_every_slide", not notes_missing, True, f"missing={notes_missing}; min_chars={min(x['chars'] for x in notes_info) if notes_info else 0}")
        add("notes_substantive", not notes_short, True, f"slides under 80 chars={notes_short}")
        add("notes_not_visible_copy", not duplicates, True, "bigram Jaccard threshold 0.62; " + ("all passed" if not duplicates else str(duplicates)))
        add("all_shapes_within_slide_bounds", not bounds_bad, True, f"violations={bounds_bad[:6]}")
        add("no_empty_text_boxes", not empty_boxes, False, f"empty_boxes={empty_boxes[:6]}")
        add("no_placeholders_in_visible_copy_or_notes", not placeholder_hits, True, f"hits on slides={placeholder_hits}")
        add("type_hierarchy_present", not small_main and len(max_sizes) == n, True, f"max text pt per slide={max_sizes}; under 22pt={small_main}")
        add("native_chart_data_binding", chart_slides >= 1 and all(x.get("matches_story") for x in chart_detail), True, json.dumps(chart_detail, ensure_ascii=False))
        add("source_figures_preserved", not picture_mismatch and len(picture_detail) >= 1, True, json.dumps(picture_detail, ensure_ascii=False) + ((" mismatch=" + str(picture_mismatch)) if picture_mismatch else ""))
        add("evidence_present_every_slide", not evidence_missing, True, f"missing={evidence_missing}")

        # Resolve every explicit Figure/Table reference declared for a slide.
        known = {str(x.get("ref")) for x in (figure_map.get("figures") or [])}
        known |= {f"Table {ti}" for ti in range(1, 20)}  # paper tables are cited only; their text is in the evidence map
        unresolved = []
        for i, s in enumerate(brief_specs, 1):
            ev = str(s.get("evidence") or "") + " " + str((s.get("story") or {}).get("figure_ref") or "")
            for m in re.finditer(r"(?:Fig(?:ure)?s?\.?|Figure)\s*(\d+)", ev, flags=re.I):
                key = f"Fig. {m.group(1)}"
                if key not in known:
                    unresolved.append({"slide": i, "ref": key})
            fr = (s.get("story") or {}).get("figure_ref")
            if fr and str(fr).startswith("Fig") and fr not in known:
                unresolved.append({"slide": i, "ref": fr})
        add("figure_references_resolve", not unresolved, True, f"unresolved={unresolved}; figure_refs={sorted(known)}")

        archetypes = [str((s.get("story") or {}).get("archetype") or "") for s in brief_specs]
        unique = len(set(archetypes))
        add("editorial_archetypes_diverse", unique >= min(5, max(1, n)), True, f"{unique} unique archetypes in {n} slides: {archetypes}")
        add("text_density_controlled", max((len(visible_text(sl)) for sl in prs.slides), default=0) <= 520, False,
            f"max visible chars={max((len(visible_text(sl)) for sl in prs.slides), default=0)}")
        per_slide = [{"slide": i + 1, "checks": {"notes_present": notes_info[i]["has_notes"], "evidence_present": (i + 1) not in evidence_missing}}
                     for i in range(n)]

    add("editorial_validation_ok", editorial_validation.get("ok") is True and not editorial_validation.get("errors"), True,
        f"errors={editorial_validation.get('errors')} warnings={editorial_validation.get('warnings')}")
    num_checks = editorial_validation.get("numeric_checks") or []
    untraced = [x for x in num_checks if not (x.get("in_paper_text") or x.get("declared_derived"))]
    add("numeric_traceability", bool(num_checks) and not untraced, True,
        f"checked={len(num_checks)} untraced={[x.get('value') for x in untraced][:10]}")
    add("version_history_has_v4", any(str(x.get("version")) == "v4" for x in versions if isinstance(x, dict)), True,
        f"versions={[x.get('version') for x in versions if isinstance(x, dict)]}")
    covered = {int(x.get("slide")) for x in edit_log if isinstance(x, dict) and x.get("action") in ("editorial_rewrite", "rewrite")}
    add("edit_log_covers_each_slide", len(brief_specs) > 0 and covered == set(range(1, len(brief_specs) + 1)), True,
        f"covered={sorted(covered)} expected=1..{len(brief_specs)}")
    edits_ok = all(str(x.get("before") or "").strip() and str(x.get("after") or "").strip() and str(x.get("reason") or "").strip() for x in edit_log if isinstance(x, dict))
    add("edit_log_has_before_after_reason", edits_ok and bool(edit_log), True, f"entries={len(edit_log)}")
    add("render_backend_native", render_log.get("status") == "success" and render_log.get("backend") not in ("", "builtin-minimal-pdf", None), True,
        f"backend={render_log.get('backend')} status={render_log.get('status')}")
    n_expected = len(brief_specs)
    pngs = [f for f in os.listdir(os.path.dirname(deck_path)) if re.match(r"preview_slide\d+\.png$", f)]
    pdf_ok = render_log.get("pages_match") is True and render_log.get("pdf_pages") == n_expected
    add("rendered_previews_complete", len(pngs) == n_expected and pdf_ok, True, f"pngs={len(pngs)} expected={n_expected} pdf_pages={render_log.get('pdf_pages')} pages_match={render_log.get('pages_match')}")

    failed = [c for c in checks if not c["pass"]]
    critical_failed = [c["id"] for c in failed if c["critical"]]
    total = len(checks) if checks else 1
    verification = {
        "all_pass": not failed,
        "critical_all_pass": not critical_failed,
        "passed": len(checks) - len(failed),
        "total": len(checks),
        "summary": f"{len(checks) - len(failed)}/{len(checks)} passed; critical_failed={critical_failed}",
        "deck_sha256": actual_sha,
        "checks": checks,
        "per_slide": per_slide,
        "critical_failed": critical_failed,
        "generated_at": datetime.now().astimezone().replace(microsecond=0).isoformat(),
        "engine": "q9-editorial-audit-v4",
    }
    out = args.out or os.path.join(work, "verification.json")
    dump_json(out, verification)
    print("[check_editorial] " + verification["summary"])
    for c in failed:
        print(("   CRITICAL " if c["critical"] else "   WARN ") + c["id"] + ": " + str(c["detail"])[:420])
    return 0 if not failed else (3 if not critical_failed else 4)


if __name__ == "__main__":
    sys.exit(main())
