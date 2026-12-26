#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""v7 推断增强：成对事后比较、Holm/BH 多重校正与效应量区间。

设计约束：
- 多重校正函数是纯函数，缺失 p（None/NaN）原样返回 None，不伪装成 1。
- 参数族成对比较用 Welch t（不假设方差齐）+ Hedges' g，g 的 95% CI 为正态近似；
  同时给均值差与 Welch-Satterthwaite 均值差 CI。
- 非参数族成对比较用 Mann-Whitney U + rank-biserial；区间为固定 seed 的
  percentile bootstrap，确定性可复跑。rank-biserial > 0 表示 group_a 倾向更大。
- 这里只新增“事后/敏感性”结果，不改变 v4 主检验的方法选择与主 p 值。
"""
from __future__ import annotations

import math

import numpy as np
from scipy import stats as sps


def _f(x):
    try:
        v = float(x)
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def _finite(p):
    v = _f(p)
    return None if v is None else min(1.0, max(0.0, v))


def holm_adjust(pvals: list) -> list:
    """Holm step-down adjusted p（FWER）。"""
    out = [None] * len(pvals)
    usable = [(i, _finite(p)) for i, p in enumerate(pvals) if _f(p) is not None]
    usable = [(i, p) for i, p in usable if p is not None]
    m = len(usable)
    running = 0.0
    for rank, (i, p) in enumerate(sorted(usable, key=lambda t: (t[1], t[0]))):
        adj = (m - rank) * p
        running = max(running, adj)
        out[i] = min(1.0, running)
    return out


def bh_adjust(pvals: list) -> list:
    """Benjamini-Hochberg adjusted p / q values（FDR）。"""
    out = [None] * len(pvals)
    usable = [(i, _finite(p)) for i, p in enumerate(pvals) if _f(p) is not None]
    usable = [(i, p) for i, p in usable if p is not None]
    m = len(usable)
    ordered = sorted(usable, key=lambda t: (t[1], t[0]))
    running = 1.0
    for rank in range(m - 1, -1, -1):
        i, p = ordered[rank]
        running = min(running, p * m / (rank + 1))
        out[i] = min(1.0, running)
    return out


def _rank_biserial(a: np.ndarray, b: np.ndarray) -> float | None:
    if len(a) == 0 or len(b) == 0:
        return None
    res = sps.mannwhitneyu(a, b, alternative="two-sided")
    u = _f(res.statistic)
    if u is None:
        return None
    return 2.0 * u / (len(a) * len(b)) - 1.0


def _bootstrap_ci(a: np.ndarray, b: np.ndarray, n_boot: int, seed: int, level: float):
    """rank-biserial 的 percentile bootstrap CI；bootstrap 与点估计同方向约定。"""
    rng = np.random.default_rng(int(seed))
    n1, n2 = len(a), len(b)
    vals = []
    for _ in range(int(n_boot)):
        aa = rng.choice(a, n1, replace=True)
        bb = rng.choice(b, n2, replace=True)
        sb = np.sort(bb)
        left = np.searchsorted(sb, aa, side="left")
        right = np.searchsorted(sb, aa, side="right")
        u = float(np.sum(left + 0.5 * (right - left)))
        vals.append(2.0 * u / (n1 * n2) - 1.0)
    lo, hi = np.percentile(vals, [100.0 * (1 - level) / 2.0, 100.0 * (1 + level) / 2.0])
    return [_f(lo), _f(hi)]


def _parametric_pair(a: np.ndarray, b: np.ndarray, level: float) -> dict:
    n1, n2 = len(a), len(b)
    m1, m2 = float(np.mean(a)), float(np.mean(b))
    v1, v2 = float(np.var(a, ddof=1)), float(np.var(b, ddof=1))
    diff = m1 - m2
    se2 = v1 / n1 + v2 / n2
    if se2 <= 0:
        return {"status": "undefined", "reason": "两组方差均为 0，Welch 统计量与区间不可定义"}
    se = math.sqrt(se2)
    df = se2 ** 2 / ((v1 / n1) ** 2 / (n1 - 1) + (v2 / n2) ** 2 / (n2 - 1))
    try:
        res = sps.ttest_ind(a, b, equal_var=False)
        stat, p = _f(res.statistic), _f(res.pvalue)
    except Exception as e:  # pragma: no cover - 仅异常保护
        stat, p = None, None
        reason = f"{type(e).__name__}: {e}"
    else:
        reason = None if p is not None else "Welch 统计量不可定义"
    crit = float(sps.t.ppf(1.0 - (1.0 - level) / 2.0, df))
    ci_mean = [_f(diff - crit * se), _f(diff + crit * se)]
    pooled_sd = math.sqrt(((n1 - 1) * v1 + (n2 - 1) * v2) / (n1 + n2 - 2))
    d = diff / pooled_sd if pooled_sd > 0 else None
    j = 1.0 - 3.0 / (4.0 * (n1 + n2) - 9.0) if (n1 + n2) > 3 else 1.0
    g = d * j if d is not None else None
    g_ci = None
    if g is not None:
        se_g = math.sqrt((n1 + n2) / (n1 * n2) + g * g / (2.0 * (n1 + n2 - 2)))
        z = float(sps.norm.ppf(1.0 - (1.0 - level) / 2.0))
        g_ci = [_f(g - z * se_g), _f(g + z * se_g)]
    return {"status": "ok" if p is not None else "undefined", "reason": reason,
            "df": _f(df), "statistic": stat, "p_value": p,
            "mean_diff": _f(diff), "mean_diff_ci95": ci_mean,
            "cohens_d": _f(d), "hedges_g": _f(g),
            "effect_size": {"type": "hedges_g", "value": _f(g), "ci95": g_ci,
                            "ci_level": level, "ci_method": "normal_approx",
                            "direction": "group_a - group_b；正值表示 group_a 均值更大；group_a 为前一组"},
            "mean_diff_ci_level": level, "mean_diff_ci_method": "welch_satterthwaite_t"}


def _nonparametric_pair(a: np.ndarray, b: np.ndarray, level: float,
                        n_boot: int, seed: int) -> dict:
    try:
        res = sps.mannwhitneyu(a, b, alternative="two-sided")
        stat, p = _f(res.statistic), _f(res.pvalue)
        rb = _rank_biserial(a, b)
        ci = _bootstrap_ci(a, b, n_boot, seed, level) if rb is not None else None
        reason = None
    except Exception as e:  # pragma: no cover - 仅异常保护
        stat, p, rb, ci = None, None, None, None
        reason = f"{type(e).__name__}: {e}"
    return {"status": "ok" if p is not None else "undefined", "reason": reason,
            "statistic": stat, "p_value": p,
            "median_diff": _f(float(np.median(a)) - float(np.median(b))),
            "effect_size": {"type": "rank_biserial", "value": _f(rb), "ci95": ci,
                            "ci_level": level, "ci_method": "percentile_bootstrap",
                            "bootstrap_iterations": int(n_boot), "bootstrap_seed": int(seed),
                            "direction": "2U/(n_a*n_b)-1；正值表示 group_a 倾向更大"}}


def _hedges_g_from_arrays(a: np.ndarray, b: np.ndarray):
    """与 _parametric_pair 相同的 Hedges' g 点估计，供影响诊断复用。"""
    n1, n2 = len(a), len(b)
    if n1 < 2 or n2 < 2 or n1 + n2 <= 3:
        return None
    v1, v2 = float(np.var(a, ddof=1)), float(np.var(b, ddof=1))
    pooled = math.sqrt(((n1 - 1) * v1 + (n2 - 1) * v2) / (n1 + n2 - 2))
    if pooled <= 0:
        return None
    d = (float(np.mean(a)) - float(np.mean(b))) / pooled
    return d * (1.0 - 3.0 / (4.0 * (n1 + n2) - 9.0))


def _leave_one_out_influence(a: np.ndarray, b: np.ndarray, effect_type: str,
                             rows_a: list | None, rows_b: list | None) -> dict:
    """描述性影响诊断：逐个剔除一个观测后，组对效应点估计改变多少。

    非参数 rank-biserial 用 U 的贡献恒等式精确更新；参数 Hedges' g 重算。
    这不是重采样 p 值，也不宣称某观测造成差异；只定位对点估计影响最大的观测。
    """
    n1, n2 = len(a), len(b)
    rows_a = list(rows_a or [])
    rows_b = list(rows_b or [])
    changes = []
    if effect_type == "rank_biserial":
        res = sps.mannwhitneyu(a, b, alternative="two-sided")
        u = float(res.statistic)
        base = 2.0 * u / (n1 * n2) - 1.0
        sb, sa = np.sort(b), np.sort(a)
        left = np.searchsorted(sb, a, side="left")
        right = np.searchsorted(sb, a, side="right")
        wa = left + 0.5 * (right - left)
        for i in range(n1):
            whole = 2.0 * (u - float(wa[i])) / ((n1 - 1) * n2) - 1.0
            changes.append({"removed_group": "a", "row_id": str(rows_a[i]) if i < len(rows_a) else f"a[{i}]",
                            "group_index": i, "effect_without": _f(whole),
                            "delta": _f(whole - base)})
        leftb = np.searchsorted(sa, b, side="left")
        rightb = np.searchsorted(sa, b, side="right")
        wb = (n1 - rightb) + 0.5 * (rightb - leftb)
        for j in range(n2):
            whole = 2.0 * (u - float(wb[j])) / (n1 * (n2 - 1)) - 1.0
            changes.append({"removed_group": "b", "row_id": str(rows_b[j]) if j < len(rows_b) else f"b[{j}]",
                            "group_index": j, "effect_without": _f(whole),
                            "delta": _f(whole - base)})
        method = "leave_one_out_rank_biserial_via_u_contributions"
    elif effect_type == "hedges_g":
        base = _hedges_g_from_arrays(a, b)
        if base is None:
            return {"status": "undefined", "reason": "基准 Hedges' g 不可定义"}
        for i in range(n1):
            whole = _hedges_g_from_arrays(np.delete(a, i), b)
            changes.append({"removed_group": "a", "row_id": str(rows_a[i]) if i < len(rows_a) else f"a[{i}]",
                            "group_index": i, "effect_without": _f(whole),
                            "delta": _f(whole - base) if whole is not None else None})
        for j in range(n2):
            whole = _hedges_g_from_arrays(a, np.delete(b, j))
            changes.append({"removed_group": "b", "row_id": str(rows_b[j]) if j < len(rows_b) else f"b[{j}]",
                            "group_index": j, "effect_without": _f(whole),
                            "delta": _f(whole - base) if whole is not None else None})
        method = "leave_one_out_recompute_hedges_g"
    else:
        return {"status": "not_applicable", "reason": f"效应类型 {effect_type} 暂无影响诊断"}
    valid = [c for c in changes if c.get("delta") is not None]
    if not valid:
        return {"status": "undefined", "reason": "剔除后效应均不可定义"}
    for c in valid:
        c["abs_delta"] = abs(c["delta"])
        c["sign_flip"] = bool(base != 0 and base * c["effect_without"] < 0)
    top = sorted(valid, key=lambda c: (-c["abs_delta"], c["row_id"]))[:3]
    return {"status": "ok", "method": method, "effect_type": effect_type,
            "baseline_effect": _f(base), "n_observations_checked": len(valid),
            "max_abs_delta": _f(max(c["abs_delta"] for c in valid)),
            "n_sign_flips": sum(bool(c["sign_flip"]) for c in valid),
            "top_removals": top,
            "note": "单个观测逐一剔除后的效应点估计变化；仅作描述性影响/稳健性线索，不是确证检验，也不推断因果。"}


def pairwise_tests(arrays: list, names: list[str], omnibus_method: str,
                   alpha: float = 0.05, ci_level: float = 0.95,
                   n_boot: int = 2000, seed: int = 20261214,
                   group_rows: list[list[str]] | None = None) -> dict:
    """对全部组对做事后比较；family 为所有可检验组的无序对。"""
    parametric = any(k in str(omnibus_method) for k in ("Welch", "ANOVA", "方差分析"))
    kind = "welch_t" if parametric else "mann_whitney_u"
    out = {"status": "ok", "method": kind, "follows_omnibus": str(omnibus_method),
           "family": "all_unordered_pairs_of_usable_groups", "adjustment": "holm",
           "alpha": float(alpha), "ci_level": float(ci_level),
           "n_tests": 0, "tests": [], "n_significant_raw": 0,
           "n_significant_holm": 0, "n_significant_bh_fdr": 0}
    k = len(arrays)
    if k < 2:
        out.update({"status": "not_applicable", "reason": "可检验组少于 2"})
        return out
    try:
        from math import comb
        out["n_tests"] = int(comb(k, 2))
    except Exception:
        out["n_tests"] = k * (k - 1) // 2
    idx = 0
    pair_arrays = []
    for i in range(k):
        for j in range(i + 1, k):
            idx += 1
            a, b = np.asarray(arrays[i], dtype=float), np.asarray(arrays[j], dtype=float)
            if parametric:
                r = _parametric_pair(a, b, float(ci_level))
                method_label = "Welch t 检验（成对事后）"
            else:
                r = _nonparametric_pair(a, b, float(ci_level), int(n_boot), int(seed) + idx)
                method_label = "Mann-Whitney U 检验（成对事后）"
            pair_arrays.append((a, b, i, j))
            rec = {"comparison_id": f"pair_{idx:02d}", "group_a": str(names[i]),
                   "group_b": str(names[j]), "n_a": int(len(a)), "n_b": int(len(b)),
                   "method": method_label, "status": r.get("status", "ok"),
                   "statistic": r.get("statistic"), "p_value": r.get("p_value"),
                   "p_raw": r.get("p_value"), "alpha": float(alpha),
                   "effect_size": r.get("effect_size")}
            for extra in ("df", "mean_diff", "mean_diff_ci95", "mean_diff_ci_level",
                          "mean_diff_ci_method", "cohens_d", "hedges_g", "median_diff"):
                if extra in r:
                    rec[extra] = r[extra]
            if r.get("reason"):
                rec["reason"] = r["reason"]
            if rec["status"] != "ok":
                out["status"] = "partial"
            out["tests"].append(rec)
    raw = [t.get("p_raw") for t in out["tests"]]
    holm = holm_adjust(raw)
    bh = bh_adjust(raw)
    for t, h, q in zip(out["tests"], holm, bh):
        t["p_holm"] = h
        t["q_bh_fdr"] = q
        t["significant_raw"] = t.get("p_raw") is not None and t["p_raw"] < float(alpha)
        t["significant_holm"] = h is not None and h < float(alpha)
        t["significant_bh_fdr"] = q is not None and q < float(alpha)
        eff = t.get("effect_size") or {}
        val = _f(eff.get("value"))
        ci = eff.get("ci95")
        ci_text = (f"[{_fmt(ci[0])}, {_fmt(ci[1])}]" if isinstance(ci, list) and len(ci) == 2 else "不可定义")
        t["interpretation"] = (
            f"{t['group_a']} vs {t['group_b']}：{t['method']}，原始 p={format_p(t.get('p_raw'))}，"
            f"Holm p={format_p(t.get('p_holm'))}，BH q={format_p(t.get('q_bh_fdr'))}；"
            f"{eff.get('type', 'effect')}={format_p(val)}（95% CI {ci_text}）。")
    # v7 影响诊断只针对 Holm 显著对；只在计算完校正后运行，避免用未校正显著误导。
    for t, (a, b, i, j) in zip(out["tests"], pair_arrays):
        if t.get("significant_holm") and t.get("status") == "ok":
            rows_all = group_rows or []
            ri = rows_all[i] if i < len(rows_all) else None
            rj = rows_all[j] if j < len(rows_all) else None
            t["influence"] = _leave_one_out_influence(
                a, b, (t.get("effect_size") or {}).get("type", ""), ri, rj)
    out["n_significant_raw"] = sum(bool(t.get("significant_raw")) for t in out["tests"])
    out["n_significant_holm"] = sum(bool(t.get("significant_holm")) for t in out["tests"])
    out["n_significant_bh_fdr"] = sum(bool(t.get("significant_bh_fdr")) for t in out["tests"])
    assessed = [t for t in out["tests"] if t.get("influence", {}).get("status") == "ok"]
    out["influence_summary"] = {
        "criterion": "significant_holm", "scope": "各 Holm 显著的组对",
        "n_pairs_assessed": len(assessed),
        "n_significant_holm": out["n_significant_holm"],
        "method": "逐一剔除单个观测后观察效应量点估计变化；非参数用 U 贡献恒等式，参数重算 Hedges' g",
        "note": "描述性影响线索，不改变主检验/校正结论，不作因果表述。"}
    return out


def format_p(v) -> str:
    if v is None:
        return "不可定义"
    return f"{float(v):.4g}"


def _fmt(v, digits=4) -> str:
    if v is None:
        return "不可定义"
    try:
        return f"{float(v):.{digits}g}"
    except (TypeError, ValueError):
        return str(v)
