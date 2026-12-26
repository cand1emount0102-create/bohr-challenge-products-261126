# 证据闸门与四态（evidence_gate）

`scripts/evidence_gate.py` 在每次流水线第 5 步运行，读 `work/deck_spec.json` 与 `work/paper_pages.json`，
写 `work/evidence_gate.json`；结果并入 `result.json.gates`，逐页引文并入 `result.json.deliverable.slides[].evidence`。

## 三个闸门

| 闸门 | 问什么 | 判据 | 输出 |
|-|-|-|-|
| `quote_gate` | 页面挂的引文是不是论文原文里逐字存在的句子？ | 归一化（空白折叠、PDF 断行连字符还原、括号内/标点旁空白收紧）后 `quote` 必须是论文文本的子串 | `status/checked/passed/fails/fail_items`；逐条 `verified` 或 `not_found` |
| `numeric_gate` | 页面上的每个小数/百分数/带单位数，本页引文里有没有逐字出现？ | 数字 token 在本页 `quotes` 拼文中按数字边界匹配（`18.6` 不匹配 `18.60`） | `checked_numbers/backed/unbacked{slide:[token]}` |
| `coverage_gate` | 有多少页至少有一条已验证引文？ | `quotes_verified>0` 的页数 / 总页数 ≥ `evidence_coverage_min`(0.8) | `slides_with_evidence/ratio/pass` |

## 四态（显式，未运行 ≠ 通过）

| 状态 | 含义 |
|-|-|
| `enforced` | 闸门真的跑了（有可读论文文本 + spec 提供 `quotes`） |
| `skipped_not_provided` | spec 没有任何 `quotes[]`：闸门没跑，**不能算通过** |
| `not_found` | 单条 quote 在论文文本中找不到（改写/取整/换算/错字/编造） |
| `unreadable` | 论文文本不可用（提取失败/空），无法核对 |

## 常见失败与修法

| 现象 | 原因 | 修法 |
|-|-|-|
| `quote_gate.fail_items` 某条 `not_found` | Agent 改写了引文、把数字取整、或引文来自图注以外的自述 | 以 `paper_pages.json` 原文替换该 quote；无法逐字核对的句子删掉 |
| `numeric_gate.unbacked = {"7": ["4.2"]}` | 页面写了 `4.2` 但本页 quotes 没有它 | 若原文本有：`apply_narrative` 会自动补上下文引文；若手动改了 spec，给该页 `quotes` 加原文句；若原文没有：删掉该数字（Key_numbers 也会拦） |
| `quote_gate.page_mismatch=true` | 引用句实际出现在别页 | 改 `page` 与 `locator`；页码以 PDF 页序为准 |
| `coverage_gate.pass=false` | 有页面没有任何已验证引文 | 给该页补 quotes（通常来自 `draft_spec` 重新起草或手工补原文句） |
| 全部 `skipped_not_provided` | 手写 spec 没带 `quotes` | 跑 `draft_spec.py` 生成带 quotes 的草稿，再把改写内容合并回来 |

## 设计边界

- 闸门**只报告不篡改**：`evidence_gate.py` 不改 spec；补引文只发生在 `draft_spec`（起草）与 `apply_narrative`
  （改写后为原文里仍能命中的数字补上下文引文），而且补的引文本身就是论文原文的子串。
- 引文失败不设 critical（不会把整份交付压成 partial），但会进 `verification.json` 的 `evidence_quotes` 检查项、
  `result.json.gates`、`changelog` 与 `uncertainty`，并计入 `gain_evidence.current.manual_recheck_pages`。
- 论文数字只接受"逐字一致"：`3.18` 不能用 `3.2` 顶替；单位换算后的数字不会回证（这是有意为之）。
