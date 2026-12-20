# -*- coding: utf-8 -*-
"""Step 1：抽取论文文本、页边界、章节、图表题注、关键数值候选。

降级顺序：pdftotext -layout -> PyMuPDF(fitz) -> pypdf -> pdfminer -> 同目录 paper.txt。
所有结果都记录 tool_used；工具缺失时如实写 tool_missing 并返回非 0（不编造文本）。

用法:
    python scripts/extract_paper.py --paper input/paper.pdf --out work/paper.txt --meta work/01_inputs.json
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys

SEC_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\.?\s+([A-Z][A-Za-z][A-Za-z0-9 &/\-]{2,60})\s*$")
CAP_RE = re.compile(r"^\s*(Figure|Fig\.?|Table)\s*(\d+)(?![\dA-Za-z])\s*[:.|：]\s+(\S.*)$", re.I)
CAP_SEP_RE = re.compile(r"^\s*(Figure|Fig\.?|Table)\s*(\d+)(?![\dA-Za-z])\s*[:.|：]")
COMMON_HEADINGS = ("Abstract", "Introduction", "Background", "Methods", "Materials and Methods",
                   "Experimental", "Results", "Results and Discussion", "Discussion",
                   "Limitations", "Conclusion", "Conclusions", "Summary", "References",
                   "Acknowledgements")
NUM_UNIT_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*(%|wt%|eV|ns|ppm|Å|Å|nm|cm[−\-]?1|μmol|µmol|mmol|m/z|K|h\b|min\b|°C)")
KEY_WORDS = ("yield", "selectivity", "band gap", "coordination", "lifetime", "barrier",
             "eV", "wt%", "retain", "quantum", "adsorption", "loading", "shift", "binding")


def _try_pdftotext(path: str):
    exe = shutil.which("pdftotext")
    if not exe:
        return None, "pdftotext not found"
    try:
        r = subprocess.run([exe, "-layout", path, "-"], capture_output=True, timeout=90)
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.decode("utf-8", errors="replace"), "pdftotext -layout"
        return None, f"pdftotext rc={r.returncode}"
    except Exception as e:  # noqa: BLE001
        return None, f"pdftotext failed: {e}"


def _try_pymupdf(path: str):
    try:
        import fitz  # type: ignore
    except Exception as e:  # noqa: BLE001
        return None, f"fitz unavailable: {e}"
    try:
        doc = fitz.open(path)
        pages = [doc[i].get_text("text") for i in range(doc.page_count)]
        return "\f".join(pages), "pymupdf"
    except Exception as e:  # noqa: BLE001
        return None, f"fitz failed: {e}"


def _try_pypdf(path: str):
    for mod in ("pypdf", "PyPDF2"):
        try:
            lib = __import__(mod)
            reader = lib.PdfReader(path)
            pages = [(p.extract_text() or "") for p in reader.pages]
            if any(x.strip() for x in pages):
                return "\f".join(pages), mod
        except Exception:  # noqa: BLE001
            continue
    return None, "pypdf unavailable"


def extract_text(paper: str) -> tuple[str, str, list]:
    notes = []
    for fn in (_try_pdftotext, _try_pymupdf, _try_pypdf):
        text, tool = fn(paper)
        if text and text.strip():
            return text, tool, notes
        notes.append(tool)
    side = os.path.join(os.path.dirname(paper), "paper.txt")
    if os.path.isfile(side):
        return open(side, encoding="utf-8", errors="replace").read(), "sidecar paper.txt", notes
    return "", "", notes


def norm_lines(text: str) -> str:
    """把 PDF 抽取的硬换行合并成段落：段内单换行→空格，空行保留；连字符断词合并。"""
    out = []
    for para in re.split(r"\n\s*\n", text):
        lines = [l.strip() for l in para.splitlines() if l.strip()]
        if not lines:
            continue
        buf = lines[0]
        for ln in lines[1:]:
            if buf.endswith("-") and not buf.endswith(" -") and len(buf) > 1:
                buf = buf[:-1] + ln
            else:
                buf += " " + ln
        out.append(re.sub(r"\s+", " ", buf).strip())
    return "\n\n".join(out)


def clean_section_lines(lines: list) -> str:
    """去掉题注块（Figure/Table N: 起直到空行）与表格数据行，再合并硬换行。"""
    out, i = [], 0
    while i < len(lines):
        ln = lines[i]
        if CAP_RE.match(ln):
            i += 1
            # 题注后可能跟若干续行：最多吞 4 行，遇到空行/新题注/新章节/句末句号即止
            n_cont = 0
            while i < len(lines) and lines[i].strip() and n_cont < 4:
                nxt = lines[i]
                if CAP_RE.match(nxt) or SEC_RE.match(nxt):
                    break
                i += 1
                n_cont += 1
                if nxt.rstrip().endswith("."):
                    break
            continue
        toks = ln.split()
        num_toks = [t for t in toks if re.fullmatch(r"[-−]?\d+(?:\.\d+)?[.,]?%?", t)]
        if toks and not ln.rstrip().endswith(".") and (
                (len(num_toks) >= 3 and len(num_toks) / len(toks) >= 0.35) or
                (len(num_toks) >= 2 and len(toks) <= 6)):
            i += 1
            continue
        if re.match(r"^\s*(Sample|Catalyst)\s", ln) and re.search(r"\d", ln):
            i += 1
            continue
        out.append(ln)
        i += 1
    return norm_lines("\n".join(out))


def strip_page_noise(text: str) -> str:
    return re.sub(r"(?m)^\s*\d{1,2}\s*$", "", text)


def parse_structure(raw: str) -> dict:
    pages_raw = raw.split("\f")
    pages = [strip_page_noise(p) for p in pages_raw]
    flat = "\n".join(pages)
    lines = flat.splitlines()

    def page_of(snippet: str) -> int:
        s = re.sub(r"\s+", " ", snippet).strip()[:60].lower()
        for i, p in enumerate(pages, 1):
            if s and s in re.sub(r"\s+", " ", p).lower():
                return i
        return 0

    # 标题 / 作者：取第一页前 6 个非空行
    head = [l.strip() for l in lines[:12] if l.strip()]
    title = head[0] if head else ""
    if len(head) > 1 and head[1] and not re.match(r"^(Abstract|[0-9]\s)", head[1]) and \
            len(head[0]) < 60 and not re.search(r"[,;]", head[1]):
        title = f"{head[0]} {head[1]}"
    authors = next((l.strip() for l in head[1:6] if re.search(r"[,·]", l) and len(l) < 160), "")

    # 章节：编号标题
    sections = []
    cur = None
    for i, ln in enumerate(lines):
        m = SEC_RE.match(ln)
        if m and len(ln.strip()) < 80:
            cur = {"id": m.group(1), "title": m.group(2).strip(),
                   "page": page_of(ln), "lines": [], "line_index": i}
            sections.append(cur)
    # 未编号的常见节名（含常见变体；仅接受短行，避免正文里同名短语误判）
    for i, ln in enumerate(lines):
        s = ln.strip()
        if s in COMMON_HEADINGS or (len(s) < 40 and s.lower() in
                                    {h.lower() for h in COMMON_HEADINGS}):
            if not any(sec["title"].lower() == s.lower() for sec in sections):
                sections.append({"id": s, "title": s, "page": page_of(s), "lines": [],
                                 "line_index": i, "unnumbered": True})
    sections.sort(key=lambda x: x["line_index"])
    bounds = [s["line_index"] for s in sections] + [len(lines)]
    for k, sec in enumerate(sections):
        sec["lines"] = lines[sec["line_index"] + 1:bounds[k + 1]]

    # 图表题注（题注行后可能换行续写）
    figures, tables = [], []
    for idx, ln in enumerate(lines):
        m = CAP_RE.match(ln)
        if not m:
            continue
        kind, num, cap = m.group(1).lower(), int(m.group(2)), m.group(3).strip()
        cont = []
        for nxt in lines[idx + 1:idx + 4]:
            if not nxt.strip() or CAP_SEP_RE.match(nxt) or SEC_RE.match(nxt):
                break
            cont.append(nxt.strip())
            if nxt.rstrip().endswith("."):
                break
        full = " ".join([cap] + cont).strip()
        rec = {"ref": f"{'Table' if kind.startswith('tab') else 'Fig.'} {num}", "num": num,
               "caption": full, "page": page_of(ln)}
        (tables if kind.startswith("tab") else figures).append(rec)
    # 去重按 ref
    def uniq(items):
        seen, out = set(), []
        for it in items:
            if it["ref"] in seen:
                continue
            seen.add(it["ref"])
            out.append(it)
        return sorted(out, key=lambda x: x["num"])
    figures, tables = uniq(figures), uniq(tables)

    full_text = "\n".join(lines)
    nums = []
    for m in NUM_UNIT_RE.finditer(full_text):
        val = m.group(1)
        ctx = full_text[max(0, m.start() - 50):m.end() + 30].replace("\n", " ")
        if val not in [x["value"] for x in nums]:
            nums.append({"value": val, "unit": m.group(2), "context": ctx.strip()})

    return {"pages": pages, "page_count": len(pages), "title": title, "authors": authors,
            "sections": sections, "figures": figures, "tables": tables,
            "numbers": nums[:40], "flat_text": full_text}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--paper", required=True)
    ap.add_argument("--out", required=True, help="paper.txt 输出")
    ap.add_argument("--meta", required=True, help="结构化元数据 json")
    a = ap.parse_args()
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    os.makedirs(os.path.dirname(os.path.abspath(a.meta)), exist_ok=True)
    if not os.path.isfile(a.paper):
        json.dump({"paper": a.paper, "tool_used": "", "tool_missing": True,
                   "error": "paper 文件不存在"}, open(a.meta, "w", encoding="utf-8"),
                  ensure_ascii=False, indent=2)
        print(f"[extract_paper] 找不到论文: {a.paper}")
        sys.exit(2)
    raw, tool, tried = extract_text(a.paper)
    if not raw.strip():
        json.dump({"paper": a.paper, "tool_used": "", "tool_missing": True,
                   "tried": tried, "error": "所有 PDF 文本抽取路径均不可用/为空"},
                  open(a.meta, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        print("[extract_paper] 无法抽取 PDF 文本（无可用工具或扫描件）：", tried)
        sys.exit(2)
    struct = parse_structure(raw)
    open(a.out, "w", encoding="utf-8").write(raw)
    meta = {"paper": a.paper, "tool_used": tool, "tool_missing": False,
            "tried": tried, "page_count": struct["page_count"], "title": struct["title"],
            "authors": struct["authors"],
            "sections": [{k: v for k, v in s.items() if k != "lines"} for s in struct["sections"]],
            "figures": struct["figures"], "tables": struct["tables"],
            "numbers": struct["numbers"][:30]}
    json.dump(meta, open(a.meta, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    # 供 outline 使用：带段落文本的结构化副本
    open(a.meta + ".sections.json", "w", encoding="utf-8").write(json.dumps({
        "title": struct["title"], "authors": struct["authors"],
        "page_count": struct["page_count"],
        "sections": [{"id": s["id"], "title": s["title"], "page": s["page"],
                      "text": clean_section_lines(s["lines"])} for s in struct["sections"]],
        "figures": struct["figures"], "tables": struct["tables"], "numbers": struct["numbers"],
        "pages": struct["pages"],
    }, ensure_ascii=False, indent=2))
    print(f"[extract_paper] {tool}: {struct['page_count']} 页, 标题={struct['title'][:60]!r}, "
          f"章节 {len(struct['sections'])}, 图 {len(struct['figures'])}, 表 {len(struct['tables'])}, "
          f"数值候选 {len(struct['numbers'])}")


if __name__ == "__main__":
    main()
