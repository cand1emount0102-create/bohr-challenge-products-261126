---
name: scientific-data-visualization
description: 科研数据可视化技能（从原始数据表到可投稿图件、绘图代码与独立图注）。当输入是含缺失/哨兵（如 -999）/重复记录/类别写法不一致的科研表格（CSV/TSV/TXT/无表头 `.data`/XLSX/XLS/SQLite/JSON，宽表或长表、中英文列名），需要按数据结构与分析目的选择图型、做视觉编码与标注、输出 SVG/PNG/PDF 发表级图件、可复跑绘图代码、独立可读图注（n/误差线/检验/单位）与 result.json 时使用。不插补缺失、不编造单位、不删除异常值；图型推荐须给出理由与被拒图型原因。
---

# 科研数据可视化：从数据表到可投稿图件

面向"科研表格 + 任务说明（+ 数据字典/材料）+ 输出契约"这一类输入：
先把数据口径说清楚（缺失/哨兵/重复/类别写法怎么处理并留痕），再选图型、定编码、算统计、
出矢量图件与独立图注，最后用独立复核确认"图上的每个元素都能对回源数据、换台机器能逐字节重跑"。

## 0. 什么时候用 / 不用

**用**：给了数据表与作图问题/目的，要求产出**真实图件 + 绘图代码 + 图注 + 视觉编码说明**，
并且要能复核（坐标轴/单位/图例/误差线/显著性/色标与源数据一致）。

**不用**：
- 只要求"建议用什么图"的文字问答（本 Skill 直接出图，不止给建议）；
- 统计建模创新/实验设计/论文写作/图像后期美化（不做）；
- 没有任何数值字段且任务不是构成/计数描述（会如实 `status=failed`，不产假图）。

## 1. 运行时事实（每次先确认，不要凭记忆）

1. 输入在 `/input`：`case.json`（含 `output_contract`）、`task.md`、数据表、可能的数据字典/材料与 SQLite 库。
   支持 CSV/TSV/TXT/无表头 `.data`（自动识别表头）、XLS/XLSX、SQLite、记录型 JSON；长表头（如
   `Cement (component 1)(kg in a m^3 mixture)`）会按数据字典字段自动对齐并提取"表头明确写出的单位"。
2. `output_contract` 字段**逐案例变化**；`result.json` 必须覆盖它列出的全部字段（含 `case_id`）。
   **不要写死字段名**——用 `scripts/align_contract.py` 按语义槽落位。
3. 运行产物写 `/app/output`，中间件写 `/app/work`；提交包只收文本，运行时图件/PDF 不进提交包。
4. 预算：64 次模型请求 / 900 秒 / 单次响应 16384 tokens（整题 3 案例）。**一条命令跑完**（`run_case.py`）最省预算；
   不要逐行读大 CSV 或每次重跑自测。
5. 脚本在**本 SKILL.md 同目录的 `scripts/`**。每个 bash 块都先写
   `SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"`（当前环境若装在别处，把值换成 SKILL.md 实际所在目录）。

## 2. 硬规则（违反即扣分；编号供自查引用）

- **H1 先读契约与材料，不假设**：读 `case.json` 的 `output_contract`、`task.md`、数据字典（字段语义/单位/类别/QC 规则）。
  不猜文件名、不猜字段名、不猜单位；找不到就记 `uncertainty`。
- **H2 不编造**：不插补缺失、不把哨兵（`-999/-9999/9999/-1e9`）当真实值、不删除/盖帽异常值、不编造单位、
  不编造没跑过的检查或分数。单位优先取数据字典 `units/unit`，其次取任务材料中明确写出的"字段（单位）"；
  两边都没有时轴标目如实写 `unit: not specified in source` 并进 `uncertainty`。
- **H3 先定数据口径再画图**：缺失区分 `blank`（空串）与 `sentinel`（哨兵），只排除不填补（按变量成对排除）；
  分类写法空白/大小写不一致按字典标准类别归一，逐格写 `change_log`；完全重复整行按材料声明口径处理
  （材料要求去重则保留首次并逐行登记 locator；未声明时宽表默认去重、窄表默认仅标记，均在报告与 `uncertainty` 写明）。
- **H4 图型由"数据结构 × 分析目的"决定**：并记录**推荐理由**与**被拒图型及原因**（如饼图不用于无序分类比较、
  时间序列不画并列柱、柱形图从 0 基线、多指标用分面不用双轴）。**若任务文本显式点名图型（箱线图/柱状图/散点图/
  热图/折线图/直方图/堆叠图），在数据结构允许时优先满足显式要求**并记录覆盖理由；不允许时保留自动图型并写明冲突。
  规则见 `references/chart-selection.md`。
- **H5b 显著性标注可读**：箱线图（面板 ≤6、2–5 组）在组上方画两两比较括号与星号（*** p_adj<0.001 / ** <0.01 /
  * <0.05 / ns；三组及以上基于 Mann-Whitney U + Holm 校正，两组为主检验 p），图注写明星号阈值与精确 p 表位置；
  多指标小多图（>6 面板）为防遮挡不画括号，精确值仍在统计表。
- **H5 视觉编码一一对应**：位置/长度/颜色/形状/面积/分面/误差线/图例/色标都必须映射到明确源字段或统计量；
  图上的 n、p 值、r、中位数/IQR、矩阵系数与 `stats/summary_stats.csv` 同源，验证脚本独立重算一致。
- **H6 误差线定义写清楚**：箱线图=中位线/IQR 箱体/1.5×IQR 须线/全观测散点；条形图=均值±1 SD；
  散点=OLS 线+95% 置信带；折线=每 x 处重复观测均值±1 SD；直方图与热图不适用误差线须明说。
  绝不把 SD 写成 SEM 或 95% CI。
- **H7 可读性与可及性**：Okabe-Ito 色盲友好配色 + 形状/线型/纹理冗余（灰度打印仍可辨）；
  字号 ≥7 pt、线宽 ≥0.5 pt；单栏 ≈89 mm / 双栏 ≈170 mm 画布；柱形不截断基线；类别过多改水平条形。
- **H8 图注可独立阅读**：图注必须包含：图号与标题、面板描述、**样本量 n（每组/每面板）**、
  **误差线/箱线定义**、**统计检验与 p 值/效应量**、**单位**、清洗口径（原始 N/去重/缺失排除、不插补）、
  数据来源 locator 与导出规格。
- **H9 过程可复核、可复跑**：清洗改动逐格留痕（old→new+rule_id+源定位）；作图数据/代码/计划/统计
  一起写入 `/app/output`；固定 seed、固定 svg hashsalt、固定 `SOURCE_DATE_EPOCH`、无日期元数据，
  重复运行 SVG/PNG/PDF **逐字节一致**（`verification.json` 实测）。
- **H10 异常诚实处置**：空表/无数值/全列缺失/样本量不足/类别过多/字体缺失/导出失败/权限不足都要有确定降级，
  且 `status=partial` 或 `failed` + `uncertainty` 写明；已验证通过才写 `success`。

## 3. 步骤（LLM 负责审阅与决策，脚本负责确定性执行）

### 快速路径（推荐，一次命令出全部产物）
```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
python "$SKILL_DIR/scripts/run_case.py" --input /input --work /app/work --out /app/output
```
它会按 `/input/case.json` 的 `output_contract` 自动落位并写完 `/app/output/result.json`。
只有需要人工改图型/字段（`--plan my_plan.json`）或排查失败时，才走下面拆分步骤（仍用 `/app/work` 绝对路径）。

### Step 1 读契约 + 发现输入
```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
python "$SKILL_DIR/scripts/discover_inputs.py" --input /input --work /app/work
```
- 按内容识别：`case.json`（契约）→ `task.md`（任务文本）→ 主表（CSV/TSV/XLSX/SQLite/JSON）→ 数据字典（JSON/YAML/MD）。
- 读 `work/01_contract.json` 列出契约字段作为交付清单；读 `work/data_dictionary.json` 的单位/标签/类别/QC 规则。

### Step 2 确认口径 + 审阅图象计划（关键判断在这步）
```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
python "$SKILL_DIR/scripts/prepare_data.py" --work /app/work          # 可选 --keep-duplicates
python "$SKILL_DIR/scripts/plan_chart.py" --work /app/work            # 生成 /app/work/plot_plan.json
```
- 默认计划由"数据结构 × 任务关键词"自动给出；**你必须读 `work/task_text.md` 与 `work/plot_plan.json` 审阅**：
  图型是否回答了任务问题？所画指标/分组是否正确？单位/标签是否正确？
- 若任务有特定要求（指定指标/分组/图型/栏宽/dpi），用 `--plan my_plan.json` 覆盖
  （最小示例：`{"chart_type":"box_strip","x":"group_col","y":["m1","m2"],"title":"..."}`，
  完整 schema 见 `templates/plot_plan.template.json`）。
- 低基数整数列（如 `class=1/2/3`）只有在字典声明 categories 或列名像分组词时才当分组；
  否则保持连续测量，避免误把数值编码当类别。

### Step 3 一条命令出全部产物（与快速路径相同，可带自定义计划）
```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
python "$SKILL_DIR/scripts/run_case.py" --input /input --work /app/work --out /app/output
```
内部顺序固定：`discover → prepare → plan → compute_stats → render → 发布代码/数据 → caption/encoding →
独立复核 verify → 按契约落位 result.json`。可选：`--plan my_plan.json`、`--keep-duplicates`。

### Step 4 读复核报告，决定交付状态
- 打开 `/app/output/verification.json`：9 类检查（文件/导出规格/SVG 文字层/统计重算/注释一致/行数守恒/可及性/契约/可复跑）。
  任一项不过：`status=partial` + `uncertainty` 列出失败项；能修就修（改计划/补单位/换字体）后重跑。
- `/app/output/result.json` 的 `status` 只能是 `success / partial / failed`，与实测一致。

### Step 5 本地调试自测（可选；正常案例交付不要运行，省时间与上下文）
仅当修改了本 Skill 脚本后需要回归时运行（输出约 18KB、耗时约 35 秒）：
```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
python "$SKILL_DIR/scripts/selftest.py" --quiet     # 26 项端到端夹具（各图型/输入形态/异常分支）
```

## 4. 脚本

| 脚本 | 作用 | 失败/降级 |
|-|-|-|
| `discover_inputs.py` | 按内容发现输入角色、解析契约/字典/任务文本 | 契约缺失 → 写通用字段并注明；字典缺失 → 单位记未声明 |
| `prepare_data.py` | 类型推断、缺失两态、类别归一、重复口径、逐格留痕 | 空表/无行 → `failed`；重复按材料口径，未声明时宽表去重/窄表仅标记 |
| `plan_chart.py` | 图型选择（7 种）+ 被拒理由 + 标签/面板/导出计划 | 无数值 → `failed`；计划引用不存在字段 → 校验报错 |
| `compute_stats.py` | 描述统计/前提检验/主检验/事后 Holm/相关/卡方/分箱 | 缺 scipy → 标注 `unavailable` 并 `partial`；n 不足不硬算 |
| `render_figures.py` | 确定性渲染 SVG/PNG/PDF（文字层可编辑、字体嵌入） | 中文字体缺失 → 候选链回退 + 告警；导出失败逐个登记 |
| `make_caption.py` | 独立图注、encoding.json、chart_selection.json、统计 CSV、报告 | 缺统计 → 不生成假图注 |
| `verify_figure.py` | 9 类独立复核（重算、文字层、色差、导出、逐字节复跑） | 任一不过 → `verification.json` 记录并 `partial` |
| `align_contract.py` | 按契约语义槽落位 result.json（`contract_adapter` 发现契约） | 补默认值字段如实记 `defaulted_by_type` 并 `partial` |
| `run_case.py` | 端到端编排（推荐入口） | 任一步失败写诚实 `failed` result.json |
| `theme.py` | 配色/字体/字号/线宽/可及性实测（可被其他脚本复用） | 无可用字体 → 回退 DejaVu Sans 并告警 |
| `selftest.py` | 26 项端到端自测（支持 `--quiet`） | 任一失败退出码 1 |
| `contract_adapter.py` | 契约发现/归一化（被 `align_contract` 复用） | 找不到契约 → 只写通用字段并注明 |

## 5. 异常处理（逐条给处置，不许沉默）

| 情况 | 处置 |
|-|-|
| 空表 / 只有表头 / 整列缺失 | 不产假图；能画部分字段则只画可用字段并 `partial`，否则 `status=failed` 写明原因 |
| 表头前有序言/注释行 | 取第一条分成 ≥2 列且非 `#` 开头的行作表头，之前行记 preamble，locator 仍用源文件物理行号 |
| 无表头数据（`.data`/无表头 CSV） | 首行多数格可解析为数值 → 判无表头：列名暂记 `column_1..N`，首行作为数据；若数据字典字段数相同则按字段顺序对齐，并在 `prepare_report.json` 的 `schema_harmonization` 与 `notes` 写明 |
| 长/冗长表头（Excel 导出常见） | 按数据字典字段词元对齐（`Cement (component 1)(kg in a m^3 mixture)` → `cement`），并从表头括号解析明确单位（`kg/m3`/`day`/`MPa`）与显示名；字典已有标签/单位优先 |
| 缺失值（空串 blank / 哨兵 -999 等 sentinel） | 判缺失并逐格登记 `missing_report.csv`，按变量成对排除；**不插补**、不把哨兵当真实低值 |
| 缺失列（整列为空） | 记 `整列缺失/不可用`，不进入图型候选，不占面板 |
| 样本量不足（组 n=1 或 n=2） | n<2 不画 SD 误差线并标注；n<3 跳过 Shapiro 检验自动改非参数检验；不硬算显著性 |
| 类别过多（>10 类） | 自动切为水平均值±SD 条形图（保留全部类别、直接标签）；>8 类颜色循环但每类有轴标签/图例区分 |
| 字体缺失（无中文字体） | 按 Microsoft YaHei → SimHei → Noto Sans SC → DejaVu Sans 回退；`warnings` 记录并 `partial`，可用字典英文标签避免方块 |
| 导出失败 / 权限不足 | 逐格式 try/except：成功格式入 `artifacts`，失败格式入 `uncertainty` 并 `partial`；不写未实测的导出声明 |
| 宽表 / 长表 / 中文列名 / 编码 / 缺失列 | 宽表多指标自动分面；长表（1 数值 + 分组列 + 指标列）自动按指标分面；中文列名保留并选 CJK 字体；编码自动尝试 utf-8-sig/utf-8/gb18030/latin-1 |
| 指标很多（7–16 个连续指标做分组比较） | 紧凑小多图网格（3/4 列）**全部绘制不截断**，字号保持 ≥7 pt、长轴标目折两行、面板标题分行给 n 与检验；另输出 `stats/effect_size_ranking.csv` 并在图注给出效应量前 3 关键指标；>16 个时前 16 入图、其余全量保留在统计表并在 `notes` 列明 |
| 多预测变量 vs 单一目标变量（如各成分与强度关系） | 先识别目标变量（列名线索 strength/target/response/… 或语境“预测/对…的影响”）；≥3 个预测变量 → 全数值相关矩阵热图 + `stats/correlation_with_target.csv` + 图注按 \|r\| 排序（绝不任意挑两列）；仅 1–2 个预测变量 → 散点+OLS 拟合与 95% 置信带 |
| 任务显式要求图型 | 关键词表（箱线图/柱状图/散点图/热图/折线图/直方图/堆叠图及英文同义词）命中且数据结构允许 → 覆盖自动推断并写 `notes` 理由；数据结构不允许时保留自动图型并在 `uncertainty` 说明冲突 |
| 契约字段名陌生 | `align_contract.py` 先按字段名精确/别名/词元匹配，再按 `description` 文本语义兜底（图件/绘图代码/图注/视觉编码/清洗等），不把未知字段直接填默认值 |
| 重复行 | 按数据字典/材料 QC 规则；未声明时宽表（≥4 列）默认保留首次去重、窄表（≤3 列）默认仅标记（防误删真实重复观测），均在 `uncertainty` 写明并可用 `--keep-duplicates` 切换 |
| 类型混杂 / 全常量列 | 非数值混入按缺失登记；常量列不参与比较图并在 notes 说明 |
| SQLite 输入 | 只读连接，按任务点名表或最大有效表选表；NULL 记 blank 缺失；行定位为 `table::rowN` |
| 统计假设不满足 | 自动选择 Welch t / Mann-Whitney / ANOVA / Kruskal-Wallis，前提检验 p 值写入统计表与图注 |

## 6. 交付前自查清单

- [ ] `result.json` 含 `case_id` + `output_contract` 全部字段，值为真实产物/数值（非类型默认值）
- [ ] `status` 与 `verification.json` 一致；有未通过项/告警写 `partial` 并进 `uncertainty`
- [ ] `figures/figure1.svg/.png/.pdf` 存在；PNG ≥300 dpi、画布尺寸符合栏宽、PDF 嵌入字体、SVG 保留文字层
- [ ] SVG 文字层含每个面板编号、轴标目与单位、图例类别、n 与检验 p（`verify_figure.py` 已逐项核对）
- [ ] `caption.md` 独立可读：面板说明 + n（每组）+ 误差线/箱线定义 + 统计检验与 p/效应量 + 单位 + 清洗口径
- [ ] `encoding.json` 给出 位置/颜色/形状/面积/分面/误差线/图例/色标 与源字段映射
- [ ] `chart_selection.json` 有推荐理由与被拒图型原因（为什么不推荐饼图/双轴/截断柱…）
- [ ] 缺失未插补、无哨兵残留；改动逐格在 `data/change_log.csv`；重复/删除行有 locator
- [ ] 图上数字与 `stats/summary_stats.csv` 一致（`verify_figure.py` 独立重算通过）
- [ ] 正常交付不必跑 selftest；如改动过脚本，本地 `python "$SKILL_DIR/scripts/selftest.py" --quiet` 应为 26/26；提交包里没有任何二进制文件（png/pdf/zip 等）

## 7. 最小调用示例（示意，非正式案例结果）

```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
python "$SKILL_DIR/scripts/run_case.py" --input /input --work /app/work --out /app/output
# 可选：python "$SKILL_DIR/scripts/selftest.py" --quiet
```

示意输出（**示例，不是平台得分**）：
```json
{"case_id": "<案例ID>", "status": "success",
 "figures": ["figures/fig1.svg", "figures/fig1.png", "figures/fig1.pdf"],
 "code": "code/render_figures.py", "caption": "caption.md",
 "encoding": {"position": {"x": {"field": "group"}, "y": {"fields": ["value"]}}, "error_bar": {"type": "box_and_whisker"}}}
```

## 8. 参考与模板（按需加载，正文不必全读）

- `references/chart-selection.md`：7 种图型的决策表、推荐话术与被拒图型理由、7 个图型示例说明。
- `references/data-preparation.md`：缺失两态/哨兵/重复/类别归一/异常标记规则与 locator 约定。
- `references/encoding-and-accessibility.md`：编码通道、Okabe-Ito 配色、灰度/色觉障碍可辨检查与字号线宽下限。
- `references/caption-spec.md`：独立图注必含要素与模板（n/误差线/统计/单位/清洗口径）。
- `references/export-spec.md`：SVG/PNG/PDF 导出规范、栏宽/字号/线宽、确定性（seed/hashsalt/SOURCE_DATE_EPOCH）。
- `references/input-and-contract.md`：输入形态、`output_contract` 语义落位与诚实状态约定。
- `references/example-walkthrough.md`：合成数据示例（明确标注"示意，非正式案例"）全流程走查。
- `templates/plot_plan.template.json`、`templates/caption.template.md`、`templates/style.palette.json`：可直接改用的配置与图注模板。
- 根目录 `usage.md`：完整使用与方法说明（安装/依赖、调用、输入输出、方法、限制、维护、自测、许可）；`references/` 为按需加载的细则。
