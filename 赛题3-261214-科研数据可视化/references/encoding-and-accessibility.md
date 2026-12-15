# 视觉编码与可及性（可读、色盲友好、灰度可辨）

> 对应 `scripts/theme.py`（可复用主题与颜色科学函数）与 `scripts/render_figures.py`。
> 目标：每个视觉通道都对应明确的源字段/统计量；缩放到单栏宽度仍可读；灰度打印与红绿色觉障碍下仍能区分系列。

## 1. 通道映射（`encoding.json` 必须逐项给出）

| 通道 | 本 Skill 的用法 | 禁止/注意 |
|-|-|-|
| 位置（x/y） | 分类→x 位置；连续值→y 位置（各面板独立纵轴、带单位）；散点 x/y 为两个连续变量；时间→x 轴有序 | 不把无序分类放连续轴；不截断柱形基线（柱状图 ylim 从 0 起） |
| 颜色 | Okabe-Ito 8 色色盲友好配色，顺序为 blue→purple→vermillion→green→orange→sky→black→yellow（前 3 类仅靠颜色即可满足灰度 ΔE≥5 与 CVD ΔE≥4）；箱体填充用原色混白 72%（文字/边线仍用原色） | 不靠色相单独区分；>8 类时颜色循环但必须有形状/线型/纹理或直接标签 |
| 形状（marker） | 8 种标记（o/s/^/D/v/P/X/*）按类别分配；散点、箱线图散点、条形图散点一致 | 散点等面积（面积不编码数值，避免夸大差异） |
| 线型 | 8 种线型（实/虚/点划/点/自定义 dash）用于折线与多组拟合线 | 不用线粗编码连续量 |
| 纹理（hatch） | 堆叠条形按构成类别给纹理（`///`、`...`、`xx` 等） | 堆叠段内百分比 ≥6% 才标注，避免重叠 |
| 分面 | 多指标→每指标独立面板（单/双/三/四/六）；长表→按指标列分面；每面板标 `(a)(b)…` | 量纲差异大的指标不用双 y 轴 |
| 误差线/带 | 箱线须线=1.5×IQR；条形=±1 SD；折线=每 x 重复观测±1 SD；散点=95% 置信带 | 不把 SD 标成 SEM/95% CI；不适用时空缺须明说并写入 caption/encoding |
| 图例 | 多类别统一底部居中；图例条目=类别色+形状（箱线/条形还附"box=IQR; whisker=1.5×IQR"或"error bar = ±1 SD"说明） | 图例不遮挡数据；类别直接标签与图例至少有一种 |
| 色标 | 热图固定 vmin=-1, vmax=1，蓝-白-朱红发散色盲友好；色条标签 `Pearson r (dimensionless)`，刻度 -1/-0.5/0/0.5/1 | 不按数据自缩放色标；不省略刻度单位/含义 |

## 2. 可及性实测（`verify_figure.py` 的 accessibility 检查）

- **灰度可辨**：`grayscale = sRGB luminance → 灰`，对每对类别色计算 CIE76 灰度色差 `ΔE*ab`，
  阈值 `min_grayscale_delta_e ≥ 5.0`（低于则记录低对比对数量）；
- **色觉障碍**：用 Machado et al. (2009) 严重度 1.0 的 deuteranopia / protanopia 矩阵在线性 RGB 上模拟，
  计算模拟后每对类别色的 `ΔE*ab`，阈值 `≥ 4.0`；
- **形状/线型冗余**：类别标记全部唯一时视为有冗余；组合判定
  `pass = (色差均达标) or (形状/线型冗余唯一)`；对水平条形等以坐标轴直接标签识别类别的图型，
  仍要求所有类别标签出现在 SVG 文本层（`direct_labels_all_present=true`），不能只靠颜色；
- 实测结果写入 `output/verification.json`（`min_grayscale_delta_e / min_deuteranopia_delta_e /
  min_protanopia_delta_e / pairs`）；若不达标且无冗余 → `status=partial` 并改进配色/冗余。

> 实测（v2 起的配色顺序，前 3 类 blue/purple/vermillion）：灰度最小 ΔE≈6.6（≥5），deuteranopia≈22.5、protanopia≈24.6（≥4），
> 即不依赖形状也能通过；4 类起最小灰度 ΔE≈3.1，此时形状/线型/纹理唯一作为冗余，`pass` 仍为真（`selftest t18` 实测）。

## 3. 排版与尺寸

- 字体：优先数据字典英文标签 + Arial（跨环境稳定）；若轴标签/刻度/图例含中文，按
  Microsoft YaHei → SimHei → PingFang SC → Noto Sans CJK SC → Noto Sans SC → DejaVu Sans 探测可用字体并回退，
  实际字体与 `cjk_ok` 写入 `figure_meta.json`；缺中文字体时 `warnings` 告警并 `status=partial`，不静默变方块。
- 字号（pt）：图内基础 9、刻度 8、轴标目 9、面板标题 9、图例 8、注释 8、组 n 标签 7.5；**全局最小 ≥7 pt**。
- 线宽（pt）：数据线 1.1、误差线 0.9、坐标轴 0.7、网格 0.4（浅灰 `#DDDDDD`）、中位线 1.2；**最小 ≥0.5 pt**。
- 画布：单栏 89 mm、双栏 170 mm（热图 120×108 mm，水平条形高度随类别数 5.4 mm/类）；面板越多用双栏；
  留白按布局手工计算（不用 `bbox_inches='tight'`，保证画布物理尺寸精确、验证脚本可实测像素）。
- 轴与网格：去掉上/右边框（heatmap 保留矩阵边框）；仅 y 向浅网格（散点两向）；刻度朝外 3 pt；负号用 ASCII `-`。

## 4. 可复用

- `theme.py` 可被其他绘图脚本直接 `import`：`apply_style(font)`、`PALETTE`、`MARKERS`、`LINESTYLES`、
  `HATCHES`、`assign_channels(n)`、`accessibility_report(colors, markers)`、`simulate_cvd(hex, kind)`。
- 默认主题参数见 `templates/style.palette.json`；改主题只改配置/常量，不散落在各图函数里。
