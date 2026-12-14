#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""cleanlib —— 科研表格清洗的共享底座（纯标准库优先，pandas/openpyxl 可选）。

设计原则
--------
1. **只读源文件，不改源文件**：所有输出写到 work/ 与 output/，源文件哈希入账。
2. **不猜**：解析失败、单位不认识、主键依据不足 → 记为 uncertainty，不静默处理。
3. **精度优先**：数值一律用 Decimal 承载，保留源文件小数位数；换算再做量化。
4. **确定性**：不使用随机数；输出按固定顺序排序；同一输入两次运行应得到相同字节。
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import unicodedata
from decimal import Decimal, InvalidOperation, getcontext
from statistics import median

getcontext().prec = 28

# ---------------------------------------------------------------- 基础 IO

ENCODINGS = ("utf-8-sig", "utf-8", "gb18030", "cp936", "cp1252", "latin-1")
DELIMS = (",", "\t", ";", "|")


def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def probe_encoding(path: str) -> dict:
    """逐编码试读，返回实际可用编码与替换字符数（乱码不是"猜一个能读的"就完事）。"""
    raw = open(path, "rb").read()
    tries = []
    for enc in ENCODINGS:
        try:
            text = raw.decode(enc)
        except UnicodeDecodeError as e:
            tries.append({"encoding": enc, "ok": False, "error": str(e)[:80]})
            continue
        bad = text.count("\ufffd")
        tries.append({"encoding": enc, "ok": True, "replacement_chars": bad})
        if bad == 0:
            return {"encoding": enc, "replacement_chars": 0, "tried": tries}
    for t in tries:
        if t.get("ok"):
            return {"encoding": t["encoding"], "replacement_chars": t["replacement_chars"],
                    "tried": tries, "degraded": True}
    return {"encoding": "latin-1", "replacement_chars": None, "tried": tries, "degraded": True}


def _guess_delim(sample: str, default: str = ",") -> str:
    head = sample.splitlines()[0] if sample.splitlines() else ""
    counts = {d: head.count(d) for d in DELIMS}
    best = max(counts, key=counts.get)
    return best if counts[best] > 0 else default


def read_table(path: str) -> dict:
    """读 csv/tsv/xlsx，返回 {header, rows, meta}。rows 为原始字符串二维列表。"""
    ext = os.path.splitext(path)[1].lower()
    meta: dict = {"path": os.path.abspath(path), "ext": ext, "sha256": sha256(path),
                  "bytes": os.path.getsize(path)}
    if ext in (".csv", ".tsv", ".txt"):
        enc = probe_encoding(path)
        meta["encoding"] = enc
        with open(path, encoding=enc["encoding"], newline="") as fh:
            sample = fh.read(65536)
            fh.seek(0)
            delim = "\t" if ext == ".tsv" else _guess_delim(sample)
            meta["delimiter"] = "TAB" if delim == "\t" else delim
            rows = list(csv.reader(fh, delimiter=delim))
        if not rows:
            return {"header": [], "rows": [], "meta": meta}
        return {"header": [c for c in rows[0]], "rows": [r for r in rows[1:]], "meta": meta}

    if ext in (".xlsx", ".xls", ".xlsm"):
        try:
            import pandas as pd
        except ImportError:
            meta["tool_missing"] = "pandas(openpyxl)"
            raise RuntimeError("需要 pandas/openpyxl 才能读 xlsx；请降级为 csv 或安装依赖")
        try:
            df = pd.read_excel(path, dtype=object, header=0)
        except Exception as e:  # 损坏文件要报出来，不要静默
            raise RuntimeError(f"xlsx 读取失败（可能损坏或加密）: {e}")
        header = [str(c) for c in df.columns]
        rows = [[("" if (v is None or (isinstance(v, float) and v != v)) else str(v)) for v in rec]
                for rec in df.itertuples(index=False, name=None)]
        meta["engine"] = "pandas.read_excel"
        return {"header": header, "rows": rows, "meta": meta}

    if ext == ".json":
        data = json.load(open(path, encoding="utf-8"))
        if isinstance(data, list) and data and isinstance(data[0], dict):
            header = []
            for rec in data:
                for k in rec:
                    if k not in header:
                        header.append(k)
            rows = [[("" if rec.get(h) is None else str(rec.get(h))) for h in header] for rec in data]
            meta["encoding"] = {"encoding": "utf-8", "replacement_chars": 0}
            return {"header": header, "rows": rows, "meta": meta}
        raise RuntimeError("json 输入不是记录数组，无法当表处理")

    raise RuntimeError(f"不支持的表扩展名: {ext}")


def write_csv(path: str, header: list, rows: list) -> str:
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(header)
        for r in rows:
            w.writerow(r)
    return os.path.abspath(path)


def write_json(path: str, obj) -> str:
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=2, default=str)
    return os.path.abspath(path)


def write_text(path: str, text: str) -> str:
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    return os.path.abspath(path)


# ---------------------------------------------------------------- 文本归一

SPACE_RE = re.compile(r"[\s\u00a0\u3000]+")
UNIT_SUFFIX_RE = re.compile(
    r"^(?P<num>[-+−]?\d[\d,，\s]*(?:\.[\d]+)?(?:[eE][-+]?\d+)?)\s*"
    r"(?P<unit>(?:mg|μg|µg|ug|ng|g|kg|mL|ml|L|dL|/|·|%|mol|mmol|μmol|day|d|h|s|MPa|kPa|Pa|℃|°C)"
    r"[A-Za-z0-9/·\.\-³³²]*)?$")


def strip_text(s: str) -> str:
    """去首尾空白（含全角/不换行空格）、压缩内部连续空白、NFKC 归一全角数字。"""
    if s is None:
        return ""
    t = unicodedata.normalize("NFKC", str(s))
    t = t.replace("\u00a0", " ").replace("\u3000", " ")
    t = SPACE_RE.sub(" ", t).strip()
    return t


def case_key(s: str) -> str:
    """比较用的键：大小写不敏感 + 空白归一（不动数值）。"""
    return strip_text(s).casefold()


PLAIN_NUM = re.compile(r"^[-+]?(?:\d+(?:\.\d*)?|\.\d+)$")
SCI_NUM = re.compile(r"^[-+]?(?:\d+(?:\.\d*)?|\.\d+)[eE][-+]?\d+$")
THOUSANDS = re.compile(r"^[-+]?\d{1,3}(?:[,， ]\d{3})+(?:\.\d+)?$")
DEC_COMMA = re.compile(r"^[-+]?\d+,\d+$")
NUM_UNIT = re.compile(r"^(?P<num>[-+]?(?:\d+(?:\.\d*)?|\.\d+))\s*(?P<unit>[A-Za-zµμ°%][\w/·\-\^³².]{0,14})$")


def parse_number(raw: str):
    """把单元格解析成 (Decimal|None, info)。info 记录单位后缀、千分位、科学计数、小数位。"""
    info = {"flags": [], "unit": None, "decimals": None}
    if raw is None:
        return None, info
    s = unicodedata.normalize("NFKC", str(raw)).replace("\u2212", "-").strip()
    if s == "":
        return None, info

    body, unit = s, None
    if not (PLAIN_NUM.match(s) or SCI_NUM.match(s) or THOUSANDS.match(s) or DEC_COMMA.match(s)):
        m = NUM_UNIT.match(s)
        if not m:
            return None, info
        body, unit = m.group("num"), m.group("unit")
        info["unit"] = unit
        info["flags"].append("unit_suffix")

    if THOUSANDS.match(body):
        body = re.sub(r"[,， ]", "", body)
        info["flags"].append("thousands_sep")
    elif DEC_COMMA.match(body):
        body = body.replace(",", ".")
        info["flags"].append("decimal_comma")
    if SCI_NUM.match(body):
        info["flags"].append("scientific")

    try:
        dec = Decimal(body)
    except InvalidOperation:
        return None, info
    if "." in body and not SCI_NUM.match(body):
        info["decimals"] = len(body.split(".", 1)[1])
    return dec, info


def fmt_number(dec: Decimal, decimals=None) -> str:
    """输出数值文本：给了小数位就按位补齐（保精度），否则输出最短等价形式，绝不写科学计数。"""
    if dec is None:
        return ""
    if decimals is not None:
        dec = dec.quantize(Decimal(1).scaleb(-decimals))
        return format(dec, "f")
    s = format(dec.normalize(), "f")
    return s


# ---------------------------------------------------------------- 四态缺失

DEFAULT_TOKENS = {
    "sentinel": ["-999", "-9999", "-9999.0", "-999.0", "-1e9"],
    "blank": ["", "NA", "N/A", "n/a", "null", "NULL", "NaN", "nan", "-", "--", "—", "无", "缺"],
    "nd": ["ND", "N.D.", "n.d.", "not detected", "未检测", "未测", "未检出"],
    "lod": ["<LOD", "<lod", "below lod", "低于检出限", "未检出(<LOD)"],
}
STATE_LABEL = {
    "true_zero": "真值0",
    "nd": "未检测(ND)",
    "lod": "低于检出限(<LOD)",
    "blank": "录入缺失(blank)",
    "sentinel": "哨兵/非法值",
    "text": "非数值文本",
}


def classify_cell(raw: str, tokens: dict | None = None, numeric_field: bool = True) -> tuple[str, Decimal | None, dict]:
    """返回 (状态, 数值, 解析信息)。状态 ∈ number/true_zero/nd/lod/blank/sentinel/text/empty。

    "empty" 只用于原本就为空且无 token 语义的列（例如文本列的空格）；数值列一律落到四态之一。
    """
    tk = DEFAULT_TOKENS if not tokens else {**DEFAULT_TOKENS, **tokens}
    s = strip_text(raw)
    if s == "":
        return "blank", None, {"flags": [], "unit": None, "decimals": None}

    low = s.casefold()
    if any(low == strip_text(t).casefold() for t in tk["sentinel"]):
        return "sentinel", None, {"flags": ["sentinel_token"], "unit": None, "decimals": None}
    if any(low == strip_text(t).casefold() for t in tk["nd"]):
        return "nd", None, {"flags": ["nd_token"], "unit": None, "decimals": None}
    if any(low == strip_text(t).casefold() for t in tk["lod"]) or s.startswith("<"):
        return "lod", None, {"flags": ["lod_token"], "unit": None, "decimals": None}
    if any(low == strip_text(t).casefold() for t in tk["blank"]):
        return "blank", None, {"flags": ["blank_token"], "unit": None, "decimals": None}

    dec, info = parse_number(s)
    if dec is None:
        return "text", None, info
    if dec in (Decimal("-999"), Decimal("-9999")) and "sentinel_token" not in info["flags"]:
        return "sentinel", None, {**info, "flags": info["flags"] + ["sentinel_numeric"]}
    if dec == 0:
        return "true_zero", dec, info
    return "number", dec, info


# ---------------------------------------------------------------- 稳健统计

def robust_stats(values: list[float]) -> dict:
    """中位数 + MAD 稳健尺度（不依赖正态假设；用于异常标记而非删除）。"""
    vals = [float(v) for v in values if v is not None]
    if len(vals) < 3:
        return {"n": len(vals), "median": None, "mad": None, "scale": None}
    med = float(median(vals))
    devs = [abs(v - med) for v in vals]
    mad = float(median(devs))
    scale = 1.4826 * mad if mad > 0 else None
    return {"n": len(vals), "median": med, "mad": mad, "scale": scale}


def robust_z(x: float, st: dict) -> float | None:
    if not st.get("scale"):
        return None
    return (float(x) - st["median"]) / st["scale"]


# ---------------------------------------------------------------- 单位换算

# 只登记"同一个量纲内、系数确定"的换算；跨量纲一律拒绝（避免静默错算）
UNIT_FACTORS = {
    # 质量浓度 → mg/L
    ("mg/L", "mg/L"): Decimal(1),
    ("µg/mL", "mg/L"): Decimal(1),      # 1 µg/mL = 1 mg/L
    ("μg/mL", "mg/L"): Decimal(1),
    ("ug/mL", "mg/L"): Decimal(1),
    ("ng/mL", "mg/L"): Decimal("0.001"),
    ("g/L", "mg/L"): Decimal(1000),
    ("kg/m3", "mg/L"): Decimal(1),      # 1 kg/m³ = 1 g/L = 1000 mg/L? 见 REFERENCE 说明
    # 质量分数
    ("%", "%"): Decimal(1),
    # 时间
    ("day", "day"): Decimal(1),
    ("d", "day"): Decimal(1),
    ("h", "day"): Decimal(1) / Decimal(24),
    ("week", "day"): Decimal(7),
    # 应力
    ("MPa", "MPa"): Decimal(1),
    ("kPa", "MPa"): Decimal("0.001"),
    ("Pa", "MPa"): Decimal("0.000001"),
}

# 上面 kg/m3→mg/L 容易误解：kg/m³ = 1000 g/m³ = 1 g/L = 1000 mg/L。
# 这里显式覆盖，避免沿用上面手写值造成 1000 倍误差（见 references/unit-conversion.md）。
UNIT_FACTORS[("kg/m3", "mg/L")] = Decimal(1000)


def unit_convert(value: Decimal, src_unit: str, dst_unit: str, decimals=None):
    """返回 (新值, 记录)。不可换算时返回 (None, {'status':'refused'})。"""
    key = (strip_text(src_unit), strip_text(dst_unit))
    if key[0] == "" or key[1] == "":
        return None, {"status": "unit_unknown", "src": key[0], "dst": key[1]}
    if key[0] == key[1]:
        return value, {"status": "same_unit", "factor": "1", "src": key[0], "dst": key[1],
                       "inverse": "1"}
    factor = UNIT_FACTORS.get(key)
    if factor is None:
        return None, {"status": "refused", "reason": "未登记换算关系（缺系数或跨量纲）",
                      "src": key[0], "dst": key[1]}
    new = value * factor
    if decimals is not None:
        new = new.quantize(Decimal(1).scaleb(-decimals))
    return new, {"status": "converted", "factor": str(factor), "src": key[0], "dst": key[1],
                 "inverse": str(Decimal(1) / factor)}
