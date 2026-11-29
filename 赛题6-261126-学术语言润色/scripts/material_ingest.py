#!/usr/bin/env python3
"""Material intake for the reading/writing Skills (Q4 / Q8 / Q9, v7).

WHY THIS EXISTS
---------------
Every Skill in this family assumed the case hands over plain text fields. The
hidden cases do not always do that: the platform supplies "the actual fixed
scientific cases" and its input revisions have already changed shape once
(two papers instead of one, JATS paragraph ids, a corpus manifest). If a case
arrives as a PDF, a DOCX, a directory of JSON, or a LaTeX project, an agent that
only knows how to read `case.material_text` has nothing to work from and the
whole case scores near zero.

This script makes the material concrete before any writing starts:
  * walks /input (and every path the case references) and classifies each file,
  * extracts real text where it can (PDF via pypdf, then a pure-stdlib stream
    reader; DOCX/XLSX via OOXML; md/txt/tex/bib/csv/log/yaml via plain read;
    JSON as text plus a key index),
  * reports honestly when a file cannot be read (image-only PDF, binary) instead
    of guessing,
  * reports the *case shape*: which denominator fields the case actually
    declares (anchors / sections / library / material / contract ...), so the
    Skill knows whether to use a declared locator system or a derived one.

USAGE
  python "$SKILL_DIR/scripts/material_ingest.py" --case /input/case.json \
      --input-dir /input --out /app/work/materials.json [--max-chars 200000]

Output JSON (also printed, compact):
  {files:[{path,kind,bytes,chars,backend,note,...}], corpus_chars, case_shape:{...},
   missing_referenced:[...], unreadable:[...]}
"""
import argparse
import json
import os
import re
import sys
import zipfile
import zlib

TEXT_EXT = {".md", ".markdown", ".txt", ".tex", ".bib", ".csv", ".tsv", ".log",
            ".yaml", ".yml", ".toml", ".ini", ".cfg", ".py", ".r", ".f", ".c", ".cpp"}
JSON_EXT = {".json", ".jsonl", ".ndjson"}
OOXML_EXT = {".docx", ".xlsx", ".pptx"}
BINARY_EXT = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".gif", ".zip", ".gz", ".tar"}


# --------------------------------------------------------------------- readers

def _read_text(path):
    for enc in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            with open(path, encoding=enc) as f:
                return f.read(), enc
        except UnicodeDecodeError:
            continue
        except OSError as exc:
            return None, "read failed: %s" % exc
    return None, "undecodable"


def _pdf_pypdf(path):
    try:
        import pypdf  # type: ignore
    except ImportError:
        return None, "pypdf not installed"
    try:
        reader = pypdf.PdfReader(path)
        pages = [(p.extract_text() or "") for p in reader.pages]
    except Exception as exc:  # noqa: BLE001
        return None, "pypdf failed: %s" % exc
    text = "\n".join(pages)
    return {"text": text, "pages": len(pages), "backend": "pypdf"}, None


_STREAM_RE = re.compile(rb"(\d+)\s+0\s+obj(.*?)endobj", re.S)
_CONTENT_REF_RE = re.compile(rb"/Contents\s+(\d+)\s+0\s+R")


def _pdf_streams(body):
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


def _pdf_text_runs(stream):
    out, i, n = [], 0, len(stream)
    while i < n:
        ch = stream[i:i + 1]
        if ch == b"(":
            depth, j, buf = 1, i + 1, bytearray()
            while j < n and depth:
                c = stream[j:j + 1]
                if c == b"\\":
                    nxt = stream[j + 1:j + 2]
                    buf += {b"n": b"\n", b"r": b"\r", b"t": b"\t", b"(": b"(",
                            b")": b")", b"\\": b"\\"}.get(nxt, nxt)
                    j += 2
                    continue
                if c == b"(":
                    depth += 1
                elif c == b")":
                    depth -= 1
                    if not depth:
                        j += 1
                        break
                buf += c
                j += 1
            out.append(("s", bytes(buf)))
            i = j
            continue
        if ch == b"<" and stream[i + 1:i + 2] != b"<":
            j = stream.find(b">", i)
            if j < 0:
                break
            hexs = re.sub(rb"[^0-9A-Fa-f]", b"", stream[i + 1:j])
            if len(hexs) % 2:
                hexs += b"0"
            try:
                out.append(("s", bytes.fromhex(hexs.decode())))
            except ValueError:
                pass
            i = j + 1
            continue
        if stream[i:i + 2] in (b"T*", b"Td", b"TD", b"Tm", b"BT", b"ET"):
            out.append(("n", b""))
            i += 2
            continue
        i += 1
    lines, cur = [], []
    for kind, val in out:
        if kind == "n":
            if cur:
                lines.append("".join(cur))
                cur = []
        else:
            cur.append(val.decode("latin-1", "replace"))
    if cur:
        lines.append("".join(cur))
    return [re.sub(r"\s+", " ", ln).strip() for ln in lines if ln.strip()]


def _pdf_stdlib(path):
    try:
        with open(path, "rb") as fh:
            data = fh.read()
    except OSError as exc:
        return None, "read failed: %s" % exc
    objs = {int(m.group(1)): m.group(2) for m in _STREAM_RE.finditer(data)}
    pages = [n for n, b in objs.items() if re.search(rb"/Type\s*/Page[^s]", b)]
    if not pages:
        return None, "no page objects"
    chunks = []
    for num in sorted(pages):
        for ref in _CONTENT_REF_RE.findall(objs[num]):
            st = _pdf_streams(objs.get(int(ref), b""))
            if st:
                chunks += _pdf_text_runs(st)
    text = "\n".join(chunks)
    if not text.strip():
        return None, "no decodable text (scanned/image PDF?)"
    return {"text": text, "pages": len(pages), "backend": "stdlib-pdf"}, None


def _ooxml(path):
    """DOCX/XLSX/PPTX: strip tags out of the zip's XML parts."""
    parts, texts = [], []
    try:
        with zipfile.ZipFile(path) as z:
            for name in z.namelist():
                if not name.endswith(".xml"):
                    continue
                if not re.search(r"(document|sheet\d*|slide\d*|sharedStrings)\.xml$", name):
                    continue
                xml = z.read(name).decode("utf-8", "replace")
                parts.append(name)
                xml = re.sub(r"</w:p>|</a:p>|</row>", "\n", xml)
                texts.append(re.sub(r"<[^>]+>", " ", xml))
    except (zipfile.BadZipFile, OSError) as exc:
        return None, "ooxml failed: %s" % exc
    text = re.sub(r"[ \t]+", " ", "\n".join(texts))
    text = re.sub(r"\n{3,}", "\n\n", text)
    return {"text": text, "parts": parts, "backend": "ooxml"}, None


def _json_index(text):
    try:
        data = json.loads(text)
    except Exception:  # noqa: BLE001
        return {"top_level": "unparsed"}
    if isinstance(data, dict):
        keys = list(data.keys())[:40]
        lists = {k: len(v) for k, v in data.items() if isinstance(v, (list, dict))}
        return {"top_level": "object", "keys": keys, "sizes": dict(list(lists.items())[:20])}
    if isinstance(data, list):
        sample = data[0] if data else None
        return {"top_level": "array", "length": len(data),
                "item_keys": list(sample.keys())[:30] if isinstance(sample, dict) else None}
    return {"top_level": type(data).__name__}


# ------------------------------------------------------------------- discovery

def _walk(root, max_depth=4):
    out = []
    root = os.path.abspath(root)
    for dirpath, dirnames, filenames in os.walk(root):
        depth = dirpath[len(root):].count(os.sep)
        if depth >= max_depth:
            dirnames[:] = []
        dirnames[:] = [d for d in dirnames if d not in ("__pycache__", ".git", "node_modules")]
        for fn in filenames:
            out.append(os.path.join(dirpath, fn))
    return out


def _referenced_paths(case, base):
    found = []

    def walk(node, depth=0):
        if depth > 4:
            return
        if isinstance(node, dict):
            for v in node.values():
                walk(v, depth + 1)
        elif isinstance(node, list):
            for v in node:
                walk(v, depth + 1)
        elif isinstance(node, str):
            if re.search(r"\.(pdf|md|json|docx|xlsx|tex|bib|txt|csv|log|ya?ml)$", node.strip(), re.I):
                if len(node) < 260 and "\n" not in node:
                    found.append(node.strip())
    walk(case)
    resolved = []
    for p in dict.fromkeys(found):
        if os.path.isabs(p) and os.path.exists(p):
            resolved.append(p)
        else:
            cand = os.path.join(base, p)
            if os.path.exists(cand):
                resolved.append(cand)
    return resolved


def classify(path):
    ext = os.path.splitext(path)[1].lower()
    if ext == ".pdf":
        return "pdf"
    if ext in OOXML_EXT:
        return "ooxml"
    if ext in JSON_EXT:
        return "json"
    if ext in TEXT_EXT:
        return "text"
    if ext in BINARY_EXT:
        return "binary"
    return "unknown"


def ingest(path, max_chars):
    kind = classify(path)
    rec = {"path": path, "kind": kind, "bytes": os.path.getsize(path)}
    note = None
    if kind == "pdf":
        data, err = _pdf_pypdf(path)
        if data is None:
            data, err = _pdf_stdlib(path)
        if data is None:
            rec.update({"chars": 0, "backend": None, "note": "unreadable pdf: %s" % err})
            return rec, None
        text = data["text"]
        rec.update({"chars": len(text), "backend": data["backend"], "pages": data.get("pages")})
        return rec, text[:max_chars]
    if kind == "ooxml":
        data, err = _ooxml(path)
        if data is None:
            rec.update({"chars": 0, "note": "unreadable ooxml: %s" % err})
            return rec, None
        rec.update({"chars": len(data["text"]), "backend": data["backend"], "parts": data["parts"][:8]})
        return rec, data["text"][:max_chars]
    if kind in ("text", "json", "unknown"):
        text, enc = _read_text(path)
        if text is None:
            rec.update({"chars": 0, "note": enc})
            return rec, None
        rec.update({"chars": len(text), "backend": "plain", "encoding": enc})
        if kind == "json":
            rec["json"] = _json_index(text)
        if path.lower().endswith(".tex"):
            rec["tex_sections"] = re.findall(r"\\(?:sub)?section\*?\{([^}]{1,120})\}", text)[:20]
        return rec, text[:max_chars]
    rec.update({"chars": 0, "note": "binary/unsupported: no text extracted (do not guess content)"})
    return rec, None


# ------------------------------------------------------------ key/value scan

KV_RE = re.compile(r"^\s*(?:-\s*)?([A-Za-z_][A-Za-z0-9_.\-]{0,40})\s*[:=]\s*(.+?)\s*$")
FLAG_RE = re.compile(r"(?:^|\s)--([A-Za-z][A-Za-z0-9_\-]{0,40})[ =]([^\s,;]+)")
INLINE_KV_RE = re.compile(r"\b([A-Za-z_][A-Za-z0-9_.\-]{0,40})=([^\s,;]+)")


def kv_scan(extracted, limit=400):
    """Harvest candidate parameter bindings from real text (config/log/code)."""
    out, seen = [], set()
    for path, text in extracted.items():
        if path.lower().endswith((".pdf", ".docx", ".xlsx", ".pptx")):
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            if len(line) > 400:
                continue
            hits = []
            m = KV_RE.match(line)
            if m:
                hits.append((m.group(1), m.group(2), "kv"))
            for m in FLAG_RE.finditer(line):
                hits.append((m.group(1), m.group(2), "flag"))
            for m in INLINE_KV_RE.finditer(line):
                hits.append((m.group(1), m.group(2), "inline"))
            for key, val, kind in hits:
                key, val = key.strip(), val.strip().strip('"\'')
                if not val or len(val) > 120:
                    continue
                sig = (key.lower(), val)
                if sig in seen:
                    continue
                seen.add(sig)
                out.append({"key": key, "value": val, "file": os.path.basename(path),
                            "line": lineno, "form": kind})
                if len(out) >= limit:
                    return out
    return out


# ----------------------------------------------------------------- case shape

DENOMINATORS = {
    "output_contract": ("output_contract", "contract", "output_fields", "required_fields", "fields"),
    "anchors": ("anchors", "anchor_ids", "locators", "paragraph_ids", "paragraphs"),
    "sections": ("sections", "section_order", "headings", "section_titles"),
    "library": ("library", "references", "bibliography", "records", "literature", "papers",
                "literature_cards", "cards", "sources"),
    "material_text": ("material", "paper_text", "text", "materials", "body", "full_text",
                      "draft", "manuscript", "snippet", "config", "log", "code"),
    "material_files": ("files", "documents", "attachments", "paths", "file_list"),
    "glossary": ("glossary", "terms", "required_terms", "term_table", "terminology"),
    "questions": ("questions", "tasks", "prompts", "queries", "instructions"),
    "evidence": ("evidence", "evidence_list", "evidence_ids", "figures", "tables"),
    "dataset": ("dataset", "dataset_card", "data_card", "split", "dataset_version"),
    "source_map": ("source_map", "sources_map", "param_sources", "value_sources",
                   "required_param_keys", "parameters"),
}


def _key_pool(case, max_depth=2):
    """Collect (path, key, value_len) for every key up to max_depth."""
    pool = []

    def walk(node, path, depth):
        if depth > max_depth or not isinstance(node, dict):
            return
        for k, v in node.items():
            size = len(v) if isinstance(v, (list, dict, str)) else 1
            pool.append({"path": path + [k], "key": k, "size": size})
            if isinstance(v, dict):
                walk(v, path + [k], depth + 1)
            elif isinstance(v, list) and v and isinstance(v[0], dict):
                pool.append({"path": path + [k, "[0]"], "key": k + "[]",
                             "size": len(v[0])})
    walk(case, [], 0)
    return pool


def case_shape(case):
    if not isinstance(case, dict):
        return {"present": {}, "absent": list(DENOMINATORS),
                "note": "case is not an object", "top_level_keys": []}
    pool = _key_pool(case)
    norm = lambda x: re.sub(r"[^a-z0-9]+", "", s_lower(x))
    shape = {"present": {}, "absent": [], "top_level_keys": list(case.keys())[:40]}
    for field, aliases in DENOMINATORS.items():
        hit = None
        for a in aliases:
            na = norm(a)
            for item in pool:
                if norm(item["key"]) == na:
                    hit = item
                    break
            if hit:
                break
        if hit:
            shape["present"][field] = {"path": ".".join(hit["path"]), "size": hit["size"]}
        else:
            shape["absent"].append(field)
    return shape


def s_lower(x):
    return x if isinstance(x, str) else str(x)


def main():
    ap = argparse.ArgumentParser(description="Material intake (v7)")
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--input-dir", default="/input")
    ap.add_argument("--out", default=None)
    ap.add_argument("--max-chars", type=int, default=200000)
    ap.add_argument("--kv", action="store_true",
                    help="also harvest key=value / key: value candidates from text files")
    args = ap.parse_args()

    case = {}
    case_note = None
    if os.path.exists(args.case):
        try:
            with open(args.case, encoding="utf-8") as f:
                case = json.load(f)
        except Exception as exc:  # noqa: BLE001
            case_note = "case.json unparsable: %s" % exc
    else:
        case_note = "case.json not found at %s" % args.case

    paths = []
    if os.path.isdir(args.input_dir):
        paths += _walk(args.input_dir)
    base = os.path.dirname(os.path.abspath(args.case))
    refs = _referenced_paths(case, base) + _referenced_paths(case, args.input_dir)
    for p in refs:
        if p not in paths:
            paths.append(p)

    files, extracted, unreadable = [], {}, []
    seen = set()
    for p in sorted(set(paths)):
        key = os.path.normcase(os.path.abspath(p))
        if key in seen:
            continue
        seen.add(key)
        try:
            rec, text = ingest(p, args.max_chars)
        except Exception as exc:  # noqa: BLE001
            rec, text = {"path": p, "kind": "error", "chars": 0, "note": str(exc)}, None
        files.append(rec)
        if text:
            extracted[p] = text
        elif rec.get("kind") not in ("binary", "unknown"):
            unreadable.append(p)

    missing = [p for p in refs if not os.path.exists(p)]
    shape = case_shape(case)
    out = {
        "case_file": os.path.abspath(args.case) if os.path.exists(args.case) else None,
        "case_note": case_note,
        "files": files,
        "corpus_chars": sum(r.get("chars") or 0 for r in files),
        "readable_files": [r["path"] for r in files if (r.get("chars") or 0) > 0],
        "unreadable": unreadable,
        "missing_referenced": missing,
        "case_shape": shape,
        "guidance": [
            "Use only text from readable_files as evidence; quote verbatim.",
            "If a case denominator is listed under case_shape.absent, do not invent it:"
            " derive a locator (file + section/paragraph index) and say so in sources/uncertain.",
            "An unreadable file must be reported as unreadable, never summarised from its filename.",
        ],
    }
    if args.kv:
        out["kv_candidates"] = kv_scan(extracted)
        out["kv_note"] = ("candidate parameter bindings harvested verbatim from text files; "
                          "copy the value from the named file:line, never from memory")
    if args.out:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)) or ".", exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=2)
        text_dir = os.path.join(os.path.dirname(os.path.abspath(args.out)), "extracted")
        os.makedirs(text_dir, exist_ok=True)
        for p, text in extracted.items():
            safe = re.sub(r"[^A-Za-z0-9._-]+", "_", os.path.basename(p)) or "file"
            with open(os.path.join(text_dir, safe + ".txt"), "w", encoding="utf-8") as f:
                f.write(text)
        out["extracted_dir"] = text_dir

    compact = {k: out[k] for k in ("case_file", "case_note", "corpus_chars", "readable_files",
                                   "unreadable", "missing_referenced", "case_shape")}
    compact["files"] = [{k: r.get(k) for k in ("path", "kind", "chars", "backend", "note")} for r in files]
    compact["extracted_dir"] = out.get("extracted_dir")
    if args.kv:
        compact["kv_candidates"] = out["kv_candidates"][:60]
        compact["kv_total"] = len(out["kv_candidates"])
    print(json.dumps(compact, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
