#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Step 2 · 作图前的数据口径确认（只做"可解释的清理"，绝不插补/不改科学结论）。

做四件事并逐条留痕：
  1. 读入主表（CSV/TSV/XLSX/SQLite/JSON，编码/分隔符自动探测，失败如实报错）；
  2. 字段类型推断（数值/日期/分类）与缺失状态区分（blank 空串 vs sentinel 哨兵如 -999）；
  3. 分类标签空白/大小写归一（对齐数据字典标准类别），逐格写 change_log；
  4. 完全重复整行去重（保留首次出现），逐行写 dropped_rows；
产出 prepared_data.csv 与 prepare_report.json；不删除异常值、不填补缺失、不编造单位。

用法:
    python scripts/prepare_data.py --work work [--keep-duplicates]
"""
from __future__ import annotations

import argparse
import csv
import datetime as _dt
import json
import math
import os
import re
import sys
from collections import Counter, defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import vizlib as V  # noqa: E402

DATE_FORMATS = ("%Y-%m-%d", "%Y/%m/%d", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S",
                "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S.%f", "%Y/%m/%d %H:%M:%S")


def try_date(s: str):
    s = str(s).strip()
    if not s or s.casefold() in V.NA_STRINGS:
        return None
    try:
        return _dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        pass
    for fmt in DATE_FORMATS:
        try:
            return _dt.datetime.strptime(s, fmt)
        except ValueError:
            continue
    return None


def infer_type(values: list[str], raw_nonblank: list[str]) -> str:
    n = len(raw_nonblank)
    if n == 0:
        return "empty"
    num_ok = sum(1 for s in raw_nonblank if V.parse_number(s) is not None)
    if num_ok / n >= 0.85:
        return "numeric"
    date_ok = sum(1 for s in raw_nonblank if try_date(s) is not None)
    if date_ok / n >= 0.85:
        return "datetime"
    return "categorical"


def _median(xs: list[float]) -> float | None:
    if not xs:
        return None
    s = sorted(xs)
    n = len(s)
    mid = n // 2
    return s[mid] if n % 2 else (s[mid - 1] + s[mid]) / 2.0


def _quantile(xs: list[float], q: float) -> float | None:
    """线性插值分位数（与 numpy 默认 linear 一致）。"""
    if not xs:
        return None
    s = sorted(xs)
    if len(s) == 1:
        return s[0]
    pos = (len(s) - 1) * q
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return s[lo]
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)


def _sd(xs: list[float]) -> float | None:
    if len(xs) < 2:
        return None
    m = sum(xs) / len(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def _hdr_tokens(s) -> set[str]:
    t = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", str(s))
    return {x for x in re.findall(r"[a-z0-9]+", t.casefold()) if x}


def _hdr_norm(s) -> str:
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", str(s).casefold())


def harmonize_schema(cols: list[str], dictionary: dict, headerless: bool = False) -> tuple[list[str], dict, list[str]]:
    """表头/列名与数据字典字段对齐（如 xls 长表头 → 字典键），并从表头括号提取明确单位与显示名。
    只做列名映射与元数据补全，不改任何单元格数值。"""
    fields = dictionary.setdefault("fields", {})
    units = dictionary.setdefault("units", {})
    keys = [k for k in fields.keys()]
    notes: list[str] = []
    mapping: dict[str, str] = {}
    used: set[str] = set()
    if headerless and keys and len(keys) == len(cols):
        if not any(c in fields for c in cols) and not any(
                _hdr_norm(c) in {_hdr_norm(k) for k in keys} for c in cols):
            for c, k in zip(cols, keys):
                mapping[c] = k
                used.add(k)
        else:
            notes.append("无表头且首行数值：按字典字段顺序对齐列名")
    elif keys:
        for c in cols:
            if c in fields and c in keys:
                used.add(c)
                continue
            cn, ct = _hdr_norm(c), _hdr_tokens(c)
            cand = [k for k in keys if k not in used and _hdr_norm(k) == cn]
            if len(cand) == 1:
                mapping[c] = cand[0]; used.add(cand[0]); continue
            best = None
            for k in keys:
                if k in used:
                    continue
                kt = _hdr_tokens(k)
                if not kt:
                    continue
                # 字典字段的每个词元都出现在表头（按词元或连续串均算命中）
                if not all((x in ct) or (_hdr_norm(x) in cn) for x in kt):
                    continue
                score = (len(kt & ct), -len(kt), len(k))
                if best is None or score > best[0]:
                    best = (score, k)
            if best:
                mapping[c] = best[1]; used.add(best[1])
    # 应用改名（重名冲突则保留原名）
    newcols: list[str] = []
    for c in cols:
        nk = mapping.get(c, c)
        if nk != c and nk in newcols:
            mapping.pop(c, None); nk = c
        newcols.append(nk)
    # 为每列补齐来自表头的显示名/单位（字典已有值优先）
    for old, new in zip(cols, newcols):
        clean_lab, hdr_unit = V.parse_header_label_unit(old)
        ent = fields.get(new)
        if not isinstance(ent, dict):
            ent = {}
        if new not in fields:
            if clean_lab and (clean_lab != new or hdr_unit):
                ent = {"unit": hdr_unit, "label": clean_lab, "label_en": clean_lab, "label_zh": None,
                       "categories": None, "type": None, "description": ""}
                if hdr_unit:
                    ent["unit_source"] = "table_header"
                    units[new] = hdr_unit
                fields[new] = ent
        else:
            if not ent.get("unit") and hdr_unit:
                ent["unit"] = hdr_unit
                ent["unit_source"] = "table_header"
                units.setdefault(new, hdr_unit)
            if clean_lab and clean_lab != new and not ent.get("label_en") and \
                    (not ent.get("label") or ent.get("label") == new):
                ent["label_en"] = clean_lab
    if mapping:
        notes.append("表头与字典字段对齐：" + "；".join(f"{k} → {v}" for k, v in mapping.items()))
    if headerless and not mapping:
        notes.append("无表头数据：未找到可对齐的数据字典字段，列名保留为 column_1..N")
    return newcols, mapping, notes


def prepare(work_dir: str, keep_duplicates: bool = False) -> dict:
    work_dir = os.path.abspath(work_dir)
    inv = V.read_json(os.path.join(work_dir, "00_inventory.json"), {})
    main = (inv or {}).get("main_table")
    if not main:
        sys.exit("未发现可读数据表（00_inventory.json 中 main_table 为空）")
    input_dir = inv.get("input_dir", "")
    table_path = os.path.join(input_dir, main["path"]) if not os.path.isabs(main["path"]) else main["path"]
    dictionary = V.read_json(os.path.join(work_dir, "data_dictionary.json"), {}) or {}
    task_text = V.read_text(os.path.join(work_dir, "task_text.md"))

    tb = V.read_table_file(table_path, table=main.get("table"), task_text=task_text)
    cols = tb.get("columns") or []
    rows = tb.get("rows") or []
    locs = tb.get("locators") or [f"R{i + 1}" for i in range(len(rows))]
    notes: list[str] = list(tb.get("notes") or [])
    schema_map: dict[str, str] = {}
    if cols and rows:
        cols, schema_map, schema_notes = harmonize_schema(cols, dictionary, bool(tb.get("headerless")))
        notes.extend(schema_notes)
        V.write_json(os.path.join(work_dir, "data_dictionary.json"), dictionary)
    if not cols or not rows:
        report = {"status": "failed", "reason": "空表或无可读数据行", "source": main["path"],
                  "notes": notes, "raw_rows": 0, "analysis_rows": 0, "columns": []}
        V.write_json(os.path.join(work_dir, "prepare_report.json"), report)
        return report

    n = len(rows)
    dict_fields = dictionary.get("fields", {}) or {}
    # ---------- 1) 类型推断 ----------
    types: dict[str, str] = {}
    for j, c in enumerate(cols):
        raw_nonblank = [rows[i][j] for i in range(n) if not V.is_blank_token(rows[i][j])]
        types[c] = infer_type(None, raw_nonblank)  # type: ignore[arg-type]
        if types[c] == "empty":
            types[c] = "empty"
        # 字典声明优先（categorical / continuous / date）
        df = dict_fields.get(c, {})
        declared = str(df.get("type") or "").lower()
        if declared in ("categorical", "category", "string", "分类"):
            if types[c] == "numeric" and df.get("categories"):
                types[c] = "categorical"
            elif types[c] in ("empty",):
                types[c] = "categorical"
            elif declared == "categorical" and V.has_cjk(df.get("label") or ""):
                pass
        elif declared in ("continuous", "numeric", "float", "integer", "数值"):
            if types[c] in ("categorical", "empty"):
                types[c] = "numeric"

    # ---------- 2) 分类标签归一（空白/大小写 → 字典标准类别或最高频写法） ----------
    changes: list[dict] = []
    cat_maps: dict[str, dict[str, str]] = {}
    norm_val: list[list[str]] = [list(r) for r in rows]  # 清洗后的字符串网格（数值保持原样）
    for j, c in enumerate(cols):
        if types[c] != "categorical":
            continue
        stripped = [str(rows[i][j]).strip() for i in range(n)]
        nonblank = [s for s in stripped if not V.is_blank_token(s)]
        if not nonblank:
            continue
        folded = Counter(s.casefold() for s in nonblank)
        # 高基数字段（如 ID/自由文本）不做类别归一，避免把真实差异当格式问题
        if len(folded) > min(80, max(30, int(0.6 * len(nonblank)))):
            notes.append(f"字段 {c} 基数为 {len(folded)}，按高基数/ID 处理，不做类别归一")
            continue
        collapsed = {s: " ".join(s.split()) for s in nonblank}
        # 标准写法：字典 categories 优先，否则每个折叠后的组里取出现次数最多（并列取字典序最小）
        canon_by_fold: dict[str, str] = {}
        dict_cats = dict_fields.get(c, {}).get("categories") or []
        dict_lookup = {str(x).casefold(): str(x) for x in dict_cats}
        groups: dict[str, Counter] = defaultdict(Counter)
        for s in nonblank:
            groups[s.casefold()][collapsed[s]] += 1
        for f, cnt in groups.items():
            if f in dict_lookup:
                canon_by_fold[f] = dict_lookup[f]
            else:
                canon_by_fold[f] = sorted(cnt.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
        cat_maps[c] = canon_by_fold
        for i in range(n):
            raw = str(rows[i][j]).strip()
            if V.is_blank_token(raw):
                continue
            new = canon_by_fold.get(raw.casefold(), " ".join(raw.split()))
            if new != raw:
                norm_val[i][j] = new
                changes.append({
                    "row_id": i + 1, "locator": locs[i], "field": c,
                    "old": raw, "new": new, "rule_id": "R03_normalize_category",
                    "reason": "分类标签空白/大小写不一致，归一为数据字典标准类别（或最高频写法）",
                })

    # ---------- 3) 缺失状态（blank vs sentinel），不插补 ----------
    missing_cells: list[dict] = []
    missing_state: dict[tuple[int, int], str] = {}
    parsed_grid: list[list[object]] = [[None] * len(cols) for _ in range(n)]
    for j, c in enumerate(cols):
        t = types[c]
        for i in range(n):
            raw = str(norm_val[i][j]).strip()
            if t == "numeric":
                if V.is_blank_token(raw):
                    missing_cells.append({"row_id": i + 1, "locator": locs[i], "field": c,
                                          "state": "blank", "raw_value": raw})
                    missing_state[(i, j)] = "blank"
                    norm_val[i][j] = ""
                    parsed_grid[i][j] = None
                    continue
                f = V.parse_number(raw)
                if f is not None and V.is_sentinel_number(f):
                    missing_cells.append({"row_id": i + 1, "locator": locs[i], "field": c,
                                          "state": "sentinel", "raw_value": raw})
                    missing_state[(i, j)] = "sentinel"
                    norm_val[i][j] = ""
                    parsed_grid[i][j] = None
                    continue
                parsed_grid[i][j] = f
            elif t == "datetime":
                if V.is_blank_token(raw):
                    missing_cells.append({"row_id": i + 1, "locator": locs[i], "field": c,
                                          "state": "blank", "raw_value": raw})
                    missing_state[(i, j)] = "blank"
                    norm_val[i][j] = ""
                    parsed_grid[i][j] = None
                else:
                    d = try_date(raw)
                    if d is None:
                        parsed_grid[i][j] = None
                    else:
                        parsed_grid[i][j] = d
                        iso = d.isoformat()
                        if iso != raw:
                            changes.append({
                                "row_id": i + 1, "locator": locs[i], "field": c, "old": raw,
                                "new": iso, "rule_id": "R02_normalize_datetime",
                                "reason": "日期/时间统一为 ISO 8601（保留原时区，不猜测时区）",
                            })
                            norm_val[i][j] = iso
            else:  # categorical / empty
                if V.is_blank_token(raw):
                    missing_cells.append({"row_id": i + 1, "locator": locs[i], "field": c,
                                          "state": "blank", "raw_value": raw})
                    missing_state[(i, j)] = "blank"
                    parsed_grid[i][j] = None
                    if t == "categorical":
                        # 分类缺失保持空串（作图时按缺失排除，不补“众数/Unknown”伪类别）
                        norm_val[i][j] = ""
                else:
                    parsed_grid[i][j] = raw

    # ---------- 4) 完全重复整行（归一化后逐列同值） ----------
    # 重复口径优先按数据字典/材料声明；材料未声明时：宽表(>=4列)按重复转写去重，窄表(<=3列)按重复观测只标记，
    # 避免把只有 2–3 列的频数表/长表里的合法重复观测误删。
    qc_text = json.dumps(dictionary.get("qc_rules") or [], ensure_ascii=False).lower()
    if keep_duplicates:
        dup_policy = "flag_only"
        dup_policy_src = "cli --keep-duplicates"
    elif any(k in qc_text for k in ("去重", "保留首次", "删除重复", "drop duplicate", "remove duplicate",
                                    "deduplicat", "keep first", "one copy", "保留一条")):
        dup_policy = "drop_exact_keep_first"
        dup_policy_src = "dictionary qc_rules"
    elif any(k in qc_text for k in ("仅标记", "只标记", "保留全部", "do not drop", "flag only", "keep all")):
        dup_policy = "flag_only"
        dup_policy_src = "dictionary qc_rules"
    elif len(cols) >= 4:
        dup_policy = "drop_exact_keep_first"
        dup_policy_src = "default: wide table (>=4 columns) exact duplicates treated as transcription duplicates"
    else:
        dup_policy = "flag_only"
        dup_policy_src = "default: narrow table (<=3 columns) duplicates may be true replicates"

    # ---------- 4) 完全重复整行（归一化后逐列同值） ----------
    def row_key(i: int) -> tuple:
        key = []
        for j, c in enumerate(cols):
            v = parsed_grid[i][j]
            if v is None:
                key.append(("<MISS>",))
            elif isinstance(v, float):
                key.append(("num", f"{v:.10g}"))
            elif isinstance(v, _dt.datetime):
                key.append(("dt", v.isoformat()))
            else:
                key.append(("str", str(v)))
        return tuple(key)

    first_seen: dict[tuple, int] = {}
    dup_groups: dict[int, list[int]] = defaultdict(list)
    for i in range(n):
        k = row_key(i)
        if k in first_seen:
            dup_groups[first_seen[k]].append(i)
        else:
            first_seen[k] = i
    dropped: list[dict] = []
    duplicate_flags: list[dict] = []
    keep_mask = [True] * n
    for kept_i, dup_is in dup_groups.items():
        for d in dup_is:
            duplicate_flags.append({"kept_row_id": kept_i + 1, "duplicate_row_id": d + 1,
                                    "kept_locator": locs[kept_i], "duplicate_locator": locs[d],
                                    "rule_id": "R04_exact_duplicate_row"})
            if dup_policy == "drop_exact_keep_first":
                keep_mask[d] = False
                dropped.append({"kept_row_id": kept_i + 1, "dropped_row_id": d + 1,
                                "kept_locator": locs[kept_i], "dropped_locator": locs[d],
                                "rule_id": "R04_drop_exact_duplicate",
                                "reason": "归一化后与保留行逐列完全相同；按‘重复转写保留首次出现’去重（可用 --keep-duplicates 改为仅标记）"})
    if dup_groups:
        notes.append(f"检测到 {len(dup_groups)} 组完全重复（共 {len(duplicate_flags)} 行副本）；"
                     + (f"按口径（{dup_policy_src}）已去重删除 {len(dropped)} 行并逐行登记 locator"
                        if dup_policy == "drop_exact_keep_first" else
                        f"按口径（{dup_policy_src}）仅标记未删除，全部保留在分析集"))
    else:
        notes.append("未检测到完全重复整行")

    # ---------- 5) 写出 prepared_data.csv ----------
    kept_idx = [i for i in range(n) if keep_mask[i]]
    prep_path = os.path.join(work_dir, "prepared_data.csv")
    with open(prep_path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["_source_row"] + cols)
        for i in kept_idx:
            w.writerow([locs[i]] + [norm_val[i][j] for j in range(len(cols))])
    V.write_json(os.path.join(work_dir, "prepare_report.json"), {
        "status": "ok", "source": main["path"], "source_kind": main.get("kind"),
        "table": main.get("table"), "encoding": tb.get("encoding"), "delimiter": tb.get("delimiter"),
        "sheet": tb.get("sheet"), "raw_rows": n, "analysis_rows": len(kept_idx),
        "dropped_duplicates": len(dropped), "kept_duplicates": len(duplicate_flags) - len(dropped),
        "duplicate_policy": dup_policy, "duplicate_policy_source": dup_policy_src,
        "row_accounting": {"raw_rows": n, "kept_analysis_rows": len(kept_idx),
                           "dropped_duplicates": len(dropped),
                           "conserved": n == len(kept_idx) + len(dropped)},
        "notes": notes,
        "_pending_profile": True,
    })

    # 其余文件先用占位，稍后 profile 完成后重写完整 report
    write_csv = _write_csv

    write_csv(os.path.join(work_dir, "change_log.csv"),
              ["row_id", "locator", "field", "old", "new", "rule_id", "reason"], changes)
    write_csv(os.path.join(work_dir, "dropped_rows.csv"),
              ["kept_row_id", "dropped_row_id", "kept_locator", "dropped_locator", "rule_id", "reason"], dropped)
    write_csv(os.path.join(work_dir, "duplicate_flags.csv"),
              ["kept_row_id", "duplicate_row_id", "kept_locator", "duplicate_locator", "rule_id"], duplicate_flags)
    write_csv(os.path.join(work_dir, "missing_report.csv"),
              ["row_id", "locator", "field", "state", "raw_value"], missing_cells)

    # ---------- 6) 字段级 profile（按清洗后表重算） ----------
    profile = []
    for j, c in enumerate(cols):
        vals = [parsed_grid[i][j] for i in kept_idx]
        col_n = len(vals)
        miss_blank_analysis = sum(1 for i in kept_idx if missing_state.get((i, j)) == "blank")
        miss_sent_analysis = sum(1 for i in kept_idx if missing_state.get((i, j)) == "sentinel")
        valid = [v for v in vals if v is not None]
        ent = {
            "field": c, "inferred_type": types[c], "n_rows": col_n,
            "n_valid": len(valid), "n_missing_blank": miss_blank_analysis,
            "n_missing_sentinel": miss_sent_analysis,
            "missing_rate": round((col_n - len(valid)) / col_n, 6) if col_n else None,
            "unit": (dict_fields.get(c, {}) or {}).get("unit") or (dictionary.get("units") or {}).get(c),
            "unit_unknown": not bool((dict_fields.get(c, {}) or {}).get("unit")
                                     or (dictionary.get("units") or {}).get(c)),
            "label": (dict_fields.get(c, {}) or {}).get("label") or c,
            "label_en": (dict_fields.get(c, {}) or {}).get("label_en") or None,
            "label_zh": (dict_fields.get(c, {}) or {}).get("label_zh") or None,
        }
        if types[c] == "numeric":
            xs = [float(v) for v in valid]
            if xs:
                q1, q3 = _quantile(xs, 0.25), _quantile(xs, 0.75)
                iqr = (q3 - q1) if (q1 is not None and q3 is not None) else None
                lo = q1 - 1.5 * iqr if iqr is not None else None
                hi = q3 + 1.5 * iqr if iqr is not None else None
                out_n = sum(1 for x in xs if lo is not None and (x < lo or x > hi))
                ent.update({
                    "min": min(xs), "max": max(xs), "mean": round(sum(xs) / len(xs), 6),
                    "sd": round(_sd(xs), 6) if _sd(xs) is not None else None,
                    "median": _median(xs), "q1": q1, "q3": q3, "iqr": iqr,
                    "outlier_count_iqr": out_n, "outlier_policy": "only_flagged_not_removed",
                    "constant": len(set(xs)) <= 1,
                    "unique_count": len(set(xs)),
                })
            else:
                ent.update({"unique_count": 0, "note": "整列缺失/不可用"})
        elif types[c] in ("categorical", "empty"):
            cnt = Counter(str(v) for v in valid)
            ent["unique_count"] = len(cnt)
            ent["top_values"] = cnt.most_common(8)
            ent["constant"] = len(cnt) <= 1
        elif types[c] == "datetime":
            ent["unique_count"] = len(set(valid))
            if valid:
                ent["min"] = min(valid).isoformat()
                ent["max"] = max(valid).isoformat()
        profile.append(ent)

    V.write_json(os.path.join(work_dir, "prepare_report.json"), {
        "status": "ok", "source": main["path"], "source_kind": main.get("kind"),
        "table": main.get("table"), "encoding": tb.get("encoding"), "delimiter": tb.get("delimiter"),
        "sheet": tb.get("sheet"), "raw_rows": n, "analysis_rows": len(kept_idx),
        "dropped_duplicates": len(dropped), "kept_duplicates": len(duplicate_flags) - len(dropped),
        "duplicate_policy": dup_policy, "duplicate_policy_source": dup_policy_src,
        "row_accounting": {"raw_rows": n, "kept_analysis_rows": len(kept_idx),
                           "dropped_duplicates": len(dropped),
                           "conserved": n == len(kept_idx) + len(dropped)},
        "missing_total": {
            "blank": sum(1 for m in missing_cells if m["state"] == "blank"),
            "sentinel": sum(1 for m in missing_cells if m["state"] == "sentinel"),
            "policy": "no_imputation; excluded pairwise from plots/statistics",
        },
        "category_maps": cat_maps,
        "changes_count": len(changes),
        "notes": notes,
        "profile": profile,
        "columns": cols,
        "schema_harmonization": {"renamed": schema_map, "headerless": bool(tb.get("headerless"))},
    })
    print(f"[prepare] {main['path']}: 原始 {n} 行 → 分析 {len(kept_idx)} 行（去重 {len(dropped)} 行）；"
          f"缺失 blank={sum(1 for m in missing_cells if m['state']=='blank')} "
          f"sentinel={sum(1 for m in missing_cells if m['state']=='sentinel')}（不插补）；"
          f"类别/日期归一改动 {len(changes)} 格")
    return V.read_json(os.path.join(work_dir, "prepare_report.json"), {})


def _count_missing(norm_val, cols, c, kept_idx, parsed_grid, t) -> dict:
    j = cols.index(c)
    out = {"blank": 0, "sentinel": 0}
    for i in kept_idx:
        if parsed_grid[i][j] is not None:
            continue
        # 区分：数值列里原始写法是哨兵还是空串
        raw = str(norm_val[i][j]).strip()
        if t == "numeric" and raw and V.is_sentinel_number(V.parse_number(raw)):
            out["sentinel"] += 1
        else:
            out["blank"] += 1
    return out


def _write_csv(path: str, header: list[str], rows: list[dict]):
    V.ensure_dir(os.path.dirname(os.path.abspath(path)) or ".")
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        for r in rows:
            w.writerow([r.get(h, "") for h in header])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--keep-duplicates", action="store_true",
                    help="只标记重复行不去重（真实实验重复场景）")
    a = ap.parse_args()
    prepare(a.work, keep_duplicates=a.keep_duplicates)


if __name__ == "__main__":
    main()
