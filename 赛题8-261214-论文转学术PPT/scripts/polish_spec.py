# -*- coding: utf-8 -*-
"""Step 4b 备稿清理（确定性）：把 draft_spec / Agent 改写的 deck_spec 做保守质控再进排版。

只做不改变事实的清理，不做翻译改写（语言改写仍由 Agent 在 Step 4 完成）：
  · 去掉截断省略号与悬空连接词，合并重复/近似重复要点；
  · 示意图的元说明条改成简短限定语（保留"示意/非实验数据"）；
  · 标题过长时在安全位置压缩（保留 Fig./Table 前缀与数字）；
  · 表格列/行按配置截断（原始表格仍在论文里，evidence 可回溯）；
  · 备注不得复述页面（Jaccard 超阈值时补一句讲解动作）；
  · 产出 polish 报告（meta.polish），保留改写前备份 deck_spec.pre_polish.json。

用法: python polish_spec.py --work work
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import pptx_lite  # noqa: E402

DANGLING = re.compile(r"(?:\s+(?:and|or|the|of|to|with|for|in|on|by|at|from|that|which|who|is|are|was|were|a|an|as|but|while|whereas|using|between))+$", re.I)


def load_json(p, default=None):
    try:
        return json.load(open(p, encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def clean_text(s):
    t = str(s or "")
    t = t.replace("\u2026", " ").replace("...", " ")
    t = re.sub(r"\s+", " ", t).strip(" ,;；，。·|")
    t = re.sub(r"\s+([,.;:!?，。；：！？])", r"\1", t)
    return t.strip()


def _nums(t):
    return set(re.findall(r"(?<![\w.])(\d+(?:\.\d+)?%?)(?![\w.])", str(t or "")))


def trim_keep_numbers(text, max_c):
    text = clean_text(text)
    if len(text) <= max_c:
        return text, False
    keep = _nums(text)
    # 优先在分句处截断
    for sep in ("；", "; ", "。 ", ". ", "，", ", "):
        idxs = [m.start() for m in re.finditer(re.escape(sep), text)]
        for idx in reversed(idxs):
            if idx < 24:
                continue
            cand = text[:idx].strip(" ,;；，。")
            if len(cand) <= max_c and keep <= _nums(cand):
                return cand, True
    # 其次按词/字符截断，但不能丢数字
    cut = text[:max_c + 1]
    for sep in (" ", "；", ";", "，", ","):
        p = cut.rfind(sep)
        if p > max_c * 0.55:
            cut = cut[:p]
            break
    cut = DANGLING.sub("", cut).rstrip(" ,;；，-—–")
    if keep <= _nums(cut):
        return cut, True
    return text, False


def polish_spec(spec, cfg):
    max_b = int(cfg.get("max_bullets_per_slide", 4))
    max_c = int(cfg.get("bullet_max_chars", 88))
    max_t = int(cfg.get("max_title_chars", 112))
    jmax = float(cfg.get("notes_jaccard_max", 0.55))
    max_rows = int(cfg.get("max_table_rows", 8))
    max_cols = int(cfg.get("max_table_cols", 5))
    warnings, changes = [], []
    slides = spec.get("slides") or []
    for i, sl in enumerate(slides, 1):
        role = sl.get("role", "")
        # ---- 标题 ----
        title = clean_text(sl.get("title"))
        if len(title) > max_t:
            if "｜" in title:
                pre, rest = title.split("｜", 1)
                rest2, _ = trim_keep_numbers(rest, max(12, max_t - len(pre) - 1))
                new_t = f"{pre}｜{rest2}"
            else:
                new_t, _ = trim_keep_numbers(title, max_t)
            if new_t != title:
                changes.append(f"slide {i}: 标题压缩 {len(title)}→{len(new_t)} 字")
                title = new_t
        sl["title"] = title

        # ---- 要点 ----
        raw_bullets = [str(b) for b in (sl.get("bullets") or []) if str(b).strip()]
        bullets = []
        for b in raw_bullets:
            b2 = clean_text(b)
            if not b2:
                continue
            # 示意图元说明条：统一为简短限定语
            if re.match(r"^(说明[:：])?\s*本页为示意图", b2) or re.match(r"^说明[:：].*示意", b2):
                b2 = "示意图（非实验数据，不按比例）"
            if len(b2) > int(max_c * 1.3):
                b3, cut = trim_keep_numbers(b2, int(max_c * 1.15))
                if cut:
                    changes.append(f"slide {i}: 要点按分句压缩（保数字）")
                    b2 = b3
            if DANGLING.search(b2):
                b2 = DANGLING.sub("", b2).rstrip(" ,;；")
            # 去重（同页完全相同/高度相似）
            if any(b2 == x or pptx_lite.jaccard_text(b2, x) >= 0.88 for x in bullets):
                changes.append(f"slide {i}: 去掉重复要点")
                continue
            bullets.append(b2)
        limit_b = max_b + 1 if role in ("data_summary", "data_table") else max_b
        if len(bullets) > limit_b:
            changes.append(f"slide {i}: 要点 {len(bullets)}→{limit_b} 条")
            bullets = bullets[:limit_b]
        # 示意图限定语：若本页有 schematic 图且标题/要点均未出现，补一条简短限定
        figs = sl.get("figures") or []
        if any(f.get("type") == "schematic" for f in figs):
            txt = title + " " + " ".join(bullets)
            if "示意" not in txt and "schematic" not in txt.lower() and "非实验" not in txt:
                bullets.append("示意图（非实验数据，不按比例）")
        sl["bullets"] = bullets

        # ---- claim ----
        claim = clean_text(sl.get("claim"))
        if not claim:
            claim = title if len(title) <= 70 else title[:69]
        sl["claim"] = claim

        # ---- 备注：不复述页面 ----
        notes = str(sl.get("notes") or "").strip()
        page_txt = title + " " + " ".join(bullets)
        if len(notes) < 8:
            notes = "这一页先给听众指图或对照，再落到支撑它的关键事实，最后用一句话过渡到下一页。"
            changes.append(f"slide {i}: 补写缺失备注")
        elif pptx_lite.jaccard_text(page_txt, notes) >= jmax:
            notes = notes + " 讲的时候先抛结论再补依据，不要逐字念页面上的句子。"
            changes.append(f"slide {i}: 备注与页面过于相似，追加讲解动作")
        sl["notes"] = notes

        # ---- 表格裁剪 ----
        tbl = sl.get("table")
        if isinstance(tbl, dict) and tbl.get("rows"):
            cols = list(tbl.get("columns") or [])
            rows = [list(r) for r in tbl.get("rows") or []]
            if len(cols) > max_cols:
                cols = cols[:max_cols]
                rows = [r[:max_cols] for r in rows]
                changes.append(f"slide {i}: 表格列截断到 {max_cols} 列")
            if len(rows) > max_rows:
                rows = rows[:max_rows]
                changes.append(f"slide {i}: 表格行截断到 {max_rows} 行")
            tbl["columns"] = cols
            tbl["rows"] = rows
            sl["table"] = tbl
            if not bullets and not title:
                warnings.append(f"slide {i}: 表格页缺标题")

    out = {"changed": bool(changes), "changes": changes, "warnings": warnings}
    spec.setdefault("meta", {})["polish"] = {"version": "v4-polish", **out}
    return spec, out


def main():
    ap = argparse.ArgumentParser(description="Q8 Step4b：deck_spec 保守清理（不翻译、不改事实）")
    ap.add_argument("--work", default="work")
    ap.add_argument("--spec", default=None)
    ap.add_argument("--config", default=None)
    ap.add_argument("--backup", action="store_true", default=True)
    a = ap.parse_args()
    work = os.path.abspath(a.work)
    cfg = load_json(a.config or os.path.join(HERE, "..", "assets", "deck_config.json"), {}) or {}
    spec_path = os.path.abspath(a.spec) if a.spec else os.path.join(work, "deck_spec.json")
    spec = load_json(spec_path, None)
    if spec is None:
        sys.exit(f"deck_spec 不存在或不可解析: {spec_path}")
    if a.backup:
        shutil.copyfile(spec_path, os.path.join(work, "deck_spec.pre_polish.json"))
    spec, rep = polish_spec(spec, cfg)
    json.dump(spec, open(spec_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    json.dump(rep, open(os.path.join(work, "polish_report.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    print(f"[polish_spec] slides={len(spec.get('slides') or [])} changes={len(rep['changes'])} "
          f"warnings={len(rep['warnings'])}")
    for c in rep["changes"][:8]:
        print("   -", c)
    for w in rep["warnings"][:6]:
        print("   warning:", w)


if __name__ == "__main__":
    main()
