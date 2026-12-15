#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""stats_core —— 统计分析与结果解读的核心库（确定性、无隐式插补）。

职责
----
1. 读表（CSV/TSV/XLSX/SQLite）与数据字典（JSON/YAML），按字典单位/物理域/QC 规则清洗：
   区分缺失状态、识别哨兵/空白/越界/重复，不插补，逐格留痕。
2. 识别分析设计（两组/多组/配对/相关/分类关联），按先验规则做前提检验后**自动选方法**，
   同时报告敏感性对照，避免"反复换方法凑显著"。
3. 计算描述统计、前提检验、检验统计量/自由度/p 值、效应量及其 95% CI、关键估计的 95% CI。
4. 生成结构化结果、可读解释、不确定性与数据来源定位。

约定
----
- 显著性水平 alpha=0.05；bootstrap 固定随机种子 SEED=20261214（可复跑）。
- 不填缺失、不删异常（异常只标记并在敏感性中说明）；完全重复行默认保留首条并登记。
- 所有输出均为 JSON 可序列化的 Python 基本类型（numpy 标量统一转 float/int）。
"""
from __future__ import annotations

import json
import math
import os
import re
import sqlite3
import sys
import unicodedata

import numpy as np
from scipy import stats

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cleanlib as cl  # noqa: E402

SEED = 20261214
ALPHA = 0.05
BOOT_DEFAULT = 2000
Z_CRIT = 1.959963984540054

MISSING_STATES = ("sentinel", "blank", "nd", "lod", "text", "out_of_range", "unit_unknown")
STATE_LABEL = {
    "number": "数值", "true_zero": "真值0", "sentinel": "哨兵/非法值",
    "blank": "录入缺失(blank)", "nd": "未检测(ND)", "lod": "低于检出限(<LOD)",
    "text": "非数值文本", "out_of_range": "越出物理可行域", "unit_unknown": "单位未知/不匹配",
}


# ============================================================ 基础工具

def fnum(v, nd=None):
    """转成 JSON 友好的 float（None/NaN/Inf → None）。"""
    if v is None:
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    if math.isnan(x) or math.isinf(x):
        return None
    return round(x, nd) if nd is not None else x


def _clean_label(v) -> str:
    if v is None:
        return ""
    return cl.strip_text(str(v))


def _norm_key(s) -> str:
    return re.sub(r"[^a-z0-9]+", "_", unicodedata.normalize("NFKC", str(s)).strip().lower()).strip("_")


def _find_col(columns: list[str], name: str) -> str | None:
    if not name:
        return None
    if name in columns:
        return name
    low = _norm_key(name)
    for c in columns:
        if _norm_key(c) == low:
            return c
    for c in columns:
        if low and (low in _norm_key(c) or _norm_key(c) in low):
            return c
    return None


# ============================================================ 读入

def read_any_table(path: str) -> dict:
    """读 CSV/TSV/XLSX/JSON/SQLite，统一返回 {header, rows, line_numbers, meta}。"""
    ext = os.path.splitext(path)[1].lower()
    if ext in (".sqlite", ".sqlite3", ".db"):
        return read_sqlite(path)
    if ext in (".csv", ".tsv", ".txt", ".xlsx", ".xls", ".xlsm", ".json"):
        return cl.read_table(path)
    raise RuntimeError(f"不支持的表文件类型: {ext or '<无扩展名>'}")


def read_sqlite(path: str) -> dict:
    """只读打开 SQLite，列目录并选行数最多的表（多表写进 meta 供人工确认）。"""
    uri = "file:" + os.path.abspath(path).replace("\\", "/") + "?mode=ro"
    con = sqlite3.connect(uri, uri=True)
    try:
        cur = con.cursor()
        names = [r[0] for r in cur.execute(
            "SELECT name FROM sqlite_master WHERE type IN ('table','view') "
            "AND name NOT LIKE 'sqlite_%' ORDER BY name").fetchall()]
        info = []
        for n in names:
            try:
                cnt = cur.execute(f'SELECT COUNT(*) FROM "{n}"').fetchone()[0]
            except sqlite3.Error:
                cnt = -1
            info.append({"table": n, "rows": int(cnt)})
        if not info:
            raise RuntimeError("SQLite 数据库里没有可读的表/视图")
        chosen = sorted(info, key=lambda x: (-x["rows"], x["table"]))[0]["table"]
        cur.execute(f'SELECT * FROM "{chosen}"')
        header = [d[0] for d in cur.description]
        raw_rows = cur.fetchall()
        rows = [["" if v is None else str(v) for v in r] for r in raw_rows]
        meta = {
            "path": os.path.abspath(path), "ext": ".sqlite", "sha256": cl.sha256(path),
            "bytes": os.path.getsize(path), "tables": info, "table_chosen": chosen,
            "encoding": "sqlite-utf8", "header_line": 1, "preamble": [],
            "blank_rows_skipped": [], "null_to_blank": True,
        }
        return {"header": header, "rows": rows, "meta": meta,
                "line_numbers": list(range(1, len(rows) + 1))}
    finally:
        con.close()


# ============================================================ 字典

def _load_structured(path: str) -> dict:
    """读 JSON / YAML 字典；没有 PyYAML 时用内置缩进解析器兜底。"""
    ext = os.path.splitext(path)[1].lower()
    text = open(path, encoding="utf-8-sig", errors="replace").read()
    if ext == ".json":
        try:
            obj = json.loads(text)
            return obj if isinstance(obj, dict) else {"_value": obj}
        except json.JSONDecodeError:
            pass
    try:
        import yaml  # type: ignore
        obj = yaml.safe_load(text)
        return obj if isinstance(obj, dict) else {"_value": obj}
    except Exception:
        pass
    return _mini_yaml(text)


def _mini_yaml(text: str) -> dict:
    """极简缩进 YAML 解析：支持 key: value、嵌套缩进、行内 [a,b] 与 {k:v}、列表 '-'。"""
    root: dict = {}
    stack = [(-1, root)]

    def scalar(s):
        s = s.strip()
        if s in ("", "~", "null", "Null", "NULL"):
            return None
        if s.lower() in ("true", "false"):
            return s.lower() == "true"
        if (s.startswith("[") and s.endswith("]")) or (s.startswith("{") and s.endswith("}")):
            try:
                return json.loads(s.replace("'", '"'))
            except json.JSONDecodeError:
                inner = s[1:-1].strip()
                if s.startswith("["):
                    return [scalar(x) for x in inner.split(",")] if inner else []
                out = {}
                for kv in inner.split(","):
                    if ":" in kv:
                        k, v = kv.split(":", 1)
                        out[k.strip()] = scalar(v)
                return out
        if (s.startswith('"') and s.endswith('"')) or (s.startswith("'") and s.endswith("'")):
            return s[1:-1]
        try:
            return int(s)
        except ValueError:
            try:
                return float(s)
            except ValueError:
                return s

    for raw in text.splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        line = raw.strip()
        while len(stack) > 1 and indent <= stack[-1][0]:
            stack.pop()
        parent = stack[-1][1]
        if line.startswith("- "):
            item = line[2:].strip()
            if isinstance(parent, list):
                parent.append(scalar(item))
            continue
        if ":" not in line:
            continue
        key, val = line.split(":", 1)
        key = key.strip().strip('"').strip("'")
        val = val.strip()
        if val == "":
            # 看下一行决定 list / dict
            nxt = None
            lines = text.splitlines()
            idx = lines.index(raw)
            for ln in lines[idx + 1:]:
                if ln.strip():
                    nxt = ln.strip()
                    break
            child = [] if (nxt and nxt.startswith("- ")) else {}
            parent[key] = child
            stack.append((indent, child))
        else:
            parent[key] = scalar(val)
    return root


def load_dictionary(path: str | None) -> dict:
    """归一化数据字典：units / bounds / roles / tokens / primary_key / notes。"""
    out = {"raw_path": os.path.abspath(path) if path else None, "units": {},
           "bounds": {}, "roles": {}, "tokens": {}, "primary_key": None,
           "qc_rules": [], "notes": [], "fields_raw": {}}
    if not path or not os.path.isfile(path):
        out["notes"].append("未提供数据字典：单位/范围/角色未知，按内容推断并在 uncertainty 中标注")
        return out
    try:
        d = _load_structured(path)
    except Exception as e:  # 字典损坏不静默
        out["notes"].append(f"数据字典读取失败: {e}")
        return out

    # tokens（哨兵/空白/ND/LOD）
    for key in ("tokens", "fault_tokens", "missing_tokens"):
        if isinstance(d.get(key), dict):
            for k, v in d[key].items():
                if isinstance(v, list):
                    out["tokens"][str(k)] = [str(x) for x in v]

    if isinstance(d.get("units"), dict):
        for k, v in d["units"].items():
            if v is not None:
                out["units"][str(k)] = str(v)
    bounds = d.get("physical_bounds") or d.get("bounds") or d.get("ranges")
    if isinstance(bounds, dict):
        for k, v in bounds.items():
            if isinstance(v, (list, tuple)) and len(v) == 2:
                out["bounds"][str(k)] = [float(v[0]), float(v[1])]
            elif isinstance(v, dict):
                lo = v.get("min", v.get("lower", v.get("lo")))
                hi = v.get("max", v.get("upper", v.get("hi")))
                if lo is not None and hi is not None:
                    out["bounds"][str(k)] = [float(lo), float(hi)]
    if isinstance(d.get("roles"), dict):
        out["roles"].update({str(k): str(v) for k, v in d["roles"].items()})

    # 逐字段写法：fields / columns / variables
    fields = d.get("fields") or d.get("columns") or d.get("variables")
    if isinstance(fields, dict):
        items = fields.items()
    elif isinstance(fields, list):
        items = []
        for f in fields:
            if isinstance(f, dict):
                name = f.get("name") or f.get("field") or f.get("column") or f.get("id")
                if name:
                    items.append((name, f))
    else:
        items = []
    for name, spec in items:
        name = str(name)
        if not isinstance(spec, dict):
            continue
        out["fields_raw"][name] = spec
        if spec.get("unit") and name not in out["units"]:
            out["units"][name] = str(spec["unit"])
        if name not in out["bounds"]:
            rng = spec.get("bounds") or spec.get("range") or spec.get("domain")
            lo = spec.get("min", spec.get("minimum"))
            hi = spec.get("max", spec.get("maximum"))
            if isinstance(rng, (list, tuple)) and len(rng) == 2:
                out["bounds"][name] = [float(rng[0]), float(rng[1])]
            elif lo is not None and hi is not None:
                out["bounds"][name] = [float(lo), float(hi)]
        if spec.get("role") and name not in out["roles"]:
            out["roles"][name] = str(spec["role"])
        if spec.get("missing_tokens") and isinstance(spec["missing_tokens"], list):
            out["tokens"].setdefault("field_" + name, [str(x) for x in spec["missing_tokens"]])

    pk = d.get("primary_key")
    if isinstance(pk, str):
        low = pk.strip().lower()
        if pk.strip() and not any(w in low for w in ("无", "none", "没有")):
            # 只接受明确字段名/逗号分隔字段；描述性句子不当作主键
            parts = [p.strip() for p in re.split(r"[,，+/]", pk) if p.strip()]
            if parts and all(re.fullmatch(r"[A-Za-z_][\w]*", p) for p in parts):
                out["primary_key"] = parts
    elif isinstance(pk, list):
        out["primary_key"] = [str(x) for x in pk]

    if isinstance(d.get("qc_rules"), list):
        out["qc_rules"] = [r if isinstance(r, str) else json.dumps(r, ensure_ascii=False)
                           for r in d["qc_rules"]]
    elif isinstance(d.get("qc_rules"), str):
        out["qc_rules"] = [d["qc_rules"]]
    out["dataset"] = d.get("dataset") or d.get("title") or d.get("name")
    return out


# ============================================================ 清洗

def _dictionary_for_col(dictionary: dict, col: str) -> tuple[str | None, list[float] | None, str | None]:
    """按列名找单位/物理范围/角色（支持大小写、下划线/空格差异）。"""
    def pick(mapping):
        if col in mapping:
            return mapping[col]
        low = _norm_key(col)
        for k, v in mapping.items():
            if _norm_key(k) == low:
                return v
        return None
    return pick(dictionary.get("units") or {}), pick(dictionary.get("bounds") or {}), \
        pick(dictionary.get("roles") or {})


def _looks_numeric(rows: list[list[str]], j: int) -> bool:
    vals = [cl.strip_text(r[j]) if j < len(r) else "" for r in rows]
    nonempty = [v for v in vals if v != "" and v.lower() not in
                ("na", "n/a", "null", "nan", "-", "—", "nd", "-999", "-9999")]
    if not nonempty:
        return False
    ok = 0
    for v in nonempty[:300]:
        dec, _ = cl.parse_number(v)
        if dec is not None:
            ok += 1
    return ok / max(1, len(nonempty)) >= 0.8


def clean_dataset(table_path: str, dictionary: dict, table_label: str | None = None,
                  duplicate_policy: str = "drop_exact") -> dict:
    """按字典清洗表格并逐格留痕。返回清洗结果 + 大量审计字段。"""
    tbl = read_any_table(table_path)
    header = [cl.strip_text(h) for h in tbl["header"]]
    rows = tbl["rows"]
    line_numbers = tbl.get("line_numbers") or list(range(2, len(rows) + 2))
    table_label = table_label or os.path.basename(table_path)

    # 表头去重/空名
    seen: dict[str, int] = {}
    fixed_header = []
    header_changes = []
    for j, h in enumerate(header):
        name = h if h else f"col_{j + 1}"
        if name in seen:
            seen[name] += 1
            new = f"{name}_{seen[name]}"
            header_changes.append({"index": j, "old": h, "new": new, "rule": "header_dedup"})
            name = new
        else:
            seen[name] = 1
        fixed_header.append(name)
    header = fixed_header

    # 列类型判定
    col_types: dict[str, str] = {}
    for j, col in enumerate(header):
        unit, bounds, role = _dictionary_for_col(dictionary, col)
        is_num = unit is not None or bounds is not None or _looks_numeric(rows, j)
        if role and str(role).lower() in ("group", "class", "category", "label", "treatment", "arm"):
            # 字典明确说分类，且不是明显连续数值
            uniq = {cl.strip_text(r[j]) for r in rows if j < len(r) and cl.strip_text(r[j])}
            if len(uniq) <= 12:
                is_num = False
        col_types[col] = "numeric" if is_num else "category"

    # 分类标签规范化映射：同义的大小写/空白变体归到出现最多的规范写法（R10，可回查）
    cat_canon: dict[str, dict[str, str]] = {}
    for j, col in enumerate(header):
        if col_types[col] != "category":
            continue
        counts: dict[str, dict[str, int]] = {}
        first_pos: dict[str, dict[str, int]] = {}
        for k, r in enumerate(rows):
            s0 = cl.strip_text(r[j]) if j < len(r) else ""
            if s0 == "":
                continue
            low0 = s0.casefold()
            counts.setdefault(low0, {})
            counts[low0][s0] = counts[low0].get(s0, 0) + 1
            first_pos.setdefault(low0, {}).setdefault(s0, k)
        mapping: dict[str, str] = {}
        for low0, cnt in counts.items():
            # 出现次数最多者优先；并列取最早出现者
            canon0 = sorted(cnt.items(), key=lambda kv: (-kv[1], first_pos[low0][kv[0]]))[0][0]
            mapping[low0] = canon0
        cat_canon[col] = mapping

    tokens = cl.DEFAULT_TOKENS.copy()
    for k, v in (dictionary.get("tokens") or {}).items():
        kk = k.lower()
        if "sentinel" in kk:
            tokens["sentinel"] = v
        elif "blank" in kk or "missing" in kk:
            tokens["blank"] = v
        elif kk == "nd" or "nd_token" in kk:
            tokens["nd"] = v
        elif "lod" in kk:
            tokens["lod"] = v
    # 字典 qc_rules 文本里提到的哨兵值补进 token
    qc_text = " ".join(dictionary.get("qc_rules") or [])
    for m in re.findall(r"(?<![\w.])-9{3,}(?:\.0)?", qc_text):
        if m not in tokens["sentinel"]:
            tokens["sentinel"].append(m)

    change_log: list[dict] = []
    missing_cells: list[dict] = []
    out_of_bounds: list[dict] = []
    state_counts: dict[str, dict[str, int]] = {c: {} for c in header}
    parsed_rows: list[dict] = []
    field_decimals: dict[str, int] = {}

    for i, raw_row in enumerate(rows):
        # 补齐短行 / 截断长行（记录）
        if len(raw_row) < len(header):
            raw_row = list(raw_row) + [""] * (len(header) - len(raw_row))
            change_log.append({"row": i + 1, "locator": f"{table_label}#L{line_numbers[i]}",
                               "field": "<row>", "old": "<short row>", "new": "<padded blank>",
                               "rule_id": "R01_row_width", "action": "pad_blank"})
        elif len(raw_row) > len(header):
            raw_row = list(raw_row[:len(header)])
            change_log.append({"row": i + 1, "locator": f"{table_label}#L{line_numbers[i]}",
                               "field": "<row>", "old": "<extra cells>", "new": "<truncated>",
                               "rule_id": "R01_row_width", "action": "truncate"})
        row_obj: dict = {}
        locator = f"{table_label}#L{line_numbers[i]}"
        for j, col in enumerate(header):
            raw = raw_row[j] if j < len(raw_row) else ""
            ctype = col_types[col]
            if ctype == "numeric":
                state, dec, info = cl.classify_cell(raw, tokens, numeric_field=True)
                unit, bounds, _role = _dictionary_for_col(dictionary, col)
                if state in ("number", "true_zero"):
                    # 单位后缀：匹配目标单位则剥离；不匹配/未声明则拒绝并保留原值语义
                    if info.get("unit"):
                        suffix_key = cl.unit_key(info["unit"]) if hasattr(cl, "unit_key") else str(info["unit"]).lower()
                        target_key = cl.unit_key(unit) if (unit and hasattr(cl, "unit_key")) else str(unit or "").lower()
                        if unit and suffix_key == target_key:
                            change_log.append({"row": i + 1, "locator": locator, "field": col,
                                               "old": cl.strip_text(raw), "new": f"{dec} {unit}",
                                               "rule_id": "R02_unit_suffix", "action": "strip_redundant_unit"})
                        else:
                            state_counts[col]["unit_unknown"] = state_counts[col].get("unit_unknown", 0) + 1
                            missing_cells.append({"row": i + 1, "locator": locator, "field": col,
                                                  "raw": cl.strip_text(raw), "state": "unit_unknown"})
                            change_log.append({"row": i + 1, "locator": locator, "field": col,
                                               "old": cl.strip_text(raw), "new": "",
                                               "rule_id": "R02_unit_unknown", "action": "flag_and_exclude"})
                            row_obj[col] = None
                            continue
                    val = float(dec)
                    # 物理可行域：越界值不参与统计（不静默保留，也不插补）
                    if bounds is not None and not (bounds[0] <= val <= bounds[1]):
                        state_counts[col]["out_of_range"] = state_counts[col].get("out_of_range", 0) + 1
                        out_of_bounds.append({"row": i + 1, "locator": locator, "field": col,
                                              "value": val, "bounds": list(bounds),
                                              "rule": "physical_bounds"})
                        missing_cells.append({"row": i + 1, "locator": locator, "field": col,
                                              "raw": repr(val), "state": "out_of_range"})
                        change_log.append({"row": i + 1, "locator": locator, "field": col,
                                           "old": repr(val), "new": "",
                                           "rule_id": "R03_physical_bounds", "action": "flag_and_exclude"})
                        row_obj[col] = None
                        continue
                    canonical = cl.fmt_number(dec)
                    if cl.strip_text(raw) != canonical and not info.get("unit"):
                        change_log.append({"row": i + 1, "locator": locator, "field": col,
                                           "old": cl.strip_text(raw), "new": canonical,
                                           "rule_id": "R04_number_normalize", "action": "normalize_number"})
                    if state == "true_zero":
                        state_counts[col]["true_zero"] = state_counts[col].get("true_zero", 0) + 1
                    else:
                        state_counts[col]["number"] = state_counts[col].get("number", 0) + 1
                    if info.get("decimals") is not None:
                        field_decimals[col] = max(field_decimals.get(col, 0), int(info["decimals"]))
                    row_obj[col] = val
                else:
                    # 缺失/非法：登记状态，保持空，不插补
                    st = state if state in MISSING_STATES else "text"
                    state_counts[col][st] = state_counts[col].get(st, 0) + 1
                    missing_cells.append({"row": i + 1, "locator": locator, "field": col,
                                          "raw": cl.strip_text(raw), "state": st})
                    if cl.strip_text(raw) != "":
                        change_log.append({"row": i + 1, "locator": locator, "field": col,
                                           "old": cl.strip_text(raw), "new": "",
                                           "rule_id": {"sentinel": "R05_sentinel_to_missing",
                                                       "blank": "R06_blank_to_missing",
                                                       "nd": "R06_blank_to_missing",
                                                       "lod": "R06_blank_to_missing",
                                                       "text": "R07_text_to_missing"}.get(st, "R07_text_to_missing"),
                                           "action": f"set_missing:{st}"})
                    row_obj[col] = None
            else:
                s = cl.strip_text(raw)
                low = s.casefold()
                blank_tokens = {cl.strip_text(t).casefold() for t in tokens["blank"]}
                if s == "" or low in blank_tokens:
                    state_counts[col]["blank"] = state_counts[col].get("blank", 0) + 1
                    missing_cells.append({"row": i + 1, "locator": locator, "field": col,
                                          "raw": s, "state": "blank"})
                    if s != "":
                        change_log.append({"row": i + 1, "locator": locator, "field": col,
                                           "old": s, "new": "", "rule_id": "R06_blank_to_missing",
                                           "action": "set_missing:blank"})
                    row_obj[col] = None
                else:
                    if s != raw:
                        change_log.append({"row": i + 1, "locator": locator, "field": col,
                                           "old": str(raw), "new": s,
                                           "rule_id": "R08_whitespace_normalize",
                                           "action": "normalize_whitespace"})
                    canon = (cat_canon.get(col) or {}).get(s.casefold(), s)
                    if canon != s:
                        change_log.append({"row": i + 1, "locator": locator, "field": col,
                                           "old": s, "new": canon,
                                           "rule_id": "R10_category_canonicalize",
                                           "action": "canonicalize_label"})
                        s = canon
                    state_counts[col]["number"] = state_counts[col].get("number", 0) + 1
                    row_obj[col] = s
        row_obj["__locator__"] = locator
        row_obj["__row__"] = i + 1
        parsed_rows.append(row_obj)

    # ---- 完全重复行去重（按清洗后整行内容，不含 locator）
    dropped_rows: list[dict] = []
    kept_rows: list[dict] = []
    first_seen: dict[tuple, dict] = {}
    dup_groups = 0
    for r in parsed_rows:
        key = tuple(("" if r[c] is None else
                     (f"{r[c]:.12g}" if col_types[c] == "numeric" else str(r[c])))
                    for c in header)
        if key in first_seen and duplicate_policy == "drop_exact":
            first = first_seen[key]
            dropped_rows.append({"row": r["__row__"], "locator": r["__locator__"],
                                 "kept_row": first["__row__"], "kept_locator": first["__locator__"],
                                 "rule_id": "R09_exact_duplicate", "reason": "清洗后整行完全相同"})
            continue
        if key in first_seen:
            dup_groups += 1
            dropped_rows.append({"row": r["__row__"], "locator": r["__locator__"],
                                 "kept_row": first_seen[key]["__row__"],
                                 "kept_locator": first_seen[key]["__locator__"],
                                 "rule_id": "R09_exact_duplicate_flag_only", "reason": "重复但按 flag_only 保留"})
        else:
            first_seen[key] = r
            dup_groups += 1
        kept_rows.append(r)

    # ---- 物理范围/字段级盘点
    field_profile = []
    for col in header:
        vals = [r[col] for r in kept_rows if r[col] is not None] if col_types[col] == "numeric" else \
               [r[col] for r in kept_rows if r[col] is not None]
        n_total = len(kept_rows)
        n_missing = sum(count for st, count in state_counts[col].items()
                        if st in MISSING_STATES or st in ("sentinel", "blank", "nd", "lod", "text"))
        rec = {
            "field": col, "type": col_types[col],
            "unit": _dictionary_for_col(dictionary, col)[0],
            "n_rows": n_total, "n_valid": n_total - n_missing, "n_missing": n_missing,
            "missing_rate": round(n_missing / n_total, 6) if n_total else None,
            "states": dict(sorted(state_counts[col].items())),
        }
        if col_types[col] == "numeric" and vals:
            arr = np.asarray(vals, dtype=float)
            rec.update({
                "n": int(arr.size), "mean": fnum(arr.mean()), "median": fnum(np.median(arr)),
                "sd": fnum(arr.std(ddof=1)) if arr.size > 1 else None,
                "min": fnum(arr.min()), "max": fnum(arr.max()),
            })
        elif col_types[col] == "category":
            from collections import Counter
            cnt = Counter(vals)
            rec["n_levels"] = len(cnt)
            rec["levels_top"] = [{"level": k, "n": int(v)} for k, v in cnt.most_common(10)]
        field_profile.append(rec)

    # 清洗表输出（数值保留原始小数位；缺失写空）
    out_header = list(header)
    out_rows = []
    for r in kept_rows:
        row_out = []
        for col in header:
            v = r[col]
            if v is None:
                row_out.append("")
            elif col_types[col] == "numeric":
                d = field_decimals.get(col)
                if float(v).is_integer() and d == 0:
                    row_out.append(str(int(v)))
                elif d is not None and d <= 8:
                    row_out.append(f"{float(v):.{d}f}".rstrip("0").rstrip(".") if d > 0 else str(int(round(float(v)))))
                else:
                    row_out.append(f"{float(v):.12g}")
            else:
                row_out.append(str(v))
        out_rows.append(row_out)

    clean_records = []
    for r in kept_rows:
        rec = {c: r[c] for c in header}
        rec["_locator"] = r["__locator__"]
        clean_records.append(rec)

    return {
        "header": header, "col_types": col_types, "records": clean_records,
        "out_header": out_header, "out_rows": out_rows,
        "change_log": change_log, "missing_cells": missing_cells,
        "out_of_bounds": out_of_bounds, "header_changes": header_changes,
        "dropped_rows": dropped_rows, "field_profile": field_profile,
        "meta": tbl.get("meta", {}), "line_numbers": line_numbers,
        "row_accounting": {
            "raw_rows": len(rows), "kept_rows": len(kept_rows),
            "dropped_rows": len(dropped_rows), "conserved": len(rows) == len(kept_rows) + len(dropped_rows),
            "duplicate_groups": dup_groups,
            "blank_rows_skipped": len((tbl.get("meta") or {}).get("blank_rows_skipped") or []),
            "preamble_lines": len((tbl.get("meta") or {}).get("preamble") or []),
        },
        "table_label": table_label, "dictionary": dictionary,
        "source_path": os.path.abspath(table_path),
    }


def numeric_column(clean: dict, col: str) -> list[tuple[int, float]]:
    """返回 [(行号, 值)]，缺失行不出现（不插补）。"""
    out = []
    for i, r in enumerate(clean["records"], 1):
        v = r.get(col)
        if isinstance(v, (int, float)) and v == v:
            out.append((i, float(v)))
    return out


def categorical_column(clean: dict, col: str) -> list[tuple[int, str]]:
    out = []
    for i, r in enumerate(clean["records"], 1):
        v = r.get(col)
        if v is not None and v != "":
            out.append((i, str(v)))
    return out


# ============================================================ 描述统计

def describe_array(values, unit=None, total_n=None) -> dict:
    arr = np.asarray([v for v in values if v is not None and not (isinstance(v, float) and math.isnan(v))],
                     dtype=float)
    n = int(arr.size)
    rec = {"n": n, "n_missing": (int(total_n) - n) if total_n is not None else None,
           "unit": unit, "mean": None, "median": None, "sd": None, "se": None,
           "q1": None, "q3": None, "iqr": None, "min": None, "max": None,
           "skewness": None, "kurtosis_excess": None}
    if n == 0:
        return rec
    rec.update({
        "mean": fnum(arr.mean()),
        "median": fnum(np.median(arr)),
        "min": fnum(arr.min()), "max": fnum(arr.max()),
        "q1": fnum(np.percentile(arr, 25, method="linear")),
        "q3": fnum(np.percentile(arr, 75, method="linear")),
    })
    if n > 1:
        sd = float(arr.std(ddof=1))
        rec["sd"] = fnum(sd)
        rec["se"] = fnum(sd / math.sqrt(n))
        rec["iqr"] = fnum(rec["q3"] - rec["q1"])
        if sd > 0:
            _t = float(stats.t.ppf(0.975, n - 1))
            _me = _t * sd / math.sqrt(n)
            rec["mean_ci95"] = [fnum(float(arr.mean()) - _me), fnum(float(arr.mean()) + _me)]
        else:
            rec["mean_ci95"] = [fnum(float(arr.mean())), fnum(float(arr.mean()))]
    if n > 2:
        with np.errstate(all="ignore"):
            rec["skewness"] = fnum(stats.skew(arr, bias=False)) if np.ptp(arr) > 0 else None
        if n > 3 and np.ptp(arr) > 0:
            rec["kurtosis_excess"] = fnum(stats.kurtosis(arr, bias=False, fisher=True))
    return rec


def descriptive_all(clean: dict) -> dict:
    out = {"columns": {}, "categorical": {}, "notes": []}
    dic = clean["dictionary"]
    for col in clean["header"]:
        unit = _dictionary_for_col(dic, col)[0]
        if clean["col_types"][col] == "numeric":
            vals = [r[col] for r in clean["records"]]
            out["columns"][col] = describe_array([v for v in vals if v is not None], unit=unit,
                                                 total_n=len(clean["records"]))
        else:
            vc = categorical_column(clean, col)
            counts: dict[str, int] = {}
            for _, v in vc:
                counts[v] = counts.get(v, 0) + 1
            out["categorical"][col] = {"n": len(vc), "levels": counts,
                                       "proportion": {k: round(v / max(1, len(vc)), 6)
                                                      for k, v in counts.items()}}
    return out


# ============================================================ 前提检验

def normality_check(values) -> dict:
    arr = np.asarray(values, dtype=float)
    n = int(arr.size)
    n_unique = int(np.unique(arr).size)
    res = {"test": "Shapiro-Wilk", "n": n, "statistic": None, "p_value": None,
           "pass": None, "alpha": ALPHA, "skewness": None, "note": ""}
    if n < 3:
        res["note"] = "样本量不足(n<3)，无法检验正态性，不适用参数方法"
        res["pass"] = False
        return res
    if n_unique < 2:
        res["note"] = "方差为零（常数），正态性检验不适用"
        res["pass"] = False
        return res
    with np.errstate(all="ignore"):
        res["skewness"] = fnum(stats.skew(arr, bias=False))
    if n <= 5000:
        stat, p = stats.shapiro(arr)
        res.update({"statistic": fnum(stat), "p_value": fnum(p), "pass": bool(p >= ALPHA)})
    else:
        # 大样本：Shapiro 上限 5000，确定性等距子样本 + 说明
        idx = np.linspace(0, n - 1, 5000).astype(int)
        stat, p = stats.shapiro(arr[idx])
        res.update({"statistic": fnum(stat), "p_value": fnum(p), "pass": bool(p >= ALPHA),
                    "note": f"n={n}>5000，Shapiro-Wilk 用确定性等距子样本 n=5000；同时报告偏度"})
    return res


def variance_check(groups: list[np.ndarray], normal_all: bool | None = None) -> dict:
    res = {"levene": None, "bartlett": None, "equal_var": None, "note": ""}
    valid = [g for g in groups if g.size >= 2]
    if len(valid) < 2:
        res["note"] = "有效组不足 2 个，无法检验方差齐性"
        return res
    if all(np.ptp(g) == 0 for g in valid):
        res["note"] = "所有组方差为零（常数），方差齐性不适用"
        return res
    try:
        stat, p = stats.levene(*valid, center="median")
        res["levene"] = {"center": "median (Brown-Forsythe)", "statistic": fnum(stat),
                         "p_value": fnum(p), "df_num": len(valid) - 1,
                         "df_den": int(sum(g.size for g in valid) - len(valid))}
    except Exception as e:
        res["levene"] = {"error": str(e)}
    if normal_all and all(np.ptp(g) > 0 for g in valid):
        try:
            stat_b, p_b = stats.bartlett(*valid)
            res["bartlett"] = {"statistic": fnum(stat_b), "p_value": fnum(p_b)}
        except Exception as e:
            res["bartlett"] = {"error": str(e)}
    if res["levene"] and res["levene"].get("p_value") is not None:
        res["equal_var"] = bool(res["levene"]["p_value"] >= ALPHA)
    return res


# ============================================================ 效应量与区间工具

def _boot_indices(n: int, rng) -> np.ndarray:
    return rng.integers(0, n, n)


def bootstrap_ci(sample, stat_fn, seed=SEED, n_boot=BOOT_DEFAULT,
                 level: float = 0.95) -> dict:
    """百分位 bootstrap CI；保证点估计落在区间内。sample 可以是数组或数组列表。"""
    rng = np.random.default_rng(seed)
    point = stat_fn(sample)
    # 规模自适应：超大样本降低重采样次数以控制耗时，仍保持固定种子与确定性
    try:
        _total_n = sum(len(g) for g in sample) if (isinstance(sample, (list, tuple)) and sample and
                                                   isinstance(sample[0], (list, tuple, np.ndarray))) \
            else (sample.shape[0] if hasattr(sample, "shape") and getattr(sample, "ndim", 1) >= 1 else len(sample))
        if _total_n > 20000:
            n_boot = min(n_boot, 500)
    except Exception:
        pass
    if not np.isfinite(point):
        return {"estimate": None, "lower": None, "upper": None, "level": level,
                "method": "bootstrap_percentile", "n_boot": 0}
    vals = []
    if isinstance(sample, (list, tuple)) and sample and isinstance(sample[0], (list, tuple, np.ndarray)):
        groups = [np.asarray(g, dtype=float) for g in sample]
        for _ in range(n_boot):
            res = [g[rng.integers(0, g.size, g.size)] for g in groups]
            try:
                v = stat_fn(res)
            except Exception:
                v = np.nan
            if np.isfinite(v):
                vals.append(float(v))
    else:
        arr = np.asarray(sample, dtype=float)
        for _ in range(n_boot):
            if arr.ndim >= 2:      # 成对/整行重采样（保持配对结构）
                idx = rng.integers(0, arr.shape[0], arr.shape[0])
                res = arr[idx]
            else:
                res = arr[rng.integers(0, arr.size, arr.size)]
            try:
                v = stat_fn(res)
            except Exception:
                v = np.nan
            if np.isfinite(v):
                vals.append(float(v))
    if len(vals) < 10:
        return {"estimate": fnum(point), "lower": fnum(point), "upper": fnum(point),
                "level": level, "method": "bootstrap_percentile_degenerate", "n_boot": len(vals)}
    a = (1 - level) / 2 * 100
    lo = float(np.percentile(vals, a))
    hi = float(np.percentile(vals, 100 - a))
    lo, hi = min(lo, point), max(hi, point)
    return {"estimate": fnum(point), "lower": fnum(lo), "upper": fnum(hi),
            "level": level, "method": f"bootstrap_percentile(B={n_boot}, seed={seed})",
            "n_boot": len(vals)}


def cohen_d_ci(a: np.ndarray, b: np.ndarray, level: float = 0.95) -> dict:
    """Cohen's d（合并 SD）与 Hedges' g 及近似 95% CI（Hedges & Olkin）。"""
    n1, n2 = a.size, b.size
    if n1 < 2 or n2 < 2:
        return {"type": "hedges_g", "value": None, "ci_lower": None, "ci_upper": None}
    sp = math.sqrt(((n1 - 1) * a.var(ddof=1) + (n2 - 1) * b.var(ddof=1)) / (n1 + n2 - 2))
    diff = a.mean() - b.mean()
    if sp == 0:
        return {"type": "hedges_g", "cohens_d": None, "value": None,
                "ci_lower": None, "ci_upper": None, "note": "组内方差均为0，标准化效应量无定义"}
    d = diff / sp
    J = 1 - 3 / (4 * (n1 + n2) - 9)
    g = J * d
    se_d = math.sqrt((n1 + n2) / (n1 * n2) + d * d / (2 * (n1 + n2)))
    z = stats.norm.ppf(1 - (1 - level) / 2)
    d_lo, d_hi = d - z * se_d, d + z * se_d
    return {
        "type": "hedges_g", "cohens_d": fnum(d), "value": fnum(g),
        "ci_lower": fnum(J * d_lo), "ci_upper": fnum(J * d_hi),
        "level": level, "ci_method": "Hedges-Olkin 近似SE",
        "correction_J": fnum(J),
        "benchmark": "小|d|=0.2 中=0.5 大=0.8（仅作参照，需结合领域意义）",
    }


def rank_biserial_from_u(u: float, n1: int, n2: int) -> float:
    return 2.0 * u / (n1 * n2) - 1.0


def holm_adjust(pvals: list[float]) -> list[float]:
    m = len(pvals)
    order = sorted(range(m), key=lambda i: (pvals[i] if pvals[i] is not None else 1.0))
    adj = [None] * m
    running = 0.0
    for rank, i in enumerate(order):
        p = pvals[i] if pvals[i] is not None else 1.0
        val = min(1.0, (m - rank) * p)
        running = max(running, val)
        adj[i] = round(min(1.0, running), 12)
    return adj


def magnitude_label(value: float | None, kind: str = "d") -> str:
    if value is None:
        return "无法判断"
    a = abs(value)
    if kind == "r":
        cuts = (0.1, 0.3, 0.5)
        names = ("可忽略", "小", "中等", "大")
    elif kind == "v":
        cuts = (0.1, 0.3, 0.5)
        names = ("可忽略", "小", "中等", "大")
    else:
        cuts = (0.2, 0.5, 0.8)
        names = ("可忽略", "小", "中等", "大")
    for c, nm in zip(cuts, names):
        if a < c:
            return nm
    return "大"


def sig_text(p) -> str:
    if p is None:
        return "p 不可用"
    if p < 0.001:
        return "p < 0.001"
    return f"p = {p:.4g}"


def high_missing_fields(clean: dict, warn: float = 0.2, severe: float = 0.5) -> list[dict]:
    """字段缺失率告警：>=warn(20%) 记 warn；>=severe(50%) 记 severe（不建议用于推断）。"""
    out = []
    for f in clean.get("field_profile") or []:
        rate = f.get("missing_rate")
        if rate is not None and rate >= warn:
            out.append({"field": f["field"], "missing_rate": round(float(rate), 6),
                        "n_missing": f.get("n_missing"), "n_rows": f.get("n_rows"),
                        "severity": "severe" if rate >= severe else "warn",
                        "note": "缺失率过高，不建议用于推断（仅可作探索性描述）" if rate >= severe
                                else "缺失率偏高，统计量代表性需谨慎"})
    return out


# ============================================================ 设计识别

GROUP_WORDS = ("组", "组间", "差异", "比较", "类别", "分组", "物种", "品种", "处理", "等级",
               "group", "groups", "compare", "comparison", "difference", "species", "class",
               "category", "treatment", "between", "anova", "多组", "两组")
CORR_WORDS = ("相关", "关联", "关系", "联系", "correlation", "association", "relationship",
              "correlate", "相关分析")
PAIRED_WORDS = ("配对", "paired", "前后", "pre-post", "before-after", "重复测量", "同体",
                "paired t", "wilcoxon")
CATASSOC_WORDS = ("列联", "卡方", "构成比", "比例差异", "chi-square", "chi square",
                  "contingency", "分类数据", "categorical association")
GROUP_NAME_HINTS = ("group", "class", "species", "type", "category", "treatment", "site",
                    "batch", "sex", "grade", "arm", "cohort", "label", "组", "类别", "分类")
ROLE_GROUP = ("group", "class", "category", "label", "treatment", "arm", "grouping")
ROLE_TARGET = ("target", "target_metric", "outcome", "response", "dependent", "value", "metric")


def _cardinality(clean: dict, col: str) -> tuple[int, float]:
    vals = [r[col] for r in clean["records"] if r[col] is not None and r[col] != ""]
    n = len(clean["records"])
    return (len(set(map(str, vals))), len(vals) / max(1, n))


def detect_design(clean: dict, task_text: str = "", case_dict: dict | None = None,
                  spec_override: dict | None = None) -> dict:
    """根据显式 spec / case 字段 / 任务说明 + 数据形态识别设计。"""
    case_dict = case_dict or {}
    task = (task_text or "").lower()
    cols = clean["header"]
    dic = clean["dictionary"]
    numeric_cols = [c for c in cols if clean["col_types"][c] == "numeric"]

    def col_in_task(c):
        return _norm_key(c) in _norm_key(task) or str(c).lower() in task

    def role_of(c):
        return str(_dictionary_for_col(dic, c)[2] or "").strip().lower()

    # 1) 显式 spec：--spec 或 case.json 的 analysis/design/stats
    explicit = None
    for cand in (spec_override,):
        if isinstance(cand, dict) and cand:
            explicit = cand
    if explicit is None:
        for key in ("analysis", "design", "stats", "analysis_spec", "statistical_design"):
            v = case_dict.get(key)
            if isinstance(v, dict) and (v.get("type") or v.get("design") or v.get("method")):
                explicit = v
                break
    if explicit:
        typ = str(explicit.get("type") or explicit.get("design") or "").lower()
        typ_map = {
            "two_group": "two_group", "two-sample": "two_group", "t_test": "two_group",
            "two_sample": "two_group", "independent_t": "two_group",
            "multi_group": "multi_group", "anova": "multi_group", "oneway_anova": "multi_group",
            "three_group": "multi_group", "group_comparison": "multi_group",
            "paired": "paired", "paired_t": "paired", "paired_test": "paired",
            "correlation": "correlation", "association": "correlation", "corr": "correlation",
            "categorical": "categorical_association", "chi_square": "categorical_association",
            "descriptive": "descriptive_only",
        }
        typ = typ_map.get(typ, typ)
        gcol = _find_col(cols, explicit.get("group_col") or explicit.get("group") or "")
        vcol = _find_col(cols, explicit.get("value_col") or explicit.get("outcome") or
                         explicit.get("value") or explicit.get("target") or "")
        xcol = _find_col(cols, explicit.get("x") or explicit.get("predictor") or "")
        ycol = _find_col(cols, explicit.get("y") or explicit.get("outcome") or explicit.get("target") or "")
        return {"type": typ, "group_col": gcol, "value_col": vcol,
                "x": xcol, "y": ycol,
                "approach": "explicit_spec", "rationale": "按 case/spec 显式声明的设计选择方法"}

    # 2) 任务是否显式指定了字段（例如 "比较 species 组的 petal_length"）
    def score_group_col(c):
        if clean["col_types"][c] != "category" and not col_in_task(c):
            # 数值型低基数也允许：如 wine 的 class=1/2/3
            pass
        k, cover = _cardinality(clean, c)
        if k < 2 or k > 12 or cover < 0.7:
            return -1e9
        if clean["col_types"][c] == "numeric":
            vals = [r[c] for r in clean["records"] if isinstance(r[c], (int, float))]
            if vals and not all(abs(v - round(v)) < 1e-9 for v in vals[:200]):
                return -1e9          # 连续数值不作分组
            if not (role_of(c) in ROLE_GROUP or col_in_task(c) or any(h in c.lower() for h in GROUP_NAME_HINTS)):
                return -1e9
        s = 0.0
        if clean["col_types"][c] == "category":
            s += 3
        if role_of(c) in ROLE_GROUP:
            s += 4
        if col_in_task(c):
            s += 4
        if any(h in c.lower() for h in GROUP_NAME_HINTS):
            s += 2
        if 2 <= k <= 6:
            s += 1
        return s

    def score_value_col(c):
        if clean["col_types"][c] != "numeric":
            return -1e9
        k, _ = _cardinality(clean, c)
        if k <= 2 and role_of(c) not in ROLE_TARGET:
            return -1e9
        s = 0.0
        if col_in_task(c):
            s += 5
        if role_of(c) in ROLE_TARGET:
            s += 4
        if _dictionary_for_col(dic, c)[0] or _dictionary_for_col(dic, c)[1]:
            s += 2
        if k > 12:
            s += 2
        return s

    group_scores = [(score_group_col(c), c) for c in cols]
    group_scores.sort(reverse=True)
    best_group_score, best_group = group_scores[0] if group_scores else (-1e9, None)

    value_scores = [(score_value_col(c), c) for c in numeric_cols if c != best_group]
    value_scores.sort(reverse=True)
    best_val_score, best_val = value_scores[0] if value_scores else (-1e9, None)

    has_group_word = any(w in task for w in GROUP_WORDS)
    has_corr_word = any(w in task for w in CORR_WORDS)
    has_paired_word = any(w in task for w in PAIRED_WORDS)
    has_cat_word = any(w in task for w in CATASSOC_WORDS)

    # 3) 配对：两个数值列 + 配对词
    if has_paired_word and len(numeric_cols) >= 2:
        named = [c for c in numeric_cols if col_in_task(c)]
        if len(named) >= 2:
            return {"type": "paired", "x": named[0], "y": named[1],
                    "approach": "task_text+data", "rationale": "任务明确配对设计，比较两列配对差值"}
        return {"type": "paired", "x": numeric_cols[0], "y": numeric_cols[1],
                "approach": "task_text+data", "rationale": "任务含配对关键词，取前两个数值列为配对测量"}

    # 4) 分组比较：有分组列 +（任务含组词 或 字典角色=group 或 分组列被点名）
    group_evidence = (has_group_word or role_of(best_group or "") in ROLE_GROUP
                      or (best_group and col_in_task(best_group)))
    if best_group and best_val and group_evidence and best_group_score >= 3:
        k, _ = _cardinality(clean, best_group)
        design_type = "two_group" if k == 2 else "multi_group"
        return {"type": design_type, "group_col": best_group, "value_col": best_val,
                "n_levels": k, "approach": "task_text+data",
                "rationale": (f"分组变量 {best_group} 有 {k} 个水平且覆盖充分，"
                              f"观测指标 {best_val} 为连续数值 → "
                              f"{'两组独立比较' if k == 2 else '多组独立比较'}设计")}

    # 5) 分类关联
    if has_cat_word:
        cats = [c for c in cols if clean["col_types"][c] == "category"]
        if len(cats) >= 2:
            named = [c for c in cats if col_in_task(c)]
            use = (named + [c for c in cats if c not in named])[:2]
            return {"type": "categorical_association", "x": use[0], "y": use[1],
                    "approach": "task_text+data", "rationale": "两个分类变量 + 列联/卡方关键词 → 列联表关联强度"}

    # 6) 相关：两个数值列 +（相关词 或 字典 target_metric + 其它数值列）
    if len(numeric_cols) >= 2 and (has_corr_word or any(role_of(c) in ROLE_TARGET for c in numeric_cols)):
        target = best_val
        named = [c for c in numeric_cols if c != target and col_in_task(c)]
        xcol = named[0] if named else next((c for c in numeric_cols if c != target), None)
        if target and xcol:
            return {"type": "correlation", "x": xcol, "y": target,
                    "approach": "task_text+data",
                    "rationale": (f"两个连续变量 {xcol} 与 {target} 的关联问题；"
                                  f"先做分布/异常/线性检查，再在 Pearson 与 Spearman 间按前提选择")}

    # 7) 退化：仅描述
    return {"type": "descriptive_only",
            "approach": "fallback",
            "rationale": "未识别到明确的组间/配对/相关设计；仅给出描述统计与前提记录，不做未经设计的推断"}


# ============================================================ 异常值标记与敏感性

def detect_outliers(clean: dict) -> list[dict]:
    """对每个数值列做两种稳健异常标记（只标记，不删除、不盖帽、不改值）：
    1) MAD 稳健 z：|x - median| / (1.4826*MAD) > 3.5；
    2) Tukey 远端点：x < Q1 - 3*IQR 或 x > Q3 + 3*IQR（IQR>0 时）。
    MAD=0 时退到 IQR/1.349 作尺度；n<5 的列不标记。"""
    flags = []
    for col in clean["header"]:
        if clean["col_types"][col] != "numeric":
            continue
        obs = [(i, r) for i, r in enumerate(clean["records"], 1) if isinstance(r.get(col), (int, float))]
        if len(obs) < 5:
            continue
        vals = np.asarray([float(r[col]) for _, r in obs], dtype=float)
        med = float(np.median(vals))
        mad = float(np.median(np.abs(vals - med)))
        q1, q3 = [float(x) for x in np.percentile(vals, [25, 75])]
        iqr = q3 - q1
        scale = 1.4826 * mad if mad > 0 else (iqr / 1.349 if iqr > 0 else 0.0)
        for (i, r), v in zip(obs, vals):
            methods = []
            rz = None
            if scale > 0:
                rz = abs(float(v) - med) / scale
            mild = bool(iqr > 0 and (v < q1 - 1.5 * iqr or v > q3 + 1.5 * iqr))
            far = bool(iqr > 0 and (v < q1 - 3 * iqr or v > q3 + 3 * iqr))
            # 稳健 z 必须同时越过 Tukey 内篱笆才算异常：避免在零膨胀/强偏态分布上
            # 把一大片正常上尾值都标成异常（只标记也会误导读者）
            if rz is not None and rz > 3.5 and (mild or far):
                methods.append("robust_z>3.5_and_beyond_tukey_fence")
            if far:
                methods.append("tukey_far_outside_3IQR")
            if methods:
                flags.append({"row": i, "locator": r.get("__locator__") or f"clean_row:{i}",
                              "field": col, "value": fnum(float(v)), "methods": methods,
                              "robust_z": fnum(rz), "median": fnum(med), "scale": fnum(scale),
                              "q1": fnum(q1), "q3": fnum(q3)})
    return flags


def outlier_summary(clean: dict, flags: list[dict]) -> dict:
    by: dict[str, int] = {}
    for fl in flags:
        by[fl["field"]] = by.get(fl["field"], 0) + 1
    return {
        "n_flagged": len(flags), "by_field": by, "removed_rows": 0,
        "policy": "flag_only_not_removed",
        "methods": {"robust_z": "|x - median| / (1.4826*MAD) > 3.5 且越过 Tukey 1.5×IQR 内篱笆（MAD=0 时尺度取 IQR/1.349）",
                    "tukey_far": "x < Q1 - 3*IQR 或 x > Q3 + 3*IQR（IQR>0 时，远端点）"},
        "note": "异常值只标记与做敏感性对照，不删除、不盖帽、不改值；主结果基于全部有效观测",
    }


def add_outlier_sensitivity(clean: dict, design: dict, analysis: dict, flags: list[dict]) -> dict | None:
    """主结果之外给一份'剔除被标记异常行后'的敏感性对照（不替代主结果）。"""
    if not flags or analysis.get("status") != "success":
        return None
    t = design.get("type")
    if t == "correlation":
        fields = {design.get("x"), design.get("y")}
    elif t in ("two_group", "multi_group"):
        fields = {design.get("value_col")}
    elif t == "paired":
        fields = {design.get("x"), design.get("y")}
    else:
        return None
    bad_rows = {fl["row"] for fl in flags if fl["field"] in fields}
    if not bad_rows or len(bad_rows) >= len(clean["records"]) - 5:
        return None
    recs = [r for i, r in enumerate(clean["records"], 1) if i not in bad_rows]
    sub = dict(clean)
    sub["records"] = recs
    try:
        a2 = run_analysis(sub, design)
    except Exception as e:  # 敏感性对照失败不拖垮主流程，如实登记
        return {"n_flagged_rows": len(bad_rows), "error": str(e)}
    if a2.get("status") != "success":
        return {"n_flagged_rows": len(bad_rows), "status": a2.get("status"),
                "note": "剔除标记异常行后样本不足/检验不可用"}
    ci2 = a2.get("confidence_interval") or {}
    return {
        "n_flagged_rows": len(bad_rows), "n_remaining": len(recs),
        "test": (a2.get("test") or {}).get("name"),
        "statistic": (a2.get("test") or {}).get("statistic"),
        "p_value": (a2.get("test") or {}).get("p_value"),
        "effect_size": (a2.get("effect_size") or {}).get("value"),
        "ci": {"estimate": ci2.get("estimate"), "lower": ci2.get("lower"), "upper": ci2.get("upper")},
        "note": "敏感性对照：仅剔除被标记异常值的行，不替代主结果；若方向/显著性改变需在解释中说明",
    }


# ============================================================ 各设计分析

def _group_arrays(clean: dict, group_col: str, value_col: str):
    buckets: dict[str, list[float]] = {}
    rows_by_group: dict[str, list[int]] = {}
    for i, r in enumerate(clean["records"], 1):
        g = r.get(group_col)
        v = r.get(value_col)
        if g is None or g == "" or not isinstance(v, (int, float)):
            continue
        key = str(g)
        buckets.setdefault(key, []).append(float(v))
        rows_by_group.setdefault(key, []).append(i)
    levels = sorted(buckets)
    return levels, {k: np.asarray(buckets[k], dtype=float) for k in levels}, rows_by_group


def analyze_two_group(clean: dict, design: dict) -> dict:
    gc, vc = design["group_col"], design["value_col"]
    levels, groups, rows_g = _group_arrays(clean, gc, vc)
    unit = _dictionary_for_col(clean["dictionary"], vc)[0]
    res: dict = {"design": "two_group", "group_col": gc, "value_col": vc, "unit": unit,
                 "groups": {}, "assumptions": {}, "warnings": [], "methods": {}}
    if len(levels) != 2:
        res["status"] = "failed"
        res["warnings"].append(f"分组列 {gc} 的水平数为 {len(levels)}，不是两组，无法做两组比较")
        return res
    a, b = groups[levels[0]], groups[levels[1]]
    for lv in levels:
        res["groups"][lv] = describe_array(groups[lv], unit=unit)
    res["group_levels"] = levels
    res["value_col"] = vc

    # 样本不足 / 零方差
    if a.size < 2 or b.size < 2:
        res["status"] = "partial"
        res["warnings"].append("样本量不足（某组 n<2）：无法进行稳定推断，仅给描述统计")
        res["test"] = {"name": "not_tested", "reason": "某组样本量不足"}
        res["effect_size"] = {"type": "hedges_g", "value": None}
        res["confidence_interval"] = {"estimate": None, "lower": None, "upper": None}
        return res

    diff = float(a.mean() - b.mean())
    if np.ptp(a) == 0 and np.ptp(b) == 0:
        res["status"] = "partial"
        res["warnings"].append("两组方差均为零（常数），差异检验不可定义；仅报告描述统计与原始差值")
        res["test"] = {"name": "not_tested", "reason": "两组均为常数，方差为零"}
        res["effect_size"] = {"type": "hedges_g", "value": None,
                              "note": "组内方差均为0，标准化效应量无定义"}
        res["confidence_interval"] = {"estimate": fnum(diff), "lower": fnum(diff),
                                      "upper": fnum(diff), "level": 0.95,
                                      "method": "常数差（无抽样不确定性）", "unit": unit}
        return res

    norm_a, norm_b = normality_check(a), normality_check(b)
    normal_ok = bool(norm_a["pass"] and norm_b["pass"])
    vcheck = variance_check([a, b], normal_ok)
    res["assumptions"] = {
        "normality": {levels[0]: norm_a, levels[1]: norm_b},
        "variance_homogeneity": vcheck,
        "independence": {"pass": None, "note": "独立性由研究设计保证，数据本身无法检验；"
                                                "默认两组为独立样本，如为配对/重复测量须改用配对设计"},
        "alpha": ALPHA,
    }

    n1, n2 = a.size, b.size
    diff = float(a.mean() - b.mean())
    used_t = True
    if normal_ok and (vcheck.get("equal_var") is True):
        method = "Student 独立样本 t 检验（等方差）"
        tstat, p = stats.ttest_ind(a, b, equal_var=True)
        df = n1 + n2 - 2
        sp2 = ((n1 - 1) * a.var(ddof=1) + (n2 - 1) * b.var(ddof=1)) / df
        se = math.sqrt(sp2 * (1 / n1 + 1 / n2))
        tcrit = stats.t.ppf(0.975, df)
        ci = {"estimate": fnum(diff), "lower": fnum(diff - tcrit * se),
              "upper": fnum(diff + tcrit * se), "level": 0.95, "method": "Student t 均值差 95% CI",
              "unit": unit, "se": fnum(se), "df": fnum(df)}
        test = {"name": "student_t", "label": method, "statistic": fnum(tstat), "df": fnum(df),
                "p_value": fnum(p), "alternative": "two-sided", "estimate": fnum(diff)}
    elif normal_ok and (vcheck.get("equal_var") is False):
        method = "Welch 独立样本 t 检验（方差不齐）"
        tstat, p = stats.ttest_ind(a, b, equal_var=False)
        s1, s2 = a.var(ddof=1), b.var(ddof=1)
        se = math.sqrt(s1 / n1 + s2 / n2)
        df = (s1 / n1 + s2 / n2) ** 2 / ((s1 / n1) ** 2 / (n1 - 1) + (s2 / n2) ** 2 / (n2 - 1))
        tcrit = stats.t.ppf(0.975, df)
        ci = {"estimate": fnum(diff), "lower": fnum(diff - tcrit * se),
              "upper": fnum(diff + tcrit * se), "level": 0.95, "method": "Welch t 均值差 95% CI",
              "unit": unit, "se": fnum(se), "df": fnum(df)}
        test = {"name": "welch_t", "label": method, "statistic": fnum(tstat), "df": fnum(df),
                "p_value": fnum(p), "alternative": "two-sided", "estimate": fnum(diff)}
    else:
        used_t = False
        method = "Mann-Whitney U 检验（非参数，正态性不满足/小样本）"
        u, p = stats.mannwhitneyu(a, b, alternative="two-sided")
        rb = rank_biserial_from_u(float(u), n1, n2)
        med_diff = float(np.median(a) - np.median(b))
        # Hodges-Lehmann 位置差估计：所有成对差的中位数（过大时确定性抽样）
        if n1 * n2 <= 400000:
            diffs = (a[:, None] - b[None, :]).ravel()
            hl = float(np.median(diffs))
        else:
            rng = np.random.default_rng(SEED)
            ia = rng.integers(0, n1, 100000)
            ib = rng.integers(0, n2, 100000)
            hl = float(np.median(a[ia] - b[ib]))
        ci_est = bootstrap_ci([a, b], lambda gs: float(np.median(gs[0]) - np.median(gs[1])),
                              seed=SEED, n_boot=BOOT_DEFAULT)
        ci = {"estimate": fnum(med_diff), "lower": ci_est["lower"], "upper": ci_est["upper"],
              "level": 0.95, "method": "bootstrap 中位数差 95% CI", "unit": unit,
              "hodges_lehmann": fnum(hl), "bootstrap": ci_est}
        test = {"name": "mann_whitney_u", "label": method, "statistic": fnum(u),
                "p_value": fnum(p), "alternative": "two-sided",
                "source": f"{vc} ~ {gc}（{levels[0]} n={n1} vs {levels[1]} n={n2}）"}
        u_ci = bootstrap_ci([a, b], lambda gs: rank_biserial_from_u(
            float(stats.mannwhitneyu(gs[0], gs[1], alternative="two-sided")[0]),
            gs[0].size, gs[1].size), seed=SEED + 1, n_boot=max(500, BOOT_DEFAULT // 2))
        eff = {"type": "rank_biserial_r", "value": fnum(rb), "ci_lower": u_ci["lower"],
               "ci_upper": u_ci["upper"], "level": 0.95,
               "direction": f"{levels[0]} 比 {levels[1]} " + ("更高" if rb > 0 else ("更低" if rb < 0 else "相同")),
               "magnitude": magnitude_label(rb, "d"),
               "ci_method": u_ci["method"]}

    if used_t:
        eff = cohen_d_ci(a, b)
        eff["direction"] = f"{levels[0]} - {levels[1]} " + ("为正" if diff > 0 else ("为负" if diff < 0 else "为零"))
        eff["magnitude"] = magnitude_label(eff.get("value"), "d")

    # 敏感性对照（预先规定，不用于挑显著）
    if used_t:
        u_s, p_s = stats.mannwhitneyu(a, b, alternative="two-sided")
        sens = {"mann_whitney_u": {"U": fnum(u_s), "p_value": fnum(p_s),
                                   "rank_biserial_r": fnum(rank_biserial_from_u(float(u_s), n1, n2))}}
        if test["name"] == "student_t":
            tw, pw = stats.ttest_ind(a, b, equal_var=False)
            sens["welch_t_sensitivity"] = {"statistic": fnum(tw), "p_value": fnum(pw)}
        else:
            ts, ps = stats.ttest_ind(a, b, equal_var=True)
            sens["student_t_sensitivity"] = {"statistic": fnum(ts), "p_value": fnum(ps)}
    else:
        ts, ps = stats.ttest_ind(a, b, equal_var=False)
        sens = {"welch_t_sensitivity": {"statistic": fnum(ts), "p_value": fnum(ps),
                                        "note": "仅作对照：主方法因正态性假定不满足选用非参数检验"}}

    res.update({
        "status": "success",
        "test": test,
        "test_name": test["name"],
        "method_label": method,
        "alternative": {"mann_whitney_u": sens.get("mann_whitney_u")} if used_t else None,
        "sensitivity": sens,
        "effect_size": eff,
        "confidence_interval": ci,
        "multiple_comparison": {"used": False,
                                "note": "仅一次两组比较，无需多重比较校正"},
        "interpretation_inputs": {
            "levels": levels, "diff": fnum(diff), "p": test["p_value"],
            "statistic": test["statistic"], "df": test.get("df"),
            "effect": eff.get("value"), "effect_lower": eff.get("ci_lower"),
            "effect_upper": eff.get("ci_upper"), "ci": ci, "unit": unit,
            "n1": n1, "n2": n2,
            "mean1": fnum(a.mean()), "mean2": fnum(b.mean()),
            "sd1": fnum(a.std(ddof=1)), "sd2": fnum(b.std(ddof=1)),
            "median1": fnum(np.median(a)), "median2": fnum(np.median(b)),
        },
    })
    return res


def _eta_squared(groups: list[np.ndarray]) -> float:
    allv = np.concatenate(groups)
    grand = allv.mean()
    ss_between = sum(g.size * (g.mean() - grand) ** 2 for g in groups)
    ss_total = float(((allv - grand) ** 2).sum())
    return float(ss_between / ss_total) if ss_total > 0 else 0.0


def _welch_anova(groups: list[np.ndarray]) -> dict:
    k = len(groups)
    n = np.array([g.size for g in groups], dtype=float)
    means = np.array([g.mean() for g in groups], dtype=float)
    vars_ = np.array([g.var(ddof=1) for g in groups], dtype=float)
    if np.any(vars_ <= 0):
        return {"error": "存在方差为零的组，Welch ANOVA 不适用"}
    w = n / vars_
    W = w.sum()
    xbar_w = (w * means).sum() / W
    A = (w * (means - xbar_w) ** 2).sum() / (k - 1)
    tmp = ((1 - w / W) ** 2 / (n - 1)).sum()
    B = 1 + 2 * (k - 2) / (k * k - 1) * tmp
    F = A / B
    df1 = k - 1
    df2 = (k * k - 1) / (3 * tmp) if tmp > 0 else np.nan
    p = float(stats.f.sf(F, df1, df2))
    return {"statistic": fnum(F), "df1": int(df1), "df2": fnum(df2), "p_value": fnum(p)}


def analyze_multi_group(clean: dict, design: dict) -> dict:
    gc, vc = design["group_col"], design["value_col"]
    levels, groups, rows_g = _group_arrays(clean, gc, vc)
    unit = _dictionary_for_col(clean["dictionary"], vc)[0]
    res: dict = {"design": "multi_group", "group_col": gc, "value_col": vc, "unit": unit,
                 "groups": {}, "assumptions": {}, "warnings": [], "group_levels": levels}
    valid_levels = [lv for lv in levels if groups[lv].size >= 2]
    for lv in levels:
        res["groups"][lv] = describe_array(groups[lv], unit=unit)
    if len(valid_levels) < 2:
        res["status"] = "partial"
        res["warnings"].append("有效组不足 2 个（某组 n<2），仅给描述统计")
        res["test"] = {"name": "not_tested", "reason": "有效组不足"}
        res["effect_size"] = {"type": "eta_squared", "value": None}
        res["confidence_interval"] = {"estimate": None, "lower": None, "upper": None}
        return res
    if len(valid_levels) < len(levels):
        res["warnings"].append(f"组 {[lv for lv in levels if lv not in valid_levels]} 因 n<2 未纳入检验")

    arrs = [groups[lv] for lv in valid_levels]
    k = len(arrs)
    n_total = int(sum(a.size for a in arrs))
    norm = {lv: normality_check(groups[lv]) for lv in valid_levels}
    normal_all = all(norm[lv]["pass"] for lv in valid_levels)
    vcheck = variance_check(arrs, normal_all)
    res["assumptions"] = {
        "normality": norm,
        "variance_homogeneity": vcheck,
        "independence": {"pass": None, "note": "独立性由抽样/实验设计保证，数据本身无法检验；"
                                                "若为重复测量/配对设计须改用配对或混合模型"},
        "alpha": ALPHA,
    }
    # 零方差守卫
    if all(np.ptp(a) == 0 for a in arrs):
        res["status"] = "failed"
        res["warnings"].append("所有组方差为零（常数），组间比较不可定义")
        res["test"] = {"name": "not_tested", "reason": "方差为零"}
        res["effect_size"] = {"type": "eta_squared", "value": None}
        res["confidence_interval"] = {"estimate": None, "lower": None, "upper": None}
        return res

    allv = np.concatenate(arrs)
    grand = allv.mean()
    ss_total = float(((allv - grand) ** 2).sum())
    ss_between = float(sum(a.size * (a.mean() - grand) ** 2 for a in arrs))
    ss_within = ss_total - ss_between
    df_b, df_w = k - 1, n_total - k
    ms_b, ms_w = ss_between / df_b, ss_within / df_w if df_w > 0 else np.nan

    if normal_all and vcheck.get("equal_var") is True:
        F, p = stats.f_oneway(*arrs)
        method = "单因素方差分析（One-way ANOVA，等方差）"
        test = {"name": "oneway_anova", "label": method, "statistic": fnum(F),
                "df1": df_b, "df2": df_w, "p_value": fnum(p), "alternative": "omnibus"}
        eta2 = _eta_squared(arrs)
        omega2 = (ss_between - df_b * ms_w) / (ss_total + ms_w) if (ss_total + ms_w) > 0 else None
        eff_ci = bootstrap_ci(arrs, _eta_squared, seed=SEED, n_boot=BOOT_DEFAULT)
        eff = {"type": "eta_squared", "value": fnum(eta2), "omega_squared": fnum(omega2),
               "ci_lower": eff_ci["lower"], "ci_upper": eff_ci["upper"], "level": 0.95,
               "ci_method": eff_ci["method"], "magnitude": magnitude_label(eta2, "r"),
               "benchmark": "小=0.01 中=0.06 大=0.14（方差解释比例，仅作参照）",
               "direction": "方差解释比例（无方向，η²≥0）"}
        ci = {"estimate": fnum(eta2), "lower": eff_ci["lower"], "upper": eff_ci["upper"],
              "level": 0.95, "method": "bootstrap 方差解释比例 η² 95% CI",
              "estimand": "eta_squared", "bootstrap": eff_ci}
        sens = {"kruskal_wallis": {"note": "非参数敏感性对照（主方法前提满足时不用于取代主方法）"}}
        H_s, p_s = stats.kruskal(*arrs)
        sens["kruskal_wallis"] = {"statistic": fnum(H_s), "p_value": fnum(p_s)}
    elif normal_all and vcheck.get("equal_var") is False:
        wa = _welch_anova(arrs)
        if "error" in wa:
            H, p = stats.kruskal(*arrs)
            return _kw_result(res, arrs, valid_levels, H, p, n_total, k, unit)
        method = "Welch 方差分析（方差不齐）"
        test = {"name": "welch_anova", "label": method, "statistic": wa["statistic"],
                "df1": wa["df1"], "df2": wa["df2"], "p_value": wa["p_value"],
                "alternative": "omnibus"}
        p = wa["p_value"]
        eta2 = _eta_squared(arrs)
        omega2 = (ss_between - df_b * ms_w) / (ss_total + ms_w) if (ss_total + ms_w) > 0 else None
        eff_ci = bootstrap_ci(arrs, _eta_squared, seed=SEED, n_boot=BOOT_DEFAULT)
        eff = {"type": "eta_squared", "value": fnum(eta2), "omega_squared": fnum(omega2),
               "ci_lower": eff_ci["lower"], "ci_upper": eff_ci["upper"], "level": 0.95,
               "ci_method": eff_ci["method"], "magnitude": magnitude_label(eta2, "r"),
               "benchmark": "小=0.01 中=0.06 大=0.14（方差解释比例，仅作参照）",
               "direction": "方差解释比例（无方向，η²≥0）"}
        ci = {"estimate": fnum(eta2), "lower": eff_ci["lower"], "upper": eff_ci["upper"],
              "level": 0.95, "method": "bootstrap 方差解释比例 η² 95% CI",
              "estimand": "eta_squared", "bootstrap": eff_ci}
        F_c, p_c = stats.f_oneway(*arrs)
        H_s, p_s = stats.kruskal(*arrs)
        sens = {"classic_anova_sensitivity": {"statistic": fnum(F_c), "p_value": fnum(p_c)},
                "kruskal_wallis": {"statistic": fnum(H_s), "p_value": fnum(p_s)}}
    else:
        H, p = stats.kruskal(*arrs)
        return _kw_result(res, arrs, valid_levels, H, p, n_total, k, unit)

    # 事后两两比较（仅当总体检验显著才做，避免数据挖掘）；Holm 校正
    posthoc = {"performed": False, "correction": "Holm", "alpha": ALPHA, "pairs": []}
    pairwise_raw = []
    use_welch = True
    for i in range(k):
        for j in range(i + 1, k):
            a, b = arrs[i], arrs[j]
            tt, pp = stats.ttest_ind(a, b, equal_var=not use_welch or False)
            # 统一采用 Welch 两两比较（方差不齐时更稳健）
            tt, pp = stats.ttest_ind(a, b, equal_var=False)
            s1, s2 = a.var(ddof=1), b.var(ddof=1)
            se = math.sqrt(s1 / a.size + s2 / b.size)
            dfp = (s1 / a.size + s2 / b.size) ** 2 / (
                (s1 / a.size) ** 2 / (a.size - 1) + (s2 / b.size) ** 2 / (b.size - 1)) \
                if (s1 > 0 or s2 > 0) else np.nan
            diffp = float(a.mean() - b.mean())
            tcrit = stats.t.ppf(0.975, dfp) if np.isfinite(dfp) else Z_CRIT
            pair = {"group_a": valid_levels[i], "group_b": valid_levels[j],
                    "mean_a": fnum(a.mean()), "mean_b": fnum(b.mean()),
                    "mean_diff": fnum(diffp), "diff_ci_lower": fnum(diffp - tcrit * se),
                    "diff_ci_upper": fnum(diffp + tcrit * se),
                    "statistic": fnum(tt), "df": fnum(dfp), "p_raw": fnum(pp)}
            effp = cohen_d_ci(a, b)
            pair["effect_size"] = {"type": "hedges_g", "value": effp.get("value"),
                                   "ci_lower": effp.get("ci_lower"),
                                   "ci_upper": effp.get("ci_upper"),
                                   "direction": (f"{valid_levels[i]} 高于 {valid_levels[j]}"
                                                 if diffp > 0 else
                                                 (f"{valid_levels[i]} 低于 {valid_levels[j]}"
                                                  if diffp < 0 else "无方向"))}
            pairwise_raw.append((pair, pp))

    if p is not None and p < ALPHA:
        adj = holm_adjust([pp for _, pp in pairwise_raw])
        for (pair, _), pa in zip(pairwise_raw, adj):
            pair["p_adj_holm"] = fnum(pa)
            pair["significant_holm"] = bool(pa is not None and pa < ALPHA)
            posthoc["pairs"].append(pair)
        posthoc["performed"] = True
    else:
        posthoc["note"] = "总体检验未达显著（p≥0.05），按预先规定不进行两两事后比较，避免多重比较膨胀"

    res.update({
        "status": "success",
        "test": test,
        "test_name": test["name"],
        "method_label": method,
        "sensitivity": sens,
        "effect_size": eff,
        "confidence_interval": ci,
        "posthoc": posthoc,
        "multiple_comparison": {"used": posthoc["performed"], "correction": "Holm",
                                "family_size": len(pairwise_raw),
                                "note": "仅总体显著时做全部两两比较并用 Holm 校正原始 p 值"},
        "interpretation_inputs": {
            "levels": valid_levels, "p": test["p_value"], "statistic": test["statistic"],
            "df1": test.get("df1"), "df2": test.get("df2"),
            "effect": eff.get("value"), "effect_lower": eff.get("ci_lower"),
            "effect_upper": eff.get("ci_upper"), "ci": ci, "unit": unit,
            "group_means": {lv: fnum(groups[lv].mean()) for lv in valid_levels},
            "group_sds": {lv: fnum(groups[lv].std(ddof=1)) if groups[lv].size > 1 else None
                          for lv in valid_levels},
            "group_ns": {lv: int(groups[lv].size) for lv in valid_levels},
            "significance": "omnibus",
        },
    })
    return res


def _kw_result(res, arrs, levels, H, p, n_total, k, unit) -> dict:
    eps2 = max(0.0, min(1.0, (float(H) - k + 1) / (n_total - k))) if n_total > k else 0.0
    eps_ci = bootstrap_ci(arrs, lambda gs: max(0.0, min(1.0, (
        float(stats.kruskal(*gs)[0]) - len(gs) + 1) / (sum(g.size for g in gs) - len(gs)))),
        seed=SEED, n_boot=max(500, BOOT_DEFAULT // 2))
    eff = {"type": "epsilon_squared", "value": fnum(eps2), "ci_lower": eps_ci["lower"],
           "ci_upper": eps_ci["upper"], "level": 0.95, "ci_method": eps_ci["method"],
           "magnitude": magnitude_label(eps2, "r"),
           "benchmark": "小=0.01 中=0.06 大=0.14（秩方差解释比例，仅作参照）",
           "direction": "总体秩差异比例（无方向，ε²≥0）；η²_H=(H-k+1)/(n-k) 口径"}
    ci = {"estimate": fnum(eps2), "lower": eps_ci["lower"], "upper": eps_ci["upper"],
          "level": 0.95, "method": "bootstrap ε² 95% CI", "estimand": "epsilon_squared",
          "bootstrap": eps_ci}
    # 事后：Mann-Whitney + Holm
    posthoc = {"performed": False, "correction": "Holm", "alpha": ALPHA, "pairs": []}
    raw = []
    for i in range(k):
        for j in range(i + 1, k):
            a, b = arrs[i], arrs[j]
            u, pp = stats.mannwhitneyu(a, b, alternative="two-sided")
            rb = rank_biserial_from_u(float(u), a.size, b.size)
            raw.append(({"group_a": levels[i], "group_b": levels[j],
                         "median_a": fnum(np.median(a)), "median_b": fnum(np.median(b)),
                         "U": fnum(u), "p_raw": fnum(pp),
                         "effect_size": {"type": "rank_biserial_r", "value": fnum(rb),
                                         "direction": (f"{levels[i]} 高于 {levels[j]}" if rb > 0 else
                                                       (f"{levels[i]} 低于 {levels[j]}" if rb < 0 else "无方向"))},
                         "n_a": int(a.size), "n_b": int(b.size)}, pp))
    if p is not None and p < ALPHA:
        adj = holm_adjust([pp for _, pp in raw])
        for (pair, _), pa in zip(raw, adj):
            pair["p_adj_holm"] = fnum(pa)
            pair["significant_holm"] = bool(pa is not None and pa < ALPHA)
            posthoc["pairs"].append(pair)
        posthoc["performed"] = True
    else:
        posthoc["note"] = "总体检验未达显著（p≥0.05），按预先规定不进行两两事后比较"
    # 敏感性：经典 ANOVA（若可用）
    sens = {}
    try:
        F_c, p_c = stats.f_oneway(*arrs)
        sens["classic_anova_sensitivity"] = {"statistic": fnum(F_c), "p_value": fnum(p_c),
                                             "note": "仅作对照：主方法因正态性假定不满足选用 Kruskal-Wallis"}
    except Exception:
        sens["classic_anova_sensitivity"] = {"note": "非正态/方差不齐，参数方差分析仅作有限对照"}
    res.update({
        "status": "success",
        "test": {"name": "kruskal_wallis", "label": "Kruskal-Wallis 秩和检验（非参数）",
                 "statistic": fnum(H), "df": k - 1, "p_value": fnum(p), "alternative": "omnibus"},
        "test_name": "kruskal_wallis",
        "method_label": "Kruskal-Wallis 秩和检验（非参数）",
        "sensitivity": sens,
        "effect_size": eff,
        "confidence_interval": ci,
        "posthoc": posthoc,
        "multiple_comparison": {"used": posthoc["performed"], "correction": "Holm",
                                "family_size": len(raw),
                                "note": "总体显著后做全部两两 Mann-Whitney，并用 Holm 校正原始 p 值"},
        "interpretation_inputs": {
            "levels": levels, "p": fnum(p), "statistic": fnum(H), "df": k - 1,
            "effect": fnum(eps2), "effect_lower": eps_ci["lower"], "effect_upper": eps_ci["upper"],
            "ci": ci, "unit": unit,
            "group_medians": {lv: fnum(np.median(g)) for lv, g in zip(levels, arrs)},
            "group_means": {lv: fnum(g.mean()) for lv, g in zip(levels, arrs)},
            "group_ns": {lv: int(g.size) for lv, g in zip(levels, arrs)},
            "significance": "omnibus",
        },
    })
    return res


def analyze_paired(clean: dict, design: dict) -> dict:
    xcol, ycol = design.get("x"), design.get("y")
    unit = _dictionary_for_col(clean["dictionary"], ycol)[0]
    pairs = []
    for r in clean["records"]:
        xv, yv = r.get(xcol), r.get(ycol)
        if isinstance(xv, (int, float)) and isinstance(yv, (int, float)):
            pairs.append((float(xv), float(yv)))
    res = {"design": "paired", "x": xcol, "y": ycol, "unit": unit, "assumptions": {},
           "warnings": []}
    if len(pairs) < 2:
        res["status"] = "partial"
        res["warnings"].append(f"配对完整对数不足（n={len(pairs)}），仅给描述统计")
        res["test"] = {"name": "not_tested", "reason": "配对样本不足"}
        res["effect_size"] = {"type": "cohens_dz", "value": None}
        res["confidence_interval"] = {"estimate": None, "lower": None, "upper": None}
        return res
    x = np.array([p[0] for p in pairs], dtype=float)
    y = np.array([p[1] for p in pairs], dtype=float)
    d = x - y
    n = d.size
    nd = normality_check(d)
    res["assumptions"] = {
        "normality_of_differences": nd,
        "independence_of_pairs": {"pass": None, "note": "配对间独立由设计保证，数据本身无法检验"},
        "alpha": ALPHA,
    }
    res["descriptives"] = {"x": describe_array(x, unit), "y": describe_array(y, unit),
                           "difference_x_minus_y": describe_array(d, unit)}
    diff_mean = float(d.mean())
    dsd = float(d.std(ddof=1)) if n > 1 else 0.0
    if np.ptp(d) == 0:
        res["status"] = "failed"
        res["warnings"].append("所有配对差值相同（方差为零），配对检验不可定义")
        res["test"] = {"name": "not_tested", "reason": "差值方差为零"}
        res["effect_size"] = {"type": "cohens_dz", "value": None}
        res["confidence_interval"] = {"estimate": fnum(diff_mean), "lower": fnum(diff_mean),
                                      "upper": fnum(diff_mean), "level": 0.95}
        return res
    if nd["pass"]:
        tstat, p = stats.ttest_rel(x, y)
        df = n - 1
        se = dsd / math.sqrt(n)
        tcrit = stats.t.ppf(0.975, df)
        ci = {"estimate": fnum(diff_mean), "lower": fnum(diff_mean - tcrit * se),
              "upper": fnum(diff_mean + tcrit * se), "level": 0.95,
              "method": "配对 t 差值均值 95% CI", "unit": unit, "df": df, "se": fnum(se)}
        dz = diff_mean / dsd
        se_dz = math.sqrt(1 / n + dz * dz / (2 * n))
        eff = {"type": "cohens_dz", "value": fnum(dz),
               "ci_lower": fnum(dz - Z_CRIT * se_dz), "ci_upper": fnum(dz + Z_CRIT * se_dz),
               "level": 0.95, "ci_method": "近似 SE (1/n + dz²/2n)^0.5",
               "cd_direction": "x - y", "magnitude": magnitude_label(dz, "d"),
               "benchmark": "小=0.2 中=0.5 大=0.8（仅作参照）"}
        w_stat, w_p = stats.wilcoxon(x, y, zero_method="wilcox")
        sens = {"wilcoxon_sensitivity": {"statistic": fnum(w_stat), "p_value": fnum(w_p)}}
        test = {"name": "paired_t", "label": "配对样本 t 检验", "statistic": fnum(tstat),
                "df": df, "p_value": fnum(p), "alternative": "two-sided"}
        method = test["label"]
    else:
        # Wilcoxon 符号秩（剔除零差值）
        nz = d[d != 0]
        if nz.size == 0:
            res["status"] = "failed"
            res["warnings"].append("所有配对差值均为 0，Wilcoxon 不可用")
            res["test"] = {"name": "not_tested", "reason": "差值全为0"}
            res["effect_size"] = {"type": "rank_biserial_r", "value": None}
            res["confidence_interval"] = {"estimate": 0.0, "lower": 0.0, "upper": 0.0, "level": 0.95}
            return res
        w_stat, p = stats.wilcoxon(x, y, zero_method="wilcox")
        n_eff = int(nz.size)
        # 秩双列相关：正秩和 - 负秩和 / 总秩和
        def _rb_signed(vals):
            vv = np.asarray(vals, dtype=float)
            nz2 = vv[vv != 0]
            if nz2.size == 0:
                return 0.0
            rk = stats.rankdata(np.abs(nz2))
            rp, rm = float(rk[nz2 > 0].sum()), float(rk[nz2 < 0].sum())
            return (rp - rm) / (rp + rm) if (rp + rm) > 0 else 0.0

        rb = _rb_signed(d)
        rb_ci = bootstrap_ci(d, _rb_signed, seed=SEED + 3, n_boot=min(1000, BOOT_DEFAULT))
        ci_est = bootstrap_ci(d, lambda a: float(np.median(a)), seed=SEED, n_boot=BOOT_DEFAULT)
        ci = {"estimate": fnum(np.median(d)), "lower": ci_est["lower"], "upper": ci_est["upper"],
              "level": 0.95, "method": "bootstrap 差值中位数 95% CI", "unit": unit,
              "bootstrap": ci_est}
        eff = {"type": "rank_biserial_r", "value": fnum(rb),
               "ci_lower": rb_ci["lower"], "ci_upper": rb_ci["upper"], "level": 0.95,
               "ci_method": rb_ci["method"],
               "direction": f"x - y " + ("偏正" if rb > 0 else ("偏负" if rb < 0 else "对称")),
               "magnitude": magnitude_label(rb, "d"),
               "note": f"零差值 {n - n_eff} 对已按 Wilcoxon 默认剔除，有效 n={n_eff}"}
        ts, ps = stats.ttest_rel(x, y)
        sens = {"paired_t_sensitivity": {"statistic": fnum(ts), "p_value": fnum(ps),
                                         "note": "仅作对照：差值正态性不满足，主方法用 Wilcoxon"}}
        test = {"name": "wilcoxon_signed_rank", "label": "Wilcoxon 符号秩检验（非参数）",
                "statistic": fnum(w_stat), "p_value": fnum(p), "alternative": "two-sided",
                "n_effective": n_eff}
        method = test["label"]

    res.update({
        "status": "success", "test": test, "test_name": test["name"], "method_label": method,
        "sensitivity": sens, "effect_size": eff, "confidence_interval": ci,
        "multiple_comparison": {"used": False, "note": "仅一次配对比较，无需多重比较校正"},
        "interpretation_inputs": {
            "n_pairs": n, "p": test["p_value"], "statistic": test["statistic"],
            "df": test.get("df"), "diff_mean": fnum(diff_mean), "effect": eff.get("value"),
            "effect_lower": eff.get("ci_lower"), "effect_upper": eff.get("ci_upper"),
            "ci": ci, "unit": unit, "x": xcol, "y": ycol,
            "mean_x": fnum(x.mean()), "mean_y": fnum(y.mean()),
            "sd_x": fnum(x.std(ddof=1)), "sd_y": fnum(y.std(ddof=1)),
        },
    })
    return res


def analyze_correlation(clean: dict, design: dict) -> dict:
    xcol, ycol = design.get("x"), design.get("y")
    unit_x = _dictionary_for_col(clean["dictionary"], xcol)[0]
    unit_y = _dictionary_for_col(clean["dictionary"], ycol)[0]
    pairs = []
    excluded = 0
    for r in clean["records"]:
        xv, yv = r.get(xcol), r.get(ycol)
        if isinstance(xv, (int, float)) and isinstance(yv, (int, float)):
            pairs.append((float(xv), float(yv)))
        else:
            excluded += 1
    res = {"design": "correlation", "x": xcol, "y": ycol, "units": {xcol: unit_x, ycol: unit_y},
           "assumptions": {}, "warnings": [], "n_complete_pairs": len(pairs),
           "n_excluded_incomplete": excluded}
    if len(pairs) < 3:
        res["status"] = "partial"
        res["warnings"].append(f"完整观测对不足（n={len(pairs)}<3），无法估计相关系数")
        res["test"] = {"name": "not_tested", "reason": "样本量不足"}
        res["effect_size"] = {"type": "spearman_rho", "value": None}
        res["confidence_interval"] = {"estimate": None, "lower": None, "upper": None}
        return res
    x = np.array([p[0] for p in pairs], dtype=float)
    y = np.array([p[1] for p in pairs], dtype=float)
    n = x.size
    if np.ptp(x) == 0 or np.ptp(y) == 0:
        res["status"] = "failed"
        res["warnings"].append("变量方差为零（常数），相关系数不可定义")
        res["test"] = {"name": "not_tested", "reason": "方差为零"}
        res["effect_size"] = {"type": "spearman_rho", "value": None}
        res["confidence_interval"] = {"estimate": None, "lower": None, "upper": None}
        return res

    nx, ny = normality_check(x), normality_check(y)
    # 稳健异常点标记（只标记，不删除；并在敏感性中报告去异常后的对照）
    def robust_outliers(v):
        med = np.median(v)
        mad = np.median(np.abs(v - med))
        scale = 1.4826 * mad if mad > 0 else (v.std(ddof=1) or 1.0)
        z = np.abs(v - med) / scale
        return z > 3.5
    out_mask = robust_outliers(x) | robust_outliers(y)
    n_out = int(out_mask.sum())
    normal_ok = bool(nx["pass"] and ny["pass"]) and n >= 10
    res["assumptions"] = {
        "normality_x": nx, "normality_y": ny,
        "linearity": {"note": "以 Spearman 秩相关与 Pearson 的差异作线性/单调性对照；"
                              "两者差异大提示非线性或受异常点影响"},
        "outliers": {"n_flagged_robust_z_gt_3.5": n_out,
                     "note": "稳健 z 只用于标记与敏感性对照，不删除观测"},
        "independence": {"pass": None, "note": "观测独立性由研究设计保证，数据本身无法检验"},
        "alpha": ALPHA,
    }
    r_p, p_p = stats.pearsonr(x, y)
    rho_s, p_s = stats.spearmanr(x, y)
    tau, p_tau = stats.kendalltau(x, y)

    # Pearson Fisher z CI
    if n > 3 and abs(r_p) < 1:
        zr = float(np.arctanh(r_p))
        se_z = 1 / math.sqrt(n - 3)
        lo_p, hi_p = float(np.tanh(zr - Z_CRIT * se_z)), float(np.tanh(zr + Z_CRIT * se_z))
        lo_p, hi_p = min(lo_p, r_p), max(hi_p, r_p)
    else:
        lo_p, hi_p = max(-1.0, r_p - Z_CRIT / math.sqrt(max(1, n - 3))), \
            min(1.0, r_p + Z_CRIT / math.sqrt(max(1, n - 3)))
    pearson = {"r": fnum(r_p), "p_value": fnum(p_p), "n": int(n),
               "ci_lower": fnum(lo_p), "ci_upper": fnum(hi_p), "level": 0.95,
               "ci_method": "Fisher z 变换 95% CI"}
    # Spearman bootstrap CI
    sp_boot = bootstrap_ci(np.column_stack([x, y]),
                           lambda arr: float(stats.spearmanr(arr[:, 0], arr[:, 1])[0]),
                           seed=SEED, n_boot=BOOT_DEFAULT)
    # 说明：二维数组按"成对整行"重采样，保持 x-y 配对结构
    spearman = {"rho": fnum(rho_s), "p_value": fnum(p_s), "n": int(n),
                "ci_lower": sp_boot["lower"], "ci_upper": sp_boot["upper"], "level": 0.95,
                "ci_method": sp_boot["method"]}

    if normal_ok:
        primary_name = "pearson"
        method = "Pearson 积矩相关（两变量正态性满足）"
        eff = {"type": "pearson_r", "value": fnum(r_p), "r_squared": fnum(r_p ** 2),
               "ci_lower": fnum(lo_p), "ci_upper": fnum(hi_p), "level": 0.95,
               "ci_method": "Fisher z 变换", "magnitude": magnitude_label(r_p, "r"),
               "direction": "正相关" if r_p > 0 else ("负相关" if r_p < 0 else "无线性方向"),
               "benchmark": "小=0.1 中=0.3 大=0.5（仅作参照，需结合领域意义）"}
        ci = {"estimate": fnum(r_p), "lower": fnum(lo_p), "upper": fnum(hi_p), "level": 0.95,
              "method": "Fisher z 变换 Pearson r 95% CI", "estimand": "pearson_r",
              "r_squared": fnum(r_p ** 2)}
        test = {"name": "pearson_r", "label": method, "statistic": fnum(r_p),
                "p_value": fnum(p_p), "df": n - 2, "alternative": "two-sided (r≠0)"}
        sens = {"spearman": spearman, "kendall_tau": {"tau": fnum(tau), "p_value": fnum(p_tau)}}
        tname = "pearson_r"
    else:
        primary_name = "spearman"
        method = ("Spearman 秩相关（正态性前提不满足" +
                  ("，n≥10" if n >= 10 else "，小样本") + "）")
        eff = {"type": "spearman_rho", "value": fnum(rho_s), "r_squared": fnum(rho_s ** 2),
               "ci_lower": sp_boot["lower"], "ci_upper": sp_boot["upper"], "level": 0.95,
               "ci_method": sp_boot["method"], "magnitude": magnitude_label(rho_s, "r"),
               "direction": "正单调相关" if rho_s > 0 else ("负单调相关" if rho_s < 0 else "无单调方向"),
               "benchmark": "小=0.1 中=0.3 大=0.5（仅作参照，需结合领域意义）"}
        ci = {"estimate": fnum(rho_s), "lower": sp_boot["lower"], "upper": sp_boot["upper"],
              "level": 0.95, "method": "bootstrap Spearman ρ 95% CI",
              "estimand": "spearman_rho", "r_squared": fnum(rho_s ** 2), "bootstrap": sp_boot}
        test = {"name": "spearman_rho", "label": method, "statistic": fnum(rho_s),
                "p_value": fnum(p_s), "alternative": "two-sided (ρ≠0)"}
        sens = {"pearson": pearson, "kendall_tau": {"tau": fnum(tau), "p_value": fnum(p_tau)}}

    # 异常点敏感性：剔除被标记点后的主方法重算（仅报告，不替换主结果）
    if n_out > 0 and n - n_out >= 3:
        keep = ~out_mask
        if primary_name == "pearson":
            rr, pp = stats.pearsonr(x[keep], y[keep])
            sens["without_flagged_outliers"] = {"n": int(keep.sum()), "pearson_r": fnum(rr),
                                                "p_value": fnum(pp)}
        else:
            rr, pp = stats.spearmanr(x[keep], y[keep])
            sens["without_flagged_outliers"] = {"n": int(keep.sum()), "spearman_rho": fnum(rr),
                                                "p_value": fnum(pp)}

    res.update({
        "status": "success", "test": test, "test_name": tname if False else test["name"],
        "method_label": method, "primary_method": primary_name,
        "pearson": pearson, "spearman": spearman, "kendall_tau": {"tau": fnum(tau), "p_value": fnum(p_tau)},
        "sensitivity": sens, "effect_size": eff, "confidence_interval": ci,
        "multiple_comparison": {"used": False, "note": "单一预先设定的关联假设，无需多重比较校正"},
        "interpretation_inputs": {
            "x": xcol, "y": ycol, "n": int(n), "p": test["p_value"], "statistic": test["statistic"],
            "method": primary_name, "effect": eff["value"], "effect_lower": eff["ci_lower"],
            "effect_upper": eff["ci_upper"], "ci": ci, "r_squared": eff.get("r_squared"),
            "units": {xcol: unit_x, ycol: unit_y}, "n_outliers": n_out,
            "excluded": excluded, "normal_x_p": nx.get("p_value"), "normal_y_p": ny.get("p_value"),
        },
    })
    return res


def analyze_categorical_assoc(clean: dict, design: dict) -> dict:
    xcol, ycol = design.get("x"), design.get("y")
    table: dict[tuple[str, str], int] = {}
    xs, ys = set(), set()
    n = 0
    for r in clean["records"]:
        xv, yv = r.get(xcol), r.get(ycol)
        if xv is None or yv is None or xv == "" or yv == "":
            continue
        table[(str(xv), str(yv))] = table.get((str(xv), str(yv)), 0) + 1
        xs.add(str(xv))
        ys.add(str(yv))
        n += 1
    res = {"design": "categorical_association", "x": xcol, "y": ycol, "assumptions": {},
           "warnings": []}
    if n < 5 or len(xs) < 2 or len(ys) < 2:
        res["status"] = "partial"
        res["warnings"].append("列联表有效样本或水平不足，无法做关联检验")
        res["test"] = {"name": "not_tested", "reason": "列联表不足"}
        res["effect_size"] = {"type": "cramers_v", "value": None}
        res["confidence_interval"] = {"estimate": None, "lower": None, "upper": None}
        return res
    xl, yl = sorted(xs), sorted(ys)
    obs = np.array([[table.get((a, b), 0) for b in yl] for a in xl], dtype=float)
    chi2, p, dof, expected = stats.chi2_contingency(obs, correction=False)
    min_exp = float(expected.min())
    use_fisher = bool(obs.shape == (2, 2) and min_exp < 5)
    if use_fisher:
        odds, p_f = stats.fisher_exact(obs.astype(int))
        test = {"name": "fisher_exact", "statistic": fnum(odds), "p_value": fnum(p_f),
                "note": f"2x2 表最小期望频数 {min_exp:.2f}<5，改用精确检验"}
        p_use = float(p_f)
    else:
        test = {"name": "chi_square", "statistic": fnum(chi2), "df": int(dof), "p_value": fnum(p),
                "min_expected": fnum(min_exp),
                "note": "Pearson 卡方（无连续性校正）" +
                        ("；最小期望频数<5，结果需谨慎" if min_exp < 5 else "")}
        p_use = float(p)
    v = math.sqrt(chi2 / (n * min(obs.shape[0] - 1, obs.shape[1] - 1))) if chi2 >= 0 else 0.0
    pairs_arr = []
    for i, r in enumerate(clean["records"]):
        if r.get(xcol) not in (None, "") and r.get(ycol) not in (None, ""):
            pairs_arr.append((str(r[xcol]), str(r[ycol])))

    def cramer_v_idx(idx):
        sub = [pairs_arr[k] for k in idx]
        a = sorted({u for u, _ in sub})
        b = sorted({v2 for _, v2 in sub})
        if len(a) < 2 or len(b) < 2:
            return 0.0
        mat = np.zeros((len(a), len(b)))
        ai = {u: i for i, u in enumerate(a)}
        bi = {u: i for i, u in enumerate(b)}
        for u, w in sub:
            mat[ai[u], bi[w]] += 1
        c2 = stats.chi2_contingency(mat, correction=False)[0]
        return math.sqrt(c2 / (len(sub) * min(len(a) - 1, len(b) - 1)))

    rng = np.random.default_rng(SEED)
    boot_v = []
    for _ in range(min(BOOT_DEFAULT, 1000)):
        idx = rng.integers(0, len(pairs_arr), len(pairs_arr))
        try:
            boot_v.append(cramer_v_idx(idx))
        except Exception:
            pass
    if boot_v:
        lo, hi = float(np.percentile(boot_v, 2.5)), float(np.percentile(boot_v, 97.5))
        lo, hi = min(lo, v), max(hi, v)
    else:
        lo = hi = v
    eff = {"type": "cramers_v", "value": fnum(v), "ci_lower": fnum(lo), "ci_upper": fnum(hi),
           "level": 0.95, "ci_method": f"bootstrap(B={min(BOOT_DEFAULT,1000)}, seed={SEED})",
           "magnitude": magnitude_label(v, "v"),
           "benchmark": "小=0.1 中=0.3 大=0.5（df_min=1 时；仅作参照）",
           "direction": "关联强度无方向（V≥0）"}
    ci = {"estimate": fnum(v), "lower": fnum(lo), "upper": fnum(hi), "level": 0.95,
          "method": "bootstrap Cramér's V 95% CI", "estimand": "cramers_v"}
    res.update({
        "status": "success", "table": {"rows": xl, "cols": yl, "counts": obs.astype(int).tolist()},
        "assumptions": {"expected_count": {"min_expected": fnum(min_exp),
                                           "rule": "2x2 且最小期望<5 → Fisher 精确检验",
                                           "pass": not use_fisher},
                        "independence": {"pass": None, "note": "观测独立性由设计保证"}},
        "test": test, "test_name": test["name"],
        "method_label": ("Fisher 精确检验" if use_fisher else "Pearson 卡方检验") + " + Cramér's V",
        "effect_size": eff, "confidence_interval": ci,
        "multiple_comparison": {"used": False, "note": "单一列联表关联检验"},
        "interpretation_inputs": {"x": xcol, "y": ycol, "n": n, "p": fnum(p_use), "effect": fnum(v),
                                  "effect_lower": fnum(lo), "effect_upper": fnum(hi),
                                  "ci": ci, "rows": xl, "cols": yl},
    })
    return res


# ============================================================ 主分析入口

def run_analysis(clean: dict, design: dict) -> dict:
    t = design.get("type")
    if t == "two_group":
        return analyze_two_group(clean, design)
    if t == "multi_group":
        return analyze_multi_group(clean, design)
    if t == "paired":
        return analyze_paired(clean, design)
    if t == "correlation":
        return analyze_correlation(clean, design)
    if t == "categorical_association":
        return analyze_categorical_assoc(clean, design)
    return {"design": "descriptive_only", "status": "partial",
            "warnings": ["未识别到可推断的设计（两组/多组/配对/相关/列联）；仅输出描述统计"],
            "test": {"name": "not_tested", "reason": "未识别设计"}, "effect_size": {"type": None, "value": None},
            "confidence_interval": {"estimate": None, "lower": None, "upper": None},
            "method_label": "描述统计（未做推断）", "assumptions": {},
            "interpretation_inputs": {}}


# ============================================================ 解释生成

def _fmt_p(p) -> str:
    if p is None:
        return "p 不可用"
    if p < 0.001:
        return "p < 0.001"
    return f"p = {p:.4g}"


def build_interpretation(design: dict, analysis: dict, descriptive: dict, clean: dict,
                         uncertainty: list) -> str:
    """把统计结果翻译成可读段落：数字来自 analysis/descriptive，不另造数。"""
    t = design.get("type")
    name_map = {"two_group": "两组独立比较", "multi_group": "多组独立比较", "paired": "配对比较",
                "correlation": "两连续变量关联", "categorical_association": "分类变量列联关联",
                "descriptive_only": "描述统计"}
    lines = []
    if t == "two_group" and analysis.get("status") == "success":
        ip = analysis["interpretation_inputs"]
        lv = ip["levels"]
        p, eff = ip["p"], ip["effect"]
        eff_name = analysis["effect_size"]["type"]
        sig = p is not None and p < ALPHA
        lines.append(
            f"【结论】{name_map[t]}（{design['group_col']}：{lv[0]} n={ip['n1']}，{lv[1]} n={ip['n2']}；"
            f"指标 {design['value_col']}，单位 {ip['unit'] or '未声明'}）："
            f"{lv[0]} 均值 {ip['mean1']:.4g}（SD {ip['sd1']:.4g}），{lv[1]} 均值 {ip['mean2']:.4g}"
            f"（SD {ip['sd2']:.4g}），均值差 {ip['diff']:.4g}。"
            f"按前提检验结果选用{analysis['method_label']}：统计量 {ip['statistic']:.4g}"
            + (f"，df={ip['df']:.4g}" if ip.get("df") is not None else "")
            + f"，{_fmt_p(p)}；效应量 {eff_name} = {eff:.3f}"
            f"（95% CI [{analysis['effect_size']['ci_lower']:.3f}, {analysis['effect_size']['ci_upper']:.3f}]，"
            f"量级：{analysis['effect_size'].get('magnitude')}）；"
            f"关键估计均值差 95% CI [{ip['ci']['lower']:.4g}, {ip['ci']['upper']:.4g}]。")
        if sig:
            if ip["ci"]["lower"] is not None and (ip["ci"]["lower"] > 0 or ip["ci"]["upper"] < 0):
                lines.append(
                    f"【解释】在 α=0.05 下差异有统计学意义，且 95% CI 不跨 0，方向为"
                    f"“{lv[0]} 高于 {lv[1]}”" if (ip["diff"] or 0) > 0 else
                    f"【解释】在 α=0.05 下差异有统计学意义，且 95% CI 不跨 0，方向为“{lv[1]} 高于 {lv[0]}”")
            else:
                lines.append("【解释】p<0.05 但均值差 95% CI 跨 0，证据不一致，需复核前提与样本量，不应急于下结论。")
            lines.append(
                f"【实际意义】统计显著不等于实际/工程上重要：标准化效应量绝对值 {abs(eff):.3f}"
                f"（{analysis['effect_size'].get('magnitude')}），需结合最小有意义差异与领域成本判断；"
                f"不能把“p<0.05”写成“证明有效”。")
        else:
            lines.append(
                f"【解释】在 α=0.05 下未检出统计学显著差异（{_fmt_p(p)}）；这不等于证明两组相同，"
                f"均值差 95% CI [{ip['ci']['lower']:.4g}, {ip['ci']['upper']:.4g}] 给出与数据相容的差异范围，"
                f"区间较宽时提示样本量/精度不足。")
    elif t == "multi_group" and analysis.get("status") == "success":
        ip = analysis["interpretation_inputs"]
        p, eff = ip["p"], ip["effect"]
        _sds = ip.get("group_sds") or {}
        gdesc = "；".join(
            f"{lv} n={ip['group_ns'][lv]} 均值 {ip['group_means'][lv]:.4g}"
            + (f"（SD {_sd:.4g}）" if (_sd := _sds.get(lv, (analysis.get("groups", {}).get(lv, {}) or {}).get("sd"))) is not None else "")
            for lv in ip["levels"])
        lines.append(
            f"【结论】{name_map[t]}（{design['group_col']} 共 {len(ip['levels'])} 组；指标 "
            f"{design['value_col']}，单位 {ip['unit'] or '未声明'}）：{gdesc}。"
            f"按前提检验结果选用{analysis['method_label']}：统计量 {ip['statistic']:.4g}"
            f"，{_fmt_p(p)}；效应量 {analysis['effect_size']['type']} = {eff:.4f}"
            f"（95% CI [{analysis['effect_size']['ci_lower']:.4f}, {analysis['effect_size']['ci_upper']:.4f}]，"
            f"量级：{analysis['effect_size'].get('magnitude')}，表示组别可解释的方差比例）。")
        sig = p is not None and p < ALPHA
        if sig:
            ph = analysis.get("posthoc") or {}
            if ph.get("performed") and ph.get("pairs"):
                sig_pairs = [pr for pr in ph["pairs"] if pr.get("significant_holm")]
                if sig_pairs:
                    _parts = []
                    for pr in sig_pairs:
                        if "mean_diff" in pr:
                            _dv = f"均值差 {pr['mean_diff']:.4g}"
                        elif "median_a" in pr and "median_b" in pr:
                            _dv = f"中位数差 {pr['median_a'] - pr['median_b']:.4g}"
                        else:
                            _dv = "—"
                        _es = pr.get("effect_size") or {}
                        _en = "Hedges' g" if _es.get("type") == "hedges_g" else "rank-biserial r"
                        _parts.append(f"{pr['group_a']} vs {pr['group_b']}：{_dv}，"
                                      f"p_raw={pr['p_raw']:.4g}，Holm 校正 p={pr['p_adj_holm']:.4g}"
                                      f"，{_en}={_es.get('value'):.3f}")
                    txt = "；".join(_parts)
                    lines.append(f"【事后比较】总体检验显著后做全部两两比较（Holm 校正，族大小 {ph['pairs']}）：{txt}。"
                                 f"未列出的配对在 Holm 校正后未达显著。")
                else:
                    lines.append("【事后比较】总体检验显著，但经 Holm 校正后没有两两配对的校正 p<0.05："
                                 "差异可能由组间整体格局或个别观测驱动，需谨慎解释并避免选择性报告。")
            lines.append(
                f"【实际意义】统计显著不等于实际重要：效应量 {eff:.4f}（{analysis['effect_size'].get('magnitude')}）"
                f"表示组别仅解释该指标 {eff * 100:.1f}% 的方差；是否重要需结合领域最小有意义差异判断。")
        else:
            lines.append(
                f"【解释】在 α=0.05 下未检出组间总体差异（{_fmt_p(p)}）；按预先规定未做事后两两比较以避免多重比较膨胀。"
                f"这不等于证明各组相同，尤其当置信区间较宽或样本量较小时。")
    elif t == "paired" and analysis.get("status") == "success":
        ip = analysis["interpretation_inputs"]
        eff = ip["effect"]
        lines.append(
            f"【结论】{name_map[t]}（{design['x']} vs {design['y']}，n={ip['n_pairs']} 对；"
            f"单位 {ip['unit'] or '未声明'}）：差值（x-y）均值 {ip['diff_mean']:.4g}，"
            f"95% CI [{ip['ci']['lower']:.4g}, {ip['ci']['upper']:.4g}]；"
            f"选用{analysis['method_label']}：统计量 {ip['statistic']:.4g}，{_fmt_p(ip['p'])}；"
            f"效应量 {analysis['effect_size']['type']} = {eff:.3f}"
            + (f"（95% CI [{ip['effect_lower']:.3f}, {ip['effect_upper']:.3f}]）" if ip.get('effect_lower') is not None else "")
            + f"，量级：{analysis['effect_size'].get('magnitude')}。")
        sig = ip["p"] is not None and ip["p"] < ALPHA
        lines.append(
            ("【解释】配对差异有统计学意义；" if sig else "【解释】配对差异未达统计学显著，不等于无差异；") +
            f"差值 95% CI [{ip['ci']['lower']:.4g}, {ip['ci']['upper']:.4g}] 给出与数据相容的位置差范围"
            + ("，不跨 0 与检验结论方向一致。" if sig and (ip['ci']['lower'] or 0) > 0 or sig and (ip['ci']['upper'] or 0) < 0 else "。") +
            "统计显著不等于实际重要，需结合最小有意义差异判断。")
    elif t == "correlation" and analysis.get("status") == "success":
        ip = analysis["interpretation_inputs"]
        eff = ip["effect"]
        pm, sm = analysis["pearson"], analysis["spearman"]
        lines.append(
            f"【结论】{name_map[t]}（{design['x']} vs {design['y']}，完整观测 n={ip['n']}；"
            f"单位：{design['x']}={ip['units'].get(design['x']) or '未声明'}，"
            f"{design['y']}={ip['units'].get(design['y']) or '未声明'}）。"
            f"按前提检验结果选用{analysis['method_label']}："
            f"{'ρ' if ip['method'] == 'spearman' else 'r'} = {eff:.4f}"
            f"（95% CI [{analysis['effect_size']['ci_lower']:.4f}, {analysis['effect_size']['ci_upper']:.4f}]，"
            f"方向：{analysis['effect_size'].get('direction')}，量级：{analysis['effect_size'].get('magnitude')}，"
            f"R²={analysis['effect_size'].get('r_squared', 0):.4f}），{_fmt_p(ip['p'])}。"
            f"敏感性对照：Pearson r={pm['r']:.4f}（95% CI [{pm['ci_lower']:.4f}, {pm['ci_upper']:.4f}]，"
            f"p={pm['p_value']:.4g}）；Spearman ρ={sm['rho']:.4f}（95% CI [{sm['ci_lower']:.4f}, {sm['ci_upper']:.4f}]，"
            f"p={sm['p_value']:.4g}）。")
        sig = ip["p"] is not None and ip["p"] < ALPHA
        if sig:
            ci = analysis["effect_size"]
            same_dir = (ci["ci_lower"] > 0) or (ci["ci_upper"] < 0)
            lines.append(
                "【解释】关联具有统计学意义" +
                ("，且主方法效应量 95% CI 不跨 0，方向一致。" if same_dir else
                 "，但效应量 95% CI 跨 0，证据不一致，需谨慎。") +
                f"R²={analysis['effect_size'].get('r_squared', 0):.3f} 表示两变量仅共享约 "
                f"{100 * (analysis['effect_size'].get('r_squared') or 0):.1f}% 的变异，不能据此做个体预测。")
        else:
            lines.append(
                f"【解释】未检出统计学显著的单调/线性关联（{_fmt_p(ip['p'])}）；"
                f"这不等于证明无关联，置信区间 [{analysis['effect_size']['ci_lower']:.4f}, "
                f"{analysis['effect_size']['ci_upper']:.4f}] 仍包含可能具有实际意义的关联强度。")
        lines.append(
            "【实际意义与因果】相关系数不是因果效应：本分析为观测数据关联，不能写成“提高/导致”，"
            "需结合领域机制、混杂控制或实验设计判断；统计显著也不等于工程上重要。")
    elif t == "categorical_association" and analysis.get("status") == "success":
        ip = analysis["interpretation_inputs"]
        lines.append(
            f"【结论】{name_map[t]}（{design['x']} × {design['y']}，n={ip['n']}）："
            f"选用{analysis['method_label']}：统计量 {analysis['test']['statistic']:.4g}，{_fmt_p(ip['p'])}；"
            f"效应量 Cramér's V = {ip['effect']:.3f}（95% CI [{ip['effect_lower']:.3f}, {ip['effect_upper']:.3f}]，"
            f"量级：{analysis['effect_size'].get('magnitude')}）。" +
            ("【解释】两分类变量存在统计学关联；" if ip["p"] is not None and ip["p"] < ALPHA
             else "【解释】未检出统计学关联，不等于独立；") +
            "关联强度需结合 V 与置信区间判断，不能推出因果方向。")
    else:
        lines.append(
            f"【状态】{analysis.get('status', 'partial')}：未完成推断分析（{'; '.join(analysis.get('warnings') or [])}）；"
            "仅给出描述统计与数据质量记录，不给出未经设计的显著性结论。")

    # 异常值敏感性对照（只报告，不替代主结论）
    sw = (analysis.get("sensitivity") or {}).get("without_flagged_outliers")
    if sw and sw.get("p_value") is not None:
        main_p = (analysis.get("test") or {}).get("p_value")
        main_e = (analysis.get("effect_size") or {}).get("value")
        sw_e = sw.get("effect_size")
        sig_same = (main_p is not None and (main_p < ALPHA) == (sw.get("p_value") < ALPHA))
        sign_same = True
        if isinstance(main_e, (int, float)) and isinstance(sw_e, (int, float)):
            sign_same = (abs(main_e) < 1e-12) or (abs(sw_e) < 1e-12) or ((main_e > 0) == (sw_e > 0))
        consistent = bool(sig_same and sign_same)
        lines.append(
            f"【异常值与稳健性】数值列按稳健 z(>3.5) 与 Tukey 3×IQR 远端点只标记不删除；"
            f"剔除 {sw.get('n_flagged_rows')} 个被标记异常行后（剩余 n={sw.get('n_remaining')}），"
            f"同一方法 {sw.get('test')}：{_fmt_p(sw.get('p_value'))}，效应量 {sw.get('effect_size') if sw_e is None else round(sw_e, 4)}；"
            f"主结果：{_fmt_p(main_p)}，效应量 {main_e if main_e is None else round(main_e, 4)}。"
            + ("敏感性与主结果方向/显著性一致，结论对标记异常点不敏感。"
               if consistent else
               "敏感性对照下显著性/方向与主结果不一致，结论对标记异常点敏感，需人工复核后再引用。"))

    # 描述统计口径与限制
    lines.append(
        f"【口径与复算】描述统计基于清洗后表（保留 {clean['row_accounting']['kept_rows']} 行；"
        f"原始 {clean['row_accounting']['raw_rows']} 行，删除完全重复 {clean['row_accounting']['dropped_rows']} 行），"
        "缺失/哨兵/越界值按状态登记为空且**未做任何插补**；统计量单位来自数据字典，"
        "均值/SD 用样本标准差(ddof=1)，分位数用线性插值；检验显著性水平 α=0.05。"
        "所有数字由落盘表复算并写入 verification.json。")
    lines.append(
        "【不适用条件与限制】观察性数据不能作因果推断；独立性由设计假设、无法由数据检验；"
        "显著性检验不证明原假设为真；bootstrap/近似 CI 依赖重采样与分布假定；"
        "若存在未记录的混杂、测量误差、选择性缺失或分组由事后切分得到，结论不适用，需人工确认。"
        "结论仅适用于本数据覆盖的取值范围内，超出范围外推需谨慎。")
    if uncertainty:
        items = "；".join(str(u.get("item") if isinstance(u, dict) else u) for u in uncertainty[:6])
        lines.append(f"【剩余不确定性】{items}。")
    return "\n".join(lines)


def build_effect_ci_summary(analysis: dict) -> tuple[dict, dict]:
    eff = analysis.get("effect_size") or {}
    ci = analysis.get("confidence_interval") or {}
    return eff, ci
