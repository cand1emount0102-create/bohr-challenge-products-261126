# 输入形态与 output_contract 语义落位

> 对应 `scripts/discover_inputs.py`、`scripts/align_contract.py`、`scripts/contract_adapter.py`。

## 1. 输入发现（按内容与结构，不靠文件名猜）

| 角色 | 识别规则 | 产出 |
|-|-|-|
| `case.json` | 任意嵌套层含 `output_contract` / `outputContract` / `required_outputs` / `result_contract` 的 JSON | `work/01_contract.json`（字段名、类型、是否 required、描述） |
| `task.md` | 文件名以 `task` 开头或含"任务"的 `.md`，外加 `case.json` 的 `task/question/prompt/instruction/goal/request/description/query` 字符串 | `work/task_text.md`（合并文本，供关键词定目的/点名变量） |
| 主表 | `.csv/.tsv/.txt/.data/.dat/.xlsx/.xls/.sqlite/.db/.json(记录)`；按 `case.files` 声明加权 ×100、任务点名 ×5、`行数×min(列数,12)` 排序选主表 | `work/00_inventory.json`（全部候选、行数、列名、哈希） |
| 数据字典 | `.json/.yaml/.yml/.md` 含 `fields/columns/variables/units/unit_map/dictionary` 或 `字段/单位` 表格 | `work/data_dictionary.json`（统一成 `fields:{name:{unit,label,label_zh,label_en,categories,type,description}}, units, qc_rules`） |
| 其他材料 | 其余 `.md/.yaml` | 记录在 inventory，不臆测为数据 |

- 多表/多 sheet/SQLite 多表：主表走完整流程；SQLite 选表规则 = 任务点名表优先，否则 `行数×min(列数,12)` 最大；表名与行定位写入 `sources`。
- 单位来源优先级：字典 `fields[x].unit` / `units[x]` → 表头明确写出的括号单位（如 `Age (day)`、`... (kg in a m^3 mixture)`→`kg/m3`，写 `unit_source=table_header`）→ 任务材料中明确的 `字段名（单位）`（写 `unit_source=task_text`）→ 未声明（轴标目 `unit: not specified in source` + uncertainty）。
- 表头/列名对齐：长表头按词元匹配数据字典字段键（`Cement (component 1)(kg in a m^3 mixture)`→`cement`），显示名取表头前缀或字典 `label_en`；无表头 `.data` 首行多数格可解析为数值时按数据行处理，列名 `column_1..N`，字典字段数相同时按字段顺序对齐，均记入 `prepare_report.json.schema_harmonization`。
- 字典解析兼容常见写法：`units:{col:unit}`、`fields:{col:{"unit":..,"label_en":..,"categories":..}}`、
  `columns:[{name,unit,...}]`、Markdown 表格 `| field | unit | description |`；字段缺失就补空，不因字典格式不同崩溃。

## 2. output_contract 动态落位（绝不写死字段名）

题面原文要求 `result.json` "包含 case_id，并满足本案例 output_contract 规定的全部输出字段"。
契约只在评测容器 `/input/case.json` 下发，字段名逐案例可能不同。

`align_contract.py` 在 `contract_adapter.find_contract()` 之后按**语义槽**取值：

| 语义槽 | 别名（中英） | values 里的真实来源 |
|-|-|-|
| `figures` | figures / charts / plots / figure_paths / figure_files / 图件 / 图表 | `figures/fig1.svg/.png/.pdf` 相对路径列表 |
| `code` | code / plot_code / plotting_code / script / plot_script / 绘图代码 / 代码 | `code/render_figures.py` |
| `caption` | caption / figure_caption / captions / legend / 图注 / 图题 | `caption.md`（+额外 `caption_text` 全文） |
| `encoding` | encoding / visual_encoding / encoding_mapping / aesthetics / 视觉编码 | `encoding.json` 对象（通道→字段映射 + 中文镜像） |
| `chart_selection` | chart_selection / chart_type / selection / 图型选择 | 推荐理由 + 被拒图型 |
| `statistics` | statistics / stats / test_results / 统计结果 | 每面板 n/分组/检验/效应量/相关矩阵等摘要 |
| `verification` | verification / self_check / checks / 复核 | `all_pass/n_pass/n_total/failed_checks/determinism/accessibility` |
| `uncertainty` / `sources` / `changes` | 同义中英 | 不确定项 / locator 列表 / 逐格变更记录 |

落位顺序：精确字段名 → 语义槽别名 → 词元重叠 → 按类型补默认（记 `defaulted_by_type`）。
若仍无法解析（`unresolved`）或用了类型默认值：`status` 降为 `partial` 并在 `_contract_report.json` 明示；
交付前应替换默认值。`case_id` 恒取 `case.json` 的 `case_id/id/caseId`。

## 3. 诚实状态

- `status ∈ {success, partial, failed}`：
  - `success`：图件生成且 `verification.json` 9/9 通过、无字体告警、契约无 unresolved/defaulted；
  - `partial`：复核有未过项 / 字体缺失告警 / 契约字段靠默认值 / 导出部分失败 —— `uncertainty` 逐条写明原因与已实测数字；
  - `failed`：无可用数据表、无任何可作图的数值字段（且非构成图）—— 写诚实 `result.json`（字段齐全但空数组/空串），不产假图、不伪造 verification 通过。
- `uncertainty` 典型条目：重复策略与来源、缺失排除数量与非插补声明、未声明单位不编造、类别过多改水平条形、
  中文字体回退、契约字段默认值、复核失败项。
- `sources` 每条形如 `{"locator": "iris_faulty.csv#L7", "claim": "..."}`，指向源表行/变更日志/统计文件/编码文件/字典文件。
- 不写"平台得分 xx 分"、不写未跑过的检查、不编造 cost/tokens。
