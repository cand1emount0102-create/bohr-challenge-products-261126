# -*- coding: utf-8 -*-
"""Step 3 从真实 PDF 定位并抽取插图（优先 pdfimages，按页/题注顺序对齐编号）。

为什么不能按文件名猜：论文里的 Figure 编号 ≠ 素材文件名（例如 Fig. 2 可能是 fig1_schematic.png）。
本脚本以 PDF 页面与题注顺序为准；pdfimages 不可用时才退化为 figures_dir 文件名模糊匹配，并写明方法。

输出：work/figures/*.png 与 work/figures_map.json
"""
from __future__ import annotations

import argparse
import glob
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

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


def _bbox_words(paper, page):
    """pdftotext -bbox 解析：返回 (page_w, page_h, [(x0,y0,x1,y1,text), ...])（单位 pt）。"""
    rc, out, err = run(["pdftotext", "-bbox", "-enc", "UTF-8", "-f", str(page), "-l", str(page), paper, "-"])
    if rc != 0 or not out:
        return 0.0, 0.0, []
    m = re.search(r'<page width="([0-9.]+)" height="([0-9.]+)"', out)
    if not m:
        return 0.0, 0.0, []
    W, H = float(m.group(1)), float(m.group(2))
    words = []
    for wm in re.finditer(r'<word xMin="([0-9.\-]+)" yMin="([0-9.\-]+)" xMax="([0-9.\-]+)" yMax="([0-9.\-]+)">(.*?)</word>', out, re.S):
        words.append((float(wm.group(1)), float(wm.group(2)), float(wm.group(3)), float(wm.group(4)),
                      html.unescape(wm.group(5)).strip()))
    return W, H, words


def crop_figures_from_pages(paper, figures_missing, work):
    """矢量图/无嵌入位图兜底：按 pdftotext -bbox 版面坐标，裁切题注上方图区并用 pdftoppm 渲染。"""
    if not (shutil.which("pdftoppm") and shutil.which("pdftotext")):
        return {}, "缺少 pdftoppm/pdftotext，无法裁切页面图区"
    by_page = {}
    for f in figures_missing:
        by_page.setdefault(int(f.get("page") or 1), []).append(f)
    res, notes = {}, []
    dpi = 140
    for page, figs in sorted(by_page.items()):
        W, H, words = _bbox_words(paper, page)
        if not words or W <= 0 or H <= 0:
            notes.append(f"p{page} 无版面坐标，无法裁切")
            continue
        # 行聚合（yMin 容差 2.2pt）
        words_sorted = sorted(words, key=lambda w: (w[1], w[0]))
        lines = []
        for w in words_sorted:
            if lines and abs(w[1] - lines[-1][0]) <= 2.2:
                ln = lines[-1]
                ln[1] = min(ln[1], w[0]); ln[2] = max(ln[2], w[2]); ln[3] = max(ln[3], w[3])
                ln[4].append(w[4])
            else:
                lines.append([w[1], w[0], w[2], w[3], [w[4]]])
        parsed_lines = []
        for y0, x0, x1, y1, toks in lines:
            txt = " ".join(toks)
            parsed_lines.append({"y0": y0, "y1": y1, "x0": x0, "x1": x1, "txt": txt,
                                 "chars": len(txt.replace(" ", "")), "n": len(toks)})
        for f in figs:
            num = int(f.get("number") or 0)
            # 题注行识别：行首必须是 Figure N / Fig. N / 图 N，避免把正文里的 As shown in Figure 1 误当题注
            cap_line = None
            # 严格题注行：Figure N 后紧跟冒号/句点/竖线/破折号（排除正文折行后以 "Figure 1," 开头的引用句）
            pat_strict = r"^\s*(?:figure|fig\.?)\s*" + str(num) + r"\s*[:：.|–—-]"
            pat_cn_strict = r"^\s*图\s*" + str(num) + r"\s*[:：.|–—-]"
            pat_cn = r"^\s*图\s*" + str(num) + r"\b"
            for ln in parsed_lines:
                if re.match(pat_strict, ln["txt"], re.I) or re.match(pat_cn_strict, ln["txt"]) \
                        or re.match(pat_cn, ln["txt"]):
                    cap_line = ln
                    break
            if cap_line is None:
                for ln in parsed_lines:
                    if re.match(r"^\s*(?:figure|fig\.?)\s*" + str(num) + r"\b", ln["txt"], re.I):
                        cap_line = ln
                        break
            if cap_line is None:
                pat3 = r"(?:figure|fig\.?)\s*" + str(num) + r"\s*[:：.]"
                for ln in parsed_lines:
                    if re.search(pat3, ln["txt"], re.I):
                        cap_line = ln
                        break
            if cap_line is None:
                notes.append(f"p{page} {f.get('ref')} 未在版面文本中定位题注行")
                continue
            y_cap = cap_line["y0"]
            dense = [ln for ln in parsed_lines
                     if ln["y1"] < y_cap - 3 and ln["y0"] > 0.06 * H and ln["y0"] < y_cap - 0.08 * H
                     and (ln["chars"] >= 55 or ln["n"] >= 9)]
            start_y = max([ln["y1"] for ln in dense], default=0.06 * H) + 3.0
            start_y = max(start_y, 0.06 * H)
            if y_cap - start_y < 0.10 * H:
                start_y = max(0.06 * H, y_cap - 0.38 * H)
            end_y = max(start_y + 0.05 * H, y_cap - 2.0)
            x0 = 0.035 * W
            x1 = 0.965 * W
            if end_y - start_y < 0.06 * H:
                start_y, end_y = 0.06 * H, min(H * 0.94, y_cap)
            sc = dpi / 72.0
            px = int(max(0, x0 * sc)); py = int(max(0, start_y * sc))
            pw = int(min(W * sc - px, (x1 - x0) * sc)); ph = int(min(H * sc - py, (end_y - start_y) * sc))
            if pw < 120 or ph < 80:
                notes.append(f"p{page} {f.get('ref')} 裁切区过小（{pw}x{ph}），跳过")
                continue
            tmp = tempfile.mkdtemp(prefix="q8crop_")
            local_pdf = os.path.join(tmp, "paper.pdf")
            try:
                shutil.copyfile(paper, local_pdf)
                prefix = os.path.join(tmp, f"crop_p{page}_{num}")
                rc, out, err = run(["pdftoppm", "-png", "-r", str(dpi), "-f", str(page), "-l", str(page),
                                    "-x", str(px), "-y", str(py), "-W", str(pw), "-H", str(ph),
                                    local_pdf, prefix], timeout=120)
                files = sorted(glob.glob(prefix + "*.png"))
                if rc != 0 or not files:
                    notes.append(f"p{page} {f.get('ref')} pdftoppm 裁切失败: {err[:80]}")
                    continue
                keep = os.path.join(work, "_imgs", f"crop_p{page}_{num}.png")
                os.makedirs(os.path.dirname(keep), exist_ok=True)
                shutil.copyfile(files[0], keep)
                res[f["ref"]] = {"file": keep, "page": page, "method": "page_crop_bbox",
                                 "crop_px": [px, py, pw, ph], "dpi": dpi}
                notes.append(f"p{page} {f.get('ref')} 无嵌入位图/尺寸不足，按版面坐标裁切图区（矢量图兜底）")
            except Exception as e:  # noqa: BLE001
                notes.append(f"p{page} {f.get('ref')} 裁切异常: {e}")
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
    return res, "; ".join(notes)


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
    if paper.lower().endswith(".pdf") and figures:
        if shutil.which("pdfimages"):
            got, note = extract_pdfimages(paper, figures, work)
            # 过滤尺寸过小的“图标/装饰图”，交由版面裁切兜底
            for k, v in got.items():
                try:
                    dims = pptx_lite.image_dims(open(v["file"], "rb").read())
                except OSError:
                    dims = None
                if dims and dims[0] >= 120 and dims[1] >= 80:
                    found[k] = v
                else:
                    warnings.append(f"{k} 位图尺寸过小 {dims}，改走页面图区裁切")
            method = "pdfimages"
            if note:
                warnings.append(note)
        missing = [f for f in figures if f["ref"] not in found]
        if missing and shutil.which("pdftoppm") and shutil.which("pdftotext"):
            crops, cnote = crop_figures_from_pages(paper, missing, work)
            for k, v in crops.items():
                found[k] = v
            if crops:
                method = (method + "+page_crop") if method != "none" else "page_crop_bbox"
            if cnote:
                warnings.append(cnote)
        # 剩余仍缺：若给了 figures_dir，用文件名模糊匹配兜底（并明确 method）
        still = [f for f in figures if f["ref"] not in found]
        if still and figdir and os.path.isdir(figdir):
            fb, fnote = fuzzy_match(still, figdir)
            for k, v in fb.items():
                found[k] = v
            if fb:
                method = (method + "+figures_dir") if method != "none" else "figures_dir_fuzzy"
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
    mapping = {"method": method, "pdfimages": bool(shutil.which("pdfimages")), "figures": out,
               "warnings": warnings}
    json.dump(mapping, open(os.path.join(work, "figures_map.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    print(f"[extract_figures] method={method} matched={sum(1 for r in out if r['file'])}/{len(out)}")
    for r in out:
        print(f"   - {r['ref']:<8} p{r['page']} {r['type']:<9} {r['width']}x{r['height']} <- {os.path.basename(r['file']) or 'MISSING'}")
    if warnings:
        print("   warnings:", "; ".join(warnings)[:300])


if __name__ == "__main__":
    main()
