# -*- coding: utf-8 -*-
"""Step 5 按模板生成可编辑 pptx（纯标准库 OOXML，不依赖 python-pptx）。

做法：打开模板包 → 保留母版/版式/主题/页面尺寸 → 去掉模板自带样例页 →
按 deck_spec 为每页写 slide XML（标题/正文占位符继承版式、图片等比嵌入、备注页写入 notesSlide）→
写回包。生成结果是标准 OOXML，PowerPoint/LibreOffice 可逐页编辑。

用法:
  python build_deck.py --spec work/deck_spec.json --template input/template.pptx \
      --out output/deck.pptx --report work/build_report.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import shutil
import sys
import zipfile
from datetime import datetime
from xml.sax.saxutils import escape

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import pptx_lite  # noqa: E402

EMU = 914400
NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
NS_P = "http://schemas.openxmlformats.org/presentationml/2006/main"
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
REL_SLIDE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide"
REL_LAYOUT = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout"
REL_NOTES = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesSlide"
REL_NOTES_MASTER = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesMaster"
REL_IMAGE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image"
REL_THEME = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme"


def emu(inch):
    return int(round(inch * EMU))


def load_json(p, default=None):
    try:
        return json.load(open(p, encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def text_units(s):
    """估算文本宽度（以字号 em 为单位）：CJK 1.0，ASCII 0.52。"""
    u = 0.0
    for ch in s:
        if "\u4e00" <= ch <= "\u9fff" or "\u3000" <= ch <= "\u303f" or "\uff00" <= ch <= "\uffef":
            u += 1.0
        elif ch in "—–":
            u += 0.9
        else:
            u += 0.52
    return max(0.5, u)


def est_lines(text, font_pt, box_w_in, pad_in=0.18):
    avail_pt = max(20.0, (box_w_in - pad_in) * 72.0)
    per_line = max(4.0, avail_pt / font_pt)
    lines = 0
    for seg in str(text).split("\n"):
        units = text_units(seg)
        lines += max(1, int(math.ceil(units / per_line)))
    return lines


def fit_title(title, box_w, box_h, cands=(32, 30, 28, 26), min_pt=26):
    for sz in cands:
        if sz < min_pt:
            continue
        lines = est_lines(title, sz, box_w, pad_in=0.25)
        if lines * sz * 1.22 <= (box_h - 0.08) * 72 and lines <= 2:
            return sz, lines
    return min_pt, est_lines(title, min_pt, box_w, pad_in=0.25)


def fit_body(bullets, box_w, box_h, cands, min_pt=16):
    if not bullets:
        return 18
    for sz in cands:
        if sz < min_pt:
            continue
        total_pt = 0.0
        for b in bullets:
            lines = est_lines(b, sz, box_w, pad_in=0.32)
            total_pt += lines * sz * 1.22 + 5.0
        if total_pt <= (box_h - 0.08) * 72:
            return sz
    return max(min_pt, min(cands)) if cands else min_pt


def rpr_xml(sz, bold, color, latin, ea, tag="a:rPr"):
    return (f'<{tag} lang="zh-CN" sz="{int(round(sz * 100))}" b="{1 if bold else 0}" dirty="0">'
            f'<a:solidFill><a:srgbClr val="{color}"/></a:solidFill>'
            f'<a:latin typeface="{escape(latin)}"/><a:ea typeface="{escape(ea)}"/></{tag}>')


def para_xml(text, sz, bold, color, latin, ea, bullet=False, align=None, space_after=0):
    ppr = ""
    if bullet:
        ppr = '<a:pPr marL="228600" indent="-228600">'
        if align:
            ppr += f'<a:val algn="{align}"/>'
        ppr += '<a:buClr><a:srgbClr val="%s"/></a:buClr><a:buSzPct val="90000"/><a:buFont typeface="Arial"/><a:buChar char="•"/></a:pPr>' % ("1F4E79")
    elif align or space_after:
        attrs = []
        if align:
            attrs.append(f'algn="{align}"')
        ppr = "<a:pPr " + " ".join(attrs) + ">" if attrs else "<a:pPr>"
        if space_after:
            ppr += f'<a:spcAft><a:spcPts val="{int(space_after * 100)}"/></a:spcAft>'
        if align:
            ppr += '<a:buNone/>'
        ppr += "</a:pPr>"
    t = escape(str(text))
    return (f'<a:p>{ppr}<a:r>{rpr_xml(sz, bold, color, latin, ea)}<a:t>{t}</a:t></a:r>'
            f'<a:endParaRPr lang="zh-CN" sz="{int(round(sz * 100))}"/></a:p>')


def txbody_xml(paras, bodypr="", lststyle="<a:lstStyle/>"):
    return f"<p:txBody><a:bodyPr wrap=\"square\" anchor=\"t\"{bodypr}/>{lststyle}{''.join(paras)}</p:txBody>"


def sp_xml(sid, name, ph_type, ph_idx, pos, paras, anchor="t"):
    x, y, w, h = (emu(v) for v in pos)
    if ph_type:
        ph_attr = f' type="{ph_type}"' if ph_type != "body" else ""
        idx_attr = f' idx="{ph_idx}"' if ph_idx is not None else ""
        nvpr = f"<p:nvPr><p:ph{ph_attr}{idx_attr}/></p:nvPr>"
    else:
        nvpr = "<p:nvPr/>"
    return (
        f'<p:sp><p:nvSpPr><p:cNvPr id="{sid}" name="{escape(name)}"/>'
        f'<p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr>{nvpr}</p:nvSpPr>'
        f'<p:spPr><a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{w}" cy="{h}"/></a:xfrm>'
        f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:noFill/></p:spPr>'
        f"<p:txBody><a:bodyPr wrap=\"square\" anchor=\"{anchor}\"/><a:lstStyle/>{''.join(paras)}</p:txBody></p:sp>")


def pic_xml(sid, rid, name, pos, descr=""):
    x, y, w, h = (emu(v) for v in pos)
    return (
        f'<p:pic><p:nvPicPr><p:cNvPr id="{sid}" name="{escape(name)}" descr="{escape(descr)}"/>'
        f'<p:cNvPicPr><a:picLocks noChangeAspect="1"/></p:cNvPicPr><p:nvPr/></p:nvPicPr>'
        f'<p:blipFill><a:blip r:embed="{rid}"/><a:stretch><a:fillRect/></a:stretch></p:blipFill>'
        f'<p:spPr><a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{w}" cy="{h}"/></a:xfrm>'
        f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr></p:pic>')


def _cell_xml(text, header, fill, border, font_pt, latin, ea, color):
    rpr = (f'<a:rPr lang="zh-CN" sz="{int(round(font_pt * 100))}" b="{1 if header else 0}" dirty="0">'
           f'<a:solidFill><a:srgbClr val="{color}"/></a:solidFill>'
           f'<a:latin typeface="{escape(latin)}"/><a:ea typeface="{escape(ea)}"/></a:rPr>')
    def ln(w):
        return (f'<a:ln{w} w="6350" cap="sq" cmpd="sng" algn="ctr"><a:solidFill>'
                f'<a:srgbClr val="{border}"/></a:solidFill></a:ln{w}>')
    border_xml = ln("L") + ln("R") + ln("T") + ln("B")
    return ('<a:tc><a:txBody><a:bodyPr/><a:lstStyle/><a:p>'
            f'<a:r>{rpr}<a:t>{escape(str(text))}</a:t></a:r>'
            f'<a:endParaRPr lang="zh-CN" sz="{int(round(font_pt * 100))}"/></a:p></a:txBody>'
            f'<a:tcPr marL="64008" marR="64008" marT="45720" marB="45720" anchor="ctr">'
            f'{border_xml}<a:solidFill><a:srgbClr val="{fill}"/></a:solidFill></a:tcPr></a:tc>')


def _row_heights(cols, rows, widths, font_pt):
    hs = []
    for r in [cols] + rows:
        mx = 1
        for j in range(len(cols)):
            cell = r[j] if j < len(r) else ""
            mx = max(mx, est_lines(cell, font_pt, widths[j], pad_in=0.16))
        hs.append(max(0.30, mx * font_pt * 1.28 / 72.0 + 0.10))
    return hs


def _fit_table(columns, rows, box_w_in, box_h_in, max_pt=14, min_pt=9):
    cols = [str(c) for c in columns]
    rows = [[str(c) for c in r] for r in rows]
    weights = []
    for j in range(len(cols)):
        vals = [cols[j]] + [r[j] if j < len(r) else "" for r in rows]
        weights.append(max(3.0, min(26.0, max(text_units(v) for v in vals))))
    tot = sum(weights) or 1.0
    widths = [max(0.62, box_w_in * w / tot) for w in weights]
    scale = box_w_in / sum(widths)
    widths = [w * scale for w in widths]
    for sz in range(max_pt, min_pt - 1, -1):
        hs = _row_heights(cols, rows, widths, sz)
        if sum(hs) <= box_h_in:
            return sz, hs, rows, widths
    sz = min_pt
    hs = _row_heights(cols, rows, widths, sz)
    while len(rows) > 1 and sum(hs) > box_h_in:
        rows = rows[:-1]
        hs = _row_heights(cols, rows, widths, sz)
    return sz, hs, rows, widths


def table_xml(sid, name, pos, columns, rows, font_pt, row_heights, widths, header_fill, body_color, latin, ea, border):
    x, y, w, h = (emu(v) for v in pos)
    grid = "".join(f'<a:gridCol w="{emu(wd)}"/>' for wd in widths)
    trs = []
    all_rows = [list(columns)] + [list(r) for r in rows]
    for i, r in enumerate(all_rows):
        header = i == 0
        fill = header_fill if header else ("F2F5F9" if i % 2 == 0 else "FFFFFF")
        color = "FFFFFF" if header else body_color
        tcs = []
        for j in range(len(columns)):
            cell = r[j] if j < len(r) else ""
            tcs.append(_cell_xml(cell, header, fill, border, font_pt, latin, ea, color))
        rh = emu(row_heights[i] if i < len(row_heights) else 0.3)
        trs.append(f'<a:tr h="{rh}">' + "".join(tcs) + "</a:tr>")
    return (
        f'<p:graphicFrame><p:nvGraphicFramePr><p:cNvPr id="{sid}" name="{escape(name)}"/>'
        '<p:cNvGraphicFramePr><a:graphicFrameLocks noGrp="1"/></p:cNvGraphicFramePr><p:nvPr/></p:nvGraphicFramePr>'
        f'<p:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{w}" cy="{h}"/></p:xfrm>'
        '<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/table">'
        '<a:tbl><a:tblPr firstRow="1" bandRow="1"><a:tableStyleId>{5C22544A-7EE6-4342-B048-85BDC9FD1C3A}</a:tableStyleId></a:tblPr>'
        f'<a:tblGrid>{grid}</a:tblGrid>' + "".join(trs) + '</a:tbl></a:graphicData></a:graphic></p:graphicFrame>')


def notes_slide_xml(notes_text):
    paras = []
    for ln in str(notes_text or "").splitlines() or [""]:
        paras.append(f'<a:p><a:r><a:rPr lang="zh-CN" dirty="0"/><a:t>{escape(ln)}</a:t></a:r>'
                     f'<a:endParaRPr lang="zh-CN"/></a:p>')
    if not paras:
        paras = ['<a:p><a:endParaRPr lang="zh-CN"/></a:p>']
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<p:notes xmlns:a="{NS_A}" xmlns:p="{NS_P}" xmlns:r="{NS_R}">'
        '<p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
        '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
        '<p:sp><p:nvSpPr><p:cNvPr id="2" name="Slide Image Placeholder 1"/><p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr>'
        '<p:nvPr><p:ph type="sldImg" idx="2"/></p:nvPr></p:nvSpPr><p:spPr/></p:sp>'
        '<p:sp><p:nvSpPr><p:cNvPr id="3" name="Notes Placeholder 2"/><p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr>'
        '<p:nvPr><p:ph type="body" idx="3"/></p:nvPr></p:nvSpPr><p:spPr/>'
        f"<p:txBody><a:bodyPr/><a:lstStyle/>{''.join(paras)}</p:txBody></p:sp>"
        '<p:sp><p:nvSpPr><p:cNvPr id="4" name="Slide Number Placeholder 3"/><p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr>'
        '<p:nvPr><p:ph type="sldNum" idx="5"/></p:nvPr></p:nvSpPr><p:spPr/></p:sp>'
        '</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:notes>'
    )


def main():
    ap = argparse.ArgumentParser(description="Q8 Step5：按模板生成可编辑 pptx")
    ap.add_argument("--spec", default="work/deck_spec.json")
    ap.add_argument("--template", default=None)
    ap.add_argument("--out", default="output/deck.pptx")
    ap.add_argument("--config", default=None)
    ap.add_argument("--notes-master", default=None)
    ap.add_argument("--report", default=None)
    a = ap.parse_args()

    cfg = load_json(a.config or os.path.join(HERE, "..", "assets", "deck_config.json"), {})
    spec = load_json(a.spec, {})
    slides = spec.get("slides") or []
    if not slides:
        sys.exit("deck_spec 为空：没有可生成的幻灯片")
    template = a.template or (spec.get("meta") or {}).get("template") or ""
    if not template or not os.path.isfile(template):
        sys.exit(f"模板不存在: {template}")
    notes_master_src = a.notes_master or os.path.join(HERE, "..", "assets", "notes_master.json")
    out = os.path.abspath(a.out)
    os.makedirs(os.path.dirname(out), exist_ok=True)

    # ---- 载入模板包 ----
    with zipfile.ZipFile(template) as zin:
        parts = {n: zin.read(n) for n in zin.namelist()}
    tf = pptx_lite.template_info(template)
    if not tf.get("available"):
        sys.exit(f"模板解析失败: {tf.get('error')}")

    # 版式映射
    layout_by_name = {}
    for n, data in list(parts.items()):
        m = re.match(r"ppt/slideLayouts/(slideLayout\d+\.xml)$", n)
        if m:
            mm = re.search(rb'<p:cSld[^>]*\bname="([^"]+)"', data)
            if mm:
                layout_by_name[mm.group(1).decode("utf-8")] = n
    tf_layouts = tf.get("layouts") or {}

    def _norm_layout(s):
        return re.sub(r"[\s_\-]+", "", str(s or "").lower())

    def choose_layout(want, is_title, has_bullets):
        """按名字优先、占位符语义兜底选择模板版式（兼容中文/自定义版式名与 4:3 模板）。"""
        names = list(layout_by_name.keys())
        if not names:
            return "", "", None

        def linfo(n):
            return tf_layouts.get(n) or {}

        def phs(n):
            return [p.get("type") or "body" for p in (linfo(n).get("placeholders") or [])]

        def has(n, types):
            return any(t in types for t in phs(n))

        def vertical(n):
            return ("vertical" in n.lower()) or ("竖排" in n) or ("竖" in n)

        for n in names:
            if want and (n == want or _norm_layout(n) == _norm_layout(want)):
                return n, layout_by_name[n], linfo(n)
        if is_title:
            ctr = [n for n in names if "ctrTitle" in phs(n)]
            c = [n for n in ctr if has(n, ("subTitle", "body", "obj"))] or ctr
            strong = ("title slide", "封面", "标题幻灯片", "cover")
            for n in c:
                if any(k in n.lower() for k in strong):
                    return n, layout_by_name[n], linfo(n)
            c = [n for n in c if not vertical(n)] or c
            if c:
                return c[0], layout_by_name[c[0]], linfo(c[0])
        if has_bullets:
            c = [n for n in names if has(n, ("title", "ctrTitle")) and has(n, ("body", "obj", "tx"))]
        else:
            c = [n for n in names if has(n, ("title", "ctrTitle")) and not has(n, ("body", "obj", "tx"))]
        if not c:
            c = [n for n in names if has(n, ("title", "ctrTitle"))] or names
        c = [n for n in c if not vertical(n)] or c
        strong = ("title and content", "标题和内容", "标题与内容", "figure", "only", "仅标题") if not has_bullets else \
                 ("title and content", "标题和内容", "标题与内容")
        for n in c:
            if any(k in n.lower() for k in strong):
                return n, layout_by_name[n], linfo(n)

        def body_count(n):
            return sum(1 for t in phs(n) if t in ("body", "obj", "tx", "pic"))
        c.sort(key=lambda n: (body_count(n), len(phs(n))))
        return c[0], layout_by_name[c[0]], linfo(c[0])

    # 主题
    theme = tf.get("theme") or {}
    latin = theme.get("minor") or (cfg.get("fonts") or {}).get("latin_fallback", "Calibri")
    ea = theme.get("ea") or (cfg.get("fonts") or {}).get("ea_fallback", "Microsoft YaHei")
    font_fallback = ""
    if os.name != "nt" and shutil.which("fc-list"):
        try:
            import subprocess as _sp
            _r = _sp.run(["fc-list", ":lang=zh", "family"], capture_output=True, timeout=15)
            installed = _r.stdout.decode("utf-8", "replace")
            if ea and ea not in installed:
                for cand in ("Noto Sans CJK SC", "Noto Serif CJK SC", "Source Han Sans SC",
                             "Source Han Sans CN", "WenQuanYi Micro Hei", "WenQuanYi Zen Hei",
                             "Droid Sans Fallback"):
                    if cand in installed:
                        font_fallback = f"ea {ea!r} 不在渲染机字体库，正文改用可用中文字体 {cand!r}（主题 part 与母版不改）"
                        ea = cand
                        break
                else:
                    font_fallback = f"ea {ea!r} 未安装且未发现候选中文字体，交由渲染器回退"
        except Exception as _e:  # noqa: BLE001
            font_fallback = f"字体探测失败: {_e}"
    colors = cfg.get("colors", {})
    dk2 = (theme.get("colors") or {}).get("dk2", "")
    title_color = dk2 if re.fullmatch(r"[0-9a-fA-F]{6}", dk2 or "") else colors.get("title", "1F3864")
    body_color = colors.get("body", "333333")
    sub_color = colors.get("subtitle", "2E75B6")
    geom = cfg.get("geometry", {})
    g_title = geom.get("title", [0.67, 0.30, 12.0, 1.25])
    g_body = geom.get("body", [0.67, 1.75, 12.0, 4.95])
    g_body_pic = geom.get("body_with_picture", [0.67, 1.75, 4.95, 4.95])
    g_pic = geom.get("picture", [5.85, 1.95, 6.75, 3.797])
    g_ctitle = geom.get("cover_title", [0.85, 1.75, 11.63, 1.95])
    g_csub = geom.get("cover_subtitle", [1.0, 3.95, 11.33, 1.5])
    cands = cfg.get("body_pt_candidates", [20, 19, 18, 17, 16])
    min_body = int(cfg.get("min_body_pt", 16))
    min_title = int(cfg.get("min_title_pt", 26))
    slide_w_in = tf["slide_width"] / EMU
    slide_h_in = tf["slide_height"] / EMU
    # 若模板不是 16:9，按比例缩放几何（以 13.333x7.5 为基准）
    sx, sy = slide_w_in / 13.3333, slide_h_in / 7.5

    def sx_rect(r):
        return [r[0] * sx, r[1] * sy, r[2] * sx, r[3] * sy]

    g_title, g_body, g_body_pic, g_pic = map(sx_rect, (g_title, g_body, g_body_pic, g_pic))
    g_ctitle, g_csub = map(sx_rect, (g_ctitle, g_csub))

    # ---- 清掉模板样例页与旧备注页 ----
    for n in list(parts):
        if re.match(r"ppt/slides/(_rels/)?slide\d+\.xml(\.rels)?$", n):
            parts.pop(n, None)
        elif re.match(r"ppt/notesSlides/(_rels/)?notesSlide\d+\.xml(\.rels)?$", n):
            parts.pop(n, None)
    # 去掉旧 slide 关系
    prels_name = "ppt/_rels/presentation.xml.rels"
    prels = parts[prels_name].decode("utf-8")
    prels = re.sub(r'<Relationship [^>]*Type="[^"]*/slide"[^>]*/>', "", prels)
    existing_rids = set(re.findall(r'Id="(rId\d+)"', prels))
    rid_counter = 900

    def new_rid():
        nonlocal rid_counter
        while f"rId{rid_counter}" in existing_rids:
            rid_counter += 1
        rid = f"rId{rid_counter}"
        existing_rids.add(rid)
        rid_counter += 1
        return rid

    pres_name = "ppt/presentation.xml"
    pres = parts[pres_name].decode("utf-8")
    pres = re.sub(r"<p:sldIdLst>.*?</p:sldIdLst>", "<p:sldIdLst/>", pres, flags=re.S)
    # 处理 notesMaster
    has_notes_master = any(n.startswith("ppt/notesMasters/notesMaster") and n.endswith(".xml") for n in parts)
    notes_master_part = ""
    if not has_notes_master:
        if os.path.isfile(notes_master_src):
            nm_raw = open(notes_master_src, encoding="utf-8").read()
            if notes_master_src.lower().endswith(".json"):
                nm_xml = (json.loads(nm_raw) or {}).get("notes_master_xml") or ""
            else:
                nm_xml = nm_raw
            notes_master_part = "ppt/notesMasters/notesMaster1.xml"
            parts[notes_master_part] = nm_xml.encode("utf-8")
            # 找一个 theme part（presentation rels 里 type=theme）
            tm = re.search(r'Target="([^"]+)"[^>]*Type="[^"]*/theme"|Type="[^"]*/theme"[^>]*Target="([^"]+)"', prels)
            theme_target = (tm.group(1) or tm.group(2)) if tm else "theme/theme1.xml"
            theme_target = theme_target.lstrip("/")
            if not theme_target.startswith("ppt/"):
                theme_target = "ppt/" + theme_target
            # 给备注母版一份独立 theme part（与 python-pptx/Office 结构一致，避免共享 theme 引发修复）
            theme_part_src = "ppt/theme/theme1.xml" if "ppt/theme/theme1.xml" in parts else theme_target
            if "ppt/theme/theme2.xml" not in parts and theme_part_src in parts:
                parts["ppt/theme/theme2.xml"] = parts[theme_part_src]
                notes_theme_target = "../theme/theme2.xml"
            else:
                rel_theme = os.path.relpath(theme_target, "ppt/notesMasters").replace("\\", "/")
                notes_theme_target = rel_theme
            parts["ppt/notesMasters/_rels/notesMaster1.xml.rels"] = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                f'<Relationship Id="rId1" Type="{REL_THEME}" Target="{notes_theme_target}"/>'
                "</Relationships>").encode("utf-8")
            rid_nm = new_rid()
            prels = prels.replace("</Relationships>",
                                  f'<Relationship Id="{rid_nm}" Type="{REL_NOTES_MASTER}" Target="notesMasters/notesMaster1.xml"/></Relationships>')
            if "<p:notesMasterIdLst>" in pres:
                pres = re.sub(r"<p:notesMasterIdLst>.*?</p:notesMasterIdLst>", "", pres, flags=re.S)
            nm_lst = f'<p:notesMasterIdLst><p:notesMasterId r:id="{rid_nm}"/></p:notesMasterIdLst>'
            if "</p:sldMasterIdLst>" in pres:
                pres = pres.replace("</p:sldMasterIdLst>", "</p:sldMasterIdLst>" + nm_lst, 1)
            else:
                pres = pres.replace("<p:sldIdLst", nm_lst + "<p:sldIdLst", 1)
        else:
            notes_master_part = ""
    else:
        notes_master_part = next(n for n in parts if n.startswith("ppt/notesMasters/notesMaster") and n.endswith(".xml"))

    # ---- 逐页生成 ----
    slides_xml_entries = []
    media_report = {}
    all_media_parts = {n for n in parts if n.startswith("ppt/media/")}
    img_counter = 0
    report_slides = []
    warnings = []
    layout_map_notes = {}

    for idx, sl in enumerate(slides, 1):
        title = str(sl.get("title") or "").strip()
        bullets = [str(b).strip() for b in (sl.get("bullets") or []) if str(b).strip()]
        subtitle = str(sl.get("subtitle") or "").strip()
        notes = str(sl.get("notes") or "").strip()
        figs = sl.get("figures") or []
        is_title = idx == 1 and (sl.get("role") == "title" or (sl.get("layout") == "Title Slide"))
        want_layout = sl.get("layout")
        if not want_layout:
            want_layout = "Title Slide" if is_title else ("Title and Content" if bullets or figs else "Title Only")
        layout_name, layout_part, linfo = choose_layout(want_layout, is_title, bool(bullets))
        if not layout_part:
            layout_part = next(iter(layout_by_name.values()), "")
            layout_name = next(iter(layout_by_name.keys()), "")
        if want_layout and _norm_layout(layout_name) != _norm_layout(want_layout):
            layout_map_notes[want_layout] = layout_name
        layout_target = "../slideLayouts/" + os.path.basename(layout_part)

        def ph_of(types, default_type, default_idx=None):
            for p in (linfo or {}).get("placeholders") or []:
                t = p.get("type") or "body"
                if t in types:
                    return t, p.get("idx")
            return default_type, default_idx

        t_ph_type, t_ph_idx = ph_of(("ctrTitle", "title"), "ctrTitle" if is_title else "title")
        rels = [f'<Relationship Id="rId1" Type="{REL_LAYOUT}" Target="{layout_target}"/>']
        shapes = []
        sid = 2
        slide_meta = {"slide": idx, "role": sl.get("role", ""), "layout": layout_name,
                      "title": title, "body_pt": None, "title_pt": None, "pictures": 0, "notes_chars": len(notes)}
        if is_title:
            tsz, tlines = fit_title(title, g_ctitle[2], g_ctitle[3], cands=(36, 34, 32, 30, 28, max(26, min_title)), min_pt=min_title)
            shapes.append(sp_xml(sid, "Title 1", t_ph_type, t_ph_idx, g_ctitle,
                                 [para_xml(title, tsz, True, title_color, latin, ea, align="ctr")], anchor="ctr"))
            sid += 1
            slide_meta["title_pt"] = tsz
            if subtitle:
                ssz = 18
                for cand in (20, 19, 18, 17, 16):
                    ln = est_lines(subtitle, cand, g_csub[2], pad_in=0.3)
                    if ln <= 2 and ln * cand * 1.3 <= (g_csub[3] - 0.05) * 72:
                        ssz = cand
                        break
                s_ph_type, s_ph_idx = ph_of(("subTitle", "body", "obj"), "subTitle", "1")
                shapes.append(sp_xml(sid, "Subtitle 2", s_ph_type, s_ph_idx, g_csub,
                                     [para_xml(subtitle, ssz, False, sub_color, latin, ea, align="ctr")], anchor="ctr"))
                sid += 1
                slide_meta["body_pt"] = ssz
        else:
            tsz, tlines = fit_title(title, g_title[2], g_title[3], cands=(30, 28, 26), min_pt=min_title)
            shapes.append(sp_xml(sid, "Title 1", t_ph_type, t_ph_idx, g_title,
                                 [para_xml(title, tsz, True, title_color, latin, ea)]))
            sid += 1
            slide_meta["title_pt"] = tsz
            tbl = sl.get("table") or {}
            has_tbl = bool(tbl.get("columns") and tbl.get("rows"))
            valid_figs = [f for f in figs if os.path.isfile(str(f.get("path", "")))]
            if len(valid_figs) > 2:
                warnings.append(f"slide {idx}: 仅排入前 2 张图，其余 {len(valid_figs) - 2} 张未排入")
                valid_figs = valid_figs[:2]
            if has_tbl:
                box = g_body
                tbox = list(box)
                if bullets:
                    lead_h = min(1.25, 0.34 * len(bullets) + 0.32)
                    lead_box = [box[0], box[1], box[2], lead_h]
                    bsz = fit_body(bullets, lead_box[2], lead_box[3], cands, min_pt=min_body)
                    paras = [para_xml(b, bsz, False, body_color, latin, ea, bullet=True, space_after=2) for b in bullets]
                    b_ph_type, b_ph_idx = ph_of(("body", "obj", "tx"), "body", "1")
                    shapes.append(sp_xml(sid, "Content Placeholder 2", b_ph_type, b_ph_idx, lead_box, paras))
                    sid += 1
                    slide_meta["body_pt"] = bsz
                    tbox = [box[0], box[1] + lead_h + 0.08, box[2], max(1.0, box[3] - lead_h - 0.08)]
                tfont, row_hs, used_rows, col_ws = _fit_table(
                    tbl.get("columns") or [], tbl.get("rows") or [], tbox[2], tbox[3], max_pt=14, min_pt=9)
                n_all = len(tbl.get("rows") or [])
                if len(used_rows) < n_all:
                    warnings.append(f"slide {idx}: 表格 {n_all} 行超出可读高度，截断到 {len(used_rows)} 行（完整数据见论文表格）")
                if used_rows:
                    shapes.append(table_xml(sid, f"Table {sid}", tbox, tbl.get("columns") or [], used_rows,
                                            tfont, row_hs, col_ws,
                                            title_color, body_color, latin, ea, "BFC9D4"))
                    sid += 1
                    slide_meta["table"] = {"rows": len(used_rows), "cols": len(tbl.get("columns") or []),
                                           "font_pt": tfont, "source": tbl.get("ref", "")}
            if bullets and not has_tbl:
                box = g_body_pic if valid_figs else g_body
                bsz = fit_body(bullets, box[2], box[3], cands, min_pt=min_body)
                paras = [para_xml(b, bsz, False, body_color, latin, ea, bullet=True, space_after=4) for b in bullets]
                b_ph_type, b_ph_idx = ph_of(("body", "obj", "tx"), "body", "1")
                shapes.append(sp_xml(sid, "Content Placeholder 2", b_ph_type, b_ph_idx, box, paras))
                sid += 1
                slide_meta["body_pt"] = bsz
                total_lines = sum(est_lines(b, bsz, box[2], pad_in=0.32) for b in bullets)
                if total_lines * bsz * 1.22 + len(bullets) * 5 > (box[3] - 0.06) * 72:
                    warnings.append(f"slide {idx}: 正文可能溢出（估算 {total_lines} 行 @ {bsz}pt）")
            if valid_figs:
                if len(valid_figs) == 1:
                    regions = [list(g_pic)]
                elif bullets and not has_tbl:
                    gap = 0.12
                    hh = (g_pic[3] - gap) / 2.0
                    regions = [[g_pic[0], g_pic[1], g_pic[2], hh],
                               [g_pic[0], g_pic[1] + hh + gap, g_pic[2], hh]]
                else:
                    gap = 0.16
                    ww = (g_body[2] - gap) / 2.0
                    regions = [[g_body[0], g_body[1], ww, g_body[3]],
                               [g_body[0] + ww + gap, g_body[1], ww, g_body[3]]]
                for k, fg in enumerate(valid_figs):
                    img_counter += 1
                    raw = open(fg["path"], "rb").read()
                    ext = os.path.splitext(fg["path"])[1].lower().lstrip(".")
                    ext = "jpeg" if ext in ("jpg", "jpeg") else ext
                    mname = f"ppt/media/q8image{img_counter}.{ext}"
                    parts[mname] = raw
                    all_media_parts.add(mname)
                    rid_img = f"rId{2 + len([r for r in rels if '/image' in r])}"
                    rels.append(f'<Relationship Id="{rid_img}" Type="{REL_IMAGE}" Target="../media/{os.path.basename(mname)}"/>')
                    dims = pptx_lite.image_dims(raw) or (1600, 900)
                    reg = regions[k] if k < len(regions) else regions[0]
                    aw = dims[0] / max(1, dims[1])
                    if aw >= reg[2] / reg[3]:
                        pw, ph = reg[2], reg[2] / aw
                    else:
                        ph, pw = reg[3], reg[3] * aw
                    px = reg[0] + (reg[2] - pw) / 2
                    py = reg[1] + (reg[3] - ph) / 2
                    descr = str(fg.get("caption") or fg.get("ref") or "")[:180]
                    shapes.append(pic_xml(sid, rid_img, f"Picture {sid}", [px, py, pw, ph], descr))
                    sid += 1
                slide_meta["pictures"] = len(valid_figs)
            if not bullets and not has_tbl and not valid_figs:
                warnings.append(f"slide {idx}: 无正文且无图片")

# 备注页
        notes_part = ""
        if notes and notes_master_part:
            notes_part = f"ppt/notesSlides/notesSlide{idx}.xml"
            parts[notes_part] = notes_slide_xml(notes).encode("utf-8")
            parts[f"ppt/notesSlides/_rels/notesSlide{idx}.xml.rels"] = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                f'<Relationship Id="rId1" Type="{REL_NOTES_MASTER}" Target="../notesMasters/{os.path.basename(notes_master_part)}"/>'
                f'<Relationship Id="rId2" Type="{REL_SLIDE}" Target="../slides/slide{idx}.xml"/>'
                "</Relationships>").encode("utf-8")
            rels.append(f'<Relationship Id="rId{100 + idx}" Type="{REL_NOTES}" Target="../notesSlides/notesSlide{idx}.xml"/>')

        sld_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<p:sld xmlns:a="{NS_A}" xmlns:r="{NS_R}" xmlns:p="{NS_P}">'
            '<p:cSld><p:spTree>'
            '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
            '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
            + "".join(shapes) +
            '</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sld>')
        # XML 合法性自检
        import xml.etree.ElementTree as ET
        ET.fromstring(sld_xml.encode("utf-8"))
        parts[f"ppt/slides/slide{idx}.xml"] = sld_xml.encode("utf-8")
        parts[f"ppt/slides/_rels/slide{idx}.xml.rels"] = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            + "".join(rels) + "</Relationships>").encode("utf-8")
        slides_xml_entries.append((idx, new_rid()))
        report_slides.append(slide_meta)

    # ---- presentation.xml ----
    ids = "".join(f'<p:sldId id="{256 + i}" r:id="{rid}"/>' for i, rid in slides_xml_entries)
    if re.search(r"<p:sldIdLst\s*/>", pres):
        pres = re.sub(r"<p:sldIdLst\s*/>", f"<p:sldIdLst>{ids}</p:sldIdLst>", pres, count=1)
    elif "<p:sldIdLst>" in pres:
        pres = re.sub(r"<p:sldIdLst>.*?</p:sldIdLst>", f"<p:sldIdLst>{ids}</p:sldIdLst>", pres, flags=re.S)
    else:
        pres = pres.replace("<p:sldSz", f"<p:sldIdLst>{ids}</p:sldIdLst><p:sldSz", 1)
    parts[pres_name] = pres.encode("utf-8")

    add_rels = "".join(
        f'<Relationship Id="{rid}" Type="{REL_SLIDE}" Target="slides/slide{i}.xml"/>'
        for i, rid in slides_xml_entries)
    prels = prels.replace("</Relationships>", add_rels + "</Relationships>")
    parts[prels_name] = prels.encode("utf-8")

    # ---- [Content_Types].xml ----
    ct_name = "[Content_Types].xml"
    ct = parts[ct_name].decode("utf-8")
    ct = re.sub(r'<Override PartName="/ppt/slides/slide\d+\.xml"[^>]*/>', "", ct)
    ct = re.sub(r'<Override PartName="/ppt/notesSlides/notesSlide\d+\.xml"[^>]*/>', "", ct)
    add_ct = []
    for i, _ in slides_xml_entries:
        add_ct.append(f'<Override PartName="/ppt/slides/slide{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>')
        if f"ppt/notesSlides/notesSlide{i}.xml" in parts:
            add_ct.append(f'<Override PartName="/ppt/notesSlides/notesSlide{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.notesSlide+xml"/>')
    if notes_master_part and "/ppt/notesMasters/notesMaster1.xml" not in ct:
        add_ct.append('<Override PartName="/ppt/notesMasters/notesMaster1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.notesMaster+xml"/>')
    if "ppt/theme/theme2.xml" in parts and "/ppt/theme/theme2.xml" not in ct:
        add_ct.append('<Override PartName="/ppt/theme/theme2.xml" ContentType="application/vnd.openxmlformats-officedocument.theme+xml"/>')
    if 'Extension="png"' not in ct:
        add_ct.append('<Default Extension="png" ContentType="image/png"/>')
    if 'Extension="jpeg"' not in ct:
        add_ct.append('<Default Extension="jpeg" ContentType="image/jpeg"/>')
    if 'Extension="jpg"' not in ct:
        add_ct.append('<Default Extension="jpg" ContentType="image/jpeg"/>')
    ct = ct.replace("</Types>", "".join(add_ct) + "</Types>")
    parts[ct_name] = ct.encode("utf-8")

    # ---- 写出 ----
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        for n, data in parts.items():
            zout.writestr(n, data)

    # ---- 立即自解析校验 ----
    import pptx_lite as _pl
    doc = _pl.parse_pptx(out)
    ok = bool(doc.get("valid")) and doc.get("slide_count") == len(slides) and doc.get("notes_count") == sum(1 for s in slides if str(s.get("notes") or "").strip())
    rep = {
        "deck": out.replace("\\", "/"),
        "sha256": hashlib.sha256(open(out, "rb").read()).hexdigest(),
        "bytes": os.path.getsize(out),
        "slide_count": doc.get("slide_count", 0),
        "notes_count": doc.get("notes_count", 0),
        "parse_valid": bool(doc.get("valid")),
        "parse_error": doc.get("error"),
        "template": template.replace("\\", "/"),
        "inherits": {"theme_fonts": [latin, ea], "slide_size": [slide_w_in, slide_h_in]},
        "slides": report_slides,
        "layout_mapping": [f"{k}→{v}" for k, v in layout_map_notes.items()],
        "font_fallback": font_fallback,
        "warnings": warnings + ([font_fallback] if font_fallback else []),
        "generated_at": datetime.now().astimezone().replace(microsecond=0).isoformat(),
        "status": "success" if ok and not doc.get("error") else "partial",
    }
    rp = a.report or os.path.join(os.path.dirname(out), "build_report.json")
    json.dump(rep, open(rp, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"[build_deck] {out}: slides={doc.get('slide_count')} notes={doc.get('notes_count')} "
          f"valid={doc.get('valid')} sha256={rep['sha256'][:12]} status={rep['status']}")
    for w in warnings:
        print("   warning:", w)
    if not ok:
        print("   parse_error:", doc.get("error"))
        sys.exit(1)


if __name__ == "__main__":
    main()
