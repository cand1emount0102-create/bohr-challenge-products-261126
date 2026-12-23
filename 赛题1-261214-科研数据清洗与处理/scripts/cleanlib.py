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
from fractions import Fraction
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


def _text_quality(text: str) -> int:
    """解码后文本的"可疑度"（越低越好）：NUL、替换符、C0/C1 控制符都会被扣分。"""
    if not text:
        return 0
    nul = text.count("\x00")
    rep = text.count("\ufffd")
    ctrl = sum(1 for ch in text if (ord(ch) < 32 and ch not in "\t\r\n")
               or 0x7F <= ord(ch) <= 0x9F)
    return nul * 4 + rep * 6 + ctrl * 2


def _decode_try(raw: bytes, enc: str):
    try:
        return raw.decode(enc), None
    except UnicodeDecodeError as e:
        return None, str(e)[:80]


def probe_encoding(path: str) -> dict:
    """逐编码试读，返回实际编码、替换字符数与解码质量（乱码不是"猜一个能读的"就完事）。

    顺序：BOM 优先（UTF-32/UTF-16/UTF-8-SIG）→ 无 BOM 的 UTF-16 启发（NUL 字节比例）→
    候选编码按解码质量（NUL/替换符/控制符）打分选最优，并列按候选顺序。
    """
    raw = open(path, "rb").read()
    tries = []
    if not raw:
        return {"encoding": "utf-8", "replacement_chars": 0, "quality": 0, "bom": False,
                "tried": tries, "decoded_chars": 0}

    bom = None
    if raw.startswith(b"\xff\xfe\x00\x00") or raw.startswith(b"\x00\x00\xfe\xff"):
        bom = "utf-32"
    elif raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
        bom = "utf-16"
    elif raw.startswith(b"\xef\xbb\xbf"):
        bom = "utf-8-sig"
    if bom:
        text, err = _decode_try(raw, bom)
        if text is not None:
            q = _text_quality(text)
            tries.append({"encoding": bom, "ok": True, "quality": q,
                          "replacement_chars": text.count("\ufffd")})
            return {"encoding": bom, "bom": True, "quality": q, "nul_bytes": raw.count(0),
                    "replacement_chars": text.count("\ufffd"), "decoded_chars": len(text),
                    "tried": tries}
        tries.append({"encoding": bom, "ok": False, "error": err})

    # 无 BOM 的 UTF-16：出现大量 NUL 字节且长度为偶数
    if len(raw) >= 8 and len(raw) % 2 == 0 and raw.count(0) / len(raw) > 0.12:
        for enc in ("utf-16-le", "utf-16-be"):
            text, err = _decode_try(raw, enc)
            if text is None:
                tries.append({"encoding": enc, "ok": False, "error": err})
                continue
            q = _text_quality(text)
            tries.append({"encoding": enc, "ok": True, "quality": q,
                          "replacement_chars": text.count("\ufffd")})
            if q <= 1:
                return {"encoding": enc, "bom": False, "quality": q, "nul_bytes": raw.count(0),
                        "replacement_chars": text.count("\ufffd"), "decoded_chars": len(text),
                        "tried": tries}

    best = None
    for enc in ENCODINGS:
        text, err = _decode_try(raw, enc)
        if text is None:
            tries.append({"encoding": enc, "ok": False, "error": err})
            continue
        q = _text_quality(text)
        rep = text.count("\ufffd")
        tries.append({"encoding": enc, "ok": True, "quality": q, "replacement_chars": rep})
        if best is None or q < best[1]:
            best = (enc, q, text, rep)
            if q == 0:
                break
    if best is not None:
        enc, q, text, rep = best
        out = {"encoding": enc, "bom": False, "quality": q, "nul_bytes": raw.count(0),
               "replacement_chars": rep, "decoded_chars": len(text), "tried": tries}
        if rep > 0:
            out["degraded"] = True
        return out
    return {"encoding": "latin-1", "replacement_chars": None, "quality": None,
            "tried": tries, "degraded": True}


def _guess_delim(sample: str, default: str = ",") -> str:
    """在若干候选行上看哪个分隔符能切出稳定的多列。

    评分维度：出现该分隔符的行数 > 列数一致度（众数出现次数）> 众数列数 > 总出现次数；
    这样标题/说明行里偶尔出现别的标点不会盖过数据行真正使用的分隔符。"""
    lines = [ln for ln in sample.splitlines() if ln.strip()][:12]
    if not lines:
        return default
    best, best_key = default, (0, 0, 0, 0)
    for d in DELIMS:
        cnts = [ln.count(d) for ln in lines]
        pos = [c for c in cnts if c > 0]
        if not pos:
            continue
        freq = {}
        for c in pos:
            freq[c] = freq.get(c, 0) + 1
        mode_cnt, mode_freq = max(freq.items(), key=lambda kv: (kv[1], kv[0]))
        key = (len(pos), mode_freq, mode_cnt, sum(pos))
        if key > best_key:
            best, best_key = d, key
    return best


def _nonempty(row) -> int:
    return sum(1 for c in row if strip_text(c) != "")


def _split_preamble(recs: list[list[str]], lines: list[int]) -> tuple[int, list[dict], int]:
    """识别表头前的标题/说明行：前面若干行只有 1 个非空单元格、后面出现多列结构。"""
    if not recs:
        return 0, [], 0
    max_cols = max(_nonempty(r) for r in recs[:10])
    h = 0
    if _nonempty(recs[0]) <= 1 and max_cols >= 2:
        for i, r in enumerate(recs[:10]):
            if _nonempty(r) >= 2:
                h = i
                break
    preamble = [{"line": lines[i], "text": " | ".join(strip_text(c) for c in recs[i] if strip_text(c))}
                for i in range(h)]
    return h, preamble, max_cols


def read_table(path: str) -> dict:
    """读 csv/tsv/xlsx/json，返回 {header, rows, meta}。rows 为原始字符串二维列表。

    额外保证：
    * `line_numbers`：每个数据行在源文件中的物理起始行号（1-based），
      用于 locator 回查；有标题说明行或空行也不会错位。
    * `meta.preamble` / `meta.blank_rows_skipped` / `meta.header_line`：说明与审计用。
    """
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
            reader = csv.reader(fh, delimiter=delim)
            recs, lines = [], []
            prev_line = 0
            for rec in reader:
                lines.append(prev_line + 1)
                prev_line = reader.line_num
                recs.append(rec)
        if not recs:
            return {"header": [], "rows": [], "meta": meta, "line_numbers": []}
        h, preamble, _ = _split_preamble(recs, lines)
        meta["header_line"] = lines[h]
        meta["preamble"] = preamble
        header = list(recs[h])
        body, body_lines, blank_lines = [], [], []
        for rec, ln in zip(recs[h + 1:], lines[h + 1:]):
            if _nonempty(rec) == 0:          # 完全空行不是数据行：记录后跳过，不进入行数守恒
                blank_lines.append(ln)
                continue
            body.append(rec)
            body_lines.append(ln)
        meta["blank_rows_skipped"] = blank_lines
        return {"header": header, "rows": body, "meta": meta, "line_numbers": body_lines}

    if ext in (".xlsx", ".xls", ".xlsm"):
        try:
            import pandas as pd
        except ImportError:
            meta["tool_missing"] = "pandas(openpyxl)"
            raise RuntimeError("需要 pandas/openpyxl 才能读 xlsx；请降级为 csv 或安装依赖")
        try:
            sheets = pd.read_excel(path, dtype=object, header=None, sheet_name=None)
        except Exception as e:  # 损坏文件要报出来，不要静默
            raise RuntimeError(f"xlsx 读取失败（可能损坏或加密）: {e}")
        info = []
        best_name, best_score = None, -1
        for name, df in sheets.items():
            n_rows, n_cols = int(df.shape[0]), int(df.shape[1])
            nonempty = int(df.notna().sum().sum()) if n_rows and n_cols else 0
            info.append({"sheet": str(name), "rows": n_rows, "cols": n_cols,
                         "nonempty_cells": nonempty})
            score = nonempty + (n_rows * n_cols) * 0.01
            if score > best_score:
                best_name, best_score = name, score
        meta["sheets"] = info
        meta["sheet_chosen"] = str(best_name) if best_name is not None else None
        df = sheets[best_name]
        recs = [[("" if (v is None or (isinstance(v, float) and v != v)) else str(v)) for v in rec]
                for rec in df.itertuples(index=False, name=None)]
        if not recs:
            return {"header": [], "rows": [], "meta": meta, "line_numbers": []}
        h, preamble, _ = _split_preamble(recs, list(range(1, len(recs) + 1)))
        meta["header_line"] = 1 + h
        meta["preamble"] = preamble
        header = recs[h]
        body, body_lines, blank_lines = [], [], []
        for k, rec in enumerate(recs[h + 1:], start=h + 2):
            if _nonempty(rec) == 0:
                blank_lines.append(k)
                continue
            body.append(rec)
            body_lines.append(k)
        meta["blank_rows_skipped"] = blank_lines
        meta["engine"] = "pandas.read_excel"
        return {"header": header, "rows": body, "meta": meta, "line_numbers": body_lines}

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
            meta["header_line"] = 1
            meta["preamble"] = []
            meta["blank_rows_skipped"] = []
            return {"header": header, "rows": rows, "meta": meta,
                    "line_numbers": list(range(2, len(rows) + 2))}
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
NUM_UNIT = re.compile(
    r"^(?P<num>[-+]?(?:\d{1,3}(?:[,，\u00a0 ]\d{3})+(?:[.,]\d+)?|"
    r"\d+(?:[.,]\d*)?|[.,]\d+)(?:[eE][-+]?\d+)?)\s*"
    r"(?P<unit>[A-Za-zµμ°%‰][\w/·\-\^³²⁰¹⁻⁺. ]{0,20})$")


_SUP_MAP = {"\u2070": "0", "\u00b9": "1", "\u00b2": "2", "\u00b3": "3", "\u2074": "4",
            "\u2075": "5", "\u2076": "6", "\u2077": "7", "\u2078": "8", "\u2079": "9",
            "\u207b": "-", "\u207a": "+"}


def _sup_to_ascii(t: str) -> str:
    return "".join(_SUP_MAP.get(ch, ch) for ch in t)


# 1.2×10⁻³ / 1.2 x 10^-3 / 1.2·10^3 (+ 可选单位后缀)
SCI_TIMES_RE = re.compile(
    r"^\s*(?P<mant>[-+\u2212]?(?:\d+(?:[.,]\d*)?|[.,]\d+))\s*"
    r"(?:×|x|X|\*|·|\u22c5)\s*10\s*(?:\^\s*)?"
    r"(?P<sign>[-+\u2212\u207b\u207a]?)\s*(?P<dig>[0-9\u2070\u00b9\u00b2\u00b3\u2074-\u2079]+)\s*"
    r"(?P<unit>[A-Za-zµμ°%‰][\w/·\-\^³²⁰¹⁻⁺. ]{0,20})?\s*$")
# 12.5 (mg/L) / 12.5 [mg/L]
BRACKET_UNIT_RE = re.compile(
    r"^\s*(?P<num>[-+\u2212]?(?:\d{1,3}(?:[,\s\u00a0]\d{3})+(?:[.,]\d+)?|"
    r"\d+(?:[.,]\d*)?|[.,]\d+)(?:[eE][-+]?\d+)?)\s*"
    r"[\(\[]\s*(?P<unit>[^\)\]]{1,24})\s*[\)\]]\s*$")


def parse_number(raw: str):
    """把单元格解析成 (Decimal|None, info)。info 记录单位后缀、千分位、科学计数、小数位。

    支持：纯数字、千分位（逗号/空格/不换行空格）、小数逗号、e 科学计数、
    Unicode 科学计数（1.2×10⁻³ / 1.2 x 10^-3）、带单位后缀（12.5 mg/L / 12.5 (mg/L)）。
    """
    info = {"flags": [], "unit": None, "decimals": None}
    if raw is None:
        return None, info
    rs = str(raw)
    if rs.strip() == "":
        return None, info

    m_pow = re.match(r"^\s*10\s*\^?\s*([\u207b\u207a]?[\u2070\u00b9\u00b2\u00b3\u2074-\u2079]+)\s*$", rs)
    if m_pow:
        exp_txt = _sup_to_ascii(m_pow.group(1))
        try:
            dec = Decimal(10) ** int(exp_txt)
        except (InvalidOperation, ValueError):
            dec = None
        if dec is not None:
            info["flags"].append("scientific")
            return dec, info

    m = SCI_TIMES_RE.match(rs)
    if m:
        mant = m.group("mant").replace("\u2212", "-").replace("\u2013", "-").replace(",", ".")
        if mant.startswith("."):
            mant = "0" + mant
        elif mant.startswith("-."):
            mant = "-0" + mant[1:]
        elif mant.startswith("+."):
            mant = "+0" + mant[1:]
        sign = _sup_to_ascii(m.group("sign") or "").replace("+", "") or "+"
        digs = _sup_to_ascii(m.group("dig"))
        unit = (m.group("unit") or "").strip() or None
        info["flags"].extend(["scientific", "unicode_scientific"])
        if unit:
            info["unit"] = unit
            info["flags"].append("unit_suffix")
        try:
            dec = Decimal(f"{mant}e{sign}{digs}")
        except InvalidOperation:
            return None, info
        return dec, info

    s = unicodedata.normalize("NFKC", rs).replace("\u2212", "-").replace("\u2013", "-").strip()
    if s == "":
        return None, info

    body, unit = s, None
    mbr = BRACKET_UNIT_RE.match(s)
    if mbr:
        body, unit = mbr.group("num").strip(), mbr.group("unit").strip()
        info["flags"].append("bracket_unit")
    elif not (PLAIN_NUM.match(s) or SCI_NUM.match(s) or THOUSANDS.match(s) or DEC_COMMA.match(s)):
        m = NUM_UNIT.match(s)
        if not m:
            return None, info
        body, unit = m.group("num"), m.group("unit")
    if unit:
        info["unit"] = unit
        info["flags"].append("unit_suffix")

    if re.match(r"^[-+]?\d{1,3}(?:[ \u00a0]\d{3})+(?:,\d+)?$", body):
        bn = body.replace(" ", "").replace("\u00a0", "")
        info["flags"].append("thousands_sep")
        if "," in bn:
            info["decimals"] = len(bn.rsplit(",", 1)[1])
            info["flags"].append("decimal_comma")
            bn = bn.replace(",", ".")
        body = bn
    elif THOUSANDS.match(body):
        body = re.sub(r"[,，\s\u00a0]", "", body)
        info["flags"].append("thousands_sep")
    elif DEC_COMMA.match(body):
        info["decimals"] = len(body.split(",", 1)[1])
        body = body.replace(",", ".")
        info["flags"].append("decimal_comma")
    if SCI_NUM.match(body):
        info["flags"].append("scientific")

    try:
        dec = Decimal(body)
    except InvalidOperation:
        return None, info
    if "." in body and not SCI_NUM.match(body) and not DEC_COMMA.match(body):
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

    dec, info = parse_number(raw)   # 传原串：Unicode 科学计数的上标不能被 NFKC 提前压平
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

# 同量纲内、系数确定的换算；跨量纲或未登记的单位一律拒绝（不静默错算）。
# 每个单位登记 (量纲, 到该量纲基准单位的系数)；同量纲任意两单位可双向换算：
#     value_dst = value_src * factor(src) / factor(dst)
# 这样 mg/L <-> ug/mL、ug/L <-> mg/L、mg/m3 <-> ug/m3 等方向都覆盖，不再单向登记。
_UNIT_SPECS = [
    # (量纲, 到基准的系数, [单位写法...])
    # 质量浓度：基准 mg/L
    ("mass_conc", "1000", ["g/L"]),
    ("mass_conc", "1", ["mg/L", "mg/dm3"]),
    ("mass_conc", "0.001", ["ug/L", "mg/m3"]),
    ("mass_conc", "0.000001", ["ng/L", "ug/m3"]),
    ("mass_conc", "0.000000001", ["pg/L", "ng/m3"]),
    ("mass_conc", "1000", ["mg/mL"]),
    ("mass_conc", "1000000", ["g/mL"]),
    ("mass_conc", "1", ["ug/mL"]),            # 1 ug/mL = 1 mg/L
    ("mass_conc", "0.001", ["ng/mL"]),
    ("mass_conc", "0.000001", ["pg/mL"]),
    ("mass_conc", "10", ["mg/dL"]),            # 1 mg/dL = 10 mg/L
    ("mass_conc", "0.01", ["ug/dL"]),
    ("mass_conc", "1", ["g/m3"]),              # 1 g/m3 = 1 mg/L
    ("mass_conc", "1000", ["kg/m3"]),          # 1 kg/m3 = 1000 mg/L
    # 质量分数：基准 mg/kg
    ("mass_frac", "1000000", ["kg/kg"]),
    ("mass_frac", "1000", ["g/kg"]),
    ("mass_frac", "1", ["mg/kg", "ug/g"]),
    ("mass_frac", "0.001", ["ug/kg", "ng/g"]),
    ("mass_frac", "0.000001", ["ng/kg"]),
    ("mass_frac", "1000", ["mg/g"]),
    # 无量纲比例：基准 1
    ("fraction", "0.01", ["%"]),
    ("fraction", "0.001", ["‰"]),
    # 时间：基准 day
    ("time", "1", ["day", "days", "d"]),
    ("time", "1/24", ["h", "hr", "hour", "hours"]),
    ("time", "1/1440", ["min", "mins", "minute", "minutes"]),
    ("time", "1/86400", ["s", "sec", "secs", "second", "seconds"]),
    ("time", "7", ["week", "weeks", "wk", "wks"]),
    # 压力/应力：基准 Pa
    ("pressure", "1", ["Pa", "N/m2"]),
    ("pressure", "1000", ["kPa"]),
    ("pressure", "1000000", ["MPa", "N/mm2"]),
    ("pressure", "1000000000", ["GPa"]),
    ("pressure", "100000", ["bar"]),
    ("pressure", "100", ["mbar"]),
    ("pressure", "101325", ["atm"]),
    ("pressure", "133.322387415", ["mmHg", "torr"]),
    # 长度：基准 m
    ("length", "0.000000001", ["nm"]),
    ("length", "0.000001", ["um"]),
    ("length", "0.001", ["mm"]),
    ("length", "0.01", ["cm"]),
    ("length", "1", ["m"]),
    ("length", "1000", ["km"]),
    # 体积：基准 L
    ("volume", "0.000001", ["uL"]),
    ("volume", "0.001", ["mL", "cm3"]),
    ("volume", "0.01", ["dL"]),
    ("volume", "1", ["L", "dm3"]),
    ("volume", "1000", ["m3"]),
    # 质量：基准 g
    ("mass", "0.000001", ["ug"]),
    ("mass", "0.001", ["mg"]),
    ("mass", "1", ["g"]),
    ("mass", "1000", ["kg"]),
    ("mass", "1000000", ["t", "tonne"]),
    # 能量：基准 J
    ("energy", "1", ["J"]),
    ("energy", "1000", ["kJ"]),
    ("energy", "1000000", ["MJ"]),
    ("energy", "4.184", ["cal"]),
    ("energy", "4184", ["kcal"]),
    ("energy", "3600", ["Wh"]),
    ("energy", "3600000", ["kWh"]),
    # 面积：基准 m2
    ("area", "0.000001", ["mm2"]),
    ("area", "0.0001", ["cm2"]),
    ("area", "1", ["m2"]),
    ("area", "10000", ["ha"]),
    ("area", "1000000", ["km2"]),
]

# 水质/土壤文献里常用的约定等价值（同一数值在不同量纲写法下引用）：
# 稀水溶液 1 ppm ~= 1 mg/L、1 ppb ~= 1 ug/L；固体 1 ppm = 1 mg/kg、1 ppb = 1 ug/kg。
# 仅在源/目标恰为这些约定单位时按对应量纲匹配；跨量纲换算仍需显式登记。
_CONVENTION_ALIASES = {
    "ppm": [("mass_conc", "1"), ("mass_frac", "1")],
    "ppb": [("mass_conc", "0.001"), ("mass_frac", "0.001")],
}


def unit_key(u: str) -> str:
    """单位比较键：统一微符号（mu/micro->u）、上标/负指数、中点、大小写与空格。

    例：`ug/mL`、`µg/mL`、`ug mL-1` 都归一到 `ug/ml` 或 `ugml-1`；
    `kg/m3` 保持 `kg/m3`。只用于查找已登记系数，不改变输出里展示的原始单位写法。
    """
    t = unicodedata.normalize("NFKC", strip_text(u))
    t = t.replace("\u03bc", "u").replace("\u00b5", "u")
    t = t.replace("\u207b\u00b9", "-1").replace("\u207b\u00b2", "-2").replace("\u207b\u00b3", "-3")
    t = t.replace("\u00b3", "3").replace("\u00b2", "2").replace("\u00b9", "1")
    t = t.replace("\u00b7", " ").replace("\u2022", " ").replace("\u22c5", " ").replace("*", "")
    t = t.replace("\u2212", "-").replace("\u2013", "-").replace("\u2014", "-")
    t = t.casefold()
    t = re.sub(r"\s+", "", t)
    return t


def _unit_variants(alias: str) -> set:
    """把一个单位写法展开成常见等价写法（含 L-1 / m-3 这种指数写法）。"""
    k = unit_key(alias)
    out = {k}
    if "/" in k:
        a, b = k.split("/", 1)
        out.add(a + b + "-1")
        out.add(a + b + "^-1")
        m = re.match(r"^(.*?)(\d)$", b)
        if m:
            out.add(a + m.group(1) + "-" + m.group(2))
            out.add(a + m.group(1) + "^-" + m.group(2))
    return out


_UNIT_REG = {}
for _dim, _fac, _aliases in _UNIT_SPECS:
    for _al in _aliases:
        for _v in _unit_variants(_al):
            _UNIT_REG.setdefault(_v, []).append((_dim, Fraction(_fac)))
for _al, _entries in _CONVENTION_ALIASES.items():
    for _dim, _fac in _entries:
        _UNIT_REG.setdefault(unit_key(_al), []).append((_dim, Fraction(_fac)))


def _unit_candidates(u: str) -> list:
    k = unit_key(u)
    if not k:
        return []
    cands = _UNIT_REG.get(k)
    if cands:
        return cands
    if k.endswith("s") and len(k) > 2 and k[:-1] in _UNIT_REG:
        return _UNIT_REG[k[:-1]]
    return []


def unit_known(u: str) -> bool:
    """该单位写法是否在可换算清单里（用于从表头括号里兜底提取目标单位）。"""
    return bool(_unit_candidates(u))


def unit_convert(value: Decimal, src_unit: str, dst_unit: str, decimals=None):
    """同量纲双向换算。返回 (新值, 记录)；不可换算时返回 (None, 拒绝记录)。

    记录里保留 factor / inverse，换算可逆、可回滚核对；拒绝时给出原因
    （未登记单位、跨量纲、缺换算依据），由上层登记到 unit_mapping.json。
    """
    key = (strip_text(src_unit), strip_text(dst_unit))
    if key[0] == "" or key[1] == "":
        return None, {"status": "unit_unknown", "src": key[0], "dst": key[1],
                      "reason": "源单位或目标单位为空"}
    if key[0] == key[1] or unit_key(key[0]) == unit_key(key[1]):
        return value, {"status": "same_unit", "factor": "1", "src": key[0], "dst": key[1],
                       "inverse": "1"}
    cs, cd = _unit_candidates(key[0]), _unit_candidates(key[1])
    if not cs or not cd:
        return None, {"status": "refused", "reason": "未登记单位（缺系数或不在可换算清单内）",
                      "src": key[0], "dst": key[1]}
    for d_src, f_src in cs:
        for d_dst, f_dst in cd:
            if d_src == d_dst:
                factor = f_src / f_dst
                new = value * Decimal(factor.numerator) / Decimal(factor.denominator)
                if decimals is not None:
                    new = new.quantize(Decimal(1).scaleb(-decimals))
                fac_d = Decimal(factor.numerator) / Decimal(factor.denominator)
                inv_d = Decimal(factor.denominator) / Decimal(factor.numerator)
                return new, {"status": "converted", "dimension": d_src,
                             "factor": str(fac_d), "src": key[0], "dst": key[1],
                             "inverse": str(inv_d)}
    return None, {"status": "refused",
                  "reason": "跨量纲（缺密度/摩尔质量等换算依据，不做假设）",
                  "src": key[0], "dst": key[1]}


# ---------------------------------------------------------------- 日期/时间格式

DATE_RE = re.compile(
    r"^(?P<y>\d{4})[-/.](?P<m>\d{1,2})[-/.](?P<d>\d{1,2})"
    r"(?:[ T](?P<H>\d{1,2}):(?P<M>\d{2})(?::(?P<S>\d{2})(?:\.(?P<f>\d+))?)?)?"
    r"\s*(?P<tz>[Zz]|[+-]\d{2}:?\d{2})?$")
CN_DATE_RE = re.compile(
    r"^(?P<y>\d{4})\s*年\s*(?P<m>\d{1,2})\s*月\s*(?P<d>\d{1,2})\s*日"
    r"(?:\s*(?P<H>\d{1,2}):(?P<M>\d{2})(?::(?P<S>\d{2}))?)?$")
AMBIG_DATE_RE = re.compile(r"^\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}(?:[ T].*)?$")


def normalize_datetime(raw: str):
    """把**无歧义**的日期/时间归一成 ISO 8601；有歧义或非法返回 (None, reason)。

    策略：
    * 只接受年在前（YYYY-MM-DD / YYYY/MM/DD / YYYY.MM.DD / 中文年月日）或 ISO 时间；
    * 不猜 DD/MM/YYYY 与 MM/DD/YYYY 谁在前 → 返回 ambiguous，保留原文；
    * 无时区就保持无时区（naive），**不假设时区**；带 Z / ±HH:MM 则保留并统一为 ±HH:MM。
    """
    s = strip_text(raw)
    if not s:
        return None, "empty"
    m = DATE_RE.match(s) or CN_DATE_RE.match(s)
    if not m:
        if AMBIG_DATE_RE.match(s):
            return None, "ambiguous_day_month_order"
        return None, "not_datetime"
    try:
        y, mo, d = int(m.group("y")), int(m.group("m")), int(m.group("d"))
        # 用标准库校验合法性（含闰年）
        import datetime as _dt
        _dt.date(y, mo, d)
        has_time = m.group("H") is not None
        out = f"{y:04d}-{mo:02d}-{d:02d}"
        if has_time:
            H, Mi = int(m.group("H")), int(m.group("M"))
            S = int(m.group("S")) if m.group("S") is not None else 0
            _dt.time(H, Mi, S)
            out += f"T{H:02d}:{Mi:02d}:{S:02d}"
            frac = m.groupdict().get("f")
            if frac:
                out += "." + frac
            tz = m.groupdict().get("tz")
            if tz:
                tz = tz.upper()
                if tz == "Z":
                    out += "+00:00"
                elif ":" not in tz:
                    out += tz[:3] + ":" + tz[3:]
                else:
                    out += tz
        return out, "ok"
    except (ValueError, OverflowError):
        return None, "invalid_calendar_date"


def looks_like_datetime(raw: str) -> bool:
    s = strip_text(raw)
    if not s:
        return False
    if DATE_RE.match(s) or CN_DATE_RE.match(s):
        return True
    return bool(AMBIG_DATE_RE.match(s))
