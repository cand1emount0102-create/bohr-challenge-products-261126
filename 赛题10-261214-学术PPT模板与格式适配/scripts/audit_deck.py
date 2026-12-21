# -*- coding: utf-8 -*-
"""Step 5：独立实测产物 OOXML，输出 template_audit + verification（不用"自述"替代实测）。

检查项：
  · 模板五项继承：母版页脚 / 版式名 / 主题字体 / 主题色 / 页面尺寸
  · 占位符继承：每页标题是否走版式占位符、每页占位符形状数
  · 版式约束：正文字号 ≥ min_body_pt；字体属模板主题字体；无形状越出页面
  · 批量一致性：内容页标题纵坐标一致、正文净字号档 ≤2、页脚继承
  · 图表适配：图片真实嵌入（≥1KB）且框宽高比与真实像素宽高比偏差 ≤12%
  · 备注分离：备注字数与"备注 vs 页面文字"Jaccard 相似度

用法:
    python scripts/audit_deck.py --deck output/deck.pptx --template input/template.pptx \
        --out work/audit.json [--min-body 16] [--min-title 26] [--slide-limit 14]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import pptx_lib as pl  # noqa: E402


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "")).strip().lower()


def _jaccard(a: str, b: str) -> float:
    def toks(s):
        s = (s or "").lower()
        return set(re.findall(r"[\u4e00-\u9fff]", s)) | set(re.findall(r"[a-z0-9]+", s))
    A, B = toks(a), toks(b)
    return len(A & B) / len(A | B) if A and B else 0.0


def audit(deck_path: str, template_path: str, min_body: float = 16.0, min_title: float = 26.0,
          slide_limit: int = 14, notes_sim_limit: float = 0.62, expect_figures: bool = True) -> dict:
    deck = pl.parse_pptx(deck_path)
    tf = pl.inspect_template_file(template_path)
    defects, checks = [], []

    def add(item, required, measured, ok, note=""):
        checks.append({"item": item, "required": required, "measured": measured,
                       "pass": bool(ok), "note": note})
        if not ok:
            defects.append(f"{item}: required={required}, measured={measured}")

    if not deck.get("valid"):
        add("deck_openable", "valid pptx", deck.get("error") or "invalid", False)
        return _finish(deck, tf, checks, defects, {})

    # 1) 模板五项继承
    aspects = {}
    foot = _norm(tf.get("footer_text", ""))
    master_txt = _norm(" ".join(t for m in deck["masters"] for t in m.get("texts", [])))
    foot_ok = bool(foot) and (foot in master_txt or master_txt in foot or
                              len(set(foot.split()) & set(master_txt.split())) / max(1, len(set(foot.split()))) >= 0.8)
    aspects["master_footer"] = bool(foot_ok)
    add("master_footer", tf.get("footer_text", "")[:60], foot_ok, foot_ok)

    tlay = {l["name"] for l in tf.get("layouts", [])}
    used = {s["layout"] for s in deck["slides"] if s.get("layout")}
    lay_ok = bool(used) and len(used - tlay) == 0
    aspects["layouts"] = bool(lay_ok)
    add("layouts_inherited", f"subset of {len(tlay)} template layouts", sorted(used), lay_ok)

    tt, dt = tf.get("theme", {}), deck.get("theme", {})
    theme_ok = _norm(tt.get("major", "")) == _norm(dt.get("major", "")) and \
        _norm(tt.get("minor", "")) == _norm(dt.get("minor", ""))
    aspects["theme_fonts"] = bool(theme_ok)
    add("theme_fonts", f"{tt.get('major')}/{tt.get('minor')}",
        f"{dt.get('major')}/{dt.get('minor')}", theme_ok)

    keys = ("accent1", "accent2", "dk2")
    pairs = [(tt.get("colors", {}).get(k), dt.get("colors", {}).get(k)) for k in keys]
    pairs = [(a, b) for a, b in pairs if a]
    c_ok = bool(pairs) and sum(1 for a, b in pairs if _norm(a) == _norm(b)) / len(pairs) >= 0.66
    aspects["theme_colors"] = bool(c_ok)
    add("theme_colors", {k: tt.get("colors", {}).get(k) for k in keys},
        {k: dt.get("colors", {}).get(k) for k in keys}, c_ok)

    sz_ok = bool(tf.get("slide_width")) and \
        abs(deck["slide_width"] - tf["slide_width"]) <= 0.02 * tf["slide_width"] and \
        abs(deck["slide_height"] - tf["slide_height"]) <= 0.02 * tf["slide_height"]
    aspects["slide_size"] = bool(sz_ok)
    add("slide_size", [tf.get("slide_width"), tf.get("slide_height")],
        [deck.get("slide_width"), deck.get("slide_height")], sz_ok)

    n = deck["slide_count"]
    add("slide_count_in_limit", f"<= {slide_limit}", n, n <= slide_limit)

    # 2) 占位符与逐页记录
    per_slide = []
    title_tops = []
    body_all_sizes = []
    oob_total = 0
    for sl in deck["slides"]:
        sizes = sorted(set(sl["sizes"]))
        body_sizes = sorted(set(x for x in sl["sizes"] if x <= 26))
        body_all_sizes.extend(body_sizes)
        title_pos = None
        for sh in sl["shapes"]:
            if sh.get("ph_type") in pl.TITLE_PH and sh.get("pos"):
                title_pos = round(sh["pos"][1] / pl.EMU_IN, 2)
                break
        if not sl["placeholder_title"]:
            defects.append(f"slide {sl['index']} 标题未用占位符")
        if sl.get("out_of_bounds"):
            oob_total += len(sl["out_of_bounds"])
        if title_pos is not None and sl["index"] > 1:
            title_tops.append(title_pos)
        issue = "none"
        if not sl["placeholder_title"]:
            issue = "title_without_placeholder"
        elif sl.get("out_of_bounds"):
            issue = "out_of_bounds:" + ",".join(sl["out_of_bounds"][:2])
        elif body_sizes and min(body_sizes) < min_body - 0.5:
            issue = f"body_size_below_{min_body:g}"
        per_slide.append({
            "slide": sl["index"], "layout": sl.get("layout", ""),
            "placeholder_title": bool(sl["placeholder_title"]),
            "placeholder_shapes": sl["placeholder_shapes"],
            "title_top_in": title_pos, "body_sizes": body_sizes,
            "pictures": len(sl.get("pictures", [])),
            "notes_chars": len(sl.get("notes", "").strip()),
            "notes_jaccard_vs_page": round(_jaccard(" ".join(sl.get("texts", [])), sl.get("notes", "")), 3),
            "issue": issue,
        })

    ph_title = sum(1 for s in deck["slides"] if s["placeholder_title"])
    avg_ph = sum(s["placeholder_shapes"] for s in deck["slides"]) / max(1, n)
    add("placeholder_titles", f"{n}/{n}", f"{ph_title}/{n}", ph_title == n)
    add("placeholder_shapes_avg", ">= 1.5 / slide", round(avg_ph, 2), avg_ph >= 1.5)

    # 3) 字号 / 字体 / 越界
    all_body = [x for sl in deck["slides"] for x in sl["sizes"] if x <= 26]
    below = sorted(set(x for x in all_body if x < min_body - 0.5))
    add("min_body_pt", f">= {min_body:g}", min(all_body) if all_body else None,
        bool(all_body) and not below)
    titles = [max(sl["sizes"]) for sl in deck["slides"] if sl["sizes"]]
    add("min_title_pt", f">= {min_title:g}", min(titles) if titles else None,
        bool(titles) and min(titles) >= min_title - 0.5)
    allowed = {"calibri", "microsoft yahei", "等线", "宋体", "arial", "+mn-lt", "+mj-lt",
               str(tt.get("major", "")).lower(), str(tt.get("minor", "")).lower(), "microsoft yahei"}
    used_fonts = {f.lower() for f in deck.get("all_fonts", set()) if f}
    bad_fonts = sorted(used_fonts - allowed)
    add("fonts_within_theme", "theme/declared fonts", sorted(used_fonts), not bad_fonts)
    add("out_of_bounds_shapes", 0, oob_total, oob_total == 0)

    # 4) 批量一致性
    if title_tops:
        from collections import Counter
        cnt = Counter(title_tops).most_common(1)[0][1]
        pos_ratio = cnt / len(title_tops)
    else:
        pos_ratio = 0.0
    distinct_body = sorted(set(body_all_sizes))
    size_ok = 1 <= len(distinct_body) <= 2
    add("title_position_consistency", ">= 0.99", round(pos_ratio, 3), pos_ratio >= 0.99)
    add("body_size_levels", "<= 2", distinct_body, size_ok)

    # 5) 备注
    notes_ok = 0
    sims = []
    for sl in deck["slides"]:
        txt = (sl.get("notes") or "").strip()
        sim = _jaccard(" ".join(sl.get("texts", [])), txt)
        sims.append(round(sim, 3))
        if len(txt) >= 8 and sim < notes_sim_limit:
            notes_ok += 1
    add("notes_present_and_distinct", f"{n}/{n} (>=8 字且 Jaccard<{notes_sim_limit})",
        f"{notes_ok}/{n}", notes_ok == n, f"sims={sims}")

    # 6) 图片等比缩放
    pics_total = real_pics = aspect_ok = 0
    pic_records = []
    for sl in deck["slides"]:
        for pic in sl.get("pictures", []):
            pics_total += 1
            media, pos = pic.get("media"), pic.get("pos")
            msize = deck["media"].get(media, 0) if media else 0
            dims = (deck.get("media_dims") or {}).get(media)
            if not (media and msize >= 1024 and pos and pos[2] > 0 and pos[3] > 0 and dims):
                pic_records.append({"slide": sl["index"], "media": media, "ok": False, "reason": "missing media/dims/pos"})
                continue
            real_pics += 1
            img_ar = dims[0] / dims[1]
            box_ar = pos[2] / pos[3]
            dev = abs(box_ar / img_ar - 1.0)
            ok = dev <= 0.12
            aspect_ok += int(ok)
            pic_records.append({"slide": sl["index"], "media": media, "img_px": list(dims),
                                "box_emu": [round(v, 1) for v in pos],
                                "aspect_deviation": round(dev, 4), "ok": ok})
    if expect_figures:
        add("pictures_real", ">= 1 (>=1KB, real media)", real_pics, real_pics >= 1, f"total boxes={pics_total}")
        add("pictures_aspect_ratio", f"all within 12%", f"{aspect_ok}/{real_pics}",
            real_pics > 0 and aspect_ok == real_pics)
    else:
        add("pictures_real", "n/a (no figure pages)", real_pics, True, "本大纲无图表页，不作图片要求")
        add("pictures_aspect_ratio", "n/a (no figure pages)", f"{aspect_ok}/{real_pics}", True,
            "本大纲无图表页，不作图片要求")

    # 7) 页脚实显（母版 + 至少未被改动）
    add("footer_in_master", tf.get("footer_text", "")[:50], aspects["master_footer"], aspects["master_footer"])

    audit_obj = {
        "template": os.path.basename(template_path),
        "aspects": aspects,
        "summary": {"slides": n, "layouts_used": sorted(used), "min_body_pt": min(all_body) if all_body else None,
                    "min_title_pt": min(titles) if titles else None, "body_sizes": distinct_body,
                    "title_y_consistency": round(pos_ratio, 3), "pictures": real_pics,
                    "picture_aspect_ok": aspect_ok, "notes_ok": notes_ok,
                    "out_of_bounds": oob_total, "fonts": sorted(used_fonts)},
        "checks": checks,
        "per_slide_deviations": per_slide,
        "picture_checks": pic_records,
        "all_pass": all(c["pass"] for c in checks),
    }
    return _finish(deck, tf, checks, defects, audit_obj)


def _finish(deck, tf, checks, defects, audit_obj):
    audit_obj = audit_obj or {"template": None, "aspects": {}, "checks": checks,
                              "per_slide_deviations": [], "all_pass": False}
    audit_obj["template_file"] = os.path.basename(tf.get("path", ""))
    audit_obj["defects"] = defects
    return audit_obj


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--deck", required=True)
    ap.add_argument("--template", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--min-body", type=float, default=16)
    ap.add_argument("--min-title", type=float, default=26)
    ap.add_argument("--slide-limit", type=int, default=14)
    ap.add_argument("--expect-figures", type=int, default=1)
    a = ap.parse_args()
    res = audit(a.deck, a.template, a.min_body, a.min_title, a.slide_limit,
                expect_figures=bool(a.expect_figures))
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    json.dump(res, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    s = res.get("summary", {})
    print(f"[audit_deck] all_pass={res['all_pass']} slides={s.get('slides')} "
          f"min_body={s.get('min_body_pt')} body_sizes={s.get('body_sizes')} "
          f"pics={s.get('pictures')}/{s.get('picture_aspect_ok')} notes={s.get('notes_ok')} "
          f"defects={res.get('defects', [])[:4]}")


if __name__ == "__main__":
    main()
