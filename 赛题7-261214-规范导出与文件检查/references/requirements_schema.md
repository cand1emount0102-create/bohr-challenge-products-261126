# 技术要求字段说明（示意，具体以案例下发为准）

`export_artwork.py` 用「别名 + 大小写无关」读取配置；下表列出已支持的写法与单位。
**字段是否出现由案例决定**；脚本只为出现的要求生成 preflight 指标，不会凭空补要求。

| 标准键 | 常见别名 | 类型/单位 | 处理 |
|-|-|-|-|
| `file_name` | `filename` / `output_file` / `文件名` | 字符串 | 按原名导出；嵌套目录会创建；非法路径会被拒绝 |
| `format` | `file_format` / `export_format` / `fmt` / `格式` | TIFF / PDF / EPS | 缺失时从 `file_name` 后缀推断 |
| `physical_size_inch` | `size_inch` / `figure_size` / `page_size_inch` / `物理尺寸` | `[宽, 高]` 英寸；也支持 `{"width":...,"height":...}` 或 `"3.5x2.6"` | TIFF 用 `figsize × dpi`；PDF/EPS 用 MediaBox/BoundingBox 反算 |
| `dpi` | `resolution_dpi` / `pixels_per_inch` / `分辨率` | 数值 | TIFF 真实写入并在 PIL 中读回；矢量格式不写虚假 dpi |
| `color_mode` | `color_space` / `mode` / `颜色模式` | `RGB` / `RGBA` / `CMYK` / `L`（灰度） | 从 RGBA 画布转换；灰度别名 GRAY/GREY/GRAYSCALE 归一为 L |
| `compression` | `compression_type` / `tiff_compression` / `压缩` | LZW / ZIP / DEFLATE / PACKBITS / RAW | 映射到 Pillow 压缩名；只在未指定压缩时按体积自动择优 |
| `font_family` | `font` / `font_name` / `字体` | 字符串 | 显式写到文本 artist；缺字走候选中文字体回退，`note` 记录 |
| `font_embed` | `embed_fonts` / `font_embedding` / `嵌入字体` | 布尔 | 仅对 PDF/EPS 检查 `/FontFile`；TIFF 为栅格化，不适用 |
| `line_width_min_pt` | `min_line_width_pt` / `最小线宽` | 数值（pt） | 调整 lines/patches/collections/spines/ticks/legend 句柄；从 artist 实测最小线宽 |
| `max_file_size_mb` | `max_size_mb` / `size_limit_mb` / `文件大小上限` | 数值（MiB） | 用 `bytes / 1024^2` 实测；不用改 dpi 标签减小体积 |
| `transparent` | `transparency` / `alpha` / `透明` | 布尔 | TIFF 用是否含 alpha 通道实测；矢量用 `savefig(transparent=...)` |

## 容差（与本地测评器同口径，但不针对它硬编码）

- dpi：±max(1, 1% × 要求值)
- 物理尺寸：±0.02 英寸（更严格的自我要求；本地检查器用 0.05）
- 颜色模式：精确相等；灰度允许 L/LA
- 压缩：要求词与实测词互相包含（如 LZW ↔ tiff_lzw）
- 文件大小：`<= max_file_size_mb`

## 已知边界

- PDF/EPS 不做像素级渲染检查；只用原始字节查页面结构、字体段、BoundingBox 与文本流。
- 位图无法反推"原生细节"；脚本不会把插值放大说成恢复分辨率。
- 字体是否在系统安装由运行环境决定；脚本如实记录请求字体与解析结果。
