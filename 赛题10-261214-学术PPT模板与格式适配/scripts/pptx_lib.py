# -*- coding: utf-8 -*-
"""纯标准库 OOXML 读取与图像头测量（无 python-pptx / PIL 依赖）。

被 inspect_template.py / build_deck.py / audit_deck.py 共用：
  · inspect_template_file(path)  提取模板的版式、占位符、主题、页脚、页面尺寸
  · parse_pptx(path)             解析产物（逐页版式/占位符/字号/字体/图片/备注/母版）
  · image_dims(data)             从 PNG/JPEG/GIF/BMP 文件头读真实像素宽高
"""
from __future__ import annotations

import posixpath
import re
import struct
import xml.etree.ElementTree as ET
import zipfile

NS = {
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
}
R_ID = "{%s}id" % NS["r"]
R_EMBED = "{%s}embed" % NS["r"]
EMU_IN = 914400.0
EMU_PT = 12700.0

TITLE_PH = {"title", "ctrTitle"}
BODY_PH_TYPES = {None, "body", "obj", "tx", "subTitle"}
NON_CONTENT_PH = {"dt", "ftr", "sldNum", "sldImg", "hdr", "pic", "tbl", "chart", "dgm", "media", "clipArt"}


def local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _read_xml(z: zipfile.ZipFile, part: str):
    try:
        return ET.fromstring(z.read(part))
    except (KeyError, ET.ParseError):
        return None


def _rels_path(part: str) -> str:
    d, b = posixpath.split(part)
    return posixpath.join(d, "_rels", b + ".rels") if d else "_rels/" + b + ".rels"


def parse_rels(z: zipfile.ZipFile, part: str) -> dict:
    root = _read_xml(z, _rels_path(part))
    out = {}
    if root is None:
        return out
    base = posixpath.dirname(part)
    for rel in root:
        if local(rel.tag) != "Relationship":
            continue
        rid, target = rel.get("Id"), rel.get("Target") or ""
        if not rid or not target:
            continue
        out[rid] = target.lstrip("/") if target.startswith("/") else \
            posixpath.normpath(posixpath.join(base, target))
    return out


def _xfrm(el):
    if el is None:
        return None
    off = el.find("./a:off", NS)
    ext = el.find("./a:ext", NS)
    if off is None or ext is None:
        return None
    try:
        return (float(off.get("x", 0)), float(off.get("y", 0)),
                float(ext.get("cx", 0)), float(ext.get("cy", 0)))
    except (TypeError, ValueError):
        return None


def image_dims(data: bytes):
    """PNG/JPEG/GIF/BMP 真实像素宽高；读不出返回 None。"""
    if len(data) >= 24 and data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR":
        return struct.unpack(">II", data[16:24])
    if len(data) >= 10 and data[:6] in (b"GIF87a", b"GIF89a"):
        return struct.unpack("<HH", data[6:10])
    if len(data) >= 26 and data[:2] == b"BM":
        w, h = struct.unpack("<ii", data[18:26])
        return (abs(w), abs(h))
    if len(data) >= 4 and data[:2] == b"\xff\xd8":
        i = 2
        while i + 9 < len(data):
            if data[i] != 0xFF:
                i += 1
                continue
            marker = data[i + 1]
            if marker in (0xD8, 0xD9) or 0xD0 <= marker <= 0xD7:
                i += 2
                continue
            seg_len = struct.unpack(">H", data[i + 2:i + 4])[0]
            if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
                          0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                h, w = struct.unpack(">HH", data[i + 5:i + 9])
                return (w, h)
            i += 2 + seg_len
    return None


def image_ext(data: bytes, default: str = "png") -> str:
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:2] == b"\xff\xd8":
        return "jpg"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if data[:2] == b"BM":
        return "bmp"
    return default


# ---------------------------------------------------------------- 模板事实

def _layout_placeholders(z: zipfile.ZipFile, part: str) -> list:
    root = _read_xml(z, part)
    phs = []
    if root is None:
        return phs
    for sp in root.iter("{%s}sp" % NS["p"]):
        ph = sp.find("./p:nvSpPr/p:nvPr/p:ph", NS)
        if ph is None:
            continue
        phs.append({"type": ph.get("type"), "idx": ph.get("idx"),
                    "pos": _xfrm(sp.find("./p:spPr/a:xfrm", NS))})
    return phs


def _parse_theme(z: zipfile.ZipFile, part: str) -> dict:
    root = _read_xml(z, part)
    out = {"major": "", "minor": "", "ea": "", "colors": {}, "name": ""}
    if root is None:
        return out
    cs = root.find(".//a:clrScheme", NS)
    if cs is not None:
        out["name"] = cs.get("name", "")
        for child in cs:
            key = local(child.tag)
            for sub in child:
                v = sub.get("val") or sub.get("lastClr")
                if v:
                    out["colors"][key] = v.lower()
                    break
    fs = root.find(".//a:fontScheme", NS)
    if fs is not None:
        mj, mn = fs.find("./a:majorFont", NS), fs.find("./a:minorFont", NS)
        if mj is not None:
            lat = mj.find("./a:latin", NS)
            ea = mj.find("./a:ea", NS)
            out["major"] = lat.get("typeface", "") if lat is not None else ""
            out["ea"] = ea.get("typeface", "") if ea is not None else ""
        if mn is not None:
            lat = mn.find("./a:latin", NS)
            out["minor"] = lat.get("typeface", "") if lat is not None else ""
    return out


def inspect_template_file(path: str) -> dict:
    """模板事实：页面尺寸、版式清单与占位符、主题字体/配色、母版页脚、样例页。"""
    out = {"path": path, "valid": False, "error": None, "layouts": [], "theme": {},
           "slide_width": 0.0, "slide_height": 0.0, "footer_text": "",
           "master_texts": [], "sample_slides": 0}
    try:
        z = zipfile.ZipFile(path)
    except (OSError, zipfile.BadZipFile) as e:
        out["error"] = f"无法打开模板: {e}"
        return out
    with z:
        names = set(z.namelist())
        pres = _read_xml(z, "ppt/presentation.xml")
        if pres is None or "ppt/slides/slide1.xml" not in names and "ppt/presentation.xml" not in names:
            out["error"] = "缺少 ppt/presentation.xml"
            return out
        sz = pres.find("./p:sldSz", NS)
        if sz is not None:
            out["slide_width"] = float(sz.get("cx", 0) or 0)
            out["slide_height"] = float(sz.get("cy", 0) or 0)
        pres_rels = parse_rels(z, "ppt/presentation.xml")
        # 母版与版式
        master_parts = [t for t in pres_rels.values() if t.startswith("ppt/slideMasters/")]
        for mp in master_parts:
            mroot = _read_xml(z, mp)
            if mroot is None:
                continue
            for sp in mroot.iter("{%s}sp" % NS["p"]):
                tx = "\n".join((t.text or "") for t in sp.iter() if local(t.tag) == "t").strip()
                if tx:
                    out["master_texts"].append(tx)
            mrels = parse_rels(z, mp)
            tpart = next((t for t in mrels.values() if t.startswith("ppt/theme/")), "")
            if tpart:
                out["theme"] = _parse_theme(z, tpart)
                out["theme_part"] = tpart
            lst = mroot.find("./p:sldLayoutIdLst", NS)
            lparts = []
            if lst is not None:
                for it in lst:
                    rid = it.get(R_ID)
                    if rid in mrels:
                        lparts.append(mrels[rid])
            if not lparts:
                lparts = sorted(t for t in names if re.match(r"ppt/slideLayouts/slideLayout\d+\.xml$", t))
            for lp in lparts:
                lr = _read_xml(z, lp)
                if lr is None:
                    continue
                cs = lr.find("./p:cSld", NS)
                lname = cs.get("name", "") if cs is not None else ""
                out["layouts"].append({
                    "part": lp, "name": lname,
                    "placeholders": _layout_placeholders(z, lp),
                    "rels": parse_rels(z, lp),
                })
        cands = sorted(out["master_texts"], key=lambda s: -len(s))
        pick = ""
        for s in cands:
            if "·" in s or "University" in s or "Symposium" in s:
                pick = s
                break
        out["footer_text"] = pick or (cands[0] if cands else "")
        out["sample_slides"] = len([n for n in names if re.match(r"ppt/slides/slide\d+\.xml$", n)])
        out["valid"] = bool(out["layouts"])
    return out


# ---------------------------------------------------------------- 产物解析

def _parse_textbody(tx) -> dict:
    paras, sizes, fonts, colors = [], [], set(), set()
    if tx is None:
        return {"paras": [], "sizes": sizes, "fonts": fonts, "colors": colors, "text": ""}
    for p in tx.findall("./a:p", NS):
        parts = []
        for child in list(p):
            tag = local(child.tag)
            if tag in ("r", "fld"):
                t = child.find("./a:t", NS)
                if t is not None and t.text is not None:
                    parts.append(t.text)
                rpr = child.find("./a:rPr", NS)
                if rpr is not None:
                    if rpr.get("sz"):
                        try:
                            sizes.append(float(rpr.get("sz")) / 100.0)
                        except ValueError:
                            pass
                    lat = rpr.find("./a:latin", NS)
                    if lat is not None and lat.get("typeface"):
                        fonts.add(lat.get("typeface"))
                    clr = rpr.find("./a:solidFill/a:srgbClr", NS)
                    if clr is not None and clr.get("val"):
                        colors.add(clr.get("val").lower())
            elif tag == "br":
                parts.append("\n")
        ppr = p.find("./a:pPr", NS)
        if ppr is not None:
            dsz = ppr.find("./a:defRPr", NS)
            if dsz is not None and dsz.get("sz"):
                try:
                    sizes.append(float(dsz.get("sz")) / 100.0)
                except ValueError:
                    pass
        paras.append("".join(parts))
    return {"paras": paras, "sizes": sizes, "fonts": fonts, "colors": colors,
            "text": "\n".join(x for x in paras if x.strip())}


def _parse_slide(z: zipfile.ZipFile, part: str, sw: float, sh: float) -> dict:
    root = _read_xml(z, part)
    rels = parse_rels(z, part)
    info = {"part": part, "shapes": [], "texts": [], "title": "", "notes": "", "layout": "",
            "layout_part": "", "master_part": "", "sizes": [], "fonts": set(), "colors": set(),
            "out_of_bounds": [], "placeholder_shapes": 0, "placeholder_title": False,
            "pictures": [], "tables": 0, "charts": 0, "error": None}
    if root is None:
        info["error"] = "slide XML 无法解析"
        return info
    tree = root.find("./p:cSld/p:spTree", NS)
    raw = []
    if tree is not None:
        for el in list(tree):
            tag = local(el.tag)
            if tag == "sp":
                nv = el.find("./p:nvSpPr", NS)
                ph_type, ph_idx = None, None
                if nv is not None:
                    ph = nv.find("./p:nvPr/p:ph", NS)
                    if ph is not None:
                        ph_type = ph.get("type") or "body"
                        ph_idx = ph.get("idx")
                tb = _parse_textbody(el.find("./p:txBody", NS))
                raw.append({"kind": "sp", "ph_type": ph_type, "ph_idx": ph_idx,
                            "pos": _xfrm(el.find("./p:spPr/a:xfrm", NS)), **tb})
            elif tag == "pic":
                blip = el.find("./p:blipFill/a:blip", NS)
                rid = blip.get(R_EMBED) if blip is not None else None
                raw.append({"kind": "pic", "media": rels.get(rid) if rid else None,
                            "pos": _xfrm(el.find("./p:spPr/a:xfrm", NS)), "text": "",
                            "sizes": [], "fonts": set(), "colors": set(), "ph_type": None})
            elif tag == "graphicFrame":
                texts = [t.text or "" for t in el.iter() if local(t.tag) == "t"]
                is_tbl = any(local(x.tag) == "tbl" for x in el.iter())
                raw.append({"kind": "table" if is_tbl else "chart", "text": "\n".join(texts),
                            "pos": _xfrm(el.find("./p:xfrm", NS)), "sizes": [], "fonts": set(),
                            "colors": set(), "ph_type": None})
    tol = 0.06 * EMU_IN
    for sd in raw:
        info["shapes"].append(sd)
        if sd.get("text"):
            info["texts"].append(sd["text"])
        info["sizes"].extend(sd.get("sizes", []))
        info["fonts"] |= set(sd.get("fonts", []))
        info["colors"] |= set(sd.get("colors", []))
        if sd["kind"] == "sp" and sd.get("ph_type") is not None:
            info["placeholder_shapes"] += 1
            if sd["ph_type"] in TITLE_PH:
                info["placeholder_title"] = True
                if not info["title"] and sd.get("text"):
                    info["title"] = sd["text"].split("\n")[0]
        if sd["kind"] == "pic":
            info["pictures"].append({"media": sd.get("media"), "pos": sd.get("pos")})
        if sd["kind"] == "table":
            info["tables"] += 1
        if sd["kind"] == "chart":
            info["charts"] += 1
        pos = sd.get("pos")
        if pos and sw and sh:
            x, y, w, h = pos
            if w > 0 and h > 0 and (x < -tol or y < -tol or x + w > sw + tol or y + h > sh + tol):
                info["out_of_bounds"].append(sd["kind"])
    for rid, target in rels.items():
        if target.startswith("ppt/slideLayouts/"):
            info["layout_part"] = target
            lr = _read_xml(z, target)
            if lr is not None:
                cs = lr.find("./p:cSld", NS)
                if cs is not None:
                    info["layout"] = cs.get("name", "")
            for t2 in parse_rels(z, target).values():
                if t2.startswith("ppt/slideMasters/"):
                    info["master_part"] = t2
        if "notesSlide" in target or target.startswith("ppt/notesSlides/"):
            nr = _read_xml(z, target)
            if nr is not None:
                lines = []
                for sp in nr.iter("{%s}sp" % NS["p"]):
                    tx = sp.find("./p:txBody", NS)
                    if tx is not None:
                        for pp in tx.findall("./a:p", NS):
                            s = "".join((t.text or "") for t in pp.iter() if local(t.tag) == "t")
                            if s.strip():
                                lines.append(s.strip())
                info["notes"] = "\n".join(lines)
    return info


def parse_pptx(path: str) -> dict:
    out = {"path": path, "valid": False, "error": None, "slide_count": 0,
           "slide_width": 0.0, "slide_height": 0.0, "slides": [], "masters": [],
           "layouts": {}, "theme": {}, "media": {}, "media_dims": {}, "all_text": "",
           "all_fonts": set(), "all_sizes": [], "notes_count": 0}
    try:
        z = zipfile.ZipFile(path)
    except (OSError, zipfile.BadZipFile) as e:
        out["error"] = f"不是有效 pptx: {e}"
        return out
    with z:
        names = set(z.namelist())
        pres = _read_xml(z, "ppt/presentation.xml")
        if pres is None:
            out["error"] = "缺少 ppt/presentation.xml"
            return out
        sz = pres.find("./p:sldSz", NS)
        if sz is not None:
            out["slide_width"] = float(sz.get("cx", 0) or 0)
            out["slide_height"] = float(sz.get("cy", 0) or 0)
        pres_rels = parse_rels(z, "ppt/presentation.xml")
        parts = []
        lst = pres.find("./p:sldIdLst", NS)
        if lst is not None:
            for it in lst:
                rid = it.get(R_ID)
                if rid in pres_rels:
                    parts.append(pres_rels[rid])
        if not parts:
            parts = sorted(n for n in names if re.match(r"ppt/slides/slide\d+\.xml$", n))
        for i, part in enumerate(parts, 1):
            sl = _parse_slide(z, part, out["slide_width"], out["slide_height"])
            sl["index"] = i
            out["slides"].append(sl)
            out["all_sizes"].extend(sl["sizes"])
            out["all_fonts"] |= sl["fonts"]
            if sl["notes"]:
                out["notes_count"] += 1
        mparts = []
        for sl in out["slides"]:
            if sl["master_part"] and sl["master_part"] not in mparts:
                mparts.append(sl["master_part"])
        for mp in mparts:
            mroot = _read_xml(z, mp)
            mtexts = []
            if mroot is not None:
                for sp in mroot.iter("{%s}sp" % NS["p"]):
                    tx = "\n".join((t.text or "") for t in sp.iter() if local(t.tag) == "t").strip()
                    if tx:
                        mtexts.append(tx)
                mrels = parse_rels(z, mp)
                tpart = next((t for t in mrels.values() if t.startswith("ppt/theme/")), "")
                if tpart:
                    out["theme"] = _parse_theme(z, tpart)
                for lp in mrels.values():
                    if lp.startswith("ppt/slideLayouts/"):
                        lr = _read_xml(z, lp)
                        if lr is not None:
                            cs = lr.find("./p:cSld", NS)
                            lname = cs.get("name", "") if cs is not None else ""
                            out["layouts"].setdefault(lname, lp)
            out["masters"].append({"part": mp, "texts": mtexts})
        for sl in out["slides"]:
            if sl["layout"] and sl["layout"] not in out["layouts"]:
                out["layouts"][sl["layout"]] = sl["layout_part"]
        for n in names:
            if n.startswith("ppt/media/"):
                try:
                    data = z.read(n)
                except KeyError:
                    continue
                out["media"][n] = len(data)
                if n.lower().endswith((".png", ".jpg", ".jpeg", ".gif", ".bmp")):
                    dims = image_dims(data)
                    if dims:
                        out["media_dims"][n] = dims
        out["all_text"] = "\n".join("\n".join(s["texts"]) for s in out["slides"])
        out["slide_count"] = len(out["slides"])
        out["valid"] = out["slide_count"] > 0
        if not out["valid"]:
            out["error"] = "pptx 无幻灯片"
    return out


def page_count_pdf(path: str) -> int:
    try:
        raw = open(path, "rb").read()
    except OSError:
        return 0
    if raw[:5] != b"%PDF-":
        return 0
    n = len(re.findall(rb"/Type\s*/Page(?![sA-Za-z])", raw))
    if n:
        return n
    m = re.search(rb"/Count\s+(\d+)", raw)
    return int(m.group(1)) if m else 0
