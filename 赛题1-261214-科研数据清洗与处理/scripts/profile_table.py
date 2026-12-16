#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""字段级盘点（只读）—— 先看清表长什么样，再决定怎么洗。

产出
----
    work/profile.json   字段级明细 + 全表汇总（供质量报告与规则推导复用）
    work/profile.csv    同内容的人读版（一行一个字段）

兼容性
------
* 结构化输入（数据字典/指标规则）支持 JSON 与 YAML；**没有 PyYAML 时**用内置的
  缩进解析器兜底（只覆盖映射/列表/标量这类配置常见结构），不会静默把规则读空。
* 数据字典允许多种写法：顶层 `units`/`physical_bounds`，或逐字段 `fields`/`columns`
  里带 `unit`/`range`/`min`/`max`/`role`。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cleanlib import (STATE_LABEL, classify_cell, looks_like_datetime, read_table,  # noqa: E402
                      robust_stats, strip_text, write_csv, write_json)


# ---------------------------------------------------------------- 结构文件加载

def load_json_maybe(path: str | None):
    if not path or not os.path.isfile(path):
        return {}
    try:
        with open(path, encoding="utf-8-sig") as fh:
            return json.load(fh)
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return {}


def _split_key_value(text: str):
    """在引号/括号之外找第一个 ':'，返回 (key, rest)；没有则 (None, text)。"""
    depth, quote = 0, None
    for i, ch in enumerate(text):
        if quote:
            if ch == quote:
                quote = None
            continue
        if ch in ("'", '"'):
            quote = ch
        elif ch in "[{(":
            depth += 1
        elif ch in "]})":
            depth -= 1
        elif ch == ":" and depth == 0:
            if i + 1 == len(text) or text[i + 1] in " \t":
                return text[:i].strip(), text[i + 1:].strip()
    return None, text


def _split_commas(s: str) -> list[str]:
    parts, buf, depth, quote = [], [], 0, None
    for ch in s:
        if quote:
            buf.append(ch)
            if ch == quote:
                quote = None
            continue
        if ch in ("'", '"'):
            quote = ch
            buf.append(ch)
        elif ch in "[{(":
            depth += 1
            buf.append(ch)
        elif ch in "]})":
            depth -= 1
            buf.append(ch)
        elif ch == "," and depth == 0:
            parts.append("".join(buf).strip())
            buf = []
        else:
            buf.append(ch)
    if "".join(buf).strip():
        parts.append("".join(buf).strip())
    return parts


def _parse_scalar(tok: str):
    t = tok.strip()
    if t == "":
        return None
    if len(t) >= 2 and t[0] == t[-1] and t[0] in ("'", '"'):
        return t[1:-1]
    if t.startswith("[") and t.endswith("]"):
        inner = t[1:-1].strip()
        if not inner:
            return []
        return [_parse_scalar(x) for x in _split_commas(inner)]
    if t.startswith("{") and t.endswith("}"):
        inner = t[1:-1].strip()
        out = {}
        if inner:
            for part in _split_commas(inner):
                k, v = _split_key_value(part)
                if k is not None:
                    out[str(_parse_scalar(k))] = _parse_scalar(v)
        return out
    low = t.casefold()
    if low in ("true", "yes"):
        return True
    if low in ("false", "no"):
        return False
    if low in ("null", "none", "~"):
        return None
    try:
        if re.fullmatch(r"[+-]?\d+", t):
            return int(t)
        if re.fullmatch(r"[+-]?(?:\d+\.\d*|\.\d+)(?:[eE][+-]?\d+)?", t):
            return float(t)
    except ValueError:
        pass
    return t


def _strip_comment(line: str) -> str:
    quote = None
    for i, ch in enumerate(line):
        if quote:
            if ch == quote:
                quote = None
        elif ch in ("'", '"'):
            quote = ch
        elif ch == "#" and (i == 0 or line[i - 1] in " \t"):
            return line[:i]
    return line


def mini_yaml_load(text: str):
    """极简 YAML 子集解析器（映射/列表/内联 [] {} / 引号 / 标量），无 PyYAML 时兜底。"""
    lines = []
    for raw in text.splitlines():
        if raw.strip() in ("---", "..."):
            continue
        clean = _strip_comment(raw).rstrip()
        if not clean.strip():
            continue
        indent = len(clean) - len(clean.lstrip(" "))
        lines.append((indent, clean.lstrip(" ")))

    def parse_block(i: int, indent: int):
        if i >= len(lines):
            return None, i
        is_list = lines[i][1].startswith("- ") or lines[i][1] == "-"
        if is_list:
            out = []
            while i < len(lines) and lines[i][0] == indent and (
                    lines[i][1].startswith("- ") or lines[i][1] == "-"):
                item_text = lines[i][1][1:].lstrip()
                i += 1
                if item_text == "":
                    if i < len(lines) and lines[i][0] > indent:
                        val, i = parse_block(i, lines[i][0])
                    else:
                        val = None
                    out.append(val)
                    continue
                k, v = _split_key_value(item_text)
                if k is not None:
                    item = {}
                    if v != "":
                        item[str(_parse_scalar(k))] = _parse_scalar(v)
                    else:
                        if i < len(lines) and lines[i][0] > indent:
                            val, i = parse_block(i, lines[i][0])
                        else:
                            val = None
                        item[str(_parse_scalar(k))] = val
                    if i < len(lines) and lines[i][0] > indent and not lines[i][1].startswith("- "):
                        extra, i = parse_block(i, lines[i][0])
                        if isinstance(extra, dict):
                            item.update(extra)
                    out.append(item)
                else:
                    out.append(_parse_scalar(item_text))
            return out, i
        out = {}
        while i < len(lines) and lines[i][0] == indent and not (
                lines[i][1].startswith("- ") or lines[i][1] == "-"):
            k, v = _split_key_value(lines[i][1])
            i += 1
            if k is None:
                continue
            if v != "":
                out[str(_parse_scalar(k))] = _parse_scalar(v)
            elif i < len(lines) and lines[i][0] > indent:
                val, i = parse_block(i, lines[i][0])
                out[str(_parse_scalar(k))] = val
            else:
                out[str(_parse_scalar(k))] = None
        return out, i

    if not lines:
        return {}
    obj, _ = parse_block(0, lines[0][0])
    return obj if obj is not None else {}


def load_yaml_maybe(path: str | None):
    """读 YAML/JSON 配置：优先 PyYAML，其次内置解析器，最后尝试 JSON。"""
    if not path or not os.path.isfile(path):
        return {}
    try:
        import yaml
        try:
            with open(path, encoding="utf-8-sig") as fh:
                return yaml.safe_load(fh) or {}
        except Exception:
            pass
    except ImportError:
        pass
    try:
        text = open(path, encoding="utf-8-sig").read()
    except (OSError, UnicodeDecodeError):
        return {}
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    try:
        return mini_yaml_load(text) or {}
    except Exception:
        return {}


def load_struct_maybe(path: str | None):
    """输入用的通用结构化加载：JSON 或 YAML 都吃（按内容而不是扩展名）。"""
    if not path or not os.path.isfile(path):
        return {}
    obj = load_json_maybe(path)
    if obj:
        return obj
    return load_yaml_maybe(path)


# ---------------------------------------------------------------- 字典/规则归一

_BOUND_KEYS = ("physical_bounds", "bounds", "valid_range", "range", "ranges",
               "物理范围", "合理范围", "允许范围", "valid_bounds")
_UNIT_KEYS = ("units", "unit", "单位", "量纲")
_FIELDS_KEYS = ("fields", "columns", "variables", "field_definitions",
                "metrics", "indicators", "字段", "字段定义", "指标")


def _as_bound(v):
    if isinstance(v, (list, tuple)) and len(v) == 2:
        try:
            return [float(v[0]), float(v[1])]
        except (TypeError, ValueError):
            return None
    if isinstance(v, dict):
        lo = v.get("min", v.get("lower", v.get("lo", v.get("下限"))))
        hi = v.get("max", v.get("upper", v.get("hi", v.get("上限"))))
        if lo is not None and hi is not None:
            try:
                return [float(lo), float(hi)]
            except (TypeError, ValueError):
                return None
    if isinstance(v, str) and re.search(r"-?\d", v):
        nums = re.findall(r"-?\d+(?:\.\d+)?", v)
        if len(nums) >= 2:
            try:
                return [float(nums[0]), float(nums[1])]
            except ValueError:
                return None
    return None


def normalize_dictionary(dictionary) -> dict:
    """把各种写法的数据字典归一成 {units, bounds, roles, primary_key, tokens, notes}。"""
    out = {"units": {}, "bounds": {}, "roles": {}, "primary_key": None, "tokens": {},
           "notes": []}
    if not isinstance(dictionary, (dict, list)):
        return out
    if isinstance(dictionary, list):
        dictionary = {"fields": dictionary}
    d = dictionary

    for k in _UNIT_KEYS:
        v = d.get(k)
        if isinstance(v, dict):
            for fk, fv in v.items():
                if isinstance(fv, str) and fv.strip():
                    out["units"][str(fk)] = fv.strip()
        elif isinstance(v, str):
            out["notes"].append(f"顶层 {k} 为字符串（{v[:30]}），无法逐字段对齐")
    for k in _BOUND_KEYS:
        v = d.get(k)
        if isinstance(v, dict):
            for fk, fv in v.items():
                b = _as_bound(fv)
                if b:
                    out["bounds"][str(fk)] = b

    specs = {}
    for k in _FIELDS_KEYS:
        v = d.get(k)
        if isinstance(v, dict):
            specs.update({str(fk): fv for fk, fv in v.items()})
        elif isinstance(v, list):
            for item in v:
                if isinstance(item, dict):
                    name = (item.get("name") or item.get("field") or item.get("column")
                            or item.get("key") or item.get("metric") or item.get("variable"))
                    if name:
                        specs[str(name)] = item
    for name, spec in specs.items():
        if isinstance(spec, str):
            out["units"].setdefault(name, spec)
            continue
        if not isinstance(spec, dict):
            continue
        for uk in ("unit", "units", "单位", "量纲"):
            if isinstance(spec.get(uk), str) and spec[uk].strip():
                out["units"].setdefault(name, spec[uk].strip())
        for bk in _BOUND_KEYS:
            if bk in spec:
                b = _as_bound(spec.get(bk))
                if b:
                    out["bounds"].setdefault(name, b)
                    break
        if name not in out["bounds"] and ("min" in spec or "max" in spec):
            b = _as_bound([spec.get("min"), spec.get("max")])
            if b:
                out["bounds"][name] = b
        role = spec.get("role") or spec.get("type") or spec.get("kind") or spec.get("semantic")
        if isinstance(role, str) and role.strip():
            out["roles"][name] = role.strip().casefold()
        if spec.get("primary_key") is True or spec.get("is_key") is True:
            out["primary_key"] = name
        for tk in ("missing_codes", "special_values", "fault_tokens", "codes"):
            tv = spec.get(tk)
            if isinstance(tv, dict):
                for cat, vals in tv.items():
                    if isinstance(vals, (list, tuple)):
                        out["tokens"].setdefault(str(cat), []).extend(str(x) for x in vals)
            elif isinstance(tv, list):
                out["tokens"].setdefault("blank", []).extend(str(x) for x in tv)

    pk = d.get("primary_key") or d.get("primary_keys") or d.get("unique_key") or d.get("主键")
    if not out["primary_key"] and pk:
        out["primary_key"] = pk if isinstance(pk, (str, list)) else str(pk)

    qc = d.get("qc_rules")
    if isinstance(qc, list):
        for item in qc:
            if not isinstance(item, dict):
                continue
            toks = item.get("tokens") or item.get("values") or item.get("codes")
            ctx = " ".join(str(item.get(k, "")) for k in
                           ("rule", "state", "category", "type", "detail")).casefold()
            if isinstance(toks, list) and toks:
                mapped = None
                if "sentinel" in ctx or "哨兵" in ctx:
                    mapped = "sentinel"
                elif "lod" in ctx or "检出限" in ctx or "detect" in ctx:
                    mapped = "lod"
                elif "nd" in ctx or "未检测" in ctx or "未测" in ctx or "not detected" in ctx:
                    mapped = "nd"
                elif "missing" in ctx or "缺失" in ctx or "blank" in ctx or "空" in ctx:
                    mapped = "blank"
                if mapped:
                    out["tokens"].setdefault(mapped, []).extend(str(x) for x in toks)
            for tk in ("token", "value", "code"):
                if isinstance(item.get(tk), str) and item[tk].strip():
                    mapped = None
                    if "sentinel" in ctx or "哨兵" in ctx:
                        mapped = "sentinel"
                    elif "lod" in ctx or "检出限" in ctx:
                        mapped = "lod"
                    elif "nd" in ctx or "未检测" in ctx or "未测" in ctx:
                        mapped = "nd"
                    elif "missing" in ctx or "缺失" in ctx or "blank" in ctx:
                        mapped = "blank"
                    if mapped:
                        out["tokens"].setdefault(mapped, []).append(item[tk].strip())
    return out


_RULE_ITEM_NAME_KEYS = ("name", "metric", "field", "column", "variable", "indicator", "id", "key")
_RULE_ITEM_BOUND_KEYS = ("bounds", "physical_bounds", "valid_bounds", "valid_range", "range",
                         "limits", "limit", "允许范围", "物理范围", "合理范围")
_RULE_ITEM_UNIT_KEYS = ("unit", "units", "单位", "量纲")


def _metric_items(metric_rules: dict) -> dict:
    """把指标规则里的逐指标配置归一成 {指标名: 配置}。

    兼容三种写法：metrics 为 dict、metrics 为 [ {name, unit, bounds...} ] 列表，
    或顶层直接以指标名为键（无 metrics 包裹）。"""
    if not isinstance(metric_rules, dict):
        return {}
    raw = None
    for k in ("metrics", "indicators", "variables", "fields", "指标"):
        if k in metric_rules and isinstance(metric_rules[k], (dict, list)):
            raw = metric_rules[k]
            break
    out: dict = {}
    if isinstance(raw, dict):
        return {str(k): v for k, v in raw.items()}
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, dict):
                name = next((item.get(k) for k in _RULE_ITEM_NAME_KEYS if item.get(k)), None)
                if name:
                    out[str(name)] = item
        if out:
            return out
    skip = {"units", "bounds", "qc_rules", "fault_tokens", "missing_tokens", "special_tokens",
            "qc_tokens", "tokens", "precision", "version", "default_unit", "notes", "note"}
    for k, v in metric_rules.items():
        if k in skip or not isinstance(v, dict):
            continue
        if any(kk in v for kk in _RULE_ITEM_UNIT_KEYS + _RULE_ITEM_BOUND_KEYS + ("min", "max")):
            out[str(k)] = v
    return out


def collect_bounds(dictionary, metric_rules: dict) -> dict:
    """把两处来源的物理上下限合并：字典优先，指标规则补充。"""
    bounds: dict[str, list] = {}
    for k, v in _metric_items(metric_rules or {}).items():
        if isinstance(v, dict):
            b = None
            for bk in _RULE_ITEM_BOUND_KEYS:
                if bk in v:
                    b = _as_bound(v.get(bk))
                    if b:
                        break
            if not b and ("min" in v or "max" in v):
                b = _as_bound([v.get("min"), v.get("max")])
            if b:
                bounds[str(k)] = b
    for k, v in ((metric_rules or {}).get("bounds") or {}).items():
        b = _as_bound(v)
        if b:
            bounds.setdefault(str(k), b)
    nd = normalize_dictionary(dictionary)
    for k, v in nd["bounds"].items():
        bounds[k] = v
    return bounds


def collect_units(dictionary, metric_rules: dict) -> dict:
    units: dict[str, str] = {}
    for k, v in _metric_items(metric_rules or {}).items():
        if isinstance(v, dict):
            for uk in _RULE_ITEM_UNIT_KEYS:
                uv = v.get(uk)
                if isinstance(uv, str) and uv.strip():
                    units.setdefault(str(k), uv.strip())
                    break
    for k, v in ((metric_rules or {}).get("units") or {}).items():
        if isinstance(v, str) and v.strip():
            units.setdefault(k, v.strip())
    nd = normalize_dictionary(dictionary)
    for k, v in nd["units"].items():
        units[k] = v
    return units


_TOKEN_ALIASES = {
    "sentinel": ("sentinel", "sentinels", "哨兵", "sentinel_values", "invalid_codes"),
    "nd": ("nd", "not_detected", "notdetected", "未检测", "未测", "nondetect"),
    "lod": ("lod", "below_lod", "below_detection_limit", "检出限", "低于检出限"),
    "blank": ("blank", "missing", "empty", "缺失", "空值", "na_values"),
}


def collect_tokens(metric_rules, dictionary=None) -> dict:
    out: dict[str, list[str]] = {}
    sources = []
    if isinstance(metric_rules, dict):
        for k in ("fault_tokens", "missing_tokens", "special_tokens", "qc_tokens", "tokens"):
            if isinstance(metric_rules.get(k), dict):
                sources.append(metric_rules[k])
    if isinstance(dictionary, (dict, list)):
        nd = normalize_dictionary(dictionary)
        if nd["tokens"]:
            sources.append(nd["tokens"])
    for src in sources:
        for cat, vals in src.items():
            key = str(cat).strip().casefold()
            target = next((t for t, aliases in _TOKEN_ALIASES.items() if key in aliases), None)
            if not target:
                # 兼容带后缀/前缀的写法：missing_sentinel / nd_tokens / lod_tokens / missing_blank ...
                if "lod" in key or "detect_limit" in key or "检出" in key:
                    target = "lod"
                elif "sentinel" in key or "哨兵" in key:
                    target = "sentinel"
                elif "nd" in key or "not_detect" in key or "未检测" in key or "未测" in key:
                    target = "nd"
                elif any(w in key for w in ("blank", "missing", "empty", "缺失", "空")):
                    target = "blank"
            if not target:
                continue
            if isinstance(vals, str):
                vals = [vals]
            if isinstance(vals, (list, tuple)):
                out.setdefault(target, []).extend(str(x) for x in vals if str(x) != "")
    return out


def field_roles(dictionary) -> dict:
    return normalize_dictionary(dictionary)["roles"]


def primary_key_of(dictionary):
    return normalize_dictionary(dictionary)["primary_key"]


# ---------------------------------------------------------------- 盘点

def profile(table_path: str, dictionary, metric_rules) -> dict:
    ds = read_table(table_path)
    header, rows = ds["header"], ds["rows"]
    line_numbers = ds.get("line_numbers") or list(range(2, len(rows) + 2))
    header = [strip_text(h) for h in header]
    tokens = collect_tokens(metric_rules, dictionary)
    bounds = collect_bounds(dictionary, metric_rules)
    units = collect_units(dictionary, metric_rules)
    roles = field_roles(dictionary)

    fields = []
    for j, name in enumerate(header):
        states = Counter()
        numeric, dec_places, unit_variants = [], Counter(), Counter()
        pad = 0
        date_like = 0
        nonblank = 0
        for r in rows:
            raw = r[j] if j < len(r) else ""
            if strip_text(raw):
                nonblank += 1
                if looks_like_datetime(raw):
                    date_like += 1
            if isinstance(raw, str) and raw != strip_text(raw) and strip_text(raw):
                pad += 1
            st, val, info = classify_cell(raw, tokens)
            states[st] += 1
            if val is not None:
                numeric.append(float(val))
                if info.get("decimals") is not None:
                    dec_places[info["decimals"]] += 1
                if info.get("unit"):
                    unit_variants[info["unit"]] += 1

        n = len(rows) or 1
        missing = states["blank"] + states["sentinel"] + states["nd"] + states["lod"]
        st = robust_stats(numeric)
        b = bounds.get(name)
        violation = [v for v in numeric if b and (v < b[0] or v > b[1])]
        row_j = {
            "field": name,
            "role_declared": roles.get(name),
            "n_rows": len(rows),
            "n_number": states["number"] + states["true_zero"],
            "n_true_zero": states["true_zero"],
            "n_blank": states["blank"],
            "n_sentinel": states["sentinel"],
            "n_nd": states["nd"],
            "n_lod": states["lod"],
            "n_text": states["text"],
            "n_missing": missing,
            "missing_rate": round(missing / n, 6),
            "n_whitespace_padded": pad,
            "n_unit_suffix_cells": sum(unit_variants.values()),
            "unit_variants": dict(unit_variants),
            "unit_declared": units.get(name),
            "n_datetime_like": date_like,
            "datetime_like": bool(nonblank and date_like / nonblank >= 0.8),
            "distinct": len({strip_text(r[j]) for r in rows if j < len(r)}),
            "decimal_places": {str(k): v for k, v in sorted(dec_places.items())},
            "numeric_median": st["median"],
            "mad": st["mad"],
            "robust_scale": st["scale"],
            "min": min(numeric) if numeric else None,
            "max": max(numeric) if numeric else None,
            "bounds": b,
            "n_out_of_bounds": len(violation),
            "state_counts": {STATE_LABEL.get(k, k): v for k, v in states.items() if v},
        }
        fields.append(row_j)

    keys = [tuple(strip_text(v) for v in r) for r in rows]
    dup_groups = {k: c for k, c in Counter(keys).items() if c > 1}
    summary = {
        "table": ds["meta"],
        "line_numbers_head": line_numbers[:3],
        "n_rows": len(rows),
        "n_cols": len(header),
        "fields": fields,
        "duplicate_groups": len(dup_groups),
        "duplicate_extra_rows": sum(c - 1 for c in dup_groups.values()),
        "total_out_of_bounds": sum(f["n_out_of_bounds"] for f in fields),
        "total_missing": sum(f["n_missing"] for f in fields),
        "total_whitespace_padded": sum(f["n_whitespace_padded"] for f in fields),
        "bounds_source": sorted(bounds),
        "primary_key": primary_key_of(dictionary),
        "has_dictionary": bool(dictionary),
        "has_metric_rules": bool(metric_rules),
    }
    return {"summary": summary, "fields": fields}


def main():
    ap = argparse.ArgumentParser(description="字段级盘点（只读，不改源文件）")
    ap.add_argument("--table", required=True)
    ap.add_argument("--dictionary", default=None)
    ap.add_argument("--metric-rules", default=None)
    ap.add_argument("--work", default="work")
    a = ap.parse_args()

    if not os.path.isfile(a.table):
        print(f"错误：找不到表文件 {a.table}", file=sys.stderr)
        sys.exit(2)
    dictionary = load_struct_maybe(a.dictionary)
    metric_rules = load_struct_maybe(a.metric_rules)
    prof = profile(a.table, dictionary, metric_rules)

    os.makedirs(a.work, exist_ok=True)
    write_json(os.path.join(a.work, "profile.json"), prof)
    cols = ["field", "n_rows", "n_number", "n_true_zero", "n_blank", "n_sentinel", "n_nd",
            "n_lod", "n_text", "missing_rate", "n_whitespace_padded", "unit_declared",
            "distinct", "min", "max", "bounds", "n_out_of_bounds", "datetime_like"]
    write_csv(os.path.join(a.work, "profile.csv"), cols,
              [[f.get(c, "") for c in cols] for f in prof["fields"]])

    s = prof["summary"]
    print(f"表: {os.path.basename(a.table)}  {s['n_rows']} 行 × {s['n_cols']} 列")
    print(f"编码: {s['table'].get('encoding', {}).get('encoding')}  分隔符: {s['table'].get('delimiter')}"
          f"  表头行: {s['table'].get('header_line')}")
    if s["table"].get("preamble"):
        print(f"表头前说明行: {len(s['table']['preamble'])} 行（已跳过，原文入 manifest）")
    if s["table"].get("blank_rows_skipped"):
        print(f"空行跳过: {len(s['table']['blank_rows_skipped'])} 行")
    print(f"缺失: {s['total_missing']} 处  空白污染: {s['total_whitespace_padded']} 处  "
          f"越界: {s['total_out_of_bounds']} 处  重复多余行: {s['duplicate_extra_rows']}")
    print(f"字典: {'有' if s['has_dictionary'] else '缺'}  指标规则: {'有' if s['has_metric_rules'] else '缺'}"
          f"  主键: {s.get('primary_key') or '未声明'}")
    for f in prof["fields"]:
        if f["n_missing"] or f["n_out_of_bounds"] or f["n_whitespace_padded"] or f["datetime_like"]:
            print(f"  {f['field']:<22} 缺失 {f['n_missing']:>3}（{f['missing_rate']*100:>5.2f}%）"
                  f" 越界 {f['n_out_of_bounds']:>3}  空白 {f['n_whitespace_padded']:>2}"
                  + ("  日期列" if f["datetime_like"] else ""))
    print(f"\n已写出 {os.path.join(a.work, 'profile.json')} 与 profile.csv")


if __name__ == "__main__":
    main()
