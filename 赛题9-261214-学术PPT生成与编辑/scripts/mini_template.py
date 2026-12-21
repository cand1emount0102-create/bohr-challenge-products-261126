# -*- coding: utf-8 -*-
"""内置默认模板合成器：输入没有 template.pptx 时，生成一个最小可用的 16:9 模板包。

仅含两个版式：`Title Slide`（ctrTitle + subTitle）与 `Title and Content`（title + body），
主题字体/配色/页面尺寸为通用默认值；纯标准库 zipfile 生成，供 build_deck / inspect_inputs 兜底使用。
"""
from __future__ import annotations

import os
import zipfile

NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS_P = "http://schemas.openxmlformats.org/presentationml/2006/main"
NS_PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
REL_OFFICE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument"
REL_MASTER = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster"
REL_LAYOUT = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout"
REL_SLIDE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide"
REL_THEME = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme"

XML_HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'


def _rels(items):
    body = "".join(f'<Relationship Id="{i}" Type="{t}" Target="{tg}"/>' for i, t, tg in items)
    return f'{XML_HEAD}<Relationships xmlns="{NS_PKG_REL}">{body}</Relationships>'


def _content_types():
    return (
        f'{XML_HEAD}<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Default Extension="png" ContentType="image/png"/>'
        '<Default Extension="jpeg" ContentType="image/jpeg"/>'
        '<Default Extension="jpg" ContentType="image/jpeg"/>'
        '<Override PartName="/ppt/presentation.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>'
        '<Override PartName="/ppt/slideMasters/slideMaster1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml"/>'
        '<Override PartName="/ppt/slideLayouts/slideLayout1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"/>'
        '<Override PartName="/ppt/slideLayouts/slideLayout2.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"/>'
        '<Override PartName="/ppt/theme/theme1.xml" ContentType="application/vnd.openxmlformats-officedocument.theme+xml"/>'
        '<Override PartName="/ppt/slides/slide1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>'
        "</Types>"
    )


def _presentation_xml():
    return (
        f'{XML_HEAD}<p:presentation xmlns:a="{NS_A}" xmlns:r="{NS_R}" xmlns:p="{NS_P}" saveSubsetFonts="1">'
        '<p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst>'
        '<p:sldIdLst><p:sldId id="256" r:id="rId3"/></p:sldIdLst>'
        '<p:sldSz cx="12192000" cy="6858000"/>'
        '<p:notesSz cx="6858000" cy="9144000"/>'
        "</p:presentation>"
    )


def _theme_xml():
    solid = '<a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
    ln = ('<a:ln w="6350" cap="flat" cmpd="sng" algn="ctr">' + solid +
          '<a:prstDash val="solid"/></a:ln>')
    return (
        f'{XML_HEAD}<a:theme xmlns:a="{NS_A}" name="Office Theme">'
        "<a:themeElements>"
        '<a:clrScheme name="Office">'
        '<a:dk1><a:sysClr val="windowText" lastClr="000000"/></a:dk1>'
        '<a:lt1><a:sysClr val="window" lastClr="FFFFFF"/></a:lt1>'
        '<a:dk2><a:srgbClr val="1F3864"/></a:dk2>'
        '<a:lt2><a:srgbClr val="E7E6E6"/></a:lt2>'
        '<a:accent1><a:srgbClr val="2E75B6"/></a:accent1>'
        '<a:accent2><a:srgbClr val="C0504D"/></a:accent2>'
        '<a:accent3><a:srgbClr val="9BBB59"/></a:accent3>'
        '<a:accent4><a:srgbClr val="8064A2"/></a:accent4>'
        '<a:accent5><a:srgbClr val="4BACC6"/></a:accent5>'
        '<a:accent6><a:srgbClr val="F79646"/></a:accent6>'
        '<a:hlink><a:srgbClr val="0563C1"/></a:hlink>'
        '<a:folHlink><a:srgbClr val="954F72"/></a:folHlink>'
        "</a:clrScheme>"
        '<a:fontScheme name="Office">'
        '<a:majorFont><a:latin typeface="Calibri Light"/><a:ea typeface=""/><a:cs typeface=""/></a:majorFont>'
        '<a:minorFont><a:latin typeface="Calibri"/><a:ea typeface=""/><a:cs typeface=""/></a:minorFont>'
        "</a:fontScheme>"
        '<a:fmtScheme name="Office">'
        f"<a:fillStyleLst>{solid}{solid}{solid}</a:fillStyleLst>"
        f"<a:lnStyleLst>{ln}{ln}{ln}</a:lnStyleLst>"
        "<a:effectStyleLst><a:effectStyle><a:effectLst/></a:effectStyle>"
        "<a:effectStyle><a:effectLst/></a:effectStyle><a:effectStyle><a:effectLst/></a:effectStyle></a:effectStyleLst>"
        f"<a:bgFillStyleLst>{solid}{solid}{solid}</a:bgFillStyleLst>"
        "</a:fmtScheme>"
        "</a:themeElements>"
        "<a:objectDefaults/><a:extraClrSchemeLst/>"
        "</a:theme>"
    )


def _clr_map():
    return ('<p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" '
            'accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" '
            'hlink="hlink" folHlink="folHlink"/>')


def _sp_tree_open():
    return ('<p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
            '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/>'
            '<a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>')


def _ph_sp(sid, name, ph, x, y, cx, cy, prompt="", body_attrs='<a:bodyPr/>', in_master=False):
    """写一个占位符形状（母版/版式/幻灯片共用）。ph 为 <p:ph .../> 字符串。"""
    nv = (f'<p:nvSpPr><p:cNvPr id="{sid}" name="{name}"/><p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr>'
          f"<p:nvPr>{ph}</p:nvPr></p:nvSpPr>")
    if in_master:
        nv = (f'<p:nvSpPr><p:cNvPr id="{sid}" name="{name}"/><p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr>'
              f"<p:nvPr>{ph}</p:nvPr></p:nvSpPr>")
    run = (f'<a:p><a:r><a:rPr lang="en-US" altLang="zh-CN"/><a:t>{prompt}</a:t></a:r></a:p>' if prompt
           else "<a:p><a:endParaRPr lang=\"en-US\"/></a:p>")
    return (f"<p:sp>{nv}"
            f'<p:spPr><a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm></p:spPr>'
            f"<p:txBody>{body_attrs}<a:lstStyle/>{run}</p:txBody></p:sp>")


def _master_xml():
    shapes = (
        _ph_sp(2, "Title Placeholder 1", '<p:ph type="title"/>', 838200, 365125, 10515600, 1325563,
               body_attrs='<a:bodyPr anchor="ctr"/>')
        + _ph_sp(3, "Text Placeholder 2", '<p:ph type="body" idx="1"/>', 838200, 1825625, 10515600, 4351338,
                 body_attrs='<a:bodyPr anchor="t"/>')
    )
    tx = ("<p:titleStyle><a:lvl1pPr algn=\"l\"><a:defRPr sz=\"4400\"><a:latin typeface=\"+mj-lt\"/>"
          "<a:ea typeface=\"+mj-ea\"/></a:defRPr></a:lvl1pPr></p:titleStyle>"
          "<p:bodyStyle><a:lvl1pPr><a:defRPr sz=\"2400\"><a:latin typeface=\"+mn-lt\"/>"
          "<a:ea typeface=\"+mn-ea\"/></a:defRPr></a:lvl1pPr></p:bodyStyle>"
          "<p:otherStyle><a:lvl1pPr><a:defRPr sz=\"1800\"><a:latin typeface=\"+mn-lt\"/>"
          "<a:ea typeface=\"+mn-ea\"/></a:defRPr></a:lvl1pPr></p:otherStyle>")
    return (
        f'{XML_HEAD}<p:sldMaster xmlns:a="{NS_A}" xmlns:r="{NS_R}" xmlns:p="{NS_P}">'
        f"<p:cSld><p:bg><p:bgRef idx=\"1001\"><a:schemeClr val=\"bg1\"/></p:bgRef></p:bg>{_sp_tree_open()}"
        f"{shapes}</p:spTree></p:cSld>"
        f"{_clr_map()}"
        '<p:sldLayoutIdLst><p:sldLayoutId id="2147483649" r:id="rId1"/>'
        '<p:sldLayoutId id="2147483650" r:id="rId2"/></p:sldLayoutIdLst>'
        f"<p:txStyles>{tx}</p:txStyles>"
        "</p:sldMaster>"
    )


def _layout_xml(name, ltype, shapes):
    return (
        f'{XML_HEAD}<p:sldLayout xmlns:a="{NS_A}" xmlns:r="{NS_R}" xmlns:p="{NS_P}" '
        f'type="{ltype}" preserve="1">'
        f'<p:cSld name="{name}">{_sp_tree_open()}{shapes}</p:spTree></p:cSld>'
        "<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr>"
        "</p:sldLayout>"
    )


def _layout1_xml():
    shapes = (
        _ph_sp(2, "Title 1", '<p:ph type="ctrTitle"/>', 838200, 1825625, 10515600, 1325563,
               prompt="Click to edit Master title style", body_attrs='<a:bodyPr anchor="ctr"/>')
        + _ph_sp(3, "Subtitle 2", '<p:ph type="subTitle" idx="1"/>', 838200, 3357350, 10515600, 1209675,
                 prompt="Click to edit Master subtitle style", body_attrs='<a:bodyPr anchor="ctr"/>')
    )
    return _layout_xml("Title Slide", "title", shapes)


def _layout2_xml():
    shapes = (
        _ph_sp(2, "Title 1", '<p:ph type="title"/>', 838200, 365125, 10515600, 1325563,
               prompt="Click to edit Master title style", body_attrs='<a:bodyPr anchor="ctr"/>')
        + _ph_sp(3, "Content Placeholder 2", '<p:ph type="body" idx="1"/>', 838200, 1825625, 10515600, 4351338,
                 prompt="Click to edit Master text styles", body_attrs='<a:bodyPr anchor="t"/>')
    )
    return _layout_xml("Title and Content", "obj", shapes)


def _slide1_xml():
    return (
        f'{XML_HEAD}<p:sld xmlns:a="{NS_A}" xmlns:r="{NS_R}" xmlns:p="{NS_P}">'
        f"<p:cSld>{_sp_tree_open()}</p:spTree></p:cSld>"
        "<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr>"
        "</p:sld>"
    )


def build_default_template(path):
    """写出最小默认模板 pptx（16:9，含 1 张空白样例页，供 build_deck 清除后重建）。"""
    path = os.path.abspath(path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    parts = {
        "[Content_Types].xml": _content_types(),
        "_rels/.rels": _rels([("rId1", REL_OFFICE, "ppt/presentation.xml")]),
        "ppt/presentation.xml": _presentation_xml(),
        "ppt/_rels/presentation.xml.rels": _rels([
            ("rId1", REL_MASTER, "slideMasters/slideMaster1.xml"),
            ("rId2", REL_THEME, "theme/theme1.xml"),
            ("rId3", REL_SLIDE, "slides/slide1.xml"),
        ]),
        "ppt/theme/theme1.xml": _theme_xml(),
        "ppt/slideMasters/slideMaster1.xml": _master_xml(),
        "ppt/slideMasters/_rels/slideMaster1.xml.rels": _rels([
            ("rId1", REL_LAYOUT, "../slideLayouts/slideLayout1.xml"),
            ("rId2", REL_LAYOUT, "../slideLayouts/slideLayout2.xml"),
            ("rId3", REL_THEME, "../theme/theme1.xml"),
        ]),
        "ppt/slideLayouts/slideLayout1.xml": _layout1_xml(),
        "ppt/slideLayouts/_rels/slideLayout1.xml.rels": _rels([
            ("rId1", REL_MASTER, "../slideMasters/slideMaster1.xml")]),
        "ppt/slideLayouts/slideLayout2.xml": _layout2_xml(),
        "ppt/slideLayouts/_rels/slideLayout2.xml.rels": _rels([
            ("rId1", REL_MASTER, "../slideMasters/slideMaster1.xml")]),
        "ppt/slides/slide1.xml": _slide1_xml(),
        "ppt/slides/_rels/slide1.xml.rels": _rels([
            ("rId1", REL_LAYOUT, "../slideLayouts/slideLayout2.xml")]),
    }
    import xml.etree.ElementTree as ET
    for n, data in parts.items():
        if n.endswith(".xml") or n.endswith(".rels"):
            ET.fromstring(data.encode("utf-8"))
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for n, data in parts.items():
            z.writestr(n, data.encode("utf-8"))
    return path


if __name__ == "__main__":
    import sys
    out = sys.argv[1] if len(sys.argv) > 1 else "default_template.pptx"
    print(build_default_template(out))
