# -*- coding: utf-8 -*-
"""Q9 v5 模板保真审计（只读）。

比较输入模板与成品 deck 中原始的主题、母版、版式及其 .rels 部件：
  · byte_identical：原始 XML 在输出包中逐字节未变；
  · canonical_equal：按 XML C14N 规范化后相等（仅序列化差异，无语义改写）；
  · rewritten：原始部件缺失/改动，或新增了母版/版式（自创模板结构）；
  · 新增的 notesMaster 主题等额外 theme 单独列出，不误报为覆盖原主题。

本脚本只读取两个 .pptx 并写审计 JSON，不修改任何 pptx，也不阻断生成。
即使发现 rewritten 也返回 0：它报告事实，真实交付状态仍由 v5 主流程的渲染/自检决定。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import zipfile
from datetime import datetime

SCHEMA = "q9-template-fidelity/v1"

PATTERNS = (
    ("theme", "xml", re.compile(r"^ppt/theme/theme\d+\.xml$")),
    ("theme", "rels", re.compile(r"^ppt/theme/_rels/theme\d+\.xml\.rels$")),
    ("slide_master", "xml", re.compile(r"^ppt/slideMasters/slideMaster\d+\.xml$")),
    ("slide_master", "rels", re.compile(r"^ppt/slideMasters/_rels/slideMaster\d+\.xml\.rels$")),
    ("slide_layout", "xml", re.compile(r"^ppt/slideLayouts/slideLayout\d+\.xml$")),
    ("slide_layout", "rels", re.compile(r"^ppt/slideLayouts/_rels/slideLayout\d+\.xml\.rels$")),
)


def _classify(name):
    for category, kind, rx in PATTERNS:
        if rx.match(name):
            return category, kind
    return None, None


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _canonical(data):
    """Return canonical XML bytes, or None if not well-formed XML."""
    try:
        from lxml import etree  # python-pptx 的依赖之一
        return etree.tostring(etree.fromstring(data), method="c14n", exclusive=False)
    except Exception:  # lxml 不可用或 XML 无法解析
        try:
            from xml.etree import ElementTree as ET
            return ET.canonicalize(data.decode("utf-8")).encode("utf-8")
        except Exception:
            return None


def _canonical_sha(data):
    canonical = _canonical(data)
    return _sha(canonical) if canonical is not None else None


def _read_package(path):
    """仅把受保护的 OOXML 部件读入内存；不依赖 python-pptx。"""
    with zipfile.ZipFile(path, "r") as z:
        bad = z.testzip()
        if bad:
            raise zipfile.BadZipFile("CRC mismatch: %s" % bad)
        parts = {}
        for name in z.namelist():
            if _classify(name)[0]:
                parts[name] = z.read(name)
        return parts


def _item(name, src, dst):
    category, kind = _classify(name)
    sin, sout = _sha(src), _sha(dst) if dst is not None else None
    canonical_in = _canonical_sha(src) if kind == "xml" else None
    canonical_out = _canonical_sha(dst) if kind == "xml" and dst is not None else None
    if dst is None:
        status = "missing"
    elif src == dst:
        status = "byte_identical"
    elif canonical_in is not None and canonical_in == canonical_out:
        status = "canonical_equal"
    else:
        status = "modified"
    return {
        "part": name,
        "category": category,
        "kind": kind,
        "input_bytes": len(src),
        "output_bytes": len(dst) if dst is not None else None,
        "input_sha256": sin,
        "output_sha256": sout,
        "canonical_input_sha256": canonical_in,
        "canonical_output_sha256": canonical_out,
        "byte_identical": status == "byte_identical",
        "canonical_equal": status in ("byte_identical", "canonical_equal"),
        "status": status,
    }


def audit(template_path, deck_path):
    report = {
        "schema": SCHEMA,
        "generated_at": datetime.now().astimezone().replace(microsecond=0).isoformat(),
        "method": "只读比较模板与成品的原始主题/母版/版式及 .rels：SHA-256 逐字节 + XML C14N 规范化后备；不修改 pptx。",
        "source": {"template": os.path.basename(str(template_path or "")), "deck": os.path.basename(str(deck_path or ""))},
    }
    if not template_path or not os.path.isfile(template_path):
        report.update({"status": "not_applicable", "reason": "未提供可读取的模板文件，跳过比较；这不表示保真通过。"})
        return report
    if not deck_path or not os.path.isfile(deck_path):
        report.update({"status": "unverifiable", "reason": "成品 deck 不存在，无法比较。"})
        return report
    try:
        src_parts = _read_package(template_path)
        out_parts = _read_package(deck_path)
    except Exception as e:  # 不因审计崩溃主流程
        report.update({"status": "unverifiable", "reason": "无法读取 pptx 包：%s: %s" % (type(e).__name__, e)})
        return report

    xml_categories = ("theme", "slide_master", "slide_layout")
    original_names = sorted(src_parts, key=lambda n: (_classify(n)[0], n))
    items = [_item(name, src_parts[name], out_parts.get(name)) for name in original_names]
    # 原始母版/版式是模板结构；成品新增它们意味着绕过模板重建。新增 theme 多为 notesMaster 配套，只列出、不自动判坏。
    extras = [n for n in sorted(out_parts) if n not in src_parts]
    extra_structural = [n for n in extras if _classify(n)[0] in ("slide_master", "slide_layout")]
    changed = [x for x in items if x["status"] in ("modified", "missing")]
    serialization_only = [x for x in items if x["status"] == "canonical_equal"]
    original_xml = [x for x in items if x["kind"] == "xml"]

    if not original_xml:
        status = "unverifiable"
        reason = "输入模板包没有可识别的 theme/slideMaster/slideLayout XML。"
    elif changed or extra_structural:
        status = "rewritten"
        reason = "原始主题/母版/版式有缺失、改动，或成品新增了母版/版式。"
    elif serialization_only:
        status = "preserved_with_serialization_only_changes"
        reason = "原始部件均存在且 XML 规范化后相等；仅部分 XML 序列化字节不同，无语义改写。"
    else:
        status = "preserved"
        reason = "原始主题、母版、版式及关系部件逐字节保留。"

    by_category = {}
    # 每个类别给出独立计数，便于人读；rels 计入相关类别的 observations，但不能掩盖 XML 改写。
    for category in ("theme", "slide_master", "slide_layout"):
        xs = [x for x in items if x["category"] == category and x["kind"] == "xml"]
        rs = [x for x in items if x["category"] == category and x["kind"] == "rels"]
        by_category[category] = {
            "xml_parts": len(xs),
            "byte_identical": sum(1 for x in xs if x["byte_identical"]),
            "canonical_equal": sum(1 for x in xs if x["canonical_equal"]),
            "modified_or_missing": sum(1 for x in xs if x["status"] in ("modified", "missing")),
            "relationship_parts": len(rs),
            "relationship_parts_identical": sum(1 for x in rs if x["byte_identical"]),
        }

    report.update({
        "status": status,
        "reason": reason,
        "summary": {
            "original_parts_compared": len(items),
            "original_xml_parts": len(original_xml),
            "byte_identical_parts": sum(1 for x in items if x["byte_identical"]),
            "canonical_equal_parts": sum(1 for x in items if x["canonical_equal"]),
            "modified_or_missing_original_parts": len(changed),
            # 向后兼容的简写：仅 XML 部件，不含 .rels。
            "original_xml_parts_byte_identical": sum(1 for x in original_xml if x["byte_identical"]),
            "original_xml_parts_canonical_equal": sum(1 for x in original_xml if x["canonical_equal"]),
            "original_xml_parts_modified_or_missing": sum(1 for x in original_xml if x["status"] in ("modified", "missing")),
        },
        "by_category": by_category,
        "items": items,
        "output_extras": extras,
        "extra_structural_parts": extra_structural,
        "note": "extra_themes 通常是新增备注页所需的 notesMaster 配套主题；不改变原始主题继承。原始结构任一改写则 status=rewritten。",
    })
    return report


def main():
    ap = argparse.ArgumentParser(description="Q9 v5 只读模板保真审计：主题/母版/版式结构哈希比较")
    ap.add_argument("--template", required=True, help="输入模板（或 starting_deck）pptx")
    ap.add_argument("--deck", required=True, help="构建后的成品 deck.pptx")
    ap.add_argument("--out", required=True, help="输出的 template_fidelity.json")
    args = ap.parse_args()
    report = audit(args.template, args.deck)
    try:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
    except OSError as e:
        print("[template_fidelity] 无法写入报告: %s" % e, file=sys.stderr)
        return 2
    s = report.get("summary") or {}
    print("[template_fidelity] status=%s original_xml=%s byte_identical=%s canonical_equal=%s rewritten=%s" % (
        report.get("status"), s.get("original_xml_parts"), s.get("original_xml_parts_byte_identical"),
        s.get("original_xml_parts_canonical_equal"), s.get("original_xml_parts_modified_or_missing")))
    print("[template_fidelity] report=%s" % args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
