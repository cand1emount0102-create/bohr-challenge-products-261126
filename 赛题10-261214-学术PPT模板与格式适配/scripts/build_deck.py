# -*- coding: utf-8 -*-
"""Step 3：按给定模板真实套用生成可编辑 .pptx（保留母版/版式/主题/页面尺寸）。

做法：复制模板 OOXML 包（母版/版式/主题原样保留），删除模板样例页，然后：
  · 每页引用模板真实版式（按占位符结构而非硬编码版式名挑选）
  · 标题/正文写入版式占位符 <p:ph>（不是满页浮动文本框）
  · 字号：标题 ≥ min_title（默认 28pt）、正文 ≥ min_body（默认 18pt），整册 1 档正文字号
  · 图片按容器等比缩放到页面内，绝不拉伸
  · 写入真实备注页 notesSlides（带独立 theme2.xml 的 notesMaster，避免 PowerPoint 报损）
  · 记录逐页构建参数到 build_report.json，供 audit_deck.py 独立复核

用法:
    python scripts/build_deck.py --template input/template.pptx --outline work/outline.json \
        --figures-dir input/figures --out output/deck.pptx --report work/build_report.json
"""
from __future__ import annotations

import argparse
import json
import os
import posixpath
import re
import sys
import zipfile
from xml.sax.saxutils import escape

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import pptx_lib as pl  # noqa: E402

EMU = 914400.0
FONT_LATIN = "Calibri"
FONT_EA = "Microsoft YaHei"
TITLE_COLOR = "1F3864"
BODY_COLOR = "333333"
SUB_COLOR = "2E75B6"

NOTES_MASTER = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<p:notesMaster xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
    'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
    '<p:cSld><p:bg><p:bgRef idx="1001"><a:schemeClr val="bg1"/></p:bgRef></p:bg><p:spTree>'
    '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
    '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/>'
    '<a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
    '<p:sp><p:nvSpPr><p:cNvPr id="2" name="Slide Image Placeholder 1"/>'
    '<p:cNvSpPr><a:spLocks noGrp="1" noRot="1" noChangeAspect="1"/></p:cNvSpPr>'
    '<p:nvPr><p:ph type="sldImg" idx="2"/></p:nvPr></p:nvSpPr>'
    '<p:spPr><a:xfrm><a:off x="685800" y="1143000"/><a:ext cx="5486400" cy="3086100"/></a:xfrm>'
    '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:noFill/>'
    '<a:ln w="12700"><a:solidFill><a:prstClr val="black"/></a:solidFill></a:ln></p:spPr>'
    '<p:txBody><a:bodyPr vert="horz" lIns="91440" tIns="45720" rIns="91440" bIns="45720" '
    'rtlCol="0" anchor="ctr"/><a:lstStyle/><a:p><a:endParaRPr lang="zh-CN" altLang="en-US"/>'
    '</a:p></p:txBody></p:sp>'
    '<p:sp><p:nvSpPr><p:cNvPr id="3" name="Notes Placeholder 2"/>'
    '<p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr>'
    '<p:nvPr><p:ph type="body" sz="quarter" idx="3"/></p:nvPr></p:nvSpPr>'
    '<p:spPr><a:xfrm><a:off x="685800" y="4400550"/><a:ext cx="5486400" cy="3600450"/></a:xfrm>'
    '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>'
    '<p:txBody><a:bodyPr vert="horz" lIns="91440" tIns="45720" rIns="91440" bIns="45720" rtlCol="0"/>'
    '<a:lstStyle/><a:p><a:endParaRPr lang="zh-CN" altLang="en-US"/></a:p></p:txBody></p:sp>'
    '</p:spTree></p:cSld>'
    '<p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" '
    'accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" hlink="hlink" '
    'folHlink="folHlink"/>'
    '<p:notesStyle><a:lvl1pPr marL="0" algn="l" defTabSz="914400" rtl="0" eaLnBrk="1" '
    'latinLnBrk="0" hangingPunct="1"><a:defRPr sz="1200" kern="1200"><a:solidFill>'
    '<a:schemeClr val="tx1"/></a:solidFill><a:latin typeface="+mn-lt"/><a:ea typeface="+mn-ea"/>'
    '<a:cs typeface="+mn-cs"/></a:defRPr></a:lvl1pPr></p:notesStyle></p:notesMaster>'
)

NOTES_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
    'relationships/theme" Target="../theme/theme2.xml"/></Relationships>'
)


def emu_in(inches: float) -> int:
    return int(round(inches * EMU))


def _ph_kind(t):
    if t in ("title", "ctrTitle"):
        return "title"
    if t in ("dt", "ftr", "sldNum", "sldImg", "hdr", "pic", "tbl", "chart", "dgm", "media", "clipArt"):
        return "meta"
    return "body"


def choose_layouts(facts: dict) -> dict:
    """按占位符结构挑选 cover/content 版式（不依赖版式英文名）。"""
    best_cover, best_content, best_section = None, None, None
    cs, ccs, css = -1, -1, -1
    for lay in facts.get("layouts", []):
        name = (lay.get("name") or "").lower()
        phs = lay.get("placeholders", [])
        kinds = [_ph_kind(p.get("type")) for p in phs]
        has_ctr = any(p.get("type") == "ctrTitle" for p in phs)
        has_title = any(p.get("type") == "title" for p in phs)
        has_sub = any(p.get("type") == "subTitle" for p in phs)
        bodies = [p for p in phs if _ph_kind(p.get("type")) == "body" and p.get("type") != "subTitle"]
        s = 0
        if has_ctr:
            s += 5
        if has_ctr and has_sub:
            s += 3
        if has_title and has_sub and not has_ctr:
            s += 2
        if "title slide" in name or "封面" in name or "标题幻灯片" in name:
            s += 2
        if "section" in name or "节" in name:
            s -= 2
        if any(k in name for k in ("vertical", "竖排", "垂直")):
            s -= 6
        if s > cs:
            cs, best_cover = s, lay
        s2 = 0
        if has_title:
            s2 += 3
        if len(bodies) == 1:
            s2 += 3
        elif len(bodies) > 1:
            s2 -= 2
        if "title and content" in name or "标题和内容" in name:
            s2 += 3
        if any(k in name for k in ("vertical", "竖排", "垂直")):
            s2 -= 6
        if "两栏" in name or "two content" in name or "comparison" in name or "比较" in name:
            s2 -= 1
        if "section" in name or "chapter" in name or "节" in name:
            s2 -= 2
        if s2 > ccs:
            ccs, best_content = s2, lay
        s3 = 0
        if ("section" in name or "节" in name) and has_title:
            s3 += 3
        if s3 > css:
            css, best_section = s3, lay
    out = {"cover": best_cover, "content": best_content, "section": best_section}
    if not out["cover"]:
        out["cover"] = out["content"]
    if not out["content"]:
        out["content"] = out["cover"]
    return out


def _para_xml(text: str, size_pt: float, color: str, bold: bool = False,
              bullet: bool = False, align: str = "l", space_after: int = 6) -> str:
    ppr = f'<a:pPr algn="{align}"' + (' marL="285750" indent="-228600"' if bullet else '') + '>'
    if bullet:
        ppr += '<a:buFont typeface="Arial"/><a:buChar char="•"/>'
    if space_after:
        ppr += f'<a:spcAft><a:spcPts val="{int(space_after * 100)}"/></a:spcAft>'
    ppr += '</a:pPr>'
    rpr = (f'<a:rPr lang="zh-CN" altLang="en-US" sz="{int(round(size_pt * 100))}" '
           f'b="{1 if bold else 0}" dirty="0"><a:solidFill><a:srgbClr val="{color}"/>'
           f'</a:solidFill><a:latin typeface="{FONT_LATIN}"/><a:ea typeface="{FONT_EA}"/></a:rPr>')
    lines = str(text).split("\n")
    segs = []
    for k, ln in enumerate(lines):
        if k:
            segs.append("<a:br/>")
        segs.append(f'<a:r>{rpr}<a:t>{escape(ln)}</a:t></a:r>')
    return f'<a:p>{ppr}{"".join(segs)}</a:p>'


def _sp_ph_xml(sid: int, name: str, ph_type, ph_idx, pos_in, paras: list, size_pt: float,
               color: str, bold: bool = False, bullet: bool = False, align: str = "l") -> str:
    x, y, w, h = (emu_in(v) for v in pos_in)
    if ph_type is None and ph_idx is not None:
        ph = f'<p:ph idx="{ph_idx}"/>'
    elif ph_type in ("title", "ctrTitle", "subTitle"):
        ph = f'<p:ph type="{ph_type}"/>' if ph_type == "ctrTitle" else \
            f'<p:ph type="{ph_type}"' + (f' idx="{ph_idx}"' if ph_idx is not None else '') + '/>'
    elif ph_type is None:
        ph = '<p:ph/>'
    else:
        ph = f'<p:ph type="{ph_type}"' + (f' idx="{ph_idx}"' if ph_idx is not None else '') + '/>'
    body = "".join(_para_xml(t, size_pt, color, bold, bullet, align) for t in paras if str(t).strip())
    if not body:
        body = f'<a:p><a:endParaRPr lang="zh-CN" altLang="en-US"/></a:p>'
    return (
        f'<p:sp><p:nvSpPr><p:cNvPr id="{sid}" name="{escape(name)}"/>'
        f'<p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr><p:nvPr>{ph}</p:nvPr></p:nvSpPr>'
        f'<p:spPr><a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{w}" cy="{h}"/></a:xfrm>'
        f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>'
        f'<p:txBody><a:bodyPr wrap="square" lIns="91440" tIns="45720" rIns="91440" '
        f'bIns="45720" anchor="t"><a:normAutofit/></a:bodyPr><a:lstStyle/>{body}</p:txBody></p:sp>'
    )


def _pic_xml(sid: int, rid: str, name: str, pos_in, descr: str = "") -> str:
    x, y, w, h = (emu_in(v) for v in pos_in)
    return (
        f'<p:pic><p:nvPicPr><p:cNvPr id="{sid}" name="{escape(name)}" '
        f'descr="{escape(descr[:180])}"/>'
        f'<p:cNvPicPr><a:picLocks noChangeAspect="1"/></p:cNvPicPr><p:nvPr/></p:nvPicPr>'
        f'<p:blipFill><a:blip r:embed="{rid}"/><a:stretch><a:fillRect/></a:stretch></p:blipFill>'
        f'<p:spPr><a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{w}" cy="{h}"/></a:xfrm>'
        f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr></p:pic>'
    )


def _slide_xml(shapes: list) -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<p:sld xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
        'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
        '<p:cSld><p:spTree>'
        '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
        '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/>'
        '<a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
        + "".join(shapes) +
        '</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sld>'
    )


def _notes_slide_xml(notes: str, page: int) -> str:
    ps = []
    for ln in str(notes).splitlines():
        if ln.strip():
            ps.append(f'<a:p><a:r><a:rPr lang="zh-CN" altLang="en-US" dirty="0"/><a:t>{escape(ln.strip())}</a:t></a:r></a:p>')
    if not ps:
        ps.append('<a:p><a:endParaRPr lang="zh-CN" altLang="en-US"/></a:p>')
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<p:notes xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
        'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"><p:cSld><p:spTree>'
        '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
        '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/>'
        '<a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
        '<p:sp><p:nvSpPr><p:cNvPr id="2" name="Slide Image Placeholder 1"/>'
        '<p:cNvSpPr><a:spLocks noGrp="1" noRot="1" noChangeAspect="1"/></p:cNvSpPr>'
        '<p:nvPr><p:ph type="sldImg"/></p:nvPr></p:nvSpPr><p:spPr/></p:sp>'
        '<p:sp><p:nvSpPr><p:cNvPr id="3" name="Notes Placeholder 2"/>'
        '<p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr>'
        '<p:nvPr><p:ph type="body" idx="1"/></p:nvPr></p:nvSpPr><p:spPr/>'
        '<p:txBody><a:bodyPr/><a:lstStyle/>' + "".join(ps) + '</p:txBody></p:sp>'
        '<p:sp><p:nvSpPr><p:cNvPr id="4" name="Slide Number Placeholder 3"/>'
        '<p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr>'
        '<p:nvPr><p:ph type="sldNum" sz="quarter" idx="5"/></p:nvPr></p:nvSpPr><p:spPr/>'
        '<p:txBody><a:bodyPr/><a:lstStyle/><a:p><a:fld id="{C9E5A7BD-5C04-4072-BE67-4A03C78CFF59}" '
        'type="slidenum"><a:rPr lang="zh-CN" altLang="en-US" smtClean="0"/><a:t>' + str(page) +
        '</a:t></a:fld><a:endParaRPr lang="zh-CN" altLang="en-US"/></a:p></p:txBody></p:sp>'
        '</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:notes>'
    )


def _vis_len(s: str) -> int:
    """可见宽度：CJK 全角按 2 个拉丁字符计。"""
    return sum(2 if ord(ch) > 0x2E80 else 1 for ch in str(s))


def est_lines(text: str, width_in: float, pt: float, bullet: bool = False) -> int:
    """按容器宽度与字号估算换行后的行数（保守：1 拉丁字符≈0.5em，CJK≈1em）。"""
    eff_w = max(1.0, width_in - 0.22 - (0.35 if bullet else 0.0))
    cap = max(4, int(eff_w / (pt * 0.5 / 72.0)))
    total = 0
    for part in str(text).split("\n"):
        v = _vis_len(part)
        total += max(1, (v + cap - 1) // cap)
    return total


def _block_h_in(texts: list, width_in: float, pt: float, bullet: bool = True,
                space_after_pt: float = 6.0) -> float:
    n = sum(est_lines(t, width_in, pt, bullet) for t in texts)
    return n * (pt * 1.22 / 72.0) + len(texts) * space_after_pt / 72.0


def fit_bullets(bullets: list, width_in: float, height_in: float, pt: float,
                min_keep: int = 1) -> tuple:
    """把要点压进正文容器：先丢末尾条目，再截断末条；不缩小字号。返回 (kept, dropped, truncated)。"""
    items = [str(b) for b in bullets if str(b).strip()]
    dropped, truncated = [], False
    budget = height_in - 0.10
    while len(items) > min_keep and _block_h_in(items, width_in, pt) > budget:
        dropped.insert(0, items.pop())
    if items and _block_h_in(items, width_in, pt) > budget:
        b = items[-1].rstrip("…")
        while len(b) > 16 and _block_h_in(items[:-1] + [b + "…"], width_in, pt) > budget:
            cut = max(12, len(b) - 8)
            if " " in b[cut - 12:cut]:
                cut = b.rfind(" ", cut - 14, cut)
                cut = cut if cut > 10 else max(12, len(b) - 8)
            b = b[:cut].rstrip(" ,;:")
        if len(b) < len(items[-1].rstrip("…")):
            items[-1] = b + "…"
            truncated = True
    return items, dropped, truncated


def fit_text_lines(text: str, width_in: float, pt: float, max_lines: int) -> tuple:
    """把单段文本（如封面标题）限制在 max_lines 行内：只截断不改字号。返回 (text, 原始估算行数)。"""
    s = str(text).strip()
    orig = est_lines(s, width_in, pt)
    if orig <= max_lines:
        return s, orig
    while len(s) > 12 and est_lines(s + "…", width_in, pt) > max_lines:
        cut = max(8, len(s) - 6)
        if " " in s[cut - 10:cut]:
            cut = s.rfind(" ", cut - 12, cut)
            cut = cut if cut > 8 else max(8, len(s) - 6)
        s = s[:cut].rstrip(" ,;:-")
    return s + "…", orig


def fit_box(pos_in, img_dims):
    """在给定期望区域内按原图宽高比放置，返回 (x,y,w,h)（英寸），不变形。"""
    ax, ay, aw, ah = pos_in
    iw, ih = img_dims
    ar = iw / float(ih)
    w = aw
    h = w / ar
    if h > ah:
        h = ah
        w = h * ar
    x = ax + (aw - w) / 2.0
    y = ay + (ah - h) / 2.0
    return (x, y, w, h)


def _pick_title_ph(layout: dict):
    phs = layout.get("placeholders", [])
    for p in phs:
        if p.get("type") in ("title", "ctrTitle"):
            return p
    return None


def _pick_body_ph(layout: dict):
    for p in layout.get("placeholders", []):
        if _ph_kind(p.get("type")) == "body" and p.get("type") not in ("subTitle",):
            return p
    return None


def _pick_sub_ph(layout: dict):
    for p in layout.get("placeholders", []):
        if p.get("type") == "subTitle":
            return p
    return None


def box_rects(sw_in: float, sh_in: float) -> dict:
    """按模板真实页面尺寸（英寸）计算版心矩形：16:9 与 4:3 等不同比例都不会越界。"""
    sw = sw_in if sw_in > 1 else 13.333
    sh = sh_in if sh_in > 1 else 7.5
    return {
        "cover_title": (0.075 * sw, 0.26 * sh, 0.85 * sw, 0.26 * sh),
        "cover_sub": (0.11 * sw, 0.56 * sh, 0.78 * sw, 0.16 * sh),
        "title": (0.05 * sw, 0.04 * sh, 0.90 * sw, 0.13 * sh),
        "body_full": (0.05 * sw, 0.20 * sh, 0.90 * sw, 0.70 * sh),
        "body_half": (0.05 * sw, 0.20 * sh, 0.44 * sw, 0.68 * sh),
        "figure": (0.505 * sw, 0.21 * sh, 0.44 * sw, 0.50 * sh),
    }


def build(template: str, outline: dict, figures_dir: str, out_path: str,
          body_pt: float = 18, title_pt: float = 28, cover_title_pt: float = 36) -> dict:
    facts = pl.inspect_template_file(template)
    if not facts.get("valid"):
        raise RuntimeError(f"模板不可用: {facts.get('error')}")
    rects = box_rects((facts.get("slide_width") or 0) / EMU, (facts.get("slide_height") or 0) / EMU)
    lays = choose_layouts(facts)
    cover_lay, content_lay = lays["cover"], lays["content"]
    if not cover_lay or not content_lay:
        raise RuntimeError("模板未找到可用的封面/正文版式")
    cover_title_ph = _pick_title_ph(cover_lay)
    cover_sub_ph = _pick_sub_ph(cover_lay) or _pick_body_ph(cover_lay)
    content_title_ph = _pick_title_ph(content_lay)
    content_body_ph = _pick_body_ph(content_lay)

    zin = zipfile.ZipFile(template)
    parts = {}
    for n in zin.namelist():
        if re.match(r"ppt/slides/", n) or re.match(r"ppt/notesSlides/", n) or \
                re.match(r"ppt/notesMasters/", n) or n == "ppt/theme/theme2.xml":
            continue
        parts[n] = zin.read(n)
    zin.close()
    if "ppt/theme/theme1.xml" not in parts:
        raise RuntimeError("模板缺少 ppt/theme/theme1.xml")
    parts["ppt/theme/theme2.xml"] = parts["ppt/theme/theme1.xml"]

    slides = outline.get("slides", [])
    report = {"template": template, "layouts_used": [], "slides": [], "params": {
        "body_pt": body_pt, "title_pt": title_pt, "cover_title_pt": cover_title_pt,
        "min_body_pt": body_pt, "min_title_pt": title_pt,
        "slide_in": [round(facts.get("slide_width", 0) / EMU, 3),
                     round(facts.get("slide_height", 0) / EMU, 3)],
        "box_in": {k: [round(x, 3) for x in v] for k, v in rects.items()}},
        "warnings": [], "fit_adjusted": []}

    n = len(slides)
    media_idx = 0
    for i, sl in enumerate(slides, 1):
        is_cover = (sl.get("layout") == "cover") or (i == 1 and sl.get("role") in ("封面", "Cover"))
        lay = cover_lay if is_cover else content_lay
        layout_file = posixpath.basename(lay["part"])
        layout_target = f"../slideLayouts/{layout_file}"
        rels = [f'<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/'
                f'officeDocument/2006/relationships/slideLayout" Target="{layout_target}"/>',
                f'<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/'
                f'officeDocument/2006/relationships/notesSlide" Target="../notesSlides/notesSlide{i}.xml"/>']
        shapes = []
        sid = 2
        rec = {"slide": i, "layout": lay["name"], "role": sl.get("role", ""),
               "placeholder_title": False, "placeholder_body": False, "pictures": [], "issues": []}
        if is_cover:
            tpos = rects["cover_title"]
            cover_txt, c_lines = fit_text_lines(sl.get("title", ""), tpos[2], cover_title_pt, 3)
            if c_lines > 3:
                report["fit_adjusted"].append(f"slide {i}: 封面标题超 3 行，已截断保留前文")
            sid += 1
            shapes.append(_sp_ph_xml(2, "Title 1", cover_title_ph.get("type") if cover_title_ph else "ctrTitle",
                                     cover_title_ph.get("idx") if cover_title_ph else None,
                                     tpos, [cover_txt], cover_title_pt, TITLE_COLOR,
                                     bold=True, align="ctr"))
            rec["placeholder_title"] = True
            sub = sl.get("subtitle") or " · ".join(sl.get("bullets") or [])
            if cover_sub_ph and sub:
                spos = rects["cover_sub"]
                sub_txt, _ = fit_text_lines(sub, spos[2], 18, 2)
                sid += 1
                shapes.append(_sp_ph_xml(sid, "Subtitle 2", cover_sub_ph.get("type") or "subTitle",
                                         cover_sub_ph.get("idx") if cover_sub_ph else "1",
                                         spos, [sub_txt], 18, SUB_COLOR, align="ctr"))
                rec["placeholder_body"] = True
            elif sub:
                report["warnings"].append(f"slide {i}: 封面版式无副标题占位符，副标题未写入")
        else:
            tt = rects["title"]
            t_txt, t_lines = fit_text_lines(sl.get("title", ""), tt[2], title_pt, 2)
            if t_lines > 2:
                report["fit_adjusted"].append(f"slide {i}: 标题超 2 行，已截断保留前文")
            sid += 1
            shapes.append(_sp_ph_xml(sid, "Title 1", "title", None, tt,
                                     [t_txt], title_pt, TITLE_COLOR, bold=True))
            rec["placeholder_title"] = True
            bullets = [b for b in (sl.get("bullets") or []) if str(b).strip()]
            fig_file = sl.get("figure")
            img_path = None
            if fig_file:
                cand = fig_file if os.path.isabs(fig_file) else os.path.join(figures_dir or "", fig_file)
                if os.path.isfile(cand):
                    img_path = cand
                else:
                    report["warnings"].append(f"slide {i}: 图片缺失 {fig_file}，该页仅保留文字")
            bpos = rects["body_half"] if img_path else rects["body_full"]
            if bullets and content_body_ph:
                kept, dropped, trunc = fit_bullets(bullets, bpos[2], bpos[3], body_pt)
                if dropped or trunc:
                    report["fit_adjusted"].append(
                        f"slide {i}: 正文容器估算超限，丢弃末尾 {len(dropped)} 条"
                        + ("并截断末条" if trunc else "") + "（未缩小字号）")
                sid += 1
                shapes.append(_sp_ph_xml(sid, "Content Placeholder 2",
                                         content_body_ph.get("type"),
                                         content_body_ph.get("idx", "1"),
                                         bpos, kept, body_pt, BODY_COLOR, bullet=True))
                rec["placeholder_body"] = True
            elif bullets and not content_body_ph:
                sid += 1
                shapes.append(_sp_ph_xml(sid, "Content TextBox", None, None,
                                         rects["body_full"], bullets, body_pt, BODY_COLOR, bullet=True))
                report["warnings"].append(f"slide {i}: 正文版式无占位符，已用文本框降级并记录")
            if img_path:
                data = open(img_path, "rb").read()
                dims = pl.image_dims(data) or (1600, 900)
                ext = pl.image_ext(data)
                media_idx += 1
                mname = f"ppt/media/fig{media_idx}.{ext}"
                parts[mname] = data
                rid = f"rId{3 + len(rec['pictures'])}"
                rels.append(f'<Relationship Id="{rid}" Type="http://schemas.openxmlformats.org/'
                            f'officeDocument/2006/relationships/image" Target="../media/fig{media_idx}.{ext}"/>')
                box = fit_box(rects["figure"], dims)
                sid += 1
                shapes.append(_pic_xml(sid, rid, f"Picture {sid}", box,
                                       sl.get("figure_caption") or sl.get("title", "")))
                rec["pictures"].append({"file": os.path.basename(img_path), "media": mname,
                                        "dims": list(dims), "box_in": [round(v, 3) for v in box]})
        parts[f"ppt/slides/slide{i}.xml"] = _slide_xml(shapes).encode("utf-8")
        parts[f"ppt/slides/_rels/slide{i}.xml.rels"] = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            + "".join(rels) + '</Relationships>').encode("utf-8")
        notes = sl.get("notes") or f"第 {i} 页：{sl.get('title', '')}"
        parts[f"ppt/notesSlides/notesSlide{i}.xml"] = _notes_slide_xml(notes, i).encode("utf-8")
        parts[f"ppt/notesSlides/_rels/notesSlide{i}.xml.rels"] = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
            'relationships/notesMaster" Target="../notesMasters/notesMaster1.xml"/>'
            f'<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
            f'relationships/slide" Target="../slides/slide{i}.xml"/></Relationships>').encode("utf-8")
        report["slides"].append(rec)
        if lay["name"] not in report["layouts_used"]:
            report["layouts_used"].append(lay["name"])

    parts["ppt/notesMasters/notesMaster1.xml"] = NOTES_MASTER.encode("utf-8")
    parts["ppt/notesMasters/_rels/notesMaster1.xml.rels"] = NOTES_RELS.encode("utf-8")

    # presentation.xml
    pres = parts["ppt/presentation.xml"].decode("utf-8")
    prels = parts["ppt/_rels/presentation.xml.rels"].decode("utf-8")
    ids = re.findall(r'Id="(rId\d+)"', prels)
    next_id = max([int(re.search(r"\d+", x).group(0)) for x in ids] + [0]) + 1
    slide_rids = []
    add_rels = []
    for i in range(1, n + 1):
        rid = f"rId{next_id}"
        next_id += 1
        slide_rids.append(rid)
        add_rels.append(f'<Relationship Id="{rid}" Type="http://schemas.openxmlformats.org/'
                        f'officeDocument/2006/relationships/slide" Target="slides/slide{i}.xml"/>')
    nm_rid = f"rId{next_id}"
    add_rels.append(f'<Relationship Id="{nm_rid}" Type="http://schemas.openxmlformats.org/'
                    f'officeDocument/2006/relationships/notesMaster" '
                    f'Target="notesMasters/notesMaster1.xml"/>')
    prels = re.sub(r'<Relationship [^>]*Type="[^"]*/(?:slide|notesMaster)"[^>]*/>', "", prels)
    prels = prels.replace("</Relationships>", "".join(add_rels) + "</Relationships>")
    parts["ppt/_rels/presentation.xml.rels"] = prels.encode("utf-8")

    sld_ids = "".join(f'<p:sldId id="{255 + i}" r:id="{rid}"/>' for i, rid in enumerate(slide_rids, 1))
    new_lst = f"<p:sldIdLst>{sld_ids}</p:sldIdLst>"
    if re.search(r"<p:sldIdLst>.*?</p:sldIdLst>", pres, re.S):
        pres = re.sub(r"<p:sldIdLst>.*?</p:sldIdLst>", new_lst, pres, flags=re.S)
    elif re.search(r"<p:sldIdLst\s*/>", pres):
        pres = re.sub(r"<p:sldIdLst\s*/>", new_lst, pres)
    else:
        pres = pres.replace("<p:sldSz", new_lst + "<p:sldSz", 1)
    nm_lst = f'<p:notesMasterIdLst><p:notesMasterId r:id="{nm_rid}"/></p:notesMasterIdLst>'
    pres = re.sub(r"<p:notesMasterIdLst>.*?</p:notesMasterIdLst>", "", pres, flags=re.S)
    if "</p:sldMasterIdLst>" in pres:
        pres = pres.replace("</p:sldMasterIdLst>", "</p:sldMasterIdLst>" + nm_lst, 1)
    else:
        pres = pres.replace("<p:sldSz", nm_lst + "<p:sldSz", 1)
    if "<p:notesSz" not in pres:
        pres = pres.replace("</p:presentation>",
                            '<p:notesSz cx="6858000" cy="9144000"/></p:presentation>')
    parts["ppt/presentation.xml"] = pres.encode("utf-8")

    # Content_Types
    ct = parts["[Content_Types].xml"].decode("utf-8")
    ct = re.sub(r'<Override PartName="/ppt/(?:slides/slide\d+|notesSlides/notesSlide\d+|notesMasters/notesMaster\d+|theme/theme2)\.xml"[^>]*/>', "", ct)
    for ext in ("png", "jpg", "gif", "bmp"):
        if f'Default Extension="{ext}"' not in ct and any(k.endswith("." + ext) for k in parts):
            ct = ct.replace("</Types>", f'<Default Extension="{ext}" ContentType="image/{"jpeg" if ext == "jpg" else ext}"/></Types>')
    add = []
    for i in range(1, n + 1):
        add.append(f'<Override PartName="/ppt/slides/slide{i}.xml" ContentType="application/'
                   f'vnd.openxmlformats-officedocument.presentationml.slide+xml"/>')
        add.append(f'<Override PartName="/ppt/notesSlides/notesSlide{i}.xml" ContentType="application/'
                   f'vnd.openxmlformats-officedocument.presentationml.notesSlide+xml"/>')
    add.append('<Override PartName="/ppt/notesMasters/notesMaster1.xml" ContentType="application/'
               'vnd.openxmlformats-officedocument.presentationml.notesMaster+xml"/>')
    add.append('<Override PartName="/ppt/theme/theme2.xml" ContentType="application/'
               'vnd.openxmlformats-officedocument.theme+xml"/>')
    ct = ct.replace("</Types>", "".join(add) + "</Types>")
    parts["[Content_Types].xml"] = ct.encode("utf-8")

    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zout:
        for name, data in parts.items():
            zout.writestr(name, data)
    return report


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--template", required=True)
    ap.add_argument("--outline", required=True)
    ap.add_argument("--figures-dir", default="")
    ap.add_argument("--out", required=True)
    ap.add_argument("--report", default="")
    ap.add_argument("--body-pt", type=float, default=18)
    ap.add_argument("--title-pt", type=float, default=28)
    a = ap.parse_args()
    outline = json.load(open(a.outline, encoding="utf-8"))
    try:
        rep = build(a.template, outline, a.figures_dir, a.out, a.body_pt, a.title_pt)
    except Exception as e:  # noqa: BLE001
        if a.report:
            os.makedirs(os.path.dirname(os.path.abspath(a.report)), exist_ok=True)
            json.dump({"ok": False, "error": str(e)}, open(a.report, "w", encoding="utf-8"),
                      ensure_ascii=False, indent=2)
        print(f"[build_deck] 失败: {e}")
        sys.exit(3)
    rep["ok"] = True
    if a.report:
        os.makedirs(os.path.dirname(os.path.abspath(a.report)), exist_ok=True)
        json.dump(rep, open(a.report, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"[build_deck] {a.out}: {len(rep['slides'])} 页, 版式 {rep['layouts_used']}, "
          f"警告 {len(rep['warnings'])}")


if __name__ == "__main__":
    main()
