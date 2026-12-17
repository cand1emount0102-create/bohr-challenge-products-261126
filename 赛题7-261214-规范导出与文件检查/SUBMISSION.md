# Q7 · 规范导出与文件检查 · 提交说明

## 好任务

本 Skill 面向「给定技术要求配置 + 已有 matplotlib 作图脚本」的科研图稿交付场景：输入是一份技术要求 JSON（目标文件名、格式、物理尺寸、分辨率、颜色模式、压缩方式、字体、字体嵌入、透明度、最小线宽、文件大小上限等，字段写法可能为 camelCase/中文/嵌套/带 cm、mm 单位）和一个提供 `make_figure()`（返回 matplotlib Figure）的 Python 作图脚本；期望产出是：按 `file_name` 落盘的真实 TIFF/PDF/EPS 文件、逐项基于真实文件实测的 `preflight.json`（每项 `required`/`measured`/`pass` + 汇总 `all_pass`），以及符合平台统一约定与本案例 `output_contract` 的 `result.json`。

它解决的是科研绘图交付中最容易被"看起来没问题"掩盖的一类失分：预览正常但导出后边缘文字被裁、特殊符号/中文缺字、dpi/物理尺寸/颜色模式/压缩与要求不符、字体未嵌入、线宽不足、体积超限，或预检报告只是把 required 抄成 measured。判据是机器可核验的文件属性与真实实测，而不是主观观感，因此机制化后换案例、换格式仍然成立，值得做成可复用 Skill。

明确不处理：新增科学数据分析、重新设计图稿内容、在外部软件中做兼容性认证（不声称）、把位图插值放大或改 dpi 标签谎称为原生高分辨率、把运行时二进制图件放进提交包。

## 好作品

提交包是可复用的纯文本 Skill：入口 `SKILL.md` 带有效 `name`/`description` frontmatter，硬规则编号（H1–H10）与步骤绑定；核心是单文件自包含脚本 `scripts/export_artwork.py`（根目录 `export_artwork.py` 为同一实现的薄启动器，两条调用路径均可）。接口严格支持题面约定 `export_artwork.py <要求.json> <作图脚本.py> <输出目录>`，另提供 `--auto` 自动发现要求文件、作图脚本、`case.json` 与输出目录，弱模型照抄一条命令即可跑通。

主要步骤与判断规则：

1. **Step 1 读环境/契约**：列目录确认输入位置；运行时读取 `case.json` 的 `output_contract`，字段名不写死，并支持从 `task.md` 代码块与 JSON-Schema 形态发现契约。
2. **Step 2 一条命令导出 + 实测**（脚本内部顺序）：按配置解析要求（别名、camelCase、递归嵌套、单位换算、内嵌 requirements）→ 先设最终物理尺寸 → 预设并显式设置字体族（缺字走候选中文字体回退）→ 逐 artist 抬升低于要求的线宽（跳过 `linewidth=0` 的无描边图元）→ 在最终画布下逐文本核对边界并修复（隐藏视图外自动刻度、`tight_layout` pad 序列、越界文本按比例缩小/超宽换行，保留全部字符）→ 按格式导出（TIFF 以 `round(inch×dpi)` 原生渲染目标像素并转换 CMYK/RGBA/L、按指定/自动压缩；PDF/EPS 保留矢量并用 Type42 嵌入字体）→ **重新打开落盘文件实测** → 写 `preflight.json`、`result.json`、`_contract_report.json`、`usage_report.md`。
3. **Step 3 核对三件产物**：`DONE` 行 + `all_pass`/`status`/未过项/契约报告；未通过项保留真实结果，绝不手改 `measured`/`pass`。
4. **Step 4 失败处理表**：字体缺失、CJK 缺字、压缩不支持、超体积、字体未嵌入、文字裁切、找不到 case.json、输出目录权限、契约未知字段，逐条给出不沉默、不造假的处置。

`references/` 分工：`requirements_schema.md` 记录字段别名、单位、容差与测量边界；`usage.md` 说明适用/依赖/调用/限制；`iteration_playbook.md` 把常见评语关键词映射到代码位置与验证方法；`design_decisions.md` 记录关键决策依据与可回滚的假设，便于网站侧出分后按评语快速改版。

复用方式：换案例只换技术要求 JSON 与作图脚本（或直接 `--auto`），命令不变；`usage_report.md` 留下本次实际命令、版本、文件 SHA-256、实测表与未解决项。

## 好效果

以下均为本地复刻案例与自备压力样例上的**实际做过的验证**（不声称平台分数，本地评测器仅用于防退步与找缺口）：

1. **本地复刻主案例**（TIFF / CMYK / LZW / 300dpi / 3.5×2.6in / Arial / 最小线宽 0.5pt / 上限 20MB）：一条命令产出 `figure1.tiff`、`preflight.json`、`result.json`；独立 Pillow 读回为 `CMYK 1050×780, 300dpi, tiff_lzw`，与预检 `measured` 一致，12 项检查全部通过、`all_pass=true`、`status=success`；契约 3/3 字段语义填充，`_contract_report.json` 无 missing/defaulted。本地配对评测：同输入基线 30.65/105 → 本 Skill 99.38/105（实际效果 39.42/40、使用增益 24.96/25），仅本地 GitHub 代理项 5 分与"输出目录含脚本"代理项未取，未伪造运行产物。
2. **自建 13 例泛化矩阵**（`evaluation/case_local/run_matrix_v3.py`，独立 Pillow/原始字节复核，13/13 通过且 `all_pass=true`）：TIFF CMYK+LZW、TIFF RGB+ZIP 别名、TIFF 灰度+嵌套字段+cm 单位、PDF 字体嵌入、EPS 字体嵌入、TIFF RGBA 透明+PACKBITS、CJK+超长标题+画布尺寸不一致的裁切压力、PDF 不嵌入字体、带同目录数据依赖的脚本、未指定压缩+体积上限自动择优、`--auto` 自动发现+JSON-Schema 契约、未知契约字段诚实降级 `partial`、camelCase 字段名。
3. **矩阵实际暴露并修复的真实缺陷**：① 自动刻度会生成落在视图范围外的标签，在窄画布上形成边缘半截数字——改为在最终尺寸 draw 后隐藏视图外刻度并反复核对；② v2 先查裁切再改尺寸导致换尺寸后可能裁切——v3 先设最终物理尺寸再布局检查；③ 超长标题在窄画布上缩小到 5.5pt 仍溢出——新增按宽度折行（保留全部字符）；④ 未知契约字段名 `novel_metric` 被过宽的 `metric` 关键字误匹配——收紧为精确字段集合，未知字段正确进入 `defaulted_by_type` 且 `status=partial`；⑤ `enforce_strokes` 曾会把 `linewidth=0` 的无描边图元抬出可见边——改为跳过 `<=0`。
4. **平台调用形态模拟**：把输入放在非标准子目录（`input/custom_spec.json` 等），按 `SKILL.md` 只执行 `python export_artwork.py --auto --output out`，自动发现要求/作图脚本/case 并产出全部三件套；根目录与 `scripts/` 两种入口的三参数调用均实测通过。
5. **可视化抽检**：导出 TIFF 转 PNG 人工目检（主案例与 CJK 压力例），中文字形正常、标题已折行、边缘无半截刻度文字。

仍会失败或有限制的情况：系统未安装请求字体时严格如实 `font_family.pass=false` 并按候选字体回退，不谎称已使用请求字体；PDF/EPS 只做原始字节级结构、字体段与解压内容流检查，不做像素级渲染比对；位图无法反推原生线宽/字体名，`min_stroke_pt` 的 `measured` 来自导出前 artist 真实线宽并在 note 注明；矢量透明度只以 `savefig(transparent=...)` 控制未做像素级 alpha 验证；文字完整性检查基于渲染器坐标系而非 OCR；未在任何外部软件中打开验证，也未声称此类验证。
