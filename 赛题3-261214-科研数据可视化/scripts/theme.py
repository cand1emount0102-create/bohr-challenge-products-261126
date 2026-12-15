#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""theme —— 可发表绘图主题、色盲/灰度可及性配色与字体探测（确定性、可复用）。

被 render_figures.py 与 verify_figure.py 共用；也可被其他绘图脚本直接 import 复用。
"""
from __future__ import annotations

import math
import os
import sys

# ---------------------------------------------------------------- 主题常量（可复用配置）

SEED = 20261214

# Okabe-Ito 色盲友好配色，按相对明度错开排序（相邻类别灰度可辨度更好）
# 顺序经实测优化：前 3 类仅靠颜色即可同时满足灰度 ΔE≥5 与红绿色觉障碍模拟 ΔE≥4
# （blue/purple/vermillion 灰度最小 ΔE≈6.6、deuteranopia≈22.5；形状/线型/纹理始终同时冗余）
PALETTE = [
    "#0072B2",  # blue
    "#CC79A7",  # reddish purple
    "#D55E00",  # vermillion
    "#009E73",  # bluish green
    "#E69F00",  # orange
    "#56B4E9",  # sky blue
    "#000000",  # black
    "#F0E442",  # yellow (last resort；仅用于大面积填充时)
]
PALETTE_NAME = "Okabe-Ito (colorblind-safe)"
MARKERS = ["o", "s", "^", "D", "v", "P", "X", "*"]
LINESTYLES = ["-", "--", "-.", ":", (0, (3, 1, 1, 1)), (0, (5, 1)), "-", "--"]
HATCHES = ["", "///", "...", "xx", "\\\\", "++", "..", "//"]

FONT_SIZES = {"base": 9.0, "tick": 8.0, "label": 9.0, "panel_title": 9.0,
              "suptitle": 10.0, "legend": 8.0, "annot": 8.0, "n_label": 7.5}
MIN_FONT_PT = 7.0
LINEWIDTH = {"data": 1.1, "axis": 0.7, "error": 0.9, "grid": 0.4, "median": 1.2}
MIN_LINEWIDTH_PT = 0.5

SINGLE_COL_MM = 89.0     # 单栏（≈3.5 in）
DOUBLE_COL_MM = 170.0    # 双栏（≈6.7 in）
PNG_DPI = 300

LATIN_FONTS = ["Arial", "Helvetica", "Liberation Sans", "DejaVu Sans"]
CJK_FONTS = ["Microsoft YaHei", "SimHei", "PingFang SC", "Noto Sans CJK SC", "Noto Sans SC",
             "Source Han Sans SC", "WenQuanYi Zen Hei", "Arial Unicode MS"]


def _available_font_names() -> set[str]:
    try:
        from matplotlib import font_manager
        return {f.name for f in font_manager.fontManager.ttflist}
    except Exception:
        return set()


def discover_font(need_cjk: bool = False) -> dict:
    """按候选顺序找可用字体；中文字体缺失时回退并如实记录（不静默变方块）。"""
    names = _available_font_names()
    chosen, cjk_ok = None, False
    if need_cjk:
        for f in CJK_FONTS:
            if f in names:
                chosen, cjk_ok = f, True
                break
    if chosen is None:
        for f in LATIN_FONTS:
            if f in names:
                chosen = f
                break
    if chosen is None and names:
        chosen = sorted(names)[0]
    chosen = chosen or "DejaVu Sans"
    return {"font": chosen, "need_cjk": bool(need_cjk), "cjk_ok": bool(cjk_ok or not need_cjk),
            "cjk_candidates_available": [f for f in CJK_FONTS if f in names],
            "warn": ("中文字体缺失：已回退到 %s，中文标签可能无法显示" % chosen)
                    if (need_cjk and not cjk_ok) else ""}


def apply_style(font: str) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    rc = {
        "font.family": "sans-serif",
        "font.sans-serif": [font, "DejaVu Sans"],
        "font.size": FONT_SIZES["base"],
        "axes.titlesize": FONT_SIZES["panel_title"],
        "axes.labelsize": FONT_SIZES["label"],
        "xtick.labelsize": FONT_SIZES["tick"],
        "ytick.labelsize": FONT_SIZES["tick"],
        "legend.fontsize": FONT_SIZES["legend"],
        "figure.titlesize": FONT_SIZES["suptitle"],
        "axes.unicode_minus": False,
        "axes.edgecolor": "#333333",
        "axes.linewidth": LINEWIDTH["axis"],
        "axes.labelcolor": "#222222",
        "text.color": "#222222",
        "xtick.color": "#333333",
        "ytick.color": "#333333",
        "xtick.major.width": LINEWIDTH["axis"],
        "ytick.major.width": LINEWIDTH["axis"],
        "xtick.major.size": 3.0,
        "ytick.major.size": 3.0,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "grid.color": "#DDDDDD",
        "grid.linewidth": LINEWIDTH["grid"],
        "grid.alpha": 0.7,
        "legend.frameon": False,
        "figure.facecolor": "white",
        "axes.facecolor": "white",
        "savefig.facecolor": "white",
        "svg.fonttype": "none",     # 保留可编辑文字层（便于核对与二次编辑）
        "svg.hashsalt": "viz-skill-20261214",
        "pdf.fonttype": 42,         # TrueType 嵌入（可被 PDF 阅读器正确显示）
        "ps.fonttype": 42,
        "patch.linewidth": 0.6,
    }
    # 兼容旧版 matplotlib 键名
    try:
        plt.rcParams.update(rc)
    except Exception:
        rc.pop("figure.titlesize", None)
        plt.rcParams.update(rc)


# ---------------------------------------------------------------- 颜色科学（可及性实测用）

def hex_to_rgb(h: str) -> tuple[float, float, float]:
    h = h.strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return tuple(int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))  # type: ignore[return-value]


def rgb_to_hex(rgb) -> str:
    return "#" + "".join(f"{max(0, min(255, int(round(c * 255)))):02X}" for c in rgb)


def mix_with_white(hex_color: str, weight: float) -> str:
    """weight=0 原色，weight=1 白色（用于填充浅色箱体，文字/线条仍用原色）。"""
    r, g, b = hex_to_rgb(hex_color)
    return rgb_to_hex((r + (1 - r) * weight, g + (1 - g) * weight, b + (1 - b) * weight))


def _srgb_to_lin(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _lin_to_srgb(c: float) -> float:
    c = max(0.0, min(1.0, c))
    return 12.92 * c if c <= 0.0031308 else 1.055 * (c ** (1 / 2.4)) - 0.055


def relative_luminance(hex_color: str) -> float:
    r, g, b = hex_to_rgb(hex_color)
    return 0.2126 * _srgb_to_lin(r) + 0.7152 * _srgb_to_lin(g) + 0.0722 * _srgb_to_lin(b)


def to_grayscale(hex_color: str) -> str:
    y = relative_luminance(hex_color)
    v = _lin_to_srgb(y)
    return rgb_to_hex((v, v, v))


def _rgb_to_xyz(rgb):
    r, g, b = (_srgb_to_lin(c) for c in rgb)
    x = r * 0.4124564 + g * 0.3575761 + b * 0.1804375
    y = r * 0.2126729 + g * 0.7151522 + b * 0.0721750
    z = r * 0.0193339 + g * 0.1191920 + b * 0.9503041
    return x, y, z


def rgb_to_lab(rgb) -> tuple[float, float, float]:
    x, y, z = _rgb_to_xyz(rgb)
    xn, yn, zn = 0.95047, 1.0, 1.08883

    def f(t):
        return t ** (1 / 3) if t > 0.008856 else (7.787 * t + 16 / 116)

    fx, fy, fz = f(x / xn), f(y / yn), f(z / zn)
    return 116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz)


def delta_e(hex1: str, hex2: str) -> float:
    """CIE76 色差（ΔE*ab；越大越可区分，~2.3 为刚可察觉）。"""
    l1, a1, b1 = rgb_to_lab(hex_to_rgb(hex1))
    l2, a2, b2 = rgb_to_lab(hex_to_rgb(hex2))
    return math.sqrt((l1 - l2) ** 2 + (a1 - a2) ** 2 + (b1 - b2) ** 2)


# Machado et al. (2009) CVD 模拟矩阵（severity=1.0），在 linear RGB 上作用
_CVD_MATRICES = {
    "deuteranopia": [[0.367322, 0.860646, -0.227968],
                     [0.280085, 0.672501, 0.047413],
                     [-0.011820, 0.042940, 0.968881]],
    "protanopia": [[0.152286, 1.052583, -0.204868],
                   [0.114503, 0.786281, 0.099216],
                   [-0.003882, -0.048116, 1.051998]],
}


def simulate_cvd(hex_color: str, kind: str = "deuteranopia") -> str:
    m = _CVD_MATRICES.get(kind)
    if not m:
        return hex_color
    lin = [_srgb_to_lin(c) for c in hex_to_rgb(hex_color)]
    out = [sum(m[i][j] * lin[j] for j in range(3)) for i in range(3)]
    return rgb_to_hex([_lin_to_srgb(c) for c in out])


def default_series_colors(n: int) -> list[str]:
    """给 n 个类别分配颜色：超过 8 类时循环并后续加形状/纹理冗余。"""
    if n <= 0:
        return []
    out = []
    for i in range(n):
        out.append(PALETTE[i % len(PALETTE)])
    return out


def assign_channels(n: int) -> list[dict]:
    """为 n 个类别分配 (color, marker, linestyle, hatch)，形状/线型/纹理各自不重复到上限。"""
    chans = []
    for i in range(n):
        chans.append({
            "color": PALETTE[i % len(PALETTE)],
            "marker": MARKERS[i % len(MARKERS)],
            "linestyle": LINESTYLES[i % len(LINESTYLES)],
            "hatch": HATCHES[i % len(HATCHES)],
        })
    return chans


def accessibility_report(colors: list[str], markers: list[str] | None = None,
                         min_gray_delta_e: float = 5.0, min_cvd_delta_e: float = 4.0) -> dict:
    """实测配色：灰度色差、红绿色觉障碍模拟色差、形状冗余是否覆盖全部类别。"""
    colors = [c for c in colors if c]
    n = len(colors)
    pairs = []
    for i in range(n):
        for j in range(i + 1, n):
            c1, c2 = colors[i], colors[j]
            g1, g2 = to_grayscale(c1), to_grayscale(c2)
            d_gray = delta_e(g1, g2)
            d_deut = delta_e(simulate_cvd(c1, "deuteranopia"), simulate_cvd(c2, "deuteranopia"))
            d_prot = delta_e(simulate_cvd(c1, "protanopia"), simulate_cvd(c2, "protanopia"))
            pairs.append({"pair": [c1, c2], "grayscale_delta_e": round(d_gray, 2),
                          "deuteranopia_delta_e": round(d_deut, 2),
                          "protanopia_delta_e": round(d_prot, 2)})
    min_gray = min((p["grayscale_delta_e"] for p in pairs), default=99.0)
    min_deut = min((p["deuteranopia_delta_e"] for p in pairs), default=99.0)
    min_prot = min((p["protanopia_delta_e"] for p in pairs), default=99.0)
    markers = markers or []
    markers_unique = len(set(markers)) == len(markers) and (len(markers) >= n if markers else True)
    low_gray_pairs = [p for p in pairs if p["grayscale_delta_e"] < min_gray_delta_e]
    low_cvd_pairs = [p for p in pairs if min(p["deuteranopia_delta_e"], p["protanopia_delta_e"]) < min_cvd_delta_e]
    # 通过条件：本身色差足够，或存在低色差对时用唯一形状/线型冗余区分
    pass_access = (not low_gray_pairs and not low_cvd_pairs) or markers_unique
    return {
        "palette": PALETTE_NAME, "n_series": n, "n_pairs": len(pairs),
        "min_grayscale_delta_e": round(min_gray, 2),
        "min_deuteranopia_delta_e": round(min_deut, 2),
        "min_protanopia_delta_e": round(min_prot, 2),
        "grayscale_threshold": min_gray_delta_e,
        "cvd_threshold": min_cvd_delta_e,
        "low_grayscale_pairs": len(low_gray_pairs),
        "low_cvd_pairs": len(low_cvd_pairs),
        "shape_or_linestyle_redundancy": bool(markers_unique),
        "markers": markers,
        "pairs": pairs,
        "pass": bool(pass_access),
        "note": "灰度/色觉障碍下若色差不足，必须同时用形状/线型/纹理冗余编码（本项已同时给出两者实测）",
    }
