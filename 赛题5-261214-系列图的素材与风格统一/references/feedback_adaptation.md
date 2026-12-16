# 平台评语驱动的修订入口

本地规则评测只覆盖"有没有做、配置是否自洽、文字层是否正确"。
平台出分后若评语指出新问题，按下面表格定位到**最小改动点**，不要整包重写。

| 评语主题（可能的中英文说法） | 先查证据 | 最小改动点 | 不该做的事 |
|-|-|-|-|
| 配色/字体/线宽仍不统一 | `audit/style_audit.json` 的游离色/字体集合/线宽档位；`style_config.json#config_version` | 改 `tokens` 并在 `references/config_schema.md` 同步说明；重跑 build + guard | 逐图手改 SVG，造成规则漂移 |
| 指定对象用错/漏用 | `asset_mapping.json` 的 `objects` 与 case `objects` 逐字比对；`locator` | 只补/改对应对象的 `asset_id`、`render_rule`、`locator`，`status=reviewed` | 合并对象或改对象名去迎合映射 |
| 科学内容被改（文字/数值/节点/方向） | `audit/build_report.json` 的 before/after 指纹；`result.json#preserved_content` | 回退生图候选，强制走 `build_series.py` 矢量路径；在 `generation_record.rejected` 记录 | 用"看起来更美观"解释内容改动 |
| 新增/替换图不守规则 | `generation_record.increment` 与配置版本号 | 走 `references/workflow.md` §5 增量流程；只更新受影响图稿 | 为新图另建一套样式配置 |
| 生图质量/观感差 | `work/generated/` 候选与 `generation_record` 的 prompt/seed | 改 `references/workflow.md` §3 的 prompt 模板（令牌与保留清单措辞），保留 seed 便于复现 | 把生图候选直接当权威图交 |
| 图稿数量或格式不符交付要求 | `output_contract`、`case#expected_figures`、实际 `figures` 列表 | 补图或改 `build_series.py` 的输入解析；用 `contract_adapter.py` 重新对齐 | 在 `result.json` 里写不存在的文件路径 |
| 映射/配置不可复用 | `asset_mapping.json` 是否以对象名为键、`style_config.json` 是否带版本与 `apply_to_new_figure` | 修 schema 与 `references/config_schema.md` 的降级规则 | 只在自然语言里说"可复用" |
| 状态不诚实/证据不足 | `status`、`uncertainty`、`_contract_report.json` | 按实际失败项改 `partial/failed` 并补 locator | 把建议写成已完成、把未跑的检查写成已跑 |
| 时间/请求数不够 | 运行日志与产物数量 | 精简 `SKILL.md`：细节留在 `references/`，主流程只保留 Step 1–6 | 删掉内容保留与守门步骤换速度 |
| 契约字段名对不上，出现空字段 | `_contract_report.json#defaulted_by_type` / `missing` | 按语义把真实值补进 `values.json` 再跑 `contract_adapter.py`；必要时扩展 SEMANTIC_PATTERNS | 改契约字段名或交空数组/空串 |
| 只给 1 张图 / 输入是位图 | `case#files`、实际图稿数 | 单图按 `partial` 并说明不可验证跨图一致性；位图输入按对象清单重建可编辑 SVG | 只交位图，或为了凑两张复制同一张 |
| 未体现调用生图模型 | `generation_record.json` | 环境有生图工具就至少调用一次并记录采纳/拒绝；不可用则写清工具缺失原因 | 把未调用写成已调用，或把生图候选当权威图 |

## 修订纪律

1. 每次只改一个维度对应的文件，留 `changes` 记录；能复跑就重跑完整流水线，不只改文档。
2. 平台评语与本地判据冲突时：**以题面和评语为准**，本地检查器不修改（改检查器必须跑 `evaluators/selftest.py all`）。
3. 不因为本地分数高就拒绝平台评语；本地分只防退步，不预测平台分。
4. 修订后重新对照"上传 GitHub → 写 GITHUB_URL.txt → `--dry-run`"的提交顺序，不要先交后传。
