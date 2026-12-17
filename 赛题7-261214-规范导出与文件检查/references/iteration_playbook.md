# 平台评语 → 定点修改手册

原则：**一次只改一个主要假设**；先复制上一版为 `vN+1/`，改完跑本地测评器确认无退步，再决定是否消耗正式提交额度。
本手册给的是"改哪里、怎么验证"，不承诺平台一定加分。

## A. 先判定评语属于哪类问题（2026-12-17 第 1 次提交得 0 的复盘入口）

第 1 次提交（v2，attempt 167801）本地 99.38/105，但网站侧 `harbor_reward=0`、评语
"Received and graded in full. The grader did not find a complete, genuinely-derived solution"。
说明：**不是"没收到包"**（`harbor_replay_executed=1`），而是 worker 回放后隐藏判分未通过。
在看不到 worker 原始对话的前提下，v3 优先消除三类最可能原因（详见 `design_decisions.md`）：

1. **弱模型没跑到脚本 / 找不到输入输出**：SKILL.md 里 `<skill_dir>`、`<要求.json>` 占位符 + 只假设 `/input/case.json`。
   v3：`--auto` 一条命令自动发现输入与输出目录；SKILL.md 给出可直接复制的 `find` 定位命令与 `DONE` 判定行。
2. **脚本对真实 requirements/契约写法的兼容不足**：v3 支持递归嵌套、更多别名、cm/mm 单位、内嵌 requirements、
   自动搜 case.json/task.md 中的 output_contract、语义字段映射；契约未知字段诚实降级 partial。
3. **布局检查顺序缺陷**：v2 先检查裁切再 `set_size_inches`，换尺寸后可能裁切；v3 先设最终尺寸再做布局与字号修复。
4. **预检/结果结构只兼容一种形态**：v3 的 `preflight.json` 同时给 dict(`checks`) 与 list(`items`/`results`)；
   result.json 同时给 `artifacts`(对象列表) 与 `files`(字符串列表) 及语义字段。

## B. 评语关键词 → 改动位置

| 评语关键词（中/英） | 优先怀疑 | 改动位置 | 验证方法 |
|-|-|-|-|
| "导出文件缺失 / file not found" / "没有产物" | AI 没跑到脚本，或输出目录/输入路径假设错 | `SKILL.md` Step 1–2（`--auto` 命令、`DONE` 行）；`export_artwork.py::build_search_roots/discover_*` | 造一个非标准目录结构（输入在 /tmp/caseA/），跑 `python export_artwork.py --auto` 确认自动找到并写输出 |
| "result.json 字段不全 / contract missing" | 契约字段名没匹配/没找到 case.json | `find_contract()`、`semantic_value()`、`build_result()` | 抽查 `_contract_report.json`：`missing`/`defaulted_by_type` 为空；造不同字段名契约测试 |
| "格式不符 / format mismatch" | 扩展名对但文件头不对 | `magic_format()`；`export_tiff/export_vector` | 看 `preflight.checks.format.measured` 是否由 magic bytes 得出 |
| "分辨率 / dpi 不对" | 像素与 dpi 标签不同源 | `export_tiff()`（`px=round(inch*dpi)` 反推 figsize） | Pillow 读回 dpi、size、反算 inch |
| "尺寸 / physical size 不对" | 检查时机早于最终画布尺寸；EPS BoundingBox 取错 | `main()` 中 set_size_inches 顺序；`measure_file()`（HiRes 优先） | 用尺寸与 make_figure 内置尺寸不同的脚本测（如 6×4 → 要 3×2） |
| "颜色模式 / CMYK/RGB" | RGBA→CMYK 转换失败或 alpha 处理错 | `export_tiff()` 的 mode 分支 | PIL `Image.mode` 实测；透明+非透明两组 |
| "压缩 / compression" | Pillow 压缩名不匹配 / 别名误判 | `COMPRESSION_MAP`、`compression_compatible()`、`export_tiff()` 候选 | 实测 `preflight.compression.measured`（如 ZIP→`tiff_adobe_deflate`） |
| "字体缺失 / font" | 请求字体未安装或 CJK 方块 | `resolve_families()`、`apply_font()`、`preset_fonts()` | 看 `font_family.resolved/pass/note` 与 `uncertainty`；不谎称外部软件验证 |
| "字体未嵌入 / not embedded" | 用了 Type3/核心字体；EPS 字体段写法 | `export_vector()`（fonttype=42）；`measure_file()` EPS 字体段 | 扫 `/FontFile[23]?` 与 `%%!PS-TrueTypeFont` |
| "线宽 / line width" | 只改 rcParams 或误改 linewidth=0 的无描边图元 | `enforce_strokes()` | 看 `min_stroke_pt.measured`（artist 来源已在 note 说明） |
| "文字被裁 / clipped labels" | 布局在错误尺寸上检查；标题过长 tight_layout 无效 | `ensure_layout()`（set_size 之后调用；tight_layout→字号逐级缩小） | 造 6×4 in 图 + 超长标题 + 要求 2.5×1.8 in 的压力例；`clipped=[]` |
| "预检造假 / measured not real" | 手填或复制 required | `measure_file()`、`build_preflight()` | 本地 `q7.c.honest` 必须 1.0；抽一个字段用独立 Pillow 复核 |
| "预检结构不符" | 期望 list vs dict、字段名不同 | `build_preflight()`（checks + items + results） | 两套读取方式都能拿到 required/measured/pass |
| "体积超限 / file too large" | 默认压缩不合适；已指定压缩时不能擅自替换 | `export_tiff()` 候选策略 | 真字节数复算 MiB；指定压缩+超限时如实 pass=false |
| "可靠性 / 多格式" | 只测 TIFF | `references/requirements_schema.md` 格式矩阵 | 跑 `evaluation/case_local/run_matrix_v3.py` 全格式 |
| 评语指出"未被要求的外部软件验证声称" | 文案越界 | `usage_report` 边界段、`SKILL.md` H6 | 全文检索 Photoshop/Illustrator/已验证 等词 |

## C. 禁止的"优化"

- 为了让 `all_pass=true` 手改 `measured` 或 `pass`；
- 为了本地分变高往评测器塞特判、固定文件名/数值；
- 改 TIFF 头 dpi 标签、插值放大后说成原生细节；
- 没实际运行就写"已在 Photoshop/Illustrator 打开验证"；
- 把运行时二进制产物放进提交包（pdf/docx/pptx/png/tif/eps 等）。

## D. 出分后 5 步改版流程（预留的二次修改空间）

1. `cp -r 261214_Q7/vN 261214_Q7/v{N+1}`，只在新目录改；保留旧版可回滚。
2. 在 `references/design_decisions.md` 记下本轮要验证的**一个假设**及对应评语证据。
3. 按 B 表定位改动点；同步更新 `SKILL.md` 规则编号若涉及行为变化。
4. 重跑本地回归：`python evaluators/run_eval.py Q7 --outputs runs/q7_v{N}/output --skill 261214_Q7/v{N} --baseline runs/q7_baseline/output --md reports/q7_v{N}.md`
   + `python 261214_Q7/evaluation/case_local/run_matrix_v3.py --skill 261214_Q7/v{N}`；
   两个数（实际效果、使用增益）不得退步，矩阵全 `all_pass=true`。
5. 重建 trace（真实执行记录）→ 更新 `submission/` → `preflight_skill.py` 全绿 → `--dry-run` → 用户确认后再提交。
