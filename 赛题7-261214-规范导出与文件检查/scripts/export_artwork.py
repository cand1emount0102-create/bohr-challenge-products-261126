#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""S06 规范导出与文件检查：按技术要求导出科研图稿，并对落盘文件逐项实测。

标准调用（题面约定）:
    python export_artwork.py <要求.json> <作图脚本.py> <输出目录>

自动模式（找不到输入路径/弱模型兜底，一条命令完成）:
    python export_artwork.py --auto
    python export_artwork.py --auto --output /app/output

设计原则:
  1. 不信扩展名：导出后重新打开真实文件，用 magic bytes / PIL / 原始字节解析。
  2. 不写死指标名与字段名：requirements 与 output_contract 都运行时读取、动态对齐。
  3. 不谎称外部软件验证；不靠改 dpi 标签 / 插值放大伪造分辨率。
  4. 所有输出自包含，仅依赖 matplotlib + Pillow。
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import sys
import traceback
import zlib
from io import BytesIO
from pathlib import Path

# 让矢量导出的 CreationDate 固定，便于复跑比对哈希（不影响内容）
os.environ.setdefault("SOURCE_DATE_EPOCH", "1704067200")

import matplotlib  # noqa: E402

matplotlib.use("Agg", force=True)
from matplotlib import font_manager, rcParams  # noqa: E402

try:
    from PIL import Image
    import PIL as _PIL
    PIL_VERSION = getattr(_PIL, "__version__", "?")
except ImportError as exc:  # pragma: no cover
    raise SystemExit("缺少 Pillow，无法实测 TIFF 属性；请先 pip install pillow") from exc

SCRIPT_PATH = Path(__file__).resolve()
SKILL_ROOT = SCRIPT_PATH.parent.parent  # <skill>/scripts/export_artwork.py -> <skill>

CJK_CANDIDATES = (
    "Microsoft YaHei", "SimHei", "Noto Sans CJK SC", "Noto Sans SC",
    "Source Han Sans SC", "PingFang SC", "WenQuanYi Zen Hei", "STXihei",
    "Songti SC", "Arial Unicode MS",
)
CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")

GENERIC_FAMILIES = {"sans-serif", "serif", "monospace", "cursive", "fantasy"}


def log(msg: str) -> None:
    print(f"[export_artwork] {msg}", flush=True)


# =====================================================================
# 配置读取：别名 + 嵌套 + 单位归一
# =====================================================================

ALIASES = {
    "file_name": ("file_name", "filename", "output_file", "output_name", "target_file",
                  "target_name", "figure_file", "export_name", "output_filename", "文件名", "输出文件"),
    "format": ("format", "file_format", "export_format", "target_format", "figure_format",
               "fmt", "file_type", "格式", "导出格式"),
    "size": ("physical_size_inch", "physical_size", "size_inch", "size_inches",
             "physical_size_inches", "figure_size_inch", "figsize_inch", "figure_size",
             "figsize", "dimensions_inch", "dimensions", "page_size_inch",
             "canvas_size_inch", "canvas_size", "page_size", "output_size",
             "physical_dimensions", "尺寸", "物理尺寸", "图幅"),
    "dpi": ("dpi", "resolution_dpi", "pixels_per_inch", "ppi", "output_dpi", "resolution",
            "dpi_x", "分辨率"),
    "color_mode": ("color_mode", "colour_mode", "color_space", "colour_space", "colorspace",
                   "image_mode", "色彩模式", "颜色模式", "色彩空间"),
    "compression": ("compression", "compression_type", "tiff_compression", "image_compression",
                    "compress", "压缩", "压缩方式"),
    "font_family": ("font_family", "font_name", "font_families", "fonts", "typeface",
                    "font", "字体"),
    "font_embed": ("font_embed", "embed_font", "embed_fonts", "font_embedding",
                   "embed_font_files", "fonts_embedded", "embed", "嵌入字体", "字体嵌入"),
    "line_width_min_pt": ("line_width_min_pt", "min_line_width_pt", "minimum_line_width_pt",
                          "min_linewidth_pt", "min_linewidth", "line_width_min",
                          "minimum_line_width", "min_line_width", "min_stroke_pt",
                          "stroke_width_min_pt", "min_stroke_width", "最小线宽", "线宽下限"),
    "max_file_size_mb": ("max_file_size_mb", "max_size_mb", "file_size_limit_mb",
                         "size_limit_mb", "max_filesize_mb", "file_size_max_mb",
                         "maximum_file_size_mb", "filesize_limit_mb", "max_file_size",
                         "max_size", "max_mb", "max_filesize", "max_file_size_kb",
                         "max_size_kb", "max_file_size_bytes", "文件大小上限", "体积上限"),
    "transparent": ("transparent", "transparency", "transparent_background", "alpha",
                    "background_transparent", "background_mode", "background", "透明", "透明背景"),
}

# 这些键出现在候选 JSON 里说明它是"要求文件"
REQ_HINT_KEYS = {
    "file_name", "filename", "output_file", "format", "file_format", "export_format",
    "dpi", "resolution_dpi", "physical_size_inch", "physical_size", "size_inch",
    "figure_size", "figure_size_inch", "color_mode", "color_space", "compression",
    "font_family", "font_embed", "line_width_min_pt", "max_file_size_mb", "transparent",
}
# 这些键说明它是 case/契约文件而不是要求文件本身
CONTRACT_KEYS = (
    "output_contract", "outputContract", "output-contract",
    "required_outputs", "requiredOutputs", "result_contract", "resultContract",
)


def _nk(key) -> str:
    s = str(key).strip()
    # camelCase -> snake_case（fileName / colorMode / lineWidthMinPt）
    s = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", s)
    s = s.lower()
    s = re.sub(r"[\s\-]+", "_", s)
    s = re.sub(r"_+", "_", s)
    return s


def _lookup(obj, keys, depth=0, path=""):
    """按别名优先级在嵌套 dict 中查找；返回 (value, matched_key, matched_path)。"""
    if depth > 5 or not isinstance(obj, dict):
        return None, None, None
    norm_map = {}
    for k, v in obj.items():
        norm_map.setdefault(_nk(k), (k, v))
    for wanted in keys:
        w = _nk(wanted)
        if w in norm_map and norm_map[w][1] not in (None, ""):
            k, v = norm_map[w]
            return v, w, f"{path}.{w}" if path else w
    # 递归下钻
    for k, v in obj.items():
        if isinstance(v, dict) and _nk(k) not in ("output_contract", "properties", "schema"):
            val, mk, mp = _lookup(v, keys, depth + 1, f"{path}.{_nk(k)}" if path else _nk(k))
            if val is not None:
                return val, mk, mp
    return None, None, None


def _as_number(value):
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (list, tuple)):
        if not value:
            return None
        if len(value) >= 2 and all(isinstance(x, (int, float, str)) for x in value[:2]) \
                and all(_is_numberlike(x) for x in value[:2]):
            # 常见于 dpi=[300, 300]
            value = value[0]
        else:
            value = value[0]
    if isinstance(value, dict):
        for k in ("value", "x", "dpi", "horizontal", "width", "amount"):
            if k in value:
                return _as_number(value[k])
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        m = re.search(r"[-+]?\d+(?:\.\d+)?", str(value))
        return float(m.group()) if m else None


def _is_numberlike(v):
    try:
        float(v)
        return True
    except (TypeError, ValueError):
        return False


def _as_bool(value, default=None):
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    s = str(value).strip().lower()
    if s in ("1", "true", "yes", "y", "on", "是", "保留", "嵌入", "需要", "required", "embed", "embedded"):
        return True
    if s in ("0", "false", "no", "n", "off", "否", "不嵌入", "不需要", "none", "opaque", "white"):
        return False
    if s in ("transparent", "透明", "alpha", "none", "rgba"):
        return True
    return default


def _unit_factor(key_path: str, value) -> float:
    """尺寸单位 → 英寸 的换算系数。"""
    text = f"{key_path or ''} {value if isinstance(value, str) else ''}".lower()
    if re.search(r"(^|[_\s.])(cm|厘米)(?![a-z])", text):
        return 1.0 / 2.54
    if re.search(r"(^|[_\s.])(mm|毫米)(?![a-z])", text):
        return 1.0 / 25.4
    if re.search(r"(^|[_\s.])(pt|points?)(?![a-z])", text):
        return 1.0 / 72.0
    return 1.0


def _as_size(raw, key_path=""):
    """解析物理尺寸为 [宽inch, 高inch]；支持 list / dict / 字符串 / 分离宽高键。"""
    if raw is None:
        return None
    if isinstance(raw, (list, tuple)) and len(raw) >= 2:
        w, h = _as_number(raw[0]), _as_number(raw[1])
        if w and h:
            f = _unit_factor(key_path, raw)
            return [round(w * f, 4), round(h * f, 4)]
    if isinstance(raw, dict):
        nmap = {_nk(k): v for k, v in raw.items()}
        w = nmap.get("width") or nmap.get("w") or nmap.get("width_inch") or nmap.get("inch_width") \
            or nmap.get("width_in") or nmap.get("x")
        h = nmap.get("height") or nmap.get("h") or nmap.get("height_inch") or nmap.get("inch_height") \
            or nmap.get("height_in") or nmap.get("y")
        unit = nmap.get("unit") or nmap.get("units") or ""
        f = _unit_factor(key_path, str(unit))
        if w is not None and h is not None:
            w, h = _as_number(w), _as_number(h)
            if w and h:
                return [round(w * f, 4), round(h * f, 4)]
        return None
    if isinstance(raw, (str, int, float)):
        s = str(raw)
        m = re.search(r"([0-9.]+)\s*(?:x|×|\*|,|，|by)\s*([0-9.]+)", s, re.I)
        if m:
            w, h = float(m.group(1)), float(m.group(2))
            f = _unit_factor(key_path, s)
            return [round(w * f, 4), round(h * f, 4)]
    return None


def _split_wh_keys(raw: dict):
    """退化：分别给 width/height 键（含 _inch/_cm/_mm 后缀）。"""
    norm = {_nk(k): v for k, v in raw.items()}
    for wk, hk, unit in (("width_inch", "height_inch", 1.0), ("width_in", "height_in", 1.0),
                         ("width_cm", "height_cm", 1 / 2.54), ("width_mm", "height_mm", 1 / 25.4),
                         ("width", "height", None)):
        if wk in norm and hk in norm:
            w, h = _as_number(norm[wk]), _as_number(norm[hk])
            if w and h:
                if unit is None:
                    unit = _unit_factor("", str(norm[wk]) + " " + str(norm[hk]))
                return [round(w * unit, 4), round(h * unit, 4)]
    return None


def norm_format(value, file_name=""):
    s = str(value or "").strip().lower().lstrip(".")
    if not s and file_name:
        s = Path(file_name).suffix.lower().lstrip(".")
    if s in ("tif", "tiff", "tagged image file format"):
        return "TIFF"
    if s in ("pdf", "portable document format"):
        return "PDF"
    if s in ("eps", "epsf", "ps", "postscript"):
        return "EPS"
    return s.upper() or "UNKNOWN"


def norm_mode(value):
    if value is None:
        return None
    if isinstance(value, dict):
        value = value.get("mode") or value.get("name") or value.get("type") or ""
    s = re.sub(r"[\s_\-]+", "", str(value)).upper()
    grays = ("GRAY", "GREY", "GRAYSCALE", "GREYSCALE", "L", "LA", "8BITGRAYSCALE",
             "GRAYSCALE8", "SINGLECHANNEL", "灰度", "灰度图")
    if s in grays:
        return "L"
    if s in ("RGB", "RGBA", "CMYK", "P", "1", "BINARY", "BITMAP", "RGB8", "RGB24"):
        if s in ("RGB8", "RGB24"):
            return "RGB"
        if s in ("BINARY", "BITMAP"):
            return "1"
        return s
    if "CMYK" in s:
        return "CMYK"
    if "RGBA" in s or "ALPHA" in s:
        return "RGBA"
    if "GRAY" in s or "GREY" in s or "灰度" in s:
        return "L"
    if "RGB" in s:
        return "RGB"
    return s or None


COMPRESSION_MAP = {
    "lzw": "tiff_lzw", "tifflzw": "tiff_lzw", "lzwlossless": "tiff_lzw",
    "zip": "tiff_adobe_deflate", "deflate": "tiff_adobe_deflate",
    "adobedeflate": "tiff_adobe_deflate", "tiffadobedeflate": "tiff_adobe_deflate",
    "zlib": "tiff_adobe_deflate", "flate": "tiff_adobe_deflate",
    "tiffdeflate": "tiff_deflate", "tiffdeflate2": "tiff_adobe_deflate",
    "packbits": "packbits", "rle": "packbits", "runlengthencoding": "packbits",
    "none": "raw", "raw": "raw", "uncompressed": "raw", "no": "raw", "nocompression": "raw",
    "无": "raw", "不压缩": "raw",
}
COMPRESSION_ALIASES = {
    "tiff_lzw": {"lzw", "tifflzw"},
    "tiff_adobe_deflate": {"zip", "deflate", "adobedeflate", "zlib", "flate",
                           "tiffadobedeflate", "deflate", "zipdeflate"},
    "tiff_deflate": {"deflate", "zip", "tiffdeflate"},
    "packbits": {"packbits", "rle"},
    "raw": {"none", "raw", "uncompressed", "nocompression"},
}


def norm_compression(value):
    if value is None:
        return None
    s = re.sub(r"[\s_\-]+", "", str(value).lower())
    if s in COMPRESSION_MAP:
        return COMPRESSION_MAP[s]
    for k, v in COMPRESSION_MAP.items():
        if k and k in s:
            return v
    return None


def compression_compatible(required_raw: str, measured: str) -> bool:
    """语义别名判定：要求 ZIP 实测 tiff_adobe_deflate 视为通过。"""
    if not required_raw or not measured:
        return False
    req = re.sub(r"[\s_\-]+", "", str(required_raw).lower())
    got = str(measured).strip().lower()
    got_norm = norm_compression(got) or got
    got_key = re.sub(r"[\s_\-]+", "", got)
    if req == got_key or req == got_norm:
        return True
    if req in got or got_key in req:
        return True
    req_pil = norm_compression(required_raw)
    aliases = COMPRESSION_ALIASES.get(req_pil, set())
    if req in aliases and got_norm == req_pil:
        return True
    if got_norm and req_pil and got_norm == req_pil:
        return True
    return False


def normalize_requirements(raw: dict) -> dict:
    """把任意写法的技术要求 JSON 归一成内部结构；原始 dict 保留在 raw 中。"""
    if not isinstance(raw, dict):
        raise ValueError("requirements 必须是 JSON 对象")
    # 有些案例把要求包在单个子对象里：{"requirements": {...}}
    for wrapper in ("requirements", "export_requirements", "artwork_requirements", "spec", "config"):
        if isinstance(raw.get(wrapper), dict) and any(_nk(k) in REQ_HINT_KEYS for k in raw[wrapper]):
            raw = raw[wrapper]
            break

    file_name_val, _, _ = _lookup(raw, ALIASES["file_name"])
    file_name = str(file_name_val or "").strip()
    fmt_val, _, _ = _lookup(raw, ALIASES["format"])
    fmt = norm_format(fmt_val, file_name)

    size_val, _, size_key = _lookup(raw, ALIASES["size"])
    size = _as_size(size_val, size_key or "")
    if not size:
        size = _split_wh_keys(raw)
    if not size:
        # 分别写宽高 + unit
        wv, _, wk = _lookup(raw, ("width_inch", "width_cm", "width_mm", "width_in", "width"))
        hv, _, hk = _lookup(raw, ("height_inch", "height_cm", "height_mm", "height_in", "height"))
        if wv is not None and hv is not None:
            w, h = _as_number(wv), _as_number(hv)
            if w and h:
                size = [round(w * _unit_factor(wk or "", wv), 4),
                        round(h * _unit_factor(hk or "", hv), 4)]

    dpi_val, _, _ = _lookup(raw, ALIASES["dpi"])
    dpi = _as_number(dpi_val)

    mode_val, _, _ = _lookup(raw, ALIASES["color_mode"])
    mode = norm_mode(mode_val) if mode_val is not None else None
    mode_label = "" if mode_val is None else (mode_val.get("name") if isinstance(mode_val, dict) else str(mode_val))

    comp_val, _, _ = _lookup(raw, ALIASES["compression"])
    comp_raw = None if comp_val in (None, "") else str(comp_val)

    font_val, _, _ = _lookup(raw, ALIASES["font_family"])
    font_family = None
    if isinstance(font_val, list):
        font_family = str(font_val[0]) if font_val else None
    elif isinstance(font_val, dict):
        for k in ("family", "name", "font_family", "sans_serif", "sans-serif", "primary"):
            if font_val.get(k):
                v = font_val[k]
                font_family = str(v[0] if isinstance(v, list) else v)
                break
    elif font_val is not None:
        font_family = str(font_val)

    embed_val, _, _ = _lookup(raw, ALIASES["font_embed"])
    font_embed = _as_bool(embed_val)

    lw_val, lw_key, lw_path = _lookup(raw, ALIASES["line_width_min_pt"])
    min_stroke = _as_number(lw_val)
    if min_stroke is not None and lw_path and "mm" in lw_path:
        min_stroke = round(min_stroke * 72.0 / 25.4, 4)

    max_val, max_key, max_path = _lookup(raw, ALIASES["max_file_size_mb"])
    max_mb = _as_number(max_val)
    if max_mb is not None:
        if (max_path and "kb" in max_path) or (max_key and "kb" in max_key):
            max_mb = max_mb / 1024.0
        elif (max_path and "byte" in max_path) or (max_key and "byte" in max_key):
            max_mb = max_mb / 1024.0 / 1024.0
        elif (max_path and "gb" in max_path) or (max_key and "gb" in max_key):
            max_mb = max_mb * 1024.0

    tr_val, tr_key, _ = _lookup(raw, ALIASES["transparent"])
    transparent = _as_bool(tr_val)
    if tr_val is not None and transparent is None:
        # 例如 background="white" 一类描述
        s = str(tr_val).lower()
        if "transparent" in s or "透明" in s or "none" in s:
            transparent = True
        elif "white" in s or "opaque" in s or "不透明" in s:
            transparent = False

    return {
        "raw": raw,
        "file_name": file_name,
        "format": fmt,
        "dpi": dpi,
        "size": size,
        "mode": mode,
        "mode_label": mode_label,
        "compression_raw": comp_raw,
        "compression_pil": norm_compression(comp_raw),
        "font_family": font_family,
        "font_embed": font_embed,
        "min_stroke": min_stroke,
        "max_mb": max_mb,
        "transparent": transparent,
    }


def looks_like_requirements(obj) -> bool:
    if not isinstance(obj, dict):
        return False
    keys = {_nk(k) for k in obj.keys()}
    if keys & REQ_HINT_KEYS:
        return True
    for v in obj.values():
        if isinstance(v, dict) and looks_like_requirements(v):
            # 一层包装也可以
            if not (set(_nk(k) for k in v.keys()) & set(CONTRACT_KEYS)):
                return True
    return False


# =====================================================================
# 自动发现输入（弱模型兜底 / --auto）
# =====================================================================

def _scan_json_files(roots, max_depth=3):
    seen = set()
    for root in roots:
        if not root:
            continue
        rp = Path(root)
        if not rp.exists() or not rp.is_dir():
            continue
        try:
            for p in sorted(rp.rglob("*.json")):
                rel_parts = p.relative_to(rp).parts
                if len(rel_parts) > max_depth:
                    continue
                if any(part.startswith(".") or part in ("__pycache__", "node_modules", ".git")
                       for part in rel_parts):
                    continue
                rp2 = str(p.resolve()).lower()
                if rp2 in seen:
                    continue
                seen.add(rp2)
                yield p
        except (OSError, PermissionError):
            continue


def _safe_json(path: Path):
    try:
        if path.stat().st_size > 5 * 1024 * 1024:
            return None
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, UnicodeDecodeError):
        try:
            return json.loads(path.read_text(encoding="utf-8", errors="replace"))
        except Exception:  # noqa: BLE001
            return None


def discover_requirements(roots):
    """在候选目录里找"技术要求 JSON"：按字段命中数与文件名提示打分。"""
    best = None
    skip_names = {"preflight", "result", "_contract_report", "values"}
    for p in _scan_json_files(roots):
        stem = p.stem.lower()
        if stem in skip_names or stem.startswith("preflight") or stem in ("case", "case_local"):
            pass  # case.json 可能是内嵌要求，下面单独判断
        obj = _safe_json(p)
        if not isinstance(obj, dict):
            continue
        score = 0
        nkeys = {_nk(k) for k in obj.keys()}
        hit = nkeys & REQ_HINT_KEYS
        score += len(hit) * 2
        if any(t in stem for t in ("requirement", "export", "artwork", "spec", "要求", "export_requirement")):
            score += 4
        if "output_contract" in {str(k).lower() for k in obj.keys()} and not hit:
            score -= 3  # 纯 case 文件不是要求文件
        if looks_like_requirements(obj) and score > 0:
            if best is None or score > best[0]:
                best = (score, p, obj)
    if best:
        return best[1], best[2]
    # 兜底：case.json 里内嵌 requirements
    for p in _scan_json_files(roots):
        obj = _safe_json(p)
        if not isinstance(obj, dict):
            continue
        for k, v in obj.items():
            if isinstance(v, dict) and looks_like_requirements(v) and not (set(_nk(x) for x in v) & set(CONTRACT_KEYS)):
                return p, v
    return None, None


def discover_figure_script(roots):
    pat = re.compile(r"^\s*def\s+(make_figure|make_figure_object|get_figure|build_figure|create_figure)\s*\(",
                     re.M)
    best = None
    for root in roots:
        if not root:
            continue
        rp = Path(root)
        if not rp.exists() or not rp.is_dir():
            continue
        try:
            for p in sorted(rp.rglob("*.py")):
                rel_parts = p.relative_to(rp).parts
                if len(rel_parts) > 4:
                    continue
                if any(part in ("__pycache__", ".git", "node_modules") for part in rel_parts):
                    continue
                try:
                    if p.resolve().is_relative_to(SKILL_ROOT):
                        continue
                except (OSError, ValueError):
                    pass
                if p.name in ("export_artwork.py", "contract_adapter.py"):
                    continue
                try:
                    text = p.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                if pat.search(text):
                    score = 3
                    if p.name in ("make_figure.py", "figure.py", "plot.py", "plot_figure.py"):
                        score += 2
                    if "make_figure" in text:
                        score += 1
                    if best is None or score > best[0]:
                        best = (score, p)
        except (OSError, PermissionError):
            continue
    return (best[1], None) if best else (None, None)


def discover_case(roots, req_path=None, fig_path=None, out_dir=None):
    """找 case.json（含 output_contract / case_id）。返回 (path, obj, contract_source_text)。"""
    cands = []
    env_case = os.environ.get("CASE_JSON")
    if env_case:
        cands.append(Path(env_case))
    fixed = ["/input/case.json", "/app/input/case.json", "/app/case.json",
             "/workspace/case.json", "/input/task.json", "/app/task.json"]
    cands.extend(Path(x) for x in fixed)
    if req_path:
        cands.append(Path(req_path).parent / "case.json")
    if fig_path:
        cands.append(Path(fig_path).parent / "case.json")
    if out_dir:
        cands.append(Path(out_dir).parent / "case.json")
    seen = set()
    for c in cands:
        try:
            key = str(c.resolve()).lower()
        except OSError:
            key = str(c).lower()
        if key in seen:
            continue
        seen.add(key)
        if c.is_file():
            obj = _safe_json(c)
            if isinstance(obj, dict):
                return c, obj, ""
    # 扫描候选目录
    task_text = ""
    for p in _scan_json_files(roots, max_depth=3):
        obj = _safe_json(p)
        if not isinstance(obj, dict):
            continue
        keys = {_nk(k) for k in obj.keys()}
        if keys & set(CONTRACT_KEYS) or "case_id" in keys:
            # 但纯 requirements（没有 case_id/contract）跳过
            return p, obj, ""
    # 没有 case.json：从 task.md 里找契约 JSON（可能只有任务说明）
    for root in roots:
        if not root:
            continue
        rp = Path(root)
        if not rp.is_dir():
            continue
        for name in ("task.md", "task_zh.md", "README.md"):
            tp = rp / name
            if tp.is_file():
                try:
                    txt = tp.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                if "output_contract" in txt:
                    task_text = txt
                    break
        if task_text:
            break
    return None, {}, task_text


# =====================================================================
# output_contract 发现与动态对齐
# =====================================================================

def _norm_contract(raw) -> dict:
    out = {}
    field_spec_keys = ("fields", "properties", "outputs", "required", "items", "schema")

    def add(name, spec):
        if not isinstance(name, str) or not name:
            return
        if isinstance(spec, dict):
            t = spec.get("type") or spec.get("datatype")
            if isinstance(t, list):
                t = next((x for x in t if x != "null"), t[0] if t else "string")
            if t is None:
                t = _guess_type(spec)
            out[name] = {
                "type": str(t).lower(),
                "required": bool(spec.get("required", True)),
                "desc": str(spec.get("description") or spec.get("desc") or ""),
                "enum": spec.get("enum"),
            }
        else:
            t = spec if isinstance(spec, str) else _guess_type(spec)
            out[name] = {"type": str(t).lower(), "required": True, "desc": "", "enum": None}

    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, str):
                add(item, {})
            elif isinstance(item, dict):
                name = item.get("name") or item.get("field") or item.get("key") or item.get("id")
                add(name, item)
    elif isinstance(raw, dict):
        inner = None
        for k in field_spec_keys:
            if isinstance(raw.get(k), (dict, list)):
                inner = raw[k]
                break
        if inner is not None and not any(k in raw for k in ("type", "required")):
            return _norm_contract(inner)
        if isinstance(raw.get("type"), str) and raw.get("type") == "object" and isinstance(raw.get("properties"), dict):
            return _norm_contract(raw["properties"])
        for name, spec in raw.items():
            if str(name).startswith("_"):
                continue
            add(name, spec)
    return out


def _guess_type(spec):
    if isinstance(spec, bool):
        return "boolean"
    if isinstance(spec, (int, float)):
        return "number"
    if isinstance(spec, list):
        return "array"
    if isinstance(spec, dict):
        for k in ("value", "default"):
            if k in spec:
                return _guess_type(spec[k])
        return "object"
    if isinstance(spec, str):
        s = spec.strip().lower()
        for t in ("string", "number", "integer", "boolean", "array", "object"):
            if t in s:
                return t
    return "string"


def _iter_nodes(obj, depth=0):
    if depth > 12:
        return
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield k, v
            yield from _iter_nodes(v, depth + 1)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield f"[{i}]", v
            yield from _iter_nodes(v, depth + 1)


def find_contract(case: dict, extra_texts=None):
    """返回 (contract_dict_or_None, source_str)。"""
    if isinstance(case, dict):
        for k, v in _iter_nodes(case):
            if isinstance(k, str) and k in CONTRACT_KEYS and isinstance(v, (dict, list)) and v:
                return _norm_contract(v), f"case:{k}"
    for txt in (extra_texts or []):
        if not txt:
            continue
        for block in re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", txt, re.S):
            try:
                obj = json.loads(block)
            except ValueError:
                continue
            for k, v in _iter_nodes(obj):
                if isinstance(k, str) and k in CONTRACT_KEYS and isinstance(v, (dict, list)) and v:
                    return _norm_contract(v), f"task.md:{k}"
    # case 本身可能就是一个 JSON-Schema 风格契约
    return None, ""


def semantic_value(field: str, spec_type: str, vals: dict):
    f = _nk(field)
    t = str(spec_type or "").lower()
    if field in vals and vals[field] is not None:
        return vals[field], True
    for k, v in vals.items():
        if _nk(k) == f and v is not None:
            return v, True
    if "preflight" in f:
        if t in ("string", "unknown", ""):
            return vals.get("preflight_path", "preflight.json"), True
        return vals.get("preflight"), True
    if "case" in f and "id" in f:
        return vals.get("case_id"), True
    if f in ("status", "state", "run_status"):
        return vals.get("status"), True
    if "all_pass" in f or "allpass" in f or f in ("all_ok", "pass_all"):
        return vals.get("all_pass"), True
    if f in ("checks", "check_results", "checkresults", "results", "items", "indicators",
             "metrics", "measured_metrics", "preflight_results", "preflight_checks") \
            or f.endswith("_checks") or f.endswith("_indicators"):
        if t == "array":
            return vals.get("preflight_items"), True
        if t == "string":
            return vals.get("preflight_path", "preflight.json"), True
        return vals.get("checks"), True
    if "artifact" in f or f in ("files", "outputs", "deliverables"):
        if t in ("string",):
            return vals.get("exported_file"), True
        return vals.get("artifacts"), True
    if f in ("file", "filename", "file_name", "name", "path", "output_file", "figure",
             "exported_file", "exported_path", "figure_file", "output") or (
            ("export" in f or "figure" in f or "image" in f) and "preflight" not in f):
        if t == "array":
            return vals.get("artifacts"), True
        if t == "object":
            return vals.get("artifact_map"), True
        return vals.get("exported_file"), True
    if "dpi" in f or "resolution" in f:
        return vals.get("dpi"), True
    if "color" in f or "colour" in f or f.endswith("_mode") or f == "mode":
        return vals.get("color_mode"), True
    if "compress" in f:
        return vals.get("compression"), True
    if "font" in f:
        if t == "boolean" or "embed" in f:
            return vals.get("font_embed_measured"), True
        return vals.get("font_family"), True
    if "line_width" in f or "stroke" in f:
        return vals.get("line_width_min_pt"), True
    if "transparent" in f or "alpha" in f:
        return vals.get("transparent"), True
    if "size" in f or "dimension" in f or "width" in f or "height" in f or "physical" in f:
        if "file" in f:
            return vals.get("file_size_mb"), True
        if "dpi" in f:
            return vals.get("dpi"), True
        return vals.get("physical_size_inch"), True
    if "summary" in f or "conclusion" in f or "abstract" in f:
        return vals.get("summary"), True
    if "uncertain" in f or "limitation" in f or "issue" in f:
        return vals.get("uncertainty"), True
    if "source" in f or "evidence" in f or "locator" in f:
        return vals.get("sources"), True
    if "change" in f or "log" in f:
        return vals.get("changes"), True
    if "environ" in f:
        return vals.get("environment"), True
    if "format" in f:
        return vals.get("format"), True
    return None, False


def _default_for(t: str):
    return {"string": "", "number": None, "integer": None, "boolean": False,
            "array": [], "object": {}}.get(t, "")


def _coerce(value, t: str, field: str):
    """按契约类型做事后校正，尽量保留真实信息。"""
    t = (t or "").lower()
    if t in ("", "unknown"):
        return value
    if t == "string":
        if isinstance(value, str):
            return value
        if field and "preflight" in _nk(field):
            return "preflight.json"
        if value is None:
            return ""
        if isinstance(value, (dict, list)):
            return json.dumps(value, ensure_ascii=False)
        return str(value)
    if t in ("number", "integer"):
        num = _as_number(value)
        if num is None:
            return None
        return int(num) if t == "integer" else num
    if t == "boolean":
        b = _as_bool(value)
        return bool(b) if b is not None else False
    if t == "array":
        if isinstance(value, list):
            return value
        if value is None:
            return []
        return [value]
    if t == "object":
        if isinstance(value, dict):
            return value
        if value is None:
            return {}
        return {"value": value}
    return value


def build_result(case: dict, values: dict, artifacts: list, contract: dict, case_id: str):
    result = {}
    filled, defaulted, missing = [], [], []
    for name, spec in (contract or {}).items():
        t = spec.get("type", "string")
        val, ok = semantic_value(name, t, values)
        if not ok:
            # 宽松别名：大小写/下划线不敏感匹配 values
            nf = _nk(name).replace("_", "")
            for k, v in values.items():
                if _nk(k).replace("_", "") == nf and v is not None:
                    val, ok = v, True
                    break
        if ok:
            result[name] = _coerce(val, t, name)
            filled.append(name)
        else:
            if t in ("unknown",):
                result[name] = None
                missing.append(name)
            else:
                result[name] = _default_for(t)
                defaulted.append(name)
    # 契约之外的通用真实字段也保留
    for k, v in values.items():
        if k not in result:
            result[k] = v
    result.setdefault("case_id", case_id)
    result.setdefault("status", "success" if not missing else "partial")
    result.setdefault("sources", [])
    result.setdefault("uncertainty", [])
    result.setdefault("changes", [])
    if artifacts and not result.get("artifacts"):
        result["artifacts"] = [{"path": a, "type": Path(a).suffix.lstrip(".") or "unknown"}
                               for a in artifacts]
    report = {
        "contract_fields": {k: v["type"] for k, v in (contract or {}).items()},
        "filled_from_values": sorted(filled),
        "defaulted_by_type": sorted(defaulted),
        "missing": sorted(missing),
        "note": "defaulted_by_type 中的字段是占位默认值（契约字段名无法语义匹配），"
                "交付前应补真实值；missing 为无法按类型推断的必填字段。",
    }
    return result, report


# =====================================================================
# 图稿处理
# =====================================================================

def collect_texts(fig):
    out = []

    def add(t):
        if t is not None and hasattr(t, "get_text"):
            out.append(t)

    for t in getattr(fig, "texts", []) or []:
        add(t)
    if getattr(fig, "_suptitle", None):
        add(fig._suptitle)
    for ax in getattr(fig, "axes", []):
        try:
            for t in list(ax.texts):
                add(t)
            add(ax.title)
            add(getattr(ax, "_left_title", None))
            add(getattr(ax, "_right_title", None))
            add(ax.xaxis.label)
            add(ax.yaxis.label)
            add(ax.xaxis.get_offset_text())
            add(ax.yaxis.get_offset_text())
            for axis in (ax.xaxis, ax.yaxis):
                for tick in list(axis.get_major_ticks()) + list(axis.get_minor_ticks()):
                    add(tick.label1)
                    add(tick.label2)
            for leg in (getattr(ax, "legends", []) or []):
                for t in leg.get_texts():
                    add(t)
            if ax.get_legend() is not None:
                for t in ax.get_legend().get_texts():
                    add(t)
        except Exception:  # noqa: BLE001
            continue
    for leg in getattr(fig, "legends", []) or []:
        try:
            for t in leg.get_texts():
                add(t)
        except Exception:  # noqa: BLE001
            continue
    seen = set()
    uniq = []
    for t in out:
        if id(t) not in seen:
            seen.add(id(t))
            uniq.append(t)
    return uniq


def installed_font_names():
    try:
        return {f.name for f in font_manager.fontManager.ttflist}
    except Exception:  # noqa: BLE001
        return set()


def resolve_families(requested, cjk_needed=False, installed=None):
    installed = installed or installed_font_names()
    families = []
    if requested:
        # 精确或大小写不敏感匹配
        match = next((n for n in installed if n.lower() == requested.lower()), None)
        if match:
            families.append(match)
        elif requested.lower() in GENERIC_FAMILIES:
            families.append(requested.lower())
        else:
            families.append(requested)  # matplotlib 会自行回退到默认字体
    if cjk_needed:
        for cand in CJK_CANDIDATES:
            if cand in installed and cand not in families:
                families.append(cand)
                break
        for fam in ("Noto Sans CJK JP", "Arial Unicode MS", "DejaVu Sans"):
            if fam in installed and fam not in families:
                families.append(fam)
    if "DejaVu Sans" not in families and "DejaVu Sans" in installed:
        families.append("DejaVu Sans")
    if not families:
        families = ["DejaVu Sans"]
    return families


def preset_fonts(requested):
    installed = installed_font_names()
    families = resolve_families(requested, cjk_needed=False, installed=installed)
    # 预置 CJK 候选到回退链尾部，避免脚本内提前 draw 触发缺字回退
    fallback = list(families)
    for cand in CJK_CANDIDATES:
        if cand in installed and cand not in fallback:
            fallback.append(cand)
    if "DejaVu Sans" not in fallback:
        fallback.append("DejaVu Sans")
    rcParams["font.family"] = fallback
    rcParams["font.sans-serif"] = fallback
    rcParams["font.serif"] = fallback + ["DejaVu Serif"]
    rcParams["axes.unicode_minus"] = False
    return installed


def apply_font(fig, requested):
    installed = installed_font_names()
    cjk_needed = any(CJK_RE.search(t.get_text() or "") for t in collect_texts(fig))
    families = resolve_families(requested, cjk_needed=cjk_needed, installed=installed)
    rcParams["font.family"] = families
    rcParams["font.sans-serif"] = families + ["DejaVu Sans"]
    rcParams["font.serif"] = families + ["DejaVu Serif", "DejaVu Sans"]
    rcParams["axes.unicode_minus"] = False
    changed = 0
    for text in collect_texts(fig):
        try:
            text.set_fontfamily(families)
            changed += 1
        except Exception:  # noqa: BLE001
            pass
    requested_installed = None
    resolved = "default"
    if requested:
        if requested.lower() in GENERIC_FAMILIES:
            requested_installed = True
            resolved = requested
        else:
            match = next((n for n in installed if n.lower() == requested.lower()), None)
            requested_installed = match is not None
            resolved = match if match else f"{requested} -> fallback({families[1] if len(families) > 1 else families[0]})"
    log(f"字体族={families}；CJK={cjk_needed}；请求字体已安装={requested_installed}")
    return {
        "requested": requested,
        "applied": families,
        "resolved": resolved,
        "cjk_needed": cjk_needed,
        "requested_installed": requested_installed,
        "artists_updated": changed,
    }


def enforce_strokes(fig, min_pt):
    if not min_pt:
        return {"required": None, "measured": None, "adjusted": 0, "applicable": False}
    changed = 0

    def bump(artist):
        nonlocal changed
        try:
            lw = artist.get_linewidth()
        except Exception:  # noqa: BLE001
            return
        if lw is None:
            return
        if isinstance(lw, (list, tuple)) or hasattr(lw, "__len__"):
            try:
                arr = [float(x) for x in lw]
            except Exception:  # noqa: BLE001
                return
            if any(0 < x < min_pt - 1e-9 for x in arr):
                new = [min_pt if 0 < x < min_pt - 1e-9 else x for x in arr]
                try:
                    artist.set_linewidth(new)
                    changed += 1
                except Exception:  # noqa: BLE001
                    pass
            return
        try:
            lw = float(lw)
        except (TypeError, ValueError):
            return
        # 0 表示不描边（如填充 patch），不应强行加边
        if 0 < lw < min_pt - 1e-9:
            try:
                artist.set_linewidth(min_pt)
                changed += 1
            except Exception:  # noqa: BLE001
                pass

    def iter_artists():
        for ax in getattr(fig, "axes", []):
            for line in ax.lines:
                yield line
            for patch in ax.patches:
                yield patch
            for coll in ax.collections:
                yield coll
            for spine in ax.spines.values():
                yield spine
            for tick in list(ax.get_xticklines()) + list(ax.get_yticklines()):
                yield tick
            for leg in (getattr(ax, "legends", []) or []):
                for handle in (getattr(leg, "legend_handles", None) or getattr(leg, "legendHandles", None) or []):
                    yield handle
        # 图级 artists（如 fig.lines）
        for artist in getattr(fig, "artists", []) or []:
            yield artist

    all_artists = list(iter_artists())
    for artist in all_artists:
        bump(artist)

    widths = []

    def collect(artist):
        try:
            lw = artist.get_linewidth()
        except Exception:  # noqa: BLE001
            return
        if lw is None:
            return
        if isinstance(lw, (list, tuple)) or hasattr(lw, "__len__"):
            try:
                widths.extend(float(x) for x in lw if x and float(x) > 0)
            except Exception:  # noqa: BLE001
                pass
            return
        try:
            v = float(lw)
            if v > 0:
                widths.append(v)
        except (TypeError, ValueError):
            pass

    for artist in list(iter_artists()):
        collect(artist)
    measured = round(min(widths), 4) if widths else None
    log(f"线宽下限 {min_pt}pt：调整 {changed} 个图元，artist 实测最小 {measured}")
    return {"required": min_pt, "measured": measured, "adjusted": changed,
            "applicable": bool(widths), "source": "export 前 matplotlib artist 线宽实测"}


def trim_out_of_view_ticks(fig, verbose=True):
    """隐藏落在坐标轴显示范围之外的自动刻度标签（本就不应出现在画面内）。"""
    hidden = []
    for ax in getattr(fig, "axes", []):
        for axis, axis_name in ((ax.xaxis, "x"), (ax.yaxis, "y")):
            try:
                lo, hi = axis.get_view_interval()
            except Exception:  # noqa: BLE001
                continue
            for tick in list(axis.get_major_ticks()) + list(axis.get_minor_ticks()):
                try:
                    loc = tick.get_loc()
                except Exception:  # noqa: BLE001
                    continue
                if loc < lo - 1e-9 or loc > hi + 1e-9:
                    for label in (tick.label1, tick.label2):
                        if label is not None and label.get_visible():
                            label.set_visible(False)
                    hidden.append(f"{axis_name}={loc:g}")
    if hidden and verbose:
        log(f"隐藏视图外自动刻度标签: {hidden}")
    return hidden


def _tick_label_ids(fig):
    ids = set()
    for ax in getattr(fig, "axes", []):
        for axis in (ax.xaxis, ax.yaxis):
            try:
                ticks = list(axis.get_major_ticks()) + list(axis.get_minor_ticks())
            except Exception:  # noqa: BLE001
                continue
            for tick in ticks:
                for label in (tick.label1, tick.label2):
                    if label is not None:
                        ids.add(id(label))
    return ids


def _visible_content_texts(fig):
    res = []
    for t in collect_texts(fig):
        try:
            txt = (t.get_text() or "").strip()
            if txt and t.get_visible():
                res.append(t)
        except Exception:  # noqa: BLE001
            continue
    return res


def check_clipping(fig, hide_out_of_view=True):
    """返回 (文本对象数, 越界 Text 对象列表)。必须在最终画布尺寸下调用。"""
    try:
        fig.canvas.draw()
        if hide_out_of_view:
            trim_out_of_view_ticks(fig, verbose=False)
        renderer = fig.canvas.get_renderer()
    except Exception as exc:  # noqa: BLE001
        log(f"渲染器不可用: {exc}")
        return 0, []
    box = fig.bbox
    clipped = []
    for text in _visible_content_texts(fig):
        try:
            b = text.get_window_extent(renderer=renderer)
        except Exception:  # noqa: BLE001
            continue
        if (b.x0 < box.x0 - 0.5 or b.y0 < box.y0 - 0.5 or
                b.x1 > box.x1 + 0.5 or b.y1 > box.y1 + 0.5):
            clipped.append(text)
    return len(_visible_content_texts(fig)), clipped


def _wrap_text(text, max_width_px, renderer):
    """把超宽单行文本按宽度折成多行（保留全部字符，不删减）。CJK 可字符间断行，ASCII 优先空格。"""
    s = text.get_text() or ""
    if "\n" in s or len(s.strip()) < 4:
        return False
    try:
        w, _, _ = renderer.get_text_width_height_descent(s, text.get_fontproperties(), ismath=False)
    except Exception:  # noqa: BLE001
        return False
    w = float(w)
    if w <= max_width_px or w <= 1:
        return False
    lines_needed = min(6, max(2, int(w // max_width_px) + 1))
    per_line = max(3, int(len(s) / lines_needed))
    char_w = w / max(1, len(s))
    per_line = max(2, min(per_line, int(max_width_px / max(char_w, 1e-6))))
    lines, rest = [], s
    while len(rest) > per_line + 1 and len(lines) < 8:
        window = rest[: per_line + 1]
        cut = -1
        for idx in range(len(window) - 1, max(1, int(per_line * 0.55)), -1):
            if window[idx] in " ，,、；;：:）)》/|":
                cut = idx + 1
                break
        if cut <= 1:
            cut = per_line
            if rest[cut - 1].isascii() and rest[cut - 1].isalnum() and cut < len(rest) \
                    and rest[cut].isascii() and rest[cut].isalnum():
                sp = rest.rfind(" ", 0, cut + 1)
                if sp > per_line // 2:
                    cut = sp + 1
        lines.append(rest[:cut].strip())
        rest = rest[cut:].lstrip()
    if rest:
        lines.append(rest.strip())
    if len(lines) < 2:
        return False
    text.set_text("\n".join(lines))
    return True


def ensure_layout(fig):
    """必须在 set_size_inches 之后调用，才能在最终物理尺寸下判断并修复裁切。"""
    hidden = trim_out_of_view_ticks(fig, verbose=True)
    actions = [f"隐藏视图外自动刻度: {hidden}"] if hidden else []
    ntexts, clipped_objs = check_clipping(fig)
    if clipped_objs:
        for pad in (1.08, 1.5, 2.0, 2.6):
            if not clipped_objs:
                break
            try:
                fig.tight_layout(pad=pad)
                actions.append(f"tight_layout(pad={pad})")
            except Exception as exc:  # noqa: BLE001
                actions.append(f"tight_layout 失败: {type(exc).__name__}")
                break
            ntexts, clipped_objs = check_clipping(fig)

    tick_ids = _tick_label_ids(fig)
    rounds = 0
    for _ in range(20):
        if not clipped_objs:
            break
        rounds += 1
        try:
            fig.canvas.draw()
            renderer = fig.canvas.get_renderer()
        except Exception:  # noqa: BLE001
            break
        box = fig.bbox
        allow_w = max(1.0, (box.x1 - box.x0) * 0.98)
        allow_h = max(1.0, (box.y1 - box.y0) * 0.98)
        progressed = False
        for text in clipped_objs:
            try:
                b = text.get_window_extent(renderer=renderer)
            except Exception:  # noqa: BLE001
                continue
            w = max(1.0, b.width)
            h = max(1.0, b.height)
            fs = float(text.get_fontsize() or 10.0)
            scale_w = allow_w / w if w > allow_w else 1.0
            scale_h = allow_h / h if h > allow_h else 1.0
            target_fs = max(4.0, fs * min(0.95, scale_w * 0.96, scale_h * 0.96))
            changed = False
            if target_fs < fs - 1e-6:
                try:
                    text.set_fontsize(target_fs)
                    changed = True
                except Exception:  # noqa: BLE001
                    pass
            if (not changed) or target_fs <= 4.01:
                if id(text) not in tick_ids and len((text.get_text() or "").strip()) >= 5:
                    if _wrap_text(text, allow_w * 0.94, renderer):
                        try:
                            text.set_fontsize(max(4.5, min(fs, 7.0)))
                        except Exception:  # noqa: BLE001
                            pass
                        actions.append("超宽文本自动换行（保留全部字符）")
                        changed = True
            progressed = progressed or changed
        if not progressed:
            break
        ntexts, clipped_objs = check_clipping(fig)
    if rounds:
        actions.append(f"越界文本字号/换行修复 {rounds} 轮（最小 4pt）")

    clipped_labels = []
    for t in clipped_objs:
        try:
            clipped_labels.append((t.get_text() or "").strip()[:60])
        except Exception:  # noqa: BLE001
            continue
    log(f"文字对象 {ntexts} 个，超出画布 {len(clipped_labels)} 个；布局动作={actions or ['无需调整']}")
    return {"texts": ntexts, "clipped": clipped_labels, "layout_actions": actions,
            "hidden_ticks": hidden, "shrink_rounds": rounds}


def load_figure(script_path):
    p = Path(script_path).resolve()
    if not p.is_file():
        raise FileNotFoundError(f"作图脚本不存在: {p}")
    old_cwd = os.getcwd()
    old_path = list(sys.path)
    sys.path.insert(0, str(p.parent))
    try:
        os.chdir(str(p.parent))
        spec = importlib.util.spec_from_file_location("_user_figure_module_export", str(p))
        if spec is None or spec.loader is None:
            raise ImportError(f"无法加载作图脚本: {p}")
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        spec.loader.exec_module(mod)
        for name in ("make_figure", "make_figure_object", "get_figure", "build_figure", "create_figure"):
            fn = getattr(mod, name, None)
            if not callable(fn):
                continue
            fig = None
            for call in (lambda: fn(), lambda: fn(str(p.parent)), lambda: fn(requirements=None)):
                try:
                    fig = call()
                    break
                except TypeError:
                    continue
            if fig is not None and hasattr(fig, "savefig"):
                log(f"已调用 {name}() 取得 Figure")
                return fig
        raise AttributeError("作图脚本未提供可用的 make_figure()（或等价函数）")
    finally:
        os.chdir(old_cwd)
        sys.path[:] = old_path


# =====================================================================
# 导出
# =====================================================================

def export_tiff(fig, path: Path, req: dict, max_mb):
    w, h = req["size"] or (fig.get_width(), fig.get_height())
    dpi = req["dpi"] or 300
    px_w = int(round(w * dpi))
    px_h = int(round(h * dpi))
    # 用像素目标反推 figsize，确保落盘像素数严格等于 round(inch*dpi)
    fig.set_size_inches(px_w / dpi, px_h / dpi, forward=True)
    fig.set_dpi(dpi)
    transparent = bool(req["transparent"]) if req["transparent"] is not None else False
    if not transparent:
        try:
            fig.patch.set_alpha(1.0)
        except Exception:  # noqa: BLE001
            pass
    try:
        fig.canvas.draw()
        trim_out_of_view_ticks(fig, verbose=False)
    except Exception:  # noqa: BLE001
        pass
    buf = BytesIO()
    fig.savefig(buf, format="png", dpi=dpi,
                facecolor=fig.get_facecolor() if not transparent else "none",
                transparent=transparent)
    buf.seek(0)
    with Image.open(buf) as tmp:
        im = tmp.copy()
    if im.size != (px_w, px_h):
        log(f"提示: 渲染像素 {im.size} 与目标 {(px_w, px_h)} 不一致，按目标微调画布重渲染")
        orig_w, orig_h = fig.get_size_inches()
        fig.set_size_inches(orig_w * px_w / im.size[0], orig_h * px_h / im.size[1], forward=True)
        buf = BytesIO()
        fig.savefig(buf, format="png", dpi=dpi,
                    facecolor=fig.get_facecolor() if not transparent else "none",
                    transparent=transparent)
        buf.seek(0)
        with Image.open(buf) as tmp:
            im = tmp.copy()

    mode = req["mode"] or ("RGBA" if transparent else "RGB")
    if mode == "CMYK":
        if im.mode in ("RGBA", "LA", "P"):
            im = im.convert("RGB")
        elif im.mode != "RGB":
            im = im.convert("RGB")
        im = im.convert("CMYK")
    elif mode == "L":
        if im.mode == "RGBA":
            # 透明灰度：保留 alpha
            bg = Image.new("RGB", im.size, (255, 255, 255))
            bg.paste(im, mask=im.split()[-1])
            im = bg.convert("L")
        else:
            im = im.convert("L")
    elif mode == "RGBA":
        im = im.convert("RGBA")
    elif mode == "RGB":
        if im.mode == "RGBA":
            bg = Image.new("RGB", im.size, (255, 255, 255))
            bg.paste(im, mask=im.split()[-1])
            im = bg
        else:
            im = im.convert("RGB")
    elif mode in ("LA",):
        im = im.convert("LA")
    elif mode == "1":
        im = im.convert("1")
    else:
        # 位图格式无法承载的位深/模式，保留 RGB 并在 certainty 说明
        if im.mode not in ("RGB", "RGBA", "L", "CMYK", "LA"):
            im = im.convert("RGB")

    if req["compression_pil"]:
        candidates = [req["compression_pil"]]
        if req["compression_raw"]:
            log(f"压缩方式: 按要求使用 {req['compression_raw']} -> Pillow '{req['compression_pil']}'")
    else:
        candidates = ["tiff_lzw", "tiff_adobe_deflate", "packbits", "raw"]

    last_err = None
    used = None
    for comp in candidates:
        try:
            im.save(path, format="TIFF", dpi=(dpi, dpi), compression=comp)
            used = comp
            last_err = None
            if max_mb is None or path.stat().st_size <= max_mb * 1024 * 1024:
                break
        except Exception as exc:  # noqa: BLE001
            last_err = exc
    if last_err is not None:
        raise last_err
    return {"compression_used": used, "expected_pixels": [px_w, px_h],
            "mode_requested": req["mode"], "mode_written": im.mode}


def export_vector(fig, path: Path, req: dict, fmt: str):
    embed = req["font_embed"]
    if embed is False:
        rcParams["pdf.fonttype"] = 3
        rcParams["ps.fonttype"] = 3
    else:
        # 默认按字体嵌入导出（TrueType Type 42，字体内嵌到 PDF/EPS）
        rcParams["pdf.fonttype"] = 42
        rcParams["ps.fonttype"] = 42
    rcParams["pdf.compression"] = 9
    rcParams["pdf.use14corefonts"] = False
    if req["size"]:
        fig.set_size_inches(req["size"][0], req["size"][1], forward=True)
    meta = {"Creator": "export_artwork.py", "Producer": "Matplotlib"}
    kwargs = dict(format=fmt.lower(), dpi=req["dpi"] or 300, bbox_inches=None,
                  facecolor=fig.get_facecolor())
    if req["transparent"] is not None:
        kwargs["transparent"] = bool(req["transparent"])
    if fmt == "PDF":
        kwargs["metadata"] = meta
    try:
        fig.canvas.draw()
        trim_out_of_view_ticks(fig, verbose=False)
    except Exception:  # noqa: BLE001
        pass
    fig.savefig(path, **kwargs)
    return {"fonttype": rcParams["pdf.fonttype"] if fmt == "PDF" else rcParams["ps.fonttype"]}


# =====================================================================
# 落盘文件实测（measured 只能来自这里）
# =====================================================================

def sha256_of(path: Path):
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def magic_format(path: Path):
    try:
        with path.open("rb") as fh:
            head = fh.read(32)
    except OSError:
        return None
    if head[:4] in (b"II*\x00", b"MM\x00*"):
        return "TIFF"
    if head[:5] == b"%PDF-":
        return "PDF"
    if head[:2] == b"%!":
        return "EPS"
    return None


def _pdf_decompressed_streams(raw: bytes):
    for m in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", raw, re.S):
        s = m.group(1)
        for cand in (s, s.strip(b"\r\n")):
            try:
                yield zlib.decompress(cand)
                break
            except zlib.error:
                continue
        else:
            yield s


def _pdf_text_ops(raw: bytes) -> bool:
    if re.search(rb"\bTj\b|\bTJ\b", raw):
        return True
    for data in _pdf_decompressed_streams(raw):
        if re.search(rb"\bTj\b|\bTJ\b", data):
            return True
    return False


def _pdf_vector_ops(raw: bytes) -> int:
    count = 0
    ops = {b"m", b"l", b"c", b"v", b"y", b"h", b"re", b"S", b"s", b"f", b"F", b"f*",
           b"B", b"b", b"B*", b"b*", b"Tj", b"TJ", b"Tf", b"cm", b"Do"}
    for data in _pdf_decompressed_streams(raw):
        try:
            tokens = data.split()
        except Exception:  # noqa: BLE001
            continue
        count += sum(1 for tok in tokens if tok in ops)
    return count


def measure_file(path: Path, fmt: str):
    """只报真实读到的值；读不到写 None / error。"""
    out = {
        "path": str(path),
        "magic": magic_format(path),
        "exists": path.is_file(),
        "bytes": path.stat().st_size if path.is_file() else 0,
        "sha256": sha256_of(path) if path.is_file() else None,
        "error": None,
    }
    if not path.is_file():
        out["error"] = "导出文件不存在"
        return out
    if fmt == "TIFF":
        try:
            with Image.open(path) as im:
                im.load()
                dpi = im.info.get("dpi")
                if not dpi:
                    try:
                        x = im.tag_v2.get(282)
                        y = im.tag_v2.get(283)
                        unit = im.tag_v2.get(296, 2)
                        if x is not None and y is not None:
                            fx, fy = float(x), float(y)
                            if unit == 3:  # cm
                                fx, fy = fx * 2.54, fy * 2.54
                            dpi = (fx, fy)
                    except Exception:  # noqa: BLE001
                        dpi = None
                out.update({
                    "format": im.format,
                    "mode": im.mode,
                    "size": list(im.size),
                    "dpi": list(dpi) if dpi else None,
                    "compression": im.info.get("compression"),
                    "frames": getattr(im, "n_frames", 1),
                })
        except Exception as exc:  # noqa: BLE001
            out["error"] = f"{type(exc).__name__}: {exc}"
        return out

    try:
        raw = path.read_bytes()
    except OSError as exc:
        out["error"] = str(exc)
        return out

    if fmt == "PDF":
        m = re.search(rb"/MediaBox\s*\[\s*([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)", raw)
        box_in = None
        box_pt = None
        if m:
            try:
                x0, y0, x1, y1 = (float(x) for x in m.groups())
                box_pt = [round(x1 - x0, 2), round(y1 - y0, 2)]
                box_in = [round((x1 - x0) / 72.0, 4), round((y1 - y0) / 72.0, 4)]
            except ValueError:
                pass
        out.update({
            "valid_header": raw[:5] == b"%PDF-",
            "pages": len(re.findall(rb"/Type\s*/Page\b", raw)),
            "font_refs": len(re.findall(rb"/Type\s*/Font\b", raw)),
            "fonts_embedded": bool(re.search(rb"/FontFile[23]?\b", raw)),
            "has_text": _pdf_text_ops(raw),
            "vector_ops": _pdf_vector_ops(raw),
            "images": len(re.findall(rb"/Subtype\s*/Image\b", raw)),
            "mediabox_pt": box_pt,
            "physical_inch": box_in,
        })
        return out

    if fmt == "EPS":
        text = raw.decode("latin-1", "ignore")
        head = text[:8192]
        # BoundingBox：优先 HiRes，其次取最后一个具体数值的 BoundingBox
        box_pt = None
        for pat in (r"%%HiResBoundingBox:\s*([\d.\-]+)\s+([\d.\-]+)\s+([\d.\-]+)\s+([\d.\-]+)",
                    r"%%BoundingBox:\s*([\d.\-]+)\s+([\d.\-]+)\s+([\d.\-]+)\s+([\d.\-]+)"):
            for mm in re.finditer(pat, text):
                try:
                    x0, y0, x1, y1 = (float(x) for x in mm.groups())
                    if x1 > 0 and y1 > 0:
                        box_pt = [round(x1 - x0, 2), round(y1 - y0, 2)]
                        break
                except ValueError:
                    continue
            if box_pt:
                break
        font_embedded = bool(re.search(r"%%!PS-TrueTypeFont|/FontType\s+42\b|/FontFile", text))
        out.update({
            "valid_header": text.lstrip().startswith("%!PS-Adobe"),
            "is_epsf": "EPSF" in head[:200],
            "has_prologue": ("%%BeginProlog" in text or "%%Page:" in text),
            "physical_inch": [round(box_pt[0] / 72.0, 4), round(box_pt[1] / 72.0, 4)] if box_pt else None,
            "mediabox_pt": box_pt,
            "fonts_embedded": font_embedded,
            "font_refs": len(re.findall(r"%%!PS-TrueTypeFont|/FontType\s+(?:3|42)\b", text)),
            "has_text": ("show" in text and ("/Encoding" in text or "glyphshow" in text or "moveto" in text)),
            "has_eof": "%%EOF" in text[-2000:],
        })
        return out
    return out


# =====================================================================
# 预检报告
# =====================================================================

def build_preflight(req, measured, layout, font, stroke, export_meta, fmt, figure_has_text):
    checks = {}

    def add(key, required, value, passed, note=""):
        node = {"required": required, "measured": value, "pass": bool(passed)}
        if note:
            node["note"] = note
        checks[key] = node

    fname_req = req["file_name"] or measured["path"]
    add("file_name", req["file_name"] or "(未指定)", Path(measured["path"]).name,
        (not req["file_name"]) or Path(measured["path"]).name.lower() == Path(req["file_name"]).name.lower(),
        "落盘文件名与要求一致")

    add("format", fmt or "UNKNOWN", measured.get("magic"),
        measured.get("magic") == fmt, "读取文件头 magic bytes 判定，不只看扩展名")

    if fmt == "TIFF" and measured.get("size"):
        exp = export_meta.get("expected_pixels")
        add("raster_pixels", exp or "(未指定)", list(measured["size"]),
            (exp is None) or list(measured["size"]) == list(exp),
            "PIL 读取真实像素尺寸；按 inch×dpi 原生渲染，未改 dpi 标签或插值放大")
    else:
        add("raster_pixels", "(矢量格式不适用)", "(矢量格式不适用)", True,
            "PDF/EPS 为矢量格式，无位图像素尺寸")

    if req["dpi"]:
        if fmt == "TIFF" and measured.get("dpi"):
            got = float(measured["dpi"][0])
            ok = abs(got - req["dpi"]) <= max(1.0, req["dpi"] * 0.01)
            add("dpi", req["dpi"], round(got, 4), ok, "PIL 读取落盘 TIFF 的 resolution 标签")
        else:
            add("dpi", req["dpi"], "矢量格式：无位图 dpi 元数据", True,
                "PDF/EPS 以物理页面尺寸(pt)与矢量内容为准，不写虚假 dpi 标签")

    if req["size"]:
        if fmt == "TIFF" and measured.get("size") and measured.get("dpi"):
            dpi_x = float(measured["dpi"][0]) or 1.0
            dpi_y = float(measured["dpi"][1]) if len(measured["dpi"]) > 1 else dpi_x
            real = [round(measured["size"][0] / dpi_x, 4), round(measured["size"][1] / dpi_y, 4)]
            ok = all(abs(real[i] - req["size"][i]) <= 0.02 for i in (0, 1))
            add("physical_size_inch", list(req["size"]), real, ok, "实测像素 / 实测 dpi")
        elif measured.get("physical_inch"):
            real = list(measured["physical_inch"])
            ok = all(abs(real[i] - req["size"][i]) <= 0.05 for i in (0, 1))
            add("physical_size_inch", list(req["size"]), real, ok,
                "PDF MediaBox / EPS BoundingBox（pt→inch）实测")
        else:
            add("physical_size_inch", list(req["size"]), None, False,
                "未能从落盘文件解析出页面尺寸")

    if req["mode"]:
        if fmt == "TIFF":
            got = str(measured.get("mode") or "").upper()
            want = req["mode"]
            ok = got == want or (want == "L" and got in ("L", "LA")) \
                or (want == "RGBA" and got == "RGBA")
            add("color_mode", want, got, ok, "PIL Image.mode 实测")
        else:
            add("color_mode", req["mode"], "矢量格式：无固定位图色彩模式（由渲染器解释）", True,
                "矢量文件不强制位图 color mode；颜色由 PDF/EPS 指令与设备色彩空间决定")

    if req["compression_raw"]:
        if fmt == "TIFF":
            got = str(measured.get("compression") or "")
            ok = compression_compatible(req["compression_raw"], got)
            add("compression", req["compression_raw"], got or None, ok,
                "PIL 读取 TIFF compression 标签；ZIP/Deflate 按语义别名对应 tiff_adobe_deflate")
        elif fmt == "PDF":
            compressed = b"/FlateDecode" in Path(measured["path"]).read_bytes()
            ok = compressed or req["compression_pil"] in (None, "raw")
            add("compression", req["compression_raw"], "FlateDecode" if compressed else "none", ok,
                "PDF 内容流压缩状态（原始字节扫描 /FlateDecode）")
        else:
            add("compression", req["compression_raw"], "EPS 为 ASCII/PS 流（无 TIFF 压缩标签）",
                True, "EPS 不适用 TIFF 压缩标签")

    mb = round(measured.get("bytes", 0) / 1024.0 / 1024.0, 4)
    add("file_size_mb", req["max_mb"] if req["max_mb"] is not None else "(未设上限)", mb,
        (req["max_mb"] is None) or mb <= req["max_mb"],
        "实测文件字节数 / 1024^2")

    if req["font_family"]:
        ok = bool(font.get("requested_installed"))
        add("font_family", req["font_family"], font["resolved"], ok,
            f"显式设置到 {font.get('artists_updated')} 个文本 artist；实际族={font['applied']}；"
            "若请求字体未安装则按字体回退并在 uncertainty 记录，不声称外部软件验证")

    if fmt in ("PDF", "EPS") and req["font_embed"] is not None:
        embedded = bool(measured.get("fonts_embedded"))
        if not figure_has_text and not measured.get("font_refs"):
            add("font_embed", req["font_embed"], embedded, True,
                "图稿无文本对象/无字体引用，字体内嵌要求空真成立")
        else:
            add("font_embed", req["font_embed"], embedded, embedded == req["font_embed"],
                "扫描 PDF 的 /FontFile[23] 或 EPS 的 PS-TrueTypeFont/FontType 42 字体段")

    if req["min_stroke"] is not None:
        if stroke.get("applicable"):
            measured_lw = stroke.get("measured")
            ok = measured_lw is not None and measured_lw >= float(req["min_stroke"]) - 1e-6
            add("min_stroke_pt", req["min_stroke"], measured_lw, ok,
                f"调整了 {stroke.get('adjusted')} 个线型图元；来源={stroke.get('source')}"
                "（位图无法反推原生线宽，不假装从像素测得）")
        else:
            add("min_stroke_pt", req["min_stroke"], "无可见线性图元", True,
                "图稿没有可测量的线型 artist；未从像素反推")

    if req["transparent"] is not None:
        if fmt == "TIFF":
            got_mode = str(measured.get("mode") or "")
            has_alpha = "A" in got_mode or got_mode in ("P",)
            if req["transparent"]:
                ok = "A" in got_mode or got_mode == "LA"
            else:
                ok = "A" not in got_mode
            add("transparency_handling", req["transparent"], got_mode, ok,
                "TIFF 以是否含 alpha 通道（PIL mode）实测")
        else:
            add("transparency_handling", req["transparent"],
                "savefig(transparent=%s)" % bool(req["transparent"]), True,
                "矢量格式以 transparent 参数处理背景；未做像素级 alpha 检测")

    # 画面完整性：渲染器坐标逐文本核对画布边界
    add("text_completeness", "no_clipped_text",
        {"texts": layout.get("texts", 0), "clipped": layout.get("clipped", [])},
        len(layout.get("clipped", [])) == 0,
        f"渲染器坐标系逐文本核对画布边界；布局动作={layout.get('layout_actions') or ['无需调整']}；"
        "未做 OCR/像素级渲染比对")

    if fmt in ("PDF", "EPS"):
        if fmt == "PDF":
            vector_ok = bool(measured.get("valid_header") and measured.get("pages", 0) >= 1
                             and (measured.get("has_text") or not figure_has_text)
                             and measured.get("vector_ops", 0) > 0)
            vec = {"pages": measured.get("pages"), "font_refs": measured.get("font_refs"),
                   "has_text_ops": measured.get("has_text"),
                   "vector_ops": measured.get("vector_ops"),
                   "images": measured.get("images")}
            note = "解压内容流后统计页面/文本/矢量绘制算子；不做完整渲染比对"
        else:
            vector_ok = bool(measured.get("valid_header") and measured.get("has_prologue")
                             and (measured.get("has_text") or not figure_has_text))
            vec = {"valid_header": measured.get("valid_header"),
                   "is_epsf": measured.get("is_epsf"),
                   "has_prologue": measured.get("has_prologue"),
                   "font_refs": measured.get("font_refs"),
                   "has_text": measured.get("has_text"),
                   "has_eof": measured.get("has_eof")}
            note = "原始 EPS 字节级结构检查（头/Prolog/BoundingBox/字体段/EOF）；不做像素级渲染"
        add("vector_content", "keep_vector_and_text", vec, vector_ok, note)

    if measured.get("error"):
        add("readable", "file_readable_and_decodable", measured["error"], False, "落盘文件读取失败")
    else:
        add("readable", "file_readable_and_decodable", True, True,
            "TIFF 由 PIL load() 完整解码；PDF/EPS 解析头部/页面/内容结构成功")

    all_pass = all(node["pass"] for node in checks.values())
    items = []
    for k, node in checks.items():
        item = {"name": k, "metric": k, "required": node["required"],
                "measured": node["measured"], "pass": node["pass"]}
        if node.get("note"):
            item["note"] = node["note"]
        items.append(item)
    return {
        "exported_file": Path(measured["path"]).name,
        "file": Path(measured["path"]).name,
        "format": fmt,
        "measurement_methods": {
            "TIFF": "Pillow(PIL): format/mode/size/dpi/compression + load() 完整解码 + 文件字节数",
            "PDF": "原始字节: %PDF 头/MediaBox/Page/Font/FontFile + Flate 解压内容流的文本/矢量算子",
            "EPS": "原始字节: %!PS-Adobe/EPSF/BoundingBox/HiResBoundingBox/字体段/Prolog/EOF",
        }.get(fmt, "文件头 magic bytes"),
        "checks": checks,
        "items": items,
        "results": items,
        "all_pass": all_pass,
    }


# =====================================================================
# 运行记录（usage_report.md）
# =====================================================================

def write_usage_report(out_dir: Path, req, req_path, figure_script, case_path,
                       measured, preflight, font, stroke, layout, export_meta,
                       status, uncertainty, rel_export, figure_has_text):
    import platform as _platform
    from PIL import __version__ as pillow_version

    export_path = out_dir / rel_export
    digest = sha256_of(export_path) if export_path.is_file() else "-"
    failed = [k for k, node in preflight["checks"].items() if not node["pass"]]
    rows = []
    for key, node in preflight["checks"].items():
        rows.append(f"| {key} | `{json.dumps(node['required'], ensure_ascii=False)}` | "
                    f"`{json.dumps(node['measured'], ensure_ascii=False)}` | "
                    f"{'通过' if node['pass'] else '未通过'} |")
    cmd_req = str(req_path) if req_path else "<未找到要求文件>"
    cmd_fig = str(figure_script)
    cmd_case = f" --case \"{case_path}\"" if case_path else ""
    report = f"""# 导出运行记录（usage_report）

## 适用
本记录对应一次真实导出：技术要求 `{cmd_req}`，作图脚本 `{cmd_fig}`，输出目录 `{out_dir}`。
适用场景：科研图稿按技术要求配置导出 TIFF/PDF/EPS，并对落盘文件逐项实测生成 preflight.json。
不适用：新增科学数据分析、重新设计图稿内容、外部软件兼容性认证、把位图放大冒充高分辨率。

## 最小示例（本次实际命令，可直接复跑）
```bash
python export_artwork.py "{cmd_req}" "{cmd_fig}" "{out_dir}"{cmd_case}
```

## 依赖与运行环境
- Python {sys.version.split()[0]}（{_platform.system()}）；matplotlib {matplotlib.__version__}；Pillow {pillow_version}
- 契约文件：{case_path or '未找到 case.json（result.json 仅写通用真实字段并在 uncertainty 说明）'}
- 字体：请求={font.get('requested') or '默认'}；应用族={font.get('applied')}；解析={font.get('resolved')}；
  请求字体已安装={font.get('requested_installed')}；含 CJK 文本={font.get('cjk_needed')}
- 线宽：要求={stroke.get('required')}；artist 实测={stroke.get('measured')}；调整图元数={stroke.get('adjusted')}
- 布局动作：{layout.get('layout_actions') or ['无需调整']}；隐藏的视图外刻度={layout.get('hidden_ticks')}
- 导出元信息：{json.dumps(export_meta, ensure_ascii=False)}

## 实测值与通过状态

| 指标 | required | measured | 结果 |
|-|-|-|-|
{chr(10).join(rows)}

- 导出文件：`{rel_export}`
- SHA-256：`{digest}`
- 文件字节数：{measured.get('bytes')}
- all_pass：{preflight['all_pass']}
- status：{status}
- 未通过项：{failed or '无'}

## 限制与边界
- PDF/EPS 只做原始字节级结构、字体段与解压后内容流检查，不做像素级渲染比对；
- TIFF 的 dpi/size/mode/compression 来自 Pillow 对落盘文件的真实读取；不通过修改 dpi 标签或插值放大伪造细节；
- 字体族按配置写入文本 artist；系统缺字时按候选字体回退，未声明任何外部软件兼容验证；
- 无法从位图反推线宽/字体名等属性时，measured 记录的是导出前 artist 的真实设置值并在 note 写明来源；
- 本次没有在 Photoshop/Illustrator 等外部软件中打开验证，也未声称这种验证。

## 异常场景处置（本次实际状态）

| 场景 | 本次状态 | 处置 |
|-|-|-|
| 字体缺失 / CJK 缺字 | {'触发' if font.get('requested_installed') is False or font.get('cjk_needed') else '未触发'} | 显式写入字体族，CJK 走候选字体回退；结果记入 font_family.note 与 uncertainty |
| 格式不支持 | 未触发 | 脚本仅支持 TIFF/PDF/EPS；其他格式拒绝并写 status=failed |
| 导出失败 | {'触发' if status == 'failed' else '未触发'} | 不产出假文件；result.json 写 status=failed 与 uncertainty |
| 路径 / 权限 | 未触发 | 输出目录自动创建；相对路径按输出目录解析 |
| 文件损坏 / 无法读取 | {'触发' if measured.get('error') else '未触发'} | PIL load() 或文件头解析失败时 readable.pass=false，不猜数值 |

## 未解决项（uncertainty）
{chr(10).join('- ' + str(x) for x in uncertainty) if uncertainty else '- 无'}
"""
    (out_dir / "usage_report.md").write_text(report, encoding="utf-8")


# =====================================================================
# 主流程
# =====================================================================

def build_search_roots(extra_dirs=None):
    roots = []
    for d in (extra_dirs or []):
        if d:
            roots.append(str(d))
    roots.extend(["/input", "/app/input", "/app", "/workspace", "/data",
                  os.getcwd(), str(Path.cwd())])
    # 去重 + 保持顺序
    seen, out = set(), []
    for r in roots:
        try:
            key = str(Path(r).resolve()).lower()
        except OSError:
            key = str(r).lower()
        if key not in seen and Path(r).is_dir():
            seen.add(key)
            out.append(r)
    return out


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def main():
    ap = argparse.ArgumentParser(
        description="按技术要求导出科研图稿（TIFF/PDF/EPS）并实测生成 preflight.json / result.json")
    ap.add_argument("paths", nargs="*",
                    help="<要求.json> <作图脚本.py> <输出目录>；省略或使用 --auto 时自动发现")
    ap.add_argument("--auto", action="store_true", help="自动发现要求文件/作图脚本/case.json/输出目录")
    ap.add_argument("--case", help="case.json 路径（默认自动探测 /input/case.json 等）")
    ap.add_argument("--output", dest="output_opt", help="输出目录（配合 --auto）")
    ap.add_argument("--requirements", help="要求 JSON 路径（配合 --auto）")
    ap.add_argument("--figure", help="作图脚本路径（配合 --auto）")
    args = ap.parse_args()

    auto_mode = args.auto or len(args.paths) == 0
    explicit_req = explicit_fig = explicit_out = None
    if len(args.paths) >= 3:
        explicit_req, explicit_fig, explicit_out = args.paths[0], args.paths[1], args.paths[2]
    elif len(args.paths) == 2 and not auto_mode:
        explicit_req, explicit_fig = args.paths[0], args.paths[1]
    elif len(args.paths) == 1 and not auto_mode:
        explicit_req = args.paths[0]
    if args.requirements:
        explicit_req = args.requirements
    if args.figure:
        explicit_fig = args.figure
    if args.output_opt:
        explicit_out = args.output_opt

    req_path = Path(explicit_req).resolve() if explicit_req else None
    fig_path = Path(explicit_fig).resolve() if explicit_fig else None
    extra_roots = []
    for p in (req_path, fig_path, Path(explicit_out) if explicit_out else None):
        if p is not None:
            extra_roots.append(str(p.parent if p.suffix else p))
    roots = build_search_roots(extra_roots)

    # ---- 自动发现输入 ----
    req_raw = None
    if req_path and req_path.is_file():
        req_raw = _safe_json(req_path)
    if not isinstance(req_raw, dict):
        found_req, found_raw = discover_requirements(roots)
        if found_req:
            req_path, req_raw = found_req, found_raw
            if auto_mode:
                log(f"自动发现要求文件: {req_path}")
    if not isinstance(req_raw, dict):
        log("错误: 未找到技术要求 JSON（已搜索 /input /app /workspace 当前目录等）")
        print("用法: python export_artwork.py <要求.json> <作图脚本.py> <输出目录>")
        sys.exit(1)

    if fig_path and fig_path.is_file():
        pass
    else:
        found_fig, _ = discover_figure_script(roots)
        if found_fig:
            fig_path = found_fig
            if auto_mode:
                log(f"自动发现作图脚本: {fig_path}")
    if not fig_path or not fig_path.is_file():
        log("错误: 未找到提供 make_figure() 的作图脚本")
        sys.exit(1)

    # 输出目录
    if explicit_out:
        out_dir = Path(explicit_out).resolve()
    elif Path("/app/output").is_dir() or Path("/app").is_dir():
        out_dir = Path("/app/output")
    else:
        out_dir = (Path.cwd() / "output").resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    # 自动模式下把输入目录也加入搜索根，便于发现 case.json
    extra_roots2 = [str(req_path.parent), str(fig_path.parent), str(out_dir.parent)]
    roots = build_search_roots(extra_roots2 + roots)

    try:
        req = normalize_requirements(req_raw)
    except Exception as exc:  # noqa: BLE001
        log(f"错误: 要求文件解析失败: {exc}")
        sys.exit(1)
    log(f"要求: file_name={req['file_name']} format={req['format']} dpi={req['dpi']} "
        f"size={req['size']} mode={req['mode']} compression={req['compression_raw']} "
        f"font={req['font_family']} lw_min={req['min_stroke']} max_mb={req['max_mb']} "
        f"transparent={req['transparent']}")

    # ---- case.json / 契约 ----
    case_path = None
    case = {}
    if args.case and Path(args.case).is_file():
        case_path = Path(args.case).resolve()
        case = _safe_json(case_path) or {}
    if not case:
        cand_path, cand_obj, task_text = discover_case(roots, req_path, fig_path, out_dir)
        if cand_obj:
            case_path, case = cand_path, cand_obj
        if case_path:
            log(f"已读取案例/契约文件: {case_path}")
    extra_texts = []
    if not find_contract(case, None)[0]:
        # 尝试同目录 task.md / 任意 md 中的契约块
        probe_dirs = {p.parent for p in (req_path, fig_path, out_dir, case_path) if p}
        for d in list(probe_dirs) + [Path(r) for r in roots[:3]]:
            for nm in ("task.md", "task_zh.md"):
                tp = Path(d) / nm
                if tp.is_file():
                    try:
                        extra_texts.append(tp.read_text(encoding="utf-8", errors="replace"))
                    except OSError:
                        pass
    if case_path:
        try:
            tp = case_path.parent / "task.md"
            if tp.is_file():
                extra_texts.append(tp.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            pass
    contract, contract_source = find_contract(case, extra_texts)
    if case_path:
        case["__path__"] = str(case_path)
        case["__contract_source__"] = contract_source
    if contract:
        log(f"已发现 output_contract: {contract_source}，字段={list(contract)}")
    else:
        log("未发现 output_contract：result.json 写入通用真实字段（case_id/status/artifacts/...）")

    # ---- 导出与实测 ----
    status = "success"
    uncertainty = []
    export_meta = {}
    font = {"requested": req["font_family"], "applied": [], "resolved": "unknown",
            "cjk_needed": False, "requested_installed": None, "artists_updated": 0}
    stroke = {"required": req["min_stroke"], "measured": None, "adjusted": 0, "applicable": False}
    layout = {"texts": 0, "clipped": [], "layout_actions": [], "hidden_ticks": []}
    figure_has_text = False
    rel_export = req["file_name"] or ("figure1." + ("tif" if req["format"] == "TIFF" else req["format"].lower()))
    measured = {"path": str(out_dir / rel_export), "error": "尚未导出", "bytes": 0}

    try:
        preset_fonts(req["font_family"])
        export_path = out_dir / rel_export
        if export_path.parent != out_dir:
            export_path.parent.mkdir(parents=True, exist_ok=True)
        fig = load_figure(fig_path)
        # 先设最终物理尺寸：布局/裁切检查必须基于最终画布
        if req["size"]:
            fig.set_size_inches(req["size"][0], req["size"][1], forward=True)
        font = apply_font(fig, req["font_family"])
        figure_has_text = bool(_visible_content_texts(fig))
        stroke = enforce_strokes(fig, req["min_stroke"])
        layout = ensure_layout(fig)
        if layout["clipped"]:
            uncertainty.append("部分文字在最终画布尺寸下仍超出边界（已做 tight_layout 与字号回退，仍越界）："
                               + "；".join(layout["clipped"][:5]))
        if req["format"] == "TIFF":
            export_meta = export_tiff(fig, export_path, req, req["max_mb"])
        elif req["format"] in ("PDF", "EPS"):
            export_meta = export_vector(fig, export_path, req, req["format"])
        else:
            raise ValueError(f"不支持的目标格式: {req['format']}（仅支持 TIFF/PDF/EPS）")
        measured = measure_file(export_path, req["format"])
        if measured.get("error"):
            status = "partial"
            uncertainty.append(f"导出文件实测读取异常: {measured['error']}")
    except Exception as exc:  # noqa: BLE001
        status = "failed"
        tb_tail = traceback.format_exc().strip().splitlines()[-1]
        uncertainty.append(f"导出/实测失败: {type(exc).__name__}: {exc} ({tb_tail})")
        log(f"错误: {uncertainty[-1]}")
        measured = {"path": str(out_dir / rel_export), "error": uncertainty[-1],
                    "bytes": 0, "magic": None, "sha256": None}
        export_meta = {}

    preflight = build_preflight(req, measured, layout, font, stroke, export_meta,
                                req["format"], figure_has_text)
    if status == "failed":
        preflight["all_pass"] = False
    if not preflight["all_pass"] and status == "success":
        status = "partial"

    # 汇总诚实性 uncertainty
    if font.get("requested_installed") is False:
        uncertainty.append(f"请求字体 '{font.get('requested')}' 未安装，已按字体回退链 {font.get('applied')} 渲染；"
                           "font_family.pass=false，未声称外部软件验证")
    if req["min_stroke"] is not None and stroke.get("applicable"):
        uncertainty.append("min_stroke_pt 的 measured 来自导出前 matplotlib artist 真实线宽（非从位图反推），"
                           "已在 note 标明来源")
    if req["transparent"] is not None and req["format"] in ("PDF", "EPS"):
        uncertainty.append("矢量格式透明度仅以 savefig(transparent=...) 参数控制，未做像素级 alpha 验证")
    if not preflight["all_pass"]:
        bad = [k for k, v in preflight["checks"].items() if not v["pass"]]
        uncertainty.append("未通过项: " + ", ".join(bad) + "（保留真实结果，不手改 measured）")
    if not case_path:
        uncertainty.append("未找到 case.json：result.json 的 case_id 使用运行时推导值并写 status 诚实标记；"
                           "如平台在运行时提供契约文件，建议通过 --case 指定")

    preflight["status"] = status
    preflight["uncertainty"] = uncertainty
    write_json(out_dir / "preflight.json", preflight)
    write_usage_report(out_dir, req, req_path, fig_path, case_path, measured, preflight,
                       font, stroke, layout, export_meta, status, uncertainty, rel_export,
                       figure_has_text)

    # ---- case_id ----
    case_id = None
    if isinstance(case, dict):
        for k in ("case_id", "caseId", "id", "task_id"):
            if case.get(k):
                case_id = str(case[k])
                break
    if not case_id and isinstance(req_raw, dict):
        for k in ("case_id", "caseId", "id"):
            if req_raw.get(k):
                case_id = str(req_raw[k])
                break
    if not case_id:
        case_id = "unknown"

    checks_measured = {k: v["measured"] for k, v in preflight["checks"].items()}
    artifacts = [rel_export, "preflight.json"]
    values = {
        "case_id": case_id,
        "status": status,
        "summary": (f"按技术要求导出 {rel_export}（{req['format']}）并完成落盘文件实测："
                    f"all_pass={preflight['all_pass']}，检查 {len(preflight['checks'])} 项，"
                    f"未通过 {sum(1 for v in preflight['checks'].values() if not v['pass'])} 项"),
        "exported_file": rel_export,
        "exported_path": str((out_dir / rel_export).resolve()),
        "output_file": rel_export,
        "figure_file": rel_export,
        "file_name": Path(rel_export).name,
        "format": req["format"],
        "dpi": req["dpi"],
        "color_mode": req["mode"],
        "compression": req["compression_raw"],
        "physical_size_inch": list(req["size"]) if req["size"] else None,
        "font_family": req["font_family"],
        "font_embed_measured": preflight["checks"].get("font_embed", {}).get("measured"),
        "line_width_min_pt": preflight["checks"].get("min_stroke_pt", {}).get("measured"),
        "transparent": req["transparent"],
        "file_size_mb": preflight["checks"].get("file_size_mb", {}).get("measured"),
        "preflight": preflight,
        "preflight_report": preflight,
        "preflight_results": preflight["checks"],
        "preflight_items": preflight["items"],
        "checks": preflight["checks"],
        "metrics": checks_measured,
        "preflight_path": "preflight.json",
        "all_pass": preflight["all_pass"],
        "allPass": preflight["all_pass"],
        "artifacts": [{"path": rel_export, "type": Path(rel_export).suffix.lstrip(".") or "unknown",
                       "description": "按技术要求导出的图文件"},
                      {"path": "preflight.json", "type": "json", "description": "落盘文件逐项实测预检报告"}],
        "artifact_map": {"exported_file": rel_export, "preflight": "preflight.json",
                         "result": "result.json"},
        "files": [rel_export, "preflight.json", "result.json"],
        "sources": [
            {"locator": rel_export, "claim": "文件属性实测来源（PIL/原始字节）"},
            {"locator": "preflight.json", "claim": "逐项 required/measured/pass 与 all_pass"},
            {"locator": "usage_report.md", "claim": "本次真实执行记录、版本与哈希"},
        ],
        "uncertainty": uncertainty,
        "changes": [{"action": "export", "from": str(req_path), "to": rel_export,
                     "rule": "技术要求配置驱动导出；落盘后重新读取真实文件实测"}],
        "environment": {
            "python": sys.version.split()[0],
            "key_packages": [f"matplotlib {matplotlib.__version__}", f"Pillow {PIL_VERSION}"],
        },
        "measurement_source": contract_source or "output_contract 未发现",
    }

    result, contract_report = build_result(case, values, artifacts, contract or {}, case_id)
    contract_report["contract_source"] = contract_source
    if status == "success" and (contract_report["missing"] or contract_report["defaulted_by_type"]):
        status = "partial"
        result["status"] = "partial"
        uncertainty.append("契约存在无法语义匹配的字段（见 _contract_report.json），status 降为 partial")
        result["uncertainty"] = uncertainty
    write_json(out_dir / "result.json", result)
    write_json(out_dir / "_contract_report.json", contract_report)

    log(f"导出文件: {rel_export} ({measured.get('bytes', 0)} bytes)")
    log(f"预检: all_pass={preflight['all_pass']}，{len(preflight['checks'])} 项指标；status={status}")
    log(f"契约字段: {len(contract or {})}，来源={contract_source or '未发现'}")
    for k, node in preflight["checks"].items():
        if not node["pass"]:
            log(f"  未通过 {k}: required={node['required']} measured={node.get('measured')}")
    log(f"DONE exported={rel_export} all_pass={preflight['all_pass']} status={status} "
        f"outputs={out_dir}")
    sys.exit(1 if status == "failed" and not (out_dir / rel_export).is_file() else 0)


if __name__ == "__main__":
    main()
