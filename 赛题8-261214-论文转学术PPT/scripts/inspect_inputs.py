# -*- coding: utf-8 -*-
"""Step 1 读取真实输入：case.json / task.md / 论文 / 模板。

论文文本来源（按优先级，逐级降级并如实记录 backend）：
  1. --paper-text/--paper-text 或 case.inputs.paper_text 指定的纯文本（平台文本工具/OCR 结果可直接喂入）
  2. PDF：pdftotext -layout（版式保留最好）→ PyMuPDF(fitz) → pypdf → pdftotext 纯文本
  3. LaTeX 源码 / txt / md / docx
  4. 提取失败时回扫输入目录里的长 txt 作为兜底（写 warning，不冒充正常提取）

产出（写入 --work 目录）：
  00_contract.json    output_contract 字段清单与来源（运行时决定，不写死）
  01_inputs.json      定位到的输入文件、约束、可用工具探测
  paper_pages.json    论文逐页纯文本（真实从 PDF/TeX/文本提取）
  paper.txt           论文全文（带分页标记）
  02_template.json    模板事实：版式、占位符几何、母版页脚、主题、页面尺寸

任何提取工具缺失都如实记录在 tools 字段并降级，不凭空编造论文内容。
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import contract_adapter  # noqa: E402
import pptx_lite  # noqa: E402


def write_json(path, obj):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)


def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return default


def find_case(arg):
    cands = []
    if arg:
        cands.append(arg)
    env = os.environ.get("CASE_JSON")
    if env:
        cands.append(env)
    cands += ["/input/case.json", "input/case.json", "case.json"]
    for c in cands:
        if c and os.path.isfile(c):
            return os.path.abspath(c)
    return None


def resolve_path(val, bases):
    if not val or not isinstance(val, str) or val.lower() in ("null", "none", "n/a"):
        return None
    if os.path.isabs(val) and os.path.exists(val):
        return os.path.abspath(val)
    for b in bases:
        if not b:
            continue
        p = os.path.abspath(os.path.join(b, val))
        if os.path.exists(p):
            return p
    return None


def _run(cmd, timeout=90):
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=timeout)
        out = r.stdout.decode("utf-8", errors="replace")
        err = r.stderr.decode("utf-8", errors="replace")
        return r.returncode, out, err
    except Exception as e:  # noqa: BLE001
        return -1, "", str(e)


def load_text_file(path):
    """读取代理/平台工具提供的论文纯文本：支持 \f 分页或 === PAGE N === 分隔；否则整篇一页。"""
    raw = open(path, encoding="utf-8", errors="replace").read()
    if "\f" in raw:
        pages = raw.split("\f")
    else:
        parts = re.split(r"\n?=+\s*PAGE\s+\d+\s*=+\n?", raw)
        if len(parts) > 1:
            if parts and not parts[0].strip():
                parts = parts[1:]
            pages = parts
        else:
            pages = [raw]
    pages = [p.strip("\n") for p in pages]
    if pages and not pages[-1].strip():
        pages = pages[:-1]
    return pages, "provided_text"


def extract_pages(path, tools):
    """返回 (pages[list[str]], backend, note)。"""
    ext = os.path.splitext(path)[1].lower()
    if ext in (".txt", ".md"):
        raw = open(path, encoding="utf-8", errors="replace").read()
        pages = raw.split("\f") if "\f" in raw else [raw]
        return pages, "text", ""
    if ext == ".tex":
        raw = open(path, encoding="utf-8", errors="replace").read()
        return [raw], "tex_source", "输入为 LaTeX 源码；公式/图注按源码文本引用"
    if ext == ".docx":
        try:
            import zipfile
            import xml.etree.ElementTree as ET
            z = zipfile.ZipFile(path)
            xml = z.read("word/document.xml").decode("utf-8", errors="replace")
            root = ET.fromstring(xml)
            txt = "\n".join(t.text or "" for t in root.iter() if t.tag.endswith("}t"))
            return [txt], "docx_xml", ""
        except Exception as e:  # noqa: BLE001
            return [], "failed", f"docx 解析失败: {e}"
    # PDF
    if shutil.which("pdftotext"):
        rc, out, err = _run(["pdftotext", "-layout", "-enc", "UTF-8", path, "-"])
        if rc == 0 and out.strip():
            tools["pdftotext"] = True
            pages = out.split("\f")
            if pages and not pages[-1].strip():
                pages = pages[:-1]
            return pages, "pdftotext-layout", ""
    # python pdf libs
    try:
        import fitz  # type: ignore
        doc = fitz.open(path)
        pages = [pg.get_text("text") for pg in doc]
        tools["pymupdf"] = True
        return pages, "pymupdf", ""
    except Exception:
        pass
    try:
        from pypdf import PdfReader  # type: ignore
        rd = PdfReader(path)
        pages = [(p.extract_text() or "") for p in rd.pages]
        tools["pypdf"] = True
        return pages, "pypdf", ""
    except Exception:
        pass
    try:
        rc, out, err = _run(["pdftotext", "-enc", "UTF-8", path, "-"])
        if rc == 0 and out.strip():
            pages = out.split("\f")
            return pages, "pdftotext-plain", ""
    except Exception:
        pass
    return [], "failed", "未找到可用的 PDF 文本提取工具（pdftotext / pymupdf / pypdf 均不可用）"


def _as_int(v):
    if isinstance(v, int):
        return v
    if isinstance(v, float):
        return int(v)
    if isinstance(v, str):
        m = re.search(r"\d+", v)
        if m:
            return int(m.group(0))
    return None


SLIDE_LIMIT_KEYS = ("slide_limit", "max_slides", "max_pages", "slide_count_limit", "page_limit")
DURATION_KEYS = ("duration_minutes", "duration_min", "minutes", "talk_minutes")
MIN_BODY_KEYS = ("min_body_pt", "min_font_pt", "body_min_pt", "min_font_size")


def collect_constraints(case, task_text, template, cfg):
    con = case.get("constraints") or {}
    out = {
        "audience": con.get("audience") or con.get("listeners") or "",
        "duration_minutes": None,
        "slide_limit": None,
        "language": con.get("language") or con.get("lang") or "zh-CN",
        "min_body_pt": None,
        "min_title_pt": None,
        "footer_text": con.get("footer_text") or template.get("footer_text") or "",
        "required_elements": con.get("required_elements") or [],
        "source": {},
    }
    for k in DURATION_KEYS:
        if k in con:
            out["duration_minutes"] = _as_int(con[k])
            out["source"]["duration_minutes"] = f"case.constraints.{k}"
            break
    for k in SLIDE_LIMIT_KEYS:
        if k in con:
            out["slide_limit"] = _as_int(con[k])
            out["source"]["slide_limit"] = f"case.constraints.{k}"
            break
    for k in MIN_BODY_KEYS:
        if k in con:
            out["min_body_pt"] = _as_int(con[k])
            out["source"]["min_body_pt"] = f"case.constraints.{k}"
            break
    for k in ("min_title_pt", "title_min_pt"):
        if k in con:
            out["min_title_pt"] = _as_int(con[k])
            out["source"]["min_title_pt"] = f"case.constraints.{k}"
            break
    # 正文里兜底找约束（task.md / case.task / case.title 不参与硬约束，只做兜底）
    blob = " ".join([task_text or "", str(case.get("task") or ""), str(case.get("title") or "")])
    if out["slide_limit"] is None:
        m = re.search(r"(?:不超过|至多|最多|限|within|at most|max(?:imum)?|≤|<=\s*)(\s*\d{1,3})\s*(?:页|张|slides?)", blob, re.I)
        if m:
            out["slide_limit"] = int(m.group(1))
            out["source"]["slide_limit"] = "task_text"
    if out["duration_minutes"] is None:
        m = re.search(r"(\d{1,3})\s*(?:分钟|min(?:ute)?s?)", blob, re.I)
        if m:
            out["duration_minutes"] = int(m.group(1))
            out["source"]["duration_minutes"] = "task_text"
    if out["min_body_pt"] is None:
        m = re.search(r"(?:正文|body)[^0-9]{0,12}(\d{1,2})\s*(?:pt|磅|号)", blob, re.I)
        if m:
            out["min_body_pt"] = int(m.group(1))
            out["source"]["min_body_pt"] = "task_text"
    if out["slide_limit"] is None:
        out["slide_limit"] = int(cfg.get("default_slide_limit", 14))
        out["source"]["slide_limit"] = "config.default"
    if out["duration_minutes"] is None:
        out["duration_minutes"] = int(cfg.get("default_duration_minutes", 20))
        out["source"]["duration_minutes"] = "config.default"
    if out["min_body_pt"] is None:
        out["min_body_pt"] = int(cfg.get("min_body_pt", 16))
        out["source"]["min_body_pt"] = "config.default"
    if out["min_title_pt"] is None:
        out["min_title_pt"] = int(cfg.get("min_title_pt", 26))
        out["source"]["min_title_pt"] = "config.default"
    return out


def main():
    ap = argparse.ArgumentParser(description="Q8 Step1：读取真实输入（契约/论文/模板/约束）")
    ap.add_argument("--case", help="case.json 路径（默认自动发现 /input/case.json 等）")
    ap.add_argument("--work", default="work", help="中间文件目录")
    ap.add_argument("--config", default=None, help="deck_config.json 路径")
    ap.add_argument("--input-dir", default=None, help="输入目录（默认 case.json 所在目录）")
    ap.add_argument("--paper", default=None, help="显式指定论文路径")
    ap.add_argument("--template", default=None, help="显式指定模板 pptx 路径")
    ap.add_argument("--figures-dir", default=None, help="显式指定插图目录")
    ap.add_argument("--paper-text", default=None,
                    help="显式指定论文纯文本文件（平台文本工具/OCR 输出；按 \\f 或 === PAGE N === 分页）")
    a = ap.parse_args()

    work = os.path.abspath(a.work)
    os.makedirs(work, exist_ok=True)
    cfg_path = a.config or os.path.join(HERE, "..", "assets", "deck_config.json")
    cfg = read_json(cfg_path, {}) or {}

    case_path = find_case(a.case)
    warnings, tools = [], {}
    case = read_json(case_path, {}) if case_path else {}
    if not case_path:
        warnings.append("未找到 case.json，将只依据显式参数与文件扫描")
    case_dir = os.path.dirname(case_path) if case_path else os.getcwd()
    local_in = case.get("local_input_dir") if isinstance(case.get("local_input_dir"), str) else ""
    if a.input_dir:
        input_dir = os.path.abspath(a.input_dir)
    elif local_in and os.path.isdir(local_in):
        input_dir = os.path.abspath(local_in)
    else:
        input_dir = case_dir
    task_md = ""
    for cand in (os.path.join(input_dir, "task.md"), os.path.join(case_dir, "task.md"),
                 "/input/task.md"):
        if os.path.isfile(cand):
            task_md = open(cand, encoding="utf-8", errors="replace").read()
            task_md_path = cand
            break
    else:
        task_md_path = ""
    bases = [input_dir, os.path.dirname(input_dir), case_dir, os.path.dirname(case_dir), os.getcwd()]
    if local_in:
        bases += [local_in, os.path.dirname(local_in)]

    # ---- 契约（动态） ----
    contract, csrc = contract_adapter.find_contract(case) if case else (None, "")
    contract = contract or {}
    write_json(os.path.join(work, "00_contract.json"),
               {"source": csrc, "case_id": case.get("case_id") or case.get("id") or "",
                "fields": contract})

    # ---- 输入定位 ----
    inp = case.get("inputs") or {}
    paper = resolve_path(a.paper, bases) or resolve_path(inp.get("paper") or inp.get("pdf"), bases)
    template = resolve_path(a.template, bases) or resolve_path(inp.get("template"), bases)
    figures_dir = resolve_path(a.figures_dir, bases) or resolve_path(inp.get("figures_dir") or inp.get("figures"), bases)
    if not figures_dir:
        for k in ("fig_dir", "images_dir", "image_dir", "figures_path", "assets_dir"):
            if resolve_path(inp.get(k), bases):
                figures_dir = resolve_path(inp.get(k), bases)
                break
    # 按扩展名扫 case.inputs 的任意键名（不同案例键名可能不同：paper_pdf/source/manuscript/template_pptx...）
    if not paper or not template:
        for k, v in (inp.items() if isinstance(inp, dict) else []):
            if not isinstance(v, str):
                continue
            rp = resolve_path(v, bases)
            if not rp or not os.path.isfile(rp):
                continue
            ext = os.path.splitext(rp)[1].lower()
            kl = str(k).lower()
            if ext == ".pdf" and not paper and "template" not in kl:
                paper = rp
            elif ext == ".pptx" and not template and "start" not in kl and "deck" not in kl and "previous" not in kl:
                template = rp
    # 自动扫描兜底
    if not paper or not template:
        pdfs = sorted(glob.glob(os.path.join(input_dir, "**", "*.pdf"), recursive=True))
        pdfs = [p for p in pdfs if "preview" not in os.path.basename(p).lower()]
        if not paper and pdfs:
            paper = os.path.abspath(pdfs[0])
        pptxs = sorted(glob.glob(os.path.join(input_dir, "**", "*.pptx"), recursive=True))
        if not template and pptxs:
            tpls = [p for p in pptxs if "template" in os.path.basename(p).lower()] or pptxs
            template = os.path.abspath(tpls[0])
        if not figures_dir:
            for cand in (os.path.join(input_dir, "figures"), os.path.join(input_dir, "assets"),
                         os.path.dirname(paper) if paper else ""):
                if cand and os.path.isdir(cand) and any(
                        f.lower().endswith((".png", ".jpg", ".jpeg", ".tif", ".tiff"))
                        for f in os.listdir(cand)):
                    figures_dir = os.path.abspath(cand)
                    break

    # ---- 模板事实 ----
    tpl_info = {"available": False, "error": "未找到模板 pptx"}
    if template and os.path.isfile(template):
        try:
            tpl_info = pptx_lite.template_info(template)
        except Exception as e:  # noqa: BLE001
            tpl_info = {"available": False, "error": f"模板解析失败: {e}"}
    else:
        warnings.append("未找到模板 pptx，将使用默认 16:9 布局")
    write_json(os.path.join(work, "02_template.json"), {"path": template or "", **tpl_info})

    # ---- 论文文本 ----
    pages, backend, note = [], "failed", ""
    paper_text_src = ""
    provided_txt = a.paper_text or resolve_path(
        (inp.get("paper_text") or inp.get("text_file") or inp.get("paper_txt")), bases)
    if provided_txt and os.path.isfile(provided_txt):
        try:
            pages, backend = load_text_file(provided_txt)
            note = f"使用提供的论文纯文本: {os.path.basename(provided_txt)}"
            paper_text_src = os.path.abspath(provided_txt)
            tools["provided_text"] = True
        except OSError as e:  # noqa: BLE001
            warnings.append(f"读取 --paper-text 失败: {e}")
    elif paper and os.path.isfile(paper):
        pages, backend, note = extract_pages(paper, tools)
        if backend == "failed":
            warnings.append(f"论文文本提取失败: {note}")
    else:
        warnings.append("未找到论文文件（pdf/tex/txt）")
    if not [p for p in pages if p.strip()]:
        # 兜底：输入目录里的长 txt（排除 task.md / README）
        cands = []
        for root in (input_dir, os.path.dirname(paper) if paper else ""):
            if not root or not os.path.isdir(root):
                continue
            for f in sorted(os.listdir(root)):
                if not f.lower().endswith(".txt"):
                    continue
                if f.lower() in ("task.md", "readme.txt", "requirements.txt"):
                    continue
                fp = os.path.join(root, f)
                try:
                    if os.path.getsize(fp) >= 800:
                        cands.append(fp)
                except OSError:
                    pass
        if cands:
            try:
                pages, backend2 = load_text_file(cands[0])
                if [p for p in pages if p.strip()]:
                    backend = backend2 + "_fallback"
                    note = f"PDF 提取不可用，改用输入目录文本 {os.path.basename(cands[0])}"
                    paper_text_src = os.path.abspath(cands[0])
                    warnings.append(note)
            except OSError:
                pass
    write_json(os.path.join(work, "paper_pages.json"),
               {"path": paper or "", "text_source": paper_text_src, "backend": backend,
                "note": note, "pages": pages})
    with open(os.path.join(work, "paper.txt"), "w", encoding="utf-8") as f:
        for i, p in enumerate(pages, 1):
            f.write(f"\n=== PAGE {i} ===\n{p}\n")

    constraints = collect_constraints(case, task_md, tpl_info, cfg)
    contract_names = list(contract.keys())
    inputs = {
        "case_path": case_path or "",
        "case_id": case.get("case_id") or case.get("id") or "",
        "input_dir": input_dir,
        "task_md_path": task_md_path,
        "paper": paper or "",
        "template": template or "",
        "figures_dir": figures_dir or "",
        "starting_deck": resolve_path(inp.get("starting_deck"), bases) if inp.get("starting_deck") else None,
        "expected_outputs_note": "output_contract 字段在运行时读取；result.json 必须覆盖全部字段并带 case_id",
        "contract_fields": contract_names,
        "constraints": constraints,
        "paper_extract": {"backend": backend, "pages": len(pages), "note": note,
                          "text_source": paper_text_src,
                          "chars": sum(len(p) for p in pages)},
        "template_info": {"available": bool(tpl_info.get("available")),
                          "by": os.path.basename(template) if template else "",
                          "slide_width": tpl_info.get("slide_width", 0),
                          "slide_height": tpl_info.get("slide_height", 0),
                          "layouts": tpl_info.get("layout_names", []),
                          "footer_text": tpl_info.get("footer_text", ""),
                          "sample_slides": tpl_info.get("sample_slides", 0)},
        "tools": {"pdftotext": bool(shutil.which("pdftotext")),
                  "pdfimages": bool(shutil.which("pdfimages")),
                  "pdftoppm": bool(shutil.which("pdftoppm")),
                  "soffice": bool(shutil.which("soffice") or shutil.which("libreoffice")),
                  "python": sys.version.split()[0], **tools},
        "warnings": warnings,
        "status": "success" if (paper and template and pages) else "partial",
    }
    write_json(os.path.join(work, "01_inputs.json"), inputs)
    print(f"[inspect_inputs] case={case_path or '-'} paper={paper or '-'} template={template or '-'}")
    print(f"[inspect_inputs] contract fields={contract_names} pages={len(pages)} backend={backend}")
    print(f"[inspect_inputs] constraints={json.dumps(constraints, ensure_ascii=False)}")
    if warnings:
        print("[inspect_inputs] warnings:", "; ".join(warnings))


if __name__ == "__main__":
    main()
