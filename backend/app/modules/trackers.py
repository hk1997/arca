"""External Investment Portfolio Tracker & Allocation Diff Engine (Wisdom Hatch).

Authenticates to member-only Wisdom Hatch portfolio pages using the user's own
WordPress/PMPro credentials (stored browser-session-only in DynamoDB), parses
HTML allocation tables, stores dated snapshots, computes exact allocation diffs
(added / removed / rebalanced), compares against the user's live Arca holdings,
and exposes a unified agentic Research Brief aggregating tracker data + Second
Brain / WhatsApp commentary & chart screenshots.
"""

from __future__ import annotations

import logging
import re
from datetime import UTC, datetime
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.db import get_item, put_item, query_prefix
from app.deps import AuthContext, get_auth_context
from app.models import utc_now_iso
from app.services.media import attach_presigned_urls
from app.services.research_signals import extract_research_signals

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1", tags=["trackers"])

ALLOWED_TRACKER_HOSTS = {"wisdomhatch.com", "www.wisdomhatch.com"}

DEFAULT_TRACKED_PORTFOLIOS: list[dict[str, Any]] = [
    {
        "slug": "akshat-us-portfolio",
        "name": "Akshat US Portfolio ($1M NRI)",
        "url": "https://wisdomhatch.com/akshat-us-portfolio/",
        "enabled": True,
    },
    {
        "slug": "akshat-fund2",
        "name": "Akshat Smart SIP (Fund 2)",
        "url": "https://wisdomhatch.com/akshat-fund2/",
        "enabled": True,
    },
    {
        "slug": "global-diversified-portfolio-fund3",
        "name": "Akshat Global Diversified (Fund 3)",
        "url": "https://wisdomhatch.com/global-diversified-portfolio-fund3/",
        "enabled": True,
    },
]

_BROWSER_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def _require_browser_session(request: Request) -> None:
    """Third-party site credentials are strictly browser-session only (API keys blocked)."""
    msg = "Tracker credentials require browser sign-in (API keys cannot access)."
    if request.scope.get("arca_api_key_route") or request.headers.get("x-api-key"):
        raise HTTPException(status_code=403, detail=msg)
    auth_hdr = (request.headers.get("authorization") or "").strip()
    if auth_hdr.lower().startswith("bearer arca_"):
        raise HTTPException(status_code=403, detail=msg)


def _validate_wisdomhatch_url(url: str) -> str:
    clean = str(url or "").strip()
    parsed = urlparse(clean)
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or host not in ALLOWED_TRACKER_HOSTS:
        raise HTTPException(
            status_code=400,
            detail="Only https://wisdomhatch.com/... URLs are permitted for this tracker.",
        )
    return clean


def _slugify(raw: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", str(raw or "").lower()).strip("-")
    return slug[:48] or "portfolio"


def _mask_username(raw: str) -> str:
    val = str(raw or "").strip()
    if not val:
        return ""
    if "@" in val:
        local, dom = val.split("@", 1)
        head = local[:2] if len(local) >= 2 else local[:1]
        return f"{head}•••@{dom}"
    return f"{val[:2]}•••" if len(val) > 2 else "•••"


# ── Pure-Python HTML Table & Login Form Parser ────────────────────────────────
class _HtmlTableParser(HTMLParser):
    """Extract all <table> grids and login <form> action/inputs from HTML."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tables: list[list[list[str]]] = []
        self._in_table = 0
        self._cur_table: list[list[str]] = []
        self._cur_row: list[str] | None = None
        self._cur_cell: list[str] | None = None
        self._in_skip_tag = 0

        self.login_form_action: str = ""
        self._in_form = False
        self._form_action = ""
        self._form_has_pwd = False
        self._form_hidden: dict[str, str] = {}
        self.login_hidden_inputs: dict[str, str] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        if t in {"script", "style", "noscript"}:
            self._in_skip_tag += 1
            return

        if t == "form":
            self._in_form = True
            self._form_action = attr_map.get("action", "")
            self._form_has_pwd = False
            self._form_hidden = {}
        elif t == "input" and self._in_form:
            itype = attr_map.get("type", "text").lower()
            iname = attr_map.get("name", "")
            ival = attr_map.get("value", "")
            if itype == "password":
                self._form_has_pwd = True
            elif itype == "hidden" and iname:
                self._form_hidden[iname] = ival

        if t == "table":
            self._in_table += 1
            if self._in_table == 1:
                self._cur_table = []
        elif t == "tr" and self._in_table == 1:
            self._cur_row = []
        elif t in {"th", "td"} and self._in_table == 1 and self._cur_row is not None:
            self._cur_cell = []
        elif t == "br" and self._cur_cell is not None:
            self._cur_cell.append(" ")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in {"script", "style", "noscript"}:
            self._in_skip_tag = max(0, self._in_skip_tag - 1)
            return

        if t == "form" and self._in_form:
            if self._form_has_pwd and not self.login_form_action:
                self.login_form_action = self._form_action
                self.login_hidden_inputs = dict(self._form_hidden)
            self._in_form = False

        if t in {"th", "td"} and self._in_table == 1 and self._cur_cell is not None:
            text = re.sub(r"\s+", " ", "".join(self._cur_cell)).strip()
            if self._cur_row is not None:
                self._cur_row.append(text)
            self._cur_cell = None
        elif t == "tr" and self._in_table == 1 and self._cur_row is not None:
            if any(c for c in self._cur_row):
                self._cur_table.append(self._cur_row)
            self._cur_row = None
        elif t == "table" and self._in_table > 0:
            if self._in_table == 1 and self._cur_table:
                self.tables.append(self._cur_table)
                self._cur_table = []
            self._in_table -= 1

    def handle_data(self, data: str) -> None:
        if self._in_skip_tag > 0:
            return
        if self._cur_cell is not None:
            self._cur_cell.append(data)


def _parse_pct(raw: str) -> float | None:
    cleaned = str(raw or "").replace(",", "").strip()
    if not cleaned:
        return None
    m = re.search(r"(-?\d+(?:\.\d+)?)\s*%?", cleaned)
    if not m:
        return None
    try:
        val = float(m.group(1))
    except ValueError:
        return None
    if 0.0 <= val <= 100.0:
        return round(val, 2)
    return None


def _normalize_key(name: str, ticker: str) -> str:
    if ticker:
        return re.sub(r"[^A-Z0-9.]+", "", ticker.upper())
    return re.sub(r"[^a-z0-9]+", "", name.lower())[:40]


def _extract_ticker_from_name(name: str) -> str:
    # e.g. "Broadcom Inc (AVGO)" or "META - Meta Platforms"
    paren = re.search(r"\(([A-Z]{1,6}(?:\.[A-Z]{1,2})?)\)", name)
    if paren:
        return paren.group(1).upper()
    signals = extract_research_signals(name)
    if signals["tickers"]:
        return signals["tickers"][0]
    return ""


def parse_portfolio_tables_from_html(html: str) -> dict[str, Any]:
    """Parse portfolio holding tables from logged-in Wisdom Hatch HTML."""
    parser = _HtmlTableParser()
    parser.feed(html)

    # Pick all meaningful tables (>= 2 rows, >= 2 cols)
    valid_tables = [
        tbl for tbl in parser.tables if len(tbl) >= 2 and max(len(r) for r in tbl) >= 2
    ]
    if not valid_tables:
        return {
            "tables_found": 0,
            "raw_headers": [],
            "raw_rows": [],
            "holdings": [],
            "login_required": bool(parser.login_form_action),
        }

    # Combine holdings across tables; primary table is the widest/longest table
    primary_headers: list[str] = []
    all_raw_rows: list[list[str]] = []
    holdings: list[dict[str, Any]] = []
    seen_keys: set[str] = set()

    for tbl in valid_tables:
        headers = [h.strip() for h in tbl[0]]
        lower_headers = [h.lower() for h in headers]
        if not primary_headers:
            primary_headers = headers

        def _find_col(
            keywords: tuple[str, ...], cols: list[str] = lower_headers
        ) -> int | None:
            for idx, h in enumerate(cols):
                if any(kw in h for kw in keywords):
                    return idx
            return None

        col_ticker = _find_col(("ticker", "symbol", "nse", "code"))
        col_name = _find_col(
            (
                "stock",
                "company",
                "asset",
                "name",
                "fund",
                "etf",
                "instrument",
                "holding",
                "security",
            )
        )
        col_alloc = _find_col(
            ("allocation", "weight", "%", "share", "percent", "portion", "exposure")
        )
        col_cat = _find_col(("sector", "category", "bucket", "theme", "type", "market", "cap"))
        col_status = _find_col(("status", "action", "zone", "rating", "signal", "call", "view"))
        col_notes = _find_col(("note", "remark", "comment", "thesis", "price", "target", "update"))

        if col_name is None and col_ticker is None:
            col_name = 0

        for row in tbl[1:201]:
            if len(all_raw_rows) < 200:
                all_raw_rows.append(row)
            name_val = row[col_name].strip() if col_name is not None and col_name < len(row) else ""
            ticker_val = (
                row[col_ticker].strip().upper()
                if col_ticker is not None and col_ticker < len(row)
                else ""
            )
            if not name_val and not ticker_val:
                continue
            low_label = (name_val or ticker_val).lower()
            is_total_row = low_label in {
                "total",
                "grand total",
                "sum",
                "portfolio total",
            } or low_label.startswith("total ")
            if is_total_row:
                continue

            if not ticker_val and name_val:
                ticker_val = _extract_ticker_from_name(name_val)
            if not name_val:
                name_val = ticker_val

            alloc_pct: float | None = None
            if col_alloc is not None and col_alloc < len(row):
                alloc_pct = _parse_pct(row[col_alloc])
            else:
                # Fallback: scan cells for an explicit `%` value
                for cell in row:
                    if "%" in cell:
                        alloc_pct = _parse_pct(cell)
                        if alloc_pct is not None:
                            break

            cat_val = row[col_cat].strip() if col_cat is not None and col_cat < len(row) else ""
            status_val = (
                row[col_status].strip() if col_status is not None and col_status < len(row) else ""
            )
            notes_val = (
                row[col_notes].strip() if col_notes is not None and col_notes < len(row) else ""
            )

            key = _normalize_key(name_val, ticker_val)
            if not key or key in seen_keys:
                continue
            seen_keys.add(key)

            raw_map = {
                (headers[i] if i < len(headers) and headers[i] else f"col_{i+1}"): row[i]
                for i in range(len(row))
            }
            holdings.append(
                {
                    "key": key,
                    "name": name_val[:140],
                    "ticker": ticker_val[:20],
                    "allocation_pct": alloc_pct,
                    "category": cat_val[:80],
                    "status": status_val[:80],
                    "notes": notes_val[:300],
                    "raw": raw_map,
                }
            )

    return {
        "tables_found": len(valid_tables),
        "raw_headers": primary_headers[:20],
        "raw_rows": all_raw_rows[:120],
        "holdings": holdings,
        "login_required": False,
    }


def compute_allocation_diff(
    prev_holdings: list[dict[str, Any]],
    curr_holdings: list[dict[str, Any]],
) -> dict[str, Any]:
    """Compare previous vs current holdings and detect additions, exits, and rebalances."""
    prev_map = {str(h.get("key") or ""): h for h in prev_holdings if h.get("key")}
    curr_map = {str(h.get("key") or ""): h for h in curr_holdings if h.get("key")}

    added: list[dict[str, Any]] = []
    removed: list[dict[str, Any]] = []
    changed: list[dict[str, Any]] = []
    unchanged = 0

    for k, cur in curr_map.items():
        if k not in prev_map:
            added.append(
                {
                    "key": k,
                    "name": cur.get("name", ""),
                    "ticker": cur.get("ticker", ""),
                    "new_pct": cur.get("allocation_pct"),
                    "notes": cur.get("notes", ""),
                }
            )
        else:
            prev = prev_map[k]
            old_pct = prev.get("allocation_pct")
            new_pct = cur.get("allocation_pct")
            old_status = str(prev.get("status") or "")
            new_status = str(cur.get("status") or "")
            pct_changed = (
                old_pct is not None
                and new_pct is not None
                and abs(float(new_pct) - float(old_pct)) >= 0.05
            ) or ((old_pct is None) != (new_pct is None))
            status_changed = bool(old_status != new_status and (old_status or new_status))
            if pct_changed or status_changed:
                delta = (
                    round(float(new_pct) - float(old_pct), 2)
                    if old_pct is not None and new_pct is not None
                    else None
                )
                changed.append(
                    {
                        "key": k,
                        "name": cur.get("name", ""),
                        "ticker": cur.get("ticker", ""),
                        "old_pct": old_pct,
                        "new_pct": new_pct,
                        "delta_pct": delta,
                        "old_status": old_status,
                        "new_status": new_status,
                    }
                )
            else:
                unchanged += 1

    for k, prev in prev_map.items():
        if k not in curr_map:
            removed.append(
                {
                    "key": k,
                    "name": prev.get("name", ""),
                    "ticker": prev.get("ticker", ""),
                    "old_pct": prev.get("allocation_pct"),
                }
            )

    has_changes = bool(added or removed or changed)
    return {
        "has_changes": has_changes,
        "added": added,
        "removed": removed,
        "changed": changed,
        "unchanged_count": unchanged,
    }


def _safe_num(val: Any) -> float | None:
    if val is None or val == "" or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return round(float(val), 4)
    s = str(val).replace(",", "").replace("%", "").replace("$", "").strip()
    if not s or s.startswith("#"):
        return None
    try:
        return round(float(s), 4)
    except ValueError:
        return None


def _extract_dashboard_rest_config(html: str) -> tuple[str, str] | None:
    """Extract WordPress stock-dashboard REST base URL and X-WP-Nonce from page HTML."""
    m = re.search(
        r'"rest_url"\s*:\s*"([^"]+stock-dashboard/v1/)"\s*,\s*"nonce"\s*:\s*"([^"]+)"',
        html,
    )
    if not m:
        return None
    rest_url = m.group(1).replace("\\/", "/").strip()
    nonce = m.group(2).strip()
    try:
        _validate_wisdomhatch_url(rest_url)
    except HTTPException:
        return None
    return rest_url, nonce


def parse_dashboard_bootstrap_json(payload: dict[str, Any]) -> dict[str, Any]:
    """Normalize Wisdom Hatch `/wp-json/*stock-dashboard/v1/bootstrap` JSON response."""
    raw_portfolio = payload.get("portfolio") or []
    raw_summary_list = payload.get("summary") or []
    raw_notifs = payload.get("notifications") or []

    holdings: list[dict[str, Any]] = []
    seen_keys: set[str] = set()
    raw_headers = [
        "Ticker",
        "Name",
        "Allocation (%)",
        "Qty",
        "Avg Buy Price",
        "LTP",
        "Present Value",
        "P&L (%)",
    ]
    raw_rows: list[list[str]] = []

    for row in raw_portfolio:
        if not isinstance(row, dict):
            continue
        ticker = str(row.get("Ticker") or row.get("ticker") or "").strip().upper()
        name = str(row.get("Name") or row.get("name") or ticker).strip()
        if not ticker and not name:
            continue
        key = _normalize_key(name, ticker)
        if not key or key in seen_keys:
            continue
        seen_keys.add(key)

        alloc = _safe_num(row.get("Allocation (%)") or row.get("allocation_pct"))
        qty = _safe_num(row.get("Qty") or row.get("qty"))
        avg_buy = _safe_num(row.get("Avg Buy Price (P/S)") or row.get("avg_buy_price"))
        ltp = _safe_num(row.get("LTP") or row.get("ltp"))
        buy_val = _safe_num(row.get("Buy Value"))
        pres_val = _safe_num(row.get("Present Value"))
        pnl_pct = _safe_num(row.get("P&L (%)"))
        day_chg = _safe_num(row.get("Price Change (1D)"))

        status_str = ""
        if pnl_pct is not None:
            status_str = f"{'+' if pnl_pct > 0 else ''}{pnl_pct:.1f}% P&L"
        notes_parts: list[str] = []
        if avg_buy is not None:
            notes_parts.append(f"Avg ${avg_buy:.2f}")
        if ltp is not None:
            notes_parts.append(f"LTP ${ltp:.2f}")
        if qty is not None:
            notes_parts.append(f"Qty {qty:g}")

        holdings.append(
            {
                "key": key,
                "name": name[:140],
                "ticker": ticker[:20],
                "allocation_pct": round(alloc, 2) if alloc is not None else None,
                "qty": round(qty, 4) if qty is not None else None,
                "avg_buy_price": round(avg_buy, 2) if avg_buy is not None else None,
                "ltp": round(ltp, 2) if ltp is not None else None,
                "buy_value": round(buy_val, 2) if buy_val is not None else None,
                "present_value": round(pres_val, 2) if pres_val is not None else None,
                "pnl_pct": round(pnl_pct, 2) if pnl_pct is not None else None,
                "day_change_pct": round(day_chg, 2) if day_chg is not None else None,
                "category": "",
                "status": status_str,
                "notes": " · ".join(notes_parts),
            }
        )

    holdings.sort(
        key=lambda h: float(h["allocation_pct"]) if h.get("allocation_pct") is not None else -1.0,
        reverse=True,
    )
    for h in holdings:
        raw_rows.append(
            [
                str(h.get("ticker") or ""),
                str(h.get("name") or ""),
                f"{h['allocation_pct']:.2f}%" if h.get("allocation_pct") is not None else "—",
                f"{h['qty']:g}" if h.get("qty") is not None else "—",
                f"${h['avg_buy_price']:.2f}" if h.get("avg_buy_price") is not None else "—",
                f"${h['ltp']:.2f}" if h.get("ltp") is not None else "—",
                f"${h['present_value']:,.2f}" if h.get("present_value") is not None else "—",
                f"{h['pnl_pct']:+.2f}%" if h.get("pnl_pct") is not None else "—",
            ]
        )

    # Normalize portfolio summary across fund1/fund2/fund3 key naming differences
    summary: dict[str, Any] = {}
    if (
        isinstance(raw_summary_list, list)
        and raw_summary_list
        and isinstance(raw_summary_list[0], dict)
    ):
        s0 = raw_summary_list[0]
        invested = _safe_num(s0.get("investedAmount") or s0.get("Invested Amount"))
        current = _safe_num(s0.get("currentValue") or s0.get("Current Value"))
        cash = _safe_num(s0.get("CashPostion") or s0.get("Cash Position"))
        cash_pct = _safe_num(s0.get("Cash Position (as %)"))
        if cash_pct is None and cash is not None and current and (current + cash) > 0:
            cash_pct = round((cash / (current + cash)) * 100, 2)
        realized = _safe_num(s0.get("realizedPnL") or s0.get("Realized_P&L"))
        unrealized = _safe_num(s0.get("unrealizedPnL") or s0.get("Unrealized P&L"))
        last_upd = str(s0.get("lastUpdate") or s0.get("Last Updated") or "")
        summary = {
            "invested_amount": round(invested, 2) if invested is not None else None,
            "current_value": round(current, 2) if current is not None else None,
            "cash_position": round(cash, 2) if cash is not None else None,
            "cash_pct": round(cash_pct, 2) if cash_pct is not None else None,
            "realized_pnl": round(realized, 2) if realized is not None else None,
            "unrealized_pnl": round(unrealized, 2) if unrealized is not None else None,
            "last_updated": last_upd,
        }

    # Keep latest 40 trade notifications (strip base64 TickerImg to keep DynamoDB lean)
    recent_trades: list[dict[str, Any]] = []
    for n in raw_notifs[:40]:
        if not isinstance(n, dict):
            continue
        content = str(n.get("Content") or n.get("Backup") or "").strip()
        ticker = str(n.get("Ticker") or "").strip().upper()
        if not ticker and not content:
            continue
        recent_trades.append(
            {
                "date": str(n.get("Date") or "").strip(),
                "ticker": ticker[:20],
                "action": str(n.get("Buy or Sell") or "").strip(),
                "avg_price": _safe_num(n.get("Average Price")),
                "total_investment": _safe_num(n.get("Total Investment")),
                "allocation_pct": _safe_num(n.get("Allocation")),
                "content": content[:320],
            }
        )

    return {
        "tables_found": 1 if holdings else 0,
        "raw_headers": raw_headers,
        "raw_rows": raw_rows[:120],
        "holdings": holdings,
        "summary": summary,
        "recent_trades": recent_trades,
        "login_required": False,
    }


def _authenticate_wisdomhatch_client(
    client: httpx.Client,
    *,
    username: str,
    password: str,
    first_url: str,
) -> tuple[bool, str, str]:
    """Perform WordPress/PMPro form login on wisdomhatch.com. Returns (ok, html, error)."""
    _validate_wisdomhatch_url(first_url)
    r0 = client.get(first_url)
    if r0.status_code != 200:
        return False, "", f"Initial GET failed with HTTP {r0.status_code}"

    p0 = _HtmlTableParser()
    p0.feed(r0.text)

    # Already unlocked (no password login form)?
    if not p0.login_form_action and (p0.tables or _extract_dashboard_rest_config(r0.text)):
        return True, r0.text, ""

    login_action = (
        urljoin(str(r0.url), p0.login_form_action)
        if p0.login_form_action
        else "https://wisdomhatch.com/wp-login.php"
    )
    _validate_wisdomhatch_url(login_action)

    form_data: dict[str, str] = {
        **p0.login_hidden_inputs,
        "log": username,
        "pwd": password,
        "rememberme": "forever",
        "redirect_to": first_url,
        "wp-submit": "Log In",
    }
    r1 = client.post(
        login_action,
        data=form_data,
        headers={"Referer": str(r0.url)},
    )
    if r1.status_code >= 400:
        return False, "", f"Login POST returned HTTP {r1.status_code}"

    # Ensure we fetch the actual target page if redirect landed elsewhere
    final_html = r1.text
    if urlparse(str(r1.url)).path.rstrip("/") != urlparse(first_url).path.rstrip("/"):
        r2 = client.get(first_url)
        if r2.status_code != 200:
            return False, "", f"Post-login GET failed with HTTP {r2.status_code}"
        final_html = r2.text

    p1 = _HtmlTableParser()
    p1.feed(final_html)
    has_dashboard_api = _extract_dashboard_rest_config(final_html) is not None
    if p1.login_form_action and not p1.tables and not has_dashboard_api:
        return False, "", "Login failed — check your Wisdom Hatch email/username and password."
    return True, final_html, ""


def _get_or_init_tracker_config(household_id: str) -> dict[str, Any]:
    existing = get_item(f"HH#{household_id}", "INTEGRATION#WISDOMHATCH")
    if existing:
        return existing
    now = utc_now_iso()
    return {
        "pk": f"HH#{household_id}",
        "sk": "INTEGRATION#WISDOMHATCH",
        "enabled": True,
        "username": "",
        "password": "",
        "portfolios": list(DEFAULT_TRACKED_PORTFOLIOS),
        "last_sync_at": "",
        "last_status": "not_configured",
        "last_error": "",
        "created_at": now,
        "updated_at": now,
    }


def _sanitize_tracker_config(cfg: dict[str, Any]) -> dict[str, Any]:
    username = str(cfg.get("username") or "")
    password = str(cfg.get("password") or "")
    return {
        "enabled": bool(cfg.get("enabled", True)),
        "has_credentials": bool(username and password),
        "username_hint": _mask_username(username),
        "has_password": bool(password),
        "portfolios": cfg.get("portfolios") or list(DEFAULT_TRACKED_PORTFOLIOS),
        "last_sync_at": str(cfg.get("last_sync_at") or ""),
        "last_status": str(cfg.get("last_status") or "not_configured"),
        "last_error": str(cfg.get("last_error") or ""),
        "updated_at": str(cfg.get("updated_at") or ""),
    }


def sync_wisdomhatch_for_household(household_id: str) -> dict[str, Any]:
    """Run an authenticated sync across all enabled Wisdom Hatch URLs for a household."""
    cfg = _get_or_init_tracker_config(household_id)
    username = str(cfg.get("username") or "").strip()
    password = str(cfg.get("password") or "")
    portfolios = [p for p in (cfg.get("portfolios") or []) if p.get("enabled", True)]

    if not username or not password:
        return {
            "status": "skipped",
            "reason": "Wisdom Hatch credentials not configured",
            "synced": 0,
            "changes_detected": 0,
        }
    if not portfolios:
        return {"status": "skipped", "reason": "No enabled portfolio URLs", "synced": 0}

    now = utc_now_iso()
    today_iso = datetime.now(UTC).strftime("%Y-%m-%d")
    results: list[dict[str, Any]] = []
    total_changes = 0

    try:
        with httpx.Client(
            follow_redirects=True,
            timeout=25.0,
            headers={"User-Agent": _BROWSER_UA},
        ) as client:
            first_url = _validate_wisdomhatch_url(str(portfolios[0]["url"]))
            ok, first_html, err = _authenticate_wisdomhatch_client(
                client,
                username=username,
                password=password,
                first_url=first_url,
            )
            if not ok:
                cfg["last_sync_at"] = now
                cfg["last_status"] = "error"
                cfg["last_error"] = err
                cfg["updated_at"] = now
                put_item(cfg)
                return {"status": "error", "error": err, "synced": 0}

            for idx, entry in enumerate(portfolios):
                slug = _slugify(str(entry.get("slug") or entry.get("name") or f"p-{idx+1}"))
                name = str(entry.get("name") or slug)
                url = _validate_wisdomhatch_url(str(entry.get("url") or ""))

                if idx == 0:
                    html = first_html
                else:
                    resp = client.get(url)
                    if resp.status_code != 200:
                        results.append(
                            {"slug": slug, "status": "error", "error": f"HTTP {resp.status_code}"}
                        )
                        continue
                    html = resp.text

                rest_cfg = _extract_dashboard_rest_config(html)
                parsed: dict[str, Any]
                if rest_cfg is not None:
                    rest_base, wp_nonce = rest_cfg
                    boot_resp = client.get(
                        f"{rest_base}bootstrap",
                        headers={"X-WP-Nonce": wp_nonce, "Referer": url},
                    )
                    if boot_resp.status_code == 200:
                        parsed = parse_dashboard_bootstrap_json(boot_resp.json())
                    else:
                        parsed = parse_portfolio_tables_from_html(html)
                else:
                    parsed = parse_portfolio_tables_from_html(html)

                if parsed["login_required"] or parsed["tables_found"] == 0:
                    results.append(
                        {
                            "slug": slug,
                            "status": "warning",
                            "error": "No portfolio data found on page after login.",
                            "holdings_count": 0,
                        }
                    )
                    continue

                prev_latest = get_item(f"HH#{household_id}", f"TRACKER#{slug}#LATEST")
                prev_holdings = (
                    list(prev_latest.get("holdings") or []) if prev_latest else []
                )
                diff = (
                    compute_allocation_diff(prev_holdings, parsed["holdings"])
                    if prev_latest
                    else {
                        "has_changes": False,
                        "added": [],
                        "removed": [],
                        "changed": [],
                        "unchanged_count": len(parsed["holdings"]),
                        "initial_snapshot": True,
                    }
                )

                snapshot_payload: dict[str, Any] = {
                    "slug": slug,
                    "name": name,
                    "url": url,
                    "snapshot_date": today_iso,
                    "synced_at": now,
                    "tables_found": parsed["tables_found"],
                    "holdings_count": len(parsed["holdings"]),
                    "holdings": parsed["holdings"],
                    "summary": parsed.get("summary") or {},
                    "recent_trades": parsed.get("recent_trades") or [],
                    "raw_headers": parsed["raw_headers"],
                    "raw_rows": parsed["raw_rows"],
                    "last_diff": diff,
                }
                put_item(
                    {"pk": f"HH#{household_id}", "sk": f"TRACKER#{slug}#LATEST", **snapshot_payload}
                )
                put_item(
                    {
                        "pk": f"HH#{household_id}",
                        "sk": f"TRACKER#{slug}#SNAP#{today_iso}",
                        **snapshot_payload,
                    }
                )

                if diff.get("has_changes"):
                    total_changes += 1
                    put_item(
                        {
                            "pk": f"HH#{household_id}",
                            "sk": f"TRACKER_DIFF#{now}#{slug}",
                            "slug": slug,
                            "name": name,
                            "detected_at": now,
                            "snapshot_date": today_iso,
                            **diff,
                        }
                    )

                results.append(
                    {
                        "slug": slug,
                        "name": name,
                        "status": "ok",
                        "holdings_count": len(parsed["holdings"]),
                        "has_changes": bool(diff.get("has_changes")),
                        "added": len(diff.get("added") or []),
                        "removed": len(diff.get("removed") or []),
                        "changed": len(diff.get("changed") or []),
                    }
                )
    except Exception as exc:
        logger.warning("Wisdom Hatch sync error for %s: %s", household_id, exc)
        cfg["last_sync_at"] = now
        cfg["last_status"] = "error"
        cfg["last_error"] = str(exc)[:240]
        cfg["updated_at"] = now
        put_item(cfg)
        return {"status": "error", "error": str(exc)[:240], "synced": len(results)}

    cfg["last_sync_at"] = now
    cfg["last_status"] = "ok"
    cfg["last_error"] = ""
    cfg["updated_at"] = now
    put_item(cfg)
    return {
        "status": "ok",
        "synced_at": now,
        "synced": sum(1 for r in results if r.get("status") == "ok"),
        "changes_detected": total_changes,
        "portfolios": results,
    }


def _list_all_household_holdings(household_id: str) -> list[dict[str, Any]]:
    """Fetch all live holdings across every portfolio in the household."""
    ports = [
        p
        for p in query_prefix(f"HH#{household_id}", "PORT#")
        if str(p.get("sk", "")).count("#") == 1
    ]
    all_holdings: list[dict[str, Any]] = []
    for p in ports:
        pid = str(p.get("id") or str(p.get("sk", "")).split("#", 1)[-1])
        if not pid:
            continue
        pname = str(p.get("name") or pid)
        for h in query_prefix(f"PORT#{pid}", "HOLDING#"):
            all_holdings.append({**h, "portfolio_name": pname})
    return all_holdings


def _compute_user_overlap(
    household_id: str,
    tracked_snapshots: list[dict[str, Any]],
) -> dict[str, Any]:
    """Compare user's own live Invest holdings against tracked Wisdom Hatch portfolios."""
    raw_holdings = _list_all_household_holdings(household_id)
    user_tickers: dict[str, dict[str, Any]] = {}
    for h in raw_holdings:
        t = str(h.get("ticker") or "").upper().split(".")[0]
        if not t:
            continue
        existing = user_tickers.get(t)
        shares = float(h.get("shares") or 0)
        avg_cost = float(h.get("avg_cost") or 0)
        if existing:
            existing["shares"] = round(existing["shares"] + shares, 4)
        else:
            user_tickers[t] = {
                "ticker": t,
                "name": str(h.get("name") or t),
                "shares": round(shares, 4),
                "avg_cost": avg_cost,
                "currency": str(h.get("currency") or "USD"),
            }

    tracked_tickers: dict[str, list[dict[str, Any]]] = {}
    for snap in tracked_snapshots:
        for item in snap.get("holdings") or []:
            t = str(item.get("ticker") or "").upper().split(".")[0]
            if not t:
                continue
            tracked_tickers.setdefault(t, []).append(
                {
                    "portfolio": snap.get("name") or snap.get("slug"),
                    "slug": snap.get("slug"),
                    "allocation_pct": item.get("allocation_pct"),
                    "status": item.get("status") or "",
                }
            )

    overlap: list[dict[str, Any]] = []
    only_in_tracked: list[dict[str, Any]] = []
    for t, sources in sorted(tracked_tickers.items()):
        if t in user_tickers:
            overlap.append({"ticker": t, "user_holding": user_tickers[t], "tracked_in": sources})
        else:
            only_in_tracked.append({"ticker": t, "tracked_in": sources})

    only_in_user = [
        v for t, v in sorted(user_tickers.items()) if t not in tracked_tickers
    ]
    return {
        "overlap_count": len(overlap),
        "overlap": overlap,
        "only_in_tracked_count": len(only_in_tracked),
        "only_in_tracked": only_in_tracked[:60],
        "only_in_user_count": len(only_in_user),
        "only_in_user": only_in_user[:60],
    }


def get_tracked_portfolios_data(
    household_id: str,
    *,
    slug: str | None = None,
) -> dict[str, Any]:
    """Read-only summary of tracked Wisdom Hatch snapshots, recent diffs, and user overlap."""
    cfg = _get_or_init_tracker_config(household_id)
    configured = cfg.get("portfolios") or list(DEFAULT_TRACKED_PORTFOLIOS)
    snapshots: list[dict[str, Any]] = []

    for entry in configured:
        s = _slugify(str(entry.get("slug") or entry.get("name") or ""))
        if slug and s != slug:
            continue
        latest = get_item(f"HH#{household_id}", f"TRACKER#{s}#LATEST")
        if latest:
            snapshots.append(
                {
                    "slug": latest.get("slug", s),
                    "name": latest.get("name", entry.get("name", s)),
                    "url": latest.get("url", entry.get("url", "")),
                    "snapshot_date": latest.get("snapshot_date", ""),
                    "synced_at": latest.get("synced_at", ""),
                    "holdings_count": int(latest.get("holdings_count") or 0),
                    "holdings": latest.get("holdings") or [],
                    "summary": latest.get("summary") or {},
                    "recent_trades": latest.get("recent_trades") or [],
                    "raw_headers": latest.get("raw_headers") or [],
                    "raw_rows": latest.get("raw_rows") or [],
                    "last_diff": latest.get("last_diff") or {},
                }
            )
        else:
            snapshots.append(
                {
                    "slug": s,
                    "name": entry.get("name", s),
                    "url": entry.get("url", ""),
                    "snapshot_date": "",
                    "synced_at": "",
                    "holdings_count": 0,
                    "holdings": [],
                    "summary": {},
                    "recent_trades": [],
                    "raw_headers": [],
                    "raw_rows": [],
                    "last_diff": {},
                }
            )

    raw_diffs = query_prefix(f"HH#{household_id}", "TRACKER_DIFF#")
    diffs = sorted(raw_diffs, key=lambda d: str(d.get("detected_at") or ""), reverse=True)
    if slug:
        diffs = [d for d in diffs if d.get("slug") == slug]

    return {
        "last_sync_at": str(cfg.get("last_sync_at") or ""),
        "last_status": str(cfg.get("last_status") or "not_configured"),
        "last_error": str(cfg.get("last_error") or ""),
        "portfolios": snapshots,
        "recent_diffs": [
            {
                "slug": d.get("slug"),
                "name": d.get("name"),
                "detected_at": d.get("detected_at"),
                "snapshot_date": d.get("snapshot_date"),
                "added": d.get("added") or [],
                "removed": d.get("removed") or [],
                "changed": d.get("changed") or [],
            }
            for d in diffs[:20]
        ],
        "comparison": _compute_user_overlap(household_id, snapshots),
    }


def build_research_brief(
    ctx: AuthContext,
    *,
    ticker: str = "",
    q: str = "",
    limit: int = 20,
) -> dict[str, Any]:
    """Unified agentic research context: tracked allocations + user holdings + WhatsApp/Brain KB."""
    clean_ticker = re.sub(r"[^A-Z0-9.]+", "", ticker.upper())
    needle = (q or clean_ticker).strip().lower()

    tracked = get_tracked_portfolios_data(ctx.household_id)
    matching_tracked: list[dict[str, Any]] = []
    matching_trades: list[dict[str, Any]] = []
    for snap in tracked["portfolios"]:
        for h in snap.get("holdings") or []:
            h_ticker = str(h.get("ticker") or "").upper()
            h_name = str(h.get("name") or "").lower()
            if clean_ticker and (h_ticker == clean_ticker or clean_ticker in h_ticker):
                matching_tracked.append({"portfolio": snap["name"], "slug": snap["slug"], **h})
            elif not clean_ticker and needle and (needle in h_name or needle in h_ticker.lower()):
                matching_tracked.append({"portfolio": snap["name"], "slug": snap["slug"], **h})
        for tr in snap.get("recent_trades") or []:
            tr_ticker = str(tr.get("ticker") or "").upper()
            tr_text = str(tr.get("content") or "").lower()
            if (clean_ticker and tr_ticker == clean_ticker) or (
                not clean_ticker and needle and (needle in tr_text or needle in tr_ticker.lower())
            ):
                matching_trades.append({"portfolio": snap["name"], "slug": snap["slug"], **tr})

    matching_diffs: list[dict[str, Any]] = []
    for d in tracked["recent_diffs"]:
        if not needle:
            matching_diffs.append(d)
            continue
        blob = str(d).lower()
        if needle in blob:
            matching_diffs.append(d)

    # User's own holdings matching ticker/query
    user_holdings: list[dict[str, Any]] = []
    for h in _list_all_household_holdings(ctx.household_id):
        ht = str(h.get("ticker") or "").upper()
        hn = str(h.get("name") or "").lower()
        if (clean_ticker and (ht == clean_ticker or ht.startswith(f"{clean_ticker}."))) or (
            needle and (needle in ht.lower() or needle in hn)
        ):
            user_holdings.append(
                {
                    "ticker": ht,
                    "name": h.get("name"),
                    "shares": h.get("shares"),
                    "avg_cost": h.get("avg_cost"),
                    "currency": h.get("currency"),
                    "portfolio_id": h.get("portfolio_id"),
                }
            )

    # Matching Second Brain / WhatsApp notes & chart screenshots
    raw_brain = query_prefix(f"HH#{ctx.household_id}", "BRAIN#")
    matching_notes: list[dict[str, Any]] = []
    for item in raw_brain:
        vis = str(item.get("visibility") or "solo")
        if vis == "solo" and str(item.get("owner_id") or "") != ctx.user_id:
            continue
        if str(item.get("status") or "") == "archived":
            continue
        meta = item.get("metadata") if isinstance(item.get("metadata"), dict) else {}
        text_blob = " ".join(
            [
                str(item.get("title") or ""),
                str(item.get("content") or ""),
                " ".join(str(t) for t in (item.get("tags") or [])),
                " ".join(str(k) for k in (item.get("search_keywords") or [])),
                " ".join(str(t) for t in (meta.get("tickers") or [])),
            ]
        )
        # Also run deterministic extraction on older items not yet backfilled
        signals = extract_research_signals(text_blob)
        all_tickers = set(str(t).upper() for t in (meta.get("tickers") or [])) | set(
            signals["tickers"]
        )

        is_match = False
        if not needle:
            is_match = item.get("source") == "whatsapp" or bool(all_tickers)
        elif clean_ticker and clean_ticker in all_tickers:
            is_match = True
        elif needle in text_blob.lower():
            is_match = True

        if is_match:
            matching_notes.append(item)

    matching_notes.sort(key=lambda x: str(x.get("created_at") or ""), reverse=True)
    enriched_notes = attach_presigned_urls(matching_notes[: max(1, min(limit, 50))])

    return {
        "ticker": clean_ticker or None,
        "query": q or None,
        "user_holdings": user_holdings,
        "tracked_allocations": matching_tracked,
        "recent_tracked_trades": matching_trades[:20],
        "recent_allocation_diffs": matching_diffs[:10],
        "research_notes_count": len(matching_notes),
        "research_notes": [
            {
                "id": it.get("id"),
                "type": it.get("type"),
                "title": it.get("title"),
                "content": it.get("content"),
                "date": it.get("date"),
                "source": it.get("source"),
                "tags": it.get("tags") or [],
                "tickers": (it.get("metadata") or {}).get("tickers")
                or extract_research_signals(
                    f"{it.get('title', '')} {it.get('content', '')}"
                )["tickers"],
                "attachments": (it.get("metadata") or {}).get("attachments") or [],
                "created_at": it.get("created_at"),
            }
            for it in enriched_notes
        ],
    }


# ── API Schemas & Routes ──────────────────────────────────────────────────────
class TrackedPortfolioInput(BaseModel):
    slug: str = Field(default="", max_length=64)
    name: str = Field(min_length=1, max_length=120)
    url: str = Field(min_length=10, max_length=500)
    enabled: bool = True


class TrackerConfigUpdate(BaseModel):
    enabled: bool | None = None
    username: str | None = Field(default=None, max_length=200)
    password: str | None = Field(default=None, max_length=300)
    portfolios: list[TrackedPortfolioInput] | None = None


@router.get("/trackers/config")
def get_tracker_config(
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    _require_browser_session(request)
    cfg = _get_or_init_tracker_config(ctx.household_id)
    return _sanitize_tracker_config(cfg)


@router.put("/trackers/config")
def update_tracker_config(
    payload: TrackerConfigUpdate,
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    _require_browser_session(request)
    cfg = _get_or_init_tracker_config(ctx.household_id)

    if payload.enabled is not None:
        cfg["enabled"] = payload.enabled
    if payload.username is not None and payload.username.strip():
        cfg["username"] = payload.username.strip()
    if payload.password is not None and payload.password.strip():
        cfg["password"] = payload.password
    if payload.portfolios is not None:
        cleaned: list[dict[str, Any]] = []
        seen: set[str] = set()
        for entry in payload.portfolios:
            url = _validate_wisdomhatch_url(entry.url)
            slug = _slugify(entry.slug or urlparse(url).path.strip("/") or entry.name)
            if slug in seen:
                continue
            seen.add(slug)
            cleaned.append(
                {
                    "slug": slug,
                    "name": entry.name.strip(),
                    "url": url,
                    "enabled": entry.enabled,
                }
            )
        cfg["portfolios"] = cleaned

    cfg["updated_at"] = utc_now_iso()
    saved = put_item(cfg)
    return _sanitize_tracker_config(saved)


@router.post("/trackers/sync")
def trigger_tracker_sync(
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    _require_browser_session(request)
    return sync_wisdomhatch_for_household(ctx.household_id)


@router.get("/trackers")
def list_tracked_portfolios(
    slug: str | None = None,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """Read-only snapshots, allocation diffs, and portfolio overlap (browser & MCP)."""
    return get_tracked_portfolios_data(ctx.household_id, slug=slug)


@router.get("/research/brief")
def get_research_brief_endpoint(
    ticker: str = "",
    q: str = "",
    limit: int = 20,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """Unified research context for a ticker or topic (WhatsApp KB + Trackers + Yours)."""
    return build_research_brief(ctx, ticker=ticker, q=q, limit=limit)
