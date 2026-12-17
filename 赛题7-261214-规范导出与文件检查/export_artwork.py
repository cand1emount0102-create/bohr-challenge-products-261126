#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""根目录入口：兼容"export_artwork.py <要求.json> <作图脚本.py> <输出目录>"直接调用。

实际实现位于 scripts/export_artwork.py（自包含，无相对依赖）。
"""
import runpy
import sys
from pathlib import Path

TARGET = Path(__file__).resolve().parent / "scripts" / "export_artwork.py"
sys.argv[0] = str(TARGET)
runpy.run_path(str(TARGET), run_name="__main__")
