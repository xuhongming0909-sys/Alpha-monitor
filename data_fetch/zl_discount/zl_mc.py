# AI-SUMMARY: ZL 折价 MC 定价内核：GBM 路径+赎回/回售状态机+现金流贴现
# 对应 INDEX.md §9.3 文件摘要索引

"""ZL/BS 论文口径可转债定价 MC 内核（移植自 QuantHub factors/zl_theo_value/zl_mc.py）。

GBM 路径 + 赎回/回售状态机 + 现金流贴现；literal 赎回口径走 numba 内核
`_mc_literal_kernel`，numpy 参考实现 `_zl_mc_loop_ref` 兼作对照基准与 avg 口径。
与 QuantHub 迁移源逐路径等价（同签名同随机流），详见 specs/zl-discount.md §4。
"""

from __future__ import annotations

import math

import numpy as np
from numba import njit
from scipy.special import ndtr


def bs_approx_W(S, X, V, I, r, sigma, T, discount_rate=None):
    """2004a BS 近似式；r 为漂移/无风险，discount_rate 为现金流贴现率。"""
    S = np.asarray(S, dtype=float)
    X = np.asarray(X, dtype=float)
    T = max(float(T), 1e-8)
    rd = float(r if discount_rate is None else discount_rate)
    sq = sigma * np.sqrt(T)
    Sp = S * 100.0 / X
    d1 = (np.log(Sp / V) + (r + 0.5 * sigma ** 2) * T) / sq
    d2 = d1 - sq
    return Sp * ndtr(d1) - V * np.exp(-rd * T) * ndtr(d2) + (V + I) * np.exp(-rd * T)


def solve_reset_vectorized(S, X_cur, V, I, r, sigma, T, P2, n_iter=60,
                           discount_rate=None):
    """解 W(X')=P2。返回新转股价与是否需要下修。"""
    S = np.asarray(S, float)
    X_cur = np.asarray(X_cur, float)
    P2_arr = np.asarray(P2, dtype=float)
    needed = bs_approx_W(S, X_cur, V, I, r, sigma, T, discount_rate) < P2_arr
    idx = np.flatnonzero(needed)
    if idx.size == 0:
        return X_cur.copy(), needed
    S_need = S[idx]
    x_cur_need = X_cur[idx]
    P2_need = P2_arr[idx] if P2_arr.ndim else P2_arr
    lo = 0.02 * x_cur_need.copy()
    hi = x_cur_need.copy()
    for _ in range(n_iter):
        mid = 0.5 * (lo + hi)
        too_high = bs_approx_W(S_need, mid, V, I, r, sigma, T, discount_rate) < P2_need
        hi = np.where(too_high, mid, hi)
        lo = np.where(too_high, lo, mid)
    X_new = X_cur.copy()
    X_new[idx] = 0.5 * (lo + hi)
    return X_new, needed


@njit(cache=True)
def _ndtr_scalar(x):
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


@njit(cache=True)
def _bs_approx_w_scalar(S, X, V, I, r, sigma, T, rd):
    if T < 1e-8:
        T = 1e-8
    sq = sigma * math.sqrt(T)
    Sp = S * 100.0 / X
    d1 = (math.log(Sp / V) + (r + 0.5 * sigma * sigma) * T) / sq
    d2 = d1 - sq
    return Sp * _ndtr_scalar(d1) - V * math.exp(-rd * T) * _ndtr_scalar(d2) \
        + (V + I) * math.exp(-rd * T)


@njit(cache=True)
def _mc_literal_kernel(Z, S0, X0, r, sigma, T, dt, drift, vol, rd,
                       coupon_t, coupon_c, V_mat,
                       call_start, call_window, call_days, call_trigger, call_px,
                       put_start, put_n_days, put_trigger, put_px,
                       n_coupon_years, discount_rate):
    """literal 赎回口径状态机，与 _zl_mc_loop_ref(call_mode="literal") 逐路径等价。"""
    n_steps = Z.shape[0]
    n_paths = Z.shape[1]
    cw_ring = max(int(call_window), 1)
    cw_cmp = int(call_window)
    S = np.full(n_paths, S0)
    X = np.full(n_paths, X0)
    alive = np.ones(n_paths, dtype=np.bool_)
    payoff = np.zeros(n_paths)
    disc_t = np.zeros(n_paths)
    call_cnt = np.zeros(n_paths, dtype=np.int16)
    below_cnt = np.zeros(n_paths, dtype=np.int16)
    last_k = np.full(n_paths, -1, dtype=np.int16)
    flag_ring = np.zeros((cw_ring, n_paths), dtype=np.bool_)
    if np.isfinite(call_start):
        call_step0 = max(0, int(math.ceil(call_start / dt)))
    else:
        call_step0 = 0
    if np.isfinite(put_start):
        put_step0 = max(0, int(math.ceil(put_start / dt)))
    else:
        put_step0 = 0
    n_called = 0
    n_put_trig = 0
    n_reset = 0
    reset_ratio_sum = 0.0
    reset_ratio_n = 0
    for step in range(n_steps):
        t = (step + 1) * dt
        pos = step % cw_ring
        for p in range(n_paths):
            if not alive[p]:
                continue
            S[p] = S[p] * math.exp(drift + vol * Z[step, p])
            old = flag_ring[pos, p]
            hit = S[p] >= X[p] * call_trigger
            flag_ring[pos, p] = hit
            if hit and not old:
                call_cnt[p] += 1
            elif old and not hit:
                call_cnt[p] -= 1
        if step + 1 >= cw_cmp and step >= call_step0:
            for p in range(n_paths):
                if alive[p] and call_cnt[p] >= call_days:
                    payoff[p] = max(S[p] * 100.0 / X[p], call_px[step + 1])
                    disc_t[p] = t
                    alive[p] = False
                    n_called += 1
        if put_n_days > 0 and step >= put_step0:
            k = 0
            while k < coupon_t.shape[0] and coupon_t[k] < t:
                k += 1
            k = min(max(k + 1, 1), n_coupon_years)
            I_rem = 0.0
            for j in range(coupon_t.shape[0]):
                if coupon_t[j] > t - 1e-12:
                    I_rem += coupon_c[j]
            for p in range(n_paths):
                if not alive[p]:
                    continue
                if S[p] <= X[p] * put_trigger:
                    below_cnt[p] += 1
                else:
                    below_cnt[p] = 0
                if below_cnt[p] >= put_n_days and last_k[p] < k:
                    T_rem = T - t
                    if T_rem < 1e-8:
                        T_rem = 1e-8
                    P2 = put_px[step + 1]
                    w = _bs_approx_w_scalar(S[p], X[p], V_mat, I_rem, r, sigma, T_rem,
                                            discount_rate)
                    if w < P2:
                        lo = 0.02 * X[p]
                        hi = X[p]
                        for _ in range(60):
                            mid = 0.5 * (lo + hi)
                            if _bs_approx_w_scalar(S[p], mid, V_mat, I_rem, r, sigma, T_rem,
                                                   discount_rate) < P2:
                                hi = mid
                            else:
                                lo = mid
                        x_new = 0.5 * (lo + hi)
                        reset_ratio_sum += x_new / X[p]
                        reset_ratio_n += 1
                        X[p] = x_new
                        n_reset += 1
                    last_k[p] = k
                    n_put_trig += 1
    for p in range(n_paths):
        if alive[p]:
            payoff[p] = max(S[p] * 100.0 / X[p], V_mat)
            disc_t[p] = T
    n_maturity = 0
    for p in range(n_paths):
        if alive[p]:
            n_maturity += 1
    return (payoff, disc_t, n_called, n_put_trig, n_reset, n_maturity,
            reset_ratio_sum, reset_ratio_n)


def _zl_mc_loop_ref(Z, S0, X0, r, sigma, T, dt, drift, vol, rd,
                    coupon_t, coupon_c, V_mat,
                    call_start, call_window, call_days, call_trigger, call_px,
                    put_start, put_n_days, put_trigger, put_px,
                    n_coupon_years, discount_rate, call_mode="literal"):
    """numpy 参考实现：对照测试基准，兼作 call_mode="avg" 的执行路径。"""
    if call_mode not in ("literal", "avg"):
        raise ValueError("call_mode must be literal or avg")
    n_steps, n_paths = Z.shape
    S = np.full(n_paths, float(S0))
    X = np.full(n_paths, float(X0))
    alive = np.ones(n_paths, dtype=bool)
    payoff = np.zeros(n_paths)
    disc_t = np.zeros(n_paths)
    call_cnt = np.zeros(n_paths, dtype=np.int16)
    below_cnt = np.zeros(n_paths, dtype=np.int16)
    last_k = np.full(n_paths, -1, dtype=np.int16)
    call_hist = np.zeros((max(int(call_window), 1), n_paths), dtype=float)
    call_flag_hist = np.zeros((max(int(call_window), 1), n_paths), dtype=bool)

    coupon_t = np.asarray(coupon_t, dtype=float)
    coupon_c = np.asarray(coupon_c, dtype=float)
    call_px = np.asarray(call_px, dtype=float)
    put_px = np.asarray(put_px, dtype=float)
    pay_rel = coupon_t
    call_step0 = 0 if not np.isfinite(call_start) else max(0, int(np.ceil(float(call_start) / dt)))
    put_step0 = 0 if not np.isfinite(put_start) else max(0, int(np.ceil(float(put_start) / dt)))
    n_called = 0
    n_put_trig = 0
    n_reset = 0
    reset_ratios = []

    for step in range(n_steps):
        t = (step + 1) * dt
        idx = np.flatnonzero(alive)
        if idx.size:
            S[idx] *= np.exp(drift + vol * Z[step, idx])
            pos = step % max(int(call_window), 1)
            old = call_flag_hist[pos, idx].copy()
            call_hist[pos, idx] = S[idx]
            hit = S[idx] >= X[idx] * call_trigger
            call_flag_hist[pos, idx] = hit
            if call_mode == "literal":
                call_cnt[idx] += hit.astype(np.int16) - old.astype(np.int16)
            else:
                valid = call_hist[:, idx] > 0
                call_cnt[idx] = valid.sum(axis=0).astype(np.int16)

        if step + 1 >= int(call_window) and step >= call_step0:
            if call_mode == "literal":
                hit_call = call_cnt[idx] >= int(call_days)
            else:
                mean_px = np.where(call_hist[:, idx] > 0, call_hist[:, idx], np.nan)
                with np.errstate(invalid="ignore"):
                    hit_call = np.nanmean(mean_px, axis=0) >= X[idx] * call_trigger
            if hit_call.any():
                sel = idx[hit_call]
                payoff[sel] = np.maximum(S[sel] * 100.0 / X[sel], call_px[step + 1])
                disc_t[sel] = t
                alive[sel] = False
                n_called += int(sel.size)

        idx = np.flatnonzero(alive)
        if idx.size and int(put_n_days) > 0:
            if step >= put_step0:
                hit = S[idx] <= X[idx] * put_trigger
                below_cnt[idx] = np.where(hit, below_cnt[idx] + 1, 0)
                k = int(np.searchsorted(pay_rel, t, side="left")) + 1
                k = min(max(k, 1), n_coupon_years)
                hit_put = (below_cnt[idx] >= int(put_n_days)) & (last_k[idx] < k)
                if hit_put.any():
                    sel = idx[hit_put]
                    T_rem = max(float(T) - t, 1e-8)
                    remaining = coupon_t > t - 1e-12
                    I_rem = float(coupon_c[remaining].sum())
                    x_new, needed = solve_reset_vectorized(
                        S[sel], X[sel], V_mat, I_rem, r, sigma, T_rem, put_px[step + 1],
                        discount_rate=discount_rate,
                    )
                    if needed.any():
                        rr = x_new[needed] / X[sel][needed]
                        reset_ratios.extend(rr.tolist())
                        X[sel[needed]] = x_new[needed]
                        n_reset += int(needed.sum())
                    last_k[sel] = k
                    n_put_trig += int(sel.size)

    idx = np.flatnonzero(alive)
    if idx.size:
        payoff[idx] = np.maximum(S[idx] * 100.0 / X[idx], V_mat)
        disc_t[idx] = float(T)
    return dict(payoff=payoff, disc_t=disc_t, n_called=n_called, n_put_trig=n_put_trig,
                n_reset=n_reset, n_maturity=int(alive.sum()), reset_ratios=reset_ratios)


def _finalize_cashflows(payoff, disc_t, coupon_t, coupon_c, rd, T, n_paths):
    coupon_t = np.asarray(coupon_t, dtype=float)
    coupon_c = np.asarray(coupon_c, dtype=float)
    coupon_pv = np.zeros(n_paths)
    if coupon_t.size:
        mask = coupon_t[None, :] <= disc_t[:, None] + 1e-9
        coupon_pv = (mask * (coupon_c * np.exp(-rd * coupon_t))[None, :]).sum(axis=1)
    disc_payoff = payoff * np.exp(-rd * disc_t) + coupon_pv
    out = dict(
        value=float(disc_payoff.mean()),
        std=float(disc_payoff.std(ddof=1)) if n_paths > 1 else 0.0,
        stderr=float(disc_payoff.std(ddof=1) / np.sqrt(n_paths)) if n_paths > 1 else 0.0,
    )
    out["disc_payoff"] = disc_payoff
    return out


def zl_mc_paper(
    S0, X0, r, sigma, T,
    coupon_t, coupon_c,
    V_mat,
    call_start, call_window, call_days, call_trigger, call_px,
    put_start, put_n_days, put_trigger, put_px,
    n_paths=10000, steps_per_year=252, seed=0, antithetic=False,
    call_mode="literal", discount_rate=None, return_detail=False,
):
    """按 2025 论文口径模拟 ZL 可转债价值。与 QuantHub zl_mc_paper 同签名同随机流。"""
    if call_mode not in ("literal", "avg"):
        raise ValueError("call_mode must be literal or avg")
    rng = np.random.default_rng(seed)
    n_steps = max(int(round(float(T) * steps_per_year)), 1)
    dt = float(T) / n_steps
    rd = float(r if discount_rate is None else discount_rate)
    drift = (float(r) - 0.5 * sigma ** 2) * dt
    vol = sigma * math.sqrt(dt)

    if antithetic:
        half = int(n_paths) // 2
        Z = np.empty((n_steps, int(n_paths)))
        Z[:, :half] = rng.standard_normal((n_steps, half))
        Z[:, half:2 * half] = -Z[:, :half]
        if 2 * half < Z.shape[1]:
            Z[:, 2 * half:] = rng.standard_normal((n_steps, Z.shape[1] - 2 * half))
    else:
        Z = rng.standard_normal((n_steps, int(n_paths)))

    coupon_t = np.asarray(coupon_t, dtype=float)
    coupon_c = np.asarray(coupon_c, dtype=float)
    call_px = np.asarray(call_px, dtype=float)
    put_px = np.asarray(put_px, dtype=float)
    if call_px.size < n_steps + 1 or put_px.size < n_steps + 1:
        raise ValueError("call_px/put_px must cover n_steps+1")
    n_coupon_years = max(1, int(np.ceil(float(T))) + 1)
    n_paths = Z.shape[1]

    if call_mode == "literal":
        payoff, disc_t, n_called, n_put_trig, n_reset, n_maturity, rr_sum, rr_n = \
            _mc_literal_kernel(
                Z, float(S0), float(X0), float(r), float(sigma), float(T), dt, drift, vol, rd,
                coupon_t, coupon_c, float(V_mat),
                float(call_start), int(call_window), int(call_days), float(call_trigger), call_px,
                float(put_start), int(put_n_days), float(put_trigger), put_px,
                int(n_coupon_years), rd)
        avg_reset_ratio = float(rr_sum / rr_n) if rr_n else None
    else:
        ref = _zl_mc_loop_ref(
            Z, float(S0), float(X0), float(r), float(sigma), float(T), dt, drift, vol, rd,
            coupon_t, coupon_c, float(V_mat),
            float(call_start), int(call_window), int(call_days), float(call_trigger), call_px,
            float(put_start), int(put_n_days), float(put_trigger), put_px,
            int(n_coupon_years), rd, call_mode="avg")
        payoff, disc_t = ref["payoff"], ref["disc_t"]
        n_called, n_put_trig = ref["n_called"], ref["n_put_trig"]
        n_reset, n_maturity = ref["n_reset"], ref["n_maturity"]
        avg_reset_ratio = float(np.mean(ref["reset_ratios"])) if ref["reset_ratios"] else None

    fin = _finalize_cashflows(payoff, disc_t, coupon_t, coupon_c, rd, float(T), n_paths)
    out = dict(
        value=fin["value"], std=fin["std"], stderr=fin["stderr"],
        n_called=n_called, n_put_triggered=n_put_trig, n_reset=n_reset,
        n_maturity=n_maturity, avg_reset_ratio=avg_reset_ratio,
        n_steps=n_steps, n_paths=int(n_paths),
    )
    if return_detail:
        out.update(payoff=payoff, disc_t=disc_t, disc_payoff=fin["disc_payoff"])
    return out
