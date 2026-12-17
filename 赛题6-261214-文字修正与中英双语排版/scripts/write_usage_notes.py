#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Write a factual usage/limitation note and a replay record into the output dir.

Every number written here is read back from the actual run artifacts
(case_brief.json / layout_plan.json / verification.json / font_probe.json);
nothing is asserted that was not measured by this run.
"""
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


def _node_lines(plan: dict) -> list[str]:
    lines = []
    for nd in plan.get("nodes") or []:
        lines.append(
            f"  - text node #{nd.get('node_index')}（{nd.get('mode')}）：锚点 ({nd.get('x')}, {nd.get('y')})，"
            f"字号 {nd.get('original_font_size')}→{nd.get('final_font_size')}，行距 {nd.get('line_height')}，"
            f"换行 {nd.get('wrapped')}，缩字 {nd.get('font_size_reduced')}，溢出风险 {nd.get('overflow_risk')}，"
            f"行：{nd.get('lines')}"
        )
    return lines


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
    metrics = ver.get("metrics", {}) or {}
    checks = ver.get("checks", {}) or {}

    lines = [
        "# 使用说明与运行限制（本次运行实测记录）",
        "",
        "## 适用",
        "",
        "- 本 Skill 适用于已给定准确替换文本 / 中英对照表、目标语言版本的科研图标签修正与双语排版。",
        "- 典型输入：原图、目标标签与定位、准确文本或对照表、字体要求；输出：更新图稿、标签核对结果、result.json。",
        "- 不处理：自行翻译科学术语、删除限定语来缩短标签、改动非目标图形与指示关系。",
        "",
        "## 本次运行（全部取自本次产物，未运行的项目不计入）",
        "",
        f"- 案例：{brief.get('case_id', 'unknown')}；目标语言版本：{lang}。{lang_text}",
        f"- 标签条数：{len(labels)}；核对结果来自最终图稿文字层，逐条含 id / locator / wrong / correct / actual / match。",
        f"- 改写的文字节点数：{plan.get('edited_text_nodes', 'not_run')}；"
        f"未在图中找到、追加到主节点的标签：{plan.get('unmatched_labels', [])}。",
    ]
    lines += _node_lines(plan)
    lines += [
        f"- 字体探测：状态 {fonts.get('status', 'not_run')}，选中 {fonts.get('selected') or '未选中'}。"
        "脚本只核对已安装字体名称，不验证字形覆盖。",
        "- 长标签处理顺序：原位容纳 → 自动换行（优先空格/斜杠/括号边界）→ 字号在 1.0×/0.9×/0.8× 内降级 → "
        "仍放不下则如实记 overflow_risk。中英双语按「英文 (中文)」成对排版，中文不单独拆译。",
        f"- 实测校验：正确文本命中 {metrics.get('correct_hits')}，中文命中 {metrics.get('zh_hits')}，"
        f"错字残留 {metrics.get('wrong_residue')}；图元相似度 {metrics.get('shape_similarity')}，"
        f"配色相似度 {metrics.get('color_similarity')}；核对一致 {checks.get('labels_matched')}/{checks.get('labels_total')}。",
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
        "- 错字残留扫描在屏蔽每个标签的准确文本与给定中文之后按大小写敏感进行，"
        "因此像 `mg/l` → `mg/L` 这类仅大小写不同的科学符号修正不会被误报为残留。",
        "- 若生图模型改动了非目标图形，应按规则重试一次，仍失败则退化到可编辑 SVG 重建并说明边界。",
        "- 字体缺失 / 缺字 / 标签缺失 / 溢出 / 重叠 等情况都写入不确定性，不声称成功。",
        "",
        "## 复跑示例",
        "",
        "```bash",
        f"python {a.skill_dir}/scripts/prepare_case.py --case /input/case.json --out-dir /app/work",
        f"python {a.skill_dir}/scripts/fix_svg_labels.py --input <原图.svg> --labels /app/work/labels.json "
        "--language <case_brief.json 的 language_version> --out /app/output/figure1.svg "
        "--layout-plan /app/work/layout_plan.json",
        f"python {a.skill_dir}/scripts/verify_figure.py --input <原图.svg> --output /app/output/figure1.svg "
        "--labels /app/work/labels.json --language <同上> --check-out /app/output/label_check.json "
        "--report-out /app/work/verification.json",
        "```",
        "",
        "以上命令是本次实际采用流程的记录；换案例时替换原图与 case.json 即可，标签内容始终来自输入对照表。",
    ]
    with open(os.path.join(a.out_dir, "usage_notes.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    replay = "\n".join([
        "#!/usr/bin/env python",
        "# -*- coding: utf-8 -*-",
        '\"\"\"Replay record of the commands used for this case (not a synthetic benchmark).\"\"\"',
        f"SKILL_DIR = {a.skill_dir!r}",
        f"WORK_DIR = {a.work_dir!r}",
        f"OUT_DIR = {a.out_dir!r}",
        "COMMANDS = [",
        "    'prepare_case.py --case /input/case.json --out-dir /app/work',",
        "    'detect_fonts.py --require-cjk --out /app/work/font_probe.json',",
        "    'fix_svg_labels.py --input <case figure> --labels /app/work/labels.json --language <case language> "
        "--out /app/output/figure1.svg --layout-plan /app/work/layout_plan.json',",
        "    'verify_figure.py --input <case figure> --output /app/output/figure1.svg --labels /app/work/labels.json "
        "--language <case language> --check-out /app/output/label_check.json --report-out /app/work/verification.json',",
        "    'write_usage_notes.py --work-dir /app/work --out-dir /app/output --skill-dir <skill dir>',",
        "    'contract_adapter.py --case /input/case.json --values /app/work/values.json --out /app/output/result.json',",
        "]",
    ]) + "\n"
    with open(os.path.join(a.out_dir, "reproduce.py"), "w", encoding="utf-8") as f:
        f.write(replay)
    print("usage_notes.md + reproduce.py written to", a.out_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
