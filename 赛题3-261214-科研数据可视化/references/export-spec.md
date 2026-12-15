# 导出规范与确定性（SVG / PNG / PDF）

> 对应 `scripts/theme.py`、`scripts/render_figures.py` 与 `scripts/verify_figure.py`（export_spec / reproducible 检查）。
> 目标：图件可直接进投稿/正式报告（矢量、嵌入字体、≥300 dpi、栏宽匹配、文字可编辑可核对），
> 且同一份输入重复运行**逐字节一致**。

## 1. 导出规格默认值

| 项 | 默认 | 说明 / 任务材料覆盖 |
|-|-|-|
| 格式 | `svg` + `png` + `pdf` | SVG/PDF 矢量；PNG 位图预览/投稿备用 |
| PNG dpi | 300 | 任务文本出现 "600 dpi" → `export.png_dpi=600`；`verify_figure` 实测 PNG 像素 = 画布英寸×dpi（±2 px）与 dpi 元数据 |
| 画布宽 | 单栏 89 mm / 双栏 170 mm | 单面板默认单栏；多面板双栏；任务含"单栏/single column"→89 mm，"双栏"+单面板→170 mm；热图 120 mm；水平条形 89 mm |
| 画布高 | 单面板 82 mm（散点 84 / 折线 86），2 面板 78、3 面板 72、4 面板 132、6 面板 190 mm；水平条形 `22 + 5.4×类别数` mm | 保证 2 行刻度标签/旋转日期/底部图例不重叠 |
| 最小字号 | ≥7 pt | 刻度 8、轴标 9、注释 8、组 n 标签 7.5 |
| 最小线宽 | ≥0.5 pt | 网格 0.4 pt 是浅色背景网格（非数据线），数据线 ≥0.9 pt；`style.min_linewidth_pt=0.5` |
| SVG 文字 | `svg.fonttype='none'` → `<text>` 文本层可编辑、可被验证脚本逐元素核对 | 不转路径 |
| PDF 字体 | `pdf.fonttype=42`（TrueType 嵌入） | `verify_figure` 实测 PDF 字节含 `/FontFile2` 或 `/FontFile` |
| 配色 | Okabe-Ito 色盲友好，见 encoding-and-accessibility.md | 主题外置于 `theme.py` / `templates/style.palette.json` |

## 2. 确定性（换台机器/重复运行不漂移）

1. **固定随机种子** `SEED=20261214`：箱线/条形散点抖动使用 `numpy.random.default_rng(SEED + 面板/组偏移)`，不依赖全局随机状态；
2. **固定 SVG hashsalt**：`rcParams['svg.hashsalt']="viz-skill-20261214"`，避免 SVG clipPath id 随机化；
3. **去掉时间元数据**：`savefig(..., metadata={"Date": None, "Creator": None})`，`SOURCE_DATE_EPOCH` 固定为 `1797000000`（PDF CreationDate 固定）；
4. **不使用 `bbox_inches='tight'`**：画布物理尺寸 = 计划中的 width_mm/height_mm（四舍五入到像素），页边距手工设置，避免因字体/环境差异自动裁切；
5. **自检**：`verify_figure.py` 用 `output/code/render_figures.py` 重跑一遍到临时目录，对 SVG/PNG/PDF 做 SHA-256 逐字节比较，结果写 `verification.json.determinism`；
6. 数据/统计/图注/代码全部落盘到 `output/`，后续复核不需要原始 Skill 目录（`output/code` 自带 theme.py 副本）。

## 3. 版面留白与防重叠

- 图例统一底部居中（`fig.legend(bbox_to_anchor=(0.5, 0.012))`），单栏宽度下最多 2 列；多面板共享一个图例；
- 箱线/条形 x 刻度标签两行（类别名 + `(n=…)`），底部留白 0.31（单栏）或 0.175（2×2）；
- 折线日期轴旋转 25° 且底部留白 0.30；水平条形类别单行 `name (n=…)` 并留左 0.30；
- 不写图内总标题（期刊惯例由图注标题承担），面板标题两行：`(id) 指标名` + `n = …; 检验 p`；
- 任何文字不超出画布：`verify_figure` 的 svg 文本层检查确保轴标目/单位/图例/面板编号/n/p 都在 `<text>` 中且为期望格式化值。

## 4. 导出失败处置

- 每种格式逐个 `savefig`，如某格式因环境（缺后端/权限）失败：其余格式保留并在 `artifacts` 如实登记，
  失败格式写 `uncertainty`，`status=partial`；不声称"已导出 TIFF/已嵌入字体"等未实测结论。
- 图件是运行时产物：留在 `/app/output/figures/`，**不要放入提交包**（提交包含 png/pdf 会整份不合法）。
