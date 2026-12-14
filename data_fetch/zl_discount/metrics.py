# AI-SUMMARY: zl 折价指标计算：条款解析、波动率、MC 理论价与折价评分
# 对应 INDEX.md §9.3 文件摘要索引

"""zl_discount 指标计算层（照 cb_metrics 形态：抓取层内的指标装配）。

职责：条款文本解析（强赎/回售/到期赎回价）、票息近似、正股历史波动率、
单券 MC 理论价（调用 zl_mc.zl_mc_paper）与折价评分。口径与差异见 specs/zl-discount.md §4。
"""

from __future__ import annotations

import hashlib
import math
import re
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from data_fetch.zl_discount import zl_mc

# ---------- 通用转换 ----------


def _to_float(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _to_date(value: Any) -> Optional[date]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()[:10]
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        return None


def _shift_years(base: date, years: int) -> date:
    """周年日回推/前推，2-29 落到 2-28。"""
    try:
        return base.replace(year=base.year + years)
    except ValueError:
        return base.replace(year=base.year + years, day=28)


# ---------- 条款文本解析 ----------

_CN_NUM = {
    "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
    "六": 6, "七": 7, "八": 8, "九": 9, "十": 10,
    "十五": 15, "二十": 20, "三十": 30,
}


def _parse_cn_int(text: str) -> Optional[int]:
    text = text.strip()
    if re.fullmatch(r"\d+", text):
        return int(text)
    return _CN_NUM.get(text)


def _find_count(text: str, pattern: str) -> Optional[int]:
    """在条款文本里按 pattern 抓"连续N个交易日"的 N（阿拉伯或中文数字）。"""
    match = re.search(pattern, text)
    if not match:
        return None
    return _parse_cn_int(match.group(1))


def parse_maturity_redeem_price(redeem_clause: Any) -> Optional[float]:
    """从赎回条款文本提取到期赎回价（绝对价或面值百分比，返回绝对价）。"""
    text = str(redeem_clause or "")
    if not text:
        return None
    match = re.search(r"到期赎回价[^0-9]{0,12}(\d+(?:\.\d+)?)", text)
    if match:
        value = float(match.group(1))
        if 50 <= value <= 300:
            return value
    match = re.search(r"到期[^。；\n]{0,120}?面值[^0-9]{0,15}(\d+(?:\.\d+)?)\s*%", text)
    if match:
        value = float(match.group(1))
        if 50 <= value <= 300:
            return value
    percents = [
        float(m.group(1))
        for m in re.finditer(r"(\d+(?:\.\d+)?)\s*%", text)
        if 80 <= float(m.group(1)) <= 200
    ]
    return max(percents) if percents else None


def parse_call_terms(
    redeem_clause: Any, redeem_trig_price: Any, convert_price: Any,
) -> Optional[Dict[str, Any]]:
    """强赎条款 → {window, days, trigger, price_mode}；解析失败用标准条款兜底（见 spec §4）。

    无赎回条款/无触发比 → None（合法跳过估值，不造默认值触发假赎回）。
    """
    text = str(redeem_clause or "")
    trigger = None
    match = re.search(r"转股价格的\s*(\d+(?:\.\d+)?)\s*%", text)
    if match:
        trigger = float(match.group(1)) / 100.0
    if trigger is None:
        trig_px = _to_float(redeem_trig_price)
        conv = _to_float(convert_price)
        if trig_px and conv and conv > 0:
            trigger = trig_px / conv
    if trigger is None or not 1.0 <= trigger <= 3.0:
        return None
    window = _find_count(text, r"连续[^\d一二两三四五六七八九十]{0,6}(\d{1,3}|[一二两三四五六七八九十]{1,3})\s*个交易日")
    days = _find_count(text, r"至少[^\d一二两三四五六七八九十]{0,6}(\d{1,3}|[一二两三四五六七八九十]{1,3})\s*个?交易日")
    return {
        "window": int(window or 30),
        "days": int(days or 15),
        "trigger": float(trigger),
        "price_mode": "accrued",
    }


def parse_put_terms(
    resale_clause: Any, resale_trig_price: Any, convert_price: Any,
) -> Optional[Dict[str, Any]]:
    """回售条款 → {n_days, trigger, price_mode, put_window_years}；同兜底策略。"""
    text = str(resale_clause or "")
    if "无回售" in text:
        return None
    trigger = None
    match = re.search(r"转股价格的\s*(\d+(?:\.\d+)?)\s*%", text)
    if match:
        trigger = float(match.group(1)) / 100.0
    if trigger is None:
        trig_px = _to_float(resale_trig_price)
        conv = _to_float(convert_price)
        if trig_px and conv and conv > 0:
            trigger = trig_px / conv
    if trigger is None or not 0.3 <= trigger <= 1.0:
        return None
    n_days = _find_count(text, r"连续[^\d一二两三四五六七八九十]{0,6}(\d{1,3}|[一二两三四五六七八九十]{1,3})\s*个交易日")
    window_years = 2
    if re.search(r"最后两个计息年度|最后\s*2\s*个计息年度", text):
        window_years = 2
    elif re.search(r"最后[一二两三四五六七八九十\d]\s*个计息年度|到期日前[一二两三四五六七八九十\d]\s*年内|最后一年", text):
        window_years = 1
    return {
        "n_days": int(n_days or 30),
        "trigger": float(trigger),
        "price_mode": "accrued",
        "put_window_years": window_years,
    }


# ---------- 现金流时间表（票息恒定年率近似，见 spec §4 差异 1） ----------


def coupon_schedule(asof: date, maturity: date, rate: float) -> Optional[Dict[str, Any]]:
    """到期日周年锚定的付息时间表；coupon 数组不含到期日那期（并入到期赎回价）。"""
    if maturity <= asof:
        return None
    T = (maturity - asof).days / 365.0
    annivs: List[date] = []
    k = 0
    while k < 40:
        d = _shift_years(maturity, -k)
        annivs.append(d)
        if d <= asof - timedelta(days=400):
            break
        k += 1
    annivs = sorted(set(annivs))
    rel = np.array([(d - asof).days / 365.0 for d in annivs], dtype=float)
    future = [d for d in annivs if d > asof]
    if not future:
        return None
    coupon_t = np.array([(d - asof).days / 365.0 for d in future[:-1]], dtype=float)
    coupon_c = np.full(coupon_t.shape, 100.0 * rate, dtype=float)
    return {"T": T, "coupon_t": coupon_t, "coupon_c": coupon_c, "pay_rel": rel}


def price_schedules(T: float, rate: float, pay_rel: np.ndarray,
                    call: Optional[dict], put: Optional[dict], n_steps: int):
    """call_px / put_px 时间表（accrued 模式=100+当期应计；fixed=常数）。"""
    t_grid = np.arange(n_steps + 1) * (T / n_steps)
    last_pay_rel = np.zeros_like(t_grid)
    for i, t in enumerate(t_grid):
        before = pay_rel[pay_rel <= t + 1e-12]
        last_pay_rel[i] = before[-1] if before.size else 0.0
    accrued = 100.0 * rate * (t_grid - last_pay_rel)
    if call is None:
        call_px = np.zeros(n_steps + 1)
    elif call["price_mode"] == "fixed":
        call_px = np.full(n_steps + 1, call["price"])
    else:
        call_px = 100.0 + accrued
    if put is None:
        put_px = np.zeros(n_steps + 1)
    elif put["price_mode"] == "fixed":
        put_px = np.full(n_steps + 1, put["price"])
    else:
        put_px = 100.0 + accrued
    return call_px, put_px


# ---------- 波动率（共享正股历史库，hfq 对数收益） ----------


def hist_sigma_from_bars(bars: Sequence[Dict[str, Any]],
                         lookback: int = 250, min_obs: int = 120,
                         max_abs: float = 0.45) -> Tuple[Optional[float], int]:
    """250 日 hfq 对数收益年化波动率；样本不足返回 (None, n)。"""
    closes = [
        _to_float(bar.get("close_hfq") if isinstance(bar, dict) else None)
        or _to_float(bar.get("close") if isinstance(bar, dict) else None)
        for bar in bars
    ]
    closes = [c for c in closes if c]
    if len(closes) < 2:
        return None, 0
    arr = np.asarray(closes[-(lookback + 1):], dtype=float)
    lr = np.log(arr[1:] / arr[:-1])
    lr = lr[np.isfinite(lr)]
    lr = lr[np.abs(lr) < max_abs]
    if lr.size < min_obs:
        return None, int(lr.size)
    return float(lr.std(ddof=1) * math.sqrt(252.0)), int(lr.size)


# ---------- 单券 MC 估值 ----------


def value_bond(
    terms: Dict[str, Any],
    asof: date,
    price: float,
    stock_price: float,
    sigma: float,
    n_paths: int = 500,
    seed: int = 20261125,
    r_rf: float = 0.025,
    min_remaining_days: int = 25,
    steps_per_year: int = 252,
) -> Dict[str, Any]:
    """单券 MC 理论价；缺关键输入返回 {theory: None, invalid_reason: ...}（fail-closed）。

    terms 必含：code/maturity_date/maturity_redeem/coupons_rate/call/put。
    """
    out: Dict[str, Any] = {"theory": None, "theory_stderr": None, "invalid_reason": None,
                           "call_prob": None, "put_prob": None, "reset_prob": None}
    maturity = _to_date(terms.get("maturity_date"))
    if maturity is None:
        out["invalid_reason"] = "MISSING_MATURITY"
        return out
    remaining_days = (maturity - asof).days
    if remaining_days <= min_remaining_days:
        out["invalid_reason"] = "REMAINING_DAYS"
        return out
    rate = _to_float(terms.get("coupon_rate"))
    if rate is None or rate < 0:
        out["invalid_reason"] = "MISSING_COUPON"
        return out
    v_mat = _to_float(terms.get("maturity_redeem"))
    if v_mat is None or v_mat <= 0:
        out["invalid_reason"] = "MISSING_MATURITY_REDEEM"
        return out
    x = _to_float(terms.get("convert_price"))
    s0 = _to_float(stock_price)
    p = _to_float(price)
    if x is None or x <= 0:
        out["invalid_reason"] = "MISSING_CONV_PRICE"
        return out
    if s0 is None or s0 <= 0 or p is None or p <= 0:
        out["invalid_reason"] = "PRICE_INVALID"
        return out
    if sigma is None or not math.isfinite(sigma) or sigma <= 0:
        out["invalid_reason"] = "VOL_SAMPLE"
        return out

    sched = coupon_schedule(asof, maturity, rate)
    if sched is None or sched["T"] <= 0:
        out["invalid_reason"] = "SCHEDULE"
        return out
    T = sched["T"]
    n_steps = max(1, int(round(T * steps_per_year)))
    call = terms.get("call")
    put = terms.get("put")
    call_px, put_px = price_schedules(T, rate, sched["pay_rel"], call, put, n_steps)

    conv_start = _to_date(terms.get("transfer_start_date")) or _to_date(terms.get("listing_date"))
    call_start = max(0.0, (conv_start - asof).days / 365.0) if conv_start else 0.0
    if call is None:
        call_window, call_days, call_trigger = 0, 0, float("inf")
    else:
        call_window, call_days, call_trigger = call["window"], call["days"], call["trigger"]
    if put is None:
        put_start, put_n_days, put_trigger = 0.0, 0, 0.0
    else:
        put_start = max(0.0, T - float(put.get("put_window_years") or 2))
        put_n_days = int(put["n_days"])
        put_trigger = float(put["trigger"])
        if put_start >= T:
            put_start, put_n_days = T, 0

    local_seed = int(hashlib.md5(
        f"{terms.get('code')}|{asof.isoformat()}|paper|{seed}".encode()).hexdigest()[:8], 16)
    res = zl_mc.zl_mc_paper(
        s0, x, r_rf, sigma, T, sched["coupon_t"], sched["coupon_c"], v_mat,
        call_start, call_window, call_days, call_trigger, call_px,
        put_start, put_n_days, put_trigger, put_px,
        n_paths=n_paths, steps_per_year=steps_per_year, seed=local_seed,
        call_mode="literal", discount_rate=r_rf)
    out.update(
        theory=float(res["value"]),
        theory_stderr=float(res["stderr"]),
        call_prob=res["n_called"] / res["n_paths"],
        put_prob=res["n_put_triggered"] / res["n_paths"],
        reset_prob=res["n_reset"] / res["n_paths"],
        remaining_days=int(remaining_days),
    )
    return out


def discount_score(theory: Optional[float], price: Optional[float]) -> Optional[float]:
    """折价评分 = 理论价/市价 − 1；缺任一输入 → None（fail-closed）。"""
    theo = _to_float(theory)
    p = _to_float(price)
    if theo is None or p is None or theo <= 0 or p <= 0:
        return None
    return theo / p - 1.0
