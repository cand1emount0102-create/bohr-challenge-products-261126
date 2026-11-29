#!/usr/bin/env python3
"""Deterministic PDF text-block and table extraction for the paper-parse Skill.

Design goals (from past-competition lessons):
  - Do the deterministic geometry work in code, not in the weak model's head.
  - Keep every tool return small: emit compact JSON, cap block counts.
  - Never fabricate: missing tools / unreadable PDFs are reported as status, not guessed.
  - Every extracted cell carries page + bbox so it can be traced back to the source.

Usage:
  python pdfextract.py inspect --pdf PATH --output DIR [--max-chars N]
  python pdfextract.py table   --pdf PATH --output DIR --table t0001 [--max-chars N]

Backends tried in order:
  1. pdftotext -bbox-layout (poppler)  -> full geometry (page, line bbox, tables)
  2. PyMuPDF (fitz)                    -> full geometry
  3. pypdf                             -> text only, per page (no bbox)
  4. pure-stdlib content-stream reader  -> text only, per page (no bbox)

Backends 3-4 exist because the previous version stopped at "tool_missing" when
neither poppler nor PyMuPDF was installed, which threw away the whole task. Text
without geometry is still useful: blocks, sections, answers and verbatim quotes
can be produced and honestly marked as bbox-unavailable. Coordinates are NEVER
invented — `geometry: "text-only"` says exactly what the run could see.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import zlib
import xml.etree.ElementTree as ET

CAP_DEFAULT = 24000  # hard cap on characters emitted per command (budget conservation)
TEXT_ONLY_NOTE = (
    "Text-only backend: page text and line order are real, but no bounding boxes exist. "
    "Do not state bbox values; mark block evidence as page + verbatim quote and note "
    "'bbox unavailable (text-only backend)' in uncertain."
)


def _cap(obj, max_chars):
    s = json.dumps(obj, ensure_ascii=False, indent=1)
    if len(s) <= max_chars:
        return s, False
    return s[:max_chars], True


def _page_blocks_pdftotext(pdf):
    """Return list of pages; each page is dict(w,h,words=[{text,x0,y0,x1,y1}])."""
    if not shutil.which("pdftotext"):
        return None, "pdftotext not found"
    xml_path = pdf + ".bbox.xml"
    try:
        subprocess.run(
            ["pdftotext", "-bbox-layout", pdf, xml_path],
            check=True, capture_output=True, timeout=180,
        )
    except Exception as exc:  # noqa: BLE001
        return None, f"pdftotext failed: {exc}"
    try:
        tree = ET.parse(xml_path)
    except Exception as exc:  # noqa: BLE001
        return None, f"bbox xml parse failed: {exc}"
    root = tree.getroot()
    pages = []
    for page in root.iter():
        if page.tag.split("}")[-1] != "page":
            continue
        w = float(page.attrib.get("width", 0))
        h = float(page.attrib.get("height", 0))
        words = []
        for el in page.iter():
            tag = el.tag.split("}")[-1]
            if tag != "word":
                continue
            txt = (el.text or "").strip()
            if not txt:
                continue
            words.append({
                "text": txt,
                "x0": float(el.attrib.get("xMin", 0)),
                "y0": float(el.attrib.get("yMin", 0)),
                "x1": float(el.attrib.get("xMax", 0)),
                "y1": float(el.attrib.get("yMax", 0)),
            })
        pages.append({"w": w, "h": h, "words": words})
    try:
        os.remove(xml_path)
    except OSError:
        pass
    return pages, None


def _page_blocks_fitz(pdf):
    try:
        import fitz  # type: ignore
    except ImportError:
        return None, "PyMuPDF (fitz) not installed"
    try:
        doc = fitz.open(pdf)
    except Exception as exc:  # noqa: BLE001
        return None, f"fitz open failed: {exc}"
    pages = []
    for pno, page in enumerate(doc):
        words = []
        for x0, y0, x1, y1, word, *_ in page.get_text("words"):
            words.append({
                "text": word, "x0": float(x0), "y0": float(y0),
                "x1": float(x1), "y1": float(y1),
            })
        pages.append({"w": float(page.rect.width), "h": float(page.rect.height), "words": words})
    return pages, None


def _group_lines(words, tol=2.0):
    """Group words into visual lines by vertical overlap."""
    lines = []
    for w in sorted(words, key=lambda d: d["y0"]):
        center = (w["y0"] + w["y1"]) / 2
        placed = False
        for line in lines:
            if abs(line["cy"] - center) <= max(tol, line["h"] * 0.6):
                line["words"].append(w)
                xs = [q["x0"] for q in line["words"]] + [line["x0"]]
                x1s = [q["x1"] for q in line["words"]] + [line["x1"]]
                ys = [q["y0"] for q in line["words"]] + [line["y0"]]
                y1s = [q["y1"] for q in line["words"]] + [line["y1"]]
                line["x0"], line["x1"] = min(xs), max(x1s)
                line["y0"], line["y1"] = min(ys), max(y1s)
                line["cy"] = (line["y0"] + line["y1"]) / 2
                line["h"] = line["y1"] - line["y0"]
                placed = True
                break
        if not placed:
            lines.append({
                "words": [w], "x0": w["x0"], "x1": w["x1"],
                "y0": w["y0"], "y1": w["y1"],
                "cy": center, "h": w["y1"] - w["y0"],
            })
    for line in lines:
        line["words"].sort(key=lambda d: d["x0"])
        line["text"] = " ".join(q["text"] for q in line["words"])
        del line["words"]
        del line["cy"]
        del line["h"]
    return lines


def _page_text_pypdf(pdf):
    """Text-only backend: one text line list per page, no coordinates."""
    try:
        import pypdf  # type: ignore
    except ImportError:
        return None, "pypdf not installed"
    try:
        reader = pypdf.PdfReader(pdf)
    except Exception as exc:  # noqa: BLE001
        return None, f"pypdf open failed: {exc}"
    pages = []
    for page in reader.pages:
        try:
            text = page.extract_text() or ""
        except Exception as exc:  # noqa: BLE001
            return None, f"pypdf text extraction failed: {exc}"
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        pages.append({"w": None, "h": None, "words": [], "text_lines": lines})
    return pages, None


_PDF_STREAM_RE = re.compile(rb"(\d+)\s+0\s+obj(.*?)endobj", re.S)
_PDF_PAGE_RE = re.compile(rb"/Type\s*/Page[^s](.{0,600})", re.S)
_PDF_CONTENT_REF_RE = re.compile(rb"/Contents\s+(\d+)\s+0\s+R")


def _decode_stream(body):
    m = re.search(rb"stream\r?\n", body)
    if not m:
        return None
    start = m.end()
    end = body.find(b"endstream", start)
    if end < 0:
        return None
    raw = body[start:end].rstrip(b"\r\n")
    try:
        return zlib.decompress(raw)
    except zlib.error:
        return raw


def _text_from_content(stream):
    """Extract shown text runs in stream order (fallback quality, not layout-aware)."""
    out = []
    i, n = 0, len(stream)
    while i < n:
        c = stream[i:i + 1]
        if c == b"(":
            depth, j, buf = 1, i + 1, bytearray()
            while j < n and depth:
                ch = stream[j:j + 1]
                if ch == b"\\":
                    nxt = stream[j + 1:j + 2]
                    mapping = {b"n": b"\n", b"r": b"\r", b"t": b"\t", b"b": b"\b",
                               b"f": b"\f", b"(": b"(", b")": b")", b"\\": b"\\"}
                    buf += mapping.get(nxt, nxt)
                    j += 2
                    continue
                if ch == b"(":
                    depth += 1
                elif ch == b")":
                    depth -= 1
                    if not depth:
                        j += 1
                        break
                buf += ch
                j += 1
            out.append(("str", bytes(buf)))
            i = j
            continue
        if c == b"<" and stream[i + 1:i + 2] != b"<":
            j = stream.find(b">", i)
            if j < 0:
                break
            hexs = re.sub(rb"[^0-9A-Fa-f]", b"", stream[i + 1:j])
            if len(hexs) % 2:
                hexs += b"0"
            try:
                out.append(("str", bytes.fromhex(hexs.decode())))
            except ValueError:
                pass
            i = j + 1
            continue
        if stream[i:i + 2] in (b"T*", b"Td", b"TD", b"Tm") or stream[i:i + 2] in (b"BT", b"ET"):
            out.append(("nl", b""))
            i += 2
            continue
        i += 1
    lines, cur = [], []
    for kind, val in out:
        if kind == "nl":
            if cur:
                lines.append("".join(cur))
                cur = []
            continue
        cur.append(val.decode("latin-1", "replace"))
    if cur:
        lines.append("".join(cur))
    cleaned = [re.sub(r"\s+", " ", ln).strip() for ln in lines]
    return [ln for ln in cleaned if ln]


def _page_text_stdlib(pdf):
    """Last-resort backend: minimal PDF object scan, pure standard library."""
    try:
        with open(pdf, "rb") as fh:
            data = fh.read()
    except OSError as exc:
        return None, f"cannot read pdf: {exc}"
    objs = {}
    for m in _PDF_STREAM_RE.finditer(data):
        objs[int(m.group(1))] = m.group(2)
    page_objs = [num for num, body in objs.items() if re.search(rb"/Type\s*/Page[^s]", body)]
    if not page_objs:
        return None, "no page objects found by the stdlib scanner"
    pages = []
    for num in sorted(page_objs):
        body = objs[num]
        text_lines = []
        refs = _PDF_CONTENT_REF_RE.findall(body)
        for ref in refs:
            stream = _decode_stream(objs.get(int(ref), b""))
            if stream:
                text_lines += _text_from_content(stream)
        pages.append({"w": None, "h": None, "words": [], "text_lines": text_lines})
    if not any(p["text_lines"] for p in pages):
        return None, "stdlib scanner found pages but no decodable text (scanned image PDF?)"
    return pages, None


def _derive_pages(pdf):
    """Try every backend; return (pages, error, geometry, backend)."""
    pages, err = _page_blocks_pdftotext(pdf)
    if pages is not None:
        return pages, None, "bbox", "pdftotext-bbox"
    pages, err2 = _page_blocks_fitz(pdf)
    if pages is not None:
        return pages, None, "bbox", "fitz"
    pages, err3 = _page_text_pypdf(pdf)
    if pages is not None:
        return pages, None, "text-only", "pypdf-text"
    pages, err4 = _page_text_stdlib(pdf)
    if pages is not None:
        return pages, None, "text-only", "stdlib-text"
    return None, "; ".join(x for x in (err, err2, err3, err4) if x), None, None


def _inject_pages(pdf, output):
    pages, err, geometry, backend = _derive_pages(pdf)
    if pages is None:
        result = {
            "status": "tool_missing",
            "case_id": os.path.basename(pdf),
            "reason": err,
            "hint": "No PDF backend worked. Report tool_missing; do not fabricate text.",
        }
        _write_result(output, "inspect", result, CAP_DEFAULT)
        return result
    result = {
        "status": "ok",
        "case_id": os.path.basename(pdf),
        "backend": backend,
        "geometry": geometry,
        "n_pages": len(pages),
        "pages": [],
    }
    if geometry == "text-only":
        result["precision_note"] = TEXT_ONLY_NOTE
    for i, page in enumerate(pages, 1):
        if geometry == "bbox":
            lines = _group_lines(page["words"])
            result["pages"].append({
                "page": i, "w": round(page["w"], 1), "h": round(page["h"], 1),
                "n_words": len(page["words"]), "lines": lines,
            })
        else:
            lines = [{"text": t, "x0": None, "x1": None, "y0": None, "y1": None}
                     for t in page.get("text_lines", [])]
            result["pages"].append({
                "page": i, "w": None, "h": None,
                "n_words": sum(len(t.split()) for t in page.get("text_lines", [])),
                "lines": lines,
            })
    _write_result(output, "inspect", result, CAP_DEFAULT)
    return result


def _detect_tables(pages, table_hint=None):
    """Detect grid-like regions from line geometry: rows sharing x-columns."""
    tables = []
    for page in pages:
        lines = page.get("lines", [])
        if not lines:
            continue
        # columns candidates: x positions that recur across many lines
        starts = {}
        for ln in lines:
            key = round(ln["x0"] / 5) * 5
            starts[key] = starts.get(key, 0) + 1
        col_xs = sorted(k for k, n in starts.items() if n >= 3)
        if len(col_xs) < 2:
            continue
        # group consecutive lines that share >=2 column starts into a table block
        group = []
        groups = []
        for ln in lines:
            key = round(ln["x0"] / 5) * 5
            if key in col_xs:
                group.append(ln)
            else:
                if len(group) >= 2:
                    groups.append(group)
                group = []
        if len(group) >= 2:
            groups.append(group)
        for g in groups:
            tables.append({
                "table_id": f"t{len(tables)+1:04d}",
                "page": page["page"],
                "bbox": [
                    round(min(q["x0"] for q in g), 1),
                    round(min(q["y0"] for q in g), 1),
                    round(max(q["x1"] for q in g), 1),
                    round(max(q["y1"] for q in g), 1),
                ],
                "n_rows": len(g),
                "rows": [
                    {
                        "y": round(q["y0"], 1),
                        "cells": [
                            {"text": q["text"], "x0": round(q["x0"], 1), "x1": round(q["x1"], 1)}
                        ],
                    }
                    for q in g
                ],
            })
    return tables


def _detect_tables_text(lines_by_page):
    """Table candidates from whitespace-aligned columns when no bbox exists.

    Only runs of >=2 consecutive lines with >=2 whitespace-separated fields are
    reported. Cell text is verbatim; column indices are positional, and the table
    carries geometry='text-only', so no coordinate is claimed.
    """
    tables = []
    for page in lines_by_page:
        run = []
        for ln in page["lines"]:
            text = ln.get("text", "")
            fields = [f for f in re.split(r"\s{2,}", text) if f.strip()]
            if len(fields) >= 2:
                run.append(fields)
            else:
                if len(run) >= 2:
                    tables.append((page["page"], run))
                run = []
        if len(run) >= 2:
            tables.append((page["page"], run))
    out = []
    for page_no, rows in tables:
        width = max(len(r) for r in rows)
        out.append({
            "table_id": "t%04d" % (len(out) + 1),
            "page": page_no,
            "geometry": "text-only (columns from whitespace runs)",
            "n_rows": len(rows),
            "n_cols": width,
            "rows": [{"columns": r} for r in rows],
        })
    return out


def _write_result(output, kind, result, cap):
    os.makedirs(output, exist_ok=True)
    path = os.path.join(output, f"{kind}.json")
    text, truncated = _cap(result, cap)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    print(f"WROTE {path} ({len(text)} chars, truncated={truncated})")
    print(text[:4000])


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p1 = sub.add_parser("inspect")
    p1.add_argument("--pdf", required=True)
    p1.add_argument("--output", required=True)
    p1.add_argument("--max-chars", type=int, default=CAP_DEFAULT)
    p2 = sub.add_parser("table")
    p2.add_argument("--pdf", required=True)
    p2.add_argument("--output", required=True)
    p2.add_argument("--table", default=None)
    p2.add_argument("--max-chars", type=int, default=CAP_DEFAULT)
    args = ap.parse_args()

    if not os.path.isfile(args.pdf):
        print(json.dumps({"status": "input_missing", "path": args.pdf}, ensure_ascii=False))
        sys.exit(2)

    if args.cmd == "inspect":
        result = _inject_pages(args.pdf, args.output)
        pages = result.get("pages", [])
        tables = _detect_tables(pages)
        out = {
            "status": result.get("status"),
            "case_id": result.get("case_id"),
            "backend": result.get("backend"),
            "geometry": result.get("geometry"),
            "n_pages": result.get("n_pages", 0),
            "n_tables_detected": len(tables),
            "tables": [{"table_id": t["table_id"], "page": t["page"],
                        "bbox": t.get("bbox"), "n_rows": t["n_rows"]} for t in tables],
            "reason": result.get("reason"),
            "precision_note": result.get("precision_note"),
        }
        _write_result(args.output, "inspect_summary", out, args.max_chars)
    else:
        pages, err, geometry, backend = _derive_pages(args.pdf)
        if pages is None:
            _write_result(args.output, "table", {
                "status": "tool_missing", "reason": err,
                "hint": "No PDF backend worked; no table data was fabricated.",
            }, args.max_chars)
            return
        lines_by_page = []
        for i, page in enumerate(pages, 1):
            if geometry == "bbox":
                lines_by_page.append({"page": i, "lines": _group_lines(page["words"])})
            else:
                lines_by_page.append({"page": i, "lines": [
                    {"text": t, "x0": None, "x1": None, "y0": None, "y1": None}
                    for t in page.get("text_lines", [])]})
        if geometry == "bbox":
            tables = _detect_tables(lines_by_page)
        else:
            tables = _detect_tables_text(lines_by_page)
        if args.table:
            tables = [t for t in tables if t["table_id"] == args.table]
            if not tables:
                _write_result(args.output, "table", {
                    "status": "table_not_found", "table_id": args.table,
                    "available": [t["table_id"] for t in (
                        _detect_tables(lines_by_page) if geometry == "bbox"
                        else _detect_tables_text(lines_by_page))],
                }, args.max_chars)
                return
        _write_result(args.output, "table", {
            "status": "ok", "case_id": os.path.basename(args.pdf),
            "backend": backend, "geometry": geometry,
            "tables": tables,
        }, args.max_chars)


if __name__ == "__main__":
    main()
