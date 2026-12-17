# 最小调用示例（示意，不是真实案例结果）

> 下面路径是容器内的通用约定；本地复刻时把 `--case` 指向本地复刻案例，`--input` 指向其图稿，并相应改工作/输出目录。

```bash
# Step 1 读取契约、语言版本与标签对照表
python scripts/prepare_case.py --case /input/case.json --out-dir /app/work

# Step 1b 含中文时探测字体（缺字体要如实记录）
python scripts/detect_fonts.py --require-cjk --out /app/work/font_probe.json

# Step 2 矢量原图：逐文字节点原位替换并自动换行/字号（位图原图走生图通道，见 layout_rules.md）
python scripts/fix_svg_labels.py \
  --input <输入图.svg> --labels /app/work/labels.json \
  --language <case_brief.json 中的 language_version> \
  --out /app/output/figure1.svg --layout-plan /app/work/layout_plan.json

# Step 4 从最终图稿实测核验，并生成标签核对结果
python scripts/verify_figure.py \
  --input <输入图.svg> --output /app/output/figure1.svg \
  --labels /app/work/labels.json --language <同上> \
  --check-out /app/output/label_check.json --report-out /app/work/verification.json

# 可选：有渲染库时出预览；无库时报告 tool_missing
python scripts/render_preview.py --svg /app/output/figure1.svg \
  --png /app/work/figure1_preview.png --report /app/work/preview_status.json

# Step 5 组装 values.json（从本次真实产物读取），再按 output_contract 动态写 result.json
python scripts/assemble_values.py <run_dir 含 work/ 与 output/>
python scripts/contract_adapter.py --case /input/case.json \
  --values /app/work/values.json --out /app/output/result.json \
  --artifacts /app/output/figure1.svg /app/output/label_check.json

# Step 5b 写真实运行说明与复跑记录
python scripts/write_usage_notes.py --work-dir /app/work --out-dir /app/output \
  --skill-dir /skills/weekly-skill

# 可选：离线自测确定性脚本（合成样例，不调用模型/网络）
python scripts/selftest_q6.py
```

示意 `values.json`（**示意结构，字段以运行时契约为准**）：

```json
{
  "figures": ["figure1.svg"],
  "label_check": [{"id": "lbl_1", "wrong": "<from input>", "correct": "<from input>",
                   "actual": "<read from final figure>", "match": true}],
  "language_version": "<from case>"
}
```

`result.json` 里每个字段都必须来自这一步的真实产物；`_contract_report.json` 中
`defaulted_by_type` 列出的字段在交付前必须替换为真实值。
