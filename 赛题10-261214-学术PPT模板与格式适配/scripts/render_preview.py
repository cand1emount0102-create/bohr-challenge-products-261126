# -*- coding: utf-8 -*-
"""Step 4：真实渲染预览（pptx -> PDF/PNG）。优先 LibreOffice，其次 Windows PowerPoint COM。

工具缺失或渲染失败时：如实写 render_log.tool_missing=true 与 tried 列表，
不生成假 PDF/PNG，由上层把 status 标为 partial。

用法:
    python scripts/render_preview.py --deck output/deck.pptx --work work --out-dir output
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import pptx_lib as pl  # noqa: E402


def _now():
    return datetime.now().astimezone().replace(microsecond=0).isoformat()


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()[:16]


def _try_soffice(deck: str, out_dir: str, tried: list):
    exe = shutil.which("soffice") or shutil.which("libreoffice")
    if not exe:
        tried.append("soffice/libreoffice: not found")
        return None, None
    deck_abs = os.path.abspath(deck)
    out_abs = os.path.abspath(out_dir)
    pdf = os.path.join(out_abs, os.path.splitext(os.path.basename(deck_abs))[0] + ".pdf")
    cmds = [[exe, "--headless", "--norestore", "--convert-to", "pdf", "--outdir", out_abs, deck_abs]]
    if os.name != "nt":
        # 容器内 HOME 可能只读/并发锁：独立用户配置目录，失败再退回默认配置
        cmds.insert(0, [exe, "-env:UserInstallation=file:///tmp/lo_profile_q10",
                        "--headless", "--norestore", "--convert-to", "pdf", "--outdir", out_abs, deck_abs])
    for cmd in cmds:
        if os.path.isfile(pdf):
            try:
                os.remove(pdf)
            except OSError:
                pass
        try:
            r = subprocess.run(cmd, capture_output=True, timeout=240)
        except Exception as e:  # noqa: BLE001
            tried.append(f"soffice failed: {e}")
            continue
        if r.returncode == 0 and os.path.isfile(pdf):
            return pdf, "libreoffice headless"
        tried.append(f"soffice rc={r.returncode}: {(r.stderr or b'')[:100]!r}")
    return None, None


def _try_powerpoint_com(deck: str, out_dir: str, tried: list):
    ps = shutil.which("powershell") or shutil.which("powershell.exe")
    if not ps or os.name != "nt":
        tried.append("powerpoint COM: 非 Windows 或无 powershell")
        return None, None
    deck = os.path.abspath(deck)
    pdf = os.path.join(os.path.abspath(out_dir), "preview.pdf")
    if os.path.isfile(pdf):
        try:
            os.remove(pdf)
        except OSError:
            pass
    script = (
        "$ErrorActionPreference='Stop';"
        f"$src='{deck.replace(chr(39), chr(39) * 2)}';$dst='{pdf.replace(chr(39), chr(39) * 2)}';"
        "$app=New-Object -ComObject PowerPoint.Application;"
        "$pres=$app.Presentations.Open($src,$true,$false,$false);"
        "$pres.SaveAs($dst,32);$pres.Close();$app.Quit();"
    )
    try:
        r = subprocess.run([ps, "-NoProfile", "-Command", script], capture_output=True, timeout=240)
        if r.returncode == 0 and os.path.isfile(pdf) and pl.page_count_pdf(pdf) > 0:
            return pdf, "powerpoint COM (Windows)"
        err = (r.stderr or b"")
        try:
            msg = err.decode("gbk", errors="replace")
        except Exception:  # noqa: BLE001
            msg = str(err)
        tried.append(f"powerpoint COM rc={r.returncode}: {msg[:160].strip()}")
    except Exception as e:  # noqa: BLE001
        tried.append(f"powerpoint COM failed: {e}")
    return None, None


def _try_pdftoppm(pdf: str, out_dir: str, tried: list):
    exe = shutil.which("pdftoppm")
    if not exe:
        tried.append("pdftoppm: not found (PNG 预览跳过)")
        return []
    out_dir = os.path.abspath(out_dir)
    prefix = os.path.join(out_dir, "_pg")
    try:
        subprocess.run([exe, "-png", "-r", "90", pdf, prefix], capture_output=True, timeout=120)
    except Exception as e:  # noqa: BLE001
        tried.append(f"pdftoppm failed: {e}")
        return []
    pngs = []
    for fn in sorted(os.listdir(out_dir)):
        if fn.startswith("_pg") and fn.endswith(".png"):
            num = "".join(ch for ch in fn[len("_pg"):] if ch.isdigit())
            dst = f"preview_slide{int(num):02d}.png" if num else f"preview_{fn}"
            os.replace(os.path.join(out_dir, fn), os.path.join(out_dir, dst))
            pngs.append(dst)
    return sorted(pngs)


def _detect_fonts():
    req = ["Calibri", "Microsoft YaHei"]
    found = []
    try:
        if os.name == "nt":
            fdir = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
            files = {f.lower() for f in os.listdir(fdir)} if os.path.isdir(fdir) else set()
            mapping = {"calibri": "calibri.ttf", "microsoft yahei": "msyh.ttc"}
            for name in req:
                if mapping.get(name.lower(), "") in files:
                    found.append(name)
        else:
            r = subprocess.run(["fc-list", ":family"], capture_output=True, timeout=20)
            blob = r.stdout.decode("utf-8", errors="replace").lower()
            for name in req:
                if name.lower() in blob:
                    found.append(name)
    except Exception:  # noqa: BLE001
        pass
    return {"requested": req, "found": found}


def render(deck: str, out_dir: str, work_dir: str, force_backend: str = "auto",
           outline: dict | None = None, template: str = "", figures_dir: str = "") -> dict:
    os.makedirs(out_dir, exist_ok=True)
    os.makedirs(work_dir, exist_ok=True)
    tried = []
    pdf, backend, native = None, "", False
    if force_backend in ("auto", "soffice"):
        pdf, backend = _try_soffice(deck, out_dir, tried)
    if not pdf and force_backend in ("auto", "com"):
        if os.name == "nt" and (shutil.which("powershell") or shutil.which("powershell.exe")):
            pdf, backend = _try_powerpoint_com(deck, out_dir, tried)
    native = bool(pdf)
    log = {"backend": backend or "none", "tool_missing": not native, "native_render": native,
           "tried": tried, "output_files": [], "pages": 0, "fonts": _detect_fonts(),
           "timestamp": _now(), "version": "2.0", "source_deck": os.path.basename(deck),
           "deck_sha256_16": _sha256(deck)}
    if pdf:
        want = os.path.join(out_dir, "preview.pdf")
        if os.path.abspath(pdf) != os.path.abspath(want):
            if os.path.isfile(want):
                os.remove(want)
            os.replace(pdf, want)
        log["output_files"].append("preview.pdf")
        log["pages"] = pl.page_count_pdf(want)
        pngs = _try_pdftoppm(want, out_dir, tried) if force_backend in ("auto", "soffice", "com") else []
        log["output_files"].extend(pngs)
        log["png_pages"] = len(pngs)
    # 同源轻量兜底：原生渲染不可用，或只出了 PDF 没有 PNG
    if outline and template and (not native or not log.get("png_pages")):
        import stdlib_preview as sp  # 懒加载，避免影响纯标准库环境
        tf = pl.inspect_template_file(template)
        res = sp.render(outline, tf, figures_dir, out_dir, write_pdf_file=not native)
        if not native:
            log["backend"] = res["backend"]
            log["output_files"] = ([res["pdf"]] if res["pdf"] else []) + res["pngs"]
            log["pages"] = res["pages"]
            log["png_pages"] = len(res["pngs"])
            log["fallback_note"] = "同源版式与素材的轻量 PDF/PNG，非 PowerPoint/LibreOffice 原生渲染"
        elif not log.get("png_pages"):
            log["output_files"].extend(res["pngs"])
            log["png_pages"] = len(res["pngs"])
            log["png_backend"] = res["backend"]
            log["fallback_note"] = "原生 PDF 由 LibreOffice/PowerPoint 生成；PNG 为同源轻量布局渲染"
    json.dump(log, open(os.path.join(work_dir, "render_log.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    return log


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--deck", required=True)
    ap.add_argument("--work", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--backend", default="auto", choices=["auto", "soffice", "com"])
    a = ap.parse_args()
    log = render(a.deck, a.out_dir, a.work, a.backend)
    if log["tool_missing"]:
        print(f"[render_preview] 渲染工具不可用，已如实记录: {log['tried']}")
        sys.exit(2)
    print(f"[render_preview] {log['backend']}: {log['pages']} 页 -> {log['output_files']}")


if __name__ == "__main__":
    main()
