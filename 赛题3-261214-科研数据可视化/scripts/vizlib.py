#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""vizlib —— 科研数据可视化 Skill 的公共底座（只做确定性的读取/解析/记账）。

设计要点
--------
* 不猜文件名：按内容/扩展名发现表、字典、任务与 SQLite；
* 不静默改数据：所有缺失/哨兵/重复/类别写法归一都逐条记账并可回查源定位；
* 不编造单位：单位只来自字典/任务材料，缺就记 `unit_unknown`；
* 不依赖作者本机：全部相对路径 + pathlib/os，缺依赖时如实报 `tool_missing`。
"""
from __future__ import annotations

import csv
import datetime as _dt
import hashlib
import io
import json
import math
import os
import re
import sqlite3
import sys
from typing import Any

# ---------------------------------------------------------------- 常量

SEED = 20261214
SENTINELS = {-999.0, -9999.0, 9999.0, -1e9}
MISSING_TOKENS = {"", "-", "na", "n/a", "nan", "none", "null", "nil", "missing", "#n/a", "\u2014", "\u2013"}
NA_STRINGS = {"", "-", "na", "n/a", "nan", "none", "null", "nil", "missing", "#n/a", "\u2014", "\u2013"}

TEXT_EXT = {".csv", ".tsv", ".txt", ".data", ".dat"}
EXCEL_EXT = {".xlsx", ".xls"}
DB_EXT = {".sqlite", ".sqlite3", ".db"}
JSON_EXT = {".json", ".jsonl"}
DOC_EXT = {".md", ".yaml", ".yml"}
CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def has_cjk(s: Any) -> bool:
    return bool(CJK_RE.search(str(s or "")))


def now_iso() -> str:
    return _dt.datetime.now().astimezone().replace(microsecond=0).isoformat()


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def ensure_dir(path: str) -> str:
    os.makedirs(path, exist_ok=True)
    return path


def write_json(path: str, obj: Any) -> str:
    ensure_dir(os.path.dirname(os.path.abspath(path)) or ".")
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
        f.write("\n")
    return path


def read_json(path: str, default: Any = None) -> Any:
    try:
        with open(path, encoding="utf-8-sig") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return default


def read_text(path: str) -> str:
    for enc in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            with open(path, encoding=enc) as f:
                return f.read()
        except (UnicodeDecodeError, OSError):
            continue
    return ""


def relpath(path: str, start: str) -> str:
    try:
        return os.path.relpath(path, start).replace("\\", "/")
    except ValueError:
        return path.replace("\\", "/")


# ---------------------------------------------------------------- 数字/缺失

def is_blank_token(v: Any) -> bool:
    if v is None:
        return True
    s = str(v).strip()
    return s.casefold() in NA_STRINGS


def parse_number(v: Any) -> float | None:
    """解析数值；不可解析或缺失返回 None。不把 -999 当缺失（由调用方按哨兵判）。"""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        f = float(v)
        return None if (math.isnan(f) or math.isinf(f)) else f
    s = str(v).strip().replace("\u2212", "-").replace("\uff0b", "+")
    if s.casefold() in NA_STRINGS:
        return None
    s = s.replace(",", "").replace("\u3000", " ")
    m = re.fullmatch(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?%?", s)
    if not m:
        return None
    try:
        f = float(s.rstrip("%"))
    except ValueError:
        return None
    if math.isnan(f) or math.isinf(f):
        return None
    return f


def is_sentinel_number(f: float | None) -> bool:
    if f is None:
        return False
    return any(abs(f - s) < 1e-9 for s in SENTINELS)


def fmt_num(x: Any, digits: int = 4) -> str:
    if x is None:
        return ""
    if isinstance(x, float):
        if math.isnan(x):
            return ""
        if x == int(x) and abs(x) < 1e15:
            return str(int(x))
        return f"{x:.{digits}g}"
    return str(x)


def fmt_p(p: float | None) -> str:
    """p 值展示：>=0.001 给三位小数，否则 p < 0.001（避免写 p = 0）。"""
    if p is None or (isinstance(p, float) and math.isnan(p)):
        return "p = NA"
    if p < 0.001:
        return "p < 0.001"
    if p > 0.999:
        return "p > 0.999"
    return f"p = {p:.3f}"


def fmt_p_val(p: float | None) -> str:
    """用于机器核对：p < 0.001 或 p = 0.037。"""
    return fmt_p(p)


# ---------------------------------------------------------------- 表读取

def _decode_bytes(raw: bytes) -> tuple[str, str]:
    for enc in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            return raw.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace"), "utf-8(replace)"


def _split_delim(line: str, delim: str) -> list[str]:
    return next(csv.reader([line], delimiter=delim))


def parse_header_label_unit(name: str) -> tuple[str, str | None]:
    """从表头写法中拆出显示名与单位，如 'Age (day)' → ('Age','day')、'...strength(MPa, megapascals)' → ('...','MPa')。
    仅解析表头明确写出的单位，不猜单位。"""
    s = str(name or "").strip()
    label, unit = s, None
    groups = re.findall(r"[（(]([^()（）]*)[)）]", s)
    if groups:
        label = re.split(r"[（(]", s, 1)[0].strip() or s
        for g in groups:
            gg = g.strip()
            gl = gg.casefold()
            if any(k in gl for k in ("component", "成分", "variable", "变量")):
                continue
            if "kg" in gl and ("m^3" in gl or "m3" in gl or "m³" in gl):
                unit = "kg/m3"; break
            if re.search(r"(?<![a-z])(mpa|kpa|gpa|pa)(?![a-z])", gl):
                unit = re.split(r"[,;，；]", gg)[0].strip(); break
            if re.match(r"^[a-zA-Zµμ°℃%][a-zA-Z0-9µμ°℃%/_^\- ]{0,14}$", gg) and (
                    any(c.isdigit() for c in gg) or any(k in gl for k in (
                        "dpi", "ppm", "ppb", "mm", "cm", "mg", "kg", "ml", "day", "hour", "hour", "min",
                        "sec", "hz", "mol", "°c", "℃"))):
                unit = gg; break
    if unit and len(unit) > 16:
        unit = None
    return label, unit


def read_delimited(path: str) -> dict:
    raw = open(path, "rb").read()
    text, enc = _decode_bytes(raw)
    lines = text.splitlines()
    # 跳过 BOM/空行但保留物理行号
    nonempty = [(i + 1, ln) for i, ln in enumerate(lines) if ln.strip() != ""]
    if not nonempty:
        return {"columns": [], "rows": [], "locators": [], "encoding": enc, "delimiter": ",",
                "notes": ["empty_file"], "source": path, "path": path}
    # 表头前可能有序言/说明行（仪器导出常见）：取第一条被分隔成 ≥2 列且不以 # 开头的行作表头，之前行记入 preamble
    header_idx = 0
    delim = ","
    for idx, (lineno, ln) in enumerate(nonempty):
        if ln.lstrip().startswith("#"):
            continue
        counts = {d: ln.count(d) for d in (",", "\t", ";", "|")}
        cur = max(counts, key=counts.get) if max(counts.values()) > 0 else ","
        if len(_split_delim(ln, cur)) >= 2:
            header_idx, delim = idx, cur
            break
    preamble = [{"line": nonempty[i][0], "text": nonempty[i][1][:300]} for i in range(header_idx)
                if not nonempty[i][1].lstrip().startswith("#")]
    header_line, header_txt = nonempty[header_idx]
    header = [h.strip() for h in _split_delim(header_txt, delim)]
    # 无表头检测（UCI .data / headerless csv）：首行大部分单元格已可解析为数值 → 首行其实是数据行
    numeric_cells = sum(1 for h in header if parse_number(h) is not None)
    headerless = bool(header) and len(header) >= 2 and numeric_cells >= max(1, int(math.ceil(0.6 * len(header))))
    notes: list[str] = []
    if headerless:
        ncol = len(header)
        cols = [f"column_{i + 1}" for i in range(ncol)]
        data_lines = nonempty[header_idx:]
        notes.append(f"headerless_table: 首行 {numeric_cells}/{len(header)} 格可解析为数值，按无表头数据处理（列名暂记为 column_1..{ncol}）")
        header_line = None
    else:
        # 去重列名（保留首列原名，其余加 __2）
        seen: dict[str, int] = {}
        cols = []
        for h in header:
            h = h if h else "column"
            seen[h] = seen.get(h, 0) + 1
            cols.append(h if seen[h] == 1 else f"{h}__{seen[h]}")
        data_lines = nonempty[header_idx + 1:]
    rows, locs = [], []
    for lineno, ln in data_lines:
        if ln.lstrip().startswith("#"):
            continue
        vals = _split_delim(ln, delim)
        if len(vals) < len(cols):
            vals = vals + [""] * (len(cols) - len(vals))
        elif len(vals) > len(cols):
            vals = vals[:len(cols)]
        rows.append([v.strip() for v in vals])
        locs.append(f"L{lineno}")
    return {"columns": cols, "rows": rows, "locators": locs, "encoding": enc,
            "delimiter": delim, "header_line": header_line, "headerless": headerless,
            "preamble": preamble, "notes": notes,
            "source": path, "path": path, "kind": "delimited"}


def read_excel(path: str) -> dict:
    try:
        import pandas as pd
    except ImportError:
        return {"columns": [], "rows": [], "locators": [], "notes": ["tool_missing:pandas"],
                "source": path, "path": path}
    try:
        xl = pd.ExcelFile(path)
        sheets = list(xl.sheet_names)
        best, best_n = None, -1
        for sh in sheets:
            df = xl.parse(sh)
            n = int(df.shape[0])
            if n > best_n:
                best, best_n = (sh, df), n
        sh, df = best
        cols = [str(c).strip() for c in df.columns]
        rows, locs = [], []
        for i, rec in enumerate(df.astype(object).values.tolist()):
            rows.append(["" if (isinstance(v, float) and math.isnan(v)) or v is None
                         else str(v).strip() for v in rec])
            locs.append(f"{sh}!R{i + 2}")
        return {"columns": cols, "rows": rows, "locators": locs, "sheet": sh,
                "sheets": sheets, "notes": [], "source": path, "path": path, "kind": "excel"}
    except Exception as e:  # noqa: BLE001
        return {"columns": [], "rows": [], "locators": [], "notes": [f"read_failed:{type(e).__name__}:{e}"],
                "source": path, "path": path}


def sqlite_tables(path: str) -> list[dict]:
    out = []
    try:
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        cur = con.cursor()
        tabs = [r[0] for r in cur.execute(
            "SELECT name FROM sqlite_master WHERE type IN ('table','view') AND name NOT LIKE 'sqlite_%'")]
        for t in tabs:
            try:
                n = cur.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
                cols = [r[1] for r in cur.execute(f'PRAGMA table_info("{t}")')]
                out.append({"table": t, "rows": int(n), "columns": cols})
            except sqlite3.Error as e:
                out.append({"table": t, "rows": 0, "columns": [], "error": str(e)})
        con.close()
    except sqlite3.Error as e:
        out.append({"table": "", "rows": 0, "columns": [], "error": str(e)})
    return out


def read_sqlite(path: str, table: str | None = None, task_text: str = "") -> dict:
    tabs = [t for t in sqlite_tables(path) if t.get("rows", 0) > 0]
    if not tabs:
        return {"columns": [], "rows": [], "locators": [], "notes": ["sqlite_no_readable_table"],
                "source": path, "path": path}
    pick = None
    if table:
        for t in tabs:
            if t["table"] == table:
                pick = t
    if pick is None:
        # 规则：任务里点名的表优先；否则行数×列数最大（至多 12 列）的表
        named = [t for t in tabs if t["table"] and t["table"].lower() in (task_text or "").lower()]
        cand = named or tabs
        pick = max(cand, key=lambda t: t["rows"] * max(1, min(len(t["columns"]), 12)))
    tname = pick["table"]
    cols, rows, locs = [], [], []
    try:
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        cur = con.execute(f'SELECT * FROM "{tname}"')
        cols = [d[0] for d in cur.description]
        for i, rec in enumerate(cur.fetchall()):
            rows.append(["" if v is None else (str(v).strip() if not isinstance(v, float) else str(v)) for v in rec])
            locs.append(f"{tname}::row{i + 1}")
        con.close()
    except sqlite3.Error as e:
        return {"columns": [], "rows": [], "locators": [], "notes": [f"sqlite_error:{e}"],
                "source": path, "path": path}
    return {"columns": cols, "rows": rows, "locators": locs, "table": tname,
            "tables": [t["table"] for t in tabs], "notes": [],
            "source": path, "path": path, "kind": "sqlite"}


def read_json_table(path: str) -> dict | None:
    try:
        obj = json.load(open(path, encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return None
    recs = None
    if isinstance(obj, list) and obj and all(isinstance(r, dict) for r in obj):
        recs = obj
    elif isinstance(obj, dict):
        for k in ("records", "rows", "data", "items"):
            if isinstance(obj.get(k), list) and obj[k] and all(isinstance(r, dict) for r in obj[k]):
                recs = obj[k]
                break
    if not recs:
        return None
    cols = []
    for r in recs:
        for k in r.keys():
            if str(k) not in cols:
                cols.append(str(k))
    rows = [[("" if r.get(c) is None else str(r.get(c)).strip()) for c in cols] for r in recs]
    return {"columns": cols, "rows": rows, "locators": [f"rec{i + 1}" for i in range(len(rows))],
            "notes": [], "source": path, "path": path, "kind": "json"}


def read_table_file(path: str, table: str | None = None, task_text: str = "") -> dict:
    ext = os.path.splitext(path)[1].lower()
    if ext in TEXT_EXT:
        return read_delimited(path)
    if ext in EXCEL_EXT:
        return read_excel(path)
    if ext in DB_EXT:
        return read_sqlite(path, table=table, task_text=task_text)
    if ext in JSON_EXT:
        got = read_json_table(path)
        if got:
            return got
    return {"columns": [], "rows": [], "locators": [], "notes": ["unsupported_table_file"],
            "source": path, "path": path}


# ---------------------------------------------------------------- 数据字典解析

def _norm_field_entry(v: Any) -> dict:
    if isinstance(v, dict):
        return {
            "unit": v.get("unit") or v.get("units") or v.get("单位") or None,
            "label": v.get("label") or v.get("label_en") or v.get("description") or v.get("desc") or None,
            "label_zh": v.get("label_zh") or v.get("zh") or v.get("名称") or None,
            "label_en": v.get("label_en") or v.get("en") or None,
            "categories": v.get("categories") or v.get("levels") or v.get("values") or None,
            "type": v.get("type") or v.get("dtype") or None,
            "description": v.get("description") or v.get("desc") or v.get("description_zh") or "",
        }
    if isinstance(v, str):
        # 形如 "cm" 或 "Petal length (cm)"
        m = re.search(r"\(([^()]+)\)\s*$", v)
        return {"unit": m.group(1).strip() if m else None, "label": v.strip(),
                "label_zh": None, "label_en": None, "categories": None, "type": None,
                "description": v.strip()}
    return {"unit": None, "label": None, "label_zh": None, "label_en": None,
            "categories": None, "type": None, "description": ""}


def parse_dictionary_file(path: str) -> dict:
    """解析 JSON/YAML/Markdown 形式的数据字典，返回 {fields:{...}, units:{...}, source, qc_rules}。"""
    ext = os.path.splitext(path)[1].lower()
    out = {"fields": {}, "units": {}, "source": relpath(path, os.getcwd()), "qc_rules": [],
           "dataset": "", "raw_unit_notes": []}
    if ext in (".yaml", ".yml"):
        try:
            import yaml
            obj = yaml.safe_load(read_text(path))
        except Exception:
            obj = None
        if isinstance(obj, dict):
            return _dict_from_obj(obj, out, path)
        if obj is not None:
            return out
    if ext == ".json":
        obj = read_json(path)
        if isinstance(obj, dict):
            return _dict_from_obj(obj, out, path)
        return out
    if ext == ".md":
        text = read_text(path)
        # 解析 markdown 表格：| field | unit | description |
        for line in text.splitlines():
            if "|" not in line:
                continue
            cells = [c.strip().strip("`") for c in line.strip().strip("|").split("|")]
            if len(cells) < 2 or not cells[0] or set(cells[0]) <= set("-: "):
                continue
            if cells[0].casefold() in ("field", "column", "字段", "列名", "变量"):
                continue
            fld = cells[0]
            unit = cells[1] if len(cells) > 1 else ""
            desc = cells[2] if len(cells) > 2 else ""
            out["fields"][fld] = {"unit": unit or None, "label": fld, "label_zh": None,
                                  "label_en": None, "categories": None, "type": None,
                                  "description": desc}
            if unit and unit.casefold() not in ("-", "none", "n/a", "na"):
                out["units"][fld] = unit
        return out
    return out


def _dict_from_obj(obj: dict, out: dict, path: str) -> dict:
    out["dataset"] = str(obj.get("dataset") or obj.get("title") or "")
    units = obj.get("units") or obj.get("unit_map") or {}
    if isinstance(units, dict):
        for k, v in units.items():
            if isinstance(v, str) and v.strip():
                out["units"][str(k)] = v.strip()
    fields = None
    for key in ("fields", "columns", "variables", "schema", "dictionary"):
        if isinstance(obj.get(key), (dict, list)):
            fields = obj[key]
            break
    if isinstance(fields, dict):
        for k, v in fields.items():
            ent = _norm_field_entry(v)
            if not ent["unit"] and str(k) in out["units"]:
                ent["unit"] = out["units"][str(k)]
            if not ent["label"]:
                ent["label"] = str(k)
            out["fields"][str(k)] = ent
    elif isinstance(fields, list):
        for item in fields:
            if not isinstance(item, dict):
                continue
            name = item.get("name") or item.get("field") or item.get("column") or item.get("id")
            if not name:
                continue
            ent = _norm_field_entry(item)
            if not ent["unit"] and str(name) in out["units"]:
                ent["unit"] = out["units"][str(name)]
            out["fields"][str(name)] = ent
    for k, unit in out["units"].items():
        if k not in out["fields"]:
            # 只有 units 映射时：unit 是单位，不是字段标签（避免把 kg/m3 当标签）
            out["fields"][k] = {"unit": unit, "label": str(k), "label_zh": None, "label_en": None,
                                "categories": None, "type": None, "description": ""}
        elif not out["fields"][k].get("unit"):
            out["fields"][k]["unit"] = unit
    qc = obj.get("qc_rules") or obj.get("rules") or []
    if isinstance(qc, list):
        out["qc_rules"] = qc
    ref = obj.get("references") or obj.get("citation") or obj.get("source")
    if ref:
        out["reference"] = ref if isinstance(ref, str) else json.dumps(ref, ensure_ascii=False)
    return out


def merge_dictionaries(dicts: list[dict]) -> dict:
    out = {"fields": {}, "units": {}, "qc_rules": [], "dataset": "", "sources": []}
    for d in dicts:
        if not d:
            continue
        if d.get("dataset"):
            out["dataset"] = d["dataset"]
        out["sources"].append(d.get("source", ""))
        for k, v in (d.get("units") or {}).items():
            if v:
                out["units"][k] = v
        for k, v in (d.get("fields") or {}).items():
            prev = out["fields"].get(k, {})
            merged = dict(prev)
            for kk, vv in v.items():
                if vv not in (None, "", []):
                    merged[kk] = vv
            out["fields"][k] = merged
        out["qc_rules"].extend(d.get("qc_rules") or [])
    return out


# ---------------------------------------------------------------- 文本/条款工具

def extract_contract(case: dict) -> tuple[dict, str]:
    """在 case.json（含嵌套）里找 output_contract，统一成 {name: {type, required, desc}}。"""
    def norm(raw):
        out = {}
        def add(name, spec):
            if not isinstance(name, str) or not name:
                return
            if isinstance(spec, dict):
                t = spec.get("type") or spec.get("datatype") or _guess(spec)
                out[name] = {"type": str(t), "required": bool(spec.get("required", True)),
                             "desc": spec.get("description") or spec.get("desc") or ""}
            else:
                out[name] = {"type": str(spec) if isinstance(spec, str) else _guess(spec),
                             "required": True, "desc": ""}
        if isinstance(raw, list):
            for it in raw:
                if isinstance(it, str):
                    add(it, {})
                elif isinstance(it, dict):
                    add(it.get("name") or it.get("field") or it.get("key") or it.get("id"), it)
        elif isinstance(raw, dict):
            inner = None
            for k in ("fields", "properties", "outputs", "required", "items", "schema"):
                if isinstance(raw.get(k), (dict, list)):
                    inner = raw[k]
                    break
            if inner is not None and not any(k in raw for k in ("type", "required")):
                return norm(inner)
            for k, v in raw.items():
                add(k, v)
        return out

    def _guess(spec):
        if isinstance(spec, bool):
            return "boolean"
        if isinstance(spec, (int, float)):
            return "number"
        if isinstance(spec, list):
            return "array"
        if isinstance(spec, dict):
            return "object"
        if isinstance(spec, str):
            s = spec.lower()
            for t in ("string", "number", "integer", "boolean", "array", "object"):
                if t in s:
                    return t
        return "unknown"

    def walk(obj, depth=0):
        if depth > 12:
            return None, ""
        if isinstance(obj, dict):
            for k, v in obj.items():
                if isinstance(k, str) and k in ("output_contract", "outputContract", "output-contract",
                                                "required_outputs", "requiredOutputs",
                                                "result_contract", "resultContract") and v:
                    return norm(v), f"case.json:{k}"
                got, src = walk(v, depth + 1)
                if got:
                    return got, src
        elif isinstance(obj, list):
            for v in obj:
                got, src = walk(v, depth + 1)
                if got:
                    return got, src
        return None, ""

    contract, src = walk(case)
    if contract:
        return contract, src
    # 退路：task.md 中 ```json 块里的 output_contract
    for cand in ("task.md", "task_zh.md", "task_en.md"):
        p = os.path.join(os.path.dirname(case.get("__path__", ".")), cand)
        if not os.path.isfile(p):
            continue
        txt = read_text(p)
        for block in re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", txt, re.S):
            try:
                obj = json.loads(block)
            except json.JSONDecodeError:
                continue
            got, _ = walk(obj)
            if got:
                return got, f"{cand}"
    return {}, ""


def split_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[。！？!?\.;；\n])\s*", text or "")
    return [p.strip() for p in parts if p.strip()]


def find_mentions(text: str, names: list[str]) -> list[str]:
    """按出现顺序/重要度返回任务文本中提到的字段名（支持英文大小写与下划线/空格互认）。"""
    low = (text or "").casefold()
    hits = []
    for n in names:
        if not n:
            continue
        variants = {n.casefold(), n.replace("_", " ").casefold(), n.replace("_", "-").casefold()}
        if any(v and v in low for v in variants):
            hits.append(n)
    return hits
