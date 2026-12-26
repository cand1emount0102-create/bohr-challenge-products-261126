# 失败模式与处置（扩展 SKILL.md §4）

| 现象 | 证据 | 处置 | 状态 |
|-|-|-|-|
| 生图结果改了标签文字 | 指纹 texts 比对失败 | 拒绝该候选，走 `build_series.py` 矢量路径，记 `generation_record.rejected` | 修复后 success |
| 图元数量塌缩 | shapes 计数不一致 | 不写出 SVG；检查是否被转成单张位图或 path 合并 | partial |
| 整图转曲 | `n_text=0`、`n_path` 很大 | 保留原文字层；若输入本身无文字层则标 `text_layer_missing` | partial |
| 跨图配色漂移 | `style_audit` 出现游离色 | 回 Step 2 检查是否有人绕过令牌直接改 SVG；重跑 build | partial |
| 字体族两种以上 | `fonts` 集合 >1 | 统一到 `tokens.font.family`；字体缺失只影响预览 | partial（若字体真的不可用） |
| 线宽档位过多 | `stroke_widths` >2 | 收敛到 width / emphasis_width 两档 | 修复后 success |
| 对象没在映射里 | `asset_mapping` 缺对象 | 补条目并写 locator；不能把两个对象合并 | partial |
| 素材/参考图缺失 | case 的路径读不到 | 用已发现令牌完成其余图，缺失对象写 `unresolved` | partial |
| 图稿数量不符 | 实际图稿数 ≠ `expected_figures` | 检查 case files 是否漏解析；增量补图，不重复交同一张 | partial |
| 画布方向不一致 | orientation 不同 | 以输入画布为准，不改方向；冲突写 uncertainty | partial |
| `output_contract` 字段缺失 | `_contract_report.missing` 非空 | 补真实值；不许改契约或写死字段 | failed/partial |
| 契约字段被类型默认值占位 | `_contract_report.defaulted_by_type` 非空 | 用真实结果替换；不许交空数组/空串 | partial |
| 工具不可用（PIL/生图/字体） | 报错或跳过预览 | 记 `tool_missing`，继续文本与 SVG 交付，不编造工具输出 | partial |
| 对象无可靠锚点 | `anchor_status=unlocated`、locators 为空 | 按 `task.md` 补真实 `#shape:`/`#text:` 或资产形状族；补不到则如实记 `unlocated`，不猜位置 | partial（若影响对象落实） |
| 映射资产引用无效 | `style_guard`「映射资产引用真实」失败 | 改为 `asset_library.json` 中的真实 `asset_id`（或 `palette.<键>`），不得写 `asset_01` 占位 | partial |
| 同对象跨图着色不一致 | `style_guard`「对象着色跨图一致」失败 / `object_color_report.json` 出现多色 | 核对 `locators[图名]` 是否覆盖每张图，统一 `object → color` 后重跑 build | partial |

## 不要做的事

- 不要为了让"看起来统一"而删掉图例、删掉数值标签、合并节点。
- 不要把所有文字改成同一颜色后宣称"字体统一"——字体族与字号档位是两件事。
- 不要复制示例中的 `#3366cc` / `Helvetica` 到真实案例；示例只示意结构。
- 不要写"已在 Photoshop/Illustrator 验证"或"平台评分 xx 分"，除非真的做过。
- 不要把 PNG 预览当成权威图稿交；权威图稿必须是含 `<text>` 的 SVG。
