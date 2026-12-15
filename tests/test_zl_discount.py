# AI-SUMMARY: zl 折价测试：评分/排名/强赎窗/调仓计划/格子预算/MC 估值
# 对应 INDEX.md §9.8 测试索引

"""zl_discount 单元测试（照 tests/test_lof_service.py 形态）。"""

import sys
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def _weekday_calendar(start: date, end: date):
    days = []
    d = start
    while d <= end:
        if d.weekday() < 5:
            days.append(d)
        d = date.fromordinal(d.toordinal() + 1)
    return days


class TestDiscountScoreAndRank(unittest.TestCase):
    def test_score_is_theory_over_price_minus_one(self):
        from strategy.zl_discount.service import discount_score
        self.assertAlmostEqual(discount_score({"discountScore": 0.25}), 0.25)
        self.assertIsNone(discount_score({"discountScore": None}))
        self.assertIsNone(discount_score({}))

    def test_rank_all_orders_desc_and_ties_by_code(self):
        from strategy.zl_discount.service import rank_all
        rows = [
            {"code": "110002", "discountScore": 0.1, "price": 100},
            {"code": "110001", "discountScore": 0.1, "price": 100},
            {"code": "110003", "discountScore": 0.3, "price": 100},
            {"code": "110004", "discountScore": None, "price": 100},
        ]
        ranked = rank_all(rows)
        self.assertEqual([x["symbol"] for x in ranked], ["110003", "110001", "110002"])


class TestRedeemTimeline(unittest.TestCase):
    def test_exit_anchor_minus_10_calendar_and_minus_5_trading(self):
        from strategy.zl_discount.service import redeem_timeline
        # 锚=最后交易日（退出口径 2026-12-15）：锚 2024-06-06 → 禁买 05-27、卖出 05-30
        calendar = _weekday_calendar(date(2024, 5, 20), date(2024, 6, 10))
        tl = redeem_timeline(date(2024, 6, 6), date(2024, 6, 1), calendar)
        self.assertEqual(tl["buyBanFrom"], "2024-05-27")
        self.assertEqual(tl["sellFrom"], "2024-05-30")
        self.assertEqual(tl["anchorSrc"], "exit_anchor")

    def test_maturity_anchor_gives_same_windows(self):
        from strategy.zl_discount.service import redeem_timeline
        calendar = _weekday_calendar(date(2024, 5, 20), date(2024, 6, 10))
        tl = redeem_timeline(date(2024, 6, 6), date(2024, 6, 1), calendar)
        self.assertEqual(tl["anchorDate"], "2024-06-06")

    def test_no_anchor_gives_empty_timeline(self):
        from strategy.zl_discount.service import redeem_timeline
        tl = redeem_timeline(None, date(2024, 6, 1), [])
        self.assertIsNone(tl["buyBanFrom"])
        self.assertIsNone(tl["sellFrom"])


class TestCalendarRules(unittest.TestCase):
    def test_trading_days_until_counts_calendar(self):
        from strategy.zl_discount.service import trading_days_until
        calendar = _weekday_calendar(date(2026, 12, 1), date(2026, 12, 31))
        # 2026-12-15（周二）到 2026-12-31 共 12 个交易日
        self.assertEqual(trading_days_until(date(2026, 12, 31), date(2026, 12, 15), calendar), 12)

    def test_trading_days_until_extrapolates_beyond_calendar(self):
        from strategy.zl_discount.service import trading_days_until
        calendar = _weekday_calendar(date(2026, 12, 1), date(2026, 12, 31))
        # 日历只到 2026-12-31，目标 2027-07-28 应远大于 25
        self.assertGreater(trading_days_until(date(2027, 7, 28), date(2026, 12, 15), calendar), 25)

    def test_is_rebalance_day_monthly_last_trading_day(self):
        from strategy.zl_discount.service import is_rebalance_day
        calendar = _weekday_calendar(date(2026, 12, 1), date(2026, 12, 31))
        self.assertTrue(is_rebalance_day(date(2026, 12, 31), calendar, "monthly"))
        self.assertFalse(is_rebalance_day(date(2026, 12, 30), calendar, "monthly"))


class TestBuyQueueSizing(unittest.TestCase):
    def test_grid_budget_rolls_leftover_and_rounds_lot(self):
        from strategy.zl_discount.service import _size_buy_queue
        qty, skipped = _size_buy_queue(
            ["110001", "110002"], [], {"110001": 100.0, "110002": 100.0},
            deploy=20000.0, reserve=500.0, max_single_ratio=1.0)
        self.assertEqual(qty, {"110001": 90, "110002": 100})
        self.assertEqual(skipped, [])

    def test_single_name_cap_limits_budget(self):
        from strategy.zl_discount.service import _size_buy_queue
        qty, skipped = _size_buy_queue(
            ["110001"], [], {"110001": 100.0},
            deploy=20000.0, reserve=0.0, max_single_ratio=0.5)
        # 50% 帽 = 10000 元 → 100 张；若无帽会买 200 张
        self.assertEqual(qty, {"110001": 100})

    def test_expensive_bond_skipped_with_fallback_refill(self):
        from strategy.zl_discount.service import _size_buy_queue
        qty, skipped = _size_buy_queue(
            ["110001"], ["110003"], {"110001": 99999.0, "110003": 100.0},
            deploy=20000.0, reserve=500.0, max_single_ratio=1.0)
        self.assertIn("110001", skipped)
        self.assertIn("110003", qty)


class TestRebalancePlan(unittest.TestCase):
    def _ranked(self):
        return [
            {"symbol": f"11000{i}", "score": 0.4 - i * 0.05, "price": 100.0}
            for i in range(1, 8)
        ]

    def test_bootstrap_fills_without_top3_gate(self):
        from strategy.zl_discount.service import build_rebalance_plan
        cfg = {"target_num": 3, "top_k_replace": 3, "reserve_cash": 0,
               "max_single_name_ratio": 1.0, "freq": "monthly", "reserve_num": 2}
        calendar = _weekday_calendar(date(2026, 12, 1), date(2026, 12, 31))
        plan = build_rebalance_plan(self._ranked(), {}, 30000.0, date(2026, 12, 15), calendar, cfg)
        self.assertEqual(plan["buy"], ["110001", "110002", "110003"])
        self.assertFalse(plan["isRebalanceDay"])

    def test_replace_only_on_rebalance_day_with_strict_top3_bar(self):
        from strategy.zl_discount.service import build_rebalance_plan
        cfg = {"target_num": 3, "top_k_replace": 3, "reserve_cash": 0,
               "max_single_name_ratio": 1.0, "freq": "monthly", "reserve_num": 2}
        calendar = _weekday_calendar(date(2026, 12, 1), date(2026, 12, 31))
        held = {"110004": 10, "110005": 10, "110006": 10}
        plan = build_rebalance_plan(self._ranked(), held, 0.0, date(2026, 12, 31), calendar, cfg)
        self.assertTrue(plan["isRebalanceDay"])
        # 逐个过门槛：110001/02/03 都严格优于当前第 3 深折价 → 依次换出折价最低者
        self.assertEqual(plan["sell"], ["110006", "110005", "110004"])
        self.assertEqual(plan["buy"], ["110001", "110002", "110003"])
        # 非调仓日不动
        plan2 = build_rebalance_plan(self._ranked(), held, 0.0, date(2026, 12, 15), calendar, cfg)
        self.assertEqual(plan2["sell"], [])
        self.assertEqual(plan2["buy"], [])

    def test_replace_bar_rejects_weak_candidate(self):
        from strategy.zl_discount.service import build_rebalance_plan
        cfg = {"target_num": 3, "top_k_replace": 3, "reserve_cash": 0,
               "max_single_name_ratio": 1.0, "freq": "monthly", "reserve_num": 2}
        calendar = _weekday_calendar(date(2026, 12, 1), date(2026, 12, 31))
        # 持仓全部 0.3+，候选最高 0.25 → 不过门槛，零替换
        ranked = [{"symbol": f"12000{i}", "score": 0.25 - i * 0.05, "price": 100.0} for i in range(1, 4)]
        held = {"120009": 10, "120010": 10, "120011": 10}
        for s, sc in (("120009", 0.5), ("120010", 0.4), ("120011", 0.3)):
            ranked.append({"symbol": s, "score": sc, "price": 100.0})
        plan = build_rebalance_plan(ranked, held, 0.0, date(2026, 12, 31), calendar, cfg)
        self.assertEqual(plan["sell"], [])
        self.assertEqual(plan["buy"], [])

    def test_forced_sell_always_appears_and_funds_buys(self):
        from strategy.zl_discount.service import build_rebalance_plan
        cfg = {"target_num": 3, "top_k_replace": 3, "reserve_cash": 0,
               "max_single_name_ratio": 1.0, "freq": "monthly", "reserve_num": 2}
        calendar = _weekday_calendar(date(2026, 12, 1), date(2026, 12, 31))
        held = {"110004": 10, "110005": 10, "110006": 10}
        plan = build_rebalance_plan(self._ranked(), held, 0.0, date(2026, 12, 15), calendar, cfg,
                                    forced_sell=["110006"])
        self.assertEqual(plan["sell"], ["110006"])
        self.assertIn("110001", plan["buy"])

    def test_eligible_codes_filters_buy_pool(self):
        from strategy.zl_discount.service import build_rebalance_plan
        cfg = {"target_num": 2, "top_k_replace": 3, "reserve_cash": 0,
               "max_single_name_ratio": 1.0, "freq": "monthly", "reserve_num": 2}
        calendar = _weekday_calendar(date(2026, 12, 1), date(2026, 12, 15))
        plan = build_rebalance_plan(self._ranked(), {}, 20000.0, date(2026, 12, 15), calendar, cfg,
                                    eligible_codes={"110002", "110003"})
        self.assertEqual(plan["buy"], ["110002", "110003"])


class TestBuyable(unittest.TestCase):
    def _row(self, **over):
        row = {"code": "110001", "discountScore": 0.2, "redeemActive": False,
               "maturityDate": "2030-01-01", "isSt": False, "transferStartDate": "2020-01-01"}
        row.update(over)
        return row

    def test_ok_when_all_conditions_pass(self):
        from strategy.zl_discount.service import evaluate_buyable
        ok, reason = evaluate_buyable(self._row(), {}, date(2026, 12, 15), [],
                                      {"min_remaining_days": 25, "min_avg_turnover_wan": 20}, 100.0)
        self.assertTrue(ok)
        self.assertEqual(reason, "OK")

    def test_redeem_ban_and_sell_window_block(self):
        from strategy.zl_discount.service import evaluate_buyable
        cfg = {"min_remaining_days": 25, "min_avg_turnover_wan": 20}
        row = self._row(redeemActive=True)
        ok, reason = evaluate_buyable(row, {"buyBanFrom": "2026-12-10", "sellFrom": "2026-12-14"},
                                      date(2026, 12, 15), [], cfg, 100.0)
        self.assertFalse(ok)
        self.assertEqual(reason, "REDEEM_SELL_WINDOW")
        ok, reason = evaluate_buyable(row, {"buyBanFrom": "2026-12-10", "sellFrom": "2026-12-20"},
                                      date(2026, 12, 15), [], cfg, 100.0)
        self.assertEqual(reason, "REDEEM_BAN")

    def test_maturity_st_and_liquidity_block(self):
        from strategy.zl_discount.service import evaluate_buyable
        cfg = {"min_remaining_days": 25, "min_avg_turnover_wan": 20}
        _, reason = evaluate_buyable(self._row(maturityDate="2026-12-20"), {}, date(2026, 12, 15), [], cfg, 100.0)
        self.assertEqual(reason, "MATURITY_NEAR")
        _, reason = evaluate_buyable(self._row(isSt=True), {}, date(2026, 12, 15), [], cfg, 100.0)
        self.assertEqual(reason, "ST")
        _, reason = evaluate_buyable(self._row(), {}, date(2026, 12, 15), [], cfg, None)
        self.assertEqual(reason, "LIQUIDITY")

    def test_missing_theory_blocks(self):
        from strategy.zl_discount.service import evaluate_buyable
        cfg = {"min_remaining_days": 25, "min_avg_turnover_wan": 20}
        _, reason = evaluate_buyable(self._row(discountScore=None, invalidReason="VOL_SAMPLE"),
                                     {}, date(2026, 12, 15), [], cfg, 100.0)
        self.assertEqual(reason, "VOL_SAMPLE")


class TestMetrics(unittest.TestCase):
    def test_parse_maturity_redeem_price_variants(self):
        from data_fetch.zl_discount.metrics import parse_maturity_redeem_price
        self.assertEqual(parse_maturity_redeem_price("到期赎回价格：115（含最后一期利息）"), 115.0)
        self.assertEqual(parse_maturity_redeem_price("以票面面值的105%(含最后一期利息)赎回"), 105.0)

    def test_parse_call_terms_from_clause(self):
        from data_fetch.zl_discount.metrics import parse_call_terms
        clause = "如果公司A股股票连续三十个交易日中至少有十五个交易日的收盘价格不低于当期转股价格的130%(含130%)"
        terms = parse_call_terms(clause, None, 10.0)
        self.assertEqual(terms["window"], 30)
        self.assertEqual(terms["days"], 15)
        self.assertAlmostEqual(terms["trigger"], 1.3)

    def test_parse_put_terms_from_clause(self):
        from data_fetch.zl_discount.metrics import parse_put_terms
        clause = "最后两个计息年度，连续三十个交易日中至少十五个交易日的收盘价低于当期转股价格的70%时回售"
        terms = parse_put_terms(clause, None, 10.0)
        self.assertEqual(terms["n_days"], 30)
        self.assertAlmostEqual(terms["trigger"], 0.7)
        self.assertEqual(terms["put_window_years"], 2)

    def test_discount_score_fail_closed(self):
        from data_fetch.zl_discount.metrics import discount_score
        self.assertAlmostEqual(discount_score(110.0, 100.0), 0.1)
        self.assertIsNone(discount_score(None, 100.0))
        self.assertIsNone(discount_score(110.0, 0))

    def test_value_bond_deterministic_and_positive(self):
        from data_fetch.zl_discount.metrics import value_bond
        terms = {
            "code": "110001",
            "maturity_date": "2030-06-01",
            "maturity_redeem": 110.0,
            "coupon_rate": 0.02,
            "convert_price": 10.0,
            "transfer_start_date": "2020-09-01",
            "listing_date": "2020-08-01",
            "call": {"window": 30, "days": 15, "trigger": 1.3, "price_mode": "accrued"},
            "put": {"n_days": 30, "trigger": 0.7, "price_mode": "accrued", "put_window_years": 2},
        }
        r1 = value_bond(terms, date(2026, 12, 15), 105.0, 12.0, 0.35, n_paths=200)
        r2 = value_bond(terms, date(2026, 12, 15), 105.0, 12.0, 0.35, n_paths=200)
        self.assertIsNone(r1["invalid_reason"])
        self.assertGreater(r1["theory"], 0)
        self.assertEqual(r1["theory"], r2["theory"])

    def test_value_bond_fail_closed_on_missing_sigma(self):
        from data_fetch.zl_discount.metrics import value_bond
        terms = {"code": "110001", "maturity_date": "2030-06-01", "maturity_redeem": 110.0,
                 "coupon_rate": 0.02, "convert_price": 10.0}
        r = value_bond(terms, date(2026, 12, 15), 105.0, 12.0, None)
        self.assertIsNone(r["theory"])
        self.assertEqual(r["invalid_reason"], "VOL_SAMPLE")


class TestFetchLock(unittest.TestCase):
    def test_second_acquire_rejected_while_first_held(self):
        from data_fetch.zl_discount import fetcher
        if fetcher.fcntl is None:
            self.skipTest("fcntl unavailable (Windows)")
        first = fetcher._acquire_fetch_lock()
        self.assertIsNotNone(first)
        try:
            self.assertIsNone(fetcher._acquire_fetch_lock())
        finally:
            fetcher._release_fetch_lock(first)
        again = fetcher._acquire_fetch_lock()
        self.assertIsNotNone(again)
        fetcher._release_fetch_lock(again)


class TestExitStatusRule(unittest.TestCase):
    def test_redeem_wins_over_near_maturity(self):
        from strategy.zl_discount.service import _exit_status
        status, missing = _exit_status(
            {"redeemActive": True, "redeemLastTradeDate": "2026-12-17"},
            {"anchorDate": "2026-12-17"}, True, date(2026, 12, 23))
        self.assertEqual(status, "强赎（最后交易日 2026-12-17）")
        self.assertFalse(missing)

    def test_redeem_without_last_trade_is_flagged(self):
        from strategy.zl_discount.service import _exit_status
        status, missing = _exit_status({"redeemActive": True}, {}, False, None)
        self.assertEqual(status, "强赎（最后交易日 --）")
        self.assertTrue(missing)

    def test_near_maturity_without_redeem_is_maturity(self):
        from strategy.zl_discount.service import _exit_status
        status, _ = _exit_status({"redeemActive": False}, {}, True, date(2026, 12, 23))
        self.assertEqual(status, "到期（2026-12-23）")

    def test_normal_row(self):
        from strategy.zl_discount.service import _exit_status
        status, _ = _exit_status({}, {}, False, None)
        self.assertEqual(status, "正常")


class TestFinancialMetrics(unittest.TestCase):
    def test_extract_metrics_from_balance_sheet(self):
        from data_fetch.zl_discount import source
        record = {
            "REPORT_DATE": "2026-09-30 00:00:00",
            "TOTAL_ASSETS": 20000000000.0,
            "TOTAL_LIABILITIES": 8000000000.0,
            "MONETARYFUNDS": 3000000000.0,
            "TRADE_FINASSET": 1000000000.0,
            "SHORT_LOAN": 2000000000.0,
            "LONG_LOAN": 500000000.0,
            "STAFF_SALARY_PAYABLE": 200000000.0,
        }
        metrics = source._extract_financial_metrics(record)
        self.assertEqual(metrics["stockDebtRatio"], 40.0)
        self.assertAlmostEqual(metrics["stockBroadCashYi"], 40.0)
        self.assertAlmostEqual(metrics["stockInterestBearingDebtYi"], 25.0)
        self.assertAlmostEqual(metrics["stockStaffSalaryPayableYi"], 2.0)
        self.assertEqual(metrics["financialReportDate"], "2026-09-30")

    def test_missing_fields_stay_none(self):
        from data_fetch.zl_discount import source
        metrics = source._extract_financial_metrics({})
        self.assertIsNone(metrics["stockDebtRatio"])
        self.assertIsNone(metrics["stockBroadCashYi"])
        self.assertIsNone(metrics["stockInterestBearingDebtYi"])
        self.assertIsNone(metrics["stockStaffSalaryPayableYi"])


class TestUniverseFilter(unittest.TestCase):
    def test_unlisted_bond_is_excluded(self):
        from data_fetch.zl_discount.fetcher import _merge_row
        row = _merge_row(
            "110001",
            {"price": 100.0, "bondName": "X"},
            {},
            {"listingDate": "2099-01-01", "maturityDate": "2030-01-01"},
            {},
        )
        self.assertIsNone(row)


if __name__ == "__main__":
    unittest.main(verbosity=2)
