# -*- coding: utf-8 -*-
"""Step 1：读取模板事实（版式/占位符/主题字体/主题色/页脚/页面尺寸）。

用法:
    python scripts/inspect_template.py --template input/template.pptx --out work/02_template.json
退出码 0 成功 / 2 模板不可读（此时如实标 invalid，不猜结构）。
"""
from __future__ import annotations

import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import pptx_lib as pl  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--template", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    facts = pl.inspect_template_file(a.template)
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(facts, f, ensure_ascii=False, indent=2)
    if not facts.get("valid"):
        print(f"[inspect_template] 模板不可用: {facts.get('error')}")
        sys.exit(2)
    print(f"[inspect_template] {a.template}: {len(facts['layouts'])} 个版式, "
          f"页面 {facts['slide_width']/914400:.2f}x{facts['slide_height']/914400:.2f}in, "
          f"主题字体 major={facts['theme'].get('major')} minor={facts['theme'].get('minor')}, "
          f"页脚={facts['footer_text'][:48]!r}, 样例页 {facts['sample_slides']}")
    for lay in facts["layouts"]:
        kinds = [p.get("type") or "obj" for p in lay["placeholders"]]
        print(f"   - {lay['name']}  ({lay['part'].split('/')[-1]})  ph={kinds}")


if __name__ == "__main__":
    main()
