# 技术要求字段说明与测量边界

`export_artwork.py` 用「别名 + 大小写/连字符无关 + 递归嵌套查找 + 单位换算」读取配置；
**字段是否出现由案例决定**：只为配置里出现的要求生成 preflight 指标，不凭空补要求。

| 标准键 | 常见别名（含嵌套/中文） | 类型/单位 | 处理与实测来源 |
|-|-|-|-|
| `file_name` | `filename` / `output_file` / `target_file` / `figure_file` / `输出文件` / `文件名` | 字符串 | 按原名导出（含子目录自动创建）；preflight 对比落盘 basename |
| `format` | `file_format` / `export_format` / `target_format` / `fmt` / `格式` | TIFF / PDF / EPS | 缺失时从 `file_name` 后缀推断；**校验用 magic bytes，不信扩展名** |
| `physical_size_inch` | `physical_size` / `size_inch` / `figure_size` / `page_size_inch` / `dimensions_inch` / `物理尺寸` / `尺寸`；或 `{width,height,unit}`、`"3.5x2.6"`、拆开的 `width_*`/`height_*` | 英寸（识别 `cm`/`mm`/`pt` 后缀或字符串单位并换算） | TIFF：像素 ÷ 实测 dpi；PDF：MediaBox pt ÷ 72；EPS：HiResBoundingBox/BoundingBox pt ÷ 72 |
| `dpi` | `resolution_dpi` / `pixels_per_inch` / `ppi` / `resolution` / `分辨率` | 数值（或 `[x,y]`） | TIFF：PIL 读取落盘文件 resolution 标签（无 dpi 时回退读 TIFF tag 282/283/296）；PDF/EPS：矢量格式不写虚假 dpi |
| `color_mode` | `color_space` / `colour_mode` / `image_mode` / `颜色模式` / `色彩空间` | RGB / RGBA / CMYK / L（GRAY/GRAYSCALE/灰度）/ LA / 1 | TIFF：PIL `Image.mode` 实测；矢量格式不做位图色彩模式强制 |
| `compression` | `compression_type` / `tiff_compression` / `compress` / `压缩` | LZW / ZIP / DEFLATE / PACKBITS / RLE / NONE | TIFF：Pillow 压缩名映射 + 语义别名（ZIP↔`tiff_adobe_deflate`、LZW↔`tiff_lzw`），实测值来自 PIL `info["compression"]`；PDF：扫描 `/FlateDecode` |
| `font_family` | `font` / `font_name` / `typeface` / `fonts` / `字体`（可为字符串/列表/对象） | 字符串 | 显式 `set_fontfamily` 到全部文本 artist（含 title/tick/legend/annotation/fig.text）；未安装则回退并如实 `pass=false` |
| `font_embed` | `embed_font` / `embed_fonts` / `font_embedding` / `嵌入字体` | 布尔/字符串（true/false/是/否/嵌入） | PDF/EPS：设 `pdf.fonttype=42`/`ps.fonttype=42`；PDF 扫 `/FontFile[23]?`，EPS 扫 `%%!PS-TrueTypeFont`/`/FontType 42`/`/FontFile`；TIFF 栅格化不适用 |
| `line_width_min_pt` | `min_line_width_pt` / `minimum_line_width_pt` / `min_linewidth` / `min_stroke_pt` / `最小线宽` | 数值 pt（`_mm` 后缀自动换算） | 导出前逐 artist 抬升（lines/patches/collections/spines/ticks/legend handles，跳过 `linewidth<=0` 的无描边图元），`measured` 为 artist 实测最小值并在 `note` 注明来源（位图无法反推线宽） |
| `max_file_size_mb` | `max_size_mb` / `size_limit_mb` / `max_mb` / `文件大小上限` / `体积上限`（`_kb`/`_bytes` 后缀换算） | 数值 MiB | 落盘文件字节数 ÷ 1024²；超限如实 `pass=false`（未指定压缩时才自动换更高压缩候选） |
| `transparent` | `transparency` / `alpha` / `background`（`"transparent"`/`"white"`）/ `透明` | 布尔/描述 | TIFF：以落盘 mode 是否含 alpha 实测；PDF/EPS：`savefig(transparent=...)` 并注明未做像素级 alpha 验证 |

## 容差（自检用，不针对本地测评器硬编码）

- dpi：±max(1, 1% × 要求值)
- 物理尺寸：TIFF ±0.02 in；PDF/EPS ±0.05 in（EPS 整数 BoundingBox 舍入）
- 颜色模式：精确相等（灰度允许 L/LA；RGBA 要求允许 RGBA）
- 压缩：语义别名等价判定（见上）
- 文件大小：`<= max_file_size_mb`

## 测量边界（写进 preflight 的 `note`/`measurement_methods`）

- TIFF：Pillow `load()` 完整解码；dpi/size/mode/compression 均读取落盘文件；**不通过修改 dpi 标签或插值放大伪造细节**。
- PDF：原始字节查 `%PDF` 头、MediaBox、页数、字体引用、`/FontFile*`；Flate 解压内容流后查文本算子（Tj/TJ）与矢量绘制算子；不做像素级渲染比对。
- EPS：原始字节查 `%!PS-Adobe`/EPSF、BoundingBox/HiResBoundingBox、Prolog、字体段、EOF；不做像素级渲染。
- 文字完整性：在**最终画布尺寸**下用渲染器坐标系逐文本 bbox 对比画布 bbox；不做 OCR/像素级渲染比对。
- 未在 Photoshop/Illustrator 等外部软件中打开验证，也绝不这样声称。
