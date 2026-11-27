import math
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from app.services.market import get_1y_daily_closes

TRADING_DAYS = 252
RISK_FREE_RATE = 0.045  # 4.5% annualized risk-free benchmark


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


def compute_portfolio_analytics(holdings: list[dict[str, Any]]) -> dict[str, Any]:
    """
    Compute real 1Y portfolio performance & institutional risk metrics
    (Sharpe, Sortino, Volatility, Max Drawdown, Beta, Alpha) against S&P 500 & FTSE 100.
    Zero numpy/pandas dependencies — runs natively inside slim Python Lambda.
    """
    if not holdings:
        return {
            "has_data": False,
            "metrics": {
                "return_1y_pct": 0.0,
                "sp500_return_1y_pct": 0.0,
                "ftse100_return_1y_pct": 0.0,
                "sharpe_ratio": 0.0,
                "sortino_ratio": 0.0,
                "volatility_pct": 0.0,
                "max_drawdown_pct": 0.0,
                "beta": 0.0,
                "alpha_pct": 0.0,
                "top3_weight_pct": 0.0,
            },
            "series": {"labels": [], "portfolio": [], "sp500": [], "ftse100": []},
        }

    # Aggregate weights by unique ticker
    ticker_weights: dict[str, float] = {}
    for h in holdings:
        tk = str(h["ticker"]).upper()
        val = float(h.get("value") or (float(h.get("shares", 0)) * float(h.get("price", 0))))
        if val > 0:
            ticker_weights[tk] = ticker_weights.get(tk, 0.0) + val

    total_val = sum(ticker_weights.values())
    if total_val <= 0:
        return {
            "has_data": False,
            "metrics": {},
            "series": {"labels": [], "portfolio": [], "sp500": [], "ftse100": []},
        }

    weights = {tk: v / total_val for tk, v in ticker_weights.items()}
    top3_weight_pct = round(sum(sorted(weights.values(), reverse=True)[:3]) * 100.0, 1)

    # Limit to top 25 weighted tickers + benchmarks for fast Lambda execution
    top_tickers = [tk for tk, _ in sorted(weights.items(), key=lambda x: x[1], reverse=True)[:25]]
    fetch_list = list(dict.fromkeys([*top_tickers, "^GSPC", "^FTSE"]))

    hist_map: dict[str, dict[str, float]] = {}
    with ThreadPoolExecutor(max_workers=min(12, len(fetch_list))) as pool:
        futs = {sym: pool.submit(get_1y_daily_closes, sym) for sym in fetch_list}
        for sym, fut in futs.items():
            hist_map[sym] = fut.result()

    sp_map = hist_map.get("^GSPC", {})
    ftse_map = hist_map.get("^FTSE", {})
    all_dates = (
        sorted(sp_map.keys())
        if len(sp_map) >= 20
        else sorted({d for tk in top_tickers for d in hist_map.get(tk, {}).keys()})
    )
    if len(all_dates) < 10:
        return {
            "has_data": False,
            "metrics": {"top3_weight_pct": top3_weight_pct},
            "series": {"labels": [], "portfolio": [], "sp500": [], "ftse100": []},
        }

    # Forward-fill each ticker's price across trading dates and build weighted normalized index
    filled: dict[str, list[float]] = {}
    active_weights: dict[str, float] = {}
    for tk in top_tickers:
        tmap = hist_map.get(tk, {})
        if len(tmap) < 10:
            continue
        series_px: list[float] = []
        last_px: float | None = None
        first_known = tmap[min(tmap.keys())]
        for d in all_dates:
            if d in tmap:
                last_px = tmap[d]
            series_px.append(last_px if last_px is not None else first_known)
        if series_px[0] > 0:
            filled[tk] = [p / series_px[0] for p in series_px]
            active_weights[tk] = weights[tk]

    w_sum = sum(active_weights.values()) or 1.0
    norm_w = {tk: w / w_sum for tk, w in active_weights.items()}

    port_index: list[float] = []
    for i in range(len(all_dates)):
        idx_val = sum(norm_w[tk] * filled[tk][i] for tk in norm_w) * 100.0
        port_index.append(round(idx_val, 2))

    def _norm_bench(bmap: dict[str, float]) -> list[float]:
        if not bmap:
            return [100.0] * len(all_dates)
        first_val = bmap[min(bmap.keys())]
        last = first_val
        out: list[float] = []
        for d in all_dates:
            if d in bmap:
                last = bmap[d]
            out.append(round((last / first_val) * 100.0, 2))
        return out

    sp_index = _norm_bench(sp_map)
    ftse_index = _norm_bench(ftse_map)

    port_rets = _daily_returns(port_index)
    sp_rets = _daily_returns(sp_index)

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

    daily_vol = _std(port_rets)
    ann_vol = daily_vol * math.sqrt(TRADING_DAYS)

    downside = [min(0.0, r) for r in port_rets]
    downside_sq = sum(d * d for d in downside) / max(1, len(downside))
    downside_dev = math.sqrt(downside_sq) * math.sqrt(TRADING_DAYS)

    sharpe = (ann_return - RISK_FREE_RATE) / ann_vol if ann_vol > 0 else 0.0
    sortino = (ann_return - RISK_FREE_RATE) / downside_dev if downside_dev > 0 else 0.0
    max_dd = _max_drawdown(port_index)

    # Beta & Alpha vs S&P 500
    beta = 0.0
    if len(port_rets) == len(sp_rets) and len(sp_rets) >= 10:
        mp = _mean(port_rets)
        ms = _mean(sp_rets)
        cov_num = sum((p - mp) * (s - ms) for p, s in zip(port_rets, sp_rets, strict=False))
        cov = cov_num / (len(sp_rets) - 1)
        var_s = sum((s - ms) ** 2 for s in sp_rets) / (len(sp_rets) - 1)
        beta = cov / var_s if var_s > 0 else 0.0
    alpha = ann_return - (RISK_FREE_RATE + beta * (sp_ann - RISK_FREE_RATE))

    # Downsample chart series to ~12 crisp evenly spaced points for mobile readability
    step = max(1, len(all_dates) // 12)
    sample_idx = list(range(0, len(all_dates), step))
    if sample_idx[-1] != len(all_dates) - 1:
        sample_idx.append(len(all_dates) - 1)

    labels = [all_dates[i][5:7] + "/" + all_dates[i][2:4] for i in sample_idx]

    return {
        "has_data": True,
        "metrics": {
            "return_1y_pct": round((port_index[-1] - 100.0), 2),
            "sp500_return_1y_pct": round((sp_index[-1] - 100.0), 2),
            "ftse100_return_1y_pct": round((ftse_index[-1] - 100.0), 2),
            "sharpe_ratio": round(sharpe, 2),
            "sortino_ratio": round(sortino, 2),
            "volatility_pct": round(ann_vol * 100.0, 2),
            "max_drawdown_pct": round(max_dd, 2),
            "beta": round(beta, 2),
            "alpha_pct": round(alpha * 100.0, 2),
            "top3_weight_pct": top3_weight_pct,
        },
        "series": {
            "labels": labels,
            "portfolio": [port_index[i] for i in sample_idx],
            "sp500": [sp_index[i] for i in sample_idx],
            "ftse100": [ftse_index[i] for i in sample_idx],
        },
    }
