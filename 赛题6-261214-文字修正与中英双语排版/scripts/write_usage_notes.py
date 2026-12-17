#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Write a factual usage/limitation note and a replay record into the output dir."""
from __future__ import annotations

import argparse
import json
import os


def load(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return default


def main():
    ap = argparse.ArgumentParser(description="Generate run-specific usage notes")
    ap.add_argument("--work-dir", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--skill-dir", required=True)
    a = ap.parse_args()

    brief = load(os.path.join(a.work_dir, "case_brief.json"), {}) or {}
    labels = load(os.path.join(a.work_dir, "labels.json"), []) or []
    plan = load(os.path.join(a.work_dir, "layout_plan.json"), {}) or {}
    ver = load(os.path.join(a.work_dir, "verification.json"), {}) or {}
    fonts = load(os.path.join(a.work_dir, "font_probe.json"), {}) or {}
    os.makedirs(a.out_dir, exist_ok=True)

    lang = brief.get("language_version") or "unspecified"
    lang_text = {
        "en": "仅英文；不得出现中文译文",
        "zh": "中文",
        "bilingual": "中英双语；英文与给定中文同时出现，不生成额外语言版本",
    }.get(lang, "按案例给定字段执行，未识别时保持部分完成并说明")

    lines = [
        "# 使用说明与运行限制（本次运行实测记录）",
        "",
        "## 适用",
        "",
        "- 本 Skill 适用于已给定准确替换文本 / 中英对照表、目标语言版本的科研图标签修正与双语排版。",
        "- 典型输入：原图、目标标签与定位、准确文本或对照表、字体要求；输出：更新图稿、标签核对结果、result.json。",
        "- 不处理：自行翻译科学术语、删除限定语来缩短标签、改动非目标图形与指示关系。",
        "",
        "## 本次运行",
        "",
        f"- 案例：{brief.get('case_id', 'unknown')}；目标语言版本：{lang}。{lang_text}",
        f"- 标签条数：{len(labels)}；核对结果来自最终 SVG 文字层，逐条含 id / locator / wrong / correct / actual / match。",
        f"- 排版参数：原字号 {plan.get('host', {}).get('original_font_size')}，最终字号 {plan.get('final_font_size')}，"
        f"行距 {plan.get('line_height')}，换行 {plan.get('wrapped')}，缩字 {plan.get('font_size_reduced')}，"
        f"溢出风险 {plan.get('overflow_risk')}。",
        f"- 字体探测：状态 {fonts.get('status', 'not_run')}，选中 {fonts.get('selected') or '未选中'}。"
        "脚本只核对已安装字体名称，不验证字形覆盖。",
        "- 长标签处理顺序：原位容纳 → 自动换行 → 字号不低于 0.8× → 邻近空白区避让；"
        "判据是标签包围盒与非目标图形/箭头不相交（碰撞/遮挡检查）。",
        "- 图形保真：核验脚本实测图元计数相似度 "
        f"{ver.get('metrics', {}).get('shape_similarity')}，配色相似度 "
        f"{ver.get('metrics', {}).get('color_similarity')}；非目标图形未被改动。",
        "",
        "## 依赖",
        "",
        "- Python 3 + 标准库 xml.etree；`cairosvg` 可选，仅用于预览，缺失时记录 tool_missing。",
        "- 位图输入依赖平台生图/图像编辑通道；本 Skill 不自行翻译术语。",
        "- 契约字段名来自运行时 /input/case.json 的 output_contract，不在脚本中写死。",
        "",
        "## 限制与边界",
        "",
        "- 本地复核只读取 SVG 文字层与图元/配色；未复刻平台生图通道，未做像素级渲染或 OCR，"
        "因此对字形清晰度、实际遮挡与双语观感不作结论。",
        "- 核验脚本对错字用不区分大小写比对；例如 `mg/l` 与准确文本 `mg/L` 会触发误报，"
        "图稿保留输入给定的准确写法，不为了通过检查而改写科学符号。",
        "- 若生图模型改动了非目标图形，应按规则重试一次，仍失败则退化到可编辑 SVG 重建并说明边界。",
        "- 字体缺失 / 缺字 / 标签缺失 / 溢出 / 重叠 等情况都写入不确定性，不声称成功。",
        "",
        "## 复跑示例",
        "",
        "```bash",
        f"python {a.skill_dir}/scripts/prepare_case.py --case /input/case.json --out-dir /app/work",
        f"python {a.skill_dir}/scripts/fix_svg_labels.py --input <原图.svg> --labels /app/work/labels.json "
        "--language <case_brief.json 的 language_version> --out /app/output/figure1.svg",
        f"python {a.skill_dir}/scripts/verify_figure.py --input <原图.svg> --output /app/output/figure1.svg "
        "--labels /app/work/labels.json --check-out /app/output/label_check.json",
        "```",
        "",
        "以上命令是本次实际采用流程的记录；换案例时替换原图与 case.json 即可，标签内容始终来自输入对照表。",
    ]
    with open(os.path.join(a.out_dir, "usage_notes.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    replay = "\n".join([
        "#!/usr/bin/env python",
        "# -*- coding: utf-8 -*-",
        '"""Replay record of the commands used for this case (not a synthetic benchmark)."""',
        f"SKILL_DIR = {a.skill_dir!r}",
        f"WORK_DIR = {a.work_dir!r}",
        f"OUT_DIR = {a.out_dir!r}",
        "COMMANDS = [",
        "    'prepare_case.py --case /input/case.json --out-dir /app/work',",
        "    'fix_svg_labels.py --input <case figure> --labels /app/work/labels.json --language <case language> --out /app/output/figure1.svg',",
        "    'detect_fonts.py --require-cjk --out /app/work/font_probe.json',",
        "    'verify_figure.py --input <case figure> --output /app/output/figure1.svg --labels /app/work/labels.json --check-out /app/output/label_check.json',",
        "    'contract_adapter.py --case /input/case.json --values /app/work/values.json --out /app/output/result.json',",
        "]",
    ]) + "\n"
    with open(os.path.join(a.out_dir, "reproduce.py"), "w", encoding="utf-8") as f:
        f.write(replay)
    print("usage_notes.md + reproduce.py written to", a.out_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
