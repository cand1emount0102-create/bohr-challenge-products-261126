# Q5 详细工作流（SKILL.md 的展开说明）

## 1. 读输入时的固定顺序

1. `/input/case.json` → `case_id`、`files`、`objects`、`must_preserve`、`expected_figures`、`output_contract`。
2. `task.md` → 自然语言约束（对象语义、画法、图标、禁用色、数量、方向）。case 与 task 冲突时**以 task.md 明示要求为准**，并把冲突写入 `uncertainty`。
3. `environment/resources.yaml` → 实际可读到的素材文件与工具。
4. 输入图稿 → 逐图指纹（文本、图元计数、颜色、字体、线宽、方向）。

## 2. 样式令牌优先级

`task.md 明示规则` > `case.json 的 style 字段` > `真实资产库的 color_token / palette/font` > `结构色降级`。
每一层覆写都要在 `style_config.json` 的 `changes` 里留痕，写清来源字段。

对象着色优先级（v8）：`asset_mapping[对象].color`（经真实定位器 `#shape:` / `#text:` 锚定）
> 中性色 → `tokens.structure`
> 未锚定非中性色 → `sha256(原色) % len(palette)` 稳定映射。
不再按 XML 扫描顺序轮换色板，避免同一对象在不同图稿里分到不同颜色。

## 3. 生图模型调用模板（工具名无关）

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
Object mapping for this figure (逐对象写全):
  - <object> -> <real asset_id / asset_path> -> <token / color> -> <render_rule>
Preserve list: <must_preserve + input fingerprint texts>
Return: raster candidate + a short note of any content you could not preserve.
```

**判定**：返回的候选图若漏字、改字、增删节点或改变方向，标 `rejected` 并回退到 `build_series.py` 的矢量路径。生图结果只用于视觉参考/预览，不替代权威 SVG。

## 4. 对象画法的统一规则

- 同一对象在所有图中：同一图标形状 + 同一令牌色；不同对象靠形状/大小/方向区分，不只靠颜色。
- 对象锚点由 `asset_mapping[对象].locators[图名]` 给出（真实 `#shape:<tag>:<idx>` / `#text:<exact>`），`build_series.py` 据此上色；定位不到的对象记 `anchor_status=unlocated`，Agent 按 `task.md` 补真实锚点，不猜位置。
- 一个对象对应多个素材时，在 `render_rule` 写清选择条件（图号 / 场景 / 视角）。
- 素材多于对象时，多余素材进 `unused_assets` 并说明原因，不要硬塞进图里。

## 5. 新增 / 替换图稿的增量流程

1. 读取现存 `style_config.json` 与 `asset_mapping.json` 的 `config_version` / `mapping_version`。
2. 新图：先 fingerprint → 按同一令牌绘制 → 追加映射条目 → 守门。
3. 替换图：只在原图内替换指定对象；不得重排其他图元；替换后逐图对比指纹。
4. 只重算受影响图稿；其余图稿的 SHA256 应保持不变，写入 `audit/increment.json`。
5. 记录 `generation_record.json` 的 increment 条目：时间、图稿、配置版本、变更对象。

## 6. 交付前 90 秒检查

- [ ] `result.json` 字段 = `output_contract`（含 `case_id`），无 `defaulted_by_type` 残留
- [ ] `status` 与 `style_audit.json` 一致；任何失败项都写 `partial`
- [ ] `artifacts` 中每个路径存在，且 `figures` 指向真实 SVG
- [ ] `asset_mapping.json` 的对象名与 case 的 `objects` 完全一致
- [ ] `style_config.json` 带版本号，可被下一张图直接读取
- [ ] `generation_record.json` 说明是否真的调用过生图模型
- [ ] 提交包若另行打包：只含 `.md/.py/.json/.yaml/...` 文本，无 png/pdf

## 7. 最小示意（非真实案例）

输入 `case.json`：`objects: ["cell", "nucleus"]`，素材 `{"palette":{"primary":"#3366cc","secondary":"#cc6633"},"font":"Helvetica"}`。
执行：

```bash
SKILL_DIR=/skills/weekly-skill   # 若不存在则试 /app/submission 或本 SKILL.md 所在目录
python "$SKILL_DIR/scripts/inventory_figures.py" --case /input/case.json --json /app/work/inventory_before.json
python "$SKILL_DIR/scripts/asset_resolver.py" --case /input/case.json --out /app/work/asset_library.json
python "$SKILL_DIR/scripts/derive_style.py" --case /input/case.json --out /app/work/style_config.json \
  --library /app/work/asset_library.json
python "$SKILL_DIR/scripts/derive_style.py" --mapping-only --case /input/case.json \
  --out /app/work/style_config.json --mapping /app/work/asset_mapping.json \
  --inventory /app/work/inventory_before.json --library /app/work/asset_library.json
# Agent 按 task.md 核对真实 asset_id/color/locators，并把 status 改为 reviewed
python "$SKILL_DIR/scripts/build_series.py" --case /input/case.json --style /app/work/style_config.json \
  --mapping /app/work/asset_mapping.json --work /app/work --out /app/output
python "$SKILL_DIR/scripts/style_guard.py" --work /app/work --out /app/output --case /input/case.json
python "$SKILL_DIR/scripts/make_preview.py" --out /app/output
python "$SKILL_DIR/scripts/contract_adapter.py" --case /input/case.json --values /app/work/values.json \
  --out /app/output/result.json --artifacts /app/output/figures/fig1.svg
```

上述颜色/字体仅用于演示结构，**不得**复制到真实案例。
