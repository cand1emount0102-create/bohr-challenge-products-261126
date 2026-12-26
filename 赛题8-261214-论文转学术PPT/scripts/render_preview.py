# -*- coding: utf-8 -*-
"""Step 6 渲染预览：deck.pptx → PDF（+ 可选逐页 PNG），并如实记录 render_log。

后端按可用性依次尝试（每次尝试都记入 render_log.attempts / degrade_chain）：
  1. LibreOffice：soffice/libreoffice --headless --convert-to pdf
  2. PowerPoint COM（Windows）：导出 PDF（真实 Office 渲染）
  3. 外部已渲染 PDF：--pre-rendered-pdf 或环境变量 Q8_PRE_RENDERED_PDF（平台 office-renderer 工具产出的 PDF）
  4. 都没有 → render_log.status="no_renderer"，不写任何 preview.pdf（不输出 "?" 占位假预览）
  5. --allow-fallback-pdf（仅本地调试）：内置轻量 PDF，status="partial"

无论哪个后端，render_log 都记录真实使用的工具、文件、字体、时间与降级说明；
不会声称做过未执行的软件渲染。
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import zlib
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import pptx_lite  # noqa: E402


def load_json(p, default=None):
    try:
        return json.load(open(p, encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def run(cmd, cwd=None, timeout=240):
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=timeout, cwd=cwd)
        return r.returncode, r.stdout.decode("utf-8", errors="replace"), r.stderr.decode("utf-8", errors="replace")
    except Exception as e:  # noqa: BLE001
        return -1, "", str(e)


def find_soffice():
    for name in ("soffice", "libreoffice", "soffice.exe"):
        p = shutil.which(name)
        if p:
            return p
    cands = [
        r"C:\Program Files\LibreOffice\program\soffice.exe",
        r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
        "/usr/bin/soffice", "/usr/lib/libreoffice/program/soffice",
        "/opt/libreoffice/program/soffice", "/Applications/LibreOffice.app/Contents/MacOS/soffice",
    ]
    for c in cands:
        if os.path.isfile(c):
            return c
    return None


def try_libreoffice(deck, out_pdf):
    exe = find_soffice()
    if not exe:
        return None, "未找到 soffice/libreoffice"
    tmp = tempfile.mkdtemp(prefix="q8lo_")
    try:
        # 复制到 ASCII 临时路径，避免非 ASCII 路径问题
        src = os.path.join(tmp, "deck.pptx")
        shutil.copyfile(deck, src)
        profile = "file:///" + os.path.join(tmp, "profile").replace("\\", "/")
        rc, out, err = run([exe, f"-env:UserInstallation={profile}", "--headless", "--convert-to", "pdf",
                            "--outdir", tmp, src], timeout=240)
        got = os.path.join(tmp, "deck.pdf")
        if rc == 0 and os.path.isfile(got) and os.path.getsize(got) > 100:
            shutil.copyfile(got, out_pdf)
            return {"backend": "libreoffice", "tool": os.path.basename(exe),
                    "command": f"{os.path.basename(exe)} --headless --convert-to pdf"}, ""
        return None, f"LibreOffice 转换失败 rc={rc}: {(err or out)[:160]}"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def try_powerpoint_com(deck, out_pdf):
    if os.name != "nt":
        return None, "非 Windows 环境，无 PowerPoint COM"
    ps = r"""
param([string]$src,[string]$dst)
$ErrorActionPreference='Stop'
try {
  $ppt = New-Object -ComObject PowerPoint.Application
  $pres = $ppt.Presentations.Open($src, $true, $false, $false)
  $pres.SaveAs($dst, 32)
  $pres.Close()
  $ppt.Quit()
  exit 0
} catch {
  try { if ($ppt) { $ppt.Quit() } } catch {}
  Write-Output ("ERR: " + $_.Exception.Message)
  exit 1
}
"""
    tmp = tempfile.mkdtemp(prefix="q8ppt_")
    try:
        src = os.path.join(tmp, "deck.pptx")
        dst = os.path.join(tmp, "preview.pdf")
        shutil.copyfile(deck, src)
        script = os.path.join(tmp, "export.ps1")
        with open(script, "w", encoding="utf-8-sig") as f:
            f.write(ps)
        rc, out, err = run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script, src, dst],
                           timeout=240)
        if rc == 0 and os.path.isfile(dst) and os.path.getsize(dst) > 100:
            shutil.copyfile(dst, out_pdf)
            return {"backend": "powerpoint-com", "tool": "PowerPoint.Application (COM)",
                    "command": "Presentations.Open + SaveAs(PDF, 32)"}, ""
        return None, f"PowerPoint COM 导出失败 rc={rc}: {(out or err)[:180]}"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _pdf_escape_ascii(s):
    out = []
    for ch in str(s):
        o = ord(ch)
        if 32 <= o <= 126:
            out.append("\\" + ch if ch in "()\\" else ch)
        else:
            out.append("?")
    return "".join(out)


def builtin_pdf(spec, out_pdf):
    """极简 PDF：每页 960x540，标题 + 要点（仅 ASCII 可编码字符，其余以 ? 占位）。"""
    slides = (spec or {}).get("slides") or []
    objs = []

    def add_obj(data: bytes):
        objs.append(data)
        return len(objs)

    font_r = add_obj(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    font_b = add_obj(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")
    pages_id_placeholder = len(objs) + 1
    add_obj(b"placeholder")  # Pages
    page_ids = []
    for sl in slides:
        lines = [(str(sl.get("title") or ""), 20, True)]
        if sl.get("subtitle"):
            lines.append((str(sl.get("subtitle")), 13, False))
        for b in sl.get("bullets") or []:
            lines.append(("• " + str(b), 12, False))
        content = ["BT"]
        y = 500
        for text, sz, bold in lines:
            # 简单折行
            max_chars = int(880 / (sz * 0.52))
            chunks = [text[i:i + max_chars] for i in range(0, max(1, len(text)), max_chars)] or [""]
            for ch in chunks:
                content.append(f"/{'F2' if bold else 'F1'} {sz} Tf 1 0 0 1 40 {y} Tm ({_pdf_escape_ascii(ch)}) Tj")
                y -= sz + 7
                if y < 40:
                    break
            if y < 40:
                break
        content.append("ET")
        stream = "\n".join(content).encode("latin-1", errors="replace")
        comp = zlib.compress(stream)
        cid = add_obj(b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(comp) + comp + b"\nendstream")
        pid = add_obj((f"<< /Type /Page /Parent {pages_id_placeholder} 0 R /MediaBox [0 0 960 540] "
                       f"/Resources << /Font << /F1 {font_r} 0 R /F2 {font_b} 0 R >> >> "
                       f"/Contents {cid} 0 R >>").encode())
        page_ids.append(pid)
    kids = " ".join(f"{p} 0 R" for p in page_ids)
    objs[pages_id_placeholder - 1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode()
    catalog_id = add_obj(f"<< /Type /Catalog /Pages {pages_id_placeholder} 0 R >>".encode())
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for i, data in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + data + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n".encode()
    out += b"0000000000 65535 f \n"
    for off in offsets[1:]:
        out += f"{off:010d} 00000 n \n".encode()
    out += (f"trailer\n<< /Size {len(objs) + 1} /Root {catalog_id} 0 R >>\nstartxref\n{xref}\n%%EOF\n").encode()
    open(out_pdf, "wb").write(bytes(out))
    return {"backend": "builtin-minimal-pdf", "tool": "q8 builtin PDF writer",
            "command": "builtin_pdf(spec)"}, "无 LibreOffice/PowerPoint：使用内置轻量 PDF 兜底（不嵌入中文与图片，仅保证可打开与页数）"


def render_pngs(pdf_path, outdir, max_pages=14):
    if not shutil.which("pdftoppm"):
        return [], "未找到 pdftoppm，跳过 PNG 预览"
    tmp = tempfile.mkdtemp(prefix="q8png_")
    try:
        src = os.path.join(tmp, "p.pdf")
        shutil.copyfile(pdf_path, src)
        rc, out, err = run(["pdftoppm", "-png", "-r", "72", src, os.path.join(tmp, "slide")], timeout=180)
        files = sorted(glob.glob(os.path.join(tmp, "slide*.png")))[:max_pages]
        got = []
        os.makedirs(outdir, exist_ok=True)
        for i, f in enumerate(files, 1):
            dst = os.path.join(outdir, f"preview_slide{i:02d}.png")
            shutil.copyfile(f, dst)
            got.append(dst.replace("\\", "/"))
        if not got:
            return [], f"pdftoppm 未产出 PNG: {(err or out)[:120]}"
        return got, ""
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser(description="Q8 Step6：渲染 PDF/PNG 预览并记录 render_log")
    ap.add_argument("--deck", default="output/deck.pptx")
    ap.add_argument("--spec", default="work/deck_spec.json")
    ap.add_argument("--outdir", default="output")
    ap.add_argument("--report", default="work/render_log.json")
    ap.add_argument("--no-png", action="store_true")
    ap.add_argument("--allow-fallback-pdf", action="store_true",
                    help="仅本地调试：无渲染器时用内置轻量 PDF 兜底（默认关闭，无渲染器时 status=no_renderer）")
    ap.add_argument("--pre-rendered-pdf", default=None,
                    help="外部渲染器（如平台 office-renderer 工具）导出的 PDF 路径")
    a = ap.parse_args()
    deck = os.path.abspath(a.deck)
    outdir = os.path.abspath(a.outdir)
    os.makedirs(outdir, exist_ok=True)
    out_pdf = os.path.join(outdir, "preview.pdf")
    t0 = time.time()
    doc = pptx_lite.parse_pptx(deck)
    if not doc.get("valid"):
        sys.exit(f"deck 无法解析: {doc.get('error')}")
    fonts = sorted({f for s in doc["slides"] for f in s.get("fonts", set())} |
                   {"Calibri", "Microsoft YaHei"})
    warnings = []
    attempts = []

    def _attempt(backend, ok, note=""):
        attempts.append({"backend": backend, "ok": bool(ok), "note": "" if ok else note})

    info, note = try_libreoffice(deck, out_pdf)
    _attempt("libreoffice", bool(info), note)
    if not info:
        warnings.append(note)
        info, note = try_powerpoint_com(deck, out_pdf)
        _attempt("powerpoint-com", bool(info), note)
    if not info:
        warnings.append(note)
        pre = a.pre_rendered_pdf or os.environ.get("Q8_PRE_RENDERED_PDF") or ""
        if pre and os.path.isfile(pre):
            try:
                shutil.copyfile(pre, out_pdf)
                ok = open(out_pdf, "rb").read(5) == b"%PDF-"
                if ok:
                    info = {"backend": "external_renderer", "tool": os.path.basename(pre),
                            "command": "pre-rendered pdf provided by caller (office-renderer tool)"}
                else:
                    os.remove(out_pdf)
                _attempt("external_renderer", bool(ok), "" if ok else "提供的 PDF 头部非法")
            except OSError as e:  # noqa: BLE001
                _attempt("external_renderer", False, str(e))
        else:
            _attempt("external_renderer", False, "未提供 --pre-rendered-pdf / Q8_PRE_RENDERED_PDF")
    spec = None
    if not info and a.allow_fallback_pdf:
        spec = load_json(os.path.abspath(a.spec), {})
        info, note = builtin_pdf(spec, out_pdf)
        if note:
            warnings.append(note)
        _attempt("builtin-minimal-pdf", bool(info), note)
    if not info:
        # 诚实降级：不生成 preview.pdf / PNG，清理上一次可能残留的预览文件
        for f in [out_pdf] + glob.glob(os.path.join(outdir, "preview_slide*.png")):
            try:
                if os.path.isfile(f):
                    os.remove(f)
            except OSError:
                pass
        warnings.append("当前环境无 LibreOffice / PowerPoint COM / 外部渲染器：未生成预览；"
                        "render_log.status=no_renderer（如需预览请在有渲染器的环境复跑，或用 --pre-rendered-pdf 提供）")
        log = {
            "backend": "none",
            "tool": "",
            "command": "",
            "version": "q8-render-v2",
            "deck": deck.replace("\\", "/"),
            "deck_slides": doc.get("slide_count", 0),
            "files": [],
            "output_files": [],
            "pdf_pages": 0,
            "pages_match": None,
            "fonts": fonts,
            "font_policy": "latin 用模板主题 minor 字体，中文用 Microsoft YaHei（未安装时由 Office 回退）",
            "generated_at": datetime.now().astimezone().replace(microsecond=0).isoformat(),
            "duration_sec": round(time.time() - t0, 2),
            "attempts": attempts,
            "degrade_chain": [{"stage": "render", "fallback": x["backend"], "reason": x["note"]}
                              for x in attempts],
            "warnings": warnings,
            "status": "no_renderer",
        }
        rp = os.path.abspath(a.report)
        os.makedirs(os.path.dirname(rp), exist_ok=True)
        json.dump(log, open(rp, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        print(f"[render_preview] backend=none status=no_renderer deck_slides={doc.get('slide_count')} "
              f"(未生成 preview.pdf；其余产物照常交付)")
        for w in warnings:
            print("   note:", w)
        return

    pdf_info = {"path": out_pdf.replace("\\", "/"), "bytes": os.path.getsize(out_pdf),
                "pages": 0, "valid": False}
    head = open(out_pdf, "rb").read(8)
    pdf_info["valid"] = head[:5] == b"%PDF-"
    pdf_info["pages"] = pdf_pages(out_pdf)
    pngs = []
    if not a.no_png:
        pngs, pnote = render_pngs(out_pdf, outdir)
        if pnote:
            warnings.append(pnote)
    outputs = [pdf_info] + [{"path": p, "type": "png",
                             "bytes": os.path.getsize(p) if os.path.isfile(p) else 0} for p in pngs]
    status = "partial" if info["backend"] == "builtin-minimal-pdf" else "ok"
    log = {
        "backend": info["backend"],
        "tool": info["tool"],
        "command": info.get("command", ""),
        "version": "q8-render-v2",
        "deck": deck.replace("\\", "/"),
        "deck_slides": doc.get("slide_count", 0),
        "files": [o["path"] for o in outputs],
        "output_files": outputs,
        "pdf_pages": pdf_info["pages"],
        "pages_match": pdf_info["pages"] == doc.get("slide_count", 0),
        "fonts": fonts,
        "font_policy": "latin 用模板主题 minor 字体，中文用 Microsoft YaHei（未安装时由 Office 回退）",
        "generated_at": datetime.now().astimezone().replace(microsecond=0).isoformat(),
        "duration_sec": round(time.time() - t0, 2),
        "attempts": attempts,
        "degrade_chain": ([{"stage": "render", "fallback": x["backend"], "reason": x["note"]}
                           for x in attempts if not x["ok"]] +
                          ([{"stage": "render", "fallback": "builtin-minimal-pdf", "reason": "仅本地调试允许兜底"}] if status == "partial" else [])),
        "warnings": warnings,
        "status": status,
    }
    rp = os.path.abspath(a.report)
    os.makedirs(os.path.dirname(rp), exist_ok=True)
    json.dump(log, open(rp, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"[render_preview] backend={log['backend']} pdf_pages={pdf_info['pages']} "
          f"deck_slides={doc.get('slide_count')} pngs={len(pngs)} status={log['status']}")
    for w in warnings:
        print("   note:", w)


def pdf_pages(path):
    try:
        raw = open(path, "rb").read()
    except OSError:
        return 0
    if raw[:5] != b"%PDF-":
        return 0
    import re
    n = len(re.findall(rb"/Type\s*/Page(?![sA-Za-z])", raw))
    if n:
        return n
    m = re.search(rb"/Count\s+(\d+)", raw)
    return int(m.group(1)) if m else 0


if __name__ == "__main__":
    main()
