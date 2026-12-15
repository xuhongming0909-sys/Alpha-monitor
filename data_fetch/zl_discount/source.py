# AI-SUMMARY: zl 折价上游 API：新浪转债行情+东财条款+集思录强赎+正股历史
# 对应 INDEX.md §9.3 文件摘要索引

"""zl_discount 上游数据源（照 data_fetch/convertible_bond/source.py 形态，插件内自包含）。

- 新浪转债实时（akshare bond_zh_hs_cov_spot）：转债价/涨跌/成交额
- 东财转债资料（akshare bond_zh_cov）+ 东财 datacenter RPT_BOND_CB_LIST：正股价/转股价/条款/评级
- 集思录强赎列表（公共 JSON）：强赎状态/最后交易日/最后转股日（≈赎回登记日）/强赎价
- 共享正股历史库（shared/db/stock_price_history_db）：250 日 hfq 波动率；缺券 akshare hfq 增量补
"""

from __future__ import annotations

import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional

import akshare as ak
import requests
from shared.db import stock_price_history_db as price_db

from data_fetch.zl_discount import metrics

REQUEST_TIMEOUT = 20
EASTMONEY_DATA_URL = "https://datacenter-web.eastmoney.com/api/data/v1/get"
EASTMONEY_QUOTE_URL = "https://push2.eastmoney.com/api/qt/ulist.np/get"
JSL_REDEEM_URL = "https://www.jisilu.cn/data/cbnew/redeem_list/"
# 正股资产负债表（东财 F10），口径与「小额刚兑」一致：现金=广义现金科目合计，有息负债=有息负债科目合计
EM_F10_INDEX_URL = "https://emweb.securities.eastmoney.com/PC_HSF10/NewFinanceAnalysis/Index"
EM_F10_DATES_URL = "https://emweb.securities.eastmoney.com/PC_HSF10/NewFinanceAnalysis/zcfzbDateAjaxNew"
EM_F10_BALANCE_URL = "https://emweb.securities.eastmoney.com/PC_HSF10/NewFinanceAnalysis/zcfzbAjaxNew"
BROAD_CASH_FIELDS = (
    "MONETARYFUNDS", "TRADE_FINASSET", "TRADE_FINASSET_NOTFVTPL", "FVTPL_FINASSET",
    "APPOINT_FVTPL_FINASSET", "DERIVE_FINASSET", "CREDITOR_INVEST", "OTHER_CREDITOR_INVEST",
    "AMORTIZE_COST_FINASSET", "AMORTIZE_COST_NCFINASSET", "FVTOCI_FINASSET", "FVTOCI_NCFINASSET",
    "OTHER_NONCURRENT_FINASSET",
)
INTEREST_BEARING_DEBT_FIELDS = (
    "SHORT_LOAN", "BORROW_FUND", "SHORT_BOND_PAYABLE", "LONG_LOAN", "BOND_PAYABLE",
    "SUBBOND_PAYABLE", "LEASE_LIAB", "LONG_PAYABLE", "PREFERRED_SHARES_PAYBALE", "PERPETUAL_BOND_PAYBALE",
    "NONCURRENT_LIAB_1YEAR",
)
MAX_HISTORY_SYNC_WORKERS = 8
HISTORY_LOOKBACK_DAYS = 620

_JSL_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/101.0.4951.67 Safari/537.36",
    "Referer": "https://www.jisilu.cn/data/cbnew/",
    "X-Requested-With": "XMLHttpRequest",
    "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
    "Origin": "https://www.jisilu.cn",
}


def _to_float(value: Any) -> Optional[float]:
    return metrics._to_float(value)


def _to_date_str(value: Any) -> Optional[str]:
    d = metrics._to_date(value)
    return d.isoformat() if d else None


def _to_code6(value: Any) -> Optional[str]:
    digits = "".join(ch for ch in str(value or "") if ch.isdigit())
    return digits[-6:].zfill(6) if digits else None


# ---------- 实时行情 ----------


def fetch_cov_spot_map() -> Dict[str, Dict[str, Any]]:
    """新浪转债实时：bondName/price/changePercent/turnoverAmountYi/settlement(昨收)/tickTime。"""
    try:
        df = ak.bond_zh_hs_cov_spot()
    except Exception:
        return {}
    if df is None or df.empty:
        return {}
    out: Dict[str, Dict[str, Any]] = {}
    for record in df.to_dict("records"):
        code = _to_code6(record.get("code"))
        if not code:
            continue
        amount = _to_float(record.get("amount"))
        out[code] = {
            "bondName": str(record.get("name") or "").strip() or None,
            "price": _to_float(record.get("trade")),
            "settlement": _to_float(record.get("settlement")),
            "changePercent": _to_float(record.get("changepercent")),
            "turnoverAmountYi": (amount / 1e8) if amount is not None else None,
            "tickTime": str(record.get("ticktime") or "").strip() or None,
        }
    return out


def fetch_cov_quote_map() -> Dict[str, Dict[str, Any]]:
    """东财转债资料：正股价/转股价/转股价值/溢价率/评级/上市日。"""
    try:
        df = ak.bond_zh_cov()
    except Exception:
        return {}
    if df is None or df.empty:
        return {}

    def pick(candidates: List[str]) -> Optional[str]:
        for name in candidates:
            if name in df.columns:
                return name
        return None

    cols = {
        "code": pick(["债券代码", "代码", "bond_code", "bondCode"]),
        "stockCode": pick(["正股代码", "股票代码", "stock_code", "stockCode"]),
        "stockName": pick(["正股简称", "股票简称", "stock_name", "stockName"]),
        "stockPrice": pick(["正股价", "正股价格", "stock_price", "stockPrice"]),
        "convertPrice": pick(["转股价", "转股价格", "convert_price", "convertPrice"]),
        "convertValue": pick(["转股价值", "convert_value", "convertValue"]),
        "premiumRate": pick(["转股溢价率", "溢价率", "premium_rate", "premiumRate"]),
        "rating": pick(["信用评级", "rating", "信用级别"]),
        "listingDate": pick(["上市时间", "上市日期", "listing_date", "listingDate"]),
    }
    if not cols["code"]:
        return {}
    out: Dict[str, Dict[str, Any]] = {}
    for record in df.to_dict("records"):
        code = _to_code6(record.get(cols["code"]))
        if not code:
            continue
        out[code] = {
            "stockCode": _to_code6(record.get(cols["stockCode"])) if cols["stockCode"] else None,
            "stockName": str(record.get(cols["stockName"]) or "").strip() or None if cols["stockName"] else None,
            "stockPrice": _to_float(record.get(cols["stockPrice"])) if cols["stockPrice"] else None,
            "convertPrice": _to_float(record.get(cols["convertPrice"])) if cols["convertPrice"] else None,
            "convertValue": _to_float(record.get(cols["convertValue"])) if cols["convertValue"] else None,
            "premiumRate": _to_float(record.get(cols["premiumRate"])) if cols["premiumRate"] else None,
            "rating": str(record.get(cols["rating"]) or "").strip() or None if cols["rating"] else None,
            "listingDate": _to_date_str(record.get(cols["listingDate"])) if cols["listingDate"] else None,
        }
    return out


def fetch_cov_basic_map() -> Dict[str, Dict[str, Any]]:
    """东财 RPT_BOND_CB_LIST：条款/日期/评级/触发价/公告日。"""
    out: Dict[str, Dict[str, Any]] = {}
    page = 1
    while page <= 20:
        params = {
            "reportName": "RPT_BOND_CB_LIST", "columns": "ALL", "source": "WEB",
            "client": "WEB", "pageNumber": str(page), "pageSize": "500",
        }
        try:
            payload = requests.get(EASTMONEY_DATA_URL, params=params, timeout=REQUEST_TIMEOUT).json()
        except Exception:
            break
        rows = (payload.get("result") or {}).get("data") or []
        if not rows:
            break
        for row in rows:
            code = _to_code6(row.get("SECURITY_CODE"))
            if not code:
                continue
            out[code] = {
                "stockCode": _to_code6(row.get("CONVERT_STOCK_CODE")),
                "stockName": str(row.get("SECURITY_SHORT_NAME") or "").strip() or None,
                "rating": str(row.get("RATING") or "").strip() or None,
                "transferPrice": _to_float(row.get("TRANSFER_PRICE")),
                "listingDate": _to_date_str(row.get("LISTING_DATE")),
                "transferStartDate": _to_date_str(row.get("TRANSFER_START_DATE")),
                "maturityDate": _to_date_str(row.get("EXPIRE_DATE")),
                "delistDate": _to_date_str(row.get("DELIST_DATE")),
                "ceaseDate": _to_date_str(row.get("CEASE_DATE")),
                "couponRate": _to_float(row.get("COUPON_IR")),
                "resaleClause": str(row.get("RESALE_CLAUSE") or "").strip() or None,
                "redeemClause": str(row.get("REDEEM_CLAUSE") or "").strip() or None,
                "redeemTrigPrice": _to_float(row.get("REDEEM_TRIG_PRICE")),
                "resaleTrigPrice": _to_float(row.get("RESALE_TRIG_PRICE")),
                "isRedeem": str(row.get("IS_REDEEM") or "").strip() or None,
                "noticeDateSh": _to_date_str(row.get("NOTICE_DATE_SH")),
                "noticeDateHs": _to_date_str(row.get("NOTICE_DATE_HS")),
                # 强赎执行价/执行日/赎回登记日（集思录缺失时作为强赎价与最后交易日兜底）
                "executePriceSh": _to_float(row.get("EXECUTE_PRICE_SH")),
                "executePriceHs": _to_float(row.get("EXECUTE_PRICE_HS")),
                "executeStartDateSh": _to_date_str(row.get("EXECUTE_START_DATESH")),
                "executeStartDateHs": _to_date_str(row.get("EXECUTE_START_DATEHS")),
                "recordDateSh": _to_date_str(row.get("RECORD_DATE_SH")),            }
        pages = int((payload.get("result") or {}).get("pages") or 0)
        if pages and page >= pages:
            break
        page += 1
    return out


def fetch_stock_quote_map(stock_codes: List[str]) -> Dict[str, float]:
    """东财实时正股价主源（push2 ulist 批量）：返回 {stockCode6: price}，失败留空由下层兜底。"""
    codes = sorted(set(c for c in stock_codes if c))
    out: Dict[str, float] = {}
    for start in range(0, len(codes), 60):
        batch = codes[start:start + 60]
        secids = ",".join(
            f"{'1' if code.startswith(('6', '9')) else '0'}.{code}" for code in batch
        )
        params = {"secids": secids, "fields": "f2,f12", "fltt": "2"}
        for _ in range(2):
            try:
                payload = requests.get(EASTMONEY_QUOTE_URL, params=params, timeout=REQUEST_TIMEOUT).json()
            except Exception:
                continue
            diff = (payload.get("data") or {}).get("diff") or []
            for item in diff:
                code = _to_code6(item.get("f12"))
                price = _to_float(item.get("f2"))
                if code and price and price > 0:
                    out[code] = price
            break
    return out


def fetch_stock_quote_map_tencent(stock_codes: List[str]) -> Dict[str, float]:
    """腾讯行情正股价兜底（qt.gtimg.cn 批量）：push2 空/断连时补缺。"""
    codes = sorted(set(c for c in stock_codes if c))
    out: Dict[str, float] = {}
    for start in range(0, len(codes), 60):
        batch = codes[start:start + 60]
        symbols = ",".join(
            f"{'sh' if code.startswith(('6', '9')) else 'sz'}{code}" for code in batch
        )
        try:
            resp = requests.get(f"https://qt.gtimg.cn/q={symbols}", timeout=REQUEST_TIMEOUT)
            resp.raise_for_status()
            text = resp.content.decode("gbk", errors="replace")
        except Exception:
            continue
        for line in text.splitlines():
            if "=" not in line or "~" not in line:
                continue
            fields = line.split("~")
            if len(fields) < 4:
                continue
            code = _to_code6(fields[2])
            price = _to_float(fields[3])
            if code and price and price > 0:
                out[code] = price
    return out


# ---------- 强赎事件（集思录强赎列表） ----------


def _parse_jsl_force_redeem_text(text: str) -> Dict[str, Optional[str]]:
    """force_redeem 文本抽 最后交易日/最后转股日(≈赎回登记日)/赎回价。"""
    out: Dict[str, Optional[str]] = {"lastTradeDate": None, "lastConvertDate": None, "redeemPrice": None}
    for key, pattern in (
        ("lastTradeDate", r"最后交易日\s*(\d{4})年(\d{1,2})月(\d{1,2})日"),
        ("lastConvertDate", r"最后转股日\s*(\d{4})年(\d{1,2})月(\d{1,2})日"),
    ):
        m = re.search(pattern, text)
        if m:
            out[key] = f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    m = re.search(r"赎回价\s*(\d+(?:\.\d+)?)", text)
    if m:
        out["redeemPrice"] = m.group(1)
    return out


def strip_html(text: str) -> str:
    return re.sub(r"<[^>]+>", "", text or "").strip()


def fetch_redeem_events() -> Dict[str, Dict[str, Any]]:
    """集思录强赎列表：活跃强赎券的登记日/最后交易日/强赎价/状态。"""
    try:
        resp = requests.post(
            JSL_REDEEM_URL,
            params={"___jsl": "LST___t=1653394005966"},
            json={"rp": "200"},
            headers=_JSL_HEADERS,
            timeout=REQUEST_TIMEOUT,
        )
        rows = (resp.json() or {}).get("rows") or []
    except Exception:
        return {}
    out: Dict[str, Dict[str, Any]] = {}
    for item in rows:
        cell = item.get("cell") or {}
        code = _to_code6(cell.get("bond_id"))
        if not code:
            continue
        parsed = _parse_jsl_force_redeem_text(str(cell.get("force_redeem") or ""))
        out[code] = {
            "redeemFlag": str(cell.get("redeem_flag") or "").strip() or None,
            "redeemStatus": strip_html(str(cell.get("redeem_count") or "")) or strip_html(str(cell.get("redeem_icon") or "")),
            "lastTradeDate": parsed["lastTradeDate"] or _to_date_str(cell.get("delist_dt")),
            "lastConvertDate": parsed["lastConvertDate"],
            "redeemPrice": _to_float(parsed["redeemPrice"]) or _to_float(cell.get("real_force_redeem_price")),
            "clause": str(cell.get("redeem_tc") or "").strip() or None,
            "triggerRatio": _to_float(str(cell.get("redeem_price_ratio") or "").replace("%", "")),
            "triggerPrice": _to_float(cell.get("force_redeem_price")),
            "convertPrice": _to_float(cell.get("convert_price")),
            "maturityDate": _to_date_str(cell.get("maturity_dt")),
            "satisfiedCount": str(cell.get("redeem_count") or "").strip() or None,
        }
    return out


# ---------- 东财行情中心可转债比价表（剩余规模，实时） ----------

EM_CB_BOARD_HOSTS = ("16", "82", "7", "1")
EM_CB_BOARD_URL_TMPL = "https://{host}.push2.eastmoney.com/api/qt/clist/get"
EM_CB_BOARD_FS = "b:MK0354"
EM_CB_BOARD_UT = "bd1d9ddb04089700cf9c27f6f7426281"
EM_CB_BOARD_FIELDS = "f12,f14,f2,f3,f38"
EM_CB_BOARD_PAGE_SIZE = 100
_EM_BOARD_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/101.0.4951.67 Safari/537.36",
    "Referer": "https://quote.eastmoney.com/",
}


def _to_yi_from_zhang(value: Any) -> Optional[float]:
    """剩余可转债张数（面值 100 元）→ 剩余规模（亿元）。"""
    zhang = _to_float(value)
    if zhang is None or zhang <= 0:
        return None
    return round(zhang * 100.0 / 100000000.0, 4)


def _fetch_board_page(page: int) -> tuple[List[Dict[str, Any]], Optional[int]]:
    """单页拉取；逐个东财 push2 主机尝试（单主机被限流时自动换主机）。"""
    params = {
        "pn": str(page), "pz": str(EM_CB_BOARD_PAGE_SIZE), "po": "1", "np": "1",
        "ut": EM_CB_BOARD_UT, "fltt": "2", "invt": "2", "fid": "f243",
        "fs": EM_CB_BOARD_FS, "fields": EM_CB_BOARD_FIELDS,
    }
    for host in EM_CB_BOARD_HOSTS:
        try:
            payload = requests.get(
                EM_CB_BOARD_URL_TMPL.format(host=host), params=params,
                headers=_EM_BOARD_HEADERS, timeout=REQUEST_TIMEOUT,
            ).json()
        except Exception:
            continue
        data = payload.get("data") or {}
        rows = data.get("diff") or []
        if rows:
            return rows, data.get("total")
    return [], None


def fetch_em_cb_board_map() -> Dict[str, Dict[str, Any]]:
    """东财行情中心「可转债比价表」（b:MK0354）：全市场剩余规模 f38（张数）。
    行情接口实时更新，无需 cookie，分页拉全（每页 100），单主机被限流时自动换主机。"""
    out: Dict[str, Dict[str, Any]] = {}
    page = 1
    while page <= 20:
        rows, total = _fetch_board_page(page)
        if not rows:
            break
        for item in rows:
            code = _to_code6(item.get("f12"))
            if not code:
                continue
            out[code] = {
                "remainingSizeYi": _to_yi_from_zhang(item.get("f38")),
                "boardPrice": _to_float(item.get("f2")),
                "boardChangePercent": _to_float(item.get("f3")),
            }
        if total and len(out) >= int(total):
            break
        page += 1
    return out

JSL_REDEEM_API_URL = "https://www.jisilu.cn/webapi/cb/redeem/"
TENCENT_QUOTE_URL = "https://qt.gtimg.cn/q="


def fetch_jsl_redeem_map() -> Dict[str, Dict[str, Any]]:
    """集思录赎回列表（GET webapi，免 cookie，全市场）：剩余规模 curr_iss_amt/强赎日 redeem_dt。
    与抢权配售插件同源做法（简单 GET + UA/Referer），作为东财比价表被限流时的兜底源。"""
    try:
        response = requests.get(
            JSL_REDEEM_API_URL,
            params={"history": 0},
            headers={
                "User-Agent": "Mozilla/5.0",
                "Referer": "https://www.jisilu.cn/web/data/cb/",
                "Accept": "application/json,text/plain,*/*",
            },
            timeout=REQUEST_TIMEOUT,
        )
        payload = response.json()
    except Exception:
        return {}
    rows = payload.get("data") or payload.get("rows") or []
    out: Dict[str, Dict[str, Any]] = {}
    for item in rows:
        if not isinstance(item, dict):
            continue
        code = _to_code6(item.get("bond_id"))
        if not code:
            continue
        out[code] = {
            "remainingSizeYi": _to_float(item.get("curr_iss_amt")),
            "issueSizeYi": _to_float(item.get("orig_iss_amt")),
            "yearLeftJsl": _to_float(item.get("year_left")),
            "redeemDateJsl": _to_date_str(item.get("redeem_dt")),
            "delistDateJsl": _to_date_str(item.get("delist_dt")),
        }
    return out


def fetch_stock_market_value_map(stock_codes: List[str]) -> Dict[str, float]:
    """正股总市值（亿元）：腾讯行情第 45 字段（总市值），无需 cookie、无限流。"""
    codes = sorted(set(code for code in stock_codes if code))
    out: Dict[str, float] = {}
    for start in range(0, len(codes), 60):
        batch = codes[start:start + 60]
        symbols = []
        for code in batch:
            if code.startswith("6"):
                symbols.append(f"sh{code}")
            elif code.startswith(("0", "3")):
                symbols.append(f"sz{code}")
            elif code.startswith(("4", "8")):
                symbols.append(f"bj{code}")
        if not symbols:
            continue
        try:
            resp = requests.get(TENCENT_QUOTE_URL + ",".join(symbols), timeout=REQUEST_TIMEOUT)
            text = resp.content.decode("gbk", errors="ignore")
        except Exception:
            continue
        for line in text.splitlines():
            if "=" not in line:
                continue
            parts = line.split("=", 1)[1].strip().rstrip(";").strip('"').split("~")
            if len(parts) < 46:
                continue
            code = _to_code6(parts[2])
            value = _to_float(parts[44])
            if code and value:
                out[code] = value
    return out


# ---------- 正股资产负债表（最新报告期） ----------


# 金融行业（银行/保险/证券等）资产负债表结构与普通企业不可比，现金催权口径不适用
FINANCIAL_ORG_TYPES = ("银行", "保险", "证券", "信托", "期货", "金融", "非银金融")


def _to_em_stock_symbol(stock_code: str) -> Optional[str]:
    code = _to_code6(stock_code)
    if not code:
        return None
    if code.startswith("6"):
        return f"SH{code}"
    if code.startswith(("0", "3")):
        return f"SZ{code}"
    if code.startswith(("4", "8")):
        return f"BJ{code}"
    return None


def _fetch_balance_sheet_latest(stock_code: str) -> Optional[Dict[str, Any]]:
    """东财 F10 最新报告期资产负债表单行（3 个请求，不用 akshare 的全历史翻页）。"""
    symbol = _to_em_stock_symbol(stock_code)
    if not symbol:
        return None
    try:
        index_html = requests.get(
            EM_F10_INDEX_URL, params={"type": "web", "code": symbol.lower()}, timeout=REQUEST_TIMEOUT
        ).text
    except Exception:
        return None
    matched = re.search(r'id="hidctype"[^>]*value="([^"]+)"', index_html)
    if not matched:
        return None
    company_type = matched.group(1)
    try:
        dates_payload = requests.get(
            EM_F10_DATES_URL,
            params={"companyType": company_type, "reportDateType": "0", "code": symbol},
            timeout=REQUEST_TIMEOUT,
        ).json()
    except Exception:
        return None
    dates = [str(row.get("REPORT_DATE")) for row in (dates_payload.get("data") or []) if row.get("REPORT_DATE")]
    if not dates:
        return None
    latest = max(dates)
    try:
        balance_payload = requests.get(
            EM_F10_BALANCE_URL,
            params={
                "companyType": company_type, "reportDateType": "0", "reportType": "1",
                "dates": latest, "code": symbol,
            },
            timeout=REQUEST_TIMEOUT,
        ).json()
    except Exception:
        return None
    rows = balance_payload.get("data") or []
    return rows[0] if rows else None


def _sum_positive_fields(record: Dict[str, Any], fields) -> Optional[float]:
    values = [_to_float(record.get(field)) for field in fields]
    values = [value for value in values if value is not None and value > 0]
    return float(sum(values)) if values else None


def _extract_financial_metrics(record: Dict[str, Any]) -> Dict[str, Any]:
    """资产负债表单行 → 催权人口径（用户裁定 2026-12-15），金额统一亿元：
    总现金 = 货币资金 + 流动/非流动金融资产（不含应收款项融资）；
    偿债现金 = 总现金 − 应付职工薪酬 − max(应付账款 − 应收账款, 0)；
    清偿后现金 = 偿债现金 − 有息负债（含一年内到期非流动负债、永续债/优先股）。"""
    assets = _to_float(record.get("TOTAL_ASSETS"))
    liabilities = _to_float(record.get("TOTAL_LIABILITIES"))
    debt_ratio = None
    if assets and liabilities is not None and assets > 0:
        debt_ratio = round(liabilities / assets * 100.0, 2)
    total_cash = _sum_positive_fields(record, BROAD_CASH_FIELDS)
    interest_debt = _sum_positive_fields(record, INTEREST_BEARING_DEBT_FIELDS)
    staff_salary = _to_float(record.get("STAFF_SALARY_PAYABLE"))
    accounts_payable = _to_float(record.get("ACCOUNTS_PAYABLE"))
    accounts_receivable = _to_float(record.get("ACCOUNTS_RECE"))

    def to_yi(value: Optional[float]) -> Optional[float]:
        return round(value / 100000000.0, 4) if value is not None else None

    repay_cash = None
    if total_cash is not None:
        payable_net = 0.0
        if accounts_payable is not None:
            payable_net = max(accounts_payable - (accounts_receivable or 0.0), 0.0)
        repay_cash = total_cash - (staff_salary or 0.0) - payable_net
    net_cash_after_debt = None
    if repay_cash is not None and interest_debt is not None:
        net_cash_after_debt = repay_cash - interest_debt
    return {
        "stockDebtRatio": debt_ratio,
        "stockBroadCashYi": to_yi(total_cash),
        "stockRepayCashYi": to_yi(repay_cash),
        "stockNetCashAfterDebtYi": to_yi(net_cash_after_debt),
        "stockInterestBearingDebtYi": to_yi(interest_debt),
        "stockStaffSalaryPayableYi": to_yi(staff_salary),
        "stockAccountsPayableYi": to_yi(accounts_payable),
        "stockAccountsReceivableYi": to_yi(accounts_receivable),
        "financialReportDate": (str(record.get("REPORT_DATE") or "")[:10] or None),
        "orgType": (str(record.get("ORG_TYPE") or "").strip() or None),
    }

_FINANCIAL_SCHEMA = "credit_v3"

def fetch_stock_financial_metrics(
    stock_codes: List[str],
    cache: Dict[str, Any],
    ttl_s: int = 86400,
    max_fetch: int = 60,
    workers: int = 8,
) -> tuple[Dict[str, Dict[str, Any]], Dict[str, int]]:
    """正股最新报告期财务指标；默认 24h 缓存 + 每轮限量，不拖慢 60s 刷新。"""
    now_ts = time.time()
    # 口径变更时使旧缓存失效（否则新字段全为 None）
    if cache.get("financial_schema") != _FINANCIAL_SCHEMA:
        cache["financial"] = {}
        cache["financial_schema"] = _FINANCIAL_SCHEMA
    store = cache.setdefault("financial", {})
    result: Dict[str, Dict[str, Any]] = {}
    pending: List[str] = []
    for code in sorted(set(code for code in stock_codes if code)):
        entry = store.get(code) or {}
        if entry and (now_ts - float(entry.get("fetchedAtTs") or 0)) < ttl_s:
            result[code] = entry.get("metrics") or {}
        else:
            pending.append(code)
    fetched = 0
    if pending:
        batch = pending[:max(0, int(max_fetch))]
        with ThreadPoolExecutor(max_workers=max(1, min(int(workers), len(batch)))) as executor:
            for code, record in zip(batch, executor.map(_fetch_balance_sheet_latest, batch)):
                if not record:
                    continue
                metrics_row = _extract_financial_metrics(record)
                result[code] = metrics_row
                store[code] = {"metrics": metrics_row, "fetchedAtTs": now_ts}
                fetched += 1
    stats = {
        "requested": len(pending),
        "fetched": fetched,
        "cached": len(result) - fetched,
        "pending": max(0, len(pending) - fetched),
    }
    return result, stats


# ---------- 正股历史（共享库 + 缺券增量补） ----------


def load_sigma_map(stock_codes: List[str], lookback: int = 250, min_obs: int = 120) -> Dict[str, Dict[str, Any]]:
    """从共享正股历史库算 σ；样本不足的记 n_vol=0（估值层 fail-closed）。"""
    out: Dict[str, Dict[str, Any]] = {}
    for code in sorted(set(c for c in stock_codes if c)):
        try:
            bars = price_db.load_recent_bars(code, min_rows=lookback + 2)
        except Exception:
            bars = []
        sigma, n_vol = metrics.hist_sigma_from_bars(bars, lookback=lookback, min_obs=min_obs)
        out[code] = {"sigma": sigma, "nVol": n_vol}
    return out


def _to_tx_symbol(stock_code: str) -> str:
    code = str(stock_code).zfill(6)
    return f"sh{code}" if code.startswith(("6", "9")) else f"sz{code}"


def _fetch_stock_hfq_rows(symbol: str, start_date: str, end_date: str) -> List[Dict[str, Any]]:
    """akshare 后复权日线三源兜底（照 convertible_bond 同名逻辑自包含实现）。"""
    attempts = (
        lambda: ak.stock_zh_a_daily(symbol=_to_tx_symbol(symbol), start_date=start_date,
                                    end_date=end_date, adjust="hfq"),
        lambda: ak.stock_zh_a_hist_tx(symbol=_to_tx_symbol(symbol), start_date=start_date,
                                      end_date=end_date, adjust="hfq"),
        lambda: ak.stock_zh_a_hist(symbol=str(symbol), period="daily", start_date=start_date,
                                   end_date=end_date, adjust="hfq"),
    )
    for fetch in attempts:
        try:
            frame = fetch()
        except Exception:
            continue
        if frame is None or frame.empty:
            continue
        rows: List[Dict[str, Any]] = []
        for record in frame.to_dict("records"):
            trade_date = str(record.get("date") or record.get("trade_date") or "")[:10]
            close = _to_float(record.get("close"))
            if not trade_date or close is None:
                continue
            rows.append({
                "date": trade_date,
                "close": close,
                "high": _to_float(record.get("high")),
                "low": _to_float(record.get("low")),
                "amount": _to_float(record.get("amount")),
            })
        if rows:
            return rows
    return []


def sync_missing_stock_history(stock_codes: List[str], min_rows: int = 130) -> Dict[str, int]:
    """缺历史的正股增量补入共享库（自动更新）；已够样本的不动。"""
    targets = []
    for code in sorted(set(c for c in stock_codes if c)):
        try:
            bars = price_db.load_recent_bars(code, min_rows=min_rows)
        except Exception:
            bars = []
        if len(bars) < min_rows:
            targets.append(code)
    if not targets:
        return {"requested": 0, "syncedSymbols": 0, "writtenRows": 0}
    end_date = datetime.now().strftime("%Y%m%d")
    start_date = (datetime.now() - timedelta(days=HISTORY_LOOKBACK_DAYS)).strftime("%Y%m%d")
    synced, written = 0, 0
    with ThreadPoolExecutor(max_workers=min(MAX_HISTORY_SYNC_WORKERS, len(targets))) as executor:
        future_map = {
            executor.submit(_fetch_stock_hfq_rows, code, start_date, end_date): code
            for code in targets
        }
        for future in as_completed(future_map):
            try:
                rows = future.result()
            except Exception:
                rows = []
            if rows:
                written += int(price_db.upsert_price_rows(future_map[future], rows, "akshare_hfq_zl") or 0)
                synced += 1
    return {"requested": len(targets), "syncedSymbols": synced, "writtenRows": written}


# ---------- 交易日历 ----------


def load_trade_calendar() -> List[str]:
    """沪深交易日历（升序 YYYY-MM-DD）；抓取失败返回空列表由策略层降级。"""
    try:
        df = ak.tool_trade_date_hist_sina()
        dates = sorted({str(d)[:10] for d in df["trade_date"].tolist()})
        return dates
    except Exception:
        return []
