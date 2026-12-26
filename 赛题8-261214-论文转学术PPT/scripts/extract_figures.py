# -*- coding: utf-8 -*-
"""Step 3 从真实 PDF 定位并抽取插图（优先 pdfimages，按页/题注顺序对齐编号）。

为什么不能按文件名猜：论文里的 Figure 编号 ≠ 素材文件名（例如 Fig. 2 可能是 fig1_schematic.png）。
本脚本以 PDF 页面与题注顺序为准；pdfimages 不可用时才退化为 figures_dir 文件名模糊匹配，并写明方法。

输出：work/figures/*.png 与 work/figures_map.json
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
import pptx_lite  # noqa: E402


def run(cmd, timeout=120, cwd=None):
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=timeout, cwd=cwd)
        return r.returncode, r.stdout.decode("utf-8", errors="replace"), r.stderr.decode("utf-8", errors="replace")
    except Exception as e:  # noqa: BLE001
        return -1, "", str(e)


def parse_pdfimages_list(out):
    rows = []
    for line in out.splitlines():
        parts = line.split()
        if len(parts) < 6 or not parts[0].isdigit():
            continue
        try:
            page, num = int(parts[0]), int(parts[1])
            if parts[2] != "image":
                continue
            w, h = int(parts[3]), int(parts[4])
        except (ValueError, IndexError):
            continue
        rows.append({"page": page, "num": num, "width": w, "height": h})
    return rows


def extract_pdfimages(paper, figures, work):
    import tempfile
    # pdfimages 在 Windows 下对非 ASCII 路径不稳定：复制到 ASCII 临时目录再跑
    tmp = tempfile.mkdtemp(prefix="q8img_")
    local_pdf = os.path.join(tmp, "paper.pdf")
    try:
        shutil.copyfile(paper, local_pdf)
    except OSError as e:
        return {}, f"复制论文到临时目录失败: {e}"
    rc, out, err = run(["pdfimages", "-list", local_pdf])
    if rc != 0:
        shutil.rmtree(tmp, ignore_errors=True)
        return {}, f"pdfimages -list 失败: {err[:120]}"
    rows = parse_pdfimages_list(out)
    by_page = {}
    for r in rows:
        by_page.setdefault(r["page"], []).append(r)
    caps_by_page = {}
    for f in figures:
        caps_by_page.setdefault(int(f["page"]), []).append(f)
    res, warns = {}, []
    for page, caps in caps_by_page.items():
        imgs = sorted(by_page.get(page, []), key=lambda x: x["num"])
        if not imgs:
            warns.append(f"p{page} 有题注但 PDF 该页未找到位图（可能是矢量图）")
            continue
        prefix = f"p{page}"
        rc, out, err = run(["pdfimages", "-png", "-f", str(page), "-l", str(page), local_pdf, prefix], cwd=tmp)
        files = sorted(glob.glob(os.path.join(tmp, prefix + "*.png")))
        if rc != 0 or not files:
            warns.append(f"p{page} pdfimages 提取失败: {err[:100]}")
            continue
        if len(files) != len(imgs):
            # 可能含 smask，按数量截断/记录
            warns.append(f"p{page} 提取文件数 {len(files)} 与位图数 {len(imgs)} 不一致，按顺序取前 {min(len(files), len(imgs))} 个")
        if len(caps) == 1:
            pick = files[0]
            if len(files) > 1:
                pick = max(files, key=os.path.getsize)
            keep = os.path.join(work, "_imgs", os.path.basename(pick))
            os.makedirs(os.path.dirname(keep), exist_ok=True)
            shutil.copyfile(pick, keep)
            res[caps[0]["ref"]] = {"file": keep, "page": page, "method": "pdfimages"}
        elif len(caps) == len(imgs) == len(files):
            for cap, fp in zip(sorted(caps, key=lambda x: x["number"]), files):
                keep = os.path.join(work, "_imgs", os.path.basename(fp))
                os.makedirs(os.path.dirname(keep), exist_ok=True)
                shutil.copyfile(fp, keep)
                res[cap["ref"]] = {"file": keep, "page": page, "method": "pdfimages"}
        else:
            for cap, fp in zip(sorted(caps, key=lambda x: x["number"]), files):
                keep = os.path.join(work, "_imgs", os.path.basename(fp))
                os.makedirs(os.path.dirname(keep), exist_ok=True)
                shutil.copyfile(fp, keep)
                res[cap["ref"]] = {"file": keep, "page": page, "method": "pdfimages-order"}
            warns.append(f"p{page} 题注 {len(caps)} 个 / 位图 {len(files)} 个，按顺序配对，可能不完整")
    shutil.rmtree(tmp, ignore_errors=True)
    return res, "; ".join(warns)


def extract_pymupdf(paper, figures, work):
    """PyMuPDF 抽嵌入图（三档之一；不可用时返回空）。按图在页面上的位置（上→下、左→右）排序配对题注。"""
    try:
        import fitz  # type: ignore
    except Exception:
        return {}, "pymupdf 不可用"
    try:
        doc = fitz.open(paper)
    except Exception as e:  # noqa: BLE001
        return {}, f"pymupdf 打开失败: {e}"
    caps_by_page = {}
    for f in figures:
        caps_by_page.setdefault(int(f["page"]), []).append(f)
    res, warns = {}, []
    img_dir = os.path.join(work, "_imgs")
    os.makedirs(img_dir, exist_ok=True)
    try:
        for page, caps in caps_by_page.items():
            if page < 1 or page > len(doc):
                continue
            pg = doc[page - 1]
            infos = []
            for item in pg.get_images(full=True):
                xref = item[0]
                try:
                    rects = pg.get_image_rects(xref)
                except Exception:
                    rects = []
                if not rects:
                    continue
                r = max(rects, key=lambda x: (x.x1 - x.x0) * (x.y1 - x.y0))
                w, h = (r.x1 - r.x0), (r.y1 - r.y0)
                if w < 40 or h < 40:
                    continue
                infos.append({"xref": xref, "w": w, "h": h, "y0": r.y0, "x0": r.x0})
            if not infos:
                warns.append(f"p{page} 有题注但 PyMuPDF 未找到嵌入图（可能是矢量图）")
                continue
            infos.sort(key=lambda z: (round(z["y0"] / 30), z["x0"]))
            caps_sorted = sorted(caps, key=lambda x: x["number"])
            for i, info in enumerate(infos):
                try:
                    data = doc.extract_image(info["xref"])
                except Exception:
                    continue
                ext = data.get("ext", "png")
                dst = os.path.join(img_dir, f"mu_p{page}_{i}.{ext}")
                with open(dst, "wb") as fh:
                    fh.write(data["image"])
                if len(caps_sorted) == 1:
                    if info["w"] * info["h"] >= max(z["w"] * z["h"] for z in infos):
                        res[caps_sorted[0]["ref"]] = {"file": dst, "page": page, "method": "pymupdf"}
                elif len(caps_sorted) == len(infos):
                    res[caps_sorted[i]["ref"]] = {"file": dst, "page": page, "method": "pymupdf"}
                elif i < len(caps_sorted):
                    res[caps_sorted[i]["ref"]] = {"file": dst, "page": page, "method": "pymupdf-order"}
    finally:
        try:
            doc.close()
        except Exception:
            pass
    return res, "; ".join(warns)


SYN = {
    "schematic": ("schematic", "scheme", "illustration", "synthesis", "fig1"),
    "structure": ("structure", "exafs", "xps", "xrd", "sem", "tem", "spectr", "fig2"),
    "optical": ("optical", "uv", "absorp", "pl", "photo", "fig3"),
    "performance": ("performance", "yield", "activ", "selectiv", "fig4"),
    "mechanism": ("mechanism", "dft", "drifts", "pathway", "energy", "fig5"),
    "stability": ("stability", "cycle", "isotope", "recycl", "fig6"),
}


def fuzzy_match(figures, figdir):
    files = []
    if figdir and os.path.isdir(figdir):
        for f in sorted(os.listdir(figdir)):
            if f.lower().endswith((".png", ".jpg", ".jpeg", ".tif", ".tiff")):
                files.append(os.path.join(figdir, f))
    res, warns = {}, []
    used = set()
    for f in figures:
        cap = (f.get("caption") or "").lower()
        fname = ""
        toks = [t for t in re.findall(r"[a-z]{4,}", cap) if t not in ("with", "from", "that", "this", "show", "shows", "versus", "between")]
        best, best_score = None, -1.0
        for p in files:
            if p in used:
                continue
            base = os.path.basename(p).lower()
            score = sum(1 for t in set(toks) if t in base or base.split(".")[0].find(t[:5]) >= 0)
            for k, syn in SYN.items():
                if k in fname or any(s in cap for s in syn):
                    pass
            # 按关键词族加权
            fam_hit_cap = [k for k, syn in SYN.items() if any(s in cap for s in syn)]
            fam_hit_file = [k for k, syn in SYN.items() if any(s in base for s in syn)]
            score += 3 * len(set(fam_hit_cap) & set(fam_hit_file))
            if f.get("type") == "schematic" and ("schematic" in base or "scheme" in base):
                score += 4
            if "fig%d" % int(f.get("number", -1)) in base.replace("_", "").replace("-", ""):
                score += 1.5
            if score > best_score:
                best, best_score = p, score
        if best and best_score > 0:
            res[f["ref"]] = {"file": best, "page": f["page"], "method": "figures_dir_fuzzy", "score": best_score}
            used.add(best)
        else:
            warns.append(f"{f['ref']} 未匹配到插图文件")
    return res, "; ".join(warns)


def main():
    ap = argparse.ArgumentParser(description="Q8 Step3：论文插图抽取与编号对齐")
    ap.add_argument("--work", default="work")
    a = ap.parse_args()
    work = os.path.abspath(a.work)
    inp = json.load(open(os.path.join(work, "01_inputs.json"), encoding="utf-8"))
    ana = json.load(open(os.path.join(work, "paper_analysis.json"), encoding="utf-8"))
    figures = ana.get("figures") or []
    paper = inp.get("paper") or ""
    figdir = inp.get("figures_dir") or ""
    outdir = os.path.join(work, "figures")
    os.makedirs(outdir, exist_ok=True)
    warnings = []
    found, method = {}, "none"
    chain = []
    if paper.lower().endswith(".pdf") and figures:
        # 档 1：PyMuPDF 抽嵌入图（若环境安装了 fitz）
        mu, mnote = extract_pymupdf(paper, figures, work)
        if mu:
            found.update(mu)
            method = "pymupdf"
            chain.append("pymupdf")
        elif mnote and "不可用" not in mnote:
            warnings.append(mnote)
        # 档 2：pdfimages（poppler）
        if len(found) < max(1, len(figures) // 2) and shutil.which("pdfimages"):
            remaining = [f for f in figures if f["ref"] not in found] or figures
            f2, note = extract_pdfimages(paper, remaining, work)
            if f2:
                found.update(f2)
                method = "pymupdf+pdfimages" if method != "none" else "pdfimages"
                chain.append("pdfimages")
            if note:
                warnings.append(note)
        # 档 3：figures_dir 文件名模糊匹配
        if len(found) < max(1, len(figures) // 2) and figdir:
            warnings.append("嵌入图对齐率不足一半，尝试 figures_dir 兜底补齐")
            fb, fnote = fuzzy_match([f for f in figures if f["ref"] not in found], figdir)
            for k, v in fb.items():
                found[k] = v
            if fb:
                method = (method + "+figures_dir") if method != "none" else "figures_dir_fuzzy"
                chain.append("figures_dir_fuzzy")
            if fnote:
                warnings.append(fnote)
    else:
        if figures:
            found, fnote = fuzzy_match(figures, figdir)
            method = "figures_dir_fuzzy"
            if fnote:
                warnings.append(fnote)
        if not figures:
            warnings.append("论文分析未识别到图题注")
    out = []
    for f in figures:
        info = found.get(f["ref"])
        rec = {"ref": f["ref"], "number": f["number"], "page": f["page"], "type": f.get("type", "data"),
               "caption": f.get("caption", ""), "file": "", "width": 0, "height": 0, "method": ""}
        if info and os.path.isfile(info["file"]):
            safe = "fig%02d_%s%s" % (int(f["number"]), f.get("type", "data"), os.path.splitext(info["file"])[1].lower())
            dst = os.path.join(outdir, safe)
            try:
                shutil.copyfile(info["file"], dst)
                dims = pptx_lite.image_dims(open(dst, "rb").read())
                if not dims or dims[0] < 80 or dims[1] < 80:
                    warnings.append(f"{f['ref']} 图片尺寸异常: {dims}")
                rec.update({"file": dst.replace("\\", "/"), "width": dims[0] if dims else 0,
                            "height": dims[1] if dims else 0, "method": info.get("method", "")})
            except OSError as e:
                warnings.append(f"{f['ref']} 复制失败: {e}")
        else:
            warnings.append(f"{f['ref']} 未找到可用插图（将在幻灯片中以文字引用替代）")
        out.append(rec)
    mapping = {"method": method, "pdfimages": bool(shutil.which("pdfimages")),
               "pymupdf": bool(found and any(v.get("method", "").startswith("pymupdf") for v in found.values())),
               "chain": chain, "figures": out, "warnings": warnings}
    json.dump(mapping, open(os.path.join(work, "figures_map.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    print(f"[extract_figures] method={method} matched={sum(1 for r in out if r['file'])}/{len(out)}")
    for r in out:
        print(f"   - {r['ref']:<8} p{r['page']} {r['type']:<9} {r['width']}x{r['height']} <- {os.path.basename(r['file']) or 'MISSING'}")
    if warnings:
        print("   warnings:", "; ".join(warnings)[:300])


if __name__ == "__main__":
    main()
