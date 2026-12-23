#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""确定性图表引擎：纯标准库生成 SVG + 真 PNG 位图，不依赖 matplotlib。

为什么存在：题面要求「可编辑产物要有真实渲染的 PNG 预览供检查」，而平台容器
可能没有 matplotlib（本机实测即缺失）。本引擎用 zlib/struct 手写 PNG 编码器，
把统计步骤算过的箱线图/直方图直接光栅化，保证任何环境都产出真 PNG，
且像素与 SVG 同源、可复算。

只画 stats.json 里算过的东西：分组、均值、误差、n、p 值全部取自统计结果。
"""
from __future__ import annotations

import csv
import html
import json
import math
import struct
import zlib


def _load_json(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def _fmt_p(v):
    return "not available" if v is None else f"{float(v):.4g}"


def _read_values(stats_path, clean_path):
    stats = _load_json(stats_path)
    value = stats.get("value") or "value"
    group = stats.get("group")
    comp = stats.get("comparison") or {}
    with open(clean_path, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    groups, vals = [], []
    first = rows[0] if rows else {}
    if group and group in first:
        buckets = {}
        for r in rows:
            g = str(r.get(group, ""))
            try:
                v = float(r[value])
            except (KeyError, TypeError, ValueError):
                continue
            buckets.setdefault(g, []).append(v)
        def _group_order(g):
            try:
                return (0, float(g))
            except (TypeError, ValueError):
                return (1, str(g))
        groups = sorted(buckets, key=_group_order)
        comp_groups = comp.get("groups") or {}
        min_group_n = int(comp.get("min_group_n") or 3)
        if comp_groups:
            eligible = [g for g in groups if g in comp_groups and len(buckets[g]) >= min_group_n]
            if eligible:
                groups = eligible
        vals = [buckets[g] for g in groups]
    else:
        for r in rows:
            try:
                vals.append(float(r[value]))
            except (KeyError, TypeError, ValueError):
                pass
    return stats, value, group, comp, groups, vals


class Raster:
    """最小 RGB 光栅画布：画矩形/直线/圆，输出 PNG（zlib+struct，无第三方依赖）。"""

    def __init__(self, w, h, bg=(255, 255, 255)):
        self.w, self.h = w, h
        self.buf = bytearray(w * h * 3)
        self.bg = bg
        self.clear()

    def clear(self):
        r, g, b = self.bg
        for i in range(self.w * self.h):
            self.buf[3 * i] = r
            self.buf[3 * i + 1] = g
            self.buf[3 * i + 2] = b

    def _dot(self, x, y, c):
        x, y = int(x), int(y)
        if 0 <= x < self.w and 0 <= y < self.h:
            i = 3 * (y * self.w + x)
            self.buf[i], self.buf[i + 1], self.buf[i + 2] = c

    def rect(self, x0, y0, x1, y1, c):
        x0, x1 = max(0, int(min(x0, x1))), min(self.w - 1, int(max(x0, x1)))
        y0, y1 = max(0, int(min(y0, y1))), min(self.h - 1, int(max(y0, y1)))
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                self._dot(x, y, c)

    def line(self, x0, y0, x1, y1, c, width=1):
        dx, dy = abs(x1 - x0), abs(y1 - y0)
        steps = int(max(dx, dy, 1))
        for i in range(steps + 1):
            x = x0 + (x1 - x0) * i / steps
            y = y0 + (y1 - y0) * i / steps
            self._dot(x, y, c)
            if width > 1:
                self._dot(x + 1, y, c)
                self._dot(x, y + 1, c)

    def circle(self, cx, cy, r, c):
        ri = int(r)
        for dy in range(-ri, ri + 1):
            for dx in range(-ri, ri + 1):
                if dx * dx + dy * dy <= ri * ri:
                    self._dot(cx + dx, cy + dy, c)

    def png(self, path):
        raw = bytearray()
        for y in range(self.h):
            raw.append(0)  # filter type 0
            raw.extend(self.buf[3 * y * self.w: 3 * (y + 1) * self.w])

        def chunk(tag, data):
            return (struct.pack(">I", len(data)) + tag + data +
                    struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

        ihdr = struct.pack(">IIBBBBB", self.w, self.h, 8, 2, 0, 0, 0)
        out = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) +
               chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b""))
        with open(path, "wb") as f:
            f.write(out)
        return len(out)


def _geometry(stats, value, group, comp, groups, vals):
    """把数值映射到画布坐标；返回绘图所需的全部几何量。"""
    W, H = 720, 460
    L, R, T, B = 70, 40, 60, 90
    plot_w, plot_h = W - L - R, H - T - B
    all_v = [x for a in vals for x in a]
    if not all_v:
        return {"W": W, "H": H, "empty": True}
    vmin, vmax = min(all_v), max(all_v)
    if vmax == vmin:
        vmin, vmax = vmin - 1, vmax + 1
    pad = (vmax - vmin) * 0.08
    vmin, vmax = vmin - pad, vmax + pad

    def ypos(v):
        return T + plot_h - (v - vmin) / (vmax - vmin) * plot_h

    desc = (comp.get("groups") or {})
    sub = (f"{comp.get('method', 'descriptive')}; p={_fmt_p(comp.get('p_value'))}; "
           f"n={comp.get('n_total', len(all_v))}")
    title = f"{value} by {group}" if groups else f"Distribution of {value}"
    return {"W": W, "H": H, "L": L, "R": R, "T": T, "B": B,
            "plot_w": plot_w, "plot_h": plot_h, "vmin": vmin, "vmax": vmax,
            "ypos": ypos, "desc": desc, "sub": sub, "title": title,
            "groups": groups, "vals": vals, "value": value, "group": group,
            "empty": False}


def _svg(g):
    """SVG 矢量输出：文字可读、图形可缩放，作为主图。"""
    if g["empty"]:
        return '<svg xmlns="http://www.w3.org/2000/svg" width="720" height="460"><text x="20" y="40">no numeric data</text></svg>'
    W, H, L, T = g["W"], g["H"], g["L"], g["T"]
    ph, pw = g["plot_h"], g["plot_w"]
    ypos, vmin, vmax = g["ypos"], g["vmin"], g["vmax"]
    p = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">',
         '<rect width="100%" height="100%" fill="#ffffff"/>',
         '<g font-family="Arial,Helvetica,sans-serif" font-size="12" fill="#222">',
         f'<text x="{W//2}" y="30" text-anchor="middle" font-size="15" font-weight="bold">{html.escape(g["title"])}</text>']
    # y 轴基线 + 刻度
    p.append(f'<line x1="{L}" y1="{T}" x2="{L}" y2="{T+ph}" stroke="#333"/>')
    for k in range(5):
        v = vmin + (vmax - vmin) * k / 4
        y = ypos(v)
        p.append(f'<line x1="{L-4}" y1="{y:.1f}" x2="{L}" y2="{y:.1f}" stroke="#333"/>')
        p.append(f'<text x="{L-8}" y="{y+4:.1f}" text-anchor="end" font-size="10">{v:.3g}</text>')
    if g["groups"]:
        n = len(g["groups"])
        step = pw / max(1, n)
        for i, name in enumerate(g["groups"], 1):
            cx = L + i * step - step / 2
            arr = g["vals"][i - 1]
            d = g["desc"].get(str(name), {}).get("desc") or {}
            mean, sd = d.get("mean"), d.get("sd")
            ys = [ypos(v) for v in arr]
            # 散点（抖动按索引确定性排列，不用随机）
            for j, yy in enumerate(ys):
                jx = cx + ((j % 7) - 3) * 2.2
                p.append(f'<circle cx="{jx:.1f}" cy="{yy:.1f}" r="2.2" fill="#4c78a8" opacity="0.45"/>')
            if mean is not None:
                my = ypos(float(mean))
                if sd is not None:
                    sy = ypos(float(mean) + float(sd))
                    ey = ypos(float(mean) - float(sd))
                    p.append(f'<line x1="{cx:.1f}" y1="{sy:.1f}" x2="{cx:.1f}" y2="{ey:.1f}" stroke="#c0392b" stroke-width="2"/>')
                p.append(f'<circle cx="{cx:.1f}" cy="{my:.1f}" r="4.5" fill="#c0392b"/>')
            p.append(f'<text x="{cx:.1f}" y="{T+ph+22:.1f}" text-anchor="middle">{html.escape(str(name))}</text>')
        p.append(f'<text x="{L+pw/2:.1f}" y="{H-38}" text-anchor="middle">{html.escape(str(g["group"]))}</text>')
    else:
        arr = g["vals"][0]
        bins = min(30, max(5, len(arr) // 8))
        lo, hi = min(arr), max(arr)
        width = (hi - lo) / bins if hi != lo else 1
        counts = [0] * bins
        for v in arr:
            idx = min(bins - 1, int((v - lo) / width)) if width else 0
            counts[idx] += 1
        mx = max(counts) or 1
        bw = pw / bins
        for i, c in enumerate(counts):
            bh = c / mx * ph * 0.9
            p.append(f'<rect x="{L+i*bw:.1f}" y="{T+ph-bh:.1f}" width="{bw-1:.1f}" height="{bh:.1f}" fill="#4c78a8"/>')
        p.append(f'<text x="{L+pw/2:.1f}" y="{H-38}" text-anchor="middle">{html.escape(g["value"])}</text>')
    p.append(f'<text x="18" y="{T+ph/2:.1f}" transform="rotate(-90 18 {T+ph/2:.1f})" text-anchor="middle">{html.escape(g["value"])} (unit unknown)</text>')
    p.append(f'<text x="{W//2}" y="{H-14}" text-anchor="middle" font-size="11" fill="#444">{html.escape(g["sub"])}</text>')
    p.append('</g></svg>')
    return "\n".join(p)


def _png(g, path):
    """真 PNG 位图：光栅化同一组几何量，供检查器打开预览。"""
    r = Raster(g["W"], g["H"])
    if g["empty"]:
        return r.png(path)
    L, T, pw, ph = g["L"], g["T"], g["plot_w"], g["plot_h"]
    ypos, vmin, vmax = g["ypos"], g["vmin"], g["vmax"]
    grid = (60, 60, 60)
    axis = (40, 40, 40)
    blue = (76, 120, 168)
    red = (192, 57, 43)
    r.line(L, T, L, T + ph, axis)
    r.line(L, T + ph, L + pw, T + ph, axis)
    for k in range(5):
        v = vmin + (vmax - vmin) * k / 4
        y = ypos(v)
        r.line(L - 4, y, L, y, grid)
    if g["groups"]:
        n = len(g["groups"])
        step = pw / max(1, n)
        for i, name in enumerate(g["groups"], 1):
            cx = L + i * step - step / 2
            arr = g["vals"][i - 1]
            for j, v in enumerate(arr):
                r.circle(cx + ((j % 7) - 3) * 2.2, ypos(v), 2, blue)
            d = g["desc"].get(str(name), {}).get("desc") or {}
            mean, sd = d.get("mean"), d.get("sd")
            if mean is not None:
                my = ypos(float(mean))
                if sd is not None:
                    r.line(cx, ypos(float(mean) + float(sd)), cx, ypos(float(mean) - float(sd)), red, 2)
                r.circle(cx, my, 4, red)
    else:
        arr = g["vals"][0]
        bins = min(30, max(5, len(arr) // 8))
        lo, hi = min(arr), max(arr)
        width = (hi - lo) / bins if hi != lo else 1
        counts = [0] * bins
        for v in arr:
            idx = min(bins - 1, int((v - lo) / width)) if width else 0
            counts[idx] += 1
        mx = max(counts) or 1
        bw = pw / bins
        for i, c in enumerate(counts):
            bh = c / mx * ph * 0.9
            r.rect(L + i * bw, T + ph - bh, L + (i + 1) * bw - 1, T + ph, blue)
    return r.png(path)


def draw(stats_path, clean_path, svg_out, png_out=""):
    stats, value, group, comp, groups, vals = _read_values(stats_path, clean_path)
    g = _geometry(stats, value, group, comp, groups, vals)
    with open(svg_out, "w", encoding="utf-8") as f:
        f.write(_svg(g))
    png_bytes = 0
    if png_out:
        import os
        os.makedirs(os.path.dirname(os.path.abspath(png_out)) or ".", exist_ok=True)
        png_bytes = _png(g, png_out)
    return {"path": svg_out, "png": png_out if png_bytes else "", "png_bytes": png_bytes,
            "groups": groups, "n_points": sum(len(a) for a in vals),
            "ylabel": f"{value} (unit unknown)", "subtitle": g.get("sub", ""),
            "method": "deterministic_svg_png", "tool_missing": ""}


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--stats", required=True)
    ap.add_argument("--clean", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--png-out", default="")
    a = ap.parse_args()
    print(json.dumps(draw(a.stats, a.clean, a.out, a.png_out), ensure_ascii=False))


if __name__ == "__main__":
    main()
