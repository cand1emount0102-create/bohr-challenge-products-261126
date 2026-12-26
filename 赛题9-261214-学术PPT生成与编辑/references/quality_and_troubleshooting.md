# 质量、审计与排错（v4 Editorial）

## 1. 质量判据：先可信，再可读，最后才是“漂亮”

| 维度 | v4 的做法 | 可核验证据 |
|---|---|---|
| 内容与证据忠实 | 只用原文抽取的数字/条件/样本/引文；关键数字保留单位、上下标与有效位；推算显式登记 | `paper_analysis.json`, `evidence_map.json`, `slide_gold.json`, `verification.json` 数值轨迹 |
| 叙事结构 | 11页为“问题→设计→证据链×5→边界→结论”，每页结论先行；标题不是“结果1/方法”空标签 | `slide_plan.json` 的 role/claim/time_sec；逐页 notes |
| 视觉设计 | 封面深墨绿；内容暖纸底；三色语义；11种不同信息结构；卡片/大数字/柱图/能垒条/轨迹/深色收束 | 实际 `preview_slide*.png` |
| 可编辑性 | 全部文字、卡片、箭头、编号、柱图、条形、轨迹均为原生对象；只有原始实验图是位图 | python-pptx shape/text/chart 检查；`build_report.json` |
| 图表溯源 | 原始图保留原始字节；性能柱图从 story.groups 重绘；坐标/图例/数据标签绑定；不把编辑性示意冒充实测 | `chart_policy.json`（embedded_original_source / native_chart_redrawn / native_quantitative_bars / native_trajectory_redrawn / native_process_diagram） |
| 演示可用性 | notes 写成真正讲稿，不是页面文重复；PDF/PNG 实际渲染与页数一致；标题/正文无越界、无明显孤字 | notes 长度与 Jaccard、render_log、逐页目检 |
| 交付规范 | `result.json` 动态契约；相对 preview 路径；版本快照与运行记录；重跑命令明确；提交只含代码/文本 | `_contract_report.json`, `version_history.json`, `run_log.json` |

**诚实边界**：v4 的检查器能证明“文本/结构与文件事实一致”，不能证明论文结论科学上为真或演示者表达自然；后者仍需作者/领域专家复核。视觉折行随字体/渲染器变化，换机器要重新渲染并目检。原图由 PDF 抽图工具得到，其颜色/分辨率是论文源质量。

## 2. 25项成品审计（check_editorial.py）

审计是**实际 PPTX**，不是 source plan；任一项 critical 失败，end-to-end 退出码非0，finalize status=partial。示例交付通过 25/25，包括：

1. 实际 `.pptx` 可由 python-pptx 解析；
2. deck SHA256 与 build_report 一致；
3. pptx页数=spec页数；
4. 页数≤输入 slide_limit（默认14）；
5. 页尺寸为16:9（13.333×7.5in）；
6. 每页有非空 notes，长度≥80字符（本稿min138）；
7. notes不能是页面文案的复述（可见文案 bigram Jaccard≤0.62；示例notes更口语讲解）；
8. 所有形状在页面安全边界内（无越界或只有可忽略误差）；
9. 无空文本框；
10. 无遗留模板 placeholder；
11. 各页最大字号≥22pt，标题字号≥26（实测非空标题字号≥27）；
12. 第7页原生 chart 的 series/categories/values 与 story.groups 逐个一致（不使用伪造图像）；
13. 嵌入原图哈希与 `figures_map/figures` 源文件一致（本稿图1/图3）；
14. 每页 claim 有 evidence locator；
15. evidence内 Fig./Table 引用可解析到抽取证据；
16. 叙事 archetype 多样（unique≥min(5,页数)；本稿11页11种）；
17. 可见文本密度阈值（单页≤520字符；本稿最大477）；
18. editorial_validation.ok 且无 error；
19. 文中每个被抽取的数字至少可溯源，未溯源列表空（本稿检查71个 candidates，untraced=0）；
20. version_history schema=v4，存在快照记录；
21. edit_log/slide_diff 覆盖每页（1..N）；
22. 每页有 before/after/reason 的重构说明（对本稿是重排/重写）；
23. render后端的 status=success 且不是只用JSON假装；
24. PDF页数=pptx页数且pages_match=true；
25. 逐页PNG数=页数且文件mtime不早于deck生成。

另有 renderer 警告、源文件抽取警告进入 `uncertainty`；例如 PowerPoint COM 存在时仍返回“未找到 LibreOffice”的无害提示被过滤。不要把 warning 当 success，也不要隐藏真实风险。

## 3. 生产自测证据（本稿运行）

- `run_pipeline.py --phase finish --work runs/q9v4/work --outdir runs/q9v4/output`：`status=success`；步骤 rc 均0。
- build：`slides=11 notes=11 native_charts=[7] pictures=[5,6]`；每次重建会刷新ZIP/时间元数据，sha 以该次 `verification.json.deck_sha256` 为准。
- render：`backend=powerpoint-com`，`pdf_pages=11 deck_slides=11 pngs=11 status=success`。
- audit：`25/25 passed; critical_failed=[]`。
- finalize：`contract_fields=9 filled=9 missing=[] previews=12`（11PNG+PDF）。
- 独立 smoke：从只带 case_Q9.json 的全新 work 运行 prepare（2次抽取：6/6图，source PDF、中文/英文元数据）→ 写 story → finish，同样25/25 success；证明不是只在已有缓存目录偶然可跑。
- 负向检查：不存在的 `--case` 立即退出2；有效输入但未由模型写 story 时 prepare 不伪造 `story.json`，不会把 `story_template.json` 当成品；材料化校验失败时流水线在build前停。

**目视复核记录**：曾实际发现并修好——第5页`18% → 34%`在窄卡里与label重叠；第7页4.2×副标签折行；第9页折线100%标签压y轴刻度；第11页机理小字折成孤行；第2页中文句首标点。处理优先改文案/字段/局部字号，保留安全区；最后一次11页PNG逐页看过才提交。

## 4. 快速排错

| 症状 | 根因 | 处置 |
|---|---|---|
| materialize 报 缺字段/数组超长 | story作者没按archetype契约 | 看 `editorial_validation.json/errors`，只改 story |
| 报 untraced numbers | 页面出现只有抽取/seed没有的数字（常是多余推算） | 删非必要数，或改为原文直接数；推写在 derived_numbers 并确认基值在证据；不要改检查器 |
| build报图不存在 | figure_path 写错/相对路径不在work | 用 `figures_map.json` 的 `path` 对应 `work/figures/figNN_data.png` 这类相对路径；重跑finish，extract_missing用--refresh |
| 渲染失败/没PNG | 本机无PowerPoint COM也无LibreOffice；COM被占用/不可用 | 看 `work/logs/7_render_preview.log` 与 `render_log.json`；在支持环境重跑，不把partial当成功 |
| PNG有溢字/孤字 | 文案长、单位/箭头令牌折断 | 缩短该metric/hero label/副标签，或改短标题/换archetype；重跑finish并目检，不要降到字号下限以下 |
| notes检查失败 | 太短或抄可见文案 | 每页讲清因果/证据/边界/过渡，120–220字且不是逐条复读 |
| 修改后sha变化 | build写时间戳/ZIP元数据可能变；每轮必须重新审计 | 以当次 `verification.deck_sha256` 为准，不复用旧结论 |
| contract字段缺失 | out契约新增字段而finalizer不识别 | 在 `finalize_editorial.values` 映射提供真实值；保持动态contract_adapter，不写死旧的9字段 |

## 5. 版本与提交

- 成品快照：`work/versions/v4/story.json` + `editorial_spec.json`；`version_history.json` 记录本轮编辑式重构的what/why/rollback。历史v1/v2/v3不混进v4交付。
- 需要重改：改 `work/story.json`（文案/字段）→ 重跑 `--phase finish`。如果改的是设计/编译器，跑完必须在全新smoke work也通过，再更新文档/版本号。
- GitHub提交仅含 `v4/SKILL.md`, `scripts/*.py`, `assets/*.json`, `references/*.md`；不含运行产物。运行产物留本地 `runs/q9v4/output` 供预览/平台评审。
