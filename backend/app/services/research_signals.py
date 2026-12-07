"""Deterministic ticker & investment theme extraction for Arca Research KB.

Runs zero-latency, zero-LLM signal extraction on forwarded WhatsApp messages,
captions, and research notes so they are immediately searchable by ticker or theme.
"""

from __future__ import annotations

import re

# Curated high-signal tickers (US, India, ETFs, Crypto) recognized even without `$`
KNOWN_TICKERS: set[str] = {
    # Mega-cap & US tech / semis
    "AAPL", "MSFT", "GOOG", "GOOGL", "AMZN", "META", "NVDA", "AVGO", "TSLA", "NFLX",
    "AMD", "TSM", "ASML", "INTC", "QCOM", "MU", "ARM", "PLTR", "CRM", "ORCL", "ADBE",
    "NOW", "SNOW", "CRWD", "PANW", "UBER", "ABNB", "SHOP", "SQ", "PYPL", "COIN", "MSTR",
    "BRK", "JPM", "V", "MA", "UNH", "LLY", "NVO", "JNJ", "WMT", "COST", "HD", "DIS",
    "NKE", "SBUX", "MCD", "KO", "PEP", "XOM", "CVX", "BA", "CAT", "DE", "BABA", "PDD",
    "JD", "MELI", "NU", "SE", "GRAB", "SPOT", "RBLX", "DUOL", "APP", "HIMS", "HOOD",
    # ETFs & Indices
    "SPY", "VOO", "VTI", "QQQ", "QQQM", "SCHD", "VUAG", "VWRP", "CSPX", "IWDA", "EIMI",
    "SMH", "SOXX", "XLK", "XLF", "XLE", "XLV", "TLT", "GLD", "SLV", "IBIT", "FBTC",
    "NIFTY", "NIFTY50", "SENSEX", "SPX", "NDX", "VIX", "DXY", "INDA", "INDY",
    # Major Indian equities
    "HDFCBANK", "ICICIBANK", "KOTAKBANK", "SBIN", "AXISBANK", "BAJFINANCE", "RELIANCE",
    "TCS", "INFY", "HCLTECH", "WIPRO", "ITC", "HINDUNILVR", "NESTLEIND", "ASIANPAINT",
    "TITAN", "MARUTI", "TATAMOTORS", "M&M", "LT", "SUNPHARMA", "DRREDDY", "DIVISLAB",
    "DMART", "TRENT", "ZOMATO", "ETERNAL", "SWIGGY", "PAYTM", "NYKAA", "HAL", "BEL",
    "CDSL", "BSE", "MCX", "PIDILITIND", "BAJAJFINSV", "JIOFIN", "ADANIPORTS",
    # Crypto
    "BTC", "ETH", "SOL", "XRP", "BNB", "USDC", "USDT",
}

# Common uppercase English/finance words that must never be mistaken for tickers
_TICKER_STOPWORDS: set[str] = {
    "THE", "AND", "FOR", "ARE", "BUT", "NOT", "YOU", "ALL", "CAN", "HER", "WAS", "ONE",
    "OUR", "OUT", "DAY", "GET", "HAS", "HIM", "HIS", "HOW", "MAN", "NEW", "NOW", "OLD",
    "SEE", "TWO", "WAY", "WHO", "BOY", "DID", "ITS", "LET", "PUT", "SAY", "SHE", "TOO",
    "USE", "SIP", "NRI", "USA", "USD", "INR", "GBP", "EUR", "ETF", "IPO", "EPS", "GDP",
    "CPI", "FED", "RBI", "SEC", "SEBI", "EMI", "ROI", "ROE", "ROCE", "DCF", "CAGR",
    "YOY", "QOQ", "MOM", "ATH", "ATL", "BUY", "SELL", "HOLD", "LONG", "SHORT", "CALL",
    "PUTS", "BULL", "BEAR", "CASH", "DEBT", "BOND", "GOLD", "TECH", "BANK", "FUND",
    "REAL", "GOOD", "BEST", "HIGH", "LOW", "NEXT", "LAST", "THIS", "THAT", "WITH",
    "FROM", "HAVE", "WILL", "BEEN", "MORE", "WHEN", "WHAT", "YOUR", "THEY", "THEM",
    "HERE", "VERY", "JUST", "LIKE", "ONLY", "SOME", "TIME", "YEAR", "WEEK", "NOTE",
    "TODO", "INFO", "LINK", "HTTP", "HTTPS", "HTML", "PDF", "JPG", "PNG", "AI", "ML",
    "UK", "US", "IN", "EU", "IT", "IS", "TO", "OF", "ON", "AT", "BY", "OR", "AS", "IF",
    "NO", "SO", "UP", "MY", "ME", "WE", "HE", "BE", "DO", "GO", "HI", "OK", "AM", "PM",
    "UTC", "IST", "GMT", "JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP",
    "OCT", "NOV", "DEC", "MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN",
}

_THEME_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "valuation",
        re.compile(r"\b(valuations?|p/e|pe ratio|multiple|overvalued|undervalued|dcf)\b", re.I),
    ),
    (
        "correction",
        re.compile(r"\b(correction|crash|pullback|drawdown|dip|sell[\s-]?off|bear market)\b", re.I),
    ),
    ("india", re.compile(r"\b(india|indian|nifty|sensex|rbi|sebi|rupee|inr)\b", re.I)),
    (
        "us-equities",
        re.compile(r"\b(us stocks?|us market|nasdaq|s&p\s*500|wall street|fed|fomc)\b", re.I),
    ),
    ("crypto", re.compile(r"\b(bitcoin|btc|ethereum|eth|crypto|solana)\b", re.I)),
    (
        "macro",
        re.compile(
            r"\b(inflation|interest rates?|yield|recession|tariff|geopolit|macro|liquidity)\b",
            re.I,
        ),
    ),
    ("sip", re.compile(r"\b(sip|smart sip|dca|dollar cost|staggered|lump[\s-]?sum)\b", re.I)),
    (
        "earnings",
        re.compile(r"\b(earnings|guidance|revenue|margin|eps|quarterly results?)\b", re.I),
    ),
    (
        "semiconductors",
        re.compile(r"\b(semiconductor|chips?|foundry|ai infra|gpu|data cent(?:er|re))\b", re.I),
    ),
    ("gold", re.compile(r"\b(gold|silver|bullion|commodit)\b", re.I)),
]

_CASHTAG_RE = re.compile(r"\$([A-Za-z]{1,6}(?:\.[A-Za-z]{1,2})?)\b")
_UPPER_WORD_RE = re.compile(r"\b([A-Z]{2,12})\b")


def extract_research_signals(text: str) -> dict[str, list[str]]:
    """Extract normalized uppercase `tickers` and lowercase `themes` from raw text."""
    if not text or not text.strip():
        return {"tickers": [], "themes": []}

    tickers: list[str] = []
    seen_t: set[str] = set()

    # 1. Explicit $CASHTAGS always accepted (unless stopword)
    for m in _CASHTAG_RE.finditer(text):
        sym = m.group(1).upper()
        if sym not in _TICKER_STOPWORDS and sym not in seen_t:
            seen_t.add(sym)
            tickers.append(sym)

    # 2. Uppercase tokens matched against curated known tickers
    for m in _UPPER_WORD_RE.finditer(text):
        sym = m.group(1).upper()
        if sym in KNOWN_TICKERS and sym not in _TICKER_STOPWORDS and sym not in seen_t:
            seen_t.add(sym)
            tickers.append(sym)

    # 3. Macro/investment themes
    themes: list[str] = []
    for theme_name, pattern in _THEME_PATTERNS:
        if pattern.search(text):
            themes.append(theme_name)

    return {"tickers": tickers[:12], "themes": themes[:8]}
