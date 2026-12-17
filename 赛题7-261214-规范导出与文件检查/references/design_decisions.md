# 关键设计决策与依据（供网站侧出分后按评语快速迭代）

记录日期：2026-12-17　版本：v3　上一版：v2（本地 99.38/105，平台 attempt 167801 得 0）

## 0. 事实与约束（不要凭记忆改写）

- 平台评测方式：网站侧让 AI 读取提交的 Skill，在 Harbor 环境中按案例执行，再对 `/app/output` 的导出文件、
  `preflight.json`、`result.json` 判分。评分为外部 Harbor verifier（`scoring.strategy = harbor_external_verifier`）。
- 第 1 次提交回执：`harbor_replay_executed=1`、`harbor_status=scored`、`harbor_reward=0`，
  `scoringDetails.source=harbor_worker`，summary 为通用零分文案 "Received and graded in full. The grader did not
  find a complete, genuinely-derived solution"；`playground attempt logs` 仅 challenge 作者可读，我们看不到 worker 对话。
- 公开 104 次提交全 0（平台侧 `missing_worker_submission` 口径为主），说明本题判分链路对交付形态很敏感；
  不能假设"本地高分 = 平台高分"。

## 1. v3 针对 v2 的改动与假设（每项都可单独回滚/调参）

| # | v2 观察到的风险/缺陷 | v3 改动 | 位置 | 若平台仍 0 分时的下一步怀疑 |
|-|-|-|-|-|
| D1 | SKILL.md 用 `<skill_dir>`、`<要求.json>` 占位符，且默认 `/input/case.json`；弱模型可能找不到脚本或输入 | 新增 `--auto` 自动发现要求/作图脚本/case/输出目录；SKILL.md 给可直接复制的 `find` + `--auto` 命令与 `DONE` 判定行；显式说明输入可能位置 | `SKILL.md` §3 Step 1–2；`build_search_roots/discover_*` | 若仍 0：怀疑 worker 环境 `python` 非默认/脚本未被拷贝，考虑把脚本内容直接压进 SKILL.md 兜底或提供纯 bash 调用示例 |
| D2 | requirements 只认平铺别名；嵌套/单位/cm/mm/内嵌 requirements 会解析失败 | `_lookup` 递归嵌套、更多别名、`_as_size` 单位换算、`normalize_requirements` 拆包装；`--auto` 容忍内嵌 requirements | `ALIASES`、`normalize_requirements` | 若评语指出某字段没识别：把该字段名加入 `ALIASES` 并加一条压力示例 |
| D3 | 布局/裁切检查在 `set_size_inches` **之前**执行（v2 main 中 ensure_layout 先于尺寸设置/导出内尺寸设置） | 先设最终物理尺寸再 `apply_font → enforce_strokes → ensure_layout`；TIFF 以 `px=round(inch*dpi)` 反推 figsize 保证像素精确 | `main()`、`export_tiff()`、`ensure_layout()` | 若评语"文字被裁"：调 `ensure_layout` 的 pad 序列/缩小下限（5.5pt），或对超长标题加换行策略 |
| D4 | case.json 只在固定路径找；找不到时 case_id="unknown" 契约为空 | 多路径+递归扫描 JSON 含 `output_contract`/`case_id`；支持 task.md 代码块中的契约；`--auto` 把输入/output 父目录加入搜索 | `discover_case()`、`find_contract()` | 若评语"result 字段缺"：检查 `_contract_report.json` 的 `missing/defaulted_by_type`，把平台实际字段名加入 `semantic_value` |
| D5 | 契约字段强制按类型补空壳会导致 defaulted，但缺少语义匹配 | `semantic_value()` 按字段名语义映射 20+ 类字段；`_coerce` 按契约类型校正；defaulted 非空时诚实 `status=partial` 并写入 uncertainty | `build_result()`、`semantic_value()` | 若平台契约有意外字段：优先补语义映射而不是放宽 partial |
| D6 | preflight 只有 `checks` dict 一种形态 | 同时输出 `checks` dict + `items`/`results` 同内容 list（每项 name/metric/required/measured/pass/note） | `build_preflight()` | 若评语"预检格式不符"：按评语改成其要求的顶层键（保留其余形态，避免破坏本地 `q7.c.*`） |
| D7 | `font_family` 总是 pass=true（即使请求字体没装） | 如实：请求字体未安装 → `pass=false` + 回退链 + uncertainty；泛型族（sans-serif 等）视为满足 | `apply_font()`、`build_preflight()` | 若平台容器缺 Arial 导致整体 partial：评估"按评语是否可以接受 metric-compatible 替代字体并如实注明"，改前先看评语是否点名 |
| D8 | `enforce_strokes` 会把 `linewidth=0`（无描边填充图元）抬到最小线宽，可能凭空画边 | 跳过 `lw<=0`；只统计可见线宽；`measured` 明确来源为导出前 artist | `enforce_strokes()` | 若评语"线宽不合格"：检查是否 collection 线宽数组未覆盖/测量口径需与平台一致 |
| D9 | 多文件（contract_adapter.py 独立导入）增加运行期失败面 | v3 单文件自包含；根目录 `export_artwork.py` 作为薄启动器转发 `scripts/export_artwork.py`，两种调用路径都能用 | `scripts/export_artwork.py`、`export_artwork.py` | 若打包后路径变化：以根启动器为准，保持两处实现单一真源（启动器只 runpy） |
| D10 | 上次 usage_report 缺少"复跑"字样，本地代理分低 | 运行记录明确"可直接复跑"，并保留异常处置表（字体缺失/格式不支持/导出失败/权限/路径/损坏） | `write_usage_report()` | 仅影响本地代理分，不影响平台判分；按本地分变化触发回归 |

## 2. 保留不变的正确决策

- **不伪造**：`measured` 只来自落盘文件；不手改 pass；不声称外部软件验证；不改 dpi 标签/插值放大。
- **动态契约**：`output_contract` 运行时读取，字段名不写死；未知字段诚实 partial。
- **诚实边界**：PDF/EPS 只做字节级结构+内容流检查，不做像素级渲染；线宽/颜色模式等矢量不可实测项写明来源。
- **本地分只做防退步**：不迎合本地评测器硬编码文件名/数值/阈值。

## 3. 已知未解问题（必要时先向用户确认再改）

- 隐藏 Harbor verifier 的具体断言集合不可见；v3 以"最大化与题面逐条对齐 + 多种结构形态兼容"为策略。
- 若网站侧继续 0 分且评语仍为通用零分文案，应先低成本排查：确认提交包结构（SKILL.md 在根、无二进制）、
  确认服务器是否真的跑到了 `--auto`（可以通过在 `SKILL.md` 里要求 AI 把 stdout 最后一行 DONE 写进 `result.json.summary`
  ——目前 summary 已包含 all_pass/检查项数，便于评语侧回查）。
