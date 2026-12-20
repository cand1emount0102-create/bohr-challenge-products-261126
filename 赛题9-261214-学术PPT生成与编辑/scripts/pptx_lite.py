# -*- coding: utf-8 -*-
"""pptx_lite —— 纯标准库 OOXML 读取与解析（不依赖 python-pptx / lxml）。

用途：
  1. 读取模板事实（版式、占位符几何、母版页脚、主题字体/主题色、页面尺寸）；
  2. 校验生成的 deck 是否真的继承模板、字号/越界/备注/图片是否合规。

所有解析失败都如实返回 error 字段，不抛异常、不假装读到了。
"""
from __future__ import annotations

import os
import re
import struct
import zipfile
import xml.etree.ElementTree as ET

NS = {
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
}
R_ID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
R_EMBED = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed"
EMU_IN = 914400.0
TITLE_PH = {"title", "ctrTitle"}


def local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def read_xml(z: zipfile.ZipFile, part: str):
    try:
        return ET.fromstring(z.read(part))
    except (KeyError, ET.ParseError):
        return None


def rels_path(part: str) -> str:
    d, b = os.path.split(part)
    d = d.replace("\\", "/")
    return f"{d}/_rels/{b}.rels" if d else f"_rels/{b}.rels"


def parse_rels(z: zipfile.ZipFile, part: str) -> dict:
    root = read_xml(z, rels_path(part))
    out = {}
    if root is None:
        return out
    base = os.path.dirname(part).replace("\\", "/")
    for rel in root:
        if local(rel.tag) != "Relationship":
            continue
        rid, target = rel.get("Id"), rel.get("Target") or ""
        if not rid or not target:
            continue
        if target.startswith("/"):
            out[rid] = target.lstrip("/")
        else:
            out[rid] = os.path.normpath(os.path.join(base, target)).replace("\\", "/")
    return out


def parse_xfrm(el):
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


def _run_info(r_el):
    t = r_el.find("./a:t", NS)
    if t is None or t.text is None:
        return None
    info = {"text": t.text, "sz": None, "bold": False, "font": None}
    rpr = r_el.find("./a:rPr", NS)
    if rpr is not None:
        if rpr.get("sz"):
            try:
                info["sz"] = float(rpr.get("sz")) / 100.0
            except ValueError:
                pass
        info["bold"] = rpr.get("b") in ("1", "true")
        latin = rpr.find("./a:latin", NS)
        if latin is not None and latin.get("typeface"):
            info["font"] = latin.get("typeface")
    return info


def parse_textbody(tx):
    paras, runs, sizes, fonts = [], [], [], set()
    if tx is None:
        return {"paras": paras, "runs": runs, "sizes": sizes, "fonts": fonts, "text": ""}
    for p in tx.findall("./a:p", NS):
        parts, pruns = [], []
        for child in list(p):
            tag = local(child.tag)
            if tag in ("r", "fld"):
                ri = _run_info(child)
                if ri:
                    parts.append(ri["text"])
                    pruns.append(ri)
                    if ri["sz"] is not None:
                        sizes.append(ri["sz"])
                    if ri["font"]:
                        fonts.add(ri["font"])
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
        text = "".join(parts)
        if text.strip():
            paras.append(text)
        runs.extend(pruns)
    return {"paras": paras, "runs": runs, "sizes": sizes, "fonts": fonts,
            "text": "\n".join(paras)}


def parse_shape(el, rels):
    tag = local(el.tag)
    if tag == "sp":
        nv = el.find("./p:nvSpPr", NS)
        name, ph_type, ph_idx = "", None, None
        if nv is not None:
            cnv = nv.find("./p:cNvPr", NS)
            if cnv is not None:
                name = cnv.get("name", "")
            ph = nv.find("./p:nvPr/p:ph", NS)
            if ph is not None:
                ph_type = ph.get("type") or "body"
                ph_idx = ph.get("idx")
        pos = parse_xfrm(el.find("./p:spPr/a:xfrm", NS))
        tb = parse_textbody(el.find("./p:txBody", NS))
        return {"kind": "sp", "name": name, "ph_type": ph_type, "ph_idx": ph_idx, "pos": pos, **tb}
    if tag == "pic":
        nv = el.find("./p:nvPicPr", NS)
        name = ""
        if nv is not None:
            cnv = nv.find("./p:cNvPr", NS)
            if cnv is not None:
                name = cnv.get("name", "")
        blip = el.find("./p:blipFill/a:blip", NS)
        rid = blip.get(R_EMBED) if blip is not None else None
        return {"kind": "pic", "name": name, "media": rels.get(rid) if rid else None,
                "pos": parse_xfrm(el.find("./p:spPr/a:xfrm", NS)), "text": "", "sizes": [],
                "fonts": set(), "paras": []}
    if tag == "graphicFrame":
        texts = [t.text or "" for t in el.iter() if local(t.tag) == "t"]
        is_tbl = any(local(x.tag) == "tbl" for x in el.iter())
        return {"kind": "table" if is_tbl else "chart", "name": "table" if is_tbl else "chart",
                "pos": parse_xfrm(el.find("./p:xfrm", NS)), "text": "\n".join(x for x in texts if x),
                "sizes": [], "fonts": set(), "paras": []}
    return None


def walk_shapes(container, rels, out):
    for el in list(container):
        tg = local(el.tag)
        if tg in ("sp", "pic", "graphicFrame"):
            sh = parse_shape(el, rels)
            if sh:
                out.append(sh)
        elif tg == "grpSp":
            walk_shapes(el, rels, out)


def parse_slide(z, part, slide_w, slide_h):
    root = read_xml(z, part)
    rels = parse_rels(z, part)
    info = {"part": part, "shapes": [], "texts": [], "title": "", "notes": "",
            "pictures": [], "layout": "", "layout_part": "", "master_part": "",
            "sizes": [], "fonts": set(), "placeholder_shapes": 0, "placeholder_title": False,
            "out_of_bounds": [], "error": None}
    if root is None:
        info["error"] = "slide XML 无法解析"
        return info
    tree = root.find("./p:cSld/p:spTree", NS)
    if tree is not None:
        walk_shapes(tree, rels, info["shapes"])
    tol = 0.05 * EMU_IN
    for sh in info["shapes"]:
        if sh.get("text"):
            info["texts"].append(sh["text"])
        info["sizes"].extend(sh.get("sizes", []))
        info["fonts"] |= sh.get("fonts", set())
        if sh["kind"] == "sp" and sh.get("ph_type") is not None:
            info["placeholder_shapes"] += 1
            if sh["ph_type"] in TITLE_PH:
                info["placeholder_title"] = True
                if not info["title"] and sh.get("text"):
                    info["title"] = sh["text"].split("\n")[0]
        if sh["kind"] == "pic":
            info["pictures"].append({"media": sh.get("media"), "pos": sh.get("pos")})
        pos = sh.get("pos")
        if pos and slide_w and slide_h:
            x, y, w, h = pos
            if w > 0 and h > 0 and (x < -tol or y < -tol or
                                    x + w > slide_w + tol or y + h > slide_h + tol):
                info["out_of_bounds"].append(sh.get("name") or sh["kind"])
    if not info["title"]:
        best = None
        for sh in info["shapes"]:
            if sh.get("text") and sh.get("sizes"):
                mx = max(sh["sizes"])
                if best is None or mx > best[0]:
                    best = (mx, sh["text"].split("\n")[0])
        if best:
            info["title"] = best[1]
    for rid, target in rels.items():
        if target.startswith("ppt/slideLayouts/"):
            info["layout_part"] = target
            lr = read_xml(z, target)
            if lr is not None:
                c = lr.find("./p:cSld", NS)
                if c is not None:
                    info["layout"] = c.get("name", "")
            for t2 in parse_rels(z, target).values():
                if t2.startswith("ppt/slideMasters/"):
                    info["master_part"] = t2
        if "notesSlide" in target or target.startswith("ppt/notesSlides/"):
            nr = read_xml(z, target)
            if nr is not None:
                lines = []
                for sp in nr.findall(".//p:sp", NS):
                    tx = sp.find("./p:txBody", NS)
                    if tx is None:
                        continue
                    for pp in tx.findall("./a:p", NS):
                        s = "".join((t.text or "") for t in pp.iter() if local(t.tag) == "t")
                        if s.strip():
                            lines.append(s.strip())
                info["notes"] = "\n".join(lines)
    return info


def parse_master(z, part):
    root = read_xml(z, part)
    out = {"part": part, "texts": [], "placeholder_pos": {}, "layout_parts": [],
           "theme_part": "", "footer_text": ""}
    if root is None:
        return out
    rels = parse_rels(z, part)
    tree = root.find("./p:cSld/p:spTree", NS)
    ph_info = []
    if tree is not None:
        for sp in tree:
            if local(sp.tag) != "sp":
                continue
            tx = sp.find("./p:txBody", NS)
            if tx is not None:
                txt = "\n".join((t.text or "") for t in tx.iter() if local(t.tag) == "t").strip()
                if txt:
                    out["texts"].append(txt)
            ph = sp.find("./p:nvSpPr/p:nvPr/p:ph", NS)
            if ph is not None:
                pt = ph.get("type") or "body"
                pos = parse_xfrm(sp.find("./p:spPr/a:xfrm", NS))
                if pos:
                    out["placeholder_pos"].setdefault(pt, pos)
                    if pt == "body" and ph.get("idx"):
                        out["placeholder_pos"].setdefault(f"body:{ph.get('idx')}", pos)
                    ph_info.append((pt, (tx is not None and bool("".join((t.text or "") for t in tx.iter()).strip()))))
    lst = root.find("./p:sldLayoutIdLst", NS)
    if lst is not None:
        for it in lst:
            rid = it.get(R_ID)
            if rid and rid in rels:
                out["layout_parts"].append(rels[rid])
    for rid, target in rels.items():
        if target.startswith("ppt/theme/"):
            out["theme_part"] = target
    cands = sorted(out["texts"], key=lambda s: -len(s))
    pick = ""
    for s in cands:
        if "·" in s or "University" in s or "Symposium" in s:
            pick = s
            break
    out["footer_text"] = pick or (cands[0] if cands else "")
    return out


def parse_theme(z, part):
    root = read_xml(z, part)
    out = {"major": "", "minor": "", "ea": "", "colors": {}}
    if root is None:
        return out
    cs = root.find(".//a:clrScheme", NS)
    if cs is not None:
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
            lat, ea = mj.find("./a:latin", NS), mj.find("./a:ea", NS)
            out["major"] = lat.get("typeface", "") if lat is not None else ""
            out["ea"] = ea.get("typeface", "") if ea is not None else ""
        if mn is not None:
            lat = mn.find("./a:latin", NS)
            out["minor"] = lat.get("typeface", "") if lat is not None else ""
            if not out["ea"]:
                ea = mn.find("./a:ea", NS)
                out["ea"] = ea.get("typeface", "") if ea is not None else ""
    return out


def image_dims(data: bytes):
    if len(data) >= 24 and data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR":
        return struct.unpack(">II", data[16:24])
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


def parse_pptx(path: str) -> dict:
    out = {"path": path, "exists": os.path.isfile(path), "valid": False, "error": None,
           "slide_count": 0, "slide_width": 0.0, "slide_height": 0.0, "slides": [],
           "masters": [], "layouts": {}, "theme": {}, "media": {}, "media_dims": {},
           "all_text": "", "notes_count": 0, "has_notes_master": False}
    if not out["exists"]:
        out["error"] = "文件不存在"
        return out
    try:
        z = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as e:
        out["error"] = f"不是有效 zip/pptx: {e}"
        return out
    with z:
        names = set(z.namelist())
        if "ppt/presentation.xml" not in names:
            out["error"] = "缺少 ppt/presentation.xml"
            return out
        out["has_notes_master"] = any(n.startswith("ppt/notesMasters/") for n in names)
        pres = read_xml(z, "ppt/presentation.xml")
        if pres is None:
            out["error"] = "presentation.xml 解析失败"
            return out
        sz = pres.find("./p:sldSz", NS)
        if sz is not None:
            try:
                out["slide_width"] = float(sz.get("cx", 0))
                out["slide_height"] = float(sz.get("cy", 0))
            except ValueError:
                pass
        prels = parse_rels(z, "ppt/presentation.xml")
        slide_parts = []
        lst = pres.find("./p:sldIdLst", NS)
        if lst is not None:
            for it in lst:
                rid = it.get(R_ID)
                if rid and rid in prels:
                    slide_parts.append(prels[rid])
        if not slide_parts:
            slide_parts = sorted(n for n in names if re.match(r"ppt/slides/slide\d+\.xml$", n))
        for part in slide_parts:
            sl = parse_slide(z, part, out["slide_width"], out["slide_height"])
            sl["index"] = len(out["slides"]) + 1
            out["slides"].append(sl)
            if sl["notes"]:
                out["notes_count"] += 1
        master_parts = []
        for sl in out["slides"]:
            if sl["master_part"] and sl["master_part"] not in master_parts:
                master_parts.append(sl["master_part"])
        if not master_parts:
            for t in prels.values():
                if t.startswith("ppt/slideMasters/") and t not in master_parts:
                    master_parts.append(t)
        for mp in master_parts:
            m = parse_master(z, mp)
            out["masters"].append(m)
            for lp in m["layout_parts"]:
                lr = read_xml(z, lp)
                lname, phs = "", []
                if lr is not None:
                    c = lr.find("./p:cSld", NS)
                    lname = c.get("name", "") if c is not None else ""
                    for ph in lr.iter():
                        if local(ph.tag) == "ph":
                            phs.append({"type": ph.get("type", "body"), "idx": ph.get("idx")})
                out["layouts"][lname] = {"part": lp, "placeholders": phs}
            if m["theme_part"]:
                out["theme"] = parse_theme(z, m["theme_part"])
        for n in names:
            if n.startswith("ppt/media/"):
                out["media"][n] = z.getinfo(n).file_size
                if n.lower().endswith((".png", ".jpg", ".jpeg")):
                    try:
                        dims = image_dims(z.read(n))
                        if dims:
                            out["media_dims"][n] = dims
                    except (KeyError, OSError):
                        pass
        out["all_text"] = "\n".join("\n".join(s["texts"]) for s in out["slides"])
        out["slide_count"] = len(out["slides"])
        out["valid"] = out["slide_count"] > 0
        if not out["valid"]:
            out["error"] = "pptx 无幻灯片"
    return out


def template_info(path: str) -> dict:
    """提取模板事实：版式/占位符几何/母版页脚/主题/尺寸/样例页数。"""
    doc = parse_pptx(path)
    if not doc["valid"]:
        return {"available": False, "error": doc.get("error"), "path": path}
    footer = ""
    for m in doc["masters"]:
        if m.get("footer_text"):
            footer = m["footer_text"]
            break
    master_pos = {}
    for m in doc["masters"]:
        for k, v in (m.get("placeholder_pos") or {}).items():
            master_pos.setdefault(k, v)
    return {
        "available": True, "path": path, "valid": True,
        "layout_names": sorted(doc["layouts"].keys()),
        "layouts": doc["layouts"],
        "theme": doc["theme"],
        "slide_width": doc["slide_width"], "slide_height": doc["slide_height"],
        "master_pos": master_pos,
        "footer_text": footer,
        "master_texts": [m["texts"] for m in doc["masters"]],
        "sample_slides": doc["slide_count"],
        "sample_slide_titles": [s.get("title", "") for s in doc["slides"]],
    }


def template_audit(deck: dict, tf: dict) -> dict:
    """核对 deck 是否真的继承模板：页脚/版式/主题字体/主题色/页面尺寸。"""
    res = {"available": bool(tf.get("available")), "aspects": {}, "details": []}
    if not deck.get("valid") or not tf.get("available"):
        res["details"].append("deck 或模板不可用")
        return res
    aspects = res["aspects"]

    def norm(s):
        return re.sub(r"\s+", " ", (s or "")).strip().lower()

    foot = norm(tf.get("footer_text", ""))
    if foot:
        mtxt = norm(" ".join(t for m in deck["masters"] for t in m.get("texts", [])))
        hit = foot in mtxt or mtxt in foot or (
            len(set(foot.split()) & set(mtxt.split())) / max(1, len(set(foot.split()))) >= 0.8)
        aspects["footer"] = bool(hit)
        if not hit:
            res["details"].append("母版未见模板页脚")
    tlay = set(tf.get("layout_names") or [])
    dlay = set(deck.get("layouts", {}).keys())
    if tlay:
        used = {s["layout"] for s in deck["slides"] if s.get("layout")}
        matched = used & (tlay | dlay)
        aspects["layouts"] = len(matched) > 0 and len(used - (tlay | dlay)) <= max(1, len(used) // 3)
        res["used_layouts"] = sorted(used)
        res["matched_layouts"] = sorted(matched)
        if not aspects["layouts"]:
            res["details"].append(f"版式未继承: {sorted(used)[:3]}")
    tt, dt = tf.get("theme") or {}, deck.get("theme") or {}
    if tt.get("major") or tt.get("minor"):
        aspects["theme_fonts"] = (norm(tt.get("major")) == norm(dt.get("major")) and
                                  norm(tt.get("minor")) == norm(dt.get("minor")))
        if not aspects["theme_fonts"]:
            res["details"].append("主题字体与模板不一致")
    keys = ("accent1", "accent2", "dk2")
    pairs = [(tt.get("colors", {}).get(k), dt.get("colors", {}).get(k)) for k in keys]
    pairs = [(a, b) for a, b in pairs if a]
    if pairs:
        ok = sum(1 for a, b in pairs if norm(a) == norm(b)) / len(pairs)
        aspects["theme_colors"] = ok >= 0.66
        if not aspects["theme_colors"]:
            res["details"].append("主题色与模板不一致")
    if tf.get("slide_width") and deck.get("slide_width"):
        same = (abs(deck["slide_width"] - tf["slide_width"]) <= 0.02 * tf["slide_width"] and
                abs(deck["slide_height"] - tf["slide_height"]) <= 0.02 * tf["slide_height"])
        aspects["slide_size"] = bool(same)
        if not same:
            res["details"].append("页面尺寸与模板不一致")
    return res


def jaccard_text(a: str, b: str) -> float:
    def toks(s):
        s = (s or "").lower()
        cjk = re.findall(r"[\u4e00-\u9fff]", s)
        words = re.findall(r"[a-z0-9]+", s)
        return set(cjk) | set(words)
    A, B = toks(a), toks(b)
    if not A or not B:
        return 0.0
    return len(A & B) / len(A | B)


NUM_RE = re.compile(r"-?\d+(?:\.\d+)?")
REF_RE = re.compile(r"(?:Fig(?:ure)?\.?\s*|图\s*)(\d{1,2})|(?:Table\s*|表\s*)(\d{1,2})", re.I)


def refs_in(text: str) -> set:
    out = set()
    for m in REF_RE.finditer(text or ""):
        if m.group(1):
            out.add(f"Fig. {int(m.group(1))}")
        elif m.group(2):
            out.add(f"Table {int(m.group(2))}")
    return out


def number_present(text: str, value) -> bool:
    v = str(value).strip()
    if not v:
        return False
    pat = r"(?<![\d.])" + re.escape(v) + r"(?![\d.])"
    return bool(re.search(pat, text or ""))


def numbers_in(text: str) -> list:
    return NUM_RE.findall(text or "")
