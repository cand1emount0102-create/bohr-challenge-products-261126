# -*- coding: utf-8 -*-
"""Step 4b：narrative.json 改写工作表（生成 / 合并 / 写前校验）。

为什么要有这一步：
  Agent 在 900 秒 / 64 次请求预算内，把精力花在"把草稿改写成能讲的中文"上，
  而不是编辑 25KB 的 deck_spec.json。narrative.json 每页只暴露 4 个可写字段
  （title / claim / bullets / notes）+ 只读提示（evidence / figures / keep_numbers / draft）。
  改完重跑 run_pipeline.py：本脚本把填写内容合并回 deck_spec.json，再重建、渲染、自检。

用法：
  python scripts/apply_narrative.py --work /app/work --init    # 只生成工作表（不覆盖已存在）
  python scripts/apply_narrative.py --work /app/work           # 合并已填写内容 + 写前校验

硬约束（写前校验只报告、不改数字/引用；最终仍由 check_deck.py 判 critical）：
  · 不改数字/单位/图表编号/evidence 定位；keep_numbers 里的数值必须仍在本页（或全篇）出现；
  · 空字段沿用草稿；bullets 超过 max_bullets 会被截到上限并告警；
  · 示意图页要点需含"示意/schematic/非实验/模型"；
  · zh 任务页面中文占比不足、notes 复述页面 → 报告里给出具体页与修法。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import pptx_lite as pl  # noqa: E402

HOW_TO = (
    "把每页 title/claim/bullets/notes 改写为听众语言（保留术语/单位/图表编号）；"
    "keep_numbers 中的数值一个不能少；bullets≤4 条、每条≤约45个中文字；"
    "claim 是一句可讲述的结论；notes 写怎么讲（过渡+强调点+可能追问），不要复述页面文字；"
    "空字段沿用草稿。改完重跑 run_pipeline.py 同一条命令即可。"
)


def load_json(p, default=None):
    try:
        return json.load(open(p, encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def clean(t):
    return re.sub(r"\s+", " ", t or "").strip()


def page_text(s):
    """本页上屏文字（与 check_deck 口径一致：标题+副标题+要点）。"""
    parts = [str(s.get("title") or ""), str(s.get("subtitle") or "")]
    parts += [str(b) for b in (s.get("bullets") or [])]
    return " ".join(p for p in parts if p)


def numbers_in_text(t):
    return sorted(set(re.findall(r"(?<![\w.])(\d+\.\d+%?|\d+%)(?![\w.])", t or "")))


def key_numbers(ana):
    """关键数值 = 高优先级数值里带小数点或百分号的（与 check_deck 同口径）。"""
    out = []
    for n in (ana.get("high_priority_numbers") or []):
        v = str(n.get("value"))
        if ("." in v or str(n.get("unit", "")).strip() in ("%", "％")) and v not in out:
            out.append(v)
    return out


def zh_ratio(slides):
    sample = []
    for s in slides:
        if s.get("role") == "title":
            continue
        sample.append(str(s.get("title") or ""))
        sample += [str(b) for b in (s.get("bullets") or [])]
    t = " ".join(sample)
    cjk = len(re.findall(r"[\u4e00-\u9fff]", t))
    latin = len(re.findall(r"[A-Za-z]{3,}", t))
    return cjk / max(1, cjk + latin * 1.6), cjk, latin


def slide_keep_numbers(s):
    """本页草稿上屏内容里的小数/百分数（供 Agent 改写时逐一保留）。"""
    vals = numbers_in_text(page_text(s))
    out = []
    for v in vals:
        if v not in out:
            out.append(v)
    return out


def build_scaffold(spec, cfg):
    slides = []
    for i, s in enumerate(spec.get("slides") or [], 1):
        figs = [f.get("ref") for f in (s.get("figures") or []) if f.get("ref")]
        slides.append({
            "slide": s.get("slide", i),
            "role": s.get("role", ""),
            "evidence": s.get("evidence", ""),
            "figures": figs,
            "keep_numbers": slide_keep_numbers(s),
            "draft": {
                "title": s.get("title", ""),
                "claim": s.get("claim", ""),
                "bullets": list(s.get("bullets") or []),
                "notes": s.get("notes", ""),
            },
            "title": "",
            "claim": "",
            "bullets": [],
            "notes": "",
        })
    return {
        "how_to": HOW_TO,
        "language": (spec.get("meta") or {}).get("language", "zh-CN"),
        "slide_limit": (spec.get("meta") or {}).get("slide_limit"),
        "slides": slides,
    }


def filled_fields(item):
    ed = []
    if clean(item.get("title")):
        ed.append("title")
    if clean(item.get("claim")):
        ed.append("claim")
    if [b for b in (item.get("bullets") or []) if clean(b)]:
        ed.append("bullets")
    if clean(item.get("notes")):
        ed.append("notes")
    return ed


def apply_to_slides(spec, narrative, cfg, max_b, warn):
    """把 narrative 填写的字段合并进 spec（就地修改），返回命中页数。"""
    by_no = {}
    for item in (narrative.get("slides") or []):
        if isinstance(item, dict) and item.get("slide") is not None:
            by_no[int(item["slide"])] = item
    hit = 0
    for i, s in enumerate(spec.get("slides") or [], 1):
        item = by_no.get(int(s.get("slide", i))) or by_no.get(i)
        if not item:
            continue
        ed = filled_fields(item)
        if not ed:
            continue
        hit += 1
        role = str(s.get("role") or "")
        cap = int(max_b) + 1 if role in ("data_summary", "data_table") else int(max_b)
        if "title" in ed:
            s["title"] = clean(item.get("title"))
        if "claim" in ed:
            s["claim"] = clean(item.get("claim"))
        if "bullets" in ed:
            bl = [clean(b) for b in (item.get("bullets") or []) if clean(b)]
            if len(bl) > cap:
                warn.append(f"slide {s.get('slide', i)}: bullets={len(bl)} 超上限 {cap}，已截尾")
                bl = bl[:cap]
            s["bullets"] = bl
        if "notes" in ed:
            s["notes"] = clean(item.get("notes"))
    return hit


def diagnose(spec, ana, inp, cfg, backup_spec=None):
    """写前校验：给出可操作的缺数与语言/备注/示意图提示（不改 spec）。"""
    slides_spec = spec.get("slides") or []
    rep = {"missing_key_numbers": [], "dropped_numbers": [], "language": {}, "notes_restate": [],
           "schematic_hint": [], "evidence_hint": [], "too_long_bullets": []}
    deck_text = "\n".join(page_text(s) for s in slides_spec)
    kv = key_numbers(ana or {})
    rep["missing_key_numbers"] = [v for v in kv if not pl.number_present(deck_text, v)]
    # 每页：草稿里有、改写后没的数值
    if backup_spec:
        old_by = {int(s.get("slide", i)): s for i, s in enumerate(backup_spec.get("slides") or [], 1)}
        for i, s in enumerate(slides_spec, 1):
            old = old_by.get(int(s.get("slide", i))) or old_by.get(i)
            if not old:
                continue
            old_nums = set(slide_keep_numbers(old))
            new_nums = {v.rstrip("%") for v in numbers_in_text(page_text(s))}
            deck_nums = {v.rstrip("%") for v in numbers_in_text(deck_text)}
            drop = sorted(v for v in old_nums if v.rstrip("%") not in new_nums and v.rstrip("%") not in deck_nums)
            if drop:
                rep["dropped_numbers"].append({"slide": s.get("slide", i), "values": drop})
    const = inp.get("constraints") or {}
    lang = str(const.get("language") or (spec.get("meta") or {}).get("language") or "zh-CN").lower()
    if lang.startswith("zh"):
        ratio, cjk, latin = zh_ratio(slides_spec)
        rep["language"] = {"ratio_zh": round(ratio, 2), "min": float(cfg.get("zh_min_ratio", 0.35)),
                           "cjk": cjk, "latin_words": latin, "pass": ratio >= float(cfg.get("zh_min_ratio", 0.35))}
    for i, s in enumerate(slides_spec, 1):
        nt = str(s.get("notes") or "").strip()
        if nt and pl.jaccard_text(page_text(s), nt) >= float(cfg.get("notes_jaccard_max", 0.55)):
            rep["notes_restate"].append(s.get("slide", i))
        for b in (s.get("bullets") or []):
            if len(b) > int(cfg.get("bullet_warn_chars", 70)):
                rep["too_long_bullets"].append({"slide": s.get("slide", i), "chars": len(b)})
                break
        # 示意图页：必须出现限定词
        figs = s.get("figures") or []
        if any(f.get("type") == "schematic" for f in figs):
            low = page_text(s).lower()
            if not any(k in low for k in ("示意", "schematic", "非实验", "不按比例", "not to scale", "模型")):
                rep["schematic_hint"].append(s.get("slide", i))
        # evidence 点名的图表应在本页出现（title/bullets/claim/figures）
        ev_refs = pl.refs_in(str(s.get("evidence") or ""))
        if ev_refs:
            page_refs = pl.refs_in(page_text(s) + " " + str(s.get("claim") or "") + " " +
                                   " ".join(f.get("ref", "") for f in figs))
            miss = sorted(r for r in ev_refs if r not in page_refs)
            if miss:
                rep["evidence_hint"].append({"slide": s.get("slide", i), "refs": miss})
    return rep


def main():
    ap = argparse.ArgumentParser(description="Q8 Step4b：narrative.json 工作表")
    ap.add_argument("--work", default="work")
    ap.add_argument("--spec", default=None)
    ap.add_argument("--narrative", default=None)
    ap.add_argument("--config", default=None)
    ap.add_argument("--init", action="store_true", help="只生成 narrative.json 工作表（已存在则保留）")
    ap.add_argument("--report", default=None)
    a = ap.parse_args()
    work = os.path.abspath(a.work)
    spec_path = os.path.abspath(a.spec or os.path.join(work, "deck_spec.json"))
    nar_path = os.path.abspath(a.narrative or os.path.join(work, "narrative.json"))
    cfg = load_json(a.config or os.path.join(HERE, "..", "assets", "deck_config.json"), {}) or {}
    spec = load_json(spec_path)
    if not isinstance(spec, dict) or not spec.get("slides"):
        print(f"[apply_narrative] 找不到可用的 {spec_path}，先跑 draft_spec.py")
        return 0
    if a.init:
        if os.path.isfile(nar_path):
            print(f"[apply_narrative] 已存在 {nar_path}，保留（不覆盖 Agent 改写）")
            return 0
        sc = build_scaffold(spec, cfg)
        json.dump(sc, open(nar_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print(f"[apply_narrative] 已生成改写工作表 {nar_path}（{len(sc['slides'])} 页）")
        print("   下一步：填写每页 title/claim/bullets/notes（空字段沿用草稿），再重跑 run_pipeline.py")
        return 0
    nar = load_json(nar_path)
    if not isinstance(nar, dict):
        print(f"[apply_narrative] 未找到 {nar_path}（可加 --init 生成工作表）")
        return 0
    warn, notes = [], []
    any_filled = any(filled_fields(it) for it in (nar.get("slides") or []) if isinstance(it, dict))
    backup_spec = None
    if any_filled:
        bak = os.path.join(work, "deck_spec.pre_narrative.json")
        if os.path.isfile(spec_path):
            shutil.copyfile(spec_path, bak)
            backup_spec = load_json(bak, {}) or {}
        max_b = int(cfg.get("max_bullets_per_slide", 4))
        hit = apply_to_slides(spec, nar, cfg, max_b, warn)
        # 改写可能带入论文原文里其他句子的数值：这些数字真实存在，但不在草稿挑选的引文里。
        # 对“论文原文里找得到”的页面数字，自动补一条原文逐字上下文引文（找不到的留给闸门报 unbacked，绝不编造）。
        added_quotes = 0
        try:
            import draft_spec as _ds
            import evidence_gate as _eg
            pages_data = load_json(os.path.join(work, "paper_pages.json"), {}) or {}
            pages_norm = [_eg.normalize_quote(p) for p in (pages_data.get("pages") or [])]
            for sl in spec.get("slides") or []:
                before = len(sl.get("quotes") or [])
                _ds._augment_numeric_quotes(sl, pages_norm)
                added_quotes += max(0, len(sl.get("quotes") or []) - before)
            if added_quotes:
                notes.append(f"为改写后仍可在论文原文逐字命中的数字补充上下文引文 {added_quotes} 条")
        except Exception as e:  # noqa: BLE001
            warn.append(f"补充上下文引文失败（不影响主流程，evidence_gate 会如实报告）: {e}")
        spec.setdefault("meta", {})["narrative_applied"] = {
            "at": datetime.now().astimezone().replace(microsecond=0).isoformat(),
            "slides_filled": hit,
            "sha256_16": hashlib.sha256(nar_path.encode("utf-8")).hexdigest()[:16],
        }
        json.dump(spec, open(spec_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        notes.append(f"已把 narrative.json 的改写合并进 deck_spec.json（{hit}/{len(spec.get('slides') or [])} 页）")
    else:
        notes.append("narrative.json 尚未填写 → 保留草稿；改写后重跑本命令")
    inp = load_json(os.path.join(work, "01_inputs.json"), {}) or {}
    ana = load_json(os.path.join(work, "paper_analysis.json"), {}) or {}
    rep = diagnose(spec, ana, inp, cfg, backup_spec if any_filled else None)
    rep["warnings"] = warn
    rep["notes"] = notes
    op = os.path.abspath(a.report or os.path.join(work, "narrative_report.json"))
    json.dump(rep, open(op, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"[apply_narrative] {notes[0]}")
    for w in warn:
        print(f"   WARN {w}")
    mk = rep["missing_key_numbers"]
    print(f"   key_numbers: {'OK 全覆盖' if not mk else '缺 ' + str(len(mk)) + ' 个: ' + ', '.join(mk[:12])}")
    for d in rep["dropped_numbers"][:6]:
        print(f"   DROP slide {d['slide']}: 改写后少了 {', '.join(d['values'][:8])} → 请补回本页（或确认已在他页上屏）")
    lg = rep.get("language") or {}
    if lg:
        print(f"   language: ratio_zh={lg.get('ratio_zh')} (min {lg.get('min')}) {'OK' if lg.get('pass') else '不足 → 把英文要点改写为中文，保留术语/单位'}")
    for pg in rep["notes_restate"][:6]:
        print(f"   NOTES slide {pg}: 与页面文字重复度过高 → 改写为讲法（过渡+强调+追问）")
    for pg in rep["schematic_hint"][:4]:
        print(f"   SCHEMATIC slide {pg}: 示意图页需写明“示意图（非实验数据/不按比例）”")
    for e in rep["evidence_hint"][:6]:
        print(f"   EVIDENCE slide {e['slide']}: evidence 点名的 {', '.join(e['refs'])} 未在本页出现 → 在要点中补引或改 evidence")
    if rep["too_long_bullets"][:6]:
        print(f"   LENGTH: 过长要点 {rep['too_long_bullets'][:4]}")
    print(f"   report: {op}")
    return 0


if __name__ == "__main__":
    main()
