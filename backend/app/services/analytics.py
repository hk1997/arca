import math
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from typing import Any

from app.services.market import (
    convert_amount,
    get_1y_daily_closes,
    get_5y_daily_closes,
    get_fx_rates,
)

TRADING_DAYS = 252
RISK_FREE_RATE = 0.045  # 4.5% annualized risk-free benchmark
DAILY_RF = RISK_FREE_RATE / TRADING_DAYS


def _daily_returns(prices: list[float]) -> list[float]:
    returns: list[float] = []
    for i in range(1, len(prices)):
        prev = prices[i - 1]
        if prev > 0:
            returns.append((prices[i] - prev) / prev)
    return returns


def _mean(vals: list[float]) -> float:
    return sum(vals) / len(vals) if vals else 0.0


def _std(vals: list[float]) -> float:
    if len(vals) < 2:
        return 0.0
    m = _mean(vals)
    var = sum((x - m) ** 2 for x in vals) / (len(vals) - 1)
    return math.sqrt(var)


def _beta(port_rets: list[float], bench_rets: list[float]) -> float:
    if len(port_rets) != len(bench_rets) or len(bench_rets) < 10:
        return 0.0
    mp = _mean(port_rets)
    mb = _mean(bench_rets)
    cov_num = sum((p - mp) * (b - mb) for p, b in zip(port_rets, bench_rets, strict=False))
    cov = cov_num / (len(bench_rets) - 1)
    var_b = sum((b - mb) ** 2 for b in bench_rets) / (len(bench_rets) - 1)
    return cov / var_b if var_b > 0 else 0.0


def _max_drawdown(prices: list[float]) -> float:
    if not prices:
        return 0.0
    peak = prices[0]
    worst = 0.0
    for p in prices:
        if p > peak:
            peak = p
        if peak > 0:
            dd = (p - peak) / peak
            if dd < worst:
                worst = dd
    return worst * 100.0  # negative percentage


def _compute_xirr(cashflows: list[tuple[date, float]]) -> float | None:
    """
    Money-Weighted Annualized Return (XIRR) via bisection over [-95%, +500%].
    Returns None when observation span < 90 days (short windows distort annualization)
    or when cash flows don't bracket a root.
    """
    if len(cashflows) < 2:
        return None
    d0 = min(d for d, _ in cashflows)
    d_max = max(d for d, _ in cashflows)
    if (d_max - d0).days < 90:
        return None

    has_neg = any(amt < 0 for _, amt in cashflows)
    has_pos = any(amt > 0 for _, amt in cashflows)
    if not (has_neg and has_pos):
        return None

    t_cf = [((d - d0).days / 365.25, amt) for d, amt in cashflows]

    def npv(rate: float) -> float:
        return sum(amt / ((1.0 + rate) ** t) for t, amt in t_cf)

    lo, hi = -0.95, 5.0
    f_lo, f_hi = npv(lo), npv(hi)
    if f_lo * f_hi > 0:
        return None

    for _ in range(80):
        mid = (lo + hi) / 2.0
        f_mid = npv(mid)
        if abs(f_mid) < 1e-6:
            return mid * 100.0
        if f_lo * f_mid <= 0:
            hi, f_hi = mid, f_mid
        else:
            lo, f_lo = mid, f_mid
    return ((lo + hi) / 2.0) * 100.0


def compute_portfolio_analytics(
    holdings: list[dict[str, Any]],
    txns: list[dict[str, Any]] | None = None,
    currency: str = "GBP",
    rates: dict[str, float] | None = None,
    horizon: str = "1y",
) -> dict[str, Any]:
    """
    Compute Cash-Flow-Adjusted Time-Weighted Return (TWR), Money-Weighted Return (XIRR),
    and institutional risk metrics (Sharpe, Sortino, Volatility, Max Drawdown, Beta, Alpha)
    vs S&P 500, NASDAQ, and FTSE 100.

    Reconstructs actual daily holdings backwards from today's verified positions using
    historical trades (TX#), so:
      - Every buy/deposit only counts from the exact date capital was deployed.
      - Closed profitable/losing trades count during the exact window they were held.
      - Dividends paid on day t are included in daily Total-Return TWR.
    Zero numpy/pandas dependencies — runs natively inside slim Python Lambda.
    """
    empty_metrics: dict[str, Any] = {
        "return_1y_pct": 0.0,
        "xirr_pct": None,
        "sp500_return_1y_pct": 0.0,
        "nasdaq_return_1y_pct": 0.0,
        "ftse100_return_1y_pct": 0.0,
        "sharpe_ratio": 0.0,
        "sortino_ratio": 0.0,
        "volatility_pct": 0.0,
        "max_drawdown_pct": 0.0,
        "beta": 0.0,
        "beta_nasdaq": 0.0,
        "alpha_pct": 0.0,
        "top3_weight_pct": 0.0,
    }
    empty_series: dict[str, list[Any]] = {
        "labels": [],
        "portfolio": [],
        "sp500": [],
        "nasdaq": [],
        "ftse100": [],
    }
    empty_meth = {
        "mode": "twr_cashflow_adjusted",
        "horizon": horizon,
        "start_date": "",
        "end_date": "",
        "trading_days": 0,
        "risk_free_rate_pct": round(RISK_FREE_RATE * 100.0, 2),
    }

    if not holdings:
        return {
            "has_data": False,
            "metrics": empty_metrics,
            "series": empty_series,
            "methodology": empty_meth,
        }

    fx = rates or get_fx_rates()
    tx_list = txns or []

    # 1. Aggregate today's exact verified holdings per ticker
    ticker_val: dict[str, float] = {}
    curr_shares: dict[str, float] = {}
    ticker_curr: dict[str, str] = {}
    for h in holdings:
        tk = str(h["ticker"]).upper()
        shares = float(h.get("shares") or 0.0)
        val = float(h.get("value") or (shares * float(h.get("price") or 0.0)))
        h_curr = str(h.get("currency") or "USD")
        if val > 0 and shares > 0:
            ticker_val[tk] = ticker_val.get(tk, 0.0) + val
            curr_shares[tk] = curr_shares.get(tk, 0.0) + shares
            ticker_curr[tk] = h_curr

    total_val = sum(ticker_val.values())
    if total_val <= 0:
        return {
            "has_data": False,
            "metrics": empty_metrics,
            "series": empty_series,
            "methodology": empty_meth,
        }

    weights = {tk: v / total_val for tk, v in ticker_val.items()}
    top3_weight_pct = round(sum(sorted(weights.values(), reverse=True)[:3]) * 100.0, 1)

    # 2. Fetch 5Y benchmarks first (3 calls in parallel) for both 1Y TWR calendar and multi-year PME
    bench_syms = ["^GSPC", "^IXIC", "^FTSE"]
    bench_5y: dict[str, dict[str, float]] = {}
    with ThreadPoolExecutor(max_workers=3) as pool:
        futs = {sym: pool.submit(get_5y_daily_closes, sym) for sym in bench_syms}
        for sym, fut in futs.items():
            bench_5y[sym] = fut.result()

    hist_map: dict[str, dict[str, float]] = {}
    sp_full = bench_5y.get("^GSPC", {})
    nasdaq_full = bench_5y.get("^IXIC", {})
    ftse_full = bench_5y.get("^FTSE", {})

    # Slice calendar window: trailing ~252 trading days for "1y", or inception-to-date for "all"
    sp_dates_full = sorted(sp_full.keys())
    if horizon == "all":
        tx_dates = [
            str(t.get("executed_at") or "")[:10]
            for t in tx_list
            if len(str(t.get("executed_at") or "")[:10]) == 10
        ]
        earliest_tx = min(tx_dates) if tx_dates else ""
        if earliest_tx and sp_dates_full:
            cutoff_date = max(sp_dates_full[0], earliest_tx)
        else:
            cutoff_date = sp_dates_full[0] if sp_dates_full else ""
    else:
        if len(sp_dates_full) >= 252:
            cutoff_date = sp_dates_full[-252]
        else:
            cutoff_date = sp_dates_full[0] if sp_dates_full else ""

    sp_map = {d: v for d, v in sp_full.items() if d >= cutoff_date} if cutoff_date else sp_full
    nasdaq_map = (
        {d: v for d, v in nasdaq_full.items() if d >= cutoff_date} if cutoff_date else nasdaq_full
    )
    ftse_map = (
        {d: v for d, v in ftse_full.items() if d >= cutoff_date} if cutoff_date else ftse_full
    )
    calendar_dates = sorted(sp_map.keys()) if len(sp_map) >= 10 else []

    if len(calendar_dates) < 10:
        # Fallback to first current holding's calendar (e.g. unit tests with mocked history)
        sample_tk = next(iter(curr_shares.keys()))
        hist_map[sample_tk] = get_1y_daily_closes(sample_tk)
        calendar_dates = sorted(hist_map[sample_tk].keys())
        if len(calendar_dates) < 10:
            return {
                "has_data": False,
                "metrics": {**empty_metrics, "top3_weight_pct": top3_weight_pct},
                "series": empty_series,
                "methodology": empty_meth,
            }

    # 3. Snap transactions inside the 1Y calendar window onto trading days & walk backwards
    def _snap_to_trading_day(tx_date: str) -> str:
        for td in calendar_dates:
            if td >= tx_date:
                return td
        return calendar_dates[-1]

    snapped_tx: dict[str, list[dict[str, Any]]] = {}
    div_by_day: dict[str, float] = {}
    for tx in tx_list:
        d_str = str(tx.get("executed_at") or "")[:10]
        if len(d_str) != 10 or d_str < calendar_dates[0]:
            continue
        sd = _snap_to_trading_day(d_str)
        snapped_tx.setdefault(sd, []).append(tx)
        tk = str(tx.get("ticker") or "").upper()
        if tk and tk not in ticker_curr:
            ticker_curr[tk] = str(tx.get("currency") or "USD")
        act = str(tx.get("action") or "").lower()
        if "dividend" in act:
            tot = float(tx.get("total") or 0.0)
            div_conv = (
                convert_amount(tot, "GBP", currency, fx)
                if tot > 0
                else convert_amount(
                    float(tx.get("shares") or 0.0) * float(tx.get("price") or 0.0),
                    str(tx.get("currency") or "USD"),
                    currency,
                    fx,
                )
            )
            div_by_day[sd] = div_by_day.get(sd, 0.0) + div_conv

    # 4. Collect all tickers present in holdings or historical trades (up to 55) and fetch history
    tx_freq: dict[str, int] = {}
    for tx in tx_list:
        tk = str(tx.get("ticker") or "").upper()
        if tk:
            tx_freq[tk] = tx_freq.get(tk, 0) + 1
    priority_tickers = list(
        dict.fromkeys(
            [
                *sorted(curr_shares.keys(), key=lambda t: ticker_val.get(t, 0.0), reverse=True),
                *sorted(tx_freq.keys(), key=lambda t: tx_freq[t], reverse=True),
            ]
        )
    )[:55]

    to_fetch = [tk for tk in priority_tickers if tk not in hist_map]
    hist_fetcher = get_5y_daily_closes if horizon == "all" else get_1y_daily_closes
    if to_fetch:
        with ThreadPoolExecutor(max_workers=min(12, len(to_fetch))) as pool:
            futs = {tk: pool.submit(hist_fetcher, tk) for tk in to_fetch}
            for tk, fut in futs.items():
                hist_map[tk] = fut.result()

    # Pre-build fast date->price forward-filled lookup per ticker (only from each ticker's IPO date)
    px_lookup: dict[str, dict[str, float]] = {}
    fx_mult_map: dict[str, float] = {}
    for tk in priority_tickers:
        tmap = hist_map.get(tk, {})
        if len(tmap) < 5:
            continue
        first_d = min(tmap.keys())
        last_px: float | None = None
        filled_t: dict[str, float] = {}
        for d in calendar_dates:
            if d in tmap:
                last_px = tmap[d]
            if last_px is not None and d >= first_d:
                filled_t[d] = last_px
        px_lookup[tk] = filled_t
        fx_mult_map[tk] = convert_amount(1.0, ticker_curr.get(tk, "USD"), currency, fx)

    # Walk backwards from today's exact verified shares, normalizing any pre-split/reverse-split
    # trade quantities to Yahoo's split-adjusted share basis (e.g. 10:1 splits or reverse splits).
    running = dict(curr_shares)
    shares_eod: dict[str, dict[str, float]] = {}
    shares_bod: dict[str, dict[str, float]] = {}
    for d in reversed(calendar_dates):
        shares_eod[d] = {k: v for k, v in running.items() if v > 1e-6}
        for tx in snapped_tx.get(d, []):
            tk = str(tx.get("ticker") or "").upper()
            act = str(tx.get("action") or "").lower()
            sh = float(tx.get("shares") or 0.0)
            tx_px = float(tx.get("price") or 0.0)
            if (
                "dividend" in act
                or "deposit" in act
                or "withdraw" in act
                or "split" in act
                or sh <= 0
                or not tk
            ):
                continue
            adj_px = px_lookup.get(tk, {}).get(d, 0.0)
            if adj_px > 0 and tx_px > 0:
                ratio = adj_px / tx_px
                if ratio > 1.35 or ratio < 0.74:
                    sh = (sh * tx_px) / adj_px
            if "sell" in act:
                running[tk] = running.get(tk, 0.0) + sh
            else:
                running[tk] = max(0.0, running.get(tk, 0.0) - sh)
        shares_bod[d] = {k: v for k, v in running.items() if v > 1e-6}

    active_dates = [d for d in calendar_dates if shares_eod[d]]
    if len(active_dates) < 5:
        active_dates = calendar_dates

    # 5. Chain Cash-Flow-Adjusted Daily Total-Return TWR from first active trading day
    twr_dates: list[str] = [active_dates[0]]
    port_index: list[float] = [100.0]
    port_rets: list[float] = []

    for i in range(1, len(active_dates)):
        d_prev = active_dates[i - 1]
        d_curr = active_dates[i]
        # Shares held from close(d_prev) through close(d_curr) = beginning-of-day shares on d_curr
        bod = shares_bod[d_curr]
        v_prev = 0.0
        v_curr = 0.0
        for tk, sh in bod.items():
            tpx = px_lookup.get(tk)
            if not tpx:
                continue
            p0 = tpx.get(d_prev)
            p1 = tpx.get(d_curr)
            if p0 is not None and p1 is not None and p0 > 0:
                m = fx_mult_map[tk]
                v_prev += sh * m * p0
                v_curr += sh * m * p1
        if v_prev > 1.0:
            div_today = div_by_day.get(d_curr, 0.0)
            day_r = (v_curr + div_today - v_prev) / v_prev
            # Clamp extreme corporate-action/split anomalies (>40% single-day portfolio jump)
            day_r = max(-0.4, min(0.4, day_r))
            port_rets.append(day_r)
            port_index.append(round(port_index[-1] * (1.0 + day_r), 4))
            twr_dates.append(d_curr)

    if len(port_rets) < 3:
        return {
            "has_data": False,
            "metrics": {**empty_metrics, "top3_weight_pct": top3_weight_pct},
            "series": empty_series,
            "methodology": empty_meth,
        }

    # 6. Normalize benchmarks over the EXACT same active window (twr_dates)
    def _norm_bench(bmap: dict[str, float]) -> list[float]:
        if not bmap:
            return [100.0] * len(twr_dates)
        # Find starting benchmark level at or before twr_dates[0]
        start_d = twr_dates[0]
        prior = [k for k in bmap if k <= start_d]
        first_val = bmap[max(prior)] if prior else bmap[min(bmap.keys())]
        last = first_val
        out: list[float] = []
        for d in twr_dates:
            if d in bmap:
                last = bmap[d]
            out.append(round((last / first_val) * 100.0, 4))
        return out

    sp_index = _norm_bench(sp_map)
    nasdaq_index = _norm_bench(nasdaq_map)
    ftse_index = _norm_bench(ftse_map)

    sp_rets = _daily_returns(sp_index)
    nasdaq_rets = _daily_returns(nasdaq_index)

    n = len(port_rets)
    ann_return = (
        ((port_index[-1] / port_index[0]) ** (TRADING_DAYS / max(1, n)) - 1.0)
        if port_index[0]
        else 0.0
    )
    sp_ann = (
        ((sp_index[-1] / sp_index[0]) ** (TRADING_DAYS / max(1, n)) - 1.0)
        if sp_index[0]
        else 0.0
    )

    excess_rets = [r - DAILY_RF for r in port_rets]
    daily_vol = _std(port_rets)
    ann_vol = daily_vol * math.sqrt(TRADING_DAYS)

    downside = [min(0.0, r) for r in excess_rets]
    downside_dev_daily = math.sqrt(sum(d * d for d in downside) / max(1, len(downside)))

    sharpe = (_mean(excess_rets) / daily_vol) * math.sqrt(TRADING_DAYS) if daily_vol > 0 else 0.0
    sortino = (
        (_mean(excess_rets) / downside_dev_daily) * math.sqrt(TRADING_DAYS)
        if downside_dev_daily > 0
        else 0.0
    )
    max_dd = _max_drawdown(port_index)

    beta_sp = _beta(port_rets, sp_rets)
    beta_nasdaq = _beta(port_rets, nasdaq_rets)
    alpha = ann_return - (RISK_FREE_RATE + beta_sp * (sp_ann - RISK_FREE_RATE))

    # 7. Compute Money-Weighted Annualized Return (XIRR) & Public Market Equivalent (PME)
    # "What if every exact buy/sell cash flow had been invested in S&P 500 / NASDAQ / FTSE 100?"
    cfs_dated: list[tuple[str, date, float]] = []
    tickers_with_buys: set[str] = set()
    for tx in tx_list:
        d_str = str(tx.get("executed_at") or "")[:10]
        if len(d_str) != 10:
            continue
        try:
            d_obj = date.fromisoformat(d_str)
        except ValueError:
            continue
        act = str(tx.get("action") or "").lower()
        tk = str(tx.get("ticker") or "").upper()
        tot = float(tx.get("total") or 0.0)
        if tot > 0:
            amt_conv = convert_amount(tot, "GBP", currency, fx)
        else:
            amt_conv = convert_amount(
                float(tx.get("shares") or 0.0) * float(tx.get("price") or 0.0),
                str(tx.get("currency") or "USD"),
                currency,
                fx,
            )
        if amt_conv <= 0:
            continue
        if "dividend" in act or "sell" in act:
            cfs_dated.append((d_str, d_obj, abs(amt_conv)))
        elif "buy" in act or "vest" in act:
            cfs_dated.append((d_str, d_obj, -abs(amt_conv)))
            if tk:
                tickers_with_buys.add(tk)

    # For holdings migrated without historical buy TX# rows (e.g. legacy RSU lots),
    # seed cost basis 1Y ago (invariant across 1Y / All-Time toggle) so PME & XIRR stay consistent.
    seed_1y_str = (
        sp_dates_full[-252]
        if len(sp_dates_full) >= 252
        else (sp_dates_full[0] if sp_dates_full else twr_dates[0])
    )
    try:
        start_date_obj = date.fromisoformat(seed_1y_str)
    except ValueError:
        start_date_obj = date.today()
    for h in holdings:
        tk = str(h["ticker"]).upper()
        if tk not in tickers_with_buys:
            cost_val = float(h.get("cost_basis") or 0.0)
            if cost_val > 0:
                cfs_dated.append((seed_1y_str, start_date_obj, -cost_val))

    end_str = twr_dates[-1]
    try:
        end_date_obj = date.fromisoformat(end_str)
    except ValueError:
        end_date_obj = date.today()

    cfs_only = [(d_obj, amt) for _, d_obj, amt in cfs_dated]
    xirr_val: float | None = None
    if cfs_only:
        raw_xirr = _compute_xirr([*cfs_only, (end_date_obj, total_val)])
        if raw_xirr is not None:
            xirr_val = round(raw_xirr, 2)

    def _bench_px_on(bmap: dict[str, float], target_d: str) -> float:
        if not bmap:
            return 0.0
        if target_d in bmap:
            return bmap[target_d]
        prior = [k for k in bmap if k <= target_d]
        return bmap[max(prior)] if prior else bmap[min(bmap.keys())]

    net_deployed = round(sum(-amt for _, _, amt in cfs_dated), 2)
    first_cf_date = min((d for d, _, _ in cfs_dated), default="")
    pme_benchmarks: list[dict[str, Any]] = []
    if cfs_dated:
        for b_id, b_name, b_map in (
            ("sp500", "S&P 500", sp_full),
            ("nasdaq", "NASDAQ", nasdaq_full),
            ("ftse100", "FTSE 100", ftse_full),
        ):
            if len(b_map) < 10:
                continue
            end_px = _bench_px_on(b_map, end_str)
            if end_px <= 0:
                continue
            units = 0.0
            for d_str, _, amt in sorted(cfs_dated, key=lambda x: x[0]):
                px = _bench_px_on(b_map, d_str)
                if px > 0:
                    units += (-amt) / px
            sim_val = round(units * end_px, 2)
            sim_profit = round(sim_val - net_deployed, 2)
            wealth_diff = round(total_val - sim_val, 2)
            b_xirr: float | None = None
            if sim_val > 0:
                raw_b_xirr = _compute_xirr([*cfs_only, (end_date_obj, sim_val)])
                if raw_b_xirr is not None:
                    b_xirr = round(raw_b_xirr, 2)
            xirr_diff = (
                round(xirr_val - b_xirr, 2)
                if (xirr_val is not None and b_xirr is not None)
                else None
            )
            pme_benchmarks.append(
                {
                    "id": b_id,
                    "name": b_name,
                    "simulated_value": sim_val,
                    "simulated_profit": sim_profit,
                    "wealth_diff": wealth_diff,
                    "xirr_pct": b_xirr,
                    "xirr_diff_pct": xirr_diff,
                }
            )

    pme_block: dict[str, Any] = {
        "currency": currency,
        "has_data": bool(pme_benchmarks),
        "first_cashflow_date": first_cf_date,
        "net_deployed": net_deployed,
        "portfolio_value": round(total_val, 2),
        "portfolio_profit": round(total_val - net_deployed, 2),
        "portfolio_xirr_pct": xirr_val,
        "benchmarks": pme_benchmarks,
    }

    # Downsample chart series to ~12 crisp evenly spaced points for mobile readability
    step = max(1, len(twr_dates) // 12)
    sample_idx = list(range(0, len(twr_dates), step))
    if sample_idx[-1] != len(twr_dates) - 1:
        sample_idx.append(len(twr_dates) - 1)

    labels = [
        (twr_dates[i][8:10] + "/" + twr_dates[i][5:7])
        if len(twr_dates) <= 60
        else (twr_dates[i][5:7] + "/" + twr_dates[i][2:4])
        for i in sample_idx
    ]

    return {
        "has_data": True,
        "metrics": {
            "return_1y_pct": round(port_index[-1] - 100.0, 2),
            "xirr_pct": xirr_val,
            "sp500_return_1y_pct": round(sp_index[-1] - 100.0, 2),
            "nasdaq_return_1y_pct": round(nasdaq_index[-1] - 100.0, 2),
            "ftse100_return_1y_pct": round(ftse_index[-1] - 100.0, 2),
            "sharpe_ratio": round(sharpe, 2),
            "sortino_ratio": round(sortino, 2),
            "volatility_pct": round(ann_vol * 100.0, 2),
            "max_drawdown_pct": round(max_dd, 2),
            "beta": round(beta_sp, 2),
            "beta_nasdaq": round(beta_nasdaq, 2),
            "alpha_pct": round(alpha * 100.0, 2),
            "top3_weight_pct": top3_weight_pct,
        },
        "series": {
            "labels": labels,
            "portfolio": [round(port_index[i], 2) for i in sample_idx],
            "sp500": [round(sp_index[i], 2) for i in sample_idx],
            "nasdaq": [round(nasdaq_index[i], 2) for i in sample_idx],
            "ftse100": [round(ftse_index[i], 2) for i in sample_idx],
        },
        "pme": pme_block,
        "methodology": {
            "mode": "twr_cashflow_adjusted",
            "horizon": horizon,
            "start_date": twr_dates[0],
            "end_date": twr_dates[-1],
            "trading_days": n,
            "risk_free_rate_pct": round(RISK_FREE_RATE * 100.0, 2),
        },
    }
