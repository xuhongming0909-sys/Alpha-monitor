# AI-SUMMARY: zl 折价抓取调度：合并多源并装配 MC 理论价快照
# 对应 INDEX.md §9.3 文件摘要索引

"""zl_discount 抓取调度器（照 convertible_bond/fetcher.py 形态，职责=装配快照）。"""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any, Dict, List, Optional

from shared.config.script_config import get_config

from data_fetch.zl_discount import metrics, source


def _plugin_config() -> Dict[str, Any]:
    return (get_config().get("data_fetch", {}).get("plugins", {}) or {}).get("zl_discount", {}) or {}


def _is_st(name: Any) -> bool:
    return "ST" in str(name or "").upper()


def _merge_row(code: str, spot: Dict[str, Any], quote: Dict[str, Any], basic: Dict[str, Any],
               redeem: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """合并多源为单券内部行；退市/到期券返回 None（面板只保留存续）。"""
    today = date.today()
    maturity = metrics._to_date(basic.get("maturityDate")) or metrics._to_date(redeem.get("maturityDate"))
    delist = metrics._to_date(basic.get("delistDate"))
    cease = metrics._to_date(basic.get("ceaseDate"))
    redeem_last_trade = metrics._to_date(redeem.get("lastTradeDate"))
    if maturity and maturity < today:
        return None
    if (delist and delist <= today) or (cease and cease <= today):
        return None
    # 强赎已过最后交易日 = 已摘牌（集思录强赎列表含历史行，需挡回）
    if redeem.get("redeemFlag") == "Y" and redeem_last_trade and redeem_last_trade < today:
        return None
    price = spot.get("price")
    if price is None or price <= 0:
        return None

    bond_name = spot.get("bondName") or quote.get("stockName")
    stock_name = quote.get("stockName") or basic.get("stockName")
    stock_code = quote.get("stockCode") or basic.get("stockCode")
    convert_price = quote.get("convertPrice") or redeem.get("convertPrice") or basic.get("transferPrice")
    stock_price = quote.get("stockPrice")

    clause = basic.get("redeemClause")
    call_terms = metrics.parse_call_terms(
        redeem.get("clause") or clause,
        redeem.get("triggerPrice") or basic.get("redeemTrigPrice"),
        convert_price,
    )
    put_terms = metrics.parse_put_terms(
        basic.get("resaleClause"), basic.get("resaleTrigPrice"), convert_price,
    )

    notice_date = basic.get("noticeDateSh") or basic.get("noticeDateHs")
    record_date = redeem.get("lastConvertDate")
    last_trade = redeem.get("lastTradeDate")
    # 强赎激活口径：集思录强赎列表为准（redeem_flag=Y 或 force_redeem 文本带时间线）；
    # 东财 NOTICE_DATE 为赎回类公告日（含"不赎回"公告），只作时间线缺位时的末位回退。
    jsl_active = bool(redeem.get("redeemFlag") == "Y" or last_trade or record_date)
    redeem_active = jsl_active
    if redeem_active and record_date:
        redeem_src = "jsl_last_convert"
    elif redeem_active and last_trade:
        redeem_src = "jsl_delist_dt"
    elif redeem_active and notice_date:
        redeem_src = "notice_fallback"
    else:
        redeem_src = None

    remaining_days = (maturity - today).days if maturity else None
    return {
        "code": code,
        "bondName": bond_name,
        "price": price,
        "changePercent": spot.get("changePercent"),
        "turnoverAmountYi": spot.get("turnoverAmountYi"),
        "stockCode": stock_code,
        "stockName": stock_name,
        "stockPrice": stock_price,
        "convertPrice": convert_price,
        "convertValue": quote.get("convertValue"),
        "premiumRate": quote.get("premiumRate"),
        "rating": basic.get("rating") or quote.get("rating"),
        "listingDate": basic.get("listingDate") or quote.get("listingDate"),
        "transferStartDate": basic.get("transferStartDate"),
        "maturityDate": maturity.isoformat() if maturity else None,
        "couponRate": basic.get("couponRate"),
        "maturityRedeemPrice": metrics.parse_maturity_redeem_price(clause),
        "callWindow": call_terms["window"] if call_terms else None,
        "callDays": call_terms["days"] if call_terms else None,
        "callTrigger": call_terms["trigger"] if call_terms else None,
        "putN": put_terms["n_days"] if put_terms else None,
        "putTrigger": put_terms["trigger"] if put_terms else None,
        "putWindowYears": put_terms["put_window_years"] if put_terms else None,
        "isSt": _is_st(stock_name),
        "remainingDays": remaining_days,
        "remainingYears": round(remaining_days / 365.0, 4) if remaining_days is not None else None,
        "redeemActive": redeem_active,
        "redeemRecordDate": record_date or last_trade,
        "redeemRecordSrc": redeem_src,
        "redeemNoticeDate": notice_date,
        "redeemLastTradeDate": last_trade,
        "forceRedeemStatus": _redeem_status_label(redeem, redeem_active),
    }


def _redeem_status_label(redeem: Dict[str, Any], active: bool) -> str:
    text = str(redeem.get("satisfiedCount") or "")
    if active:
        return "已公告强赎"
    if "满足" in text:
        return "满足强赎条件"
    m = re.search(r"(\d+)\s*/\s*(\d+)", text)
    if m:
        return f"强赎计数 {m.group(1)}/{m.group(2)}"
    return "未触发"


def fetch_zl_discount_snapshot() -> Dict[str, Any]:
    """抓取全市场存续转债 + MC 理论价，产出 zl_discount 快照 payload。"""
    cfg = _plugin_config()
    n_paths = int(cfg.get("n_paths", 500))
    r_rf = float(cfg.get("r_rf", 0.025))
    vol_window = int(cfg.get("vol_window", 250))
    vol_min_obs = int(cfg.get("vol_min_obs", 120))
    min_remaining_days = int(cfg.get("min_remaining_days", 25))

    spot = source.fetch_cov_spot_map()
    quote = source.fetch_cov_quote_map()
    basic = source.fetch_cov_basic_map()
    redeem = source.fetch_redeem_events()
    if not spot:
        return {"success": False, "error": "新浪转债行情抓取失败", "data": []}

    rows: List[Dict[str, Any]] = []
    for code in sorted(spot.keys()):
        merged = _merge_row(code, spot.get(code, {}), quote.get(code, {}),
                            basic.get(code, {}), redeem.get(code, {}))
        if merged:
            rows.append(merged)

    stock_codes = [row["stockCode"] for row in rows if row.get("stockCode")]
    # 兜底补价：bond_zh_cov 偶发整体缺价（上游反爬/超时）→ 东财 push2 批量补，缺的仍显式留空
    missing_stock = [row["stockCode"] for row in rows if not row.get("stockPrice") and row.get("stockCode")]
    fallback_prices: Dict[str, float] = {}
    if missing_stock:
        fallback_prices = source.fetch_stock_quote_map(missing_stock)
    for row in rows:
        if not row.get("stockPrice") and row.get("stockCode"):
            price = fallback_prices.get(row["stockCode"])
            if price:
                row["stockPrice"] = price
                row["stockPriceSrc"] = "eastmoney_push2"
        # 转股价值/溢价率缺失时按公开公式派生（转股价值=100/转股价×正股现价），不造价
        conv = row.get("convertPrice")
        stock_price = row.get("stockPrice")
        if row.get("convertValue") is None and conv and stock_price:
            row["convertValue"] = round(100.0 / conv * stock_price, 4)
        if row.get("premiumRate") is None and row.get("convertValue") and row.get("price"):
            row["premiumRate"] = round((row["price"] / row["convertValue"] - 1.0) * 100.0, 4)
    sync_stats = source.sync_missing_stock_history(stock_codes, min_rows=vol_min_obs + 10)
    sigma_map = source.load_sigma_map(stock_codes, lookback=vol_window, min_obs=vol_min_obs)

    asof = date.today()
    invalid_counts: Dict[str, int] = {}
    for row in rows:
        sigma_info = sigma_map.get(row.get("stockCode") or "", {})
        row["sigma"] = sigma_info.get("sigma")
        row["nVol"] = sigma_info.get("nVol", 0)
        terms = {
            "code": row["code"],
            "maturity_date": row.get("maturityDate"),
            "maturity_redeem": row.get("maturityRedeemPrice"),
            "coupon_rate": None if row.get("couponRate") is None else row["couponRate"] / 100.0,
            "convert_price": row.get("convertPrice"),
            "transfer_start_date": row.get("transferStartDate"),
            "listing_date": row.get("listingDate"),
            "call": ({"window": row["callWindow"], "days": row["callDays"],
                      "trigger": row["callTrigger"], "price_mode": "accrued"}
                     if row.get("callTrigger") else None),
            "put": ({"n_days": row["putN"], "trigger": row["putTrigger"],
                     "price_mode": "accrued", "put_window_years": row.get("putWindowYears") or 2}
                    if row.get("putTrigger") else None),
        }
        result = metrics.value_bond(
            terms, asof, row.get("price"), row.get("stockPrice"), row.get("sigma"),
            n_paths=n_paths, r_rf=r_rf, min_remaining_days=min_remaining_days,
        )
        row["theoryPrice"] = result["theory"]
        row["theoryStderr"] = result["theory_stderr"]
        row["callProb"] = result["call_prob"]
        row["putProb"] = result["put_prob"]
        row["discountScore"] = metrics.discount_score(result["theory"], row.get("price"))
        row["invalidReason"] = result["invalid_reason"]
        if result["invalid_reason"]:
            key = result["invalid_reason"]
            invalid_counts[key] = invalid_counts.get(key, 0) + 1

    return {
        "success": True,
        "data": rows,
        "source": "sina_cov_spot+eastmoney_cb_list+jsl_redeem",
        "updateTime": datetime.now().isoformat(),
        "tradeDate": asof.isoformat(),
        "tradeCalendar": source.load_trade_calendar(),
        "syncStats": sync_stats,
        "stats": {"rows": len(rows), "invalidCounts": invalid_counts, "nPaths": n_paths, "rRf": r_rf},
    }
