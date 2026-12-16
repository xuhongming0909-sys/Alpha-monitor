# AI-SUMMARY: zl 折价业务计算：全量排名、月频调仓、强赎窗、信号与监控事件
# 对应 INDEX.md §9.3 文件摘要索引

"""zl_discount 策略服务（照 strategy/convertible_bond/service.py 形态：只做业务判断）。

口径移植自 QuantHub strategies/zl_bs_tv_discount 月频终版：
- 评分=理论价/市价−1，全量排名，Top10
- 月频调仓=每月最后交易日；补格逐日、替换仅调仓日且 top3 门槛
- 强赎登记日−10 自然日禁买 / −5 交易日卖出；到期富余 25 交易日
- 串行格子预算 + 50% 单票帽（任务书要求，QuantHub 源无）
详见 specs/zl-discount.md §5-§8。
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from shared.config.script_config import get_config
from shared.models.service_result import build_success
from shared.runtime.state_registry import create_state_registry

_STATE_KEY = "zl_discount_state"

# 对外行字段白名单（响应瘦身：理论价计算明细/条款中间量不进响应，见 specs/zl-discount.md §9）
_DISPLAY_FIELDS = (
    "code", "bondName", "price", "priceSrc", "changePercent", "stockCode", "stockName", "stockPrice",
    "stockPriceSrc", "convertPrice", "convertValue", "premiumRate", "theoryPrice",
    "theoryStderr", "discountScore", "sigma", "remainingYears", "remainingDays",
    "maturityDate", "maturityRedeemPrice", "rating", "forceRedeemStatus", "redeemActive",
    "redeemRecordDate", "redeemLastTradeDate", "buyBanFrom", "sellFrom", "isSt", "buyable",
    "buyableReason", "inTarget", "heldQty", "invalidReason",
    "remainingSizeYi", "remainingSizeSrc", "stockMarketValueYi", "stockDebtRatio",
    "stockBroadCashYi", "stockRepayCashYi", "stockNetCashAfterDebtYi",
    "stockInterestBearingDebtYi", "stockStaffSalaryPayableYi",
    "stockAccountsPayableYi", "stockAccountsReceivableYi",
    "valuationEndDate", "valuationEndSrc", "redeemPrice", "orgType", "financialReportDate",
)


def _safe_ratio(numerator: Any, denominator: Any) -> Optional[float]:
    """指标计算：分母缺失或非正时返回 None（不填 0）。"""
    num = _to_float(numerator)
    den = _to_float(denominator)
    if num is None or den is None or den <= 0:
        return None
    return round(num / den, 4)


def _rank_desc(values: Dict[str, Optional[float]]) -> Dict[str, int]:
    """越大越好的名次：按值降序，并列同名次，缺失值不参与。"""
    items = [(code, value) for code, value in values.items() if value is not None]
    items.sort(key=lambda kv: (-kv[1], kv[0]))
    ranks: Dict[str, int] = {}
    prev_value: Optional[float] = None
    prev_rank = 0
    for index, (code, value) in enumerate(items, start=1):
        if prev_value is not None and value == prev_value:
            ranks[code] = prev_rank
        else:
            ranks[code] = index
            prev_rank = index
            prev_value = value
    return ranks


def _exit_status(row: Dict[str, Any], timeline: Dict[str, Optional[str]],
                 maturity_near: bool, maturity: Optional[date]) -> tuple[str, bool]:
    """退出状态（2026-12-15 二次裁定）：强赎优先并写出最后交易日；
    无强赎公告且临近到期才标到期；有最后交易日数据的一律写出。
    返回 (文本, 强赎但缺最后交易日)。"""
    redeem_active = bool(row.get("redeemActive"))
    last_trade = row.get("redeemLastTradeDate") or timeline.get("anchorDate")
    if redeem_active:
        return f"强赎（最后交易日 {last_trade or '--'}）", not last_trade
    if maturity_near and maturity:
        suffix = f"·最后交易日 {last_trade}" if last_trade else ""
        return f"到期（{maturity.isoformat()}{suffix}）", False
    suffix = f"（最后交易日 {last_trade}）" if last_trade else ""
    return f"正常{suffix}", False


# ---------- 配置与状态 ----------


def _strategy_config() -> Dict[str, Any]:
    return (get_config().get("strategy", {}) or {}).get("zl_discount", {}) or {}


def _state_registry():
    return create_state_registry()


def load_state() -> Dict[str, Any]:
    registry = _state_registry()
    return registry["read"](_STATE_KEY, f"{_STATE_KEY}.json", {
        "held": {}, "cash": None, "turnoverHistory": {}, "lastRebalanceDate": None,
    })


def save_state(state: Dict[str, Any]) -> None:
    registry = _state_registry()
    registry["write"](_STATE_KEY, f"{_STATE_KEY}.json", state)


def _to_float(value: Any) -> Optional[float]:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if out == out and abs(out) != float("inf") else None


def _to_date(value: Any) -> Optional[date]:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value or "").strip()[:10]
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        return None


# ---------- 排名 ----------


def discount_score(row: Dict[str, Any]) -> Optional[float]:
    """折价评分=理论价/市价−1；缺理论价/缺价 → None（fail-closed）。"""
    return _to_float(row.get("discountScore") if row.get("discountScore") is not None else row.get("discount_score"))


def rank_all(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """全量排名（score 降序，同分按代码）；无评分行不进排名。"""
    scored = []
    for row in rows:
        score = discount_score(row)
        if score is None:
            continue
        scored.append({"symbol": str(row.get("code") or ""), "score": score,
                       "price": _to_float(row.get("price")), "row": row})
    scored.sort(key=lambda x: (-x["score"], x["symbol"]))
    return scored


# ---------- 强赎时间线与到期门 ----------


def redeem_timeline(anchor: Optional[date], today: date, calendar: List[date],
                    buy_ban_days: int = 10, sell_days: int = 5) -> Dict[str, Optional[str]]:
    """退出窗口（用户口径 2026-12-15：锚=最后交易日/停止交易日，非赎回登记日）：

    禁买 = 锚−10 自然日；卖出 = 锚−5 交易日；不变量 buy_ban_from ≤ sell_from。
    强赎券锚=最后交易日（缺回退登记/公告日），到期券锚=到期日（到期前最后交易日同理）。
    """
    if anchor is None:
        return {"buyBanFrom": None, "sellFrom": None, "anchorDate": None, "anchorSrc": None}
    buy_ban_from = anchor - timedelta(days=buy_ban_days)
    sell_from = _minus_trading_days(anchor, sell_days, calendar)
    if sell_from and buy_ban_from > sell_from:
        buy_ban_from = sell_from
    return {
        "buyBanFrom": buy_ban_from.isoformat(),
        "sellFrom": sell_from.isoformat() if sell_from else None,
        "anchorDate": anchor.isoformat(),
        "anchorSrc": "exit_anchor",
    }


def _minus_trading_days(anchor: date, n: int, calendar: List[date]) -> Optional[date]:
    if not calendar:
        d = anchor
        left = n
        while left > 0:
            d -= timedelta(days=1)
            if d.weekday() < 5:
                left -= 1
        return d
    earlier = [d for d in calendar if d < anchor]
    if len(earlier) < n:
        return None
    return earlier[-n]


def trading_days_until(target: date, today: date, calendar: List[date]) -> int:
    """今天到 target 的剩余交易日数（日历内精确计数，日历外按工作日近似接续）。"""
    if target <= today:
        return 0
    if calendar:
        covered = [d for d in calendar if today < d <= target]
        horizon = max(calendar)
        if target > horizon:
            extra_days = (target - horizon).days
            return len(covered) + max(1, int(extra_days * 5 / 7))
        return len(covered)
    days = (target - today).days
    return max(1, int(days * 5 / 7))


# ---------- 可买否 ----------


def evaluate_buyable(row: Dict[str, Any], timeline: Dict[str, Optional[str]],
                     today: date, calendar: List[date], cfg: Dict[str, Any],
                     avg_turnover_wan: Optional[float]) -> Tuple[bool, str]:
    """可买否判定（specs/zl-discount.md §8）；返回 (buyable, reason)。"""
    if discount_score(row) is None:
        return False, row.get("invalidReason") or "NO_THEORY"
    if row.get("redeemActive") and timeline.get("sellFrom") and today.isoformat() >= timeline["sellFrom"]:
        return False, "REDEEM_SELL_WINDOW"
    if row.get("redeemActive") and timeline.get("buyBanFrom") and today.isoformat() >= timeline["buyBanFrom"]:
        return False, "REDEEM_BAN"
    if row.get("redeemActive"):
        return False, "REDEEM_ACTIVE"
    maturity = _to_date(row.get("maturityDate"))
    min_remaining = int(cfg.get("min_remaining_days", 25))
    if maturity is None or trading_days_until(maturity, today, calendar) < min_remaining:
        return False, "MATURITY_NEAR"
    if row.get("isSt"):
        return False, "ST"
    transfer_start = _to_date(row.get("transferStartDate"))
    if transfer_start and transfer_start > today:
        return False, "NOT_CONVERT_PERIOD"
    min_turnover = _to_float(cfg.get("min_avg_turnover_wan", 20))
    if avg_turnover_wan is None or (min_turnover is not None and avg_turnover_wan < min_turnover):
        return False, "LIQUIDITY"
    return True, "OK"


def _avg_turnover_wan(row: Dict[str, Any], state: Dict[str, Any]) -> Optional[float]:
    """10 日均转债成交额（万元）；样本不足用可用日均值，全缺 → None。"""
    code = str(row.get("code") or "")
    today_yi = _to_float(row.get("turnoverAmountYi"))
    today_wan = today_yi * 1e4 if today_yi is not None else None
    history = (state.get("turnoverHistory") or {}).get(code) or []
    history_vals = [float(str(v).split(":")[1]) for v in history if ":" in str(v)]
    samples = ([today_wan] if today_wan is not None else []) + history_vals
    if not samples:
        return None
    return sum(samples[-10:]) / len(samples[-10:])


def _record_turnover(state: Dict[str, Any], rows: List[Dict[str, Any]]) -> None:
    """转债日成交额滚动缓存（"日期:万元"，留 30 日），供 10 日均值门使用。"""
    history = state.setdefault("turnoverHistory", {})
    today_key = date.today().isoformat()
    for row in rows:
        code = str(row.get("code") or "")
        today_yi = _to_float(row.get("turnoverAmountYi"))
        if not code or today_yi is None:
            continue
        entries = [v for v in (history.get(code) or []) if not str(v).startswith(today_key)]
        entries.append(f"{today_key}:{today_yi * 1e4:.2f}")
        history[code] = entries[-30:]


# ---------- 调仓计划（QuantHub build_rebalance_plan 移植 + 50% 单票帽） ----------


def _round_lot(qty: float, lot_size: int = 10) -> int:
    return int(max(0, qty) // lot_size * lot_size)


def _size_buy_queue(queue: List[str], fallback: List[str], price_map: Dict[str, float],
                    deploy: float, reserve: float, max_single_ratio: float) -> Tuple[Dict[str, int], List[str]]:
    """串行格子预算（QuantHub _size_buy_queue 移植）+ 50% 单票帽。"""
    buy_qty: Dict[str, int] = {}
    skipped: List[str] = []
    queue = list(queue)
    fallback = list(fallback)
    remaining = deploy
    cap = deploy * max_single_ratio if max_single_ratio > 0 else float("inf")
    while queue:
        budget_k = min(max(remaining - reserve, 0.0) / len(queue), cap)
        symbol = queue.pop(0)
        price = price_map.get(symbol)
        qty = _round_lot(budget_k / price) if price and price > 0 else 0
        if qty < 10:
            skipped.append(symbol)
            if fallback:
                queue.append(fallback.pop(0))
            continue
        buy_qty[symbol] = qty
        remaining -= qty * (price or 0.0)
    return buy_qty, skipped


def is_rebalance_day(day: date, calendar: List[date], freq: str = "monthly") -> bool:
    """调仓日判定（QuantHub is_rebalance_day）：monthly=每月最后交易日。

    日历未覆盖该月时退化为"月末最后工作日"近似（防跨年日历缺年导致永不调仓）。
    """
    if freq not in ("monthly",):
        raise ValueError(f"freq 暂只支持 monthly，收到 {freq!r}")
    month_days = [d for d in calendar if d.year == day.year and d.month == day.month]
    if month_days:
        return day in month_days and day == max(month_days)
    if day.weekday() >= 5:
        return False
    nxt = day + timedelta(days=1)
    while nxt.month == day.month:
        if nxt.weekday() < 5:
            return False
        nxt += timedelta(days=1)
    return True


def build_rebalance_plan(ranked: List[Dict[str, Any]], held: Dict[str, int], available_cash: float,
                         today: date, calendar: List[date], cfg: Dict[str, Any],
                         eligible_codes: Optional[set] = None,
                         forced_sell: Optional[List[str]] = None) -> Dict[str, Any]:
    """调仓计划：相位A 补格（逐日，无门槛）+ 相位B 替换（仅调仓日，top3 门槛）+ 强赎加急卖出。

    eligible_codes=可买候选集（买入选单只从可买券取）；forced_sell=持仓中强赎卖出窗的加急卖出。
    """
    target_num = int(cfg.get("target_num", 10))
    top_k = int(cfg.get("top_k_replace", 3))
    reserve = _to_float(cfg.get("reserve_cash", 500)) or 0.0
    max_single_ratio = _to_float(cfg.get("max_single_name_ratio", 0.5)) or 0.0
    freq = str(cfg.get("freq", "monthly"))
    rebal = is_rebalance_day(today, calendar, freq)

    forced_sell = list(forced_sell or [])
    price_map = {x["symbol"]: x["price"] for x in ranked}
    score_map = {x["symbol"]: x["score"] for x in ranked}
    held = {str(k): int(v) for k, v in (held or {}).items() if int(v) > 0}
    held_eff = {s: q for s, q in held.items() if s not in set(forced_sell)}
    pool = [
        x for x in ranked
        if x["symbol"] not in held and (eligible_codes is None or x["symbol"] in eligible_codes)
    ]

    n_fill = max(0, target_num - len(held_eff))
    buy_symbols = [x["symbol"] for x in pool[:n_fill]]
    sell_symbols = list(forced_sell)

    if rebal:
        eff = {s: score_map.get(s, float("-inf")) for s in held_eff}
        for s in buy_symbols:
            eff[s] = score_map.get(s, float("-inf"))
        for x in pool[len(buy_symbols):]:
            seq = sorted(eff.values(), reverse=True)
            bar = seq[top_k - 1] if len(seq) >= top_k else (seq[-1] if seq else float("-inf"))
            if not (x["score"] > bar):
                break
            out_candidates = {s: v for s, v in eff.items() if s not in set(buy_symbols)}
            if not out_candidates:
                break
            out_sym = min(out_candidates, key=lambda s: (out_candidates[s], s))
            del eff[out_sym]
            sell_symbols.append(out_sym)
            buy_symbols.append(x["symbol"])
            eff[x["symbol"]] = x["score"]

    sell_proceeds = sum(held.get(s, 0) * (price_map.get(s) or 0.0) for s in sell_symbols)
    deploy_cash = (available_cash + sell_proceeds) * float(cfg.get("max_pos_ratio", 1.0))
    fallback = [x["symbol"] for x in pool[len(buy_symbols):len(buy_symbols) + int(cfg.get("reserve_num", 10))]]
    buy_qty, skipped = _size_buy_queue(buy_symbols, fallback, price_map, deploy_cash, reserve,
                                       max_single_ratio)
    final_set = (set(held_eff) - set(sell_symbols)) | set(buy_symbols)
    target_symbols = [x["symbol"] for x in ranked if x["symbol"] in final_set]
    target_symbols += sorted(final_set - set(target_symbols))

    buy_window = str(cfg.get("buy_time", "14:53"))[:5]
    sell_window = str(cfg.get("sell_time", "14:51"))[:5]
    return {
        "isRebalanceDay": rebal,
        "freq": freq,
        "target": target_symbols,
        "buy": buy_symbols,
        "sell": sell_symbols,
        "buyQty": buy_qty,
        "skipped": skipped,
        "fallback": fallback,
        "budgetEachYuan": (deploy_cash - reserve) / len(buy_symbols) if buy_symbols else 0.0,
        "deployCashYuan": deploy_cash,
        "reserveCashYuan": reserve,
        "maxSingleRatio": max_single_ratio,
        "sellWindow": sell_window,
        "buyWindow": buy_window,
    }


# ---------- 监控事件 ----------


def build_events(rows: List[Dict[str, Any]], timelines: Dict[str, Dict[str, Optional[str]]],
                 today: date, calendar: List[date], cfg: Dict[str, Any]) -> List[Dict[str, Any]]:
    """监控事件（常显）：强赎卖出窗/禁买窗/到期临近；全市场清单，上限 50 条。"""
    min_remaining = int(cfg.get("min_remaining_days", 25))
    events: List[Dict[str, Any]] = []
    for row in rows:
        code = str(row.get("code") or "")
        if not code:
            continue
        timeline = timelines.get(code, {})
        maturity = _to_date(row.get("maturityDate"))
        candidates: List[Dict[str, Any]] = []
        # 强赎优先（与退出状态列同口径，2026-12-15 二次裁定），无强赎公告才看到期临近
        if row.get("redeemActive") and timeline.get("sellFrom") and today.isoformat() >= timeline["sellFrom"]:
            candidates.append({"type": "redeem_sell", "date": timeline["sellFrom"],
                               "note": f"强赎卖出窗：最后交易日{timeline.get('anchorDate')}−5 交易日起加急卖出"})
        elif row.get("redeemActive") and timeline.get("buyBanFrom") and today.isoformat() >= timeline["buyBanFrom"]:
            candidates.append({"type": "redeem_buy_ban", "date": timeline["buyBanFrom"],
                               "note": f"强赎禁买窗：最后交易日{timeline.get('anchorDate')}−10 自然日起禁买"})
        elif maturity and maturity > today and trading_days_until(maturity, today, calendar) < min_remaining:
            candidates.append({"type": "maturity_warning", "date": maturity.isoformat(),
                               "note": f"到期临近：{maturity.isoformat()} 停止交易（到期富余不足 {min_remaining} 交易日，禁买）"})
        for event in candidates:
            events.append({
                "type": event["type"], "code": code,
                "bondName": str(row.get("bondName") or ""),
                "date": event["date"], "note": event["note"],
            })
    return events[:50]


# ---------- 主入口 ----------


def build_zl_discount_response(payload: dict, bus_records: list) -> dict:
    """Bus 记录 + 快照 payload → 对外响应（rows 全市场 + signals + events + meta）。"""
    if not payload or payload.get("success") is False:
        return payload or build_success([])

    cfg = _strategy_config()
    today = _to_date(payload.get("tradeDate")) or date.today()
    calendar = [str(d)[:10] for d in payload.get("tradeCalendar") or []]
    rows = [dict(record.get("raw") or {}) for record in bus_records if record.get("status") == "ok"]

    ranked = rank_all(rows)
    rank_map = {x["symbol"]: i + 1 for i, x in enumerate(ranked)}

    state = load_state()
    if state.get("cash") is None:
        state["cash"] = _to_float(cfg.get("virtual_capital", 100000)) or 100000.0
    _record_turnover(state, rows)

    held = dict(state.get("held") or {})
    cal_dates = [date.fromisoformat(d) for d in calendar] if calendar else []

    timelines: Dict[str, Dict[str, Optional[str]]] = {}
    buyable_map: Dict[str, Tuple[bool, str]] = {}
    for row in rows:
        code = str(row.get("code") or "")
        timelines[code] = redeem_timeline(
            _to_date(row.get("exitAnchorDate")), today, cal_dates,
            buy_ban_days=int(cfg.get("buy_ban_days", 10)),
            sell_days=int(cfg.get("sell_days", 5)),
        )
        buyable_map[code] = evaluate_buyable(row, timelines[code], today, cal_dates,
                                             cfg, _avg_turnover_wan(row, state))


    out_rows = []
    missing_redeem_last_trade = 0
    financial_excluded = 0
    min_remaining_days = int(cfg.get("min_remaining_days", 25))
    for row in rows:
        code = str(row.get("code") or "")
        timeline = timelines.get(code, {})
        buyable, reason = buyable_map.get(code, (False, "NO_THEORY"))
        # 退出事件区分标示（用户口径 2026-12-15）：临近到期→到期（赎回随到期发生也标到期）；
        # 否则强赎（最后交易日 X）；其余正常
        maturity = _to_date(row.get("maturityDate"))
        maturity_near = bool(
            maturity and maturity > today
            and trading_days_until(maturity, today, cal_dates) < min_remaining_days
        )
        exit_status, missing_last_trade = _exit_status(row, timeline, maturity_near, maturity)
        if missing_last_trade:
            missing_redeem_last_trade += 1
        # 可买否分级（用户口径 2026-12-15）：1 ST / 2 强赎 / 3 即期 / 4 可买
        if row.get("isSt"):
            buyable_level, buyable_label = 1, "1 ST"
        elif row.get("redeemActive"):
            buyable_level, buyable_label = 2, "2 强赎"
        elif maturity_near:
            buyable_level, buyable_label = 3, "3 即期"
        elif buyable:
            buyable_level, buyable_label = 4, "4 可买"
        else:
            buyable_level, buyable_label = 0, str(reason or "不可买")
        # 金融行业剔除标记由数据层给出（strategy 不跨层引入 data_fetch）
        indicator_excluded = row.get("indicatorExcluded")
        org_type = str(row.get("orgType") or "").strip()
        if indicator_excluded:
            financial_excluded += 1
        out_rows.append({
            **{key: row.get(key) for key in _DISPLAY_FIELDS},
            "rank": rank_map.get(code),
            "buyable": bool(buyable),
            "buyableReason": reason,
            "inTarget": False,
            "signalState": "",
            "heldQty": held.get(code, 0),
            "buyBanFrom": timeline.get("buyBanFrom"),
            "sellFrom": timeline.get("sellFrom"),
            "exitStatus": exit_status,
            "buyableLevel": buyable_level,
            "buyableLabel": buyable_label,
            # 指标 1：清偿市值比 = 清偿后现金 ÷ 正股总市值（用户裁定）
            "netCashToMarketCap": (None if indicator_excluded else
                                   _safe_ratio(row.get("stockNetCashAfterDebtYi"), row.get("stockMarketValueYi"))),
            # 指标 2：转债现金覆盖倍数 = 偿债现金 ÷ 可转债剩余规模（用户裁定）
            "cbCashCoverage": (None if indicator_excluded else
                                _safe_ratio(row.get("stockRepayCashYi"), row.get("remainingSizeYi"))),
            "indicatorExcluded": indicator_excluded,
            "stockOrgType": org_type or None,
        })
    out_rows.sort(key=lambda r: (r["rank"] is None, r["rank"] or 0, str(r.get("code"))))

    # 现金保障综合分位 = (清偿市值比名次 + 转债现金覆盖倍数名次)/2/当日正常上市可转债总数×100%，
    # 越小越靠前；任一指标缺失则不给分位（不填 0）
    net_cash_ranks = _rank_desc({str(r.get("code") or ""): r.get("netCashToMarketCap") for r in out_rows})
    coverage_ranks = _rank_desc({str(r.get("code") or ""): r.get("cbCashCoverage") for r in out_rows})
    n_total = len(out_rows)
    for row in out_rows:
        code = str(row.get("code") or "")
        rank_net_cash = net_cash_ranks.get(code)
        rank_coverage = coverage_ranks.get(code)
        row["netCashRank"] = rank_net_cash
        row["cbCoverageRank"] = rank_coverage
        row["combinedPercentile"] = (
            round((rank_net_cash + rank_coverage) / 2.0 / n_total * 100.0, 2)
            if rank_net_cash is not None and rank_coverage is not None and n_total > 0
            else None)
    events = build_events(rows, timelines, today, cal_dates, cfg)

    # 实时 Top10（用户口径 2026-12-15）：按折价排名取前 N，只剔除明确剔除的 ST/强赎/即期；
    # 不再按月轮动，调入/调出 = 与上一快照的 Top10 对比
    top_n = int(cfg.get("target_num", 10))
    pool = [r for r in out_rows if r["buyableLevel"] not in (1, 2, 3) and r["rank"] is not None]
    pool.sort(key=lambda r: r["rank"])
    top10 = [str(r["code"]) for r in pool[:top_n]]
    previous = [str(code) for code in (state.get("lastTop10") or [])]
    entered = [code for code in top10 if code not in previous]
    exited = [code for code in previous if code not in top10]
    top10_set = set(top10)
    for row in out_rows:
        code = str(row.get("code") or "")
        row["inTarget"] = code in top10_set
        if code in entered:
            row["signalState"] = "enter"
        elif code in top10_set:
            row["signalState"] = "hold"
        elif code in exited:
            row["signalState"] = "exit"
    state["lastTop10"] = top10
    save_state(state)
    row_by_code = {str(r.get("code") or ""): r for r in out_rows}

    signals = {
        "isRebalanceDay": False,
        "nextRebalanceDate": None,
        "freq": "realtime",
        "target": [{
            "symbol": code,
            "bondName": row_by_code[code].get("bondName"),
            "price": row_by_code[code].get("price"),
            "score": row_by_code[code].get("discountScore"),
            "qty": held.get(code) or None,
            "budgetYuan": None,
        } for code in top10],
        "buy": [{"symbol": code, "qty": None,
                 "price": row_by_code[code].get("price")} for code in entered],
        "sell": [{"symbol": code, "qty": held.get(code) or None,
                  "price": (row_by_code.get(code) or {}).get("price")} for code in exited],
        "skipped": [],
        "budgetEachYuan": None,
        "deployCashYuan": None,
        "reserveCashYuan": None,
        "cashYuan": round(float(state["cash"]), 2) if state.get("cash") is not None else None,
    }

    meta = {
        "model": "zl_mc_paper",
        "nPaths": (payload.get("stats") or {}).get("nPaths"),
        "rRf": (payload.get("stats") or {}).get("rRf"),
        "invalidCounts": (payload.get("stats") or {}).get("invalidCounts", {}),
        "staleSources": (payload.get("stats") or {}).get("staleSources", []),
        "syncStats": payload.get("syncStats"),
        "gaps": (payload.get("stats") or {}).get("gaps", []),
        "excludedCodes": (payload.get("stats") or {}).get("excludedCodes", []),
        "financialStats": (payload.get("stats") or {}).get("financialStats"),
        "missingRedeemLastTrade": missing_redeem_last_trade,
        "financialIndicatorExcluded": financial_excluded,
        "valuedByLastTrade": (payload.get("stats") or {}).get("valuedByLastTrade"),
        "missingRedeemPrice": (payload.get("stats") or {}).get("missingRedeemPrice"),
        "formulaNotes": [
            "总现金 = 货币资金 + 流动/非流动金融资产（不含应收款项融资）",
            "偿债现金 = 总现金 − 应付职工薪酬 − max(应付账款 − 应收账款, 0)",
            "清偿后现金 = 偿债现金 − 有息负债（含一年内到期非流动负债、永续债/优先股）",
            "清偿市值比 = 清偿后现金 ÷ 正股总市值",
            "转债现金覆盖倍数 = 偿债现金 ÷ 可转债剩余规模",
            "现金保障综合分位 = (两项名次相加)/2/当日正常上市可转债总数×100%（越小越好，前 30% 红、后 30% 绿）",
            "金融行业（银行/保险/证券等）资产负债表不可比，三个现金指标剔除",
        ],
        "sourceNotes": [            "理论价=GBM 蒙特卡洛（ZL 论文口径，QuantHub zl_mc 移植）",
            "票息=COUPON_IR 恒定年率近似；退出窗口锚=最后交易日/停止交易日（2026-12-15 口径）",
            "调仓日=每月最后交易日（QuantHub 月频终版口径）",
        ],
    }
    return build_success(
        {"rows": out_rows, "signals": signals, "events": events, "meta": meta},
        updateTime=payload.get("updateTime"),
        source=payload.get("source"),
        tradeDate=payload.get("tradeDate"),
    )


def _next_rebalance_date(today: date, calendar: List[str]) -> Optional[str]:
    future = [d for d in calendar if d >= today.isoformat()]
    for d in future:
        if is_rebalance_day(date.fromisoformat(d), [date.fromisoformat(x) for x in calendar], "monthly"):
            return d
    return None
