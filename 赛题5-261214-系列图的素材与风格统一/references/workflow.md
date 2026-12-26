# Q5 详细工作流（SKILL.md 的展开说明）

## 1. 读输入与任务理解（固定顺序，由 run_all.py 自动完成）

1. `/input/case.json` → `case_id`、`files`、`objects`、`must_preserve`、`expected_figures`、`output_contract`。
2. `task.md` → 自然语言约束（对象语义、画法、图标、禁用色、数量、方向）。case 与 task 冲突时**以 task.md 明示要求为准**，并把冲突写入 `uncertainty`。
3. `environment/resources.yaml` → 实际可读到的素材文件与工具。
4. 输入图稿 → 逐图指纹（文本、图元计数、颜色、字体、线宽、方向）。
5. 产物 `work/task_analysis.json`：结构化呈现 `task_understanding`、`figure_analysis`、`consistency_diagnosis`、`requirement_checklist`（R1–R7）与 `unknowns`。Agent 必须核对这份分析，再决定是否需要 `--override`；信息缺失如实保留，不猜内容。

## 2. 样式令牌优先级

`task.md 明示规则` > `case.json 的 style 字段` > `素材 JSON 的 palette/font` > `结构色降级`。
每一层覆写都要在 `style_config.json` 的 `changes` 里留痕，写清来源字段。默认不改对象形状，保护科研语义。

## 3. 生图模型调用模板（轻量辅助，工具名无关，最多 1–2 次）

生图模型承担可选的两件高成功率的事，不要求它逐字复刻整张科学图：

### 用途 A：生成/校准统一对象图标参考

```
You are designing the reusable icon/asset for ONE object in a scientific figure series.
Object: <object> | meaning: <task.md / case objects>
Assigned real asset: <asset_id> (<asset_path>); shape_family: <shape_family>
Color token: <token> | stroke: <tokens.stroke> | font: <tokens.font.family>
Series rules: <style_rules S1-S5>
Draw ONLY this object's icon on a clean canvas, preserving the specified shape family and token color.
Do not add text, numbers, axes or extra objects. Return the icon candidate + a short note.
```

### 用途 B：生成整图视觉候选

```
You are producing one figure in an existing scientific figure series.
Copy the scientific content exactly: keep every label, number, unit, node and
connection. Do not translate, paraphrase, add or delete any text.
Canvas: <width x height, orientation from input>.
Style config (use exactly these tokens):
  palette: <tokens.palette>
  font family: <tokens.font.family>
  stroke widths: <tokens.stroke.width>, <tokens.stroke.emphasis_width>
  object/icon rules: <tokens.icon + style_rules>
MANDATORY asset mapping for THIS figure — one line per object:
  <object> -> asset=<real asset_id / asset_path>; token=<token>; shape=<shape_family>;
             locator=<locators[figure] or locator>
Preserve list: <must_preserve + input fingerprint texts>
Return: raster candidate + a short note of any content you could not preserve.
```

**判定**：用途 B 的候选若漏字、改字、增删节点或改变方向，标 `rejected`（可留作 `style_reference`），权威图稿仍为 `run_all.py` 产出的可编辑 SVG；只有全部通过内容守门（文本逐字、元素总数、方向、节点数）的候选才可作为权威图。生图不可用时保持 `not_called`，不编造调用。

## 4. 对象画法的统一规则

- **默认**：同一对象在所有图中保持同一令牌色与字体/线宽规则，几何形状与文本逐字不动，避免改变科研对象语义。
- **可选精确落地**：仅当 `task.md` 明确给出对象→素材的形状/图标要求且 `asset_mapping.json` 有精确 `locators` 时，加 `--place-assets` 由 `object_placer.py` 做 1:1 原位替换（一个输入图元→一个输出图元），逐条写 `audit/placement_report.json`。
- 一个对象对应多个素材时，在 `render_rule` 写清选择条件（图号 / 场景 / 视角）。
- 素材多于对象时，多余素材进 `unused_assets` 并说明原因，不要硬塞进图里。

## 5. 新增 / 替换图稿的增量流程

1. 读取现存 `style_config.json` 与 `asset_mapping.json` 的 `config_version` / `mapping_version`。
2. 新图：先 fingerprint → 按同一令牌绘制 → 追加映射条目 → 守门。
3. 替换图：只在原图内替换指定对象；不得重排其他图元；替换后逐图对比指纹。
4. 只重算受影响图稿；其余图稿的 SHA256 应保持不变，写入 `audit/increment.json`。
5. 记录 `generation_record.json` 的 increment 条目：时间、图稿、配置版本、变更对象。

## 6. 交付前 90 秒检查

`run_all.py` 已自动写在 `audit/delivery_check.json`，人工再确认：

- [ ] `result.json` 字段 = `output_contract`（含 `case_id`），无 `defaulted_by_type` / `missing`
- [ ] `status` 与 `style_audit.json`、`delivery_check.json` 一致；任何失败项都写 `partial`
- [ ] `artifacts` 中每个路径存在，且 `figures` 指向真实 SVG
- [ ] `asset_mapping.json` 的对象名与 case 的 `objects` 完全一致，`asset_id` 在 `asset_library.json` 真实存在
- [ ] `task_analysis.json#requirement_checklist` 逐条可核对，`unknowns` 无静默假设
- [ ] `style_config.json` 带版本号，可被下一张图直接读取
- [ ] `generation_record.json` 说明是否真的调用过生图模型
- [ ] 提交包若另行打包：只含 `.md/.py/.json/.yaml/...` 文本，无 png/pdf

## 7. 最小示意（非真实案例）

输入 `case.json`：`objects: ["cell", "nucleus"]`，素材 `{"palette":{"primary":"#3366cc","secondary":"#cc6633"},"font":"Helvetica"}`。
在任意工作目录执行一条命令：

```bash
SKILL_DIR=/skills/weekly-skill; [ -f "$SKILL_DIR/scripts/run_all.py" ] || SKILL_DIR=/app/submission
python "$SKILL_DIR/scripts/run_all.py" --case /input/case.json --work /app/work --out /app/output
```

如需按 `task.md` 明示规则覆写令牌：先写 `/app/work/style_override.json`，再加 `--override /app/work/style_override.json` 重跑。
如需精确对象图标落地：确认 `task_analysis.json` 与 `asset_mapping.json#locators` 后加 `--place-assets`。
上述颜色/字体仅用于演示结构，**不得**复制到真实案例。
