import math
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from app.services.market import convert_amount, get_1y_daily_closes, get_fx_rates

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


def compute_portfolio_analytics(
    holdings: list[dict[str, Any]],
    currency: str = "GBP",
    rates: dict[str, float] | None = None,
) -> dict[str, Any]:
    """
    Compute constant-share 1Y holdings backtest & institutional risk metrics
    (Sharpe, Sortino, Volatility, Max Drawdown, Beta, Alpha) vs S&P 500, NASDAQ, and FTSE 100.

    Uses true constant-share daily value-weighted returns:
        r(t) = sum_{active k}(shares_k * fx_k * (P_k(t) - P_k(t-1)))
               / sum_{active k}(shares_k * fx_k * P_k(t-1))
    Avoids ending-weight bias and mid-year IPO flat-price distortion.
    Zero numpy/pandas dependencies — runs natively inside slim Python Lambda.
    """
    empty_metrics = {
        "return_1y_pct": 0.0,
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
    if not holdings:
        return {
            "has_data": False,
            "metrics": empty_metrics,
            "series": empty_series,
            "methodology": {
                "start_date": "",
                "end_date": "",
                "trading_days": 0,
                "risk_free_rate_pct": round(RISK_FREE_RATE * 100.0, 2),
            },
        }

    fx = rates or get_fx_rates()

    # Aggregate total shares and current market value per ticker
    ticker_val: dict[str, float] = {}
    ticker_shares_fx: dict[str, float] = {}
    for h in holdings:
        tk = str(h["ticker"]).upper()
        shares = float(h.get("shares") or 0.0)
        val = float(h.get("value") or (shares * float(h.get("price") or 0.0)))
        h_curr = str(h.get("currency") or "USD")
        if val > 0 and shares > 0:
            ticker_val[tk] = ticker_val.get(tk, 0.0) + val
            fx_mult = convert_amount(1.0, h_curr, currency, fx)
            ticker_shares_fx[tk] = ticker_shares_fx.get(tk, 0.0) + (shares * fx_mult)

    total_val = sum(ticker_val.values())
    if total_val <= 0:
        return {
            "has_data": False,
            "metrics": empty_metrics,
            "series": empty_series,
            "methodology": {
                "start_date": "",
                "end_date": "",
                "trading_days": 0,
                "risk_free_rate_pct": round(RISK_FREE_RATE * 100.0, 2),
            },
        }

    weights = {tk: v / total_val for tk, v in ticker_val.items()}
    top3_weight_pct = round(sum(sorted(weights.values(), reverse=True)[:3]) * 100.0, 1)

    # Limit to top 25 weighted tickers + benchmarks for fast Lambda execution
    top_tickers = [tk for tk, _ in sorted(weights.items(), key=lambda x: x[1], reverse=True)[:25]]
    fetch_list = list(dict.fromkeys([*top_tickers, "^GSPC", "^IXIC", "^FTSE"]))

    hist_map: dict[str, dict[str, float]] = {}
    with ThreadPoolExecutor(max_workers=min(12, len(fetch_list))) as pool:
        futs = {sym: pool.submit(get_1y_daily_closes, sym) for sym in fetch_list}
        for sym, fut in futs.items():
            hist_map[sym] = fut.result()

    sp_map = hist_map.get("^GSPC", {})
    nasdaq_map = hist_map.get("^IXIC", {})
    ftse_map = hist_map.get("^FTSE", {})
    all_dates = (
        sorted(sp_map.keys())
        if len(sp_map) >= 20
        else sorted({d for tk in top_tickers for d in hist_map.get(tk, {}).keys()})
    )
    if len(all_dates) < 10:
        return {
            "has_data": False,
            "metrics": {**empty_metrics, "top3_weight_pct": top3_weight_pct},
            "series": empty_series,
            "methodology": {
                "start_date": "",
                "end_date": "",
                "trading_days": 0,
                "risk_free_rate_pct": round(RISK_FREE_RATE * 100.0, 2),
            },
        }

    # Build per-ticker forward-filled price arrays ONLY from each ticker's first real trade date
    # (None before IPO so mid-year listings don't inject flat zero-variance phantom returns)
    px_series: dict[str, list[float | None]] = {}
    for tk in top_tickers:
        tmap = hist_map.get(tk, {})
        if len(tmap) < 10:
            continue
        first_date = min(tmap.keys())
        last_px: float | None = None
        arr: list[float | None] = []
        for d in all_dates:
            if d in tmap:
                last_px = tmap[d]
            arr.append(last_px if d >= first_date else None)
        px_series[tk] = arr

    # Chain exact constant-share daily returns across active holdings
    port_index: list[float] = [100.0]
    port_rets: list[float] = []
    for i in range(1, len(all_dates)):
        prev_val = 0.0
        curr_val = 0.0
        for tk, arr in px_series.items():
            p0 = arr[i - 1]
            p1 = arr[i]
            if p0 is not None and p1 is not None and p0 > 0:
                sf = ticker_shares_fx[tk]
                prev_val += sf * p0
                curr_val += sf * p1
        day_r = ((curr_val - prev_val) / prev_val) if prev_val > 0 else 0.0
        port_rets.append(day_r)
        port_index.append(round(port_index[-1] * (1.0 + day_r), 4))

    def _norm_bench(bmap: dict[str, float]) -> list[float]:
        if not bmap:
            return [100.0] * len(all_dates)
        first_val = bmap[min(bmap.keys())]
        last = first_val
        out: list[float] = []
        for d in all_dates:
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

    # Institutional standard annualized arithmetic Sharpe & target-Rf Sortino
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

    # Downsample chart series to ~12 crisp evenly spaced points for mobile readability
    step = max(1, len(all_dates) // 12)
    sample_idx = list(range(0, len(all_dates), step))
    if sample_idx[-1] != len(all_dates) - 1:
        sample_idx.append(len(all_dates) - 1)

    labels = [all_dates[i][5:7] + "/" + all_dates[i][2:4] for i in sample_idx]

    return {
        "has_data": True,
        "metrics": {
            "return_1y_pct": round(port_index[-1] - 100.0, 2),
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
        "methodology": {
            "start_date": all_dates[0],
            "end_date": all_dates[-1],
            "trading_days": n,
            "risk_free_rate_pct": round(RISK_FREE_RATE * 100.0, 2),
        },
    }
