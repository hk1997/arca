import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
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


# ── Indian Mutual Fund Live NAV (AMFI via api.mfapi.in) ──────────────────────
_AMFI_CODE_RE = re.compile(r"^(?:MF:)?(\d{6})$")
_MF_SCHEME_TTL_SECONDS = 30 * 86400  # 30 days
_MF_CAP_QUALIFIERS = {
    "large",
    "mid",
    "midcap",
    "small",
    "smallcap",
    "flexi",
    "flexicap",
    "multi",
    "multicap",
    "contra",
    "pioneer",
    "gold",
    "silver",
    "momentum",
    "index",
    "vision",
    "bluechip",
    "nifty",
    "sensex",
    "elss",
    "tax",
    "liquid",
    "arbitrage",
    "balanced",
    "hybrid",
}
_MF_PLAN_STOPWORDS = {
    "fund",
    "plan",
    "option",
    "direct",
    "regular",
    "growth",
    "scheme",
    "mutual",
    "of",
    "the",
    "and",
    "in",
    "etf",
    "fof",
}


def is_indian_mf_holding(ticker: str, currency: str = "", name: str = "") -> bool:
    sym = ticker.strip().upper()
    if _AMFI_CODE_RE.match(sym):
        return True
    if currency.strip().upper() == "INR" and not sym.endswith((".NS", ".BO")):
        # Slugged MF tickers like EDEL-MIDCAP-G or names mentioning Fund/Direct/Growth/FoF
        low_name = name.lower()
        if "-" in sym or any(k in low_name for k in ("fund", "fof", "growth", "idcw", "plan")):
            return True
    return False


def _score_amfi_scheme(target_name: str, cand_name: str) -> float:
    t_low = target_name.lower()
    # Strip parenthetical notes like "(erstwhile Bluechip Fund)" before token scoring
    c_clean = re.sub(r"\([^)]*\)", " ", cand_name).lower()
    c_low = cand_name.lower()

    want_direct = "direct" in t_low
    want_idcw = any(w in t_low for w in ("idcw", "dividend"))
    want_growth = not want_idcw

    is_direct = "direct" in c_low
    is_regular = "regular" in c_low
    is_idcw = any(w in c_low for w in ("idcw", "dividend", "payout", "reinvest", "bonus"))
    is_growth = "growth" in c_low and not is_idcw

    if want_direct and not is_direct:
        return -100.0
    if not want_direct and is_direct:
        return -60.0
    if want_growth and not is_growth:
        return -80.0
    if want_idcw and not is_idcw:
        return -80.0

    # Normalize compound words ("mid cap" -> "midcap", "fof" -> "fund of fund")
    def _norm_tokens(s: str) -> set[str]:
        s2 = re.sub(r"\b(mid|small|large|flexi|multi)\s+cap\b", r"\1cap", s)
        return {w for w in re.findall(r"[a-z0-9]+", s2) if w not in _MF_PLAN_STOPWORDS}

    t_toks = _norm_tokens(t_low)
    c_toks = _norm_tokens(c_clean)
    if not t_toks:
        return 0.0

    inter = len(t_toks & c_toks)
    extra = c_toks - t_toks
    missing = t_toks - c_toks

    score = (inter / len(t_toks)) * 100.0
    # Penalize mismatched cap/strategy qualifiers heavily (e.g. "Large & Mid" vs "Large")
    for w in extra:
        score -= 22.0 if w in _MF_CAP_QUALIFIERS else 4.0
    for w in missing:
        score -= 18.0 if w in _MF_CAP_QUALIFIERS else 3.0
    if not want_direct and is_regular:
        score += 3.0
    return score


def _fetch_mfapi_nav_by_code(scheme_code: str) -> tuple[float, float, str] | None:
    """Fetch (latest_nav, day_change_pct, dd-mm-yyyy date) from api.mfapi.in."""
    try:
        resp = _http_client().get(f"https://api.mfapi.in/mf/{scheme_code}", timeout=5.0)
        if resp.status_code != 200:
            return None
        rows = resp.json().get("data") or []
        if not rows:
            return None
        nav = float(rows[0]["nav"])
        prev = float(rows[1]["nav"]) if len(rows) > 1 else nav
        day_pct = ((nav - prev) / prev * 100.0) if prev > 0 else 0.0
        return round(nav, 4), round(day_pct, 2), str(rows[0].get("date") or "")
    except Exception:
        return None


def _is_recent_amfi_date(date_str: str) -> bool:
    try:
        dt = datetime.strptime(date_str.strip(), "%d-%m-%Y").replace(tzinfo=UTC)
        return (datetime.now(UTC) - dt).days <= 30
    except ValueError:
        return False


def _resolve_amfi_scheme_code(
    sym: str, name: str, fallback_price: float = 0.0
) -> tuple[str, tuple[float, float, str] | None] | None:
    """Resolve an Indian Mutual Fund name/ticker to its AMFI 6-digit scheme code."""
    direct_match = _AMFI_CODE_RE.match(sym)
    if direct_match:
        return direct_match.group(1), None

    now = int(time.time())
    cached = get_item("CACHE#MF_SCHEME", sym)
    if cached and int(cached.get("ttl", 0)) > now and cached.get("scheme_code"):
        return str(cached["scheme_code"]), None

    search_src = name.strip() or sym.replace("-", " ")
    q_words = [
        w
        for w in re.findall(r"[A-Za-z0-9]+", search_src)
        if w.lower() not in {"fund", "direct", "regular", "growth", "plan", "option", "fof", "etf"}
    ]
    queries = [" ".join(q_words[:4]), " ".join(q_words[:2])] if q_words else [search_src]

    cands: list[dict[str, Any]] = []
    client = _http_client()
    for q in queries:
        if not q.strip():
            continue
        try:
            r = client.get("https://api.mfapi.in/mf/search", params={"q": q}, timeout=5.0)
            if r.status_code == 200 and isinstance(r.json(), list) and r.json():
                cands = r.json()
                break
        except Exception:
            continue

    if not cands:
        return None

    scored = sorted(
        ((_score_amfi_scheme(search_src, str(x.get("schemeName") or "")), x) for x in cands),
        key=lambda pair: pair[0],
        reverse=True,
    )
    top = [pair for pair in scored[:4] if pair[0] > 10.0]
    if not top:
        return None

    best_code = str(top[0][1]["schemeCode"])
    best_nav: tuple[float, float, str] | None = None
    best_rank = -1e9

    for base_score, cand in top:
        code = str(cand["schemeCode"])
        nav_data = _fetch_mfapi_nav_by_code(code)
        if not nav_data:
            continue
        nav_val, _, nav_date = nav_data
        rank = base_score
        if _is_recent_amfi_date(nav_date):
            rank += 25.0
        else:
            rank -= 40.0
        if fallback_price > 0 and nav_val > 0:
            ratio = max(nav_val / fallback_price, fallback_price / nav_val)
            if ratio <= 2.5:
                rank += max(0.0, 20.0 - (ratio - 1.0) * 12.0)
            else:
                rank -= 35.0
        if rank > best_rank:
            best_rank = rank
            best_code = code
            best_nav = nav_data

    if best_nav is None:
        return None

    put_item(
        {
            "pk": "CACHE#MF_SCHEME",
            "sk": sym,
            "scheme_code": best_code,
            "query_name": search_src[:140],
            "ttl": now + _MF_SCHEME_TTL_SECONDS,
        }
    )
    return best_code, best_nav


def get_indian_mf_quote(
    ticker: str,
    fallback_price: float = 0.0,
    *,
    name: str = "",
) -> dict[str, Any]:
    """Fetch live INR NAV & 1D change for an Indian Mutual Fund via AMFI (api.mfapi.in)."""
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
            "currency": "INR",
            "day_change_pct": float(cached.get("day_change_pct", 0.0)),
        }
        if _use_mem_cache():
            _QUOTE_MEM_CACHE[sym] = (now_mono + MEM_QUOTE_TTL_SECONDS, hit)
        return dict(hit)

    resolved = _resolve_amfi_scheme_code(sym, name, fallback_price=fallback_price)
    if resolved is not None:
        scheme_code, prefetched = resolved
        nav_data = prefetched or _fetch_mfapi_nav_by_code(scheme_code)
        if nav_data is not None:
            nav_val, day_pct, _ = nav_data
            result = {
                "ticker": sym,
                "price": nav_val,
                "currency": "INR",
                "day_change_pct": day_pct,
                "amfi_scheme_code": scheme_code,
            }
            put_item({"pk": "CACHE#QUOTE", "sk": sym, **result, "ttl": now + QUOTE_TTL_SECONDS})
            if _use_mem_cache():
                _QUOTE_MEM_CACHE[sym] = (now_mono + MEM_QUOTE_TTL_SECONDS, dict(result))
            return result

    return {
        "ticker": sym,
        "price": float(fallback_price),
        "currency": "INR",
        "day_change_pct": 0.0,
    }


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
