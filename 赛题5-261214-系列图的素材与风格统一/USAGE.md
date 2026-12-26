# 使用说明 · scientific-figure-series-stylist

## 30 秒上手（任意工作目录均可执行）

```bash
SKILL_DIR=/skills/weekly-skill; [ -f "$SKILL_DIR/scripts/run_all.py" ] || SKILL_DIR=/app/submission
python "$SKILL_DIR/scripts/run_all.py" --case /input/case.json --work /app/work --out /app/output
```

一条命令完成全部 11 步；执行日志在 `/app/work/run_log.json`，交付自检在 `/app/output/audit/delivery_check.json`。
**不要**使用 `python scripts/xxx.py` 相对路径：平台工作目录是 `/app/work`，Skill 实际挂载在 `/skills/weekly-skill`（或 `/app/submission`）。

## 适用

- 同一研究主题的系列科研插图（通常 2 张及以上），需要跨图统一对象画法、图标、配色、字体与线宽。
- 输入含：已有/待增补图稿、对象说明、可用素材、参考图或明确的样式要求；由 `/input/case.json` 与 `task.md` 组织。
- 期望产出：可编辑 SVG 系列图、PNG 预览、真实资产库、对象键控映射、版本化样式配置、任务分析证据、守门与交付自检、生成记录与 `result.json`。

## 不适用（边界）

- 单张图的错别字修正与中英双语排版（属 Q6）。
- 导出格式、DPI、色彩模式等文件级检查（属 Q7）。
- 从原始实验数据重新统计并生成图表（属 Q3）。
- 自行创造科学内容、推断缺失数值或替案例决定对象语义。

## 理解任务与分析证据（先看这两份再决定是否 override）

| 文件 | 用途 |
|-|-|
| `/app/work/task_analysis.json`（同时复制到 `/app/output/audit/`） | `task_understanding`（对象/素材/保留项/契约字段与来源）、`figure_analysis`（逐图指纹）、`consistency_diagnosis`（跨图差异）、`requirement_checklist`（R1–R7 要求→来源→验证产物）、`unknowns` |
| `/app/output/assets/asset_library.json` | 真实 `asset_id`、形状族、矢量规范与色板/字体；不造 `asset_01` 占位 ID |
| `/app/output/audit/delivery_check.json` | 11 步执行日志与 7 项交付自检（契约无占位、文本零改动、守门全过、artifacts 存在） |

当 `task.md` 明示了色板、字体、禁用色或对象画法时，写 `/app/work/style_override.json` 后加 `--override /app/work/style_override.json` 重跑；覆写内容自动进入 `style_config.json#changes`。

## 依赖

- Python 3.9+ 标准库；PNG 预览需要 Pillow（缺失则跳过预览并记 `uncertainty`）。
- 生图模型是**可选轻量辅助**：不可用时走矢量路径，诚实记录 `not_called`；绝不编造调用。
- 输入图稿需为可解析 SVG；若整图已转曲，无法恢复可编辑文字层。

## 增量复用（新增或替换图稿）

```bash
# 沿用同一份 style_config.json 与 asset_mapping.json，只把更新后的 case.json 交给同一条命令
python "$SKILL_DIR/scripts/run_all.py" --case /input/case.json --work /app/work --out /app/output
```

配置版本不变；在 `work/generation_record.json` 追加 `increment` 条目说明新增/替换了哪张图。

## 限制

- 脚本只解析常见 SVG 图元（rect/circle/ellipse/line/polygon/polyline/text/path）；复杂滤镜、渐变、外部引用会跳过预览。
- 默认只统一颜色/字体/线宽，**不改对象形状**以保护科研语义；仅当 `task.md` 给出精确对象定位且显式加 `--place-assets` 时才做 1:1 资产矢量落地。
- 本地验证无法覆盖平台生图模型的美术质量，也无法做像素级重叠检测；这两项以平台实测为准。
- 每次运行都会重读 `output_contract`；任何写死字段名的用法都是错误用法。

## 维护

- 增加新的样式维度（如箭头样式、纹理）时：先在 `references/config_schema.md` 定义令牌与资产字段，再改 `build_series.py` / `asset_resolver.py`，最后更新 `style_rules` 的 ID。
- 改脚本后至少跑一次双图冒烟测试：核对文本逐字一致、元素总数一致、跨图颜色/字体/线宽一致，并验证在 `cwd=/app/work` 下用绝对路径调用 `run_all.py` 可跑通。
- 版本号：`config_version` / `mapping_version` 变更时递增；增量新增图稿不递增配置版本，只追加 `generation_record.increment`。
- 提交包只放文本，运行时产物（SVG/PNG）留在 `/app/output`。

## 最小调用

见 `references/workflow.md` §7。示例中的颜色与字体只是结构示意，不可复制到真实案例。
