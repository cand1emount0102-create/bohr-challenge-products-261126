# -*- coding: utf-8 -*-
"""Step 5 编辑与版本化：把 v1 初稿按指令编辑为 v2，保留版本快照、逐页 diff 与回退路径。

为什么单独一层（Q9 核心）：
  生成只是起点。真实的学术汇报要在多轮修改中保持"版本可比对、可回退、改了什么/为什么有记录"，
  而且编辑不得破坏关键数字、图表编号与证据定位。本脚本把编辑做成确定性引擎 + 可审计日志。

输入：work/deck_spec.json（v1 初稿或既有 deck 导入稿）、work/edit_plan.json（Agent 改写计划，可选）
输出：
  work/versions/v1/deck_spec.json     v1 快照（首次运行自动保存）
  work/versions/v2/deck_spec.json     v2 快照（编辑后）
  work/deck_spec.json                 当前交付版（v2）
  work/edit_log.json                  逐页 diff：slide/before/after/change/reason/version
  work/version_history.json           版本记录：version/what/why/rollback/snapshot/slide_count
  work/edit_summary.json              编辑统计（条数/删除页/新增图源/不变量核对）

用法：
  python edit_deck.py --work work --auto                 # 确定性结构编辑（合并示意图/折叠备查页/压缩方法页）
  python edit_deck.py --work work --edits work/edit_plan.json  # 叠加 Agent 的受众/语言改写
  python edit_deck.py --work work --rollback v1          # 回退到 v1 并追加回退记录（验证可回退性）
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import re
import sys
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import pptx_lite as pl  # noqa: E402


def load_json(p, default=None):
    try:
        return json.load(open(p, encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def dump_json(p, obj):
    os.makedirs(os.path.dirname(os.path.abspath(p)), exist_ok=True)
    json.dump(obj, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=2)


def now_iso():
    return datetime.now().astimezone().replace(microsecond=0).isoformat()


def _short(x, n=180):
    s = x if isinstance(x, str) else json.dumps(x, ensure_ascii=False)
    s = re.sub(r"\s+", " ", s).strip()
    return s if len(s) <= n else s[: n - 1] + "…"


def _is_en(spec):
    lang = str(((spec or {}).get("meta") or {}).get("language") or "zh-CN").strip().lower()
    return lang.startswith("en")


def _slide_text(s):
    return " ".join([str(s.get("title") or "")] + [str(b) for b in (s.get("bullets") or [])] +
                    [str(f.get("ref") or "") for f in (s.get("figures") or [])])


def _find(slides, role=None, slide_no=None):
    if slide_no is not None:
        for i, s in enumerate(slides):
            if int(s.get("slide", i + 1)) == int(slide_no):
                return i
    if role:
        for i, s in enumerate(slides):
            if s.get("role") == role:
                return i
    return None


def _renumber(slides):
    for i, s in enumerate(slides, 1):
        s["slide"] = i


def _log(logs, slides_now, role, slide_idx, action, before, after, change, reason):
    rec = {"slide": slide_idx, "role": role, "action": action,
           "before": _short(before), "after": _short(after),
           "change": change, "reason": reason, "version": "v2"}
    logs.append(rec)


def op_merge_figure(cur, logs, op, cfg):
    from_role = op.get("from_role", "schematic")
    to_role = op.get("to_role", "methods")
    reason = op.get("reason") or "示意图并在方法页，减少独立页并先讲设计思路"
    i_from = _find(cur["slides"], from_role)
    i_to = _find(cur["slides"], to_role)
    if i_from is None or i_to is None or i_from == i_to:
        logs.append({"slide": 0, "role": from_role, "action": "merge_figure_skipped",
                     "before": "未找到可合并的示意图页/目标页", "after": "no-op",
                     "change": "跳过（结构不适用）", "reason": reason, "version": "v2"})
        return
    src, dst = cur["slides"][i_from], cur["slides"][i_to]
    figs = src.get("figures") or []
    if not figs:
        logs.append({"slide": i_to + 1, "role": to_role, "action": "merge_figure_skipped",
                     "before": "来源页无嵌入图", "after": "no-op", "change": "跳过（无图可并）",
                     "reason": reason, "version": "v2"})
        return
    before_dst = f"{to_role} 页要点 {len(dst.get('bullets') or [])} 条、图 {len(dst.get('figures') or [])} 张；另有独立页「{src.get('title')}」（{figs[0].get('ref')}）"
    dst["figures"] = (dst.get("figures") or []) + figs
    ref = figs[0].get("ref") or ""
    if ref and ref not in (dst.get("evidence") or ""):
        dst["evidence"] = (dst.get("evidence") or "") + f", {ref}"
    qual = "schematic" if _is_en(cur) else "示意图"
    if not any(qual in str(b) or "not to scale" in str(b).lower() for b in (dst.get("bullets") or [])):
        dst.setdefault("bullets", []).append(
            f"Figure {ref} is a structure schematic (not to scale), not experimental data" if _is_en(cur)
            else f"配图 {ref} 为结构示意图（not to scale），非实验数据")
    src_title = src.get("title")
    cur["slides"].pop(i_from)
    _renumber(cur["slides"])
    _log(logs, cur["slides"], to_role, dst["slide"], "merge_figure", before_dst,
         f"{to_role} 页绑定 {ref} 并保留示意图限定词；独立示意图页「{src_title}」取消",
         f"把「{src_title}」并入 {dst['slide']} 页（保留 {ref} 图源绑定）", reason)
    _log(logs, cur["slides"], from_role, min(i_from + 1, len(cur["slides"])), "drop_slide",
         f"独立页「{src_title}」（{ref}）", f"已并入 {to_role} 页",
         "删除独立示意图页（内容不丢，figure 已并入方法页）", reason)


def _num_tokens(text):
    return set(re.findall(r"(?<![\w.])\d+(?:\.\d+)?%?(?![\w.])", str(text or "")))


def op_drop_slide(cur, logs, op, cfg):
    role = op.get("role", "data_summary")
    fold_role = op.get("fold_to", "conclusion")
    reason = op.get("reason") or "备查页拖慢 20 分钟节奏；独有数值并入结论/结果页后删除"
    idx = _find(cur["slides"], role)
    if idx is None:
        logs.append({"slide": 0, "role": role, "action": "drop_slide_skipped",
                     "before": "无此角色页", "after": "no-op", "change": "跳过（不存在）",
                     "reason": reason, "version": "v2"})
        return
    src = cur["slides"][idx]
    others_text = "\n".join(_slide_text(s) for j, s in enumerate(cur["slides"]) if j != idx)
    toks = sorted(_num_tokens(_slide_text(src)), key=lambda x: (-len(x), x))
    missing = [t for t in toks if not re.search(r"(?<![\d.])" + re.escape(t) + r"(?![\d.])", others_text)]
    # 只折叠有信息量的数值（小数/百分数/>=100），避免把页码类小整数搬来搬去
    missing_key = [t for t in missing if "." in t or t.endswith("%") or (t.isdigit() and int(t) >= 100)]
    folded = ""
    if missing_key:
        fold_idx = _find(cur["slides"], fold_role) if fold_role else None
        if fold_idx is not None:
            # 保留备查页原句（含上下文与单位），合并为一条"关键数据"要点，而不是丢一串裸数字
            ctx = []
            for b in (src.get("bullets") or []):
                b_toks = _num_tokens(b)
                if b_toks & set(missing_key):
                    txt = str(b).strip()
                    if txt and txt not in ctx:
                        ctx.append(txt)
            if not ctx:
                ctx = ["、".join(missing_key) if not _is_en(cur) else ", ".join(missing_key)]
            folded_text = ("Key data (folded from the reference page): " if _is_en(cur)
                           else "关键数据（自备查页并入）：") + \
                ("; " if _is_en(cur) else "；").join(ctx)
            cur["slides"][fold_idx].setdefault("bullets", []).append(folded_text)
            folded = f"；独有数据以原句并入 {fold_role} 页（保留数值与单位）"
    title = src.get("title")
    before_n = len(cur["slides"])
    cur["slides"].pop(idx)
    _renumber(cur["slides"])
    _log(logs, cur["slides"], role, min(idx + 1, len(cur["slides"])), "drop_slide",
         f"共 {before_n} 页，含「{title}」{len(src.get('bullets') or [])} 条备查要点",
         f"共 {len(cur['slides'])} 页，删除「{title}」{folded}",
         "删除冗余数据备查页并保留其独有数值", reason)


def _merge_two(a, b):
    a = str(a).rstrip("。；; ")
    b = str(b).lstrip("。；; ")
    # 保住 b 里的数值与单位
    return f"{a}；{b}"


def op_compress(cur, logs, op, cfg):
    role = op.get("role", "methods")
    max_b = int(op.get("max_bullets", (cfg.get("edit_rules") or {}).get("auto_compress_methods_to", 4)))
    reason = op.get("reason") or "20 分钟汇报方法页不超过 4 条，操作细节留给提问"
    idx = _find(cur["slides"], role) if not op.get("slide") else _find(cur["slides"], slide_no=op.get("slide"))
    if idx is None:
        return
    sl = cur["slides"][idx]
    bullets = list(sl.get("bullets") or [])
    if len(bullets) <= max_b:
        return
    before = list(bullets)
    while len(bullets) > max_b:
        b = bullets.pop()
        bullets[-1] = _merge_two(bullets[-1], b)
        # 合并后可能过长：再截到配置长度，但若截断丢数字则保留原长度
        max_c = int(cfg.get("bullet_max_chars", 88)) + 40
        if len(bullets[-1]) > max_c:
            cand = bullets[-1][:max_c].rstrip("；; ") + "…"
            nums = _num_tokens(bullets[-1])
            if all(re.search(r"(?<![\d.])" + re.escape(n) + r"(?![\d.])", cand) for n in nums):
                bullets[-1] = cand
    sl["bullets"] = bullets
    _log(logs, cur["slides"], role, sl.get("slide", idx + 1), "compress",
         f"{len(before)} 条要点：{before}", f"{len(bullets)} 条要点：{bullets}",
         f"压缩要点 {len(before)}→{len(bullets)} 条（合并时保留原句数值与单位）", reason)


def op_rewrite(cur, logs, op, cfg):
    role = op.get("role")
    slide_no = op.get("slide")
    idx = _find(cur["slides"], role, slide_no)
    if idx is None:
        logs.append({"slide": slide_no or 0, "role": role or "", "action": "rewrite_skipped",
                     "before": "目标页不存在", "after": "no-op", "change": "跳过", "reason": op.get("reason", ""), "version": "v2"})
        return
    sl = cur["slides"][idx]
    before = {"title": sl.get("title", ""), "claim": sl.get("claim", ""),
              "bullets": list(sl.get("bullets") or []), "subtitle": sl.get("subtitle", "")}
    changed_fields = []
    for k in ("title", "claim", "subtitle", "notes"):
        if k in op and str(op[k]) != str(sl.get(k, "")):
            sl[k] = op[k]
            changed_fields.append(k)
    if "bullets" in op and isinstance(op["bullets"], list):
        sl["bullets"] = [str(x).strip() for x in op["bullets"] if str(x).strip()]
        changed_fields.append("bullets")
    if "evidence" in op and op["evidence"]:
        sl["evidence"] = op["evidence"]
        changed_fields.append("evidence")
    after = {"title": sl.get("title", ""), "claim": sl.get("claim", ""),
             "bullets": list(sl.get("bullets") or []), "subtitle": sl.get("subtitle", "")}
    what = op.get("change") or ("改写 " + "/".join(changed_fields) if changed_fields else "无变化")
    _log(logs, cur["slides"], role or sl.get("role", ""), sl.get("slide", idx + 1), "rewrite",
         f"标题：{before['title']}｜主张：{before['claim']}｜要点：{before['bullets']}",
         f"标题：{after['title']}｜主张：{after['claim']}｜要点：{after['bullets']}",
         what, op.get("reason") or "按受众/时长改写，保持数字、单位、图表编号与定位不变")


def op_replace_bullets(cur, logs, op, cfg):
    op2 = dict(op, change=op.get("change") or "替换要点")
    op_rewrite(cur, logs, op2, cfg)


def op_set_title(cur, logs, op, cfg):
    op2 = {k: v for k, v in op.items() if k in ("role", "slide", "title", "reason")}
    op2["change"] = op.get("change") or "改标题"
    op_rewrite(cur, logs, op2, cfg)


def op_add_figure(cur, logs, op, cfg):
    role = op.get("role")
    idx = _find(cur["slides"], role, op.get("slide"))
    if idx is None:
        return
    sl = cur["slides"][idx]
    fig = op.get("figure") or {}
    if not fig.get("ref") or not fig.get("path"):
        return
    before = [f.get("ref") for f in (sl.get("figures") or [])]
    sl.setdefault("figures", []).append(fig)
    if fig["ref"] not in (sl.get("evidence") or ""):
        sl["evidence"] = (sl.get("evidence") or "") + f", {fig['ref']}"
    _log(logs, cur["slides"], role, sl.get("slide", idx + 1), "add_figure",
         f"本页图源 {before or '无'}", f"本页图源 {before + [fig['ref']]}",
         f"插入论文原图 {fig['ref']} 并绑定图源与图注",
         op.get("reason") or "结果页需要直接视觉证据，嵌入论文原图（非占位图）")


def op_set_caption(cur, logs, op, cfg):
    """Trim a figure caption after visual QA without touching the figure data."""
    role = op.get("role")
    idx = _find(cur["slides"], role, op.get("slide"))
    if idx is None:
        return
    sl = cur["slides"][idx]
    ref = str(op.get("ref") or "").strip()
    fig = next((f for f in (sl.get("figures") or []) if f.get("ref") == ref), None)
    caption = str(op.get("caption") or "").strip()
    if fig is None or not caption:
        return
    before = str(fig.get("caption") or "")
    if before == caption:
        return
    fig["caption"] = caption
    _log(logs, cur["slides"], role or sl.get("role", ""), sl.get("slide", idx + 1),
         "set_caption", before, caption, "据实际渲染收短图注，消除孤行并保留图号/关键条件",
         op.get("reason") or "视觉质检：原图注末行只剩极少字，收短后更易读且不改变证据含义")


OP_FUNCS = {
    "merge_figure": op_merge_figure,
    "drop_slide": op_drop_slide,
    "compress": op_compress,
    "rewrite": op_rewrite,
    "replace_bullets": op_replace_bullets,
    "set_title": op_set_title,
    "add_figure": op_add_figure,
    "set_caption": op_set_caption,
}


def default_auto_ops(cfg):
    er = cfg.get("edit_rules") or {}
    ops = []
    if er.get("auto_merge_schematic_into_methods", True):
        ops.append({"op": "merge_figure", "from_role": "schematic", "to_role": "methods",
                    "reason": "20 分钟汇报减少独立页；结构示意图先放方法页交代设计思路"})
    if er.get("auto_fold_data_summary", True):
        ops.append({"op": "drop_slide", "role": "data_summary", "fold_to": "conclusion",
                    "reason": "备查页拖慢节奏；独有数值并入正文页，关键数值不随删页丢失"})
    if er.get("auto_compress_methods_to", 4):
        ops.append({"op": "compress", "role": "methods",
                    "max_bullets": int(er.get("auto_compress_methods_to", 4)),
                    "reason": "方法页只保留能支撑后续证据的关键条件，细节留给提问"})
    return ops


def invariants(before_spec, after_spec):
    """编辑不变量：关键数值/图表引用/定位不被编辑静默改坏（只做集合差报告，不阻断）。"""
    def nums(spec):
        return set(pl.numbers_in("\n".join(_slide_text(s) for s in spec.get("slides", []))))
    def refs(spec):
        txt = "\n".join(_slide_text(s) + " " + str(s.get("evidence") or "") for s in spec.get("slides", []))
        return pl.refs_in(txt)
    b_nums, a_nums = nums(before_spec), nums(after_spec)
    b_refs, a_refs = refs(before_spec), refs(after_spec)
    lost_nums = sorted(x for x in b_nums if x not in a_nums and ("." in x or x.endswith("%")))
    return {"numbers_before": len(b_nums), "numbers_after": len(a_nums),
            "decimal_or_percent_lost": lost_nums,
            "refs_before": sorted(b_refs), "refs_after": sorted(a_refs),
            "refs_lost": sorted(b_refs - a_refs)}


def main():
    ap = argparse.ArgumentParser(description="Q9 Step5：编辑/版本化/逐页 diff/回退")
    ap.add_argument("--work", default="work")
    ap.add_argument("--spec", default=None)
    ap.add_argument("--config", default=None)
    ap.add_argument("--edits", default=None, help="Agent 编辑计划 JSON（work/edit_plan.json）")
    ap.add_argument("--auto", action="store_true", help="只执行确定性结构编辑")
    ap.add_argument("--rollback", default=None, help="回退到指定版本快照（如 v1）")
    ap.add_argument("--reason", default="", help="回退/操作原因")
    a = ap.parse_args()
    work = os.path.abspath(a.work)
    cfg = load_json(a.config or os.path.join(HERE, "..", "assets", "deck_config.json"), {}) or {}
    spec_path = os.path.abspath(a.spec) if a.spec else os.path.join(work, "deck_spec.json")
    versions_dir = os.path.join(work, "versions")
    os.makedirs(versions_dir, exist_ok=True)
    hist_path = os.path.join(work, "version_history.json")
    log_path = os.path.join(work, "edit_log.json")

    if a.rollback:
        snap = os.path.join(versions_dir, a.rollback, "deck_spec.json")
        if not os.path.isfile(snap):
            sys.exit(f"版本快照不存在: {snap}")
        cur_spec = load_json(spec_path, {}) or {}
        old = load_json(snap, {})
        old.setdefault("meta", {})["version"] = f"rollback-{a.rollback}"
        dump_json(spec_path, old)
        hist = load_json(hist_path, []) or []
        hist.append({"version": f"rollback-{a.rollback}", "timestamp": now_iso(),
                     "what": f"回退到 {a.rollback} 快照（{len(old.get('slides') or [])} 页）",
                     "why": a.reason or "新版本验证不通过，恢复上一可交付版本",
                     "rollback": f"回退自 v{len([h for h in hist if str(h.get('version','')).startswith('v')])}；快照 versions/{a.rollback}/deck_spec.json",
                     "slide_count": len(old.get("slides") or []),
                     "snapshot": f"versions/{a.rollback}/deck_spec.json"})
        dump_json(hist_path, hist)
        print(f"[edit_deck] rollback → {a.rollback} ({len(old.get('slides') or [])} slides)")
        return

    spec = load_json(spec_path, {})
    if not spec or not spec.get("slides"):
        sys.exit("deck_spec.json 为空：先运行 draft_spec.py 或 import_deck.py")

    # ---- v1 快照 ----
    v1_path = os.path.join(versions_dir, "v1", "deck_spec.json")
    if not os.path.isfile(v1_path) or str((spec.get("meta") or {}).get("version")) == "v1":
        base = copy.deepcopy(spec)
        base.setdefault("meta", {})["version"] = "v1"
        dump_json(v1_path, base)
        hist = [{
            "version": "v1", "timestamp": now_iso(),
            "what": f"生成 {len(base.get('slides') or [])} 页初稿：主线要素、论文原图与 Table/Fig 引用、逐页讲稿",
            "why": "先保证主线成立、关键数值与图表引用可追溯，再按受众与时长收敛",
            "rollback": "v1 快照保留在 work/versions/v1/deck_spec.json；可执行 --rollback v1 恢复",
            "slide_count": len(base.get("slides") or []),
            "snapshot": "versions/v1/deck_spec.json"}]
    else:
        base = load_json(v1_path, {}) or copy.deepcopy(spec)
        hist = load_json(hist_path, []) or []
        if not hist:
            hist = [{
                "version": "v1", "timestamp": now_iso(),
                "what": f"生成 {len(base.get('slides') or [])} 页初稿",
                "why": "先保证主线与证据链完整",
                "rollback": "work/versions/v1/deck_spec.json 可 --rollback v1",
                "slide_count": len(base.get("slides") or []),
                "snapshot": "versions/v1/deck_spec.json"}]

    # ---- 编辑计划 ----
    plan = []
    plan_used = "auto"
    if a.edits and os.path.isfile(a.edits):
        ed = load_json(a.edits, {}) or {}
        plan = ed.get("ops") if isinstance(ed, dict) else ed
        plan = plan or []
        plan_used = os.path.basename(a.edits)
    if not plan:
        plan = default_auto_ops(cfg)

    cur = copy.deepcopy(base)
    logs = []
    for op in plan:
        fn = OP_FUNCS.get(op.get("op"))
        if not fn:
            logs.append({"slide": 0, "role": "", "action": "unknown_op", "before": str(op.get("op")),
                         "after": "skipped", "change": "未知操作已跳过", "reason": op.get("reason", ""), "version": "v2"})
            continue
        fn(cur, logs, op, cfg)

    # ---- 兜底：若计划里的结构编辑大多不适用（如既有 deck 已较紧凑），补做真实的受众/节奏编辑，
    #      保证交付确有"改了什么"可核对（仍写真实 before/after/change/reason，不写空日志） ----
    def _valid(entries):
        return sum(1 for x in entries if x.get("slide") and x.get("before") and x.get("after")
                   and x.get("change") and x.get("reason"))

    need = int((cfg.get("edit_rules") or {}).get("min_edit_log_entries", 2))
    if _valid(logs) < need:
        max_b = int(cfg.get("max_bullets_per_slide", 4))
        t_idx = _find(cur["slides"], "title")
        if t_idx is not None and not str(cur["slides"][t_idx].get("subtitle") or "").strip():
            meta = cur.get("meta") or {}
            aud = str(meta.get("audience") or "").strip()
            dur = meta.get("duration_minutes") or cfg.get("default_duration_minutes") or 20
            sub = ((aud + " | ") if aud else "") + (f"{dur}-minute talk" if _is_en(cur) else f"{dur} 分钟汇报")
            op_rewrite(cur, logs, {"slide": cur["slides"][t_idx].get("slide"), "subtitle": sub,
                                   "change": "补充封面副标题（受众与时长）",
                                   "reason": "封面缺副标题会让听众不清楚汇报场景；补受众与时长副标题"},
                       cfg)
        for sl in cur["slides"]:
            if sl.get("role") == "title":
                continue
            if len(sl.get("bullets") or []) > max_b:
                op_compress(cur, logs, {"slide": sl.get("slide"), "max_bullets": max_b,
                                        "reason": f"该页要点超过 {max_b} 条，压到上限，合并句保留原数值与单位"}, cfg)

    _renumber(cur["slides"])
    # 把日志里的 slide 尽量对齐到最终页序（按 role 定位）
    for lg in logs:
        role = lg.get("role")
        if role:
            idx = _find(cur["slides"], role)
            if idx is not None and lg.get("action") not in ("drop_slide", "merge_figure_skipped", "drop_slide_skipped"):
                lg["slide"] = cur["slides"][idx].get("slide", idx + 1)

    cur.setdefault("meta", {})["version"] = "v2"
    cur["meta"]["edited_by"] = plan_used
    cur["meta"]["slides_before_edit"] = len(base.get("slides") or [])
    inv = invariants(base, cur)

    summary_parts = []
    for lg in logs:
        if lg.get("action") in ("drop_slide",):
            summary_parts.append(f"第{lg['slide']}页删除/并入")
        elif lg.get("action") == "merge_figure":
            summary_parts.append(f"第{lg['slide']}页并入示意图")
        elif lg.get("action") == "compress":
            summary_parts.append(f"第{lg['slide']}页压缩要点")
        elif lg.get("action") == "rewrite":
            summary_parts.append(f"第{lg['slide']}页改写")
        elif lg.get("action") == "add_figure":
            summary_parts.append(f"第{lg['slide']}页插图")
    what_v2 = (f"按 {cur.get('meta', {}).get('duration_minutes') or 20} 分钟汇报与目标受众编辑为 {len(cur['slides'])} 页："
               + "、".join(summary_parts[:8]) + "（详见 edit_log）")
    why_v2 = a.reason or "一页一主张、控制页数与节奏；关键数值/图表引用/证据定位在编辑前后保持一致；可回退到 v1"
    v2_rec = {"version": "v2", "timestamp": now_iso(), "what": what_v2, "why": why_v2,
              "rollback": "回退命令：python scripts/edit_deck.py --work work --rollback v1；"
                          "v1 快照 versions/v1/deck_spec.json 与逐页 diff 均保留",
              "slide_count": len(cur["slides"]), "snapshot": "versions/v2/deck_spec.json",
              "edit_count": len(logs), "editor": plan_used}
    hist = [h for h in hist if h.get("version") != "v2"] + [v2_rec]

    dump_json(spec_path, cur)
    dump_json(os.path.join(versions_dir, "v2", "deck_spec.json"), cur)
    dump_json(log_path, logs)
    dump_json(hist_path, hist)
    dump_json(os.path.join(work, "edit_summary.json"), {
        "base_version": "v1", "result_version": "v2", "plan_source": plan_used,
        "slides_before": len(base.get("slides") or []), "slides_after": len(cur["slides"]),
        "edit_entries": len(logs),
        "valid_edit_entries": sum(1 for x in logs if x.get("slide") and x.get("before") and x.get("after") and x.get("reason")),
        "invariants": inv, "edited_at": now_iso()})
    print(f"[edit_deck] v1({len(base.get('slides') or [])}p) → v2({len(cur['slides'])}p), "
          f"edit_log={len(logs)} entries, plan={plan_used}")
    for lg in logs:
        print(f"   - slide {lg.get('slide')} [{lg.get('action')}] {lg.get('change')}")
    if inv.get("decimal_or_percent_lost") or inv.get("refs_lost"):
        print("   WARNING invariants:", json.dumps(inv, ensure_ascii=False))


if __name__ == "__main__":
    main()
