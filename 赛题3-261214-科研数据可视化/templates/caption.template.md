# 图 1 图注模板（把 {占位} 替换成实测值；本 Skill 自动生成的 caption.md 结构与此一致）

**图 1｜{一句话标题，说明比较/分布/关系/趋势/构成的对象}。**

**面板与图形元素：** ({id}) {指标显示名}（纵轴：{Label (unit)}）；…
横轴为 {分组/自变量}；{箱线图：中位线=中位数，箱体=IQR（Q1–Q3），须线=1.5×IQR，散点=全部有效个体观测（抖动避免重叠）| 条形图：柱高=组均值，误差线=±1 SD，点=个体观测，柱从 0 基线起算 | 散点：OLS 线+95% 置信带 | 折线：每 x 处均值±1 SD | 直方图：频数+KDE | 热图：Pearson r 色标 [-1,1]}。
误差线/须线定义：{明确写出 SD/SEM/95% CI/1.5×IQR/不适用}；所有散点等面积，不用面积编码数值。

**样本量（n）与缺失/异常值处置：** 原始表 N = {raw} 行；完全重复整行 {dropped} 行按口径 {去重保留首次/仅标记} 处理；进入分析集 n = {kept} 行。缺失单元格 blank = {blank}、sentinel = {sentinel}，全部按变量成对排除、不插补、不把哨兵当真实值。各面板有效 n：({id}) {var}: n = {n_valid}（每组：{g} n=…；排除缺失 {n_missing} 个）。异常值仅按 IQR 规则标记计数、未删除未盖帽。

**统计检验与显著性：** 前提校验（Shapiro-Wilk 正态性、Levene 方差齐性）结果 {通过/不通过} → 主检验 {Kruskal-Wallis H / One-way ANOVA / Welch t / Mann-Whitney U / Pearson&Spearman / 卡方}：统计量 = {值}，p = {值}，效应量 {name} = {值}；两两比较 {Mann-Whitney U + Holm}（0.05 水平）。α = 0.05。

**单位：** {字段} 的单位为 {unit}（来源：数据字典 units）；未声明单位的字段轴标目写作 `unit: not specified in source`，不编造单位。

**数据来源与可复核：** 源表 `{source}`（SHA-256 见 data_prep_report.md）；逐格改动 `data/change_log.csv`（{n} 格），重复行定位 `data/dropped_rows.csv`，缺失登记 `data/missing_report.csv`；绘图数据/代码/计划/统计同源，`code/render_figures.py` 可独立复跑，seed = 20261214，重复运行逐字节一致（verification.json 实测）。

**导出与可读性：** SVG（矢量，文字可编辑）+ PNG {300} dpi + PDF（TrueType 嵌入）；画布 {w}×{h} mm；最小字号 {7.5} pt、最小线宽 0.5 pt；配色 Okabe-Ito（色盲友好）+ 形状/线型/纹理冗余，灰度与红绿色觉障碍模拟可辨（实测见 verification.json）。
