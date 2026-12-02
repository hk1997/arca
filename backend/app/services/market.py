import time
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from typing import Any

import httpx

from app.config import get_settings
from app.db import get_item, put_item

# Safe fallback rates relative to 1 GBP when offline/rate-limited
DEFAULT_FX_FROM_GBP: dict[str, float] = {
    "GBP": 1.0,
    "USD": 1.27,
    "INR": 107.4,
    "EUR": 1.19,
}

FX_TTL_SECONDS = 3600
QUOTE_TTL_SECONDS = 900
HIST_TTL_SECONDS = 21600  # 6 hours for 1Y daily close series
MEM_FX_TTL_SECONDS = 300  # 5m warm-Lambda memory cache
MEM_QUOTE_TTL_SECONDS = 180  # 3m warm-Lambda memory cache
MEM_HIST_TTL_SECONDS = 600  # 10m warm-Lambda memory cache
TROY_OZ_GRAMS = 31.1034768

_FX_MEM_CACHE: tuple[float, dict[str, float]] | None = None
_QUOTE_MEM_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_HIST_MEM_CACHE: dict[tuple[str, str], tuple[float, dict[str, float]]] = {}


@lru_cache(maxsize=1)
def _http_client() -> httpx.Client:
    return httpx.Client(
        follow_redirects=True,
        headers={"User-Agent": "ArcaFinance/1.0"},
        limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
    )


def _use_mem_cache() -> bool:
    return get_settings().app_env != "test"

COMMODITY_SPECS: dict[str, dict[str, Any]] = {
    "gold_24k": {
        "ticker": "GC=F",
        "purity": 1.0,
        "label": "Physical Gold 24K",
        "fallback_oz": 2650.0,
    },
    "gold_22k": {
        "ticker": "GC=F",
        "purity": 22.0 / 24.0,
        "label": "Physical Gold 22K",
        "fallback_oz": 2650.0,
    },
    "gold_18k": {
        "ticker": "GC=F",
        "purity": 18.0 / 24.0,
        "label": "Physical Gold 18K",
        "fallback_oz": 2650.0,
    },
    "silver": {"ticker": "SI=F", "purity": 1.0, "label": "Physical Silver", "fallback_oz": 31.0},
}


def get_commodity_prices_per_gram(rates: dict[str, float] | None = None) -> dict[str, Any]:
    """Live per-gram spot prices for Physical Gold (24K/22K/18K) & Silver via Yahoo Finance."""
    with ThreadPoolExecutor(max_workers=3) as pool:
        fx_fut = None if rates else pool.submit(get_fx_rates)
        gold_fut = pool.submit(get_live_quote, "GC=F", 2650.0)
        silver_fut = pool.submit(get_live_quote, "SI=F", 31.0)
        fx = rates or (fx_fut.result() if fx_fut else DEFAULT_FX_FROM_GBP)
        gold_q = gold_fut.result()
        silver_q = silver_fut.result()
    quotes = {"GC=F": gold_q, "SI=F": silver_q}

    out: dict[str, Any] = {}
    for code, spec in COMMODITY_SPECS.items():
        q = quotes[spec["ticker"]]
        oz_usd = float(q.get("price") or spec["fallback_oz"])
        usd_per_g = (oz_usd / TROY_OZ_GRAMS) * float(spec["purity"])
        gbp_per_g = convert_amount(usd_per_g, "USD", "GBP", fx)
        inr_per_g = convert_amount(usd_per_g, "USD", "INR", fx)
        out[code] = {
            "label": spec["label"],
            "ticker": spec["ticker"],
            "purity": round(float(spec["purity"]), 4),
            "per_gram_usd": round(usd_per_g, 2),
            "per_gram_gbp": round(gbp_per_g, 2),
            "per_gram_inr": round(inr_per_g, 2),
            "spot_oz_usd": round(oz_usd, 2),
            "day_change_pct": float(q.get("day_change_pct") or 0.0),
        }
    return out


def get_fx_rates() -> dict[str, float]:
    """Fetch GBP-based FX rates using warm-Lambda memory + DynamoDB TTL cache."""
    global _FX_MEM_CACHE
    now_mono = time.monotonic()
    if _use_mem_cache() and _FX_MEM_CACHE and _FX_MEM_CACHE[0] > now_mono:
        return dict(_FX_MEM_CACHE[1])

    now = int(time.time())
    cached = get_item("CACHE#FX", "GBP")
    if cached and int(cached.get("ttl", 0)) > now and isinstance(cached.get("rates"), dict):
        parsed = {k: float(v) for k, v in cached["rates"].items()}
        if _use_mem_cache():
            _FX_MEM_CACHE = (now_mono + MEM_FX_TTL_SECONDS, parsed)
        return dict(parsed)

    rates = dict(DEFAULT_FX_FROM_GBP)
    updated = False
    client = _http_client()
    try:
        resp = client.get(
            "https://api.frankfurter.dev/v1/latest",
            params={"base": "GBP", "symbols": "USD,INR,EUR"},
            timeout=4.0,
        )
        if resp.status_code == 200:
            payload = resp.json().get("rates", {})
            for code in ("USD", "INR", "EUR"):
                if code in payload:
                    rates[code] = float(payload[code])
                    updated = True
    except Exception:
        pass

    if not updated:
        # Fallback to Yahoo Finance FX pairs if Frankfurter is unreachable
        for code in ("USD", "INR", "EUR"):
            try:
                r = client.get(
                    f"https://query1.finance.yahoo.com/v8/finance/chart/GBP{code}=X",
                    params={"interval": "1d", "range": "5d"},
                    timeout=3.0,
                )
                if r.status_code == 200:
                    px = r.json()["chart"]["result"][0]["meta"].get("regularMarketPrice")
                    if px:
                        rates[code] = float(px)
                        updated = True
            except Exception:
                continue

    if updated:
        put_item(
            {
                "pk": "CACHE#FX",
                "sk": "GBP",
                "rates": rates,
                "ttl": now + FX_TTL_SECONDS,
            }
        )
        if _use_mem_cache():
            _FX_MEM_CACHE = (now_mono + MEM_FX_TTL_SECONDS, dict(rates))

    return rates


def convert_amount(
    amount: float,
    from_currency: str,
    to_currency: str,
    rates: dict[str, float] | None = None,
) -> float:
    if from_currency == to_currency:
        return float(amount)
    fx = rates or get_fx_rates()
    from_rate = fx.get(from_currency, 1.0)
    to_rate = fx.get(to_currency, 1.0)
    in_gbp = amount / from_rate
    return round(in_gbp * to_rate, 4)


def get_live_quote(ticker: str, fallback_price: float = 0.0) -> dict[str, Any]:
    """
    Lightweight Yahoo Finance chart JSON fetch (zero pandas/yfinance),
    with automatic GBp/GBX -> GBP pence normalization and warm memory + DynamoDB TTL cache.
    """
    sym = ticker.strip().upper()
    now_mono = time.monotonic()
    if _use_mem_cache():
        mem_hit = _QUOTE_MEM_CACHE.get(sym)
        if mem_hit and mem_hit[0] > now_mono:
            return dict(mem_hit[1])

    now = int(time.time())
    cached = get_item("CACHE#QUOTE", sym)
    if cached and int(cached.get("ttl", 0)) > now:
        hit = {
            "ticker": sym,
            "price": float(cached.get("price", fallback_price)),
            "currency": str(cached.get("currency", "USD")),
            "day_change_pct": float(cached.get("day_change_pct", 0.0)),
        }
        if _use_mem_cache():
            _QUOTE_MEM_CACHE[sym] = (now_mono + MEM_QUOTE_TTL_SECONDS, hit)
        return dict(hit)

    result = {
        "ticker": sym,
        "price": float(fallback_price),
        "currency": "GBP" if sym.endswith(".L") else "INR" if sym.endswith(".NS") else "USD",
        "day_change_pct": 0.0,
    }

    client = _http_client()
    candidates = [sym] if "." in sym else [sym, f"{sym}.L"]
    for candidate in candidates:
        try:
            resp = client.get(
                f"https://query1.finance.yahoo.com/v8/finance/chart/{candidate}",
                params={"interval": "1d", "range": "5d"},
                timeout=4.0,
            )
            if resp.status_code != 200:
                continue
            chart_results = resp.json().get("chart", {}).get("result") or []
            if not chart_results:
                continue
            meta = chart_results[0]["meta"]
            raw_price = meta.get("regularMarketPrice")
            if raw_price is None:
                continue
            raw_price = float(raw_price)
            prev_close = float(meta.get("chartPreviousClose") or raw_price or 1.0)
            raw_currency = str(meta.get("currency") or result["currency"])

            # Normalize UK pence (GBp / GBX) to pounds (GBP)
            if raw_currency in ("GBp", "GBX"):
                raw_price = raw_price / 100.0
                prev_close = prev_close / 100.0
                raw_currency = "GBP"

            day_pct = ((raw_price - prev_close) / prev_close * 100.0) if prev_close else 0.0
            result = {
                "ticker": sym,
                "price": round(raw_price, 4),
                "currency": raw_currency if raw_currency in ("GBP", "USD", "INR", "EUR") else "USD",
                "day_change_pct": round(day_pct, 2),
            }
            put_item(
                {
                    "pk": "CACHE#QUOTE",
                    "sk": sym,
                    **result,
                    "ttl": now + QUOTE_TTL_SECONDS,
                }
            )
            if _use_mem_cache():
                _QUOTE_MEM_CACHE[sym] = (now_mono + MEM_QUOTE_TTL_SECONDS, dict(result))
            break
        except Exception:
            continue

    return result


def _fetch_daily_closes(ticker: str, range_str: str, cache_pk: str) -> dict[str, float]:
    """Fetch daily adjusted closing prices {YYYY-MM-DD: close} with 6h DynamoDB TTL cache."""
    from datetime import UTC, datetime

    sym = ticker.strip().upper()
    now_mono = time.monotonic()
    mem_key = (cache_pk, sym)
    if _use_mem_cache():
        mem_hit = _HIST_MEM_CACHE.get(mem_key)
        if mem_hit and mem_hit[0] > now_mono:
            return dict(mem_hit[1])

    now = int(time.time())
    cached = get_item(cache_pk, sym)
    if cached and int(cached.get("ttl", 0)) > now and isinstance(cached.get("closes"), dict):
        parsed = {str(k): float(v) for k, v in cached["closes"].items()}
        if _use_mem_cache():
            _HIST_MEM_CACHE[mem_key] = (now_mono + MEM_HIST_TTL_SECONDS, parsed)
        return dict(parsed)

    client = _http_client()
    candidates = [sym] if ("." in sym or sym.startswith("^")) else [sym, f"{sym}.L"]
    for candidate in candidates:
        try:
            resp = client.get(
                f"https://query1.finance.yahoo.com/v8/finance/chart/{candidate}",
                params={"interval": "1d", "range": range_str},
                timeout=6.0,
            )
            if resp.status_code != 200:
                continue
            results = resp.json().get("chart", {}).get("result") or []
            if not results:
                continue
            r0 = results[0]
            timestamps = r0.get("timestamp") or []
            indicators = r0.get("indicators", {})
            adj_closes = (indicators.get("adjclose") or [{}])[0].get("adjclose") or []
            raw_closes = (indicators.get("quote") or [{}])[0].get("close") or []
            quote_closes = adj_closes if len(adj_closes) == len(timestamps) else raw_closes
            raw_curr = str(r0.get("meta", {}).get("currency") or "USD")
            scale = 0.01 if raw_curr in ("GBp", "GBX") else 1.0

            closes: dict[str, float] = {}
            for idx, ts in enumerate(timestamps):
                px = quote_closes[idx] if idx < len(quote_closes) else None
                if (px is None or px <= 0) and idx < len(raw_closes):
                    px = raw_closes[idx]
                if px is None or px <= 0:
                    continue
                day = datetime.fromtimestamp(int(ts), tz=UTC).strftime("%Y-%m-%d")
                closes[day] = round(float(px) * scale, 4)

            if len(closes) >= 20:
                put_item(
                    {
                        "pk": cache_pk,
                        "sk": sym,
                        "closes": closes,
                        "ttl": now + HIST_TTL_SECONDS,
                    }
                )
                if _use_mem_cache():
                    _HIST_MEM_CACHE[mem_key] = (now_mono + MEM_HIST_TTL_SECONDS, dict(closes))
                return closes
        except Exception:
            continue

    return {}


def get_1y_daily_closes(ticker: str) -> dict[str, float]:
    """Fetch 1-year daily adjusted closing prices {YYYY-MM-DD: close}."""
    return _fetch_daily_closes(ticker, "1y", "CACHE#HIST1Y")


def get_5y_daily_closes(ticker: str) -> dict[str, float]:
    """Fetch 5-year daily adjusted closing prices {YYYY-MM-DD: close} for PME benchmarks."""
    return _fetch_daily_closes(ticker, "5y", "CACHE#HIST5Y")
