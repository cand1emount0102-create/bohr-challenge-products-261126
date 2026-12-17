#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Optional SVG -> PNG preview. Missing renderer is reported, never fabricated."""
from __future__ import annotations

import argparse
import json
import os


def main():
    ap = argparse.ArgumentParser(description="Render a preview if a renderer is available")
    ap.add_argument("--svg", required=True)
    ap.add_argument("--png", required=True)
    ap.add_argument("--report", default=None)
    a = ap.parse_args()
    status = {"rendered": False, "tool": None, "error": None}
    try:
        import cairosvg  # type: ignore
        cairosvg.svg2png(url=a.svg, write_to=a.png)
        status.update(rendered=True, tool="cairosvg")
    except Exception as e:  # noqa: BLE001
        status["error"] = f"{type(e).__name__}: {e} (tool_missing or render_failed)"
        status["tool"] = "cairosvg unavailable"
    if a.report:
        with open(a.report, "w", encoding="utf-8") as f:
            json.dump(status, f, ensure_ascii=False, indent=2)
    print(json.dumps(status, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
