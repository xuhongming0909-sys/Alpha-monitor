# AI-SUMMARY: zl 折价数据标准化：MC 理论价快照转 Bus 记录
# 对应 INDEX.md §9.3 文件摘要索引

"""zl_discount 标准化器（照 convertible_bond/normalizer.py 形态）。"""

from __future__ import annotations

from shared.bus.market_record import create_market_record
from shared.time.shanghai_time import now_iso

_METRICS_FIELDS = (
    "price", "changePercent", "turnoverAmountYi", "stockPrice", "convertPrice",
    "convertValue", "premiumRate", "theoryPrice", "theoryStderr", "discountScore",
    "sigma", "nVol", "remainingYears", "remainingDays", "maturityRedeemPrice",
    "callTrigger", "putTrigger", "couponRate", "rating", "isSt", "redeemActive",
    "redeemRecordDate", "redeemNoticeDate", "invalidReason",
)


def normalize_zl_discount_snapshot(payload: dict) -> list[dict]:
    """把 zl_discount 快照转换成总线记录（每券一条）。"""

    if not payload or payload.get("success") is False:
        return [
            create_market_record(
                plugin="zl_discount",
                market="CN",
                symbol="*",
                name="zl_discount快照",
                event_type="zl_discount_snapshot",
                quote_time=now_iso(),
                metrics={},
                raw={"error": payload.get("error") if isinstance(payload, dict) else "unknown"},
                status="error",
                source=(payload or {}).get("source") if isinstance(payload, dict) else None,
                message=(payload or {}).get("error", "zl_discount抓取失败") if isinstance(payload, dict) else "zl_discount抓取失败",
            )
        ]

    rows = []
    for item in payload.get("data", []) or []:
        metrics = {key: item.get(key) for key in _METRICS_FIELDS}
        rows.append(
            create_market_record(
                plugin="zl_discount",
                market="CN",
                symbol=str(item.get("code") or ""),
                name=str(item.get("bondName") or ""),
                event_type="zl_discount_snapshot",
                quote_time=str(payload.get("updateTime") or now_iso()),
                metrics=metrics,
                raw=dict(item),
                status="ok",
                currency="CNY",
                source=str(payload.get("source") or ""),
                date=str(payload.get("tradeDate") or ""),
                tags=["zl_discount"],
            )
        )
    return rows
