# 使用说明 · scientific-figure-series-stylist

## 适用

- 同一研究主题的系列科研插图（通常 2 张及以上），需要跨图统一对象画法、图标、配色、字体与线宽。
- 输入含：已有/待增补图稿、对象说明、可用素材、参考图或明确的样式要求；由 `/input/case.json` 与 `task.md` 组织。
- 期望产出：可编辑 SVG 系列图、PNG 预览、素材映射、样式配置、保留核对、生成记录与 `result.json`。

## 不适用（边界）

- 单张图的错别字修正与中英双语排版（属 Q6）。
- 导出格式、DPI、色彩模式等文件级检查（属 Q7）。
- 从原始实验数据重新统计并生成图表（属 Q3）。
- 自行创造科学内容、推断缺失数值或替案例决定对象语义。

## 依赖

- Python 3.9+ 标准库；PNG 预览需要 Pillow（缺失则跳过预览并记 `uncertainty`）。
- 生图模型是**可选**依赖：不可用时走矢量重绘路径，诚实记录 `not_called`。
- 输入图稿需为可解析 SVG；若整图已转曲，无法恢复可编辑文字层。

## 限制

- 脚本只解析常见 SVG 图元（rect/circle/ellipse/line/polygon/polyline/text/path）；复杂滤镜、渐变、外部引用会跳过预览。
- 配色/字体/线宽按令牌严格统一；对象着色由 `asset_mapping.locators`（真实 `#shape:<tag>:<idx>` / `#text:<exact>`）锚定到 `object → color`，不按元素扫描顺序轮换。若案例要求"每张图各有主题色"这类差异化风格，需先改 `style_config.json` 的 `style_rules` 并写清依据。
- 对象在 SVG 中无 id/class/文本锚点且资产也未给出形状族时，记 `anchor_status=unlocated`，按原色字符串哈希稳定映射到令牌；不猜位置、不伪造锚点。此时"指定对象→素材"的锚定证据有限，需在 `uncertainty` 说明。
- 本地验证无法覆盖平台生图模型的美术质量，也无法做像素级重叠检测；这两项以平台实测为准。
- 每次运行都会重读 `output_contract`；任何写死字段名的用法都是错误用法。

## 维护

- 增加新的样式维度（如箭头样式、纹理）时：先在 `references/config_schema.md` 定义令牌，再改 `build_series.py`，最后更新 `style_rules` 的 ID。
- 定位器规则由 `derive_style.figure_elements()` 与 `build_series.restyle_svg()` 共享（`#shape:<tag>:<idx>` 按同 tag 出现序号、`#text:<exact>` 按文本逐字）；改动任一侧须同步另一侧，否则对象着色会错位。
- 改脚本后至少跑一次双图冒烟测试：核对文本逐字一致、图元计数一致、跨图颜色字体线宽一致。
- 版本号：`config_version` / `mapping_version` 变更时递增；增量新增图稿不递增配置版本，只追加 `generation_record.increment`。
- 提交包只放文本，运行时产物（SVG/PNG）留在 `/app/output`。

## 最小调用

见 `references/workflow.md` §7。示例中的颜色与字体只是结构示意，不可复制到真实案例。
