#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""按字典 + 指标规则 + 清洗工单执行清洗，并把每一步都记成可回查的记录。

关键约束（来自题面 revision2 与工单）
------------------------------------
* **不插补**：缺失/非法源值只转成"空 + 状态"，绝不填均值/中位数/前值。
* **不推断总体统计量**：脚本只做逐单元格与逐行的处置，不做参数估计。
* **每条改动可回查**：old → new + rule_id + 源文件行号（locator）。
* **行数守恒**：raw = kept + dropped，逐行给出删除依据。

用法
----
    python scripts/clean_pipeline.py --table /input/Table_3.csv \
        --dictionary /input/data_dictionary.json --metric-rules /input/metric_rules.yaml \
        --workorder /input/workorder.md --work /app/work --out /app/output
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import re
import statistics
import sys
from collections import Counter
from decimal import Decimal

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cleanlib import (classify_cell, fmt_number, read_table, robust_stats,  # noqa: E402
                      sha256, strip_text, unit_convert, write_csv, write_json, write_text)
from profile_table import (collect_bounds, collect_tokens, collect_units,  # noqa: E402
                          load_json_maybe, load_yaml_maybe)

RULES_DOC = """# 清洗规则（外置，可只凭本文件复跑）
# 字段：rule_id / fields / condition / action / params / rationale / clause
# clause 对应清洗工单任务项；source 标明规则来自字典、指标规则还是默认处置。
"""


def _rule(rid, fields, condition, action, params, rationale, clause, source):
    return {"rule_id": rid, "fields": fields, "condition": condition, "action": action,
            "params": params, "rationale": rationale, "clause": clause, "source": source}


def resolve_field_meta(header, units, bounds, tokens, rows, sample=200):
    """把字典/指标规则里的字段名对齐到实际表头（大小写/下划线/空格不敏感），
    并判定字段是否为数值字段（抽样解析率 ≥ 0.5）。字段对不上要留痕，不猜。"""
    def norm(s):
        return re.sub(r"[^a-z0-9\u4e00-\u9fff]", "", strip_text(s).casefold())

    def lookup(mapping, name):
        if name in mapping:
            return mapping[name], "exact"
        n = norm(name)
        for k, v in mapping.items():
            if norm(k) == n:
                return v, "normalized"
        for k, v in mapping.items():
            if n and (n in norm(k) or norm(k) in n):
                return v, "fuzzy"
        return None, "missing"

    meta = {}
    for j, name in enumerate(header):
        unit, u_src = lookup(units, name)
        b, b_src = lookup({k: v for k, v in bounds.items()}, name)
        vals = 0
        nonblank = 0
        for r in rows[:sample]:
            raw = r[j] if j < len(r) else ""
            if strip_text(raw) == "":
                continue
            nonblank += 1
            st, dec, _ = classify_cell(raw, tokens)
            if dec is not None:
                vals += 1
        meta[name] = {"unit": unit, "bounds": b,
                      "unit_source": u_src, "bounds_source": b_src,
                      "numeric": nonblank > 0 and vals / nonblank >= 0.5,
                      "parse_rate": round(vals / nonblank, 4) if nonblank else 0.0}
    return meta


def derive_rules(header, field_meta, workorder_text="", dup_policy="drop_exact"):
    """把"字典 + 指标规则 + 工单"翻译成一条条可执行、可复跑的规则。"""
    numeric_fields = [h for h in header if field_meta.get(h, {}).get("numeric")]
    rules = [
        _rule("R01", ["*"], "整行逐字段完全相同（仅归一首尾/连续空白后比较）",
              ("drop_row" if dup_policy == "drop_exact" else "flag_only"),
              {"keep": "first", "key": "normalized_row", "policy": dup_policy},
              "重复导出属于转写副本，保留首次出现并登记被删行号（工单 W2）",
              "W2", "dictionary/duplicate_primary_key"),
        _rule("R02", ["*"], "单元格含首尾空白、全角空格或内部连续空白",
              "normalize_text", {"strip": True, "collapse": True, "nfkc": True},
              "空白污染会让同一取值被当成两个类别，也会让数值解析失败（工单 W1/W3）",
              "W1", "default"),
        _rule("R03", numeric_fields, "取值命中哨兵 token（如 -999/-9999）或数值等于哨兵",
              "set_missing", {"state": "ND", "impute": False, "write": ""},
              "哨兵不在物理可行域内，判为未检测(ND)；按工单要求不插补（工单 W1）",
              "W1", "dictionary/qc_rules"),
        _rule("R04", numeric_fields, "取值命中未检测 token（ND / 未检测 / not detected）",
              "set_missing", {"state": "ND", "impute": False, "write": ""},
              "'未检测'与'真值 0'语义不同，必须分开记录（工单 W1）",
              "W1", "metric_rules/fault_tokens"),
        _rule("R05", numeric_fields, "取值命中低于检出限 token（<LOD / 低于检出限）",
              "set_missing", {"state": "<LOD", "impute": False, "write": ""},
              "低于检出限是删失值，不是 0 也不是缺失，单列状态（工单 W1）",
              "W1", "metric_rules/fault_tokens"),
        _rule("R06", numeric_fields, "数值写法不唯一（千分位/小数逗号/科学计数法/单位后缀）",
              "canonicalize_number",
              {"plain_decimal": True, "keep_source_decimals": True, "scientific_out": False},
              "统一写法但保留源小数位，避免下游把 '1,234' 读成文本或丢精度（工单 W3）",
              "W3", "metric_rules/precision"),
        _rule("R07", numeric_fields, "单元格带单位后缀且与字典/指标规则声明的单位不同",
              "convert_unit", {"reversible": True, "factor_table": "unit_mapping.json"},
              "单位换算必须留可逆映射并做回滚校验；系数未登记则拒绝换算（工单 W3）",
              "W3", "dictionary/units"),
        _rule("R08", numeric_fields, "取值超出字典物理上下限",
              "flag_only", {"reason": "out_of_physical_bounds", "delete": False, "cap": False},
              "越界可能是真实高值也可能是加样失误，只标记不删除不改值（工单 W4）",
              "W4", "dictionary/physical_bounds"),
        _rule("R09", numeric_fields, "稳健 z 分数绝对值 > 3.5（中位数/MAD 尺度）",
              "flag_only", {"reason": "robust_outlier", "threshold": 3.5, "delete": False},
              "分布诊断只用于标记异常，处置需人工/工单确认（工单 W4）",
              "W4", "default"),
        _rule("R10", numeric_fields, "取值为数值 0 且该字段允许 0（物理下限 ≤ 0）",
              "mark_state", {"state": "true_zero", "write": "unchanged"},
              "真值 0 是有效观测，不得当作缺失处理（工单 W1）",
              "W1", "dictionary/physical_bounds"),
        _rule("R11", numeric_fields, "单元格为空串或空白 token（录入缺失）",
              "mark_state", {"state": "blank", "write": "unchanged", "impute": False},
              "'录入缺失'与'未检测''真值 0'是三件事，只登记状态不填值（工单 W1）",
              "W1", "dictionary/qc_rules"),
    ]
    if workorder_text:
        for r in rules:
            r["workorder_mentions_clause"] = r["clause"] in workorder_text
    return rules


def _rules_to_yaml(rules: list[dict]) -> str:
    """不依赖 pyyaml 写规则文件（保证容器里没有 yaml 也能产出可读配置）。"""
    lines = [RULES_DOC, "rules:"]
    for r in rules:
        lines.append(f"  - rule_id: {r['rule_id']}")
        lines.append(f"    fields: {json.dumps(r['fields'], ensure_ascii=False)}")
        lines.append(f"    condition: {json.dumps(r['condition'], ensure_ascii=False)}")
        lines.append(f"    action: {r['action']}")
        lines.append(f"    params: {json.dumps(r['params'], ensure_ascii=False)}")
        lines.append(f"    rationale: {json.dumps(r['rationale'], ensure_ascii=False)}")
        lines.append(f"    clause: {r['clause']}")
        lines.append(f"    source: {json.dumps(r['source'], ensure_ascii=False)}")
    return "\n".join(lines) + "\n"


def run(table_path, work, out, dictionary_path=None, metric_rules_path=None,
        workorder_path=None, rules_in=None, csv_name="clean_table.csv",
        dup_policy="drop_exact"):
    dictionary = load_json_maybe(dictionary_path)
    metric_rules = load_yaml_maybe(metric_rules_path)
    workorder_text = ""
    if workorder_path and os.path.isfile(workorder_path):
        workorder_text = open(workorder_path, encoding="utf-8", errors="replace").read()

    ds = read_table(table_path)
    header, header_renames = [], []
    _seen = {}
    for h in ds["header"]:
        name = strip_text(h) or "unnamed"
        if name in _seen:                      # 表头重复：按位置加后缀，并留痕（不静默合并）
            _seen[name] += 1
            new = f"{name}_{_seen[name]}"
            header_renames.append({"original": name, "renamed_to": new})
            header.append(new)
        else:
            _seen[name] = 1
            header.append(name)
    rows = ds["rows"]
    src_name = os.path.basename(table_path)
    tokens = collect_tokens(metric_rules)
    bounds = collect_bounds(dictionary, metric_rules)
    units = collect_units(dictionary, metric_rules)
    field_meta = resolve_field_meta(header, units, bounds, tokens, rows)
    rules = derive_rules(header, field_meta, workorder_text, dup_policy)

    # ---------------- R01 去重（在原始值上判定，避免清洗后"造出"重复） ----------------
    def row_key(r):
        return tuple(strip_text(v) for v in r)

    seen: dict[tuple, int] = {}
    kept_idx, dropped, duplicate_flags = [], [], []
    for i, r in enumerate(rows):
        k = row_key(r)
        if k in seen:
            rec = {"row_id": i + 1, "kept_row_id": seen[k] + 1,
                   "locator": f"{src_name}#L{i + 2}",
                   "kept_locator": f"{src_name}#L{seen[k] + 2}",
                   "reason": "duplicate_exact_row", "rule_id": "R01"}
            if dup_policy == "drop_exact":
                dropped.append(rec)
            else:                      # flag_only：保留原样，只登记（工单要求保留实验重复时用）
                duplicate_flags.append(rec)
                kept_idx.append(i)
        else:
            seen[k] = i
            kept_idx.append(i)
    # 表尾连续追加副本：用于如实描述"追加导出"现象（纯事实统计，不做处置）
    n_tail_dup = 0
    for d in sorted(dropped, key=lambda x: -x["row_id"]):
        if d["row_id"] == len(rows) - n_tail_dup:
            n_tail_dup += 1
        else:
            break

    # ---------------- 逐单元格清洗 ----------------
    # 异常判据要与分布匹配：科研表格常见右偏、零膨胀（如矿渣掺量 45% 为 0），
    # 均值±3σ 或单纯稳健 z 会把整条长尾判成异常。这里用非参数 Tukey 远端点
    # （Q1-3IQR / Q3+3IQR）标"远外点"，配合字典物理上下限做硬越界标记，
    # 两者都只标记不改值（工单 W4）。
    numeric_stats = {}
    for j, name in enumerate(header):
        vals = []
        for i in kept_idx:
            st, dec, _ = classify_cell(rows[i][j] if j < len(rows[i]) else "", tokens)
            if dec is not None:
                vals.append(float(dec))
        stt = robust_stats(vals)
        fences = None
        if len(vals) >= 8:
            try:
                q = statistics.quantiles(vals, n=4, method="inclusive")
                q1, q3 = q[0], q[2]
                iqr = q3 - q1
                if iqr > 0:
                    fences = [q1 - 3 * iqr, q3 + 3 * iqr]
                    stt.update({"q1": q1, "q3": q3, "iqr": iqr, "fences": fences})
            except statistics.StatisticsError:
                fences = None
        zeros = sum(1 for v in vals if v == 0)
        stt["n"] = len(vals)
        stt["n_zero"] = zeros
        stt["zero_share"] = round(zeros / len(vals), 4) if vals else 0.0
        stt["scale_kind"] = "tukey_far_out(IQR×3)" if fences else "bounds_only"
        numeric_stats[name] = stt

    changes, states, outliers = [], [], []
    zero_counts: dict[str, int] = {}
    clean_rows = []
    unit_records = {"conversions": [], "roundtrip": {"checked": 0, "passed": 0, "max_abs_error": 0.0},
                    "refused": [], "unchanged_units": sorted({u for u in units.values() if u})}

    for i in kept_idx:
        src = rows[i]
        new_row = []
        for j, name in enumerate(header):
            raw = src[j] if j < len(src) else ""
            loc = f"{src_name}#L{i + 2}#{name}"
            st, dec, info = classify_cell(raw, tokens)
            fmeta = field_meta.get(name) or {}
            target_unit = fmeta.get("unit")
            src_unit = info.get("unit")

            if st in ("sentinel", "blank", "nd", "lod"):
                state = {"sentinel": "ND", "blank": "blank", "nd": "ND", "lod": "<LOD"}[st]
                new = ""
                rid = {"sentinel": "R03", "blank": "R11", "nd": "R04", "lod": "R05"}[st]
                if strip_text(raw) != "":
                    changes.append({"row_id": i + 1, "field": name, "old": raw, "new": "",
                                    "rule_id": rid, "action": "set_missing",
                                    "locator": loc, "note": f"状态={state}；未插补"})
                states.append({"row_id": i + 1, "field": name, "state": state,
                               "raw_value": raw, "kept_value": "", "rule_id": rid})
            elif st == "text":
                new = strip_text(raw)
                if new != raw:
                    changes.append({"row_id": i + 1, "field": name, "old": raw, "new": new,
                                    "rule_id": "R02", "action": "normalize_text",
                                    "locator": loc, "note": "非数值文本归一（未猜测语义）"})
                # 只有"数值字段里出现非数值文本"才是问题，才进四态记录；
                # 分类字段（编号/类别）的文本是正常取值，不登记为状态。
                if fmeta.get("numeric"):
                    states.append({"row_id": i + 1, "field": name, "state": "text",
                                   "raw_value": raw, "kept_value": new, "rule_id": "R02"})
            else:  # number / true_zero
                decimals = info.get("decimals")
                value = dec
                rid, action, note = "R06", "canonicalize_number", ""
                if src_unit and target_unit and strip_text(src_unit) != strip_text(target_unit):
                    conv, rec = unit_convert(dec, src_unit, target_unit, decimals)
                    if conv is not None:
                        back = conv * Decimal(rec["inverse"])
                        err = abs(back - dec)
                        unit_records["roundtrip"]["checked"] += 1
                        unit_records["roundtrip"]["max_abs_error"] = max(
                            unit_records["roundtrip"]["max_abs_error"], float(err))
                        if err <= (Decimal("1e-9") * max(Decimal(1), abs(dec))):
                            unit_records["roundtrip"]["passed"] += 1
                        unit_records["conversions"].append(
                            {"row_id": i + 1, "field": name, "src_unit": rec["src"],
                             "dst_unit": rec["dst"], "factor": rec["factor"],
                             "inverse": rec["inverse"], "old": fmt_number(dec, decimals),
                             "new": fmt_number(conv, decimals)})
                        value, rid, action = conv, "R07", "convert_unit"
                        note = f"{rec['src']}→{rec['dst']}（系数 {rec['factor']}，可逆）"
                    else:
                        unit_records["refused"].append(
                            {"row_id": i + 1, "field": name, "src_unit": src_unit,
                             "dst_unit": target_unit, "reason": rec.get("reason")})
                        note = "单位未登记换算，保留原值"
                new = fmt_number(value, decimals)
                if new != raw:
                    if src_unit and target_unit and strip_text(src_unit) == strip_text(target_unit):
                        note = (note or "") + f"去除单位后缀 {src_unit}（与字典声明一致）"
                    changes.append({"row_id": i + 1, "field": name, "old": raw, "new": new,
                                    "rule_id": rid, "action": action,
                                    "locator": loc, "note": note or "写法归一（保留小数位）"})
                if st == "true_zero":
                    # 真值 0 数量按字段计数即可（逐行落盘会把正常观测淹掉）；明细在 clean 表中可查
                    zero_counts[name] = zero_counts.get(name, 0) + 1
                # R08 / R09 只标记
                num = float(value) if value is not None else None
                b = fmeta.get("bounds")
                if num is not None and b and (num < b[0] or num > b[1]):
                    outliers.append({"row_id": i + 1, "field": name, "value": new,
                                     "reason": "out_of_physical_bounds", "rule_id": "R08",
                                     "bounds": b, "locator": loc})
                stt = numeric_stats.get(name) or {}
                if num is not None and stt.get("fences"):
                    lo, hi = stt["fences"]
                    if num < lo or num > hi:
                        outliers.append({"row_id": i + 1, "field": name, "value": new,
                                         "reason": "far_out_of_distribution",
                                         "criterion": stt["scale_kind"],
                                         "fence": [round(lo, 4), round(hi, 4)],
                                         "rule_id": "R09", "locator": loc})
            new_row.append(new)
        clean_rows.append(new_row)

    # ---------------- 落盘 ----------------
    os.makedirs(work, exist_ok=True)
    os.makedirs(out, exist_ok=True)
    clean_path = write_csv(os.path.join(out, csv_name), header, clean_rows)
    change_path = write_csv(os.path.join(out, "change_log.csv"),
                            ["row_id", "field", "old", "new", "rule_id", "action", "locator", "note"],
                            [[c["row_id"], c["field"], c["old"], c["new"], c["rule_id"],
                              c["action"], c["locator"], c["note"]] for c in changes])
    dropped_path = write_csv(os.path.join(out, "dropped_rows.csv"),
                             ["row_id", "kept_row_id", "locator", "kept_locator", "reason", "rule_id"],
                             [[d["row_id"], d["kept_row_id"], d["locator"], d["kept_locator"],
                               d["reason"], d["rule_id"]] for d in dropped])
    states_path = write_csv(os.path.join(out, "missing_states.csv"),
                            ["row_id", "field", "state", "raw_value", "kept_value", "rule_id"],
                            [[s["row_id"], s["field"], s["state"], s["raw_value"],
                              s["kept_value"], s["rule_id"]] for s in states])
    write_csv(os.path.join(out, "duplicate_flags.csv"),
              ["row_id", "kept_row_id", "locator", "kept_locator", "reason", "rule_id"],
              [[d["row_id"], d["kept_row_id"], d["locator"], d["kept_locator"],
                d["reason"], d["rule_id"]] for d in duplicate_flags])
    outlier_path = write_csv(os.path.join(out, "outlier_flags.csv"),
                             ["row_id", "field", "value", "reason", "rule_id", "robust_z", "locator"],
                             [[o["row_id"], o["field"], o["value"], o["reason"], o["rule_id"],
                               o.get("robust_z", ""), o["locator"]] for o in outliers])
    rules_path = write_text(os.path.join(out, "rules.yaml"), _rules_to_yaml(rules))
    unit_path = write_json(os.path.join(out, "unit_mapping.json"), unit_records)

    # 输入快照：把字典/指标规则/工单原文复制到 work（源文件只读，不改动）
    snap = []
    for src in (dictionary_path, metric_rules_path, workorder_path):
        if src and os.path.isfile(src):
            dst = os.path.join(work, os.path.basename(src))
            try:
                with open(src, "rb") as fh_in, open(dst, "wb") as fh_out:
                    fh_out.write(fh_in.read())
                snap.append({"src": os.path.basename(src), "copy": dst, "sha256": sha256(src)})
            except OSError as e:
                snap.append({"src": os.path.basename(src), "copy": None, "error": str(e)})
    write_json(os.path.join(work, "input_snapshot.json"),
               {"table": {"path": src_name, "sha256": ds["meta"]["sha256"],
                          "bytes": ds["meta"]["bytes"], "encoding": ds["meta"].get("encoding")},
                "documents": snap,
                "note": "只在 work/ 留副本；源文件未写回、未覆盖"})

    accounting = {
        "raw": len(rows), "kept": len(clean_rows), "dropped": len(dropped),
        "conserved": len(rows) == len(clean_rows) + len(dropped),
        "dropped_detail": {"duplicate_exact_row": len(dropped)},
        "n_trailing_duplicate_rows": n_tail_dup,
        "duplicate_policy": dup_policy,
        "n_duplicate_flagged_only": len(duplicate_flags),
        "kept_row_ids": [i + 1 for i in kept_idx],
        "note": "raw = kept + dropped；删除仅来自完全重复行，未删任何异常值或缺失记录",
    }
    write_json(os.path.join(work, "row_accounting.json"), accounting)
    # 行号映射单独落盘（体积大，不适合塞进 result.json；复核要用它把源表行号对到清洗表行）
    write_csv(os.path.join(out, "row_index_map.csv"), ["source_row_id", "clean_index"],
              [[rid, idx + 1] for idx, rid in enumerate(accounting["kept_row_ids"])])
    accounting_public = {k: v for k, v in accounting.items() if k != "kept_row_ids"}

    values = {
        "status": "success",
        "cleaned_table": os.path.relpath(clean_path, out).replace("\\", "/"),
        "rules": rules,
        "changes": changes,
        "transform_log": changes,
        "row_accounting": accounting_public,
        "unit_mapping": unit_records,
        "header_renames": header_renames,
        "missing_states": states,
        "outliers": outliers,
        "sources": [
            {"path": src_name, "sha256": ds["meta"]["sha256"],
             "locator": f"{src_name}#L1-L{len(rows) + 1}"},
            {"path": os.path.basename(dictionary_path) if dictionary_path else "(no dictionary)",
             "role": "data_dictionary"},
            {"path": os.path.basename(metric_rules_path) if metric_rules_path else "(no metric rules)",
             "role": "metric_rules"},
        ],
        # 产物路径一律相对 output 目录（换机器/容器仍然有效，不写本机绝对路径）
        "artifacts": [os.path.relpath(x, out).replace("\\", "/") for x in
                      (clean_path, change_path, dropped_path, states_path, outlier_path,
                       rules_path, unit_path)],
    }
    write_json(os.path.join(work, "values.clean.json"), values)
    write_json(os.path.join(work, "rules.json"), rules)
    return {"values": values, "accounting": accounting, "changes": changes,
            "states": states, "outliers": outliers, "rules": rules,
            "unit_records": unit_records, "header": header, "clean_rows": clean_rows,
            "summary": {"n_rows": len(rows), "n_kept": len(clean_rows)}}


def main():
    ap = argparse.ArgumentParser(description="按字典/指标规则/工单执行清洗（不插补）")
    ap.add_argument("--table", required=True)
    ap.add_argument("--dictionary", default=None)
    ap.add_argument("--metric-rules", default=None)
    ap.add_argument("--workorder", default=None)
    ap.add_argument("--work", default="work")
    ap.add_argument("--out", default="output")
    ap.add_argument("--duplicate-policy", default="drop_exact",
                    choices=["drop_exact", "flag_only"],
                    help="完全重复整行的处置：去重(默认)或仅标记(保留实验重复)")
    a = ap.parse_args()
    if not os.path.isfile(a.table):
        print(f"错误：找不到表文件 {a.table}", file=sys.stderr)
        sys.exit(2)
    r = run(a.table, a.work, a.out, a.dictionary, a.metric_rules, a.workorder,
            dup_policy=a.duplicate_policy)
    acc = r["accounting"]
    print(f"清洗完成：原始 {acc['raw']} 行 → 保留 {acc['kept']} 行（删除 {acc['dropped']} 行重复）")
    print(f"变更记录 {len(r['changes'])} 条；缺失状态 {len(r['states'])} 条；异常标记 {len(r['outliers'])} 条")
    print(f"输出目录：{os.path.abspath(a.out)}")


if __name__ == "__main__":
    main()
