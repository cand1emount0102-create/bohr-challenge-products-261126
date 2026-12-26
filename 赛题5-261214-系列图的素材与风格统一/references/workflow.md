# Q5 详细工作流（SKILL.md 的展开说明）

## 1. 读输入时的固定顺序

1. `/input/case.json` → `case_id`、`files`、`objects`、`must_preserve`、`expected_figures`、`output_contract`。
2. `task.md` → 自然语言约束（对象语义、画法、图标、禁用色、数量、方向）。case 与 task 冲突时**以 task.md 明示要求为准**，并把冲突写入 `uncertainty`。
3. `environment/resources.yaml` → 实际可读到的素材文件与工具。
4. 输入图稿 → 逐图指纹（文本、图元计数、颜色、字体、线宽、方向）。

## 2. 样式令牌优先级

`task.md 明示规则` > `case.json 的 style 字段` > `素材 JSON 的 palette/font` > `结构色降级`。
每一层覆写都要在 `style_config.json` 的 `changes` 里留痕，写清来源字段。

## 3. 生图模型调用模板（双用途，工具名无关）

生图模型承担两件高成功率的事，**不要求它一次性逐字复刻整张科学图**：

### 用途 A：生成/校准统一对象素材与图标（推荐先做）

```
You are designing the reusable icon/asset set for ONE object in a scientific figure series.
Object: <object> | scientific meaning: <task.md / case objects>
Assigned real asset: <asset_id> (<asset_path>); shape_family: <shape_family>
Color token: <token> | stroke: <tokens.stroke> | font: <tokens.font.family>
Series rules: <style_rules S1-S5>
Draw ONLY this object's icon on a clean canvas, preserving the specified shape family and token color.
Do not add text, numbers, axes or extra objects. Return the icon candidate + a short note.
```

把采纳的图标形状族写回 `asset_library.json` 的 `vector_spec` / `shape_family`，再由 `object_placer.py` 1:1 落到每张权威 SVG 中。这样"指定对象→指定素材"在最终图稿里有可见、可核对的几何证据。

### 用途 B：生成整图视觉候选

```
You are producing one figure in an existing scientific figure series.
COPY THE SCIENTIFIC CONTENT EXACTLY — this is graded:
  keep every label, number, unit, legend, node and connection verbatim.
  Do not translate, paraphrase, add or delete any text.
  Keep the node count and the layout orientation (landscape/portrait) unchanged.
Canvas: <width x height, orientation from input>.
Style config (use these tokens exactly; do not invent colors or fonts):
  palette: <tokens.palette>
  font family: <tokens.font.family>
  stroke widths: <tokens.stroke.width>, <tokens.stroke.emphasis_width>
  object/icon rules: <tokens.icon + style_rules>
MANDATORY asset mapping for THIS figure — one line per object (graded):
  <object> -> asset=<real asset_id / asset_path>; token=<token>; shape=<shape_family>;
             locator=<locators[figure] or locator>
  (Expand every entry of asset_mapping whose target_figures includes this figure.
   If an object has no explicit asset, say so rather than inventing one.)
Preserve list: <must_preserve + input fingerprint texts>
Return: the figure candidate + a short note of any content you could not preserve.
```

**为什么要逐对象展开真实素材映射**：平台评分维度"指定对象和素材是否用对"看的是**最终图稿里对象的画法/配色与案例指定素材的对应**。把映射逐条写进 prompt，模型才有机会落实；只在配置文件里写、不进 prompt，等于没给模型约束。

**判定**：用途 B 的整图候选若漏字、改字、增删节点或改变方向，标 `rejected`（可留作 `style_reference.png`）并由 `build_series.py` + `object_placer.py` 产出权威矢量图；只有通过内容守门的整图候选才可作为权威图稿。生图不可用时直接走矢量资产落地路径，并按 `generation_record` 如实标注。

## 4. 对象画法的统一规则

- 同一对象在所有图中：同一 `shape_family`（来自 `asset_library.json` 的真实素材）+ 同一令牌色；不同对象靠形状/大小/方向区分，不只靠颜色。
- `object_placer.py` 做 1:1 原位替换：一个输入图元 → 一个输出图元，元素总数与文本逐字不变；背景大色块与无填充外框自动排除，不当作语义对象。
- 对象的跨图位置/形状不同时，在 `asset_mapping.json` 的 `locators` 中逐图写明定位；`task.md` 未给出定位且脚本无法确定时记 `unlocated`，不猜。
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
python scripts/inventory_figures.py --case /input/case.json --json /app/work/inventory_before.json
python scripts/asset_resolver.py --case /input/case.json --out /app/work/asset_library.json
python scripts/derive_style.py --case /input/case.json --out /app/work/style_config.json \
  --library /app/work/asset_library.json --mapping /app/work/asset_mapping.json \
  --inventory /app/work/inventory_before.json
# Agent 按 task.md 核对 asset_id / render_rule / locators（按图），把 status 改为 reviewed
python scripts/build_series.py --case /input/case.json --style /app/work/style_config.json \
  --mapping /app/work/asset_mapping.json --library /app/work/asset_library.json \
  --work /app/work --out /app/output
python scripts/style_guard.py --work /app/work --out /app/output --case /input/case.json
python scripts/make_preview.py --out /app/output
python scripts/contract_adapter.py --case /input/case.json --values /app/work/values.json \
  --out /app/output/result.json --artifacts /app/output/figures/fig1.svg
```

上述颜色/字体仅用于演示结构，**不得**复制到真实案例。
