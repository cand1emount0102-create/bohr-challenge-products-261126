# 平台评语 → 定点修改手册

原则：**一次只改一个主要假设**；先复制上一版为 `vN+1/`，改完跑本地测评器确认无退步，再决定是否消耗正式提交额度。
本手册给的是"改哪里、怎么验证"，不是承诺平台一定加分。

| 评语关键词（中/英） | 优先怀疑 | 改动位置 | 验证方法 |
|-|-|-|-|
| "导出文件缺失 / file not found" / `missing_worker_submission` | AI 没跑到脚本，或输出目录不对 | `SKILL.md` §Step 2 的命令块：把 `<skill_dir>` 与 `/app/output` 写得更明确；补一条"先确认三件套存在"的命令 | 按 SKILL 重新跑一遍，确认 stdout 有 `导出文件`/`预检` 两行 |
| "格式不符 / format mismatch" | 扩展名对了但文件头不对 | `export_artwork.py::export_tiff/export_vector`、`magic_format` | 检查 `preflight.json` 的 `format.measured` 是否为 magic bytes 实测值 |
| "分辨率 / dpi 不对" | 像素尺寸与 dpi 标签不同源 | `export_tiff()`：`figsize × dpi` 渲染，再以同一 dpi 写 TIFF | PIL 读回 dpi 与 size，反算物理尺寸 |
| "尺寸 / physical size 不对" | figure 尺寸在作图脚本里被 `tight_layout` 改变 | `export_tiff()` 中 `set_size_inches` 的调用顺序；`ensure_layout()` | 从落盘文件反算 inch，容差 ±0.02 |
| "颜色模式 / CMYK/RGB" | 从 RGBA 直接存 CMYK 失败 | `export_tiff()` 的 `mode` 转换分支 | PIL `Image.mode` 实测 |
| "压缩 / compression" | Pillow 不接受指定压缩名 | `COMPRESSION_MAP`、`export_tiff()` 候选列表 | 检查 `compression.measured` 是否来自 PIL 标签 |
| "字体缺失 / font" | 请求字体未安装或 CJK 变方块 | `apply_font()` 的 `CJK_CANDIDATES` 与显式 artist 设置 | 查 `font_family.note` 与 `resolved`；不声称外部软件兼容 |
| "字体未嵌入 / font not embedded" | PDF 用了 Type3/核心字体 | `export_vector()` 的 `pdf.fonttype=42`、`ps.fonttype=42` | 扫 `/FontFile[23]`；若仍不嵌入，`pass=false` 如实报 |
| "线宽 / line width" | 只改了 rcParams，已有 artist 未更新 | `enforce_strokes()`：逐 artist 调整 | 看 `min_stroke_pt.measured`，而非只看 `required` |
| "文字被裁 / clipped labels" | `tight_layout` 不足或标签过长 | `ensure_layout()` 的 pad 序列；必要时给图脚边距 | `text_completeness.clipped` 应为空；非空就写 uncertainty |
| "预检造假 / measured not real" | 手填数值或复制 required | `build_preflight()`、`measure_file()`；只允许从落盘文件取数 | 本地测评器 `q7.c.honest` 必须为 1.0 |
| "预检字段不全 / contract" | 契约字段运行时变了 | `contract_adapter.py` 的契约发现；`values` 映射 | `_contract_report.json` 的 `defaulted_by_type` / `missing` 应为空 |
| "体积超限 / file too large" | 默认压缩不合适 | 仅在配置**未指定**压缩时调整候选顺序 | 用真实字节数复算 MiB；不要改 dpi 标签 |
| "可靠性 / 多格式" | 只测过 TIFF | `references/requirements_schema.md` 的格式矩阵，补 PDF/EPS 自备样例 | 三种格式各跑一次 `export_artwork.py` |

## 禁止的"优化"

- 为了让 `all_pass=true` 手改 `measured` 或 `pass`；
- 为了让本地分变高，往评测器里塞特判、固定文件名/数值；
- 改 TIFF 头里的 dpi 标签、插值放大后说成原生细节；
- 在没有实际运行的情况下写"已在 Photoshop/Illustrator 打开验证"。
