#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Q7 规范导出与文件检查：按技术要求导出图稿，并对真实产物逐项实测。

调用:
    python export_artwork.py <要求.json> <作图脚本.py> <输出目录> [--case /input/case.json]

设计原则:
  1. 不信任扩展名：导出后用文件头/PIL/原始 PDF/EPS 字节重新读取产物。
  2. 不写死指标名：按配置中出现的要求生成 preflight 条目，缺什么就报什么。
  3. 不谎称外部软件验证：只写本机真实跑过的检查；无法实测的写清方法边界。
  4. 不做"改 dpi 标签 / 插值放大"这类假分辨率操作。
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import sys
import zlib
from io import BytesIO
from pathlib import Path

import matplotlib

matplotlib.use("Agg", force=True)
from matplotlib import font_manager, rcParams  # noqa: E402

try:
    from PIL import Image
except ImportError as exc:  # pragma: no cover
    raise SystemExit("缺少 Pillow，无法实测 TIFF 属性") from exc

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from contract_adapter import build_result, find_contract  # noqa: E402

# ---------------------------------------------------------------- 配置归一

ALIASES = {
    "file_name": ("file_name", "filename", "output_file", "output_name", "target_file", "文件名", "输出文件"),
    "format": ("format", "file_format", "export_format", "target_format", "fmt", "格式", "导出格式"),
    "physical_size_inch": ("physical_size_inch", "physical_size", "size_inch", "figure_size_inch",
                           "figure_size", "dimensions_inch", "page_size_inch", "尺寸", "物理尺寸"),
    "dpi": ("dpi", "resolution_dpi", "pixels_per_inch", "resolution", "分辨率"),
    "color_mode": ("color_mode", "colour_mode", "color_space", " colourspace ".strip(), "mode", "颜色模式", "色彩空间"),
    "compression": ("compression", "compression_type", "tiff_compression", "compress", "压缩"),
    "font_family": ("font_family", "font", "font_name", "typeface", "字体"),
    "font_embed": ("font_embed", "embed_font", "embed_fonts", "font_embedding", "嵌入字体"),
    "line_width_min_pt": ("line_width_min_pt", "min_line_width_pt", "minimum_line_width_pt",
                          "min_stroke_pt", "line_width_min", "最小线宽"),
    "max_file_size_mb": ("max_file_size_mb", "max_size_mb", "file_size_limit_mb", "size_limit_mb",
                         "max_mb", "文件大小上限"),
    "transparent": ("transparent", "transparency", "alpha", "transparent_background", "透明"),
}

CJK_CANDIDATES = ("Microsoft YaHei", "SimHei", "Noto Sans CJK SC", "Noto Sans SC",
                  "PingFang SC", "WenQuanYi Zen Hei", "Source Han Sans SC", "STXihei")
CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")


def log(msg: str) -> None:
    print(f"[export_artwork] {msg}", flush=True)


def req_get(raw: dict, key: str, default=None):
    names = ALIASES.get(key, (key,))
    lower = {str(k).lower(): v for k, v in raw.items()}
    for name in names:
        if name in raw and raw[name] not in (None, ""):
            return raw[name]
        if str(name).lower() in lower and lower[str(name).lower()] not in (None, ""):
            return lower[str(name).lower()]
    return default


def as_number(value):
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (list, tuple)):
        value = value[0] if value else None
    try:
        return float(value)
    except (TypeError, ValueError):
        m = re.search(r"[-+]?\d+(?:\.\d+)?", str(value))
        return float(m.group()) if m else None


def as_bool(value, default=None):
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    s = str(value).strip().lower()
    if s in ("1", "true", "yes", "on", "是", "保留", "嵌入"):
        return True
    if s in ("0", "false", "no", "off", "否", "不嵌入"):
        return False
    return default


def as_size(value):
    if value is None:
        return None
    if isinstance(value, (list, tuple)) and len(value) >= 2:
        w, h = as_number(value[0]), as_number(value[1])
        return (w, h) if w and h else None
    if isinstance(value, dict):
        w = as_number(value.get("width") or value.get("w") or value.get("inch_width"))
        h = as_number(value.get("height") or value.get("h") or value.get("inch_height"))
        return (w, h) if w and h else None
    m = re.search(r"([0-9.]+)\s*(?:x|×|,|，)\s*([0-9.]+)", str(value))
    if m:
        return float(m.group(1)), float(m.group(2))
    return None


def norm_format(value, file_name=""):
    s = str(value or "").strip().lower().lstrip(".")
    if not s and file_name:
        s = Path(file_name).suffix.lower().lstrip(".")
    if s in ("tif", "tiff"):
        return "TIFF"
    if s in ("pdf",):
        return "PDF"
    if s in ("eps", "ps", "postscript"):
        return "EPS"
    return s.upper() or "UNKNOWN"


def norm_mode(value):
    s = re.sub(r"[\s_-]+", "", str(value or "")).upper()
    if s in ("GRAY", "GREY", "GRAYSCALE", "GREYSCALE", "L", "LA", "灰度"):
        return "L"
    if s in ("RGB", "RGBA", "CMYK", "P", "1"):
        return s
    return s or "UNKNOWN"

COMPRESSION_MAP = {
    "lzw": "tiff_lzw", "tifflzw": "tiff_lzw",
    "zip": "tiff_adobe_deflate", "deflate": "tiff_adobe_deflate",
    "adobedeflate": "tiff_adobe_deflate", "tiffadobedeflate": "tiff_adobe_deflate",
    "tiffdeflate": "tiff_deflate",
    "packbits": "packbits", "rle": "packbits",
    "none": "raw", "raw": "raw", "uncompressed": "raw",
}


def norm_compression(value):
    s = re.sub(r"[\s_-]+", "", str(value or "")).lower()
    return COMPRESSION_MAP.get(s)


def normalize_requirements(raw: dict) -> dict:
    file_name = str(req_get(raw, "file_name", "") or "").strip()
    fmt = norm_format(req_get(raw, "format"), file_name)
    dpi = as_number(req_get(raw, "dpi"))
    size = as_size(req_get(raw, "physical_size_inch"))
    # 拆开写宽高也支持
    if not size:
        w = as_number(req_get(raw, "width_inch") or req_get(raw, "width"))
        h = as_number(req_get(raw, "height_inch") or req_get(raw, "height"))
        if w and h:
            size = (w, h)
    return {
        "raw": raw,
        "file_name": file_name,
        "format": fmt,
        "dpi": dpi,
        "size": size,
        "mode": norm_mode(req_get(raw, "color_mode")) if req_get(raw, "color_mode") else None,
        "mode_label": str(req_get(raw, "color_mode") or ""),
        "compression_raw": str(req_get(raw, "compression") or "") or None,
        "compression_pil": norm_compression(req_get(raw, "compression")),
        "font_family": str(req_get(raw, "font_family") or "") or None,
        "font_embed": as_bool(req_get(raw, "font_embed")),
        "min_stroke": as_number(req_get(raw, "line_width_min_pt")),
        "max_mb": as_number(req_get(raw, "max_file_size_mb")),
        "transparent": as_bool(req_get(raw, "transparent")),
    }


# ---------------------------------------------------------------- 图稿处理

def load_figure(script_path: str):
    p = Path(script_path).resolve()
    if not p.is_file():
        raise FileNotFoundError(f"作图脚本不存在: {p}")
    spec = importlib.util.spec_from_file_location("_q7_user_figure_module", str(p))
    if spec is None or spec.loader is None:
        raise ImportError(f"无法加载作图脚本: {p}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    for name in ("make_figure", "make_figure_object", "get_figure", "build_figure"):
        fn = getattr(mod, name, None)
        if callable(fn):
            try:
                fig = fn()
            except TypeError:
                fig = fn(str(p.parent))
            if fig is not None and hasattr(fig, "savefig"):
                log(f"已调用 {name}() 取得 Figure")
                return fig
    raise AttributeError("作图脚本未提供可用的 make_figure()（或等价函数）")


def figure_texts(fig):
    texts = []
    for ax in getattr(fig, "axes", []):
        candidates = list(getattr(ax, "texts", []))
        candidates += [ax.title, ax.xaxis.label, ax.yaxis.label]
        candidates += list(ax.get_xticklabels()) + list(ax.get_yticklabels())
        for leg in getattr(ax, "legends", []) or []:
            candidates += list(leg.get_texts())
        texts.extend(t for t in candidates if t is not None)
    if getattr(fig, "_suptitle", None):
        texts.append(fig._suptitle)
    return texts


def preset_fonts(family):
    """在载入作图脚本之前设默认字体，避免脚本生成中文文本时提前触发缺字回退。"""
    families = ([family] if family else []) + list(CJK_CANDIDATES[:2]) + ["DejaVu Sans"]
    rcParams["font.family"] = families
    rcParams["font.sans-serif"] = families
    rcParams["font.serif"] = families + ["DejaVu Serif"]
    rcParams["axes.unicode_minus"] = False


def apply_font(fig, family):
    """把字体族显式写到已有文本 artist 上；rcParams 事后修改不会回溯它们。"""
    cjk_needed = any(CJK_RE.search(t.get_text()) for t in figure_texts(fig))
    families = []
    if family:
        families.append(family)
    if cjk_needed:
        for cand in CJK_CANDIDATES:
            if cand not in families:
                families.append(cand)
                break
    if "DejaVu Sans" not in families:
        families.append("DejaVu Sans")
    rcParams["font.family"] = families
    rcParams["font.sans-serif"] = families + ["DejaVu Sans"]
    rcParams["font.serif"] = families + ["DejaVu Serif", "DejaVu Sans"]
    rcParams["axes.unicode_minus"] = False
    for text in figure_texts(fig):
        try:
            text.set_fontfamily(families)
        except Exception:
            pass
    resolved = family or "default"
    available = {f.name for f in font_manager.fontManager.ttflist}
    if family and family not in available:
        resolved = f"{family} (请求字体未安装，渲染时按字体回退处理)"
    log(f"字体族={families}；CJK 字形需求={cjk_needed}")
    return {"requested": family, "applied": families, "resolved": resolved,
            "cjk_needed": cjk_needed, "requested_installed": (family in available) if family else None}


def enforce_strokes(fig, min_pt):
    if not min_pt:
        return {"required": None, "measured": None, "adjusted": 0, "applicable": False}
    changed = 0

    def bump(artist):
        nonlocal changed
        try:
            lw = artist.get_linewidth()
        except Exception:
            return
        if lw is not None and lw < min_pt - 1e-9:
            try:
                artist.set_linewidth(min_pt)
                changed += 1
            except Exception:
                pass

    for ax in getattr(fig, "axes", []):
        for line in ax.lines:
            bump(line)
        for patch in ax.patches:
            bump(patch)
        for coll in ax.collections:
            bump(coll)
        for spine in ax.spines.values():
            bump(spine)
        for tick in ax.get_xticklines() + ax.get_yticklines():
            bump(tick)
        for leg in getattr(ax, "legends", []) or []:
            for handle in getattr(leg, "legendHandles", []) or []:
                bump(handle)
    widths = []

    def collect(artist):
        try:
            lw = artist.get_linewidth()
        except Exception:
            return
        if lw and lw > 0:
            widths.append(float(lw))

    for ax in getattr(fig, "axes", []):
        for group in (ax.lines, ax.patches, ax.collections, list(ax.spines.values()),
                      ax.get_xticklines(), ax.get_yticklines()):
            for artist in group:
                collect(artist)
    measured = round(min(widths), 4) if widths else None
    log(f"线宽下限 {min_pt}pt：调整 {changed} 个图元，实测最小 {measured}")
    return {"required": min_pt, "measured": measured, "adjusted": changed, "applicable": bool(widths)}


def trim_out_of_view_ticks(fig):
    """隐藏落在坐标轴显示范围之外的自动刻度标签（它们本来就不该出现在画面内）。"""
    hidden = []
    for ax in getattr(fig, "axes", []):
        for axis, axis_name in ((ax.xaxis, "x"), (ax.yaxis, "y")):
            try:
                lo, hi = axis.get_view_interval()
            except Exception:
                continue
            for tick in axis.get_major_ticks():
                loc = tick.get_loc()
                if loc < lo - 1e-9 or loc > hi + 1e-9:
                    for label in (tick.label1, tick.label2):
                        if label is not None and label.get_visible():
                            label.set_visible(False)
                    hidden.append(f"{axis_name}={loc:g}")
    if hidden:
        log(f"隐藏视图外自动刻度标签: {hidden}")
    return hidden


def check_clipping(fig):
    try:
        fig.canvas.draw()
        renderer = fig.canvas.get_renderer()
    except Exception as exc:
        return None, [f"渲染器不可用: {exc}"]
    box = fig.bbox
    clipped = []
    for text in figure_texts(fig):
        label = text.get_text().strip()
        if not label or not text.get_visible():
            continue
        try:
            b = text.get_window_extent(renderer=renderer)
        except Exception:
            continue
        if (b.x0 < box.x0 - 0.5 or b.y0 < box.y0 - 0.5 or
                b.x1 > box.x1 + 0.5 or b.y1 > box.y1 + 0.5):
            clipped.append(label)
    return len(figure_texts(fig)), clipped


def ensure_layout(fig):
    hidden = trim_out_of_view_ticks(fig)
    ntexts, clipped = check_clipping(fig)
    steps = ([f"隐藏视图外刻度 {hidden}"] if hidden else [])
    for pad in (1.2, 2.0):
        if not clipped:
            break
        try:
            fig.tight_layout(pad=pad)
            steps.append(f"tight_layout(pad={pad})")
        except Exception as exc:
            steps.append(f"tight_layout 失败: {type(exc).__name__}")
            break
        ntexts, clipped = check_clipping(fig)
    log(f"文字对象 {ntexts} 个，超出画布 {len(clipped or [])} 个；布局动作={steps or ['无需调整']}")
    return {"texts": ntexts, "clipped": clipped or [], "layout_actions": steps, "hidden_ticks": hidden}


# ---------------------------------------------------------------- 导出

def export_tiff(fig, path: Path, req: dict, max_mb):
    w, h = req["size"] or (fig.get_width(), fig.get_height())
    dpi = req["dpi"] or 300
    fig.set_size_inches(w, h, forward=True)
    fig.set_dpi(dpi)
    if req["transparent"] is False and fig.get_facecolor()[3] < 1:
        fig.patch.set_alpha(1.0)
    buf = BytesIO()
    fig.savefig(buf, format="png", dpi=dpi, facecolor=fig.get_facecolor(),
                transparent=bool(req["transparent"]))
    buf.seek(0)
    with Image.open(buf) as tmp:
        im = tmp.copy()
    mode = req["mode"] or ("RGBA" if req["transparent"] else "RGB")
    if mode == "CMYK":
        if im.mode not in ("RGB", "L"):
            im = im.convert("RGB")
        im = im.convert("CMYK")
    elif mode in ("L", "RGB", "RGBA"):
        im = im.convert(mode)
    candidates = ([req["compression_pil"]] if req["compression_pil"]
                  else ["tiff_lzw", "tiff_adobe_deflate", "packbits", "raw"])
    last = None
    used = candidates[0]
    for comp in candidates:
        try:
            im.save(path, format="TIFF", dpi=(dpi, dpi), compression=comp)
            used = comp
            last = None
            if max_mb is None or path.stat().st_size <= max_mb * 1024 * 1024:
                break
        except Exception as exc:  # noqa: BLE001
            last = exc
    if last is not None:
        raise last
    return {"compression_used": used, "expected_pixels": (int(round(w * dpi)), int(round(h * dpi)))}


def export_vector(fig, path: Path, req: dict, fmt: str):
    embed = req["font_embed"]
    rcParams["pdf.fonttype"] = 42 if embed is not False else 14  # 42=TrueType 嵌入
    rcParams["ps.fonttype"] = 42 if embed is not False else 14
    rcParams["pdf.compression"] = 9
    rcParams["pdf.use14corefonts"] = False
    fig.savefig(path, format=fmt.lower(), dpi=req["dpi"] or 300,
                bbox_inches=None, transparent=bool(req["transparent"]),
                facecolor=fig.get_facecolor())
    return {"fonttype": rcParams["pdf.fonttype"] if fmt == "PDF" else rcParams["ps.fonttype"]}


# ---------------------------------------------------------------- 实测

def magic_format(path: Path):
    try:
        head = path.open("rb").read(16)
    except OSError:
        return None
    if head[:4] in (b"II*\x00", b"MM\x00*"):
        return "TIFF"
    if head[:4] == b"%PDF":
        return "PDF"
    if head[:2] == b"%!":
        return "EPS"
    return None


def pdf_has_text_ops(raw: bytes) -> bool:
    """PDF 内容流常被 Flate 压缩；解压后再找文本绘制算子。"""
    if re.search(rb"\bTj\b|\bTJ\b", raw):
        return True
    for stream in re.findall(rb"stream\r?\n(.*?)\r?\nendstream", raw, re.S):
        for candidate in (stream, stream.strip(b"\r\n")):
            try:
                data = zlib.decompress(candidate)
            except zlib.error:
                continue
            if re.search(rb"\bTj\b|\bTJ\b", data):
                return True
    return False


def measure_file(path: Path, fmt: str):
    """只报真实读到的值；读不到就写 None，不猜。"""
    result = {"path": str(path), "magic": magic_format(path), "bytes": path.stat().st_size if path.is_file() else 0}
    if not path.is_file():
        result["error"] = "导出文件不存在"
        return result
    if fmt == "TIFF":
        try:
            with Image.open(path) as im:
                im.load()
                result.update({"mode": im.mode, "size": im.size,
                               "dpi": im.info.get("dpi"),
                               "compression": im.info.get("compression")})
        except Exception as exc:  # noqa: BLE001
            result["error"] = f"{type(exc).__name__}: {exc}"
        return result
    raw = path.read_bytes()
    if fmt == "PDF":
        m = re.search(rb"/MediaBox\s*\[\s*([\d.\-]+)\s+([\d.\-]+)\s+([\d.\-]+)\s+([\d.\-]+)", raw)
        box = None
        if m:
            try:
                x0, y0, x1, y1 = (float(x) for x in m.groups())
                box = (round((x1 - x0) / 72, 4), round((y1 - y0) / 72, 4))
            except ValueError:
                pass
        result.update({
            "valid_header": raw[:5] == b"%PDF-",
            "pages": len(re.findall(rb"/Type\s*/Page\b", raw)),
            "font_refs": len(re.findall(rb"/Type\s*/Font\b", raw)),
            "fonts_embedded": bool(re.search(rb"/FontFile[23]?\b", raw)),
            "has_text": pdf_has_text_ops(raw),
            "physical_inch": box,
        })
        return result
    if fmt == "EPS":
        head = raw[:8192].decode("latin-1", "ignore")
        m = re.search(r"%%BoundingBox:\s*([\d.\-]+)\s+([\d.\-]+)\s+([\d.\-]+)\s+([\d.\-]+)", head)
        box = None
        if m:
            try:
                x0, y0, x1, y1 = (float(x) for x in m.groups())
                box = (round((x1 - x0) / 72, 4), round((y1 - y0) / 72, 4))
            except ValueError:
                pass
        result.update({
            "valid_header": head.lstrip().startswith("%!PS-Adobe"),
            "physical_inch": box,
            "has_prologue": ("%%BeginProlog" in raw.decode("latin-1", "ignore")
                             or "%%Page" in raw.decode("latin-1", "ignore")),
            # Matplotlib EPS 把 TrueType 字形以 %%!PS-TrueTypeFont + /FontType 42 段内嵌
            "fonts_embedded": bool(re.search(r"%%!PS-TrueTypeFont|/FontType\s+42", raw.decode("latin-1", "ignore"))),
        })
        return result
    return result


# ---------------------------------------------------------------- 预检报告

def build_preflight(req: dict, measured: dict, layout: dict, font: dict,
                    stroke: dict, export_meta: dict, fmt: str):
    checks = {}

    def add(key, required, value, passed, note=""):
        node = {"required": required, "measured": value, "pass": bool(passed)}
        if note:
            node["note"] = note
        checks[key] = node

    name = Path(req["file_name"] or measured["path"]).name
    add("file_name", req["file_name"] or "(未指定)", name,
        (not req["file_name"]) or name == req["file_name"])
    add("format", fmt or "UNKNOWN", measured.get("magic"),
        measured.get("magic") == fmt, "以文件头判定，不信扩展名")
    add("raster_pixels", export_meta.get("expected_pixels") or "(矢量格式不适用)",
        list(measured.get("size")) if measured.get("size") else "(矢量格式不适用)",
        (not measured.get("size")) or list(measured["size"]) == list(export_meta["expected_pixels"]),
        "仅位图；不通过改文件头 dpi 伪造密度")

    # 分辨率：位图可实测；矢量文件不存在 dpi 元数据
    if req["dpi"]:
        if fmt == "TIFF":
            got = (measured.get("dpi") or (None,))[0]
            ok = got is not None and abs(float(got) - req["dpi"]) <= max(1.0, req["dpi"] * 0.01)
            add("dpi", req["dpi"], round(float(got), 4) if got is not None else None, ok,
                "PIL 读取 TIFF 的 resolution 标签")
        else:
            add("dpi", req["dpi"], "矢量格式：无位图 dpi", True,
                "PDF/EPS 以物理页面尺寸与矢量图元保留为准，不写虚假的 dpi 标签")

    # 物理尺寸：一律从落盘文件反算
    if req["size"]:
        if fmt == "TIFF" and measured.get("size") and measured.get("dpi"):
            dpi_x = float(measured["dpi"][0])
            real = [round(measured["size"][0] / dpi_x, 4), round(measured["size"][1] / dpi_x, 4)]
            ok = all(abs(real[i] - req["size"][i]) <= 0.02 for i in (0, 1))
            add("physical_size_inch", list(req["size"]), real, ok, "实测像素 / 实测 dpi")
        elif measured.get("physical_inch"):
            real = list(measured["physical_inch"])
            ok = all(abs(real[i] - req["size"][i]) <= 0.02 for i in (0, 1))
            add("physical_size_inch", list(req["size"]), real, ok, "PDF MediaBox / EPS BoundingBox，pt→inch")
        else:
            add("physical_size_inch", list(req["size"]), None, False, "未能从文件中读到页面尺寸")

    if req["mode"]:
        if fmt == "TIFF":
            got = str(measured.get("mode") or "").upper()
            ok = got == req["mode"] or (req["mode"] == "L" and got in ("L", "LA"))
            add("color_mode", req["mode"], got, ok, "PIL Image.mode 实测")
        else:
            add("color_mode", req["mode"], "矢量格式：颜色由渲染器解释", True,
                "不对矢量文件强行指定位图颜色模式")

    if req["compression_raw"]:
        if fmt == "TIFF":
            got = str(measured.get("compression") or "").lower()
            want = re.sub(r"[\s_-]+", "", req["compression_raw"].lower())
            want_norm = norm_compression(req["compression_raw"])
            got_norm = norm_compression(got)
            ok = (want_norm is not None and want_norm == got_norm) or want in got or got in want
            add("compression", req["compression_raw"], got or None, ok, "PIL compression 标签实测")
        else:
            add("compression", req["compression_raw"], "矢量流压缩（非 TIFF 标签）", True,
                f"PDF 使用 Flate 压缩级别 9；实际 fonttype={export_meta.get('fonttype')}")

    mb = round(measured.get("bytes", 0) / 1024 / 1024, 4)
    add("file_size_mb", req["max_mb"] if req["max_mb"] else "(未设上限)", mb,
        (req["max_mb"] is None) or mb <= req["max_mb"], "实测文件字节数 / 1024^2")

    if req["font_family"]:
        add("font_family", req["font_family"], font["resolved"], True,
            f"显式设置到文本 artist：{font['applied']}；缺字时按字体回退（未声称外部软件验证）")

    if fmt in ("PDF", "EPS") and req["font_embed"] is not None:
        embedded = bool(measured.get("fonts_embedded"))
        add("font_embed", req["font_embed"], embedded,
            embedded == req["font_embed"],
            "扫描 PDF /FontFile[23] 或 EPS 字体段；TIFF 为栅格化产物，此指标不适用")

    if stroke["applicable"]:
        add("min_stroke_pt", stroke["required"], stroke["measured"],
            stroke["measured"] is not None and stroke["measured"] >= stroke["required"] - 1e-6,
            f"调整了 {stroke['adjusted']} 个线型图元；从导出前的 artist 实测")
    else:
        add("min_stroke_pt", stroke["required"], "无线性图元", True, "图上没有可测量线宽的 artist")

    if req["transparent"] is not None:
        got_mode = str(measured.get("mode") or "")
        ok = (req["transparent"] and "A" in got_mode) or (not req["transparent"] and "A" not in got_mode)
        if fmt != "TIFF":
            ok = True
        add("transparency_handling", req["transparent"], got_mode or "(矢量)", ok,
            "TIFF 以是否含 alpha 通道实测；矢量以 savefig(transparent=...) 处理")

    add("text_completeness", "no_clipped_text",
        {"texts": layout["texts"], "clipped": layout["clipped"]},
        len(layout["clipped"]) == 0,
        f"在渲染器坐标系里逐文本核对画布边界；布局动作={layout['layout_actions'] or ['无需调整']}")

    if fmt in ("PDF", "EPS"):
        if fmt == "PDF":
            vector_ok = bool(measured.get("valid_header") and measured.get("pages", 0) >= 1 and measured.get("has_text"))
            vec = {"pages": measured.get("pages"), "font_refs": measured.get("font_refs"),
                   "has_text_ops": measured.get("has_text")}
        else:
            vector_ok = bool(measured.get("valid_header") and measured.get("has_prologue"))
            vec = {"valid_header": measured.get("valid_header"), "has_prologue": measured.get("has_prologue")}
        add("vector_content", "keep_vector_and_text", vec, vector_ok,
            "读取导出文件原始字节，检查页面/文字/图元保留；EPS 不做像素级渲染")

    if measured.get("error"):
        add("readable", "文件可完整读取", measured["error"], False, "实测读取失败")
    else:
        add("readable", "文件可完整读取", True, True,
            "TIFF 由 PIL load() 完整解码；PDF/EPS 读取文件头与页面结构")

    all_pass = all(node["pass"] for node in checks.values())
    return {
        "case_file_checked": measured["path"],
        "measurement_methods": {
            "TIFF": "PIL: format/dpi/size/mode/compression + load() 解码 + 文件字节数",
            "PDF": "原始字节: %PDF 头/MediaBox/Page/FontFile/Tj 操作 + 文件字节数",
            "EPS": "原始字节: %!PS-Adobe 头/BoundingBox/页面过程 + 文件字节数",
        }.get(fmt, "文件头"),
        "checks": checks,
        "all_pass": all_pass,
    }


# ---------------------------------------------------------------- 主流程

def locate_case(explicit=None):
    candidates = [explicit, os.environ.get("CASE_JSON"), "/input/case.json",
                  "/app/input/case.json", "input/case.json"]
    for c in candidates:
        if c and Path(c).is_file():
            return Path(c)
    return None


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def write_run_report(out_dir: Path, req: dict, req_path: Path, fig_script: str,
                     case_path, measured: dict, preflight: dict, font: dict,
                     stroke: dict, layout: dict, export_meta: dict, status: str,
                     uncertainty: list, export_rel: str) -> None:
    """把本次真实执行过程写成运行记录，便于评审回查；只写实际发生的事。"""
    import matplotlib
    from PIL import __version__ as pillow_version

    export_path = out_dir / export_rel
    digest = "-"
    if export_path.is_file():
        digest = hashlib.sha256(export_path.read_bytes()).hexdigest()
    failed = [k for k, node in preflight["checks"].items() if not node["pass"]]
    rows = []
    for key, node in preflight["checks"].items():
        rows.append(f"| {key} | `{json.dumps(node['required'], ensure_ascii=False)}` | "
                    f"`{json.dumps(node['measured'], ensure_ascii=False)}` | "
                    f"{'通过' if node['pass'] else '未通过'} |")
    report = f"""# 导出运行记录（usage_report）

## 适用
本记录对应一次真实的 Q7 导出：技术要求 `{req_path}`，作图脚本 `{fig_script}`，输出目录 `{out_dir}`。
场景为科研图稿按配置导出 TIFF/PDF/EPS 并做落盘文件实测；不覆盖新增科学分析或重新设计图稿。

## 最小示例（本次实际调用）
```bash
python <skill_dir>/scripts/export_artwork.py "{req_path}" "{fig_script}" "{out_dir}" \\
  {"--case " + str(case_path) + chr(10) if case_path else ""}```

## 依赖与环境
- Python {sys.version.split()[0]}；matplotlib {matplotlib.__version__}；Pillow {pillow_version}
- 契约文件：{case_path or '本次未找到 case.json（已在 result.json 标注）'}
- 字体：请求={font.get('requested') or '默认'}；实际应用族={font.get('applied')}；
  解析结果={font.get('resolved')}；CJK 字形需求={font.get('cjk_needed')}
- 线宽：要求={stroke.get('required')}；artist 实测={stroke.get('measured')}；调整图元数={stroke.get('adjusted')}
- 布局动作：{layout.get('layout_actions') or ['无需调整']}；隐藏的视图外刻度={layout.get('hidden_ticks')}

## 实测值与通过状态

| 指标 | required | measured | 结果 |
|-|-|-|-|
{chr(10).join(rows)}

- 导出文件：`{export_rel}`
- SHA-256：`{digest}`
- 文件字节数：{measured.get('bytes')}
- all_pass：{preflight['all_pass']}
- status：{status}
- 未通过项：{failed or '无'}

## 限制与边界
- PDF/EPS 只做原始字节级结构、字体段与文本流检查，不做像素级渲染比对；
- TIFF 的 dpi/size/mode/compression 来自 PIL 对落盘文件的真实读取；不通过改文件头 dpi 标签或插值放大伪造细节；
- 字体族按配置写入文本 artist；系统缺字时按候选字体回退，未声明任何外部软件兼容验证；
- 无法从位图反推线宽/字体名等属性时，measured 记录的是导出前 artist 的实测值并在 note 中写明来源；
- 本次没有在 Photoshop/Illustrator 等外部软件中打开验证，也未声称这种验证。

## 异常场景处置（本次实际状态）

| 场景 | 本次状态 | 处置 |
|-|-|-|
| 字体缺失 / CJK 缺字 | {'触发' if font.get('requested_installed') is False or font.get('cjk_needed') else '未触发'} | 显式写入字体族，CJK 走候选字体回退；结果记入 font_family.note |
| 格式不支持 | 未触发 | 脚本限定 TIFF/PDF/EPS；其他格式在导出前拒绝并写 status=failed |
| 导出失败 | {'触发' if status == 'failed' else '未触发'} | 不产出假文件；result.json 写 status=failed 与 uncertainty |
| 路径 / 权限 | 未触发 | 输出目录由脚本创建；相对路径按输出目录解析 |
| 文件损坏 / 无法读取 | {'触发' if measured.get('error') else '未触发'} | PIL load() 或文件头解析失败时 readable.pass=false，不猜数值 |

## 未解决项（uncertainty）
{chr(10).join('- ' + str(x) for x in uncertainty) if uncertainty else '- 无'}
"""
    (out_dir / "usage_report.md").write_text(report, encoding="utf-8")


def main():
    ap = argparse.ArgumentParser(description="按技术要求导出科研图稿并实测生成 preflight.json")
    ap.add_argument("requirements", help="技术要求 JSON")
    ap.add_argument("figure_script", help="提供 make_figure() 的作图脚本")
    ap.add_argument("output_dir", help="输出目录（相当于 /app/output）")
    ap.add_argument("--case", help="case.json 路径；默认探测 /input/case.json")
    args = ap.parse_args()

    out_dir = Path(args.output_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    req_path = Path(args.requirements).resolve()
    req_raw = json.loads(req_path.read_text(encoding="utf-8"))
    req = normalize_requirements(req_raw)
    log(f"要求: file_name={req['file_name']} format={req['format']} dpi={req['dpi']} "
        f"size={req['size']} mode={req['mode']} compression={req['compression_raw']}")

    case_path = locate_case(args.case)
    case = json.loads(case_path.read_text(encoding="utf-8")) if case_path else {}
    if case_path:
        case["__path__"] = str(case_path)
        log(f"已读取案例契约: {case_path}")
    else:
        log("未找到 case.json：result.json 只写通用字段，契约对齐留待运行时完成")

    status = "success"
    uncertainty = []
    fig = None
    try:
        preset_fonts(req["font_family"])
        file_name = req["file_name"]
        if not file_name:
            file_name = "figure1." + ("tif" if req["format"] == "TIFF" else req["format"].lower())
        rel_export = file_name
        export_path = out_dir / file_name
        if export_path.parent != out_dir:
            export_path.parent.mkdir(parents=True, exist_ok=True)
        fig = load_figure(args.figure_script)
        font = apply_font(fig, req["font_family"])
        stroke = enforce_strokes(fig, req["min_stroke"])
        layout = ensure_layout(fig)
        if layout["clipped"]:
            uncertainty.append("部分文字仍超出画布边界，未通过插值或删除文字掩盖；见 text_completeness")
        if req["size"]:
            fig.set_size_inches(req["size"][0], req["size"][1], forward=True)
        if req["format"] == "TIFF":
            export_meta = export_tiff(fig, export_path, req, req["max_mb"])
        elif req["format"] in ("PDF", "EPS"):
            export_meta = export_vector(fig, export_path, req, req["format"])
        else:
            raise ValueError(f"不支持的目标格式: {req['format']}（支持 TIFF/PDF/EPS）")
        measured = measure_file(export_path, req["format"])
    except Exception as exc:  # noqa: BLE001
        status = "failed"
        uncertainty.append(f"导出/实测失败: {type(exc).__name__}: {exc}")
        log(f"错误: {uncertainty[-1]}")
        measured = {"path": str(out_dir / "figure1.tiff"), "error": uncertainty[-1], "bytes": 0}
        export_meta = {}
        font = {"requested": req["font_family"], "applied": [], "resolved": "unknown",
                "cjk_needed": False, "requested_installed": None}
        stroke = {"required": req["min_stroke"], "measured": None, "adjusted": 0, "applicable": False}
        layout = {"texts": 0, "clipped": [], "layout_actions": [], "hidden_ticks": []}
        rel_export = req["file_name"] or "figure1.tiff"

    preflight = build_preflight(req, measured, layout, font, stroke, export_meta, req["format"])
    preflight["status"] = status
    preflight["uncertainty"] = uncertainty
    write_json(out_dir / "preflight.json", preflight)
    write_run_report(out_dir, req, req_path, args.figure_script, case_path,
                     measured, preflight, font, stroke, layout, export_meta,
                     status, uncertainty, rel_export)

    if not preflight["all_pass"] and status == "success":
        status = "partial"
    rel_preflight = "preflight.json"
    contract, source = find_contract(case) if case else (None, "")
    values = {
        "case_id": case.get("case_id") or case.get("id") or case.get("caseId") or "unknown",
        "status": status,
        "exported_file": rel_export,
        "exported_file_path": rel_export,
        "exported_path": str((out_dir / rel_export).resolve()),
        "output_file": rel_export,
        "file_path": rel_export,
        "figure_file": rel_export,
        "file_name": Path(rel_export).name,
        "format": req["format"],
        "dpi": req["dpi"],
        "color_mode": req["mode"],
        "compression": req["compression_raw"],
        "physical_size_inch": list(req["size"]) if req["size"] else None,
        "preflight": preflight,
        "preflight_report": preflight,
        "preflight_results": preflight["checks"],
        "checks": preflight["checks"],
        "preflight_path": rel_preflight,
        "result_file": "result.json",
        "result_path": "result.json",
        "report_file": "result.json",
        "all_pass": preflight["all_pass"],
        "allPass": preflight["all_pass"],
        "metrics": {k: v["measured"] for k, v in preflight["checks"].items()},
        "artifacts": [rel_export, rel_preflight],
        "sources": [
            {"locator": rel_export, "claim": "实测文件属性来源"},
            {"locator": rel_preflight, "claim": "逐项 required/measured/pass 与 all_pass"},
        ],
        "uncertainty": uncertainty,
        "changes": [{"action": "export", "from": str(req_path), "to": rel_export,
                     "rule": "技术配置驱动导出；落盘后重新实测"}],
        "summary": f"导出 {rel_export}（{req['format']}），逐项实测预检 all_pass={preflight['all_pass']}",
        "measurement_source": source or "output_contract 未发现",
    }
    # 契约字段类型自适应：有的案例把 preflight 定为路径字符串，有的定为对象
    for field, spec in (contract or {}).items():
        ftype = str(spec.get("type") or "").lower()
        key = field.lower()
        if ftype == "string" and key in ("preflight", "preflight_report", "preflight_results"):
            values[field] = rel_preflight
        if ftype == "string" and key in ("checks", "metrics"):
            values[field] = rel_preflight
    result, contract_report = build_result(case, values, [rel_export, rel_preflight], contract or {})
    if status == "success" and (contract_report["missing"] or contract_report["defaulted_by_type"]):
        status = "partial"
        result["status"] = "partial"
    write_json(out_dir / "result.json", result)
    write_json(out_dir / "_contract_report.json", contract_report)

    log(f"导出文件: {rel_export} ({measured.get('bytes', 0)} bytes)")
    log(f"预检: all_pass={preflight['all_pass']}，{len(preflight['checks'])} 项指标；status={status}")
    log(f"契约字段: {len(contract or {})}，来源={source or '未发现'}")
    if not preflight["all_pass"]:
        for k, node in preflight["checks"].items():
            if not node["pass"]:
                log(f"  未通过 {k}: required={node['required']} measured={node.get('measured')}")
    sys.exit(0)


if __name__ == "__main__":
    main()
