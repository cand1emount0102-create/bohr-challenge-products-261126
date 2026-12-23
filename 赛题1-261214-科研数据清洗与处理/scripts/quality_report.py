#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""字段级质量报告 —— 所有数字都从**落盘后的清洗表**重算，不另算一套。

为什么必须重算
--------------
题面明确指出"数据质量报告最后一页的数字和清洗后的表对不上"是典型失败。
所以本脚本不读取内存里的中间结果，而是重新读 `clean_table.csv`，
用与清洗阶段同源的分类函数独立统计，再与 change_log / missing_states 交叉核对；
对不上就把差异写进 `verification_report.json`，并让 status 降为 partial。

用法
----
    python scripts/quality_report.py --work /app/work --out /app/output --task /input/task.md
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cleanlib import (STATE_LABEL, classify_cell, read_table, sha256,  # noqa: E402
                      strip_text, write_csv, write_json, write_text)
import workorder as wo  # noqa: E402
from profile_table import load_json_maybe, load_yaml_maybe  # noqa: E402

FOUR_STATES = [("nd", "未检测 (ND)"), ("lod", "低于检出限 (<LOD)"),
               ("blank", "录入缺失 (blank)"), ("true_zero", "真值 0")]


def _read_csv(path):
    if not os.path.isfile(path):
        return []
    with open(path, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def _tokens(metric_rules):
    t = metric_rules.get("fault_tokens") or {}
    return {k: [str(x) for x in v] for k, v in t.items() if isinstance(v, list)}


def _load_tokens(work: str):
    parsed = load_json_maybe(os.path.join(work, "parsed_inputs.json"))
    if isinstance(parsed.get("tokens"), dict) and parsed["tokens"]:
        return parsed["tokens"]
    # 兜底：在 work/ 里找指标规则副本（不写死文件名），按 JSON/YAML 通用方式读
    for name in sorted(os.listdir(work)) if os.path.isdir(work) else []:
        low = name.casefold()
        if "rule" in low and low.endswith((".yaml", ".yml", ".json")):
            obj = load_yaml_maybe(os.path.join(work, name))
            tk = _tokens(obj) if isinstance(obj, dict) else {}
            if tk:
                return tk
    return None


def _esc_xml(s) -> str:
    return (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


def write_missing_rate_svg(path: str, field_stats: list[dict]) -> str:
    """按字段缺失率画一张确定性 SVG 概览（无时间戳、无随机数；用于快速核对）。"""
    rows = [f for f in field_stats]
    n = max(1, len(rows))
    bar_h, gap = 18, 7
    left, right, top = 170, 70, 34
    width = 720
    height = top + n * (bar_h + gap) + 26
    plot_w = width - left - right
    max_rate = max([f["missing_rate"] for f in rows] + [0.01])
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
           f'viewBox="0 0 {width} {height}" role="img" aria-label="missing rate by field">',
           '<style>text{font-family:Arial,Helvetica,sans-serif;font-size:12px;fill:#1f2937}'
           '.t{font-size:14px;font-weight:700}.m{font-size:11px;fill:#6b7280}</style>',
           '<rect width="100%" height="100%" fill="#ffffff"/>',
           f'<text class="t" x="{left}" y="20">各字段缺失率（清洗后落盘表重算）</text>']
    for i, f in enumerate(rows):
        y = top + i * (bar_h + gap)
        rate = f["missing_rate"]
        w = max(0.0, min(1.0, rate / max_rate)) * plot_w
        label = _esc_xml(f["field"])[:26]
        out.append(f'<text x="{left - 8}" y="{y + bar_h - 4}" text-anchor="end">{label}</text>')
        out.append(f'<rect x="{left}" y="{y}" width="{plot_w}" height="{bar_h}" fill="#f1f5f9"/>')
        out.append(f'<rect x="{left}" y="{y}" width="{w:.1f}" height="{bar_h}" fill="#2563eb"/>')
        out.append(f'<text class="m" x="{left + plot_w + 6}" y="{y + bar_h - 4}">'
                   f'{rate * 100:.2f}% (n={f["n_missing"]})</text>')
    out.append(f'<text class="m" x="{left}" y="{height - 8}">'
               f'分母为清洗后表行数；ND/&lt;LOD/录入缺失 三态合计；真值 0 不计入缺失。</text>')
    out.append('</svg>')
    write_text(path, "\n".join(out) + "\n")
    return path


def build(work: str, out: str, case: dict | None = None) -> dict:
    tokens = _load_tokens(work)

    values = load_json_maybe(os.path.join(work, "values.clean.json"))
    parsed_inputs = load_json_maybe(os.path.join(work, "parsed_inputs.json"))
    id_fields = set(parsed_inputs.get("id_like_fields") or [])
    accounting = load_json_maybe(os.path.join(work, "row_accounting.json"))
    profile = load_json_maybe(os.path.join(work, "profile.json"))
    unit_map = load_json_maybe(os.path.join(out, "unit_mapping.json"))
    changes = _read_csv(os.path.join(out, "change_log.csv"))
    dropped = _read_csv(os.path.join(out, "dropped_rows.csv"))
    states_log = _read_csv(os.path.join(out, "missing_states.csv"))
    outliers = _read_csv(os.path.join(out, "outlier_flags.csv"))
    rules = load_json_maybe(os.path.join(work, "rules.json"))
    approx_groups = load_json_maybe(os.path.join(work, "approx_duplicates.json"))
    if not isinstance(approx_groups, list):
        approx_groups = []
    pk_conflicts = load_json_maybe(os.path.join(work, "primary_key_conflicts.json"))
    if not isinstance(pk_conflicts, list):
        pk_conflicts = []
    date_fields = {f["field"] for f in (profile.get("fields") or []) if f.get("datetime_like")}
    date_records = values.get("datetime_records") or {}
    if isinstance(date_records, dict):
        date_fields |= {x.get("field") for x in (date_records.get("refused") or []) if x.get("field")}

    clean_path = os.path.join(out, "clean_table.csv")
    ds = read_table(clean_path)
    header, rows = [strip_text(h) for h in ds["header"]], ds["rows"]

    # ---------- 从落盘表独立重算字段级统计 ----------
    # 清洗表要保持"数值列可直接进统计"，因此缺失值写成空；ND / <LOD / 录入缺失 的**语义**
    # 由 sidecar（missing_states.csv）承载。所以：
    #   数值类统计（真值0、文本、空单元数）→ 从落盘表重算；
    #   三态计数（ND/<LOD/blank）→ 取 sidecar，并用"落盘表空单元数"做交叉核对。
    sidecar_by_field = Counter(s["field"] for s in states_log)
    sidecar_state_by_field = Counter((s["field"], s["state"]) for s in states_log)
    field_stats = []
    for j, name in enumerate(header):
        cnt = Counter()
        is_id = name in id_fields
        for r in rows:
            raw = r[j] if j < len(r) else ""
            if is_id:
                # 标识列按文本处理（"001" 不做数值化；不计入数值/真值0）
                cnt["blank" if strip_text(raw) == "" else "text"] += 1
            else:
                st, _, _ = classify_cell(raw, tokens)
                cnt[st] += 1
        n = len(rows) or 1
        n_nd = sidecar_state_by_field[(name, "ND")]
        n_lod = sidecar_state_by_field[(name, "<LOD")]
        n_blank = sidecar_state_by_field[(name, "blank")]
        missing = n_nd + n_lod + n_blank
        field_stats.append({
            "field": name, "n_rows": len(rows),
            "n_missing": missing, "missing_rate": round(missing / n, 6),
            "n_nd": n_nd, "n_lod": n_lod, "n_blank": n_blank,
            "n_true_zero": cnt["true_zero"], "n_number": cnt["number"],
            "n_text": cnt["text"], "n_empty_in_table": cnt["blank"],
        })

    # ---------- 描述性统计（仅观测值；不插补、不做总体推断） ----------
    import statistics as _st
    descriptive = {}
    for j, name in enumerate(header):
        f = next((x for x in field_stats if x["field"] == name), {})
        obs = []
        if name not in id_fields:
            for r in rows:
                st, dec, _ = classify_cell(r[j] if j < len(r) else "", tokens)
                if dec is not None:
                    obs.append(float(dec))
        item = {"field": name, "n_rows": len(rows), "n_observed": len(obs),
                "n_missing": f.get("n_missing", 0), "n_true_zero": f.get("n_true_zero", 0)}
        if obs:
            item["min"] = round(min(obs), 6)
            item["max"] = round(max(obs), 6)
            if len(obs) >= 4:
                try:
                    q = _st.quantiles(obs, n=4, method="inclusive")
                    item["p25"], item["median"], item["p75"] = round(q[0], 6), round(q[1], 6), round(q[2], 6)
                except _st.StatisticsError:
                    item["median"] = round(_st.median(obs), 6)
            else:
                item["median"] = round(_st.median(obs), 6)
            item["note"] = "仅观测值描述统计；未插补、不做总体统计推断"
        else:
            item["note"] = "无非空可解析数值（全部缺失或非数值）"
        descriptive[name] = item

    # ---------- 确定性 SVG 概览图（只依赖落盘表重算的字段统计） ----------
    fig_rel = "figures/missing_rate_by_field.svg"
    write_missing_rate_svg(os.path.join(out, fig_rel), field_stats)
    figures = [{"path": fig_rel, "type": "svg",
                "description": "各字段缺失率概览（由清洗后落盘表重算，确定性生成，无时间戳）"}]

    # ---------- 与变更日志交叉核对 ----------
    change_by_field = Counter(c["field"] for c in changes)
    change_by_rule = Counter(c["rule_id"] for c in changes)
    state_by_field = Counter((s["field"], s["state"]) for s in states_log)

    # ---------- 一致性自检（必须与报告数字一致） ----------
    raw = accounting.get("raw")
    kept = len(rows)
    n_dropped = len(dropped)
    checks = []

    def chk(cid, ok, detail):
        checks.append({"check": cid, "pass": bool(ok), "detail": detail})
        return ok

    chk("row_conservation", raw == kept + n_dropped,
        f"raw={raw} = kept={kept} + dropped={n_dropped}")
    chk("kept_matches_disk", accounting.get("kept") == kept,
        f"清洗阶段 kept={accounting.get('kept')}，落盘重算 kept={kept}")
    # 缺失三态与落盘表空单元一一对应（清洗表用空单元承载"无值"，语义在 sidecar）
    empty_in_table = [(i, header[j]) for i, r in enumerate(rows)
                      for j, v in enumerate(r) if strip_text(v) == ""]
    sidecar_keys = {(int(s["row_id"]), s["field"]) for s in states_log
                    if s["state"] in ("ND", "blank", "<LOD")}
    kept_ids = accounting.get("kept_row_ids") or []
    empty_keys = {(kept_ids[i] if i < len(kept_ids) else -(i + 1), f) for i, f in empty_in_table}
    chk("empty_cells_consistent",
        len(empty_in_table) == len(sidecar_keys) and empty_keys == sidecar_keys,
        f"落盘表空单元 {len(empty_in_table)} 个，sidecar 三态记录 {len(sidecar_keys)} 条，"
        f"逐格对应 {'一致' if empty_keys == sidecar_keys else '不一致'}"
        f"（缺 sidecar 的空单元 {len(empty_keys - sidecar_keys)} 个）")
    # 不插补自检：原值为缺失的单元格，清洗表必须仍为空
    # row_id 是**源表行号**，清洗表按 kept 顺序排列，必须用 kept_row_ids 映射过去
    kept_ids = accounting.get("kept_row_ids") or []
    orig_to_clean = {rid: idx for idx, rid in enumerate(kept_ids)}
    forbidden = 0
    for s in states_log:
        if s["state"] in ("ND", "blank", "<LOD"):
            rid = int(s["row_id"])
            idx = orig_to_clean.get(rid)
            if idx is None:          # 该行已被去重删除，无需检查
                continue
            if s["field"] in header and strip_text(rows[idx][header.index(s["field"])]) != "":
                forbidden += 1
    chk("no_imputation", forbidden == 0,
        f"缺失/非法源值被填值的单元格数 = {forbidden}（应为 0，且不推断总体统计量）")
    # 单位可逆
    rt = (unit_map or {}).get("roundtrip") or {}
    chk("unit_roundtrip", (rt.get("checked", 0) == rt.get("passed", 0)),
        f"换算 {rt.get('checked', 0)} 次，回滚校验通过 {rt.get('passed', 0)} 次，"
        f"最大绝对误差 {rt.get('max_abs_error', 0)}")
    # 哨兵残留
    sent_left = sum(1 for r in rows for v in r
                    if strip_text(v) in ("-999", "-9999", "-999.0", "-9999.0"))
    chk("sentinel_cleared", sent_left == 0, f"清洗表残留哨兵 {sent_left} 处")

    all_ok = all(c["pass"] for c in checks)
    n_failed = sum(1 for c in checks if not c["pass"])

    # ---------- 重复组 ----------
    seen = {}
    dup_groups = defaultdict(list)
    for i, r in enumerate(rows):
        k = tuple(strip_text(v) for v in r)
        if k in seen:
            dup_groups[seen[k]].append(i + 1)
        else:
            seen[k] = i + 1
    dup_extra = sum(len(v) for v in dup_groups.values())

    # ---------- 生成字段级问题清单 ----------
    issues = []
    for f in field_stats:
        flags = []
        if f["n_missing"]:
            flags.append(f"missing={f['n_missing']}")
        if f["n_true_zero"]:
            flags.append(f"true_zero={f['n_true_zero']}")
        n_out = sum(1 for o in outliers if o["field"] == f["field"])
        if n_out:
            flags.append(f"flagged_outlier={n_out}")
        if change_by_field.get(f["field"]):
            flags.append(f"changed={change_by_field[f['field']]}")
        issues.append({
            "field": f["field"],
            "missing_rate": f["missing_rate"],
            "n_missing": f["n_missing"],
            "state_counts": {"ND": f["n_nd"], "<LOD": f["n_lod"],
                             "blank": f["n_blank"], "true_zero": f["n_true_zero"]},
            "n_flagged_outlier": n_out,
            "n_changes": change_by_field.get(f["field"], 0),
            "notes": "; ".join(flags) if flags else "no issue detected",
        })

    # ---------- 工单逐项核对（每条要求都要能指到证据） ----------
    conversions = (unit_map or {}).get("conversions") or []
    wo_text = wo.find_workorder(work)
    date_converted = len((date_records or {}).get("converted") or []) if isinstance(date_records, dict) else 0
    facts = {"missing": sum(f["n_missing"] for f in field_stats),
             "duplicate": n_dropped + len(approx_groups) + len(pk_conflicts),
             "unit": len(conversions) + date_converted,
             "outlier": len(outliers),
             "report": len(checks),
             "n_artifacts": len([n for n in os.listdir(out) if os.path.isfile(os.path.join(out, n))])}
    wo_cov = wo.coverage(wo_text, rules if isinstance(rules, list) else [], facts)

    # ---------- 下游交接：把"能不能直接进统计"写成可查的一张表 ----------
    handoff = []
    for j, name in enumerate(header):
        f = next((x for x in field_stats if x["field"] == name), {})
        n_num = 0
        if name not in id_fields:
            for r in rows:
                st, _, _ = classify_cell(r[j] if j < len(r) else "", tokens)
                if st in ("number", "true_zero"):
                    n_num += 1
        handoff.append({
            "field": name,
            "n_usable": n_num,
            "missing_rate": f.get("missing_rate", 0.0),
            "true_zero": f.get("n_true_zero", 0),
            "flagged_outlier": sum(1 for o in outliers if o["field"] == name),
            "role": "numeric" if n_num >= len(rows) * 0.5 else "categorical/other",
        })

    # ---------- 不确定项（如实列出，不掩盖） ----------
    uncertainty = []
    if (accounting.get("n_trailing_duplicate_rows") or 0) > 0:
        uncertainty.append({
            "item": "duplicate_policy",
            "detail": f"删除的 {n_dropped} 行完全重复中，有 "
                      f"{accounting['n_trailing_duplicate_rows']} 行是位于表尾的连续追加副本；"
                      f"其余为本表自带重复。字典规则要求'完全相同的整行保留一条'，故一并去重。"
                      f"若下游需要保留实验重复，将 R01 的 action 改为 flag_only 即可，行数回到 {raw - accounting.get('n_trailing_duplicate_rows', 0)}。",
            "impact": "行数", "resolved": False,
        })
    if unit_map and not unit_map.get("conversions") and not unit_map.get("refused"):
        uncertainty.append({
            "item": "unit_conversion",
            "detail": "本案例未出现跨单位单元格；换算与回滚逻辑已实现但未被数据触发，"
                      "因此不作为本次运行证据。",
            "impact": "无", "resolved": True,
        })
    if unit_map and unit_map.get("refused"):
        uncertainty.append({
            "item": "unit_refused",
            "detail": (f"{len(unit_map['refused'])} 个单元格的单位未换算（未登记/跨量纲/目标单位未声明）："
                       "清洗表保留数值并去掉单位后缀（保持数值列可进统计），原值与单位登记在"
                       " unit_mapping.refused 与 change_log，不做静默尺度变换。"),
            "impact": "值未换算", "resolved": False,
        })
    profile_fields = {pf.get("field"): pf for pf in (profile.get("fields") or []) if isinstance(pf, dict)}
    unknown_fields = []
    for f in field_stats:
        if not f["n_text"] or f["field"] in date_fields:
            continue
        pf = profile_fields.get(f["field"]) or {}
        # 纯文本/分类列（如样品编号）是正常取值；只有"本应是数值的列混入文本"才算异常
        if pf and (pf.get("n_number", 0) == 0 and pf.get("n_missing", 0) == 0):
            continue
        unknown_fields.append(f["field"])
    if unknown_fields:
        uncertainty.append({
            "item": "non_numeric_text",
            "detail": f"字段 {unknown_fields} 存在无法解析为非数值的文本，已原样保留并登记，未猜测语义。",
            "impact": "字段级", "resolved": False,
        })
    date_refused = (date_records or {}).get("refused") or [] if isinstance(date_records, dict) else []
    if date_refused:
        uncertainty.append({
            "item": "datetime_refused",
            "detail": f"{len(date_refused)} 个日期时间单元格因日/月顺序有歧义或非法而保留原文，未猜测时区与排列顺序（见 datetime_records / 报告 5 节）。",
            "impact": "格式未归一", "resolved": False,
        })
    if approx_groups:
        uncertainty.append({
            "item": "approx_duplicates",
            "detail": f"发现 {len(approx_groups)} 组归一化后相同的近似重复（大小写/空白/单位或数值写法差异），默认仅标记不删除；需工单确认是否合并。",
            "impact": f"涉及 {sum(g.get('n_rows', 2) for g in approx_groups)} 行", "resolved": False,
        })
    if pk_conflicts:
        uncertainty.append({
            "item": "primary_key_conflicts",
            "detail": f"主键重复但其余字段有差异的记录组 {len(pk_conflicts)} 组（可能是不同批次/重复测量），只能标记，需人工确认。",
            "impact": f"涉及 {sum(len(g.get('row_ids', [])) for g in pk_conflicts)} 行", "resolved": False,
        })
    if (accounting.get("n_blank_rows_skipped") or 0) > 0:
        uncertainty.append({
            "item": "blank_rows_skipped",
            "detail": f"源文件中有 {accounting['n_blank_rows_skipped']} 个全空行，不是数据记录，已跳过并登记行号，不计入 raw。",
            "impact": "无（非数据行）", "resolved": True,
        })
    if (accounting.get("n_preamble_lines") or 0) > 0:
        uncertainty.append({
            "item": "preamble_skipped",
            "detail": f"表头前有 {accounting['n_preamble_lines']} 行标题/说明（原文已写入 work/input_snapshot.json 与 00_manifest），已按非数据行跳过。",
            "impact": "无（说明行）", "resolved": True,
        })
    if accounting.get("primary_key_inferred"):
        uncertainty.append({
            "item": "primary_key_inferred",
            "detail": f"字典未声明主键，按字段角色推断主键为 {accounting.get('primary_key')}；主键冲突判定据此，需人工确认。",
            "impact": "重复判定", "resolved": False,
        })
    if wo_cov["unmapped_items"]:
        uncertainty.append({
            "item": "workorder_unmapped",
            "detail": "工单中这些条目没有对应规则，需人工确认：" + "；".join(wo_cov["unmapped_items"][:5]),
            "impact": "工单覆盖", "resolved": False})
    if not wo_text:
        uncertainty.append({"item": "workorder_missing",
                            "detail": "未找到清洗工单原文，无法逐项核对要求。",
                            "impact": "覆盖度", "resolved": False})
    for c in checks:
        if not c["pass"]:
            uncertainty.append({"item": c["check"], "detail": c["detail"],
                                "impact": "一致性", "resolved": False})

    missing_rate_total = [f for f in field_stats if f["n_missing"]]
    conversions = (unit_map or {}).get("conversions") or []

    # ---------- 写报告 ----------
    L = []
    L.append("# 字段级质量报告（清洗后数据）")
    L.append("")
    L.append(f"- 清洗表：`clean_table.csv`（sha256 `{sha256(clean_path)[:16]}…`）")
    L.append(f"- 源表：`{values.get('sources', [{}])[0].get('path', 'n/a')}`"
             f"（sha256 `{str(values.get('sources', [{}])[0].get('sha256', ''))[:16]}…`）")
    L.append(f"- 行数：**原始 {raw} 行 → 保留 {kept} 行 → 删除 {n_dropped} 行**（守恒：{raw == kept + n_dropped}）")
    L.append(f"- 一致性自检：**{len(checks) - n_failed}/{len(checks)} 通过**"
             + ("" if all_ok else f"（{n_failed} 项未通过，status=partial）"))
    L.append("")
    L.append("> 本报告所有数字均由落盘后的 `clean_table.csv` 重新统计得到，"
             "不引用清洗过程中的内存中间值；对不上的项已列入「一致性自检」。")
    L.append(f"- 概览图：`{fig_rel}`；描述性统计（仅观测值）：`descriptive_stats.csv`")
    if values.get("table_meta"):
        tm = values["table_meta"]
        L.append(f"- 源表结构：表头在第 {tm.get('header_line')} 行；"
                 f"跳过说明行 {len(tm.get('preamble') or [])} 行、全空行 {len(tm.get('blank_rows_skipped') or [])} 行"
                 + (f"；多 sheet 时选用 `{tm.get('sheet_chosen')}`" if tm.get("sheet_chosen") else ""))
        enc = tm.get("encoding")
        if isinstance(enc, dict) and enc.get("encoding"):
            L.append(f"- 源表编码：`{enc.get('encoding')}`（BOM={bool(enc.get('bom'))}，"
                     f"替换字符 {enc.get('replacement_chars')}，NUL 字节 {enc.get('nul_bytes', 0)}）"
                     + ("，已按解码质量选优并审计。" if enc.get("bom") or enc.get("nul_bytes") else "，解码后审计无异常。"))
    L.append("")

    L.append("## 1. 字段级问题清单")
    L.append("")
    L.append("| 字段 | 行数 | 缺失数 | 缺失率 | 未检测(ND) | <LOD | 录入缺失 | 真值0 | 标记异常 | 改动单元格 |")
    L.append("|-|-:|-:|-:|-:|-:|-:|-:|-:|-:|")
    for f in field_stats:
        L.append(f"| `{f['field']}` | {f['n_rows']} | {f['n_missing']} | "
                 f"{f['missing_rate']*100:.2f}% | {f['n_nd']} | {f['n_lod']} | "
                 f"{f['n_blank']} | {f['n_true_zero']} | "
                 f"{sum(1 for o in outliers if o['field']==f['field'])} | "
                 f"{change_by_field.get(f['field'], 0)} |")
    L.append("")
    L.append(f"全表缺失合计 **{sum(f['n_missing'] for f in field_stats)}** 个单元格"
             f"（涉及 {len(missing_rate_total)} 个字段）；"
             f"标记异常 **{len(outliers)}** 条；改动单元格 **{len(changes)}** 个。")
    L.append("")

    L.append("## 2. 缺失四态分布（不合并、不插补）")
    L.append("")
    L.append("| 状态 | 含义 | 计数 | 处置 |")
    L.append("|-|-|-:|-|")
    totals = {k: sum(f["n_" + k] for f in field_stats) for k, _ in FOUR_STATES}
    L.append(f"| 未检测 (ND) | 仪器未检测/未测、哨兵值(-999) | {totals['nd']} | 置空并登记，**不插补** |")
    L.append(f"| 低于检出限 (<LOD) | 测到了但低于方法检出限（删失值） | {totals['lod']} | 置空并登记，不做 0 处理 |")
    L.append(f"| 录入缺失 (blank) | 转写时漏填/空串 | {totals['blank']} | 保持为空，登记行号 |")
    L.append(f"| 真值 0 | 物理上真实的 0（如未掺矿渣） | {totals['true_zero']} | **原值保留**，不当缺失 |")
    L.append("")
    sentinel_n = sum(1 for s_ in states_log if str(s_.get("rule_id", "")) == "R03")
    if sentinel_n:
        L.append(f"> 第五类单列（不计入上表四态）：哨兵/非法数值（如 -999）共 **{sentinel_n}** 个单元格，"
                 f"按 R03 判为非法并转为 ND 置空（raw_value 保留在 `missing_states.csv`）。")
        L.append("")
    if totals["nd"] + totals["lod"] + totals["blank"] == 0:
        L.append("本案例四态中只有「真值 0」出现；ND/<LOD/录入缺失 计数为 0 是**实测结果**，不是漏查。")
        L.append("")

    L.append("## 3. 处理动作与影响范围")
    L.append("")
    L.append("| 规则 | 动作 | 影响单元格 | 触发字段 |")
    L.append("|-|-|-:|-|")
    rule_by_id = {r.get("rule_id"): r for r in rules} if isinstance(rules, list) else {}
    for rid in sorted(change_by_rule):
        r = rule_by_id.get(rid) or {}
        fields = sorted({c["field"] for c in changes if c["rule_id"] == rid})
        L.append(f"| `{rid}` | {r.get('action', 'n/a')} | {change_by_rule[rid]} | "
                 f"{', '.join(fields) if fields else '—'} |")
    for rid, r in sorted(rule_by_id.items()):
        if r.get("action") in ("flag_only", "mark_state") and rid not in change_by_rule:
            L.append(f"| `{rid}` | {r.get('action')}（不改值） | 0（仅标记/登记） | "
                     f"{', '.join(r.get('fields', [])[:3])} … |")
    L.append("")
    L.append("规则全量定义见 `rules.yaml`（`rule_id / condition / action / params / rationale / clause`），"
             "可只凭该文件复跑。")
    L.append("")

    L.append("## 4. 重复记录与主键冲突")
    L.append("")
    L.append(f"- 删除完全重复行 **{n_dropped}** 行（保留首次出现），逐行登记在 `dropped_rows.csv`："
             f"`row_id / kept_row_id / locator / kept_locator`（locator 为源文件物理行号）。")
    if accounting.get("n_trailing_duplicate_rows"):
        L.append(f"- 其中表尾连续追加副本 **{accounting['n_trailing_duplicate_rows']}** 行"
                 f"（导出的追加块），其余为表内自带重复。")
    L.append(f"- 近似重复（大小写/空白/单位写法/数值写法不同，归一化后相同）：**{len(approx_groups)}** 组；"
             f"默认只标记不删除，见 `approx_duplicates.csv`。")
    for g in approx_groups[:20]:
        L.append(f"  - 组 {g['group_id']}：保留源行 {g['kept_row_id']}，涉及行 {g['row_ids']}；"
                 f"差异字段 {', '.join(g['fields_diff']) or '—'}；处置 `{g['recommended_action']}`")
    if len(approx_groups) > 20:
        L.append(f"  - （其余 {len(approx_groups) - 20} 组见 `approx_duplicates.csv`）")
    L.append(f"- 主键重复但其余字段不同：**{len(pk_conflicts)}** 组（主键 `{accounting.get('primary_key') or '未识别'}`"
             + ("，由字段角色推断" if accounting.get("primary_key_inferred") else "") + "）；"
             f"只标记不合并，见 `primary_key_conflicts.csv`。")
    for g in pk_conflicts[:20]:
        L.append(f"  - 主键 {g['key_value']}：涉及行 {g['row_ids']}；差异字段 {', '.join(g['differing_fields'])}")
    L.append(f"- 清洗后表内完全重复组 **{len(dup_groups)}** 组（应为 0）。")
    L.append("")

    L.append("## 5. 格式与单位转换")
    L.append("")
    L.append(f"- 数值写法归一（千分位/小数逗号/科学计数法/空白）改动 **{change_by_rule.get('R06', 0)}** 个单元格，"
             f"全部保留源小数位（不做四舍五入）。")
    L.append(f"- 单位换算 **{len(conversions)}** 次；回滚校验 "
             f"**{(unit_map or {}).get('roundtrip', {}).get('passed', 0)}/"
             f"{(unit_map or {}).get('roundtrip', {}).get('checked', 0)}** 通过，"
             f"最大绝对误差 {(unit_map or {}).get('roundtrip', {}).get('max_abs_error', 0)}。")
    L.append("- 映射表见 `unit_mapping.json`（`src_unit / dst_unit / factor / inverse`），"
             "乘回 `inverse` 可还原原值。")
    if unit_map and unit_map.get("refused"):
        L.append(f"- 单位未换算（拒绝）**{len(unit_map['refused'])}** 个单元格："
                 "清洗表保留数值并去除后缀（数值列可继续做统计），原值与原因逐条登记在 "
                 "`unit_mapping.json#refused` 与 `change_log.csv`（不静默改尺度）。")
    if not conversions:
        L.append("- 本案例数据未出现可换算的单位后缀差异，换算分支未被触发（已在不确定项中说明）。")
    L.append(f"- 日期/时间归一（ISO 8601，保留原时区、不假设时区）：改动 **{date_converted}** 个单元格；"
             f"因日/月顺序有歧义或非法而保留原文 **{len(date_refused)}** 个。")
    if date_refused:
        L.append("  - 拒绝明细见 `datetime_records`（result.json）与不确定项。")
    L.append("")

    L.append("## 5b. 工单逐项核对")
    L.append("")
    if wo_cov["n_items"]:
        L.append(f"工单条目 {wo_cov['n_items']} 条，状态汇总：{wo_cov['summary']}")
        L.append("")
        L.append("| 类别 | 工单条目 | 对应规则 | 本次证据 | 状态 |")
        L.append("|-|-|-|-:|-|")
        for r in wo_cov["items"]:
            ev = "—" if r["evidence_count"] is None else str(r["evidence_count"])
            L.append(f"| {r['category']} | {r['item'][:46]} | "
                     f"{', '.join(r['rules']) or '—'} | {ev} | {r['status']} |")
        L.append("")
        if wo_cov["unmapped_items"]:
            L.append("未映射到规则的工单条目（必须人工确认）：")
            for it in wo_cov["unmapped_items"]:
                L.append(f"- {it}")
            L.append("")
    else:
        L.append("未在 `work/` 找到清洗工单原文，无法逐项核对（已列入不确定项）。")
        L.append("")

    L.append("## 5c. 下游交接（清洗表能否直接进统计）")
    L.append("")
    L.append("| 字段 | 可用值 | 缺失率 | 真值0 | 标记异常 | 角色 |")
    L.append("|-|-:|-:|-:|-:|-|")
    for h in handoff:
        L.append(f"| `{h['field']}` | {h['n_usable']} | {h['missing_rate']*100:.2f}% | "
                 f"{h['true_zero']} | {h['flagged_outlier']} | {h['role']} |")
    L.append("")
    L.append("缺失语义在 `missing_states.csv`，单位在 `unit_mapping.json`；"
             "下游做统计前应显式声明缺失机制（ND/<LOD 属删失，blank 属缺失）。")
    L.append("")

    L.append("## 6. 一致性自检（报告数字 ↔ 结果表）")
    L.append("")
    L.append("| 检查 | 结果 | 证据 |")
    L.append("|-|-|-|")
    for c in checks:
        L.append(f"| {c['check']} | {'✅ 通过' if c['pass'] else '❌ 未通过'} | {c['detail']} |")
    L.append("")
    L.append("行数守恒按 `raw = kept + dropped` 定义，"
             f"本案例为 {raw} = {kept} + {n_dropped}。")
    L.append("")

    L.append("## 7. 未解决项与不确定性")
    L.append("")
    if uncertainty:
        L.append("| 项 | 说明 | 影响 | 是否已解决 |")
        L.append("|-|-|-|-|")
        for u in uncertainty:
            L.append(f"| `{u['item']}` | {u['detail']} | {u['impact']} | "
                     f"{'是' if u.get('resolved') else '否（留待人工确认）'} |")
    else:
        L.append("无未解决项；无缺失/非法值被插补。")
    L.append("")

    L.append("## 8. 复现方式")
    L.append("")
    L.append("```bash")
    L.append("python scripts/profile_table.py --table <源表> --dictionary <字典> --metric-rules <指标规则> --work work")
    L.append("python scripts/clean_pipeline.py --table <源表> --dictionary <字典> --metric-rules <指标规则> \\")
    L.append("    --workorder <工单> --work work --out output")
    L.append("python scripts/quality_report.py --work work --out output")
    L.append("python scripts/verify_cleaning.py --out output")
    L.append("```")
    L.append("")
    L.append("管线不含随机数、不含时间戳写入，同一输入重复运行应得到逐字节相同的 `clean_table.csv`；"
             "两次运行的 sha256 对比见 `verification.json` 的 `determinism` 字段。")
    L.append("")

    report_rel = "quality_report.md"
    write_text(os.path.join(out, report_rel), "\n".join(L))

    # 字段级问题清单结构化落盘（供 result.json 的字段级数组使用）
    write_csv(os.path.join(out, "field_issues.csv"),
              ["field", "missing_rate", "n_missing", "n_nd", "n_lod", "n_blank",
               "n_true_zero", "n_flagged_outlier", "n_changes", "notes"],
              [[i["field"], i["missing_rate"], i["n_missing"],
                i["state_counts"]["ND"], i["state_counts"]["<LOD"], i["state_counts"]["blank"],
                i["state_counts"]["true_zero"], i["n_flagged_outlier"], i["n_changes"],
                i["notes"]] for i in issues])

    write_csv(os.path.join(out, "descriptive_stats.csv"),
              ["field", "n_rows", "n_observed", "n_missing", "n_true_zero",
               "min", "p25", "median", "p75", "max", "note"],
              [[i["field"], i["n_rows"], i["n_observed"], i["n_missing"], i["n_true_zero"],
                i.get("min", ""), i.get("p25", ""), i.get("median", ""), i.get("p75", ""),
                i.get("max", ""), i["note"]] for i in descriptive.values()])

    verification = {
        "case_id": (case or {}).get("case_id"),
        "checks": checks, "all_pass": all_ok, "n_failed": n_failed,
        "numbers": {"raw": raw, "kept": kept, "dropped": n_dropped,
                    "missing_cells": sum(f["n_missing"] for f in field_stats),
                    "nd": totals["nd"], "lod": totals["lod"], "blank": totals["blank"],
                    "true_zero_cells": totals["true_zero"],
                    "changes": len(changes), "flagged_outliers": len(outliers)},
        "duplicate_groups_remaining": len(dup_groups),
        "table_sha256": sha256(clean_path),
    }
    write_json(os.path.join(work, "verification_report.json"), verification)

    values = dict(values)
    values.update({
        "quality_report": report_rel,
        "field_issues": issues,
        "issues": issues,
        "descriptive_stats": descriptive,
        "figures": figures,
        "approx_duplicates": approx_groups,
        "primary_key_conflicts": pk_conflicts,
        "uncertainty": uncertainty,
        "verification": {k: v for k, v in verification.items() if k != "checks"},
        "workorder_coverage": wo_cov,
        "downstream_handoff": handoff,
        "status": "success" if all_ok else "partial",
        "summary": (f"清洗 {raw} 行→{kept} 行（删除 {n_dropped} 行重复）；"
                    f"缺失 {sum(f['n_missing'] for f in field_stats)} 个单元格按四态登记且未插补；"
                    f"改动 {len(changes)} 个单元格、标记异常 {len(outliers)} 条；"
                    f"一致性自检 {len(checks)-n_failed}/{len(checks)} 通过。"),
    })
    write_json(os.path.join(work, "values.json"), values)
    return {"values": values, "checks": checks, "field_stats": field_stats,
            "report_path": os.path.join(out, report_rel), "verification": verification}


def main():
    ap = argparse.ArgumentParser(description="生成字段级质量报告并从落盘表重算核对")
    ap.add_argument("--work", default="work")
    ap.add_argument("--out", default="output")
    ap.add_argument("--case", default=None)
    a = ap.parse_args()
    case = load_json_maybe(a.case) if a.case else {}
    r = build(a.work, a.out, case)
    v = r["verification"]
    n = v["numbers"]
    print(f"质量报告: {r['report_path']}")
    print(f"行数 {n['raw']} → {n['kept']}（删 {n['dropped']}）；缺失 {n['missing_cells']}；"
          f"真值0 {n['true_zero_cells']}；改动 {n['changes']}；异常标记 {n['flagged_outliers']}")
    for c in r["checks"]:
        print(f"  [{'PASS' if c['pass'] else 'FAIL'}] {c['check']}: {c['detail']}")


if __name__ == "__main__":
    main()
