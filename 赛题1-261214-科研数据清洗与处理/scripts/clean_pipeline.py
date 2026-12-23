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
from cleanlib import (classify_cell, fmt_number, looks_like_datetime,  # noqa: E402
                      normalize_datetime, read_table, robust_stats, sha256, strip_text,
                      unit_convert, unit_key, unit_known, write_csv, write_json, write_text)
from profile_table import (collect_bounds, collect_tokens, collect_units,  # noqa: E402
                          field_roles, load_struct_maybe, primary_key_of)

RULES_DOC = """# 清洗规则（外置，可只凭本文件复跑）
# 字段：rule_id / fields / condition / action / params / rationale / clause
# clause 对应清洗工单任务项；source 标明规则来自字典、指标规则还是默认处置。
"""


def _rule(rid, fields, condition, action, params, rationale, clause, source):
    return {"rule_id": rid, "fields": fields, "condition": condition, "action": action,
            "params": params, "rationale": rationale, "clause": clause, "source": source}


def resolve_field_meta(header, units, bounds, tokens, rows, sample=200, roles=None):
    """把字典/指标规则里的字段名对齐到实际表头（大小写/下划线/空格不敏感），
    并判定字段是否为数值字段（抽样解析率 ≥ 0.5）、是否为日期时间列。
    字段对不上要留痕，不猜。"""
    roles = roles or {}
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
        if not unit:
            # 字典没写单位时，从表头括号里兜底提取（只认已登记的可换算法单位，不猜）
            hm = re.search(r"[\(\[（【]([^\)\]）】]{1,24})[\)\]）】]", str(name))
            if hm and unit_known(hm.group(1)):
                unit, u_src = hm.group(1).strip(), "header"
        b, b_src = lookup({k: v for k, v in bounds.items()}, name)
        vals = 0
        nonblank = 0
        date_vals = 0
        leading_zero = 0
        date_like_v = 0
        for r in rows[:sample]:
            raw = r[j] if j < len(r) else ""
            s_raw = strip_text(raw)
            if s_raw == "":
                continue
            nonblank += 1
            if looks_like_datetime(s_raw):
                date_like_v += 1
            if re.match(r"^0\d+$", s_raw):
                leading_zero += 1
            st, dec, _ = classify_cell(raw, tokens)
            if dec is not None:
                vals += 1
        datetime_like = nonblank > 0 and date_like_v / nonblank >= 0.8
        role_v = lookup(roles, name)[0]
        role_low = str(role_v or "").casefold()
        low_name = str(name).casefold()
        name_id = bool(re.search(
            r"(^|[^a-z0-9])(id|code|no|num|number|编号|序号|样本号|样品号|受试者|患者|站点|测点)([^a-z0-9]|$)",
            low_name)) or low_name in ("id", "code", "no")
        lz_id = (leading_zero >= 1 and nonblank >= 2 and leading_zero / nonblank >= 0.2)
        id_like = (not datetime_like) and (
            role_low in ("id", "identifier", "key", "primary_key", "sample_id", "subject_id",
                         "patient_id", "record_id", "code", "site_id", "station_id")
            or name_id or lz_id)
        meta[name] = {"unit": unit, "bounds": b,
                      "unit_source": u_src, "bounds_source": b_src,
                      "role": role_v,
                      "numeric": (nonblank > 0 and vals / nonblank >= 0.5) and not id_like,
                      "id_like": bool(id_like),
                      "leading_zero_values": leading_zero,
                      "parse_rate": round(vals / nonblank, 4) if nonblank else 0.0,
                      "datetime_like": datetime_like}
    return meta


def derive_rules(header, field_meta, workorder_text="", dup_policy="drop_exact"):
    """把"字典 + 指标规则 + 工单"翻译成一条条可执行、可复跑的规则。"""
    numeric_fields = [h for h in header if field_meta.get(h, {}).get("numeric")]
    datetime_fields = [h for h in header if field_meta.get(h, {}).get("datetime_like")]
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
        _rule("R09", numeric_fields, "超出 Tukey 远端点（Q1-3×IQR / Q3+3×IQR）；分布未知或右偏时比均值±3σ 稳",
              "flag_only", {"reason": "far_out_of_distribution", "method": "tukey_far_out",
                            "iqr_multiplier": 3.0, "delete": False, "cap": False},
              "分布诊断只用于标记异常，处置需人工/工单确认；只标记不删除不盖帽（工单 W4）",
              "W4", "default"),
        _rule("R10", numeric_fields, "取值为数值 0 且该字段允许 0（物理下限 ≤ 0）",
              "mark_state", {"state": "true_zero", "write": "unchanged"},
              "真值 0 是有效观测，不得当作缺失处理（工单 W1）",
              "W1", "dictionary/physical_bounds"),
        _rule("R11", numeric_fields, "单元格为空串或空白 token（录入缺失）",
              "mark_state", {"state": "blank", "write": "unchanged", "impute": False},
              "'录入缺失'与'未检测''真值 0'是三件事，只登记状态不填值（工单 W1）",
              "W1", "dictionary/qc_rules"),
        _rule("R12", datetime_fields, "日期/时间写法不唯一（YYYY/M/D、YYYY.MM.DD、YYYY年M月D日、带时区）",
              "normalize_datetime",
              {"iso_8601": True, "keep_timezone": True, "assume_timezone": False,
               "ambiguous_refused": True},
              "统一为 ISO 8601 并保留原有时间与时区；日在前/月在前有歧义时拒绝归一，不猜测（工单 W3）",
              "W3", "default"),
        _rule("R13", ["*"], "归一化后近似重复（大小写/空白/单位写法/数值写法不同但语义相同）或主键冲突",
              "flag_only", {"delete": False, "requires_workorder": True},
              "近似重复可能是不同批次，主键冲突可能是重复测量；没有工单授权只能标记保留（工单 W2）",
              "W2", "dictionary/duplicate_primary_key"),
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
        dup_policy="drop_exact", outlier_iqr_multiplier=3.0):
    dictionary = load_struct_maybe(dictionary_path)
    metric_rules = load_struct_maybe(metric_rules_path)
    workorder_text = ""
    if workorder_path and os.path.isfile(workorder_path):
        workorder_text = open(workorder_path, encoding="utf-8", errors="replace").read()

    ds = read_table(table_path)
    line_numbers = ds.get("line_numbers") or list(range(2, len(ds["rows"]) + 2))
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
    table_meta = {k: ds["meta"].get(k) for k in
                  ("encoding", "delimiter", "header_line", "preamble", "blank_rows_skipped",
                   "sheet_chosen", "sheets", "engine") if k in ds["meta"]}
    tokens = collect_tokens(metric_rules, dictionary)
    bounds = collect_bounds(dictionary, metric_rules)
    units = collect_units(dictionary, metric_rules)
    roles = field_roles(dictionary)
    pk_declared = primary_key_of(dictionary)
    field_meta = resolve_field_meta(header, units, bounds, tokens, rows, roles=roles)
    rules = derive_rules(header, field_meta, workorder_text, dup_policy)

    # ---------------- 单位列（每行一个单位）识别 ----------------
    # 有些表不给单元格加单位后缀，而是单列 `unit/units/单位` 说明本行数值的单位。
    # 仅当表里**恰好一个数值测量列**且该列有非空单位字符串时才启用，避免误把
    # 长表里的 value/sd/n 多列一并按同一单位换算。换算仍走同一套双向/回滚/拒绝登记逻辑。
    def _norm_col(x):
        return re.sub(r"[^a-z0-9\u4e00-\u9fff]", "", strip_text(str(x)).casefold())

    _UNIT_COL_NAMES = {"unit", "units", "uom", "unitofmeasure", "unitname",
                       "单位", "计量单位", "量纲", "measurementunit"}
    unit_col_idx = None
    for j, nm in enumerate(header):
        if _norm_col(nm) in _UNIT_COL_NAMES:
            unit_col_idx = j
            break
    apply_unit_col = None
    if unit_col_idx is not None:
        meas_fields = [h for h in header
                       if (field_meta.get(h) or {}).get("numeric")
                       and not (field_meta.get(h) or {}).get("id_like")
                       and not (field_meta.get(h) or {}).get("datetime_like")]
        if len(meas_fields) == 1:
            cand = meas_fields[0]
            sample_units = []
            for i in range(min(len(rows), 200)):
                u = strip_text(rows[i][unit_col_idx]) if unit_col_idx < len(rows[i]) else ""
                if u:
                    sample_units.append(u)
            if sample_units and sum(1 for u in sample_units if unit_known(u)) / len(sample_units) >= 0.5:
                apply_unit_col = cand

    def row_unit_for(i: int):
        if apply_unit_col is None or unit_col_idx is None:
            return None
        u = strip_text(rows[i][unit_col_idx]) if unit_col_idx < len(rows[i]) else ""
        return u or None

    def src_line(i: int) -> int:
        return line_numbers[i] if i < len(line_numbers) else i + 2

    # ---------------- R01 去重（在原始值上判定，避免清洗后"造出"重复） ----------------
    def row_key(r):
        return tuple(strip_text(v) for v in r)

    seen: dict[tuple, int] = {}
    kept_idx, dropped, duplicate_flags = [], [], []
    for i, r in enumerate(rows):
        k = row_key(r)
        if k in seen:
            rec = {"row_id": i + 1, "kept_row_id": seen[k] + 1,
                   "locator": f"{src_name}#L{src_line(i)}",
                   "kept_locator": f"{src_name}#L{src_line(seen[k])}",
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
    # 均值±3σ 会把整条长尾判成异常。这里用非参数 Tukey 远端点
    # （Q1-k·IQR / Q3+k·IQR）标"远外点"，配合字典物理上下限做硬越界标记，
    # 两者都只标记不改值（工单 W4）。
    numeric_stats = {}
    for j, name in enumerate(header):
        if (field_meta.get(name) or {}).get("id_like"):
            numeric_stats[name] = {"n": 0, "n_zero": 0, "zero_share": 0.0,
                                   "scale_kind": "id_field_no_numeric_stats"}
            continue
        vals = []
        _tgt = (field_meta.get(name) or {}).get("unit")
        for i in kept_idx:
            st, dec, _info = classify_cell(rows[i][j] if j < len(rows[i]) else "", tokens)
            if dec is None:
                continue
            if name == apply_unit_col and not _info.get("unit"):
                ru = row_unit_for(i)
                if ru:
                    if _tgt:
                        if unit_key(ru) != unit_key(_tgt):
                            conv, _rec = unit_convert(dec, ru, _tgt, _info.get("decimals"))
                            if conv is None:
                                continue
                            dec = conv
                    else:
                        continue
            vals.append(float(dec))
        stt = robust_stats(vals)
        fences = None
        if len(vals) >= 8:
            try:
                q = statistics.quantiles(vals, n=4, method="inclusive")
                q1, q3 = q[0], q[2]
                iqr = q3 - q1
                if iqr > 0:
                    fences = [q1 - outlier_iqr_multiplier * iqr, q3 + outlier_iqr_multiplier * iqr]
                    stt.update({"q1": q1, "q3": q3, "iqr": iqr, "fences": fences})
            except statistics.StatisticsError:
                fences = None
        zeros = sum(1 for v in vals if v == 0)
        stt["n"] = len(vals)
        stt["n_zero"] = zeros
        stt["zero_share"] = round(zeros / len(vals), 4) if vals else 0.0
        stt["scale_kind"] = f"tukey_far_out(IQR×{outlier_iqr_multiplier:g})" if fences else "bounds_only"
        numeric_stats[name] = stt

    changes, states, outliers = [], [], []
    date_records = {"examined": 0, "converted": [], "refused": []}
    zero_counts: dict[str, int] = {}
    clean_rows = []
    unit_records = {"conversions": [], "roundtrip": {"checked": 0, "passed": 0, "max_abs_error": 0.0},
                    "refused": [], "unchanged_units": sorted({u for u in units.values() if u})}

    def _log_change(i, name, old, new, rid, action, loc, note):
        changes.append({"row_id": i + 1, "field": name, "old": old, "new": new,
                        "rule_id": rid, "action": action, "locator": loc, "note": note})

    for i in kept_idx:
        src = rows[i]
        new_row = []
        for j, name in enumerate(header):
            raw = src[j] if j < len(src) else ""
            loc = f"{src_name}#L{src_line(i)}#{name}"
            st, dec, info = classify_cell(raw, tokens)
            fmeta = field_meta.get(name) or {}
            target_unit = fmeta.get("unit")
            src_unit = info.get("unit")
            if not src_unit and apply_unit_col == name:
                src_unit = row_unit_for(i)

            if fmeta.get("id_like"):
                # 标识列（样本号/编号/带前导零的代码）：只做空白归一，保留前导零与原始写法，
                # 不做数值化（避免 "001" 被写成 1）、不参与异常/单位换算。
                new = strip_text(raw)
                if new != raw:
                    _log_change(i, name, raw, new, "R02", "normalize_text", loc,
                                "标识列：仅去首尾/连续空白，保留前导零与原始写法（未数值化）")
                new_row.append(new)
                continue

            if st in ("sentinel", "blank", "nd", "lod"):
                state = {"sentinel": "ND", "blank": "blank", "nd": "ND", "lod": "<LOD"}[st]
                new = ""
                rid = {"sentinel": "R03", "blank": "R11", "nd": "R04", "lod": "R05"}[st]
                if strip_text(raw) != "":
                    _log_change(i, name, raw, "", rid, "set_missing", loc, f"状态={state}；未插补")
                states.append({"row_id": i + 1, "field": name, "state": state,
                               "raw_value": raw, "kept_value": "", "rule_id": rid})
            elif st == "text":
                if fmeta.get("datetime_like"):
                    date_records["examined"] += 1
                    iso, why = normalize_datetime(raw)
                    if iso:
                        new = iso
                        if new != raw:
                            _log_change(i, name, raw, new, "R12", "normalize_datetime", loc,
                                        "ISO 8601（保留原时间与时区；未假设时区）")
                            date_records["converted"].append(
                                {"row_id": i + 1, "field": name, "old": raw, "new": iso,
                                 "has_time": "T" in iso, "has_tz": bool(re.search(r"[+-]\d{2}:\d{2}$", iso)),
                                 "locator": loc})
                    else:
                        # 有歧义（日/月顺序）或非法日期：保留原文，只做空白归一，并登记拒因
                        new = strip_text(raw)
                        if new != raw:
                            _log_change(i, name, raw, new, "R02", "normalize_text", loc,
                                        "日期格式有歧义/无法解析：仅空白归一，未猜测")
                        date_records["refused"].append(
                            {"row_id": i + 1, "field": name, "value": raw, "reason": why,
                             "locator": loc})
                else:
                    new = strip_text(raw)
                    if new != raw:
                        _log_change(i, name, raw, new, "R02", "normalize_text", loc,
                                    "非数值文本归一（未猜测语义）")
                    # 只有"数值字段里出现非数值文本"才是问题，才进四态记录；
                    # 分类字段（编号/类别）的文本是正常取值，不登记为状态。
                    if fmeta.get("numeric"):
                        states.append({"row_id": i + 1, "field": name, "state": "text",
                                       "raw_value": raw, "kept_value": new, "rule_id": "R02"})
            else:  # number / true_zero
                decimals = info.get("decimals")
                value = dec
                rid, action, note = "R06", "canonicalize_number", ""
                unit_unresolved = False
                if src_unit:
                    if not target_unit:
                        # 字典未声明目标单位：不猜；数值留在清洗表（下游可用），单位换算未做并登记
                        unit_records["refused"].append(
                            {"row_id": i + 1, "field": name, "src_unit": src_unit,
                             "dst_unit": None, "reason": "target_unit_unknown",
                             "value": raw, "kept_numeric": fmt_number(dec, decimals),
                             "locator": loc})
                        unit_unresolved = True
                        rid, action = "R07", "strip_unit_unconverted"
                        note = f"目标单位未声明：未换算，去除后缀 {src_unit} 仅保留数值（原值与单位已登记）"
                    elif unit_key(src_unit) != unit_key(target_unit):
                        conv, rec = unit_convert(dec, src_unit, target_unit, decimals)
                        if conv is None:
                            reason = rec.get("reason") or rec.get("status")
                            unit_records["refused"].append(
                                {"row_id": i + 1, "field": name, "src_unit": src_unit,
                                 "dst_unit": target_unit, "reason": reason,
                                 "value": raw, "kept_numeric": fmt_number(dec, decimals),
                                 "locator": loc})
                            unit_unresolved = True
                            rid, action = "R07", "strip_unit_unconverted"
                            note = (f"单位 {src_unit}→{target_unit} 未换算（{reason}）："
                                    f"去除后缀保留原数值，单位信息已登记")
                        else:
                            back = conv * Decimal(rec["inverse"])
                            err = abs(back - dec)
                            unit_records["roundtrip"]["checked"] += 1
                            unit_records["roundtrip"]["max_abs_error"] = max(
                                unit_records["roundtrip"]["max_abs_error"], float(err))
                            if err <= (Decimal("1e-9") * max(Decimal(1), abs(dec))):
                                unit_records["roundtrip"]["passed"] += 1
                            unit_records["conversions"].append(
                                {"row_id": i + 1, "field": name, "src_unit": rec["src"],
                                 "dst_unit": rec["dst"], "dimension": rec.get("dimension"),
                                 "factor": rec["factor"], "inverse": rec["inverse"],
                                 "old": fmt_number(dec, decimals),
                                 "new": fmt_number(conv, decimals)})
                            value, rid, action = conv, "R07", "convert_unit"
                            note = f"{rec['src']}→{rec['dst']}（系数 {rec['factor']}，可逆）"
                    else:
                        note = f"去除单位后缀 {src_unit}（与字典声明一致）"
                new = fmt_number(value, decimals)
                if new != raw:
                    _log_change(i, name, raw, new, rid, action, loc,
                                note or "写法归一（保留小数位）")
                if st == "true_zero":
                    # 真值 0 数量按字段计数即可（逐行落盘会把正常观测淹掉）；明细在 clean 表中可查
                    zero_counts[name] = zero_counts.get(name, 0) + 1
                # R08 / R09 只标记（ID/分类角色不参与数值异常诊断；单位未换算的单元格也不按目标量纲判界）
                num = float(value) if value is not None else None
                role_low = str(fmeta.get("role") or "").casefold()
                if (num is not None and not unit_unresolved
                        and role_low not in ("id", "identifier", "key", "primary_key", "sample_id")):
                    b = fmeta.get("bounds")
                    if b and (num < b[0] or num > b[1]):
                        outliers.append({"row_id": i + 1, "field": name, "value": new,
                                         "reason": "out_of_physical_bounds", "rule_id": "R08",
                                         "bounds": b, "locator": loc,
                                         "recommended_action": "verify_source",
                                         "rationale": "超出字典物理上下限，可能是录入/加样错误；保留原值待人工核实，不删除不盖帽"})
                    stt = numeric_stats.get(name) or {}
                    if stt.get("fences"):
                        lo, hi = stt["fences"]
                        if num < lo or num > hi:
                            outliers.append({"row_id": i + 1, "field": name, "value": new,
                                             "reason": "far_out_of_distribution",
                                             "criterion": stt["scale_kind"],
                                             "fence": [round(lo, 4), round(hi, 4)],
                                             "rule_id": "R09", "locator": loc,
                                             "recommended_action": "keep_flag",
                                             "rationale": "分布远端点，可能是真实极端工况；按工单只标记，不删除不盖帽"})
            new_row.append(new)
        clean_rows.append(new_row)

    # 单位列：数值已换算到目标单位的行，同步把 unit 列标签改写为目标单位（拒绝换算的行保留原单位）
    if apply_unit_col and unit_col_idx is not None:
        _tgt_u = (field_meta.get(apply_unit_col) or {}).get("unit")
        if _tgt_u:
            _refused_rows = {r.get("row_id") for r in unit_records["refused"]
                             if r.get("field") == apply_unit_col}
            _ucol_name = header[unit_col_idx]
            for k, i in enumerate(kept_idx):
                if (i + 1) in _refused_rows:
                    continue
                _cur = clean_rows[k][unit_col_idx] if unit_col_idx < len(clean_rows[k]) else ""
                if strip_text(_cur) != strip_text(_tgt_u):
                    _loc_u = f"{src_name}#L{src_line(i)}#{_ucol_name}"
                    _log_change(i, _ucol_name, _cur, _tgt_u, "R07", "normalize_unit_label", _loc_u,
                                f"数值已换算为 {_tgt_u}，同步更新单位列标签")
                    clean_rows[k][unit_col_idx] = _tgt_u

    # ---------------- R13 近似重复与主键冲突（只标记，不静默合并） ----------------
    def canon_cell(raw, name):
        if (field_meta.get(name) or {}).get("id_like"):
            return ("TXT", strip_text(raw).casefold())
        st, dec, info = classify_cell(raw, tokens)
        fm = field_meta.get(name) or {}
        if st in ("blank", "sentinel", "nd", "lod"):
            return ("MISS", {"blank": "blank", "sentinel": "ND", "nd": "ND", "lod": "<LOD"}[st])
        if st in ("number", "true_zero"):
            if info.get("unit") and fm.get("unit") and unit_key(info["unit"]) != unit_key(fm["unit"]):
                conv, _rec = unit_convert(dec, info["unit"], fm["unit"], info.get("decimals"))
                if conv is not None:
                    return ("NUM", fmt_number(conv, None))
                return ("NUM", fmt_number(dec, None), "unit_unconverted")
            return ("NUM", fmt_number(dec, None))
        s = strip_text(raw)
        if fm.get("datetime_like"):
            iso, _ = normalize_datetime(s)
            if iso:
                return ("DT", iso)
        return ("TXT", s.casefold())

    canon_rows = {}
    for i in kept_idx:
        canon_rows[i] = tuple(canon_cell(rows[i][j] if j < len(rows[i]) else "", name)
                              for j, name in enumerate(header))
    groups: dict[tuple, list[int]] = {}
    for i in kept_idx:
        groups.setdefault(canon_rows[i], []).append(i)
    approx_groups = []
    for _k, idxs in groups.items():
        if len(idxs) < 2:
            continue
        differences = {}
        for j, name in enumerate(header):
            vals = []
            for i in idxs:
                v = rows[i][j] if j < len(rows[i]) else ""
                if v not in vals:
                    vals.append(v)
            if len(vals) > 1:
                differences[name] = vals[:8]
        approx_groups.append({
            "group_id": len(approx_groups) + 1,
            "row_ids": [i + 1 for i in idxs],
            "kept_row_id": idxs[0] + 1,
            "locator": f"{src_name}#L{src_line(idxs[0])}",
            "kept_locator": f"{src_name}#L{src_line(idxs[0])}",
            "n_rows": len(idxs),
            "fields_diff": sorted(differences),
            "differences": differences,
            "reason": "approx_duplicate_same_normalized_values",
            "recommended_action": "flag_only",
            "rule_id": "R13",
        })
    approx_groups.sort(key=lambda g: g["kept_row_id"])

    pk_fields = []
    if isinstance(pk_declared, str) and pk_declared.strip():
        pk_fields = [pk_declared.strip()]
    elif isinstance(pk_declared, list):
        pk_fields = [str(x).strip() for x in pk_declared if str(x).strip()]
    else:
        pk_fields = [h for h in header if str(roles.get(h) or "").casefold() in
                     ("id", "identifier", "key", "primary_key", "sample_id", "subject_id")]
    pk_inferred = not bool(pk_declared) and bool(pk_fields)

    def _resolve_col(name):
        if name in header:
            return name
        low = strip_text(name).casefold()
        for h in header:
            if strip_text(h).casefold() == low:
                return h
        return None

    pk_cols = [c for c in (_resolve_col(x) for x in pk_fields) if c]
    pk_conflicts = []
    if pk_cols and kept_idx:
        by_pk: dict[tuple, list[int]] = {}
        for i in kept_idx:
            kv = tuple(strip_text(rows[i][header.index(c)]) if header.index(c) < len(rows[i]) else ""
                       for c in pk_cols)
            by_pk.setdefault(kv, []).append(i)
        for kv, idxs in by_pk.items():
            if len(idxs) < 2:
                continue
            diff_fields = [name for j, name in enumerate(header)
                           if len({canon_rows[i][j] for i in idxs}) > 1]
            if not diff_fields:
                continue
            pk_conflicts.append({
                "key_fields": pk_cols,
                "key_value": "|".join(kv),
                "row_ids": [i + 1 for i in idxs],
                "locators": [f"{src_name}#L{src_line(i)}" for i in idxs],
                "differing_fields": diff_fields,
                "reason": "primary_key_duplicate_rows_differ",
                "recommended_action": "flag_only",
                "rule_id": "R13",
            })
        pk_conflicts.sort(key=lambda g: g["row_ids"][0])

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
    approx_path = write_csv(os.path.join(out, "approx_duplicates.csv"),
                            ["group_id", "kept_row_id", "row_ids", "locator", "fields_diff",
                             "differences", "recommended_action", "rule_id"],
                            [[g["group_id"], g["kept_row_id"], ";".join(map(str, g["row_ids"])),
                              g["locator"], ";".join(g["fields_diff"]),
                              json.dumps(g["differences"], ensure_ascii=False),
                              g["recommended_action"], g["rule_id"]] for g in approx_groups])
    pk_path = write_csv(os.path.join(out, "primary_key_conflicts.csv"),
                        ["key_fields", "key_value", "row_ids", "locators", "differing_fields",
                         "recommended_action", "rule_id"],
                        [[",".join(g["key_fields"]), g["key_value"], ";".join(map(str, g["row_ids"])),
                          ";".join(g["locators"]), ";".join(g["differing_fields"]),
                          g["recommended_action"], g["rule_id"]] for g in pk_conflicts])
    outlier_path = write_csv(os.path.join(out, "outlier_flags.csv"),
                             ["row_id", "field", "value", "reason", "rule_id", "robust_z", "locator",
                              "recommended_action", "rationale"],
                             [[o["row_id"], o["field"], o["value"], o["reason"], o["rule_id"],
                               o.get("robust_z", ""), o["locator"],
                               o.get("recommended_action", ""), o.get("rationale", "")] for o in outliers])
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
                          "bytes": ds["meta"]["bytes"], "encoding": ds["meta"].get("encoding"),
                          "header_line": ds["meta"].get("header_line"),
                          "preamble": ds["meta"].get("preamble"),
                          "blank_rows_skipped": ds["meta"].get("blank_rows_skipped"),
                          "sheet_chosen": ds["meta"].get("sheet_chosen")},
                "documents": snap,
                "note": "只在 work/ 留副本；源文件未写回、未覆盖"})
    # 解析后的词表/单位/边界落盘：下游报告与复核复用同一份，不再各自猜路径
    id_like_fields = sorted(h for h in header if (field_meta.get(h) or {}).get("id_like"))
    parsed_inputs = {"tokens": tokens, "units": units, "bounds": bounds, "roles": roles,
                     "id_like_fields": id_like_fields,
                     "unit_column": header[unit_col_idx] if unit_col_idx is not None else None,
                     "unit_column_applied_to": apply_unit_col,
                     "leading_zero_fields": sorted(
                         h for h in header if (field_meta.get(h) or {}).get("leading_zero_values", 0) > 0),
                     "primary_key": pk_declared or (pk_cols[0] if pk_cols else None),
                     "primary_key_inferred": pk_inferred}
    write_json(os.path.join(work, "parsed_inputs.json"), parsed_inputs)

    accounting = {
        "raw": len(rows), "kept": len(clean_rows), "dropped": len(dropped),
        "conserved": len(rows) == len(clean_rows) + len(dropped),
        "dropped_detail": {"duplicate_exact_row": len(dropped)},
        "n_trailing_duplicate_rows": n_tail_dup,
        "duplicate_policy": dup_policy,
        "n_duplicate_flagged_only": len(duplicate_flags),
        "n_approx_duplicate_groups": len(approx_groups),
        "n_primary_key_conflicts": len(pk_conflicts),
        "primary_key": pk_cols if len(pk_cols) > 1 else (pk_cols[0] if pk_cols else None),
        "primary_key_inferred": pk_inferred,
        "n_blank_rows_skipped": len(table_meta.get("blank_rows_skipped") or []),
        "n_preamble_lines": len(table_meta.get("preamble") or []),
        "header_line": table_meta.get("header_line"),
        "kept_row_ids": [i + 1 for i in kept_idx],
        "note": "raw = kept + dropped；行数只统计数据行（表头前说明行与全空行单列，不计入 raw）；"
                "删除仅来自完全重复行，未删任何异常值、近似重复或缺失记录",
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
        "approx_duplicates": approx_groups,
        "primary_key_conflicts": pk_conflicts,
        "datetime_records": date_records,
        "table_meta": table_meta,
        "parsed_inputs": {"tokens": tokens, "units": units, "bounds": bounds,
                          "primary_key": parsed_inputs["primary_key"]},
        "sources": [
            {"path": src_name, "sha256": ds["meta"]["sha256"],
             "locator": f"{src_name}#L{ds['meta'].get('header_line', 1)}-L{src_line(len(rows) - 1) if rows else ds['meta'].get('header_line', 1)}"},
            {"path": os.path.basename(dictionary_path) if dictionary_path else "(no dictionary)",
             "role": "data_dictionary"},
            {"path": os.path.basename(metric_rules_path) if metric_rules_path else "(no metric rules)",
             "role": "metric_rules"},
        ],
        # 产物路径一律相对 output 目录（换机器/容器仍然有效，不写本机绝对路径）
        "artifacts": [os.path.relpath(x, out).replace("\\", "/") for x in
                      (clean_path, change_path, dropped_path, states_path, outlier_path,
                       rules_path, unit_path, approx_path, pk_path)],
    }
    write_json(os.path.join(work, "values.clean.json"), values)
    write_json(os.path.join(work, "rules.json"), rules)
    write_json(os.path.join(work, "approx_duplicates.json"), approx_groups)
    write_json(os.path.join(work, "primary_key_conflicts.json"), pk_conflicts)
    return {"values": values, "accounting": accounting, "changes": changes,
            "states": states, "outliers": outliers, "rules": rules,
            "unit_records": unit_records, "header": header, "clean_rows": clean_rows,
            "approx_duplicates": approx_groups, "primary_key_conflicts": pk_conflicts,
            "datetime_records": date_records, "table_meta": table_meta,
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
    ap.add_argument("--outlier-iqr-multiplier", type=float, default=3.0,
                    help="Tukey 远端点围栏倍数（默认 3.0；只影响标记，不改值）")
    a = ap.parse_args()
    if not os.path.isfile(a.table):
        print(f"错误：找不到表文件 {a.table}", file=sys.stderr)
        sys.exit(2)
    r = run(a.table, a.work, a.out, a.dictionary, a.metric_rules, a.workorder,
            dup_policy=a.duplicate_policy, outlier_iqr_multiplier=a.outlier_iqr_multiplier)
    acc = r["accounting"]
    print(f"清洗完成：原始 {acc['raw']} 行 → 保留 {acc['kept']} 行（删除 {acc['dropped']} 行重复）")
    print(f"变更记录 {len(r['changes'])} 条；缺失状态 {len(r['states'])} 条；异常标记 {len(r['outliers'])} 条；"
          f"近似重复组 {len(r['approx_duplicates'])}；主键冲突 {len(r['primary_key_conflicts'])}")
    print(f"输出目录：{os.path.abspath(a.out)}")


if __name__ == "__main__":
    main()
