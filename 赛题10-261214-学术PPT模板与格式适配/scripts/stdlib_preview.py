# -*- coding: utf-8 -*-
"""同源轻量预览兜底：当 LibreOffice / PowerPoint 均不可用时，按同一 outline + 图片生成真 PDF/PNG。

诚实边界：输出是"版式与素材同源的轻量渲染"，不是 PowerPoint/LibreOffice 的像素级渲染；
render_log 会写 backend=stdlib-layout-preview、native_render=false、tool_missing=true。
优先使用 Pillow（若环境已装）绘制文字与图片；无 Pillow 时用纯标准库输出布局 PNG/PDF。
"""
from __future__ import annotations

import json
import os
import re
import struct
import zlib

try:
    from PIL import Image, ImageDraw, ImageFont  # type: ignore
except Exception:  # noqa: BLE001
    Image = None
    ImageDraw = None
    ImageFont = None


def _png_chunk(tag: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)


def write_png(path: str, w: int, h: int, rgb: bytes) -> None:
    """纯标准库写 8-bit RGB PNG。"""
    raw = bytearray()
    stride = w * 3
    for y in range(h):
        raw.append(0)
        raw.extend(rgb[y * stride:(y + 1) * stride])
    data = (b"\x89PNG\r\n\x1a\n"
            + _png_chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + _png_chunk(b"IDAT", zlib.compress(bytes(raw), 6))
            + _png_chunk(b"IEND", b""))
    with open(path, "wb") as f:
        f.write(data)


def _read_png_rgb(path: str) -> bytes | None:
    """纯标准库解码 8-bit RGB/RGBA PNG（滤镜 0–4）。"""
    try:
        data = open(path, "rb").read()
        if not data.startswith(b"\x89PNG\r\n\x1a\n"):
            return None
        pos, idat, w, h, ct, bd = 8, bytearray(), 0, 0, 2, 8
        while pos + 8 <= len(data):
            ln = struct.unpack(">I", data[pos:pos + 4])[0]
            tag = data[pos + 4:pos + 8]
            body = data[pos + 8:pos + 8 + ln]
            pos += 12 + ln
            if tag == b"IHDR":
                w, h, bd, ct = struct.unpack(">IIBB", body[:10])
            elif tag == b"IDAT":
                idat.extend(body)
            elif tag == b"IEND":
                break
        if bd != 8 or ct not in (2, 6) or w <= 0 or h <= 0:
            return None
        bpp = 3 if ct == 2 else 4
        raw = zlib.decompress(bytes(idat))
        stride = w * bpp
        out = bytearray(w * h * 3)
        prev = bytearray(stride)
        idx = 0
        for y in range(h):
            ft = raw[idx]; idx += 1
            line = bytearray(raw[idx:idx + stride]); idx += stride
            for x in range(stride):
                a = line[x - bpp] if x >= bpp else 0
                b = prev[x]
                c = prev[x - bpp] if x >= bpp else 0
                if ft == 1:
                    line[x] = (line[x] + a) & 255
                elif ft == 2:
                    line[x] = (line[x] + b) & 255
                elif ft == 3:
                    line[x] = (line[x] + ((a + b) >> 1)) & 255
                elif ft == 4:
                    p = a + b - c
                    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                    pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                    line[x] = (line[x] + pr) & 255
            prev = line
            for x in range(w):
                o = y * w * 3 + x * 3
                out[o:o + 3] = line[x * bpp:x * bpp + 3]
        return bytes(out)
    except Exception:  # noqa: BLE001
        return None


def write_pdf(path: str, pages_rgb: list, w: int, h: int) -> None:
    """纯标准库写多页 PDF（每页 FlateDecode RGB 图像 XObject）。"""
    objs = []
    n = len(pages_rgb)
    page_ids = [3 + i * 3 for i in range(n)]
    objs.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objs.append(("<< /Type /Pages /Kids [%s] /Count %d >>" %
                 (" ".join(f"{i} 0 R" for i in page_ids), n)).encode("ascii"))
    for i, rgb in enumerate(pages_rgb):
        pid, cid, iid = 3 + i * 3, 4 + i * 3, 5 + i * 3
        content = f"q {w} 0 0 {h} 0 0 cm /Im0 Do Q".encode("ascii")
        objs.append(("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %d %d] "
                     "/Resources << /XObject << /Im0 %d 0 R >> >> /Contents %d 0 R >>"
                     % (w, h, iid, cid)).encode("ascii"))
        objs.append(b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream")
        comp = zlib.compress(rgb, 6)
        objs.append(("<< /Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace /DeviceRGB "
                     "/BitsPerComponent 8 /Filter /FlateDecode /Length %d >>\nstream\n"
                     % (w, h, len(comp))).encode("ascii") + comp + b"\nendstream")
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out.extend(f"{i} 0 obj\n".encode("ascii") + body + b"\nendobj\n")
    xref = len(out)
    out.extend(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(("trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n"
                % (len(objs) + 1, xref)).encode("ascii"))
    with open(path, "wb") as f:
        f.write(out)


def _font(size: int):
    if ImageFont is None:
        return None
    cands = []
    if os.name == "nt":
        fdir = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
        cands = [os.path.join(fdir, n) for n in ("msyh.ttc", "simhei.ttf", "arial.ttf")]
    else:
        cands = ["/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
                 "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
                 "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]
    for p in cands:
        if os.path.isfile(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:  # noqa: BLE001
                continue
    return ImageFont.load_default() if hasattr(ImageFont, "load_default") else None


def _wrap(s: str, max_chars: int) -> list:
    s = str(s or "").strip()
    if not s:
        return []
    lines, cur, width = [], "", 0.0
    for ch in s:
        w = 1.0 if ord(ch) > 127 else 0.55
        if cur and width + w > max_chars:
            lines.append(cur)
            cur, width = ch, w
        else:
            cur += ch
            width += w
    if cur:
        lines.append(cur)
    return lines


def _canvas(w: int, h: int, accent: str, bg=(255, 255, 255)):
    if Image is not None:
        return Image.new("RGB", (w, h), bg)
    return None


def _rect_pixels(buf: bytearray, w: int, h: int, x: int, y: int, rw: int, rh: int, color):
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(w, x + rw), min(h, y + rh)
    for yy in range(y0, y1):
        off = (yy * w + x0) * 3
        buf[off:off + (x1 - x0) * 3] = bytes(color) * (x1 - x0)


def render(outline: dict, template_facts: dict, figures_dir: str, out_dir: str,
           write_pdf_file: bool = True) -> dict:
    slides = (outline or {}).get("slides") or []
    tw = template_facts.get("slide_width") or 12192000
    th = template_facts.get("slide_height") or 6858000
    W = 960
    H = max(400, int(round(W * th / tw)))
    theme = (template_facts or {}).get("theme") or {}
    accent = (theme.get("colors") or {}).get("accent1") or "4f81bd"
    try:
        accent_rgb = tuple(int(accent[i:i + 2], 16) for i in (0, 2, 4))
    except Exception:  # noqa: BLE001
        accent_rgb = (79, 129, 189)
    dark = (31, 56, 100)
    body = (51, 51, 51)
    footer = str((template_facts or {}).get("footer_text") or "")
    use_pil = Image is not None
    pngs, pages_rgb = [], []
    font_title, font_body, font_foot = _font(24), _font(16), _font(11)

    for idx, s in enumerate(slides, 1):
        img = _canvas(W, H, accent) if use_pil else None
        draw = ImageDraw.Draw(img) if use_pil else None
        if draw:
            draw.rectangle([0, 0, W, 10], fill=accent_rgb)
            draw.rectangle([0, H - 28, W, H], fill=(244, 246, 250))
            if font_foot:
                draw.text((24, H - 22), footer[:90], font=font_foot, fill=(110, 120, 135))
                draw.text((W - 70, H - 22), str(idx), font=font_foot, fill=(110, 120, 135))
            title = str(s.get("title") or "")
            for j, ln in enumerate(_wrap(title, 40)[:2]):
                draw.text((32, 26 + j * 34), ln, font=font_title, fill=dark)
        # 纯 stdlib 画布：色带 + 标题占位横条 + 页脚条
        buf = bytearray(W * H * 3) if not use_pil else None
        if buf is not None:
            for yy in range(H):
                buf[yy * W * 3:(yy + 1) * W * 3] = bytes((255, 255, 255)) * W
            _rect_pixels(buf, W, H, 0, 0, W, 10, accent_rgb)
            _rect_pixels(buf, W, H, 0, H - 28, W, 28, (244, 246, 250))
            _rect_pixels(buf, W, H, 32, 30, min(600, W - 64), 22, dark)

        fig = s.get("figure")
        has_fig = bool(fig)
        body_x, body_w = 32, (int(W * 0.44) if has_fig else W - 64)
        if has_fig:
            fx, fy, fw, fh = int(W * 0.505), int(H * 0.21), int(W * 0.44), int(H * 0.50)
            cand = fig if os.path.isabs(fig) else os.path.join(figures_dir or "", fig)
            placed = False
            if draw and os.path.isfile(cand):
                try:
                    im = Image.open(cand).convert("RGB")
                    iw, ih = im.size
                    sc = min(fw / iw, fh / ih)
                    nw, nh = int(iw * sc), int(ih * sc)
                    im = im.resize((max(1, nw), max(1, nh)))
                    img.paste(im, (fx + (fw - nw) // 2, fy + (fh - nh) // 2))
                    placed = True
                except Exception:  # noqa: BLE001
                    placed = False
            if not placed:
                if draw:
                    draw.rectangle([fx, fy, fx + fw, fy + fh], outline=accent_rgb, width=2)
                    draw.text((fx + 12, fy + 12), str(s.get("figure_ref") or fig)[:40],
                              font=font_body, fill=(120, 130, 145))
                else:
                    _rect_pixels(buf, W, H, fx, fy, fw, 2, accent_rgb)
                    _rect_pixels(buf, W, H, fx, fy + fh, fw, 2, accent_rgb)
                    _rect_pixels(buf, W, H, fx, fy, 2, fh, accent_rgb)
                    _rect_pixels(buf, W, H, fx + fw, fy, 2, fh, accent_rgb)

        y = int(H * 0.22)
        bullets = [str(b) for b in (s.get("bullets") or []) if str(b).strip()]
        for b in bullets[:5]:
            lines = _wrap("• " + b, max(14, int(body_w / 14)))[:3]
            if draw:
                for ln in lines:
                    draw.text((body_x, y), ln, font=font_body, fill=body)
                    y += 24
                y += 8
            else:
                for ln in lines:
                    _rect_pixels(buf, W, H, body_x, y, min(body_w, max(80, int(len(ln) * 11))), 8, body)
                    y += 22
                y += 8
        if draw:
            rgb = img.tobytes()
        else:
            rgb = bytes(buf)
        pages_rgb.append(rgb)
        png = os.path.join(out_dir, f"preview_slide{idx:02d}.png")
        if use_pil:
            img.save(png)
        else:
            write_png(png, W, H, rgb)
        pngs.append(os.path.basename(png))

    pdf_written = False
    if write_pdf_file:
        pdf = os.path.join(out_dir, "preview.pdf")
        write_pdf(pdf, pages_rgb, W, H)
        pdf_written = True
    return {"pdf": "preview.pdf" if pdf_written else "", "pngs": pngs, "pages": len(pages_rgb),
            "backend": "stdlib-layout-preview", "native_render": False,
            "pillow": use_pil, "size_px": [W, H]}


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--outline", required=True)
    ap.add_argument("--template", required=True)
    ap.add_argument("--figures-dir", default="")
    ap.add_argument("--out-dir", required=True)
    a = ap.parse_args()
    import pptx_lib as pl
    res = render(json.load(open(a.outline, encoding="utf-8")),
                 pl.inspect_template_file(a.template), a.figures_dir, a.out_dir)
    print("[stdlib_preview]", json.dumps(res, ensure_ascii=False))


if __name__ == "__main__":
    main()
