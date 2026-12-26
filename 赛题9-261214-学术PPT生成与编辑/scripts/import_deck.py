# -*- coding: utf-8 -*-
"""Step 4b 既有 deck 导入（就地编辑模式）：把 input.starting_deck 解析为 deck_spec.json。

当案例提供 starting_deck（要求改既有演示稿而非从零生成）时使用：
  · 保留原 deck 的母版/版式/主题继承（build_deck.py 以 starting_deck 作为模板基底重建，
    只替换/改写页面内容，不覆盖 master/theme/layout）；
  · 逐页保留标题、要点、讲稿备注、版式名与图片（媒体复制到 work/starting_media/ 再重新绑定）；
  · 依据标题关键词推断叙事角色，依据页面文字中的 Fig./Table/Section 引用抽取证据定位；
  · 原 deck 的逐页结构写入 work/import_report.json，供编辑与自检对照。

用法：python import_deck.py --work work [--deck input/starting_deck.pptx] [--force]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import pptx_lite as pl  # noqa: E402


def load_json(p, default=None):
    try:
        return json.load(open(p, encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def role_from_text(title, idx):
    t = (title or "").lower()
    if idx == 1:
        return "title"
    if any(k in t for k in ("局限", "limitation", "不足", "不确定")):
        return "limitations"
    if any(k in t for k in ("结论", "总结", "conclusion", "summary", "展望")):
        return "conclusion"
    if any(k in t for k in ("背景", "问题", "引言", "background", "introduction", "question")):
        return "background"
    if any(k in t for k in ("方法", "材料", "实验", "method", "experimental", "materials")):
        return "methods"
    if any(k in t for k in ("机理", "机制", "mechanism", "dft", "drifts", "pathway")):
        return "results_mechanism"
    if any(k in t for k in ("性能", "产率", "选择", "performance", "yield", "selectivity")):
        return "results_performance"
    if any(k in t for k in ("稳定", "循环", "同位素", "stability", "cycle", "isotope")):
        return "results_stability"
    if any(k in t for k in ("光学", "吸收", "载流子", "optical", "absorption", "carrier")):
        return "results_optical"
    if any(k in t for k in ("结构", "配位", "exafs", "xps", "structure", "coordination")):
        return "results_structure"
    if any(k in t for k in ("示意", "schematic", "思路", "设计")):
        return "schematic"
    return "results_other"


def main():
    ap = argparse.ArgumentParser(description="Q9 Step4b：把既有 starting_deck 导入为 deck_spec.json")
    ap.add_argument("--work", default="work")
    ap.add_argument("--deck", default=None)
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    work = os.path.abspath(a.work)
    os.makedirs(work, exist_ok=True)
    inp = load_json(os.path.join(work, "01_inputs.json"), {}) or {}
    ana = load_json(os.path.join(work, "paper_analysis.json"), {}) or {}
    deck_path = os.path.abspath(a.deck or inp.get("starting_deck") or "")
    if not deck_path or not os.path.isfile(deck_path):
        print("[import_deck] 无 starting_deck，跳过（生成模式）")
        return
    spec_path = os.path.join(work, "deck_spec.json")
    if os.path.isfile(spec_path) and not a.force:
        print(f"[import_deck] 已存在 {spec_path}，保留（--force 覆盖）")
        return
    doc = pl.parse_pptx(deck_path)
    if not doc.get("valid"):
        print(f"[import_deck] starting_deck 无法解析: {doc.get('error')}，跳过并回退生成模式")
        return
    media_dir = os.path.join(work, "starting_media")
    os.makedirs(media_dir, exist_ok=True)
    # 把原 deck 媒体抽出来，供 build_deck 重新嵌入
    with zipfile.ZipFile(deck_path) as z:
        for n in z.namelist():
            if n.startswith("ppt/media/"):
                out = os.path.join(media_dir, os.path.basename(n))
                with open(out, "wb") as f:
                    f.write(z.read(n))
    figs = {f.get("ref"): f for f in (ana.get("figures") or [])}
    slides = []
    for s in doc["slides"]:
        texts = [t.strip() for t in s.get("texts", []) if t and t.strip()]
        title = (s.get("title") or "").strip()
        bullets = []
        for t in texts:
            if t.strip() == title:
                continue
            for ln in t.splitlines():
                ln = ln.strip("•-– ").strip()
                if ln:
                    bullets.append(ln)
        role = role_from_text(title, s["index"])
        refs = sorted(pl.refs_in(" ".join(texts)))
        evidence = (", ".join(refs) + f", p.{min(s['index'], 6)}") if refs else f"p.{min(s['index'], 6)}"
        pics = []
        slide_refs = pl.refs_in(" ".join(texts))
        fig_refs_on_page = [r for r in refs if r.startswith("Fig")]
        unmatched = []
        for pic in s.get("pictures", []):
            m = pic.get("media")
            if not m:
                continue
            local = os.path.join(media_dir, os.path.basename(m))
            if not os.path.isfile(local):
                continue
            # 与论文题注主题做弱匹配，命中则绑定 ref
            ref = ""
            low = os.path.basename(m).lower()
            for r, f in figs.items():
                kws = [k.lower() for k in (f.get("keywords") or [])]
                if any(k and k in low for k in kws):
                    ref = r
                    break
            if not ref:
                unmatched.append((pic, local))
                continue
            pics.append({"ref": ref, "path": local.replace("\\", "/"),
                         "caption": (figs.get(ref) or {}).get("caption", "") if ref else "",
                         "type": (figs.get(ref) or {}).get("type", "data") if ref else "data"})
        # 文件名无法判断题号时：按本页文字里的 Fig. N 引用顺序绑定（一页一图最可靠；多图按出现顺序）
        avail = [r for r in fig_refs_on_page if r not in [p["ref"] for p in pics]]
        for pic, local in unmatched:
            ref = avail.pop(0) if avail else ""
            if not ref:
                ref = os.path.basename(local)
            pics.append({"ref": ref, "path": local.replace("\\", "/"),
                         "caption": (figs.get(ref) or {}).get("caption", ""),
                         "type": (figs.get(ref) or {}).get("type", "data")})
            if ref.startswith("Fig") and ref not in slide_refs:
                slide_refs.append(ref)
        if slide_refs:
            evidence = ", ".join(sorted(set(slide_refs))) + f", p.{min(s['index'], 6)}"
        slides.append({"slide": s["index"], "role": role, "title": title or f"Slide {s['index']}",
                       "claim": (bullets[0] if bullets else title)[:70],
                       "bullets": bullets[:6], "notes": (s.get("notes") or "").strip() or
                       "对照上一页与下一页说明本页作用；不逐字念页面文字。",
                       "evidence": evidence, "layout": s.get("layout") or "",
                       "figures": pics})
    meta = load_json(spec_path, {}).get("meta") if os.path.isfile(spec_path) else {}
    meta = dict(meta or {})
    meta.update({"case_id": inp.get("case_id", ""), "version": "v1",
                 "source": "starting_deck_import", "starting_deck": deck_path.replace("\\", "/"),
                 "template": inp.get("template") or deck_path.replace("\\", "/"),
                 "paper": inp.get("paper", ""), "slides_before_edit": len(slides)})
    json.dump({"meta": meta, "slides": slides}, open(spec_path, "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    json.dump({"starting_deck": deck_path.replace("\\", "/"), "slide_count": len(slides),
               "layouts": sorted({s["layout"] for s in slides if s.get("layout")}),
               "pictures": sum(len(s["figures"]) for s in slides),
               "roles": [s["role"] for s in slides]},
              open(os.path.join(work, "import_report.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    print(f"[import_deck] imported {len(slides)} slides from {os.path.basename(deck_path)}; "
          f"pictures={sum(len(s['figures']) for s in slides)}")


if __name__ == "__main__":
    main()
