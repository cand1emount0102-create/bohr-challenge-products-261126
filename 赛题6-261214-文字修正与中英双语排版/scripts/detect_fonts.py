#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Probe available CJK-capable fonts; never claim a font exists without checking."""
from __future__ import annotations

import argparse
import json
import os
import subprocess

CANDIDATES = ["Microsoft YaHei", "SimHei", "Noto Sans CJK SC", "Noto Sans SC",
              "WenQuanYi Micro Hei", "PingFang SC", "Arial Unicode MS", "DejaVu Sans"]


def available_fonts() -> set[str]:
    found: set[str] = set()
    try:
        out = subprocess.run(["fc-list", ":", "family"], capture_output=True,
                             text=True, timeout=10).stdout
        for line in out.splitlines():
            for part in line.split(","):
                found.add(part.strip())
    except (OSError, subprocess.SubprocessError):
        pass
    for root in ("C:/Windows/Fonts", "/usr/share/fonts", "/System/Library/Fonts"):
        if os.path.isdir(root):
            for dirpath, _, files in os.walk(root):
                for f in files:
                    found.add(os.path.splitext(f)[0])
                if dirpath.count(os.sep) - root.count(os.sep) > 3:
                    continue
    return found


def main():
    ap = argparse.ArgumentParser(description="Detect available CJK fonts")
    ap.add_argument("--require-cjk", action="store_true")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    have = available_fonts()
    hits = [f for f in CANDIDATES if any(f.lower() in h.lower() for h in have)]
    result = {
        "cjk_required": a.require_cjk,
        "cjk_font_available": bool(hits),
        "selected": hits[0] if hits else None,
        "candidates_checked": CANDIDATES,
        "status": "ok" if (hits or not a.require_cjk) else "font_missing",
        "note": "Probe only checks installed font names; glyph coverage is not verified by this script.",
    }
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(result["status"], "selected=", result["selected"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
