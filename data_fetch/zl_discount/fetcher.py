# AI-SUMMARY: zl 折价抓取调度：合并多源并装配 MC 理论价快照
# 对应 INDEX.md §9.3 文件摘要索引

"""zl_discount 抓取调度器（照 convertible_bond/fetcher.py 形态，职责=装配快照）。"""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Tuple

from shared.config.script_config import get_config
from shared.runtime.state_registry import create_state_registry

from data_fetch.zl_discount import metrics, source
from shared.paths.script_paths import runtime_file_path

try:  # Windows 本地开发无 fcntl，仅 Linux 服务器启用跨进程锁
    import fcntl
except ImportError:  # pragma: no cover
    fcntl = None

_FETCH_LOCK_FILE = "zl_discount_fetch.lock"


def _acquire_fetch_lock() -> Optional[Any]:
    """跨进程互斥：同一时刻只允许一个 zl 抓取（行情抓取 + MC 定价）进程。
    重启/多实例/超时孤儿进程叠加会把 3.6G 小机器内存打爆（2026-12-15 事故），故加文件锁。"""
    if fcntl is None:
        return True
    handle = open(runtime_file_path(_FETCH_LOCK_FILE), "a+", encoding="utf-8")
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return None
    return handle


def _release_fetch_lock(handle: Any) -> None:
    if fcntl is None or handle is True:
        return
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    finally:
        handle.close()

_QUOTE_CACHE_TTL_S = 3600  # bond_zh_cov 是分页抓取，1 小时复用（价格由新浪/东财 push2 实时补）


def _plugin_config() -> Dict[str, Any]:
    return (get_config().get("data_fetch", {}).get("plugins", {}) or {}).get("zl_discount", {}) or {}


def _is_st(name: Any) -> bool:
    return "ST" in str(name or "").upper()


def _merge_row(code: str, spot: Dict[str, Any], quote: Dict[str, Any], basic: Dict[str, Any],
               redeem: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """合并多源为单券内部行；退市/到期券返回 None（面板只保留存续）。"""
    today = date.today()
    # 到期日以集思录 maturity_dt（债券真到期日）优先：东财 EXPIRE_DATE 对强赎券会漂移成赎回摘牌日
    maturity = metrics._to_date(redeem.get("maturityDate")) or metrics._to_date(basic.get("maturityDate"))
    delist = metrics._to_date(basic.get("delistDate"))
    cease = metrics._to_date(basic.get("ceaseDate"))
    redeem_last_trade = metrics._to_date(redeem.get("lastTradeDate"))
    if maturity and maturity < today:
        return None
    if (delist and delist <= today) or (cease and cease <= today):
        return None
    # 未上市（与可转债主表口径一致）：上市日晚于今天的不进面板
    listing = metrics._to_date(basic.get("listingDate") or quote.get("listingDate"))
    if listing and listing > today:
        return None    # 强赎已过最后交易日 = 已摘牌（集思录强赎列表含历史行，需挡回）
    if redeem.get("redeemFlag") == "Y" and redeem_last_trade and redeem_last_trade < today:
        return None

    bond_name = spot.get("bondName") or quote.get("stockName")
    stock_name = quote.get("stockName") or basic.get("stockName")
    stock_code = quote.get("stockCode") or basic.get("stockCode")
    convert_price = quote.get("convertPrice") or redeem.get("convertPrice") or basic.get("transferPrice")
    stock_price = quote.get("stockPrice")

    # 转债价三级：新浪最新价 → 昨收（盘前/停牌）→ 东财债现价；priceSrc 透明标注
    price = spot.get("price")
    price_src = "sina_trade"
    if price is None or price <= 0:
        price = spot.get("settlement")
        price_src = "sina_settlement"
    if price is None or price <= 0:
        price = quote.get("price")
        price_src = "bond_zh_cov"
    if price is None or price <= 0:
        return None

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
    redeem_price = (redeem.get("redeemPrice") or basic.get("executePriceSh")
                    or basic.get("executePriceHs"))    # 强赎激活口径：集思录强赎列表为准（redeem_flag=Y 或 force_redeem 文本带时间线）；
    # 东财 NOTICE_DATE 为赎回类公告日（含"不赎回"公告），只作时间线缺位时的末位回退。
    # 强赎已公告以集思录 redeem_flag=Y 为准；
    # 仅有最后交易日/登记日（如金诚转债，flag=N）属于到期前停止交易，不算强赎
    jsl_active = bool(redeem.get("redeemFlag") == "Y")
    redeem_active = jsl_active
    if redeem_active and record_date:
        redeem_src = "jsl_last_convert"
    elif redeem_active and last_trade:
        redeem_src = "jsl_delist_dt"
    elif redeem_active and notice_date:
        redeem_src = "notice_fallback"
    else:
        redeem_src = None

    # 退出锚点=最后交易日/停止交易日（用户口径 2026-12-15）：强赎=集思录最后交易日，
    # 缺则登记/公告回退；非强赎（正常/到期）=到期日（到期前最后交易日同理）。
    if redeem_active:
        exit_anchor = last_trade or record_date or notice_date
        exit_src = ("jsl_delist_dt" if last_trade else "jsl_last_convert" if record_date
                    else "notice_fallback" if notice_date else None)
    else:
        exit_anchor = maturity.isoformat() if maturity else None
        exit_src = "maturity_date" if maturity else None

    remaining_days = (maturity - today).days if maturity else None
    return {
        "code": code,
        "bondName": bond_name,
        "price": price,
        "priceSrc": price_src,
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
        "redeemPrice": redeem_price,
        "exitAnchorDate": exit_anchor,
        "exitAnchorSrc": exit_src,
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


def _retry_fetch(name: str, fetch_fn, cache: Dict[str, Any], ttl_s: int = 0,
                 min_size: int = 1) -> Tuple[Dict[str, Any], bool]:
    """单源抓取自愈：失败/空/残包（<min_size 条）回退缓存（返回 stale 标记），成功即刷新缓存。"""
    stamp_key = f"{name}_ts"
    cached = cache.get(name) or {}
    if ttl_s > 0 and cached and cache.get(stamp_key):
        try:
            fetched_at = datetime.fromisoformat(str(cache[stamp_key]))
            if (datetime.now() - fetched_at).total_seconds() < ttl_s:
                return dict(cached), False
        except ValueError:
            pass
    data: Dict[str, Any] = {}
    for _ in range(2):
        try:
            data = fetch_fn() or {}
        except Exception:
            data = {}
        if len(data) >= min_size:
            break
        data = {}
    if data:
        cache[name] = data
        cache[stamp_key] = datetime.now().isoformat()
        return data, False
    return dict(cached), bool(cached)


def fetch_zl_discount_snapshot() -> Dict[str, Any]:
    """带跨进程文件锁的入口：已有实例在跑时立即返回失败，由调用方回退缓存。"""
    lock = _acquire_fetch_lock()
    if lock is None:
        return {"success": False, "error": "zl 抓取已有实例在运行（文件锁），本次跳过", "data": []}
    try:
        return _fetch_zl_discount_snapshot_locked()
    finally:
        _release_fetch_lock(lock)


def _fetch_zl_discount_snapshot_locked() -> Dict[str, Any]:
    """抓取全市场存续转债 + MC 理论价，产出 zl_discount 快照 payload（含抓取自愈）。"""
    cfg = _plugin_config()
    n_paths = int(cfg.get("n_paths", 500))
    r_rf = float(cfg.get("r_rf", 0.025))
    vol_window = int(cfg.get("vol_window", 250))
    vol_min_obs = int(cfg.get("vol_min_obs", 120))
    min_remaining_days = int(cfg.get("min_remaining_days", 25))
    exclude_prefixes = tuple(str(item) for item in cfg.get("exclude_code_prefixes", ["1108", "8100"]))
    financial_ttl_s = int(cfg.get("financial_cache_ttl_s", 86400))
    financial_max_fetch = int(cfg.get("financial_max_fetch_per_run", 60))
    financial_workers = int(cfg.get("financial_workers", 8))
    board_ttl_s = int(cfg.get("board_cache_ttl_s", 600))
    board_fail_backoff_s = int(cfg.get("board_fail_backoff_s", 300))
    registry = create_state_registry()
    cache = registry["read"]("zl_discount_source_cache", "zl_discount_source_cache.json", {})
    stale_sources: List[str] = []
    spot, stale = _retry_fetch("spot", source.fetch_cov_spot_map, cache, min_size=100)
    if stale:
        stale_sources.append("sina_cov_spot(缓存回退)")
    quote, stale = _retry_fetch("quote", source.fetch_cov_quote_map, cache, ttl_s=_QUOTE_CACHE_TTL_S, min_size=100)
    if stale:
        stale_sources.append("eastmoney_bond_zh_cov(缓存回退)")
    basic, stale = _retry_fetch("basic", source.fetch_cov_basic_map, cache, min_size=100)
    if stale:
        stale_sources.append("eastmoney_cb_list(缓存回退)")
    redeem, stale = _retry_fetch("redeem", source.fetch_redeem_events, cache, min_size=50)
    if stale:
        stale_sources.append("jsl_redeem(缓存回退)")
    # 剩余规模：东财行情中心比价表（实时、全市场、无需 cookie），每轮重拉
    # 剩余规模：10 分钟内复用快照；拉取失败进负缓存（5 分钟内不再打接口），避免被限流
    board_fail_ts = cache.get("em_cb_board_fail_ts")
    board_backoff = False
    if board_fail_ts:
        try:
            board_backoff = (datetime.now() - datetime.fromisoformat(str(board_fail_ts))).total_seconds() < board_fail_backoff_s
        except ValueError:
            board_backoff = False
    if board_backoff:
        board_map = dict(cache.get("em_cb_board") or {})
        if board_map:
            stale_sources.append("em_cb_board(负缓存回退)")
    else:
        board_map, stale = _retry_fetch("em_cb_board", source.fetch_em_cb_board_map, cache,
                                        ttl_s=board_ttl_s, min_size=100)
        if stale:
            stale_sources.append("em_cb_board(缓存回退)")
        if not board_map:
            cache["em_cb_board_fail_ts"] = datetime.now().isoformat()
        else:
            cache.pop("em_cb_board_fail_ts", None)
    registry["write"]("zl_discount_source_cache", "zl_discount_source_cache.json", cache)
    if not spot and not quote:
        return {"success": False, "error": "转债行情抓取失败（新浪/东财均空且无缓存）", "data": []}

    rows: List[Dict[str, Any]] = []
    excluded_codes: List[str] = []
    for code in sorted(set(spot) | set(quote)):
        if exclude_prefixes and code.startswith(exclude_prefixes):
            excluded_codes.append(code)
            continue
        merged = _merge_row(code, spot.get(code, {}), quote.get(code, {}),
                            basic.get(code, {}), redeem.get(code, {}))
        if merged:
            rows.append(merged)

    stock_codes = [row["stockCode"] for row in rows if row.get("stockCode")]
    # 正股价三级：东财 push2（主）→ 腾讯 qt（补缺）→ bond_zh_cov（再补缺），全缺显式留空
    live_prices = source.fetch_stock_quote_map(stock_codes)
    price_src = {code: "eastmoney_push2" for code in live_prices}
    if len(live_prices) < len(stock_codes) * 0.5:
        for code, price in source.fetch_stock_quote_map_tencent(
                [c for c in stock_codes if c not in live_prices]).items():
            live_prices.setdefault(code, price)
            price_src.setdefault(code, "tencent")
    for row in rows:
        code6 = row.get("stockCode") or ""
        if code6 in live_prices:
            row["stockPrice"] = live_prices[code6]
            row["stockPriceSrc"] = price_src.get(code6)
        elif row.get("stockPrice"):
            row["stockPriceSrc"] = "bond_zh_cov"
        # 转股价值/溢价率缺失时按公开公式派生（转股价值=100/转股价×正股现价），不造价
        conv = row.get("convertPrice")
        stock_price = row.get("stockPrice")
        if row.get("convertValue") is None and conv and stock_price:
            row["convertValue"] = round(100.0 / conv * stock_price, 4)
        if row.get("premiumRate") is None and row.get("convertValue") and row.get("price"):
            row["premiumRate"] = round((row["price"] / row["convertValue"] - 1.0) * 100.0, 4)
    sync_stats = source.sync_missing_stock_history(stock_codes, min_rows=vol_min_obs + 10)
    sigma_map = source.load_sigma_map(stock_codes, lookback=vol_window, min_obs=vol_min_obs)

    gaps: List[str] = []
    # 剩余规模：东财比价表优先（实时），缺失用集思录赎回列表兜底（免 cookie、全市场）
    jsl_redeem_map: Dict[str, Any] = {}
    if sum(1 for row in rows if (board_map.get(row["code"]) or {}).get("remainingSizeYi") is not None) < len(rows) * 0.9:
        jsl_redeem_map, jsl_stale = _retry_fetch("jsl_redeem", source.fetch_jsl_redeem_map, cache,
                                              ttl_s=_QUOTE_CACHE_TTL_S, min_size=100)
        if jsl_stale:
            stale_sources.append("jsl_redeem(缓存回退)")
    for row in rows:
        board_row = board_map.get(row["code"]) or {}
        jsl_row = jsl_redeem_map.get(row["code"]) or {}
        size = board_row.get("remainingSizeYi")
        size_src = "eastmoney_board" if size is not None else None
        if size is None:
            size = jsl_row.get("remainingSizeYi")
            size_src = "jisilu_redeem" if size is not None else None
        row["remainingSizeYi"] = size
        row["remainingSizeSrc"] = size_src
        row["issueSizeYi"] = jsl_row.get("issueSizeYi")
    missing_size = sum(1 for row in rows if row.get("remainingSizeYi") is None)
    if missing_size:
        gaps.append(f"剩余规模：{missing_size} 只缺失（东财比价表 {len(board_map)} 只 + 集思录 {len(jsl_redeem_map)} 只）")

    # 正股总市值（腾讯，无限流），用于净现金占市值比
    market_value_map = source.fetch_stock_market_value_map(stock_codes)
    for row in rows:
        row["stockMarketValueYi"] = market_value_map.get(row.get("stockCode") or "")
    # 正股财务：资产负债率/现金/有息负债/应付职工薪酬（最新报告期，24h 缓存 + 每轮限量）
    financial_map, financial_stats = source.fetch_stock_financial_metrics(
        stock_codes, cache, ttl_s=financial_ttl_s, max_fetch=financial_max_fetch, workers=financial_workers,
    )
    registry["write"]("zl_discount_source_cache", "zl_discount_source_cache.json", cache)
    for row in rows:
        metrics_row = financial_map.get(row.get("stockCode") or "") or {}
        for field in ("stockDebtRatio", "stockBroadCashYi", "stockRepayCashYi",
                      "stockNetCashAfterDebtYi", "stockInterestBearingDebtYi",
                      "stockStaffSalaryPayableYi", "stockAccountsPayableYi",
                      "stockAccountsReceivableYi", "financialReportDate", "orgType"):
            row[field] = metrics_row.get(field)
    # 金融行业（银行/保险/证券等）资产负债表结构不可比，现金催权口径不适用（数据层打标记）
    for row in rows:
        org_type = str(row.get("orgType") or "").strip()
        row["indicatorExcluded"] = ("金融行业口径不适用"
                                    if org_type in source.FINANCIAL_ORG_TYPES else None)
    if financial_stats.get("pending"):
        gaps.append(f"正股财务：本轮待补 {financial_stats['pending']} 只（每轮限量，稍后自动补齐）")

    asof = date.today()
    invalid_counts: Dict[str, int] = {}
    valued_by_last_trade = 0
    missing_redeem_price = 0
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
        # 已公告强赎：理论价值 = max(转股价值, 强赎价)（用户口径 2026-12-16），不走 MC；
        # 其余券照常 MC 估值；到期富余门槛只管买入（strategy 层），不管估值
        row_min_days = 0
        valuation_end = row.get("maturityDate")
        valuation_src = "maturity_date"
        last_trade_date = metrics._to_date(row.get("redeemLastTradeDate"))
        row["theoryPrice"] = None
        row["theoryStderr"] = None
        row["callProb"] = None
        row["putProb"] = None
        row["invalidReason"] = None
        if row.get("redeemActive") and last_trade_date and last_trade_date > asof:
            valuation_end = last_trade_date.isoformat()
            valuation_src = "redeem_last_trade"
            valued_by_last_trade += 1
            redeem_price = row.get("redeemPrice") or row.get("maturityRedeemPrice")
            if not row.get("redeemPrice"):
                missing_redeem_price += 1
            convert_value = row.get("convertValue")
            if convert_value is None and row.get("convertPrice") and row.get("stockPrice"):
                convert_value = 100.0 / float(row["convertPrice"]) * float(row["stockPrice"])
            if convert_value is not None and redeem_price:
                theory = max(float(convert_value), float(redeem_price))
                row["theoryPrice"] = round(theory, 6)
                row["theoryStderr"] = 0.0
                row["discountScore"] = metrics.discount_score(row["theoryPrice"], row.get("price"))
            else:
                row["invalidReason"] = "MISSING_REDEEM_INPUTS"
                invalid_counts[row["invalidReason"]] = invalid_counts.get(row["invalidReason"], 0) + 1
        else:
            result = metrics.value_bond(
                terms, asof, row.get("price"), row.get("stockPrice"), row.get("sigma"),
                n_paths=n_paths, r_rf=r_rf, min_remaining_days=row_min_days,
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
        row["valuationEndDate"] = valuation_end
        row["valuationEndSrc"] = valuation_src
    return {
        "success": True,
        "data": rows,
        "source": "sina_cov_spot+eastmoney_cb_list+jsl_redeem",
        "updateTime": datetime.now().isoformat(),
        "tradeDate": asof.isoformat(),
        "tradeCalendar": source.load_trade_calendar(),
        "syncStats": sync_stats,
        "stats": {"rows": len(rows), "invalidCounts": invalid_counts, "nPaths": n_paths, "rRf": r_rf,
                  "staleSources": stale_sources, "excludedCodes": excluded_codes,
                  "valuedByLastTrade": valued_by_last_trade,
                  "missingRedeemPrice": missing_redeem_price,
                  "financialStats": financial_stats, "gaps": gaps},
    }
