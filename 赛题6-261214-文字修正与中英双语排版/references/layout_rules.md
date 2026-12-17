# 排版、字体与生图提示词规则（Q6）

> 本文件是 `SKILL.md` 的细则。所有参数都是**通用策略**，不含任何案例专属字符串。

## 1. 文字宽度与换行

- 估算宽度：`ASCII/拉丁字符 ≈ 0.55 × 字号`，`中日韩字符 ≈ 1.0 × 字号`，空格按 0.3×。
- 可用宽度取 `min(原文本框宽度, 所在图框右边界 - 原文本框左边界 - 边距)`；没有图框时用 `画布宽度 - x - 20`。
- 换行点顺序：空格 → `/` → 括号前 → 中文词边界 → 字符断点。
- 中英对照优先写成 `给定英文 (给定中文)`；一行放不下时中文另起一行并缩进，保持英文与中文相邻。
- **禁止**删除 scientific qualifier（如 `trace`、`~`、`±`、单位前缀）来缩短文本；宁可换行或缩小字号。

## 2. 字号与避让

1. 保留原始 `x/y` 锚点，先尝试原字号。
2. 文本块高度超过可用高度时，字号依次试 `1.0× → 0.9× → 0.8×`，下限 0.8×。
3. 仍放不下：在目标标签周围空白区平移，平移量不超过字号的 2 倍，且不得跨越图框或数据点。
4. 碰撞判据：标签包围盒与任何**非目标**图形/箭头包围盒相交，或与另一标签相交，即判不合格；先缩小字号再移位。
5. 每一次降级（换行/缩字/移位）都写入 `layout_plan.json`，字段含原因与前后参数。

## 3. 字体

- 显式记录目标 `<text>` 的 `font-family`、`font-size`、行距（默认 `1.25 × 字号`）。
- 中文候选顺序（逐个探测，取第一个能覆盖所需字形者）：
  `Microsoft YaHei` → `SimHei` → `Noto Sans CJK SC` → `Noto Sans SC` → `Source Han Sans SC` → `WenQuanYi Micro Hei` → `Arial Unicode MS` → `DejaVu Sans`（后者常缺 CJK，仅作最后退化）。
- 探测不到 CJK 字体时：记录 `font_missing`，不要输出方块字后声称成功；维持原文字层并标 `partial`。
- SVG 写出时注册默认命名空间，避免 `<ns0:svg>` 导致文字层解析失败。

## 4. 位图输入：生图 / 图像编辑提示词模板

```
Task: edit ONLY the indicated text labels in the supplied scientific figure.
Language version: <from case: en | zh | bilingual>. Use ONLY the provided exact strings:
  <id> | replace "<wrong>" with "<correct>" | zh: "<given zh or none>"
Preservation contract (mandatory):
  - Do not change any non-target shape, data point, line, arrow direction, color,
    line width, axis, legend symbol, or background.
  - Do not add, remove, translate, paraphrase, or shorten scientific qualifiers.
  - Do not create a second language version; output only the version requested above.
Layout:
  - Keep the original label position; wrap long labels at natural boundaries.
  - If needed, reduce font size down to 0.8x; avoid overlap with graphics.
  - Keep text sharp and fully inside the canvas.
Return: the edited image plus a structured list of the exact text strings actually rendered.
```

生成后必做：

1. 用核验脚本或可见文字层逐条比对**实际渲染**的文字；返回的结构化清单只是辅助证据，不能替代图上读数。
2. 检查非目标图形：对比生成前后形状/颜色/箭头；明显漂移则重试一次（提示词加强保真条款）。
3. 仍不合格：退化到可编辑 SVG 重建（按原图坐标/颜色重建，只重画必要的图形骨架），并在 `uncertainty` 写明"使用重建路径，非原位编辑"。
4. 禁止输出未要求的额外语言版本。

## 5. 常见失败模式

| 现象 | 根因 | 处置 |
|-|-|-|
| 错字仍在图上 | 只改了 subtitle/说明，没改目标文字层 | 重新定位目标 `<text>` 并核验 |
| 中英混排溢出图框 | 直接拼接长字符串 | 先换行，再缩字号，最后才小幅移位 |
| 中文变方框 | 未探测 CJK 字体 | 按 §3 回退；仍缺则 `font_missing` + `partial` |
| 英文图出现中文 | 按提问语言擅自翻译 | 只使用 `correct`，去掉给定中文 |
| 图形/箭头被改动 | 生图模型重画整图 | 重试并加强保留条款；退化 SVG 重建 |
| 单位大小写错 | 把 `mg/L` 写成 `mg/l` 等 | 严格逐字符使用输入给定文本 |
