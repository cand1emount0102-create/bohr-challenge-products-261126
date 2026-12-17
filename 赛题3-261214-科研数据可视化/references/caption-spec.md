# 独立图注规范（caption）

> 对应 `scripts/make_caption.py`；图注数字与 `stats/summary_stats.json`、`stats/*.csv` 同源；
> `verify_figure.py` 会用独立重算值核对图上 n/p/r，图注与统计表不一致视为缺陷。
> 验收标准：**把图单独拷走、不读正文，也能从图注知道"画了什么、每组多少样本、误差线/箱线是什么、做了什么检验、单位是什么、数据怎么清洗"**。

## 1. 必含七要素（任意图型都不得缺）

| # | 要素 | 写法示例（英文/中文均可，本 Skill 默认随任务语言） | 常见不合格 |
|-|-|-|-|
| 1 | 图号 + 结论式标题 | **图 1｜按物种比较四个形态测量指标的分布。** | 只写"图1" |
| 2 | 面板与图形元素 | (a) Sepal length（纵轴：Sepal length (cm)）；箱体=IQR（Q1–Q3），中位线=中位数，须线=1.5×IQR，散点=全部有效个体观测 | "箱线图如图" |
| 3 | 样本量 n（总分与每组/面板） | 原始 N=153 行；去重 4 行后 n=149；各面板有效 n=(a)149（每组 …）…；缺失 blank=6/sentinel=4 格成对排除、不插补 | 只写总 n；不写每组 n |
| 4 | 误差线/箱线定义 | 误差线 = ±1 SD（标准差，不是标准误或 95% CI）；须线=1.5×IQR；置信带=回归线 95% 置信带；不适用误差线的图型要明说 | 只写 "error bars" 不定义；把 SD 写成 SEM |
| 5 | 统计检验 + p 值 + 效应量 | 先 Shapiro-Wilk 正态性 + Levene 方差齐性；据此选 Kruskal-Wallis（H=…, p<0.001, ε²=…）或 ANOVA/Welch t/Mann-Whitney U；两两比较 Mann-Whitney U + Holm 校正（表见 stats/pairwise_tests.csv） | 只写 "p<0.05 显著" |
| 6 | 单位来源 | 单位取自数据字典：cm / MPa / day；材料未声明单位时轴标目写 `unit: not specified in source` 且图注明说"不编造单位" | 凭印象补单位 |
| 7 | 清洗口径与可复核 | 源表路径+哈希；change_log 改动格数；dropped_rows 行数；missing_report；绘图数据/代码/计划/统计同源；seed、无日期元数据、逐字节复跑一致 | 只写"已清洗" |

## 2. 分图型补充

- **box_strip / bar_error**：逐面板列出 `(id) variable: 有效 n = X（每组 n=…；排除缺失 Y 个）`；说明异常值只标记不删、未盖帽；
  水平条形图注明"柱从 0 基线起算，按均值降序"及类别过多时的布局理由。
- **scatter_trend**：给 Pearson r + Fisher z 95% CI + p、Spearman ρ + p（稳健性对照）、OLS 斜率/截距/R²、
  正态性 p；如有分组，逐组给 n/r/p；x 用 log10 时明确说"x 轴为 log10 刻度"；提醒相关≠因果。
- **heatmap_corr**：Pearson r、色标固定 [-1,1]、格内两位小数双编码、成对完整观测 n 范围、附 Spearman 稳健性对照表；不画星号以免与色标混淆。
- **line_series**：每 x 处重复数、误差线 = ±1 SD、日期轴时区不猜测、趋势 Spearman ρ/p；无重复时明说"每点仅 1 个观测，不画误差线"。
- **histogram_density**：分箱规则（FD/Sturges）与箱数、纵轴=观测数、KDE 按箱宽缩放、均值/SD/中位数、不适用误差线。
- **stacked_bar**：按组归一化百分比、段内百分比阈值 6%、列联表卡方 χ²/df/p 与 Cramér's V、最小期望频数<5 时提示卡方近似可能不可靠。

## 3. 模板（可拷贝改写）

```markdown
**图 1｜{一句话标题}。**
**面板与图形元素：** (a) …（纵轴：…）；(b) …。横轴为 …；图形元素含义（箱体/须线/散点/误差线/置信带/色标）。
**样本量（n）与缺失/异常值处置：** 原始 N=…；去重 … 行；分析集 n=…；缺失 blank=… / sentinel=… 格按变量成对排除、不插补；各面板 n 与每组 n=…；异常值只按 IQR 标记、未删未盖帽。
**统计检验与显著性：** 前提检验（Shapiro-Wilk/Levene）→ 选用检验(统计量, p, 效应量)；两两比较方法+校正；显著水平 0.05。
**单位：** 字段=单位（来自 data_dictionary）；未声明单位的字段如实写"未声明，不编造"。
**数据来源与可复核：** 源表+locator；change_log/dropped_rows/missing_report；代码与数据同源可复跑（seed）。
**导出与可读性：** SVG（可编辑文字）+ PNG 300 dpi + PDF（字体嵌入）；画布 … mm、最小字号 … pt、配色 Okabe-Ito + 形状/线型/纹理冗余（灰度/红绿色觉障碍可辨实测见 verification.json）。
```

## 4. 自查

- [ ] 图注里的每个数字与 `stats/summary_stats.csv` / `hypothesis_tests.csv` / `pairwise_tests.csv` 一致
- [ ] 含 n（每组）与误差线/箱线定义；不适用误差线的图型写明
- [ ] 含统计检验名 + p + 效应量；未做检验时明说原因（单组/数据不足）
- [ ] 单位有出处或明确"未声明"
- [ ] 不出现"平台得分""已验证 Photoshop 打开"等未实测/编造表述


## 自动生成的排序表
- `stats/effect_size_ranking.csv`：多指标分组比较按效应量（η²/ε²/Cohen's d）降序；图注给出前 3 关键指标并注明不等同因果/分类性能。
- `stats/correlation_with_target.csv`：目标变量与各数值变量的 Pearson r 与成对 n（按 |r| 降序）；图注同步列出前 5。
- 两张表均由已通过独立复核的统计量生成，不手填。


## 显著性标注（与图一致）
- 箱线图面板 ≤6 且 2–5 组：正文写明星号阈值、校正方法（Holm）与精确 p 表位置（`stats/pairwise_tests.csv`）；两组则写明主检验 p。
- >6 面板的小多图：写明未画括号的原因（防遮挡）与数值所在表。
