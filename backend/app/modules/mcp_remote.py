"""Remote Streamable HTTP MCP Server mounted at `/mcp` on the Arca FastAPI Lambda.

Implements the MCP Streamable HTTP specification (2025-03-26 / 2025-06-18 / 2025-11-25)
with OAuth 2.1 Bearer token auth (plus Personal API Key support) and zero HTTP loopback:
all 51 remote Arca tools execute directly in-process against DynamoDB.
"""

from __future__ import annotations

import json
import secrets
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import JSONResponse

from app.db import get_item
from app.deps import AuthContext, _ensure_user_and_household, hash_api_key
from app.models import (
    AccountTransactionCreate,
    AccountUpdate,
    BrainItemPatch,
    BrainItemUpsert,
    BrainSynthesisCommitRequest,
    CategoryRuleCreate,
    DevJobActionRequest,
    DevJobCreate,
    DocumentPatch,
    ExecutiveReviewGenerateRequest,
    ExpenseBatchUpdateRequest,
    ExpenseCommitItem,
    ExpenseCommitRequest,
    ExpenseCreate,
    ExpenseDeleteRequest,
    ExpenseUpdate,
    ExpenseUpdateItem,
    FocusSprintCreate,
    GoalContributionCreate,
    GoalNodeBatchUpsert,
    GoalNodeBinding,
    GoalNodePatch,
    GoalNodeUpsert,
    ManualTradeBulkRequest,
    ManualTradeCreate,
    MilestonePremortemUpdate,
    OrphanResolveRequest,
    PortfolioCreate,
    TradeDeleteRequest,
    TradeMoveRequest,
    TransferCreate,
    VaultSealUpsert,
)
from app.modules import (
    brain,
    dev_jobs,
    documents,
    expenses,
    focus,
    goal_map,
    goal_strategy,
    goals,
    portfolio,
    trackers,
    vault,
    wealth,
)
from app.modules.oauth import (
    DEFAULT_SCOPES,
    MCP_CORS_HEADERS,
    public_base_url,
    verify_oauth_access_token,
)
from app.services.doc_extractor import project_doc_for_mcp
from app.services.market import get_commodity_prices_per_gram, get_fx_rates

router = APIRouter(tags=["mcp"])

SUPPORTED_PROTOCOL_VERSIONS = {"2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"}
DEFAULT_PROTOCOL_VERSION = "2025-06-18"

SERVER_INSTRUCTIONS = (
    "Arca is the user's household personal finance, wealth, and Second Brain OS (UK/India/US/EU "
    "multi-currency: GBP, USD, INR, EUR). Prefer `get_daily_snapshot` for a single-call overview "
    "of net worth, current-month spend, pinned memories, open todos, and workout streaks. "
    "Prefer batch writes to minimize tool calls: use `log_expenses_bulk` for multiple expenses "
    "(including negative amounts or `is_refund=true` / `entry_type='credit'` for statement "
    "refunds), pass `items: [...]` to `update_expense` to edit/recategorize 1-50 expenses in one "
    "call, pass `expense_ids: [...]` to `delete_expense` to delete 1-50 expenses idempotently, "
    "pass `trades: [...]` to `record_trade` for multiple trades/SIPs in one call, "
    "pass `items: [...]` to `brain_upsert` for multiple memories/todos/workouts, and pass "
    "`items: [...]` to `vault_upsert` for multiple passwords. When saving to Second Brain, "
    "always include 3-8 synonym `search_keywords` for high recall. Password Vault tools "
    "(`vault_list_labels`, `vault_upsert`) are strictly write-only sealed boxes and can never "
    "read back stored passwords. For investment research, use `get_tracked_portfolios` to view "
    "tracked Wisdom Hatch portfolios & allocation diffs vs the user's holdings, and "
    "`get_research_brief` for a unified ticker/topic dossier combining tracked allocations, "
    "the user's live holdings, and forwarded WhatsApp research notes/charts. When the user asks "
    "to synthesize/prune/organize their inbox or daily raw captures, call `brain_synthesis_inbox` "
    "first, follow its returned playbook to merge threads and update existing dossiers, and commit "
    "all refined entries + archived raw IDs in one single `brain_commit_synthesis` call. "
    "When the user asks to add a new feature, fix a bug, or inspect/approve an autonomous Arca "
    "engineering build, use `request_arca_feature` (default `mode='plan_first'` for safety, or "
    "`mode='auto_pr'` for small self-contained tweaks), `list_feature_requests` to check plans/PR "
    "status, and `manage_feature_request` to approve plans or send revision feedback. "
    "For the living Goal Mind Map (4-tier hierarchy: core -> pillar -> milestone -> leaf wired "
    "to live financial goals, accounts, portfolios, net worth, workout PRs/metrics, and Second "
    "Brain todos/memories), use `get_goal_map`, `upsert_goal_node` (supports `nodes: [...]` "
    "batch creation with temporary parent refs), and `delete_goal_node`. "
    "For the Huberman Focus Execution layer (90-minute ultradian focus sprints, friction-overcome "
    "RPE logs, daily cognitive/workout overload guardrails, and Milestone Pre-Mortem recovery "
    "rules), use `log_focus_sprint`, `get_focus_telemetry`, and `update_milestone_premortem`. "
    "For HBR Strategy, Alignment Lens & Quarterly Executive Reviews (Porter 3-active-pillar "
    "trade-off gate, leading vs. lagging indicator audits, orphan Second Brain todo detection, "
    "and double-loop quarterly reviews), use `get_goal_alignment_audit`, `resolve_orphan_todo`, "
    "and `generate_executive_review` (and pass `pillar_state`, `indicator_type`, "
    "`demote_pillar_id`, or `override_rationale` to `upsert_goal_node`). "
    "For the S3-backed, facts-first Document Hub across Hardik, Saumya, Household, and Parents "
    "(Ram Khandelwal, Anuradha Khandelwal, Mataji), use `docs_search` for sub-100ms BM25 + facet "
    "lookups returning structured facts inline, `docs_get_brief` for a 1-call dossier with "
    "aggregated facts and 15-minute S3 presigned URLs, `docs_expiring` for upcoming/expired "
    "renewals, and `docs_upsert_metadata` to patch facts, facets, packets, expiry dates, "
    "sensitivity tiers (`mcp_readable` / `mcp_masked` / `vault_only`), or search keywords."
)


def _www_authenticate_header(request: Request) -> str:
    base = public_base_url(request)
    return (
        f'Bearer realm="arca-mcp", '
        f'resource_metadata="{base}/.well-known/oauth-protected-resource", '
        f'scope="{DEFAULT_SCOPES}"'
    )


def _unauthorized_response(request: Request) -> JSONResponse:
    return JSONResponse(
        status_code=401,
        content={
            "error": "unauthorized",
            "error_description": "OAuth 2.1 Bearer token or Arca API Key required.",
        },
        headers={
            **MCP_CORS_HEADERS,
            "WWW-Authenticate": _www_authenticate_header(request),
        },
    )


def _authenticate_mcp(request: Request) -> AuthContext | None:
    expected_resource = f"{public_base_url(request)}/mcp"

    # 1. Check Authorization: Bearer <oauth_token or arca_api_key>
    auth_hdr = (request.headers.get("authorization") or "").strip()
    if auth_hdr.lower().startswith("bearer "):
        tok = auth_hdr[7:].strip()
        if tok.startswith("arca_at_"):
            return verify_oauth_access_token(tok, expected_resource)
        if tok.startswith("arca_"):
            key_item = get_item(f"APIKEY#{hash_api_key(tok)}", "META")
            if key_item and not key_item.get("revoked"):
                return _ensure_user_and_household(
                    str(key_item["user_id"]),
                    str(key_item.get("email", "api-key@arca.app")),
                )

    # 2. Check X-API-Key header (for direct CLI / Antigravity / curl usage)
    x_key = (request.headers.get("x-api-key") or "").strip()
    if x_key.startswith("arca_"):
        key_item = get_item(f"APIKEY#{hash_api_key(x_key)}", "META")
        if key_item and not key_item.get("revoked"):
            return _ensure_user_and_household(
                str(key_item["user_id"]),
                str(key_item.get("email", "api-key@arca.app")),
            )

    return None


# ── Tool Registry (51 Remote Arca Tools) ─────────────────────────────────────


_GOAL_BINDING_SCHEMA: dict[str, Any] = {
    "type": "object",
    "description": "Optional live telemetry binding linking this node to an Arca entity",
    "properties": {
        "kind": {
            "type": "string",
            "enum": [
                "financial_goal",
                "account",
                "portfolio",
                "net_worth",
                "workout_pr",
                "workout_metric",
                "brain_todo",
                "brain_memory",
            ],
        },
        "entity_id": {
            "type": "string",
            "description": "Target Goal, Account, Portfolio, or Second Brain item ID",
        },
        "exercise_name": {
            "type": "string",
            "description": "Exercise name for workout_pr bindings (e.g. 'Bench Press')",
        },
        "metric": {
            "type": "string",
            "enum": [
                "balance",
                "value",
                "progress",
                "max_weight_kg",
                "max_distance_km",
                "workouts_7d",
                "workouts_30d",
                "current_streak_days",
                "total_workouts",
                "completion",
            ],
        },
        "target_value": {
            "type": "number",
            "description": "Positive numeric target for account/portfolio/net_worth/workout",
        },
        "currency": {
            "type": "string",
            "enum": ["GBP", "USD", "INR", "EUR"],
            "default": "GBP",
        },
        "todo_tag": {
            "type": "string",
            "description": "Optional tag for tag-group brain_todo bindings",
        },
    },
    "required": ["kind"],
}


def _ro_annotations() -> dict[str, bool]:
    return {
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False,
    }


def _write_annotations(idempotent: bool = False) -> dict[str, bool]:
    return {
        "readOnlyHint": False,
        "destructiveHint": False,
        "idempotentHint": idempotent,
        "openWorldHint": False,
    }


def _destructive_annotations(idempotent: bool = False) -> dict[str, bool]:
    return {
        "readOnlyHint": False,
        "destructiveHint": True,
        "idempotentHint": idempotent,
        "openWorldHint": False,
    }


TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "get_daily_snapshot",
        "description": (
            "Single-call comprehensive overview: live net worth breakdown, current-month spend "
            "totals by category, pinned Second Brain memories, open/due todos, and workout "
            "streaks/PRs. Use this instead of calling multiple read tools separately."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "scope": {"type": "string", "enum": ["household", "solo"], "default": "household"},
                "currency": {"type": "string", "enum": ["GBP", "USD", "INR"], "default": "GBP"},
                "month": {
                    "type": "string",
                    "description": "Optional YYYY-MM spend month (defaults to current UTC month)",
                },
            },
        },
        "annotations": _ro_annotations(),
    },
    {
        "name": "get_net_worth",
        "description": (
            "Get live household or personal net worth, assets, liabilities, equities, cash, "
            "physical gold, property, pension, and live FX rates."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "scope": {"type": "string", "enum": ["household", "solo"], "default": "household"},
                "currency": {"type": "string", "enum": ["GBP", "USD", "INR"], "default": "GBP"},
            },
        },
        "annotations": _ro_annotations(),
    },
    {
        "name": "list_accounts",
        "description": (
            "List all cash, savings, property, pension, physical gold/silver, and liability "
            "accounts with live balances."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "scope": {"type": "string", "enum": ["household", "solo"], "default": "household"},
            },
        },
        "annotations": _ro_annotations(),
    },
    {
        "name": "update_account_balance",
        "description": (
            "Update the balance of a cash/property/liability account, or weight_grams of a "
            "physical gold/silver account."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "account_id": {"type": "string", "description": "Account ID from list_accounts"},
                "balance": {"type": "number", "description": "New account balance"},
                "weight_grams": {
                    "type": "number",
                    "description": "New weight in grams for physical gold/silver accounts",
                },
            },
            "required": ["account_id"],
        },
        "annotations": _write_annotations(idempotent=True),
    },
    {
        "name": "get_account_ledger",
        "description": (
            "Fetch recent ledger transactions (transfers, interest, deposits) and totals for a "
            "specific account."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "account_id": {"type": "string", "description": "Account ID from list_accounts"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 30},
            },
            "required": ["account_id"],
        },
        "annotations": _ro_annotations(),
    },
    {
        "name": "log_account_transaction",
        "description": (
            "Log a ledger transaction (income, salary, interest, deposit, withdrawal, or debit) "
            "directly onto a bank/savings/liability account and automatically update its balance."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "account_id": {"type": "string", "description": "Account ID from list_accounts"},
                "amount": {
                    "type": "number",
                    "exclusiveMinimum": 0,
                    "description": "Positive transaction amount in the account's currency",
                },
                "transaction_type": {
                    "type": "string",
                    "enum": ["income", "expense", "transfer_in", "transfer_out"],
                    "default": "expense",
                },
                "category": {
                    "type": "string",
                    "default": "General",
                    "description": "Category e.g. Salary, Interest, Deposit, Bills, Withdrawal",
                },
                "description": {"type": "string", "default": ""},
                "date": {"type": "string", "description": "Optional YYYY-MM-DD date"},
            },
            "required": ["account_id", "amount"],
        },
        "annotations": _write_annotations(idempotent=False),
    },
    {
        "name": "log_transfer",
        "description": (
            "Transfer money between two accounts (automatically handles cross-currency conversion)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "from_account_id": {"type": "string"},
                "to_account_id": {"type": "string"},
                "amount": {"type": "number", "exclusiveMinimum": 0},
                "currency": {
                    "type": "string",
                    "enum": ["GBP", "USD", "INR", "EUR"],
                    "default": "GBP",
                },
                "note": {"type": "string", "default": ""},
                "date": {"type": "string", "description": "Optional YYYY-MM-DD date"},
            },
            "required": ["from_account_id", "to_account_id", "amount"],
        },
        "annotations": _write_annotations(idempotent=False),
    },
    {
        "name": "get_commodity_prices",
        "description": (
            "Get live per-gram spot prices for Physical Gold (24K, 22K, 18K) and Silver in "
            "GBP, USD, and INR."
        ),
        "inputSchema": {"type": "object", "properties": {}},
        "annotations": _ro_annotations(),
    },
    {
        "name": "list_expenses",
        "description": (
            "List expenses and refunds/credits (optionally filtered by YYYY-MM month and "
            "category) with net spend totals, gross spend, refunds total, category breakdown, "
            "and joint totals."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "month": {"type": "string", "description": "Optional YYYY-MM filter"},
                "scope": {"type": "string", "enum": ["household", "solo"], "default": "household"},
                "category": {"type": "string", "description": "Optional category filter"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 50},
            },
        },
        "annotations": _ro_annotations(),
    },
    {
        "name": "add_expense",
        "description": (
            "Log a new household or personal expense — or a refund/credit (via negative `amount`, "
            "`is_refund=true`, or `entry_type='credit'`/`'refund'`) — into Arca. If category is "
            "omitted, automatically matches household regex category rules."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "merchant": {"type": "string"},
                "amount": {
                    "type": "number",
                    "description": "Non-zero amount; negative values represent refunds/credits",
                },
                "category": {
                    "type": "string",
                    "description": "Optional category; auto-matched from rules if omitted",
                },
                "currency": {
                    "type": "string",
                    "enum": ["GBP", "USD", "INR", "EUR"],
                    "default": "GBP",
                },
                "is_joint": {"type": "boolean", "default": True},
                "is_refund": {
                    "type": "boolean",
                    "default": False,
                    "description": "Mark entry as a refund/credit (stored as negative amount)",
                },
                "entry_type": {
                    "type": "string",
                    "enum": ["expense", "credit", "refund"],
                    "description": (
                        "Optional entry type ('credit' or 'refund' stores negative amount)"
                    ),
                },
                "date": {"type": "string", "description": "Optional YYYY-MM-DD date"},
            },
            "required": ["merchant", "amount"],
        },
        "annotations": _write_annotations(idempotent=False),
    },
    {
        "name": "log_expenses_bulk",
        "description": (
            "Batch-log multiple expenses and refunds/credits in a single call with deterministic "
            "deduplication and automatic regex category-rule matching. Negative `amount` or "
            "`is_refund=true` / `entry_type='credit'` logs native statement refunds."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "items": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 200,
                    "items": {
                        "type": "object",
                        "properties": {
                            "merchant": {"type": "string"},
                            "amount": {
                                "type": "number",
                                "description": (
                                    "Non-zero amount; negative values represent refunds/credits"
                                ),
                            },
                            "date": {
                                "type": "string",
                                "description": "Optional YYYY-MM-DD date (defaults to today)",
                            },
                            "category": {
                                "type": "string",
                                "description": "Optional category; auto-matched if omitted",
                            },
                            "currency": {
                                "type": "string",
                                "enum": ["GBP", "USD", "INR", "EUR"],
                                "default": "GBP",
                            },
                            "is_joint": {"type": "boolean", "default": True},
                            "is_refund": {
                                "type": "boolean",
                                "default": False,
                                "description": "Mark as refund/credit (stored as negative amount)",
                            },
                            "entry_type": {
                                "type": "string",
                                "enum": ["expense", "credit", "refund"],
                                "description": (
                                    "Optional explicit type ('expense', 'credit', 'refund')"
                                ),
                            },
                        },
                        "required": ["merchant", "amount"],
                    },
                },
            },
            "required": ["items"],
        },
        "annotations": _write_annotations(idempotent=True),
    },
    {
        "name": "update_expense",
        "description": (
            "Edit or recategorize one expense (`expense_id`) OR a batch of 1-50 expenses "
            "(`items: [...]`) in a single call (optionally saving regex rules or toggling "
            "refund/credit status)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "items": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 50,
                    "description": (
                        "Optional batch array (1-50 items) to update/recategorize multiple "
                        "expenses in one call"
                    ),
                    "items": {
                        "type": "object",
                        "properties": {
                            "expense_id": {
                                "type": "string",
                                "description": "Expense ID from list_expenses",
                            },
                            "merchant": {"type": "string"},
                            "category": {"type": "string"},
                            "amount": {
                                "type": "number",
                                "description": "Non-zero amount (negative for refunds/credits)",
                            },
                            "is_joint": {"type": "boolean"},
                            "is_refund": {"type": "boolean"},
                            "entry_type": {
                                "type": "string",
                                "enum": ["expense", "credit", "refund"],
                            },
                            "save_rule": {"type": "boolean", "default": False},
                        },
                        "required": ["expense_id"],
                    },
                },
                "expense_id": {"type": "string", "description": "Expense ID from list_expenses"},
                "merchant": {"type": "string"},
                "category": {"type": "string"},
                "amount": {
                    "type": "number",
                    "description": "Non-zero amount (negative for refunds/credits)",
                },
                "is_joint": {"type": "boolean"},
                "is_refund": {
                    "type": "boolean",
                    "description": "Toggle refund/credit sign without re-entering amount",
                },
                "entry_type": {
                    "type": "string",
                    "enum": ["expense", "credit", "refund"],
                },
                "save_rule": {
                    "type": "boolean",
                    "default": False,
                    "description": "Save a regex auto-categorization rule for this merchant",
                },
            },
        },
        "annotations": _write_annotations(idempotent=True),
    },
    {
        "name": "delete_expense",
        "description": (
            "Delete one expense (`expense_id`) OR a batch of expenses (`expense_ids`, 1-50 IDs) "
            "idempotently (e.g. to remove duplicates or mistakes). Missing IDs are returned in "
            "`not_found_ids`."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "expense_id": {
                    "type": "string",
                    "description": "Single expense ID from list_expenses to delete",
                },
                "expense_ids": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 50,
                    "items": {"type": "string"},
                    "description": "Batch array of 1-50 expense IDs to delete in one call",
                },
            },
        },
        "annotations": _destructive_annotations(idempotent=True),
    },
    {
        "name": "list_category_rules",
        "description": "List household regex auto-categorization rules for expenses.",
        "inputSchema": {"type": "object", "properties": {}},
        "annotations": _ro_annotations(),
    },
    {
        "name": "create_category_rule",
        "description": (
            "Create a regex auto-categorization rule (also retro-applies to uncategorized "
            "expenses)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "pattern": {"type": "string"},
                "category": {"type": "string"},
            },
            "required": ["pattern", "category"],
        },
        "annotations": _write_annotations(idempotent=False),
    },
    {
        "name": "get_portfolios",
        "description": (
            "Get all equity portfolios and live-quoted holdings with unrealized P&L and weights."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "currency": {"type": "string", "enum": ["GBP", "USD", "INR"], "default": "GBP"},
                "scope": {"type": "string", "enum": ["household", "solo"], "default": "household"},
            },
        },
        "annotations": _ro_annotations(),
    },
    {
        "name": "create_portfolio",
        "description": (
            "Create a new equity/investment portfolio in Arca (e.g. ISA, GIA, RSU, Pension, "
            "or broker account) so holdings and trades can be tracked under it."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "description": (
                        "Portfolio display name (e.g. 'Trading 212 ISA', 'Vanguard SIPP')"
                    ),
                },
                "broker": {
                    "type": "string",
                    "default": "Manual",
                    "description": "Broker or institution name (e.g. 'Trading 212', 'Schwab')",
                },
            },
            "required": ["name"],
        },
        "annotations": _write_annotations(idempotent=False),
    },
    {
        "name": "get_portfolio_analytics",
        "description": (
            "Get institutional quant analytics: TWR vs S&P/NASDAQ/FTSE, XIRR, PME, "
            "Sharpe/Sortino, realized P&L, and UK Tax summary."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "portfolio_id": {"type": "string", "default": "all"},
                "horizon": {"type": "string", "enum": ["all", "1y"], "default": "all"},
                "currency": {"type": "string", "enum": ["GBP", "USD", "INR"], "default": "GBP"},
                "scope": {"type": "string", "enum": ["household", "solo"], "default": "household"},
            },
        },
        "annotations": _ro_annotations(),
    },
    {
        "name": "get_uk_tax_summary",
        "description": (
            "Get current UK Tax Year (6 Apr - 5 Apr) ISA £20k allowance and Taxable CGT £3k "
            "summary."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "currency": {"type": "string", "enum": ["GBP", "USD", "INR"], "default": "GBP"},
                "scope": {"type": "string", "enum": ["household", "solo"], "default": "household"},
            },
        },
        "annotations": _ro_annotations(),
    },
    {
        "name": "list_trades",
        "description": (
            "Fetch paginated BUY, SELL, DEPOSIT, and DIVIDEND trade history across portfolios."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "portfolio_id": {"type": "string", "default": "all"},
                "action": {
                    "type": "string",
                    "enum": ["all", "buy", "sell", "deposit", "dividend"],
                    "default": "all",
                },
                "search": {"type": "string", "default": ""},
                "page": {"type": "integer", "minimum": 1, "default": 1},
                "page_size": {"type": "integer", "minimum": 1, "maximum": 100, "default": 25},
                "currency": {"type": "string", "enum": ["GBP", "USD", "INR"], "default": "GBP"},
                "scope": {"type": "string", "enum": ["household", "solo"], "default": "household"},
            },
        },
        "annotations": _ro_annotations(),
    },
    {
        "name": "record_trade",
        "description": (
            "Record one manual BUY, SELL, DEPOSIT, WITHDRAW, or DIVIDEND — OR pass `trades: [...]` "
            "(up to 100 trades) to record multiple trades/SIPs in a portfolio in ONE single call "
            "(automatically sorted chronologically; updates holdings & realized P&L; supports "
            "optional broker `external_id` for idempotent deduplication)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "portfolio_id": {"type": "string"},
                "trades": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 100,
                    "description": (
                        "Optional batch array (1-100 trades) to record multiple trades in one call "
                        "instead of calling record_trade repeatedly"
                    ),
                    "items": {
                        "type": "object",
                        "properties": {
                            "action": {
                                "type": "string",
                                "enum": ["buy", "sell", "deposit", "withdraw", "dividend"],
                            },
                            "currency": {
                                "type": "string",
                                "enum": ["GBP", "USD", "INR", "EUR"],
                                "default": "USD",
                            },
                            "ticker": {"type": "string", "default": ""},
                            "name": {"type": "string", "default": ""},
                            "shares": {"type": "number", "default": 0.0},
                            "price": {"type": "number", "default": 0.0},
                            "total": {"type": "number", "default": 0.0},
                            "executed_at": {
                                "type": "string",
                                "description": "Optional YYYY-MM-DD date",
                            },
                            "external_id": {
                                "type": "string",
                                "description": (
                                    "Optional broker fill/transaction ID (e.g. Trading 212 "
                                    "EOF62706275901) for idempotent deduplication"
                                ),
                            },
                        },
                        "required": ["action"],
                    },
                },
                "action": {
                    "type": "string",
                    "enum": ["buy", "sell", "deposit", "withdraw", "dividend"],
                },
                "currency": {
                    "type": "string",
                    "enum": ["GBP", "USD", "INR", "EUR"],
                    "default": "USD",
                },
                "ticker": {"type": "string", "default": ""},
                "name": {"type": "string", "default": ""},
                "shares": {"type": "number", "default": 0.0},
                "price": {"type": "number", "default": 0.0},
                "total": {"type": "number", "default": 0.0},
                "executed_at": {"type": "string", "description": "Optional YYYY-MM-DD date"},
                "external_id": {
                    "type": "string",
                    "description": (
                        "Optional broker fill/transaction ID (e.g. Trading 212 EOF62706275901) "
                        "for idempotent deduplication"
                    ),
                },
            },
            "required": ["portfolio_id"],
        },
        "annotations": _write_annotations(idempotent=False),
    },
    {
        "name": "delete_trade",
        "description": (
            "Delete one trade (`trade_id`) OR a batch of trades (`trade_ids`, 1-50 IDs) from a "
            "portfolio and deterministically recompute holdings (shares, avg_cost, cost_basis), "
            "realized P&L, and dividends from the remaining chronological ledger. Idempotent: "
            "missing IDs are returned in `not_found_ids`."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "portfolio_id": {"type": "string", "description": "Target portfolio ID"},
                "trade_id": {
                    "type": "string",
                    "description": "Single trade ID from list_trades to delete",
                },
                "trade_ids": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 50,
                    "items": {"type": "string"},
                    "description": "Batch array of 1-50 trade IDs to delete in one call",
                },
            },
            "required": ["portfolio_id"],
        },
        "annotations": _destructive_annotations(idempotent=True),
    },
    {
        "name": "move_trade",
        "description": (
            "Move 1-50 trades from `source_portfolio_id` to `target_portfolio_id` (preserving "
            "executed_at, action, ticker, shares, price, currency, total, and external_id) and "
            "deterministically recompute holdings, realized P&L, and dividends on BOTH portfolios."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "source_portfolio_id": {
                    "type": "string",
                    "description": "Portfolio ID currently holding the trade(s)",
                },
                "target_portfolio_id": {
                    "type": "string",
                    "description": "Destination portfolio ID (must differ from source)",
                },
                "trade_ids": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 50,
                    "items": {"type": "string"},
                    "description": "1-50 trade IDs to move from source to target portfolio",
                },
            },
            "required": ["source_portfolio_id", "target_portfolio_id", "trade_ids"],
        },
        "annotations": _write_annotations(idempotent=False),
    },
    {
        "name": "list_goals",
        "description": (
            "List all household financial goals including live-linked accounts and portfolios."
        ),
        "inputSchema": {"type": "object", "properties": {}},
        "annotations": _ro_annotations(),
    },
    {
        "name": "log_goal_contribution",
        "description": (
            "Record a contribution toward a household financial goal and update its saved amount."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "goal_id": {"type": "string", "description": "Goal ID from list_goals"},
                "amount": {"type": "number", "exclusiveMinimum": 0},
                "currency": {
                    "type": "string",
                    "enum": ["GBP", "USD", "INR", "EUR"],
                    "default": "GBP",
                },
                "note": {"type": "string", "default": ""},
                "date": {"type": "string", "description": "Optional YYYY-MM-DD date"},
            },
            "required": ["goal_id", "amount"],
        },
        "annotations": _write_annotations(idempotent=False),
    },
    {
        "name": "brain_briefing",
        "description": (
            "Get a 1-call Second Brain context snapshot: pinned core memories, open/due todos, "
            "recent workouts, and deterministic workout streaks & exercise PRs."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "scope": {"type": "string", "enum": ["household", "solo"], "default": "household"},
            },
        },
        "annotations": _ro_annotations(),
    },
    {
        "name": "brain_search",
        "description": (
            "Search and filter the Second Brain knowledge base across memories, todos, workouts, "
            "and notes using ranked BM25 + keyword search and structured filters."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "default": "", "description": "Search query text"},
                "type": {
                    "type": "string",
                    "enum": ["memory", "todo", "workout", "note"],
                    "description": "Optional entry type filter",
                },
                "status": {
                    "type": "string",
                    "enum": ["active", "open", "done", "archived"],
                    "description": "Optional status filter (e.g. 'open' for active todos)",
                },
                "tags": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional list of tags (all must match)",
                },
                "date_from": {"type": "string", "description": "Optional YYYY-MM-DD lower bound"},
                "date_to": {"type": "string", "description": "Optional YYYY-MM-DD upper bound"},
                "pinned": {"type": "boolean", "description": "Optional filter for pinned items"},
                "scope": {"type": "string", "enum": ["household", "solo"], "default": "household"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 30},
            },
        },
        "annotations": _ro_annotations(),
    },
    {
        "name": "brain_upsert",
        "description": (
            "Create or update one OR multiple Second Brain items (memories, todos, workouts, "
            "notes) in a single call. For a batch write, pass `items: [...]` (up to 50 items). "
            "For a single item, omit `id` to create (requires `title`) or pass `id` to patch "
            "(e.g. mark a todo `status='done'`, pin/archive a memory). Always supply 3-8 "
            "`search_keywords` synonyms on create for strong recall."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "items": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 50,
                    "description": (
                        "Optional batch array (1-50 items) to create/update multiple memories, "
                        "todos, or workouts in one call"
                    ),
                    "items": {
                        "type": "object",
                        "properties": {
                            "id": {"type": "string"},
                            "type": {
                                "type": "string",
                                "enum": ["memory", "todo", "workout", "note"],
                                "default": "memory",
                            },
                            "title": {"type": "string"},
                            "content": {"type": "string"},
                            "status": {
                                "type": "string",
                                "enum": ["active", "open", "done", "archived"],
                            },
                            "date": {"type": "string"},
                            "pinned": {"type": "boolean"},
                            "tags": {"type": "array", "items": {"type": "string"}},
                            "search_keywords": {"type": "array", "items": {"type": "string"}},
                            "visibility": {
                                "type": "string",
                                "enum": ["solo", "household"],
                                "default": "solo",
                            },
                            "metadata": {
                                "type": "object",
                                "properties": {
                                    "priority": {
                                        "type": "string",
                                        "enum": ["low", "medium", "high"],
                                    },
                                    "recurrence": {
                                        "type": "string",
                                        "enum": ["daily", "weekly", "monthly"],
                                    },
                                    "workout_type": {
                                        "type": "string",
                                        "enum": [
                                            "strength",
                                            "run",
                                            "cardio",
                                            "mobility",
                                            "sport",
                                            "other",
                                        ],
                                    },
                                    "duration_min": {"type": "integer", "minimum": 1},
                                    "rpe": {"type": "integer", "minimum": 1, "maximum": 10},
                                    "calories": {"type": "integer", "minimum": 1},
                                    "exercises": {
                                        "type": "array",
                                        "items": {
                                            "type": "object",
                                            "properties": {
                                                "name": {"type": "string"},
                                                "sets": {"type": "integer", "minimum": 1},
                                                "reps": {"type": "integer", "minimum": 1},
                                                "weight_kg": {"type": "number", "minimum": 0},
                                                "distance_km": {"type": "number", "minimum": 0},
                                                "duration_sec": {"type": "integer", "minimum": 1},
                                                "notes": {"type": "string"},
                                            },
                                            "required": ["name"],
                                        },
                                    },
                                },
                            },
                        },
                    },
                },
                "id": {"type": "string", "description": "Existing item ID to update/patch"},
                "type": {
                    "type": "string",
                    "enum": ["memory", "todo", "workout", "note"],
                    "default": "memory",
                },
                "title": {"type": "string", "description": "Required when creating a new item"},
                "content": {"type": "string", "description": "Markdown details or notes"},
                "status": {
                    "type": "string",
                    "enum": ["active", "open", "done", "archived"],
                },
                "date": {
                    "type": "string",
                    "description": "Optional YYYY-MM-DD (due date for todos, date for workouts)",
                },
                "pinned": {"type": "boolean", "description": "Pin core facts for brain_briefing"},
                "tags": {"type": "array", "items": {"type": "string"}},
                "search_keywords": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "3-8 related terms/synonyms for better future recall",
                },
                "visibility": {
                    "type": "string",
                    "enum": ["solo", "household"],
                    "default": "solo",
                },
                "metadata": {
                    "type": "object",
                    "description": "Structured fields for todos or workouts",
                    "properties": {
                        "priority": {
                            "type": "string",
                            "enum": ["low", "medium", "high"],
                            "description": "Todo priority",
                        },
                        "recurrence": {
                            "type": "string",
                            "enum": ["daily", "weekly", "monthly"],
                            "description": "Optional todo recurrence",
                        },
                        "workout_type": {
                            "type": "string",
                            "enum": ["strength", "run", "cardio", "mobility", "sport", "other"],
                        },
                        "duration_min": {"type": "integer", "minimum": 1},
                        "rpe": {"type": "integer", "minimum": 1, "maximum": 10},
                        "calories": {"type": "integer", "minimum": 1},
                        "exercises": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "name": {"type": "string"},
                                    "sets": {"type": "integer", "minimum": 1},
                                    "reps": {"type": "integer", "minimum": 1},
                                    "weight_kg": {"type": "number", "minimum": 0},
                                    "distance_km": {"type": "number", "minimum": 0},
                                    "duration_sec": {"type": "integer", "minimum": 1},
                                    "notes": {"type": "string"},
                                },
                                "required": ["name"],
                            },
                        },
                    },
                },
            },
        },
        "annotations": _write_annotations(idempotent=True),
    },
    {
        "name": "brain_delete",
        "description": "Permanently delete a Second Brain item by id.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "id": {"type": "string", "description": "Item ID from brain_search or briefing"},
            },
            "required": ["id"],
        },
        "annotations": _destructive_annotations(idempotent=True),
    },
    {
        "name": "vault_list_labels",
        "description": (
            "List non-secret labels and IDs in the user's zero-knowledge Password Vault "
            "(returns NO usernames, NO passwords, NO notes — safe for finding an existing "
            "entry to update)."
        ),
        "inputSchema": {"type": "object", "properties": {}},
        "annotations": _ro_annotations(),
    },
    {
        "name": "vault_upsert",
        "description": (
            "Write-only sealed encryption into the user's zero-knowledge Password Vault. "
            "Encrypts one credential OR a batch (`items: [...]`, up to 50) using the user's "
            "RSA-OAEP public key so ONLY the user's unlocked browser can decrypt it. Creates a "
            "new entry or updates an existing entry by matching `id` or case-insensitive `label`. "
            "Never reads or echoes back passwords."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "items": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 50,
                    "description": (
                        "Optional batch array (1-50 credentials) to seal multiple logins in "
                        "one call"
                    ),
                    "items": {
                        "type": "object",
                        "properties": {
                            "id": {"type": "string"},
                            "label": {"type": "string"},
                            "password": {"type": "string"},
                            "username": {"type": "string", "default": ""},
                            "url": {"type": "string", "default": ""},
                            "category": {"type": "string", "default": "Login"},
                            "notes": {"type": "string", "default": ""},
                        },
                        "required": ["label", "password"],
                    },
                },
                "id": {
                    "type": "string",
                    "description": "Optional existing vault entry ID from vault_list_labels",
                },
                "label": {
                    "type": "string",
                    "description": "Service or account name (e.g. 'Netflix', 'HM Revenue')",
                },
                "password": {
                    "type": "string",
                    "description": "Password or secret value to seal with user's public key",
                },
                "username": {
                    "type": "string",
                    "default": "",
                    "description": "Optional login email or username",
                },
                "url": {
                    "type": "string",
                    "default": "",
                    "description": "Optional website URL",
                },
                "category": {
                    "type": "string",
                    "default": "Login",
                    "description": "Category e.g. Login, Finance, Travel, Work, Wi-Fi, Card",
                },
                "notes": {
                    "type": "string",
                    "default": "",
                    "description": "Optional encrypted notes or recovery hints",
                },
            },
        },
        "annotations": _write_annotations(idempotent=True),
    },
    {
        "name": "get_tracked_portfolios",
        "description": (
            "Read tracked external investment portfolios (e.g. Akshat US Portfolio & Smart SIP "
            "from Wisdom Hatch), their latest parsed holdings & weights, recent allocation diffs "
            "(added/removed/rebalanced), and overlap comparison against the user's live holdings."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "slug": {
                    "type": "string",
                    "description": (
                        "Optional tracker slug (e.g. 'akshat-us-portfolio' or 'akshat-fund2'). "
                        "Omit to fetch all tracked portfolios."
                    ),
                },
            },
        },
        "annotations": _ro_annotations(),
    },
    {
        "name": "get_research_brief",
        "description": (
            "Single-call investment research dossier for a ticker (e.g. 'AVGO', 'META', 'BTC') "
            "or topic (e.g. 'indian stocks', 'valuation'). Aggregates the user's own holdings, "
            "tracked Wisdom Hatch allocations & recent changes, and all matching WhatsApp "
            "research notes & chart image URLs."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "ticker": {
                    "type": "string",
                    "description": "Optional stock/ETF/crypto ticker symbol (e.g. 'AVGO', 'BTC')",
                },
                "q": {
                    "type": "string",
                    "description": "Optional keyword or theme query (e.g. 'valuation', 'india')",
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 50,
                    "default": 20,
                    "description": "Max research notes to return",
                },
            },
        },
        "annotations": _ro_annotations(),
    },
    {
        "name": "brain_synthesis_inbox",
        "description": (
            "Fetch all unsynthesized raw captures (WhatsApp forwards, photos, daily dumps) "
            "alongside existing distilled Second Brain dossiers, recent Wisdom Hatch trades, "
            "and a built-in synthesis playbook. Call this before `brain_commit_synthesis`."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "include_recent_days": {
                    "type": "integer",
                    "minimum": 0,
                    "maximum": 30,
                    "default": 0,
                    "description": (
                        "Optional: also include non-distilled web/quick notes created in the "
                        "last N days (0 = pending raw/WhatsApp captures only)"
                    ),
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 100,
                    "default": 50,
                    "description": "Max pending raw items to return",
                },
            },
        },
        "annotations": _ro_annotations(),
    },
    {
        "name": "brain_commit_synthesis",
        "description": (
            "Atomically commit synthesized Second Brain knowledge in one batch call: create or "
            "incrementally update living dossiers/todos/memories (`upserts`), archive synthesized "
            "raw items as verbatim references (`archive_raw_ids`), and prune junk/noise "
            "(`prune_noise_ids`). S3 photo attachments from `source_refs` are carried over "
            "automatically."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "upserts": {
                    "type": "array",
                    "maxItems": 30,
                    "description": "Distilled dossiers, memories, notes, or todos to create/update",
                    "items": {
                        "type": "object",
                        "properties": {
                            "id": {
                                "type": "string",
                                "description": (
                                    "Existing dossier ID from brain_synthesis_inbox to update "
                                    "incrementally; omit to create a new entry"
                                ),
                            },
                            "type": {
                                "type": "string",
                                "enum": ["memory", "todo", "workout", "note"],
                                "default": "memory",
                            },
                            "title": {"type": "string"},
                            "content": {"type": "string"},
                            "date": {"type": "string"},
                            "pinned": {"type": "boolean", "default": False},
                            "tags": {"type": "array", "items": {"type": "string"}},
                            "search_keywords": {"type": "array", "items": {"type": "string"}},
                            "visibility": {
                                "type": "string",
                                "enum": ["solo", "household"],
                                "default": "solo",
                            },
                            "tickers": {"type": "array", "items": {"type": "string"}},
                            "sentiment": {
                                "type": "string",
                                "enum": ["bullish", "bearish", "cautious", "neutral", "none"],
                            },
                            "priority": {
                                "type": "string",
                                "enum": ["low", "medium", "high"],
                            },
                            "recurrence": {
                                "type": "string",
                                "enum": ["daily", "weekly", "monthly"],
                            },
                            "source_refs": {
                                "type": "array",
                                "items": {"type": "string"},
                                "description": "Raw item IDs contributing to this distilled entry",
                            },
                            "carry_attachments": {
                                "type": "boolean",
                                "default": True,
                                "description": "Copy S3 image/doc refs from source_refs",
                            },
                        },
                        "required": ["title", "content"],
                    },
                },
                "archive_raw_ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Raw item IDs to move into verbatim Raw References archive",
                },
                "prune_noise_ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Pure noise/junk raw item IDs (e.g. 'test', empty greetings)",
                },
                "summary": {
                    "type": "string",
                    "description": "Brief 1-line summary of this synthesis run",
                },
            },
        },
        "annotations": _write_annotations(idempotent=True),
    },
    {
        "name": "request_arca_feature",
        "description": (
            "Queue a new feature, UI improvement, MCP tool, or bug fix to be planned and "
            "implemented autonomously for Arca by the configured worker runner (Mac Antigravity "
            "CLI or future cloud/CI runner). Defaults to `mode='plan_first'` so the runner "
            "drafts a plan for approval before opening a PR; use `mode='auto_pr'` for small "
            "low-risk changes."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "title": {
                    "type": "string",
                    "description": "Short feature or fix title (3-180 chars)",
                },
                "description": {
                    "type": "string",
                    "description": "Detailed requirements, UX behavior, and technical context",
                },
                "rationale": {
                    "type": "string",
                    "default": "",
                    "description": "Why this feature matters and what user problem it solves",
                },
                "acceptance_criteria": {
                    "type": "array",
                    "maxItems": 20,
                    "items": {"type": "string"},
                    "description": "Concrete, verifiable acceptance criteria checklist",
                },
                "scope": {
                    "type": "array",
                    "maxItems": 6,
                    "items": {
                        "type": "string",
                        "enum": ["backend", "frontend", "mcp", "infra", "docs", "worker"],
                    },
                    "description": "Affected layers of Arca",
                },
                "mode": {
                    "type": "string",
                    "enum": ["plan_first", "auto_pr"],
                    "default": "plan_first",
                    "description": (
                        "'plan_first' stops for approval after planning; 'auto_pr' implements and "
                        "opens a PR immediately"
                    ),
                },
                "priority": {
                    "type": "string",
                    "enum": ["low", "medium", "high"],
                    "default": "medium",
                },
                "allow_protected_paths": {
                    "type": "boolean",
                    "default": False,
                    "description": (
                        "Must remain false unless explicitly authorizing edits to auth/vault/OIDC"
                    ),
                },
            },
            "required": ["title", "description"],
        },
        "annotations": _write_annotations(idempotent=False),
    },
    {
        "name": "list_feature_requests",
        "description": (
            "List queued, planning, awaiting-approval, building, or PR-open Arca feature jobs, "
            "or pass `job_id` to inspect a single job's full Markdown plan, PR URL, revision "
            "notes, and audit log."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "job_id": {
                    "type": "string",
                    "description": (
                        "Optional specific feature job ID (e.g. feat_abc123) for full detail"
                    ),
                },
                "status": {
                    "type": "string",
                    "description": (
                        "Optional comma-separated status filter (queued, planning, "
                        "awaiting_approval, approved, building, pr_open, needs_revision, "
                        "completed, failed, cancelled)"
                    ),
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 50,
                    "default": 20,
                },
            },
        },
        "annotations": _ro_annotations(),
    },
    {
        "name": "manage_feature_request",
        "description": (
            "Control an Arca feature job lifecycle: `approve` a plan to begin coding, "
            "`request_revision` with feedback comment on a plan or open PR, `requeue` a failed "
            "job, `cancel`, or mark `complete` after merging."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "job_id": {
                    "type": "string",
                    "description": "Feature job ID from list_feature_requests",
                },
                "action": {
                    "type": "string",
                    "enum": ["approve", "request_revision", "cancel", "requeue", "complete"],
                },
                "comment": {
                    "type": "string",
                    "default": "",
                    "description": "Feedback or instructions (required for request_revision)",
                },
                "allow_protected_paths": {
                    "type": "boolean",
                    "description": (
                        "Optional explicit override to allow editing protected security files"
                    ),
                },
            },
            "required": ["job_id", "action"],
        },
        "annotations": _write_annotations(idempotent=False),
    },
    {
        "name": "get_goal_map",
        "description": (
            "Get the user's live-resolved Goal Mind Map (4-tier hierarchy: core -> pillar -> "
            "milestone -> leaf) with automatic Telemetry Lens progress rings from bound financial "
            "goals, accounts, portfolios, net worth, workout PRs/streaks, and Second Brain "
            "todos/memories, plus computed pillar health rings (green/amber/red)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "scope": {"type": "string", "enum": ["household", "solo"], "default": "household"},
                "currency": {
                    "type": "string",
                    "enum": ["GBP", "USD", "INR", "EUR"],
                    "default": "GBP",
                },
                "lens": {
                    "type": "string",
                    "enum": ["telemetry", "focus", "alignment"],
                    "default": "telemetry",
                },
            },
        },
        "annotations": _ro_annotations(),
    },
    {
        "name": "upsert_goal_node",
        "description": (
            "Create or update one Goal Mind Map node OR a batch (`nodes: [...]`, 1-25 nodes) in "
            "one call, and wire live telemetry bindings to Arca goals, accounts, portfolios, "
            "net worth, workout PRs/metrics, or Second Brain todos/memories. In batch mode, "
            "temporary placeholder IDs (e.g. 'tmp_core') can be referenced as `parent_id` by "
            "subsequent nodes in the same array."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "nodes": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 25,
                    "description": (
                        "Optional batch array (1-25 nodes) to create/update a branch in one call"
                    ),
                    "items": {
                        "type": "object",
                        "properties": {
                            "id": {"type": "string"},
                            "tier": {
                                "type": "string",
                                "enum": ["core", "pillar", "milestone", "leaf"],
                            },
                            "parent_id": {"type": "string"},
                            "title": {"type": "string"},
                            "description": {"type": "string", "default": ""},
                            "status": {
                                "type": "string",
                                "enum": ["active", "completed", "paused", "archived"],
                                "default": "active",
                            },
                            "visibility": {
                                "type": "string",
                                "enum": ["solo", "household"],
                                "default": "solo",
                            },
                            "due_date": {
                                "type": "string",
                                "description": "Optional YYYY-MM-DD target date",
                            },
                            "sort_order": {"type": "integer", "default": 0},
                            "color": {"type": "string"},
                            "binding": _GOAL_BINDING_SCHEMA,
                            "likely_failure_point": {
                                "type": "string",
                                "description": "Milestone pre-mortem: most likely point of failure",
                            },
                            "recovery_rule": {
                                "type": "string",
                                "description": "Milestone pre-mortem: immediate recovery rule",
                            },
                            "friction_level": {
                                "type": "string",
                                "enum": ["low", "medium", "high"],
                                "default": "medium",
                            },
                            "scheduled_date": {
                                "type": "string",
                                "description": "Optional YYYY-MM-DD date for ultradian planning",
                            },
                            "estimated_sprints": {
                                "type": "integer",
                                "minimum": 1,
                                "maximum": 20,
                                "default": 1,
                            },
                            "pillar_state": {
                                "type": "string",
                                "enum": ["active", "maintenance", "archived"],
                                "default": "active",
                                "description": (
                                    "Porter branch state for pillars (max 3 active soft cap)"
                                ),
                            },
                            "indicator_type": {
                                "type": "string",
                                "enum": ["lagging", "leading", "unclassified"],
                                "description": (
                                    "Leading vs. lagging classification (milestones default to "
                                    "lagging; leaves default to leading)"
                                ),
                            },
                            "demote_pillar_id": {
                                "type": "string",
                                "description": (
                                    "Existing active pillar ID to move to maintenance mode when "
                                    "activating a 4th active pillar"
                                ),
                            },
                            "override_rationale": {
                                "type": "string",
                                "description": (
                                    "Explicit rationale (min 5 chars) to override the 3-active-"
                                    "pillar Porter soft cap"
                                ),
                            },
                        },
                        "required": ["tier", "title"],
                    },
                },
                "id": {"type": "string", "description": "Existing node ID to update/patch"},
                "tier": {
                    "type": "string",
                    "enum": ["core", "pillar", "milestone", "leaf"],
                    "description": "Node tier (required when creating a new node)",
                },
                "parent_id": {
                    "type": "string",
                    "description": "Parent node ID (omit for core or top-level pillar)",
                },
                "title": {
                    "type": "string",
                    "description": "Node title (required when creating a new node)",
                },
                "description": {"type": "string"},
                "status": {
                    "type": "string",
                    "enum": ["active", "completed", "paused", "archived"],
                },
                "visibility": {
                    "type": "string",
                    "enum": ["solo", "household"],
                },
                "due_date": {"type": "string", "description": "Optional YYYY-MM-DD target date"},
                "sort_order": {"type": "integer"},
                "color": {"type": "string", "description": "Optional accent hex color"},
                "binding": _GOAL_BINDING_SCHEMA,
                "likely_failure_point": {
                    "type": "string",
                    "description": "Milestone pre-mortem: most likely point of failure",
                },
                "recovery_rule": {
                    "type": "string",
                    "description": "Milestone pre-mortem: immediate recovery rule",
                },
                "friction_level": {
                    "type": "string",
                    "enum": ["low", "medium", "high"],
                    "description": "Cognitive friction level for Leaf Nodes",
                },
                "scheduled_date": {
                    "type": "string",
                    "description": "Optional YYYY-MM-DD scheduled execution date",
                },
                "estimated_sprints": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 20,
                    "description": "Estimated 90-minute ultradian sprints required",
                },
                "pillar_state": {
                    "type": "string",
                    "enum": ["active", "maintenance", "archived"],
                    "description": (
                        "Porter branch state for pillar nodes (soft cap of 3 active pillars)"
                    ),
                },
                "indicator_type": {
                    "type": "string",
                    "enum": ["lagging", "leading", "unclassified"],
                    "description": (
                        "Classify milestone/leaf as lagging outcome or controllable leading input"
                    ),
                },
                "demote_pillar_id": {
                    "type": "string",
                    "description": (
                        "Existing active pillar ID to move to maintenance mode to fund a 4th "
                        "active pillar"
                    ),
                },
                "override_rationale": {
                    "type": "string",
                    "description": (
                        "Explicit rationale (min 5 chars) to override the 3-active-pillar cap"
                    ),
                },
                "clear_binding": {
                    "type": "boolean",
                    "default": False,
                    "description": "Set true when updating an existing node to remove its binding",
                },
            },
        },
        "annotations": _write_annotations(idempotent=True),
    },
    {
        "name": "delete_goal_node",
        "description": (
            "Delete a Goal Mind Map node by `node_id`. Fails with 409 if the node has children "
            "unless `cascade=true`, which deletes the node and its entire descendant subtree."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "node_id": {"type": "string", "description": "Node ID from get_goal_map"},
                "cascade": {
                    "type": "boolean",
                    "default": False,
                    "description": "Delete descendant subtree when true",
                },
            },
            "required": ["node_id"],
        },
        "annotations": _destructive_annotations(idempotent=True),
    },
    {
        "name": "log_focus_sprint",
        "description": (
            "Log a completed or aborted Huberman ultradian focus sprint linked to a Goal Mind Map "
            "Leaf Node, with optional effort/friction RPE (1-10) and friction-overcome reflection. "
            "Evaluates intermittent variable-ratio Dopamine RPE reinforcement and returns the "
            "updated daily ultradian cognitive/physical load."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "node_id": {
                    "type": "string",
                    "description": "Linked Goal Mind Map Leaf Node ID from get_goal_map",
                },
                "duration_minutes": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 240,
                    "description": "Actual minutes spent in the focus sprint",
                },
                "planned_minutes": {
                    "type": "integer",
                    "minimum": 5,
                    "maximum": 180,
                    "default": 90,
                    "description": "Planned ultradian sprint duration in minutes (default 90)",
                },
                "date": {
                    "type": "string",
                    "description": "Optional YYYY-MM-DD sprint date (defaults to today UTC)",
                },
                "status": {
                    "type": "string",
                    "enum": ["completed", "aborted"],
                    "default": "completed",
                },
                "effort_rpe": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 10,
                    "description": (
                        "Optional friction/effort RPE score (1 = effortless, 10 = max friction)"
                    ),
                },
                "friction_note": {
                    "type": "string",
                    "description": "Optional brief note on friction overcome during the sprint",
                },
                "mark_leaf_done": {
                    "type": "boolean",
                    "default": False,
                    "description": "Set true to also mark the linked Leaf Node as completed",
                },
            },
            "required": ["node_id", "duration_minutes"],
        },
        "annotations": _write_annotations(idempotent=False),
    },
    {
        "name": "get_focus_telemetry",
        "description": (
            "Read Huberman focus execution telemetry: sprint completion rate, peak focus hours, "
            "friction-overcome RPE logs, and per-day ultradian overload guardrails combining "
            "scheduled high-friction Leaf Nodes, completed sprints, and Second Brain workouts."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "days": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 90,
                    "default": 14,
                    "description": "Rolling telemetry lookback window in days (1-90)",
                },
                "target_date": {
                    "type": "string",
                    "description": "Optional YYYY-MM-DD day to inspect (defaults to today UTC)",
                },
                "scope": {
                    "type": "string",
                    "enum": ["solo", "household"],
                    "default": "solo",
                },
            },
        },
        "annotations": _ro_annotations(),
    },
    {
        "name": "update_milestone_premortem",
        "description": (
            "Set or update the Foreshadowing Failure Protocol (Pre-Mortem) on a Goal Mind Map "
            "Milestone Node: its most likely point of failure and immediate recovery rule."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "node_id": {
                    "type": "string",
                    "description": "Milestone Node ID from get_goal_map",
                },
                "likely_failure_point": {
                    "type": "string",
                    "description": "What is the most likely point of failure?",
                },
                "recovery_rule": {
                    "type": "string",
                    "description": "What is your immediate recovery rule when this happens?",
                },
            },
            "required": ["node_id", "likely_failure_point", "recovery_rule"],
        },
        "annotations": _write_annotations(idempotent=True),
    },
    {
        "name": "get_goal_alignment_audit",
        "description": (
            "Run the HBR Strategic Alignment Audit on the Goal Mind Map: Porter active/maintenance/"
            "archived pillar allocation & over-allocated capacity warnings, unwired lagging "
            "milestones missing a controllable leading Leaf Node, orphan open Second Brain todos "
            "not linked to any goal node, trade-off history, latest weekly sweep, and alignment "
            "score (0-100)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "scope": {
                    "type": "string",
                    "enum": ["household", "solo"],
                    "default": "household",
                },
                "currency": {
                    "type": "string",
                    "enum": ["GBP", "USD", "INR", "EUR"],
                    "default": "GBP",
                },
            },
        },
        "annotations": _ro_annotations(),
    },
    {
        "name": "resolve_orphan_todo",
        "description": (
            "Resolve an unlinked orphan Second Brain todo surfaced by `get_goal_alignment_audit`: "
            "`link` it to a Goal Mind Map pillar/milestone/leaf (`goal_node_id`), `defer` it "
            "(pushing due date and incrementing deferral_count), or `archive` to prune unaligned "
            "busywork."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "brain_item_id": {
                    "type": "string",
                    "description": "Orphan Second Brain todo ID from get_goal_alignment_audit",
                },
                "action": {
                    "type": "string",
                    "enum": ["link", "defer", "archive"],
                    "description": "Action to resolve the orphan todo",
                },
                "goal_node_id": {
                    "type": "string",
                    "description": "Target Goal Mind Map node ID (required when action='link')",
                },
                "defer_days": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 180,
                    "default": 7,
                    "description": "Days to push due date when action='defer' (default 7)",
                },
                "defer_until": {
                    "type": "string",
                    "description": "Optional explicit YYYY-MM-DD due date when action='defer'",
                },
            },
            "required": ["brain_item_id", "action"],
        },
        "annotations": _write_annotations(idempotent=True),
    },
    {
        "name": "generate_executive_review",
        "description": (
            "Generate a Quarterly Double-Loop Executive Review memo synthesizing Arca goal "
            "progress, focus sprint load, over-allocated branches, unwired lagging goals, "
            "repeatedly deferred or stagnant milestones/todos, and double-loop strategic "
            "reflection questions ('Is this still the right target?'). Optionally saves the memo "
            "into Second Brain when `save_to_brain=true`."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "quarter": {
                    "type": "string",
                    "description": (
                        "Optional quarter formatted as YYYY-Q1..Q4 (defaults to current)"
                    ),
                },
                "scope": {
                    "type": "string",
                    "enum": ["household", "solo"],
                    "default": "household",
                },
                "currency": {
                    "type": "string",
                    "enum": ["GBP", "USD", "INR", "EUR"],
                    "default": "GBP",
                },
                "stagnant_days": {
                    "type": "integer",
                    "minimum": 7,
                    "maximum": 180,
                    "default": 30,
                    "description": "Days without progress before flagging low-progress milestones",
                },
                "save_to_brain": {
                    "type": "boolean",
                    "default": False,
                    "description": "Set true to also save the executive memo to Second Brain notes",
                },
            },
        },
        "annotations": _write_annotations(idempotent=False),
    },
    # ── Arca Document Hub (S3 + Facts-First Index) ────────────────────────────
    {
        "name": "docs_search",
        "description": (
            "Search the family Document Hub using ranked BM25 keywords + 4-facet filters "
            "(owner, category, tax_year, packet). Returns structured `facts`, Markdown `summary`, "
            "`expiry_date`, and metadata inline without downloading PDFs. Server-enforces "
            "sensitivity tiers (`mcp_readable`, `mcp_masked` last-4 redaction, `vault_only`)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": (
                        "Keywords, synonyms, or IDs "
                        "(e.g. 'papa insurance', 'sonet', 'e65', 'passport')"
                    ),
                },
                "owner": {
                    "type": "string",
                    "description": (
                        "Filter by owner (e.g. 'Hardik', 'Saumya', 'Household', 'Parents', "
                        "'Ram Khandelwal', 'Anuradha Khandelwal', 'Mataji')"
                    ),
                },
                "category": {
                    "type": "string",
                    "description": (
                        "Filter by category (Identity & Cards, Immigration & Visas, Tax & ITR, "
                        "Employment, Health, Housing & Bills, Vehicles, Education, Other)"
                    ),
                },
                "tax_year": {
                    "type": "string",
                    "description": (
                        "Filter by tax/validity year (e.g. 'FY 2024-25', '2026-27', 'Evergreen')"
                    ),
                },
                "packet": {
                    "type": "string",
                    "description": (
                        "Filter by collection packet (e.g. 'ITR 2024-25', 'ILR 2028 Pack')"
                    ),
                },
                "include_expired": {
                    "type": "boolean",
                    "default": False,
                    "description": "Include expired documents (default false)",
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 50,
                    "default": 20,
                    "description": "Max documents to return (1-50)",
                },
            },
        },
        "annotations": _ro_annotations(),
    },
    {
        "name": "docs_get_brief",
        "description": (
            "1-call aggregated dossier across matching Document Hub entries for an owner, packet, "
            "or topic. Returns aggregated structured `facts`, upcoming expiry alerts, and fresh "
            "15-minute S3 presigned preview/download URLs (redacted for `mcp_masked`/`vault_only`)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "owner": {
                    "type": "string",
                    "description": "Owner name or 'Parents' group (optional)",
                },
                "packet": {
                    "type": "string",
                    "description": (
                        "Packet name such as 'ITR 2024-25' or 'ILR 2028 Pack' (optional)"
                    ),
                },
                "topic": {
                    "type": "string",
                    "description": (
                        "Topic or keyword filter (e.g. 'visa', 'car insurance', 'health')"
                    ),
                },
                "include_expired": {
                    "type": "boolean",
                    "default": False,
                    "description": "Include expired documents in the brief (default false)",
                },
            },
        },
        "annotations": _ro_annotations(),
    },
    {
        "name": "docs_expiring",
        "description": (
            "List active family documents expiring within N days (default 90) or already expired, "
            "sorted soonest-first with `days_remaining` and urgency bands (`expired`, `critical`, "
            "`soon`). Metadata-only; never leaks `vault_only` or unmasked `mcp_masked` facts."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "days": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 730,
                    "default": 90,
                    "description": "Lookahead window in days (default 90)",
                },
                "owner": {
                    "type": "string",
                    "description": "Optional owner filter (e.g. 'Hardik', 'Parents')",
                },
            },
        },
        "annotations": _ro_annotations(),
    },
    {
        "name": "docs_upsert_metadata",
        "description": (
            "Update Document Hub metadata directly from chat: patch structured `facts` (merged by "
            "default, or replaced when `replace_facts=true`), facets (`owner`, `category`, "
            "`tax_year`, `lifecycle`), `packets`, `expiry_date`, `sensitivity`, `pinned_wallet`, "
            "`verified`, `summary`, or `search_keywords`."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "doc_id": {
                    "type": "string",
                    "description": "Document ID (`doc_...`) from docs_search or docs_expiring",
                },
                "title": {"type": "string", "description": "Updated document title"},
                "owner": {"type": "string", "description": "Document owner preset or name"},
                "category": {"type": "string", "description": "Document category"},
                "tax_year": {"type": "string", "description": "Tax/validity year or 'Evergreen'"},
                "lifecycle": {
                    "type": "string",
                    "enum": ["active", "expiring_soon", "expired", "archived"],
                },
                "issuer": {"type": "string", "description": "Issuing authority/insurer/provider"},
                "issue_date": {
                    "type": "string",
                    "description": "YYYY-MM-DD issue date (or empty string to clear)",
                },
                "expiry_date": {
                    "type": "string",
                    "description": "YYYY-MM-DD expiry date (or empty string to clear)",
                },
                "packets": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Collection packets (e.g. ['ITR 2024-25', 'ILR 2028 Pack'])",
                },
                "facts": {
                    "type": "array",
                    "description": (
                        "Structured key-value facts to merge (or replace when replace_facts=true)"
                    ),
                    "items": {
                        "type": "object",
                        "properties": {
                            "key": {"type": "string", "description": "Snake_case fact key"},
                            "value": {"type": "string", "description": "Fact value"},
                        },
                        "required": ["key", "value"],
                    },
                },
                "replace_facts": {
                    "type": "boolean",
                    "default": False,
                    "description": "Set true to replace all existing facts instead of merging",
                },
                "summary": {"type": "string", "description": "Markdown summary"},
                "search_keywords": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "BM25 synonym keywords (e.g. ['papa', 'sonet', 'e65'])",
                },
                "sensitivity": {
                    "type": "string",
                    "enum": ["mcp_readable", "mcp_masked", "vault_only"],
                    "description": "MCP visibility tier",
                },
                "pinned_wallet": {
                    "type": "boolean",
                    "description": "Pin to Quick-Grab Wallet Cards strip",
                },
                "verified": {
                    "type": "boolean",
                    "description": "Mark document verified & indexed",
                },
            },
            "required": ["doc_id"],
        },
        "annotations": _write_annotations(idempotent=True),
    },
]


def _compute_net_worth_payload(scope: str, currency: str, ctx: AuthContext) -> dict[str, Any]:
    with ThreadPoolExecutor(max_workers=4) as pool:
        f_fx = pool.submit(get_fx_rates)
        f_accounts = pool.submit(wealth.list_accounts, scope, ctx)
        f_unified = pool.submit(portfolio.unified_portfolio, "GBP", scope, ctx)
        fx = f_fx.result() or {"GBP": 1.0, "USD": 1.27, "INR": 107.4}
        f_comm = pool.submit(get_commodity_prices_per_gram, fx)
        accounts = f_accounts.result()
        unified = f_unified.result()
        commodities = f_comm.result()

    rate = float(fx.get(currency, 1.0))

    def conv(val: float, from_curr: str) -> float:
        fr = float(fx.get(from_curr, 1.0)) or 1.0
        return (val / fr) * rate

    equities = conv(float(unified.get("total_value", 0.0)), "GBP")

    buckets: dict[str, float] = {
        "equities": equities,
        "cash": 0.0,
        "property": 0.0,
        "gold": 0.0,
        "pension": 0.0,
    }
    liabilities = 0.0
    for a in accounts:
        if a.get("account_class") == "brokerage":
            continue
        v = conv(float(a.get("balance", 0.0)), str(a.get("currency", "GBP")))
        if a.get("classification") == "liability":
            liabilities += v
        else:
            cls = str(a.get("account_class", "cash"))
            buckets[cls if cls in buckets else "cash"] += v

    assets = sum(buckets.values())
    return {
        "user": ctx.name,
        "scope": scope,
        "currency": currency,
        "net_worth": round(assets - liabilities, 2),
        "total_assets": round(assets, 2),
        "total_liabilities": round(liabilities, 2),
        "breakdown": {k: round(v, 2) for k, v in buckets.items()},
        "fx_from_gbp": fx,
        "gold_24k_per_gram": commodities.get("gold_24k"),
        "gold_22k_per_gram": commodities.get("gold_22k"),
    }


def _upsert_single_brain_item(entry: dict[str, Any], ctx: AuthContext) -> dict[str, Any]:
    item_id = str(entry.get("id") or "").strip()
    if item_id:
        patch_kwargs: dict[str, Any] = {}
        for key in (
            "type",
            "title",
            "content",
            "status",
            "date",
            "pinned",
            "tags",
            "search_keywords",
            "visibility",
            "metadata",
        ):
            if key in entry and entry[key] is not None:
                patch_kwargs[key] = entry[key]
        return brain.patch_brain_item(
            item_id=item_id,
            payload=BrainItemPatch(**patch_kwargs),
            ctx=ctx,
        )

    title = str(entry.get("title") or "").strip()
    if not title:
        raise ValueError("title is required when creating a new Second Brain item")
    upsert_kwargs: dict[str, Any] = {
        "type": str(entry.get("type") or "memory"),
        "title": title,
        "content": str(entry.get("content") or ""),
        "pinned": bool(entry.get("pinned", False)),
        "tags": list(entry.get("tags") or []),
        "search_keywords": list(entry.get("search_keywords") or []),
        "visibility": str(entry.get("visibility") or "solo"),
        "source": "gemini",
        "metadata": dict(entry.get("metadata") or {}),
    }
    if entry.get("status"):
        upsert_kwargs["status"] = str(entry["status"])
    if entry.get("date"):
        upsert_kwargs["date"] = str(entry["date"])
    return brain.upsert_brain_item(payload=BrainItemUpsert(**upsert_kwargs), ctx=ctx)


def _execute_tool(name: str, args: dict[str, Any], ctx: AuthContext) -> Any:
    if name == "get_daily_snapshot":
        scope = str(args.get("scope") or "household")
        currency = str(args.get("currency") or "GBP")
        month = str(args.get("month") or datetime.now(UTC).strftime("%Y-%m"))
        with ThreadPoolExecutor(max_workers=3) as pool:
            f_nw = pool.submit(_compute_net_worth_payload, scope, currency, ctx)
            f_exp = pool.submit(expenses.list_expenses, month, scope, ctx)
            f_brain = pool.submit(brain.get_brain_briefing, scope, ctx)
            nw = f_nw.result()
            exp_rows = f_exp.result()
            brief = f_brain.result()

        by_cat: dict[str, float] = {}
        total_gbp = 0.0
        gross_spend_gbp = 0.0
        refunds_gbp = 0.0
        joint_gbp = 0.0
        for r in exp_rows:
            amt = float(r.get("amount_gbp", r.get("amount", 0.0)))
            total_gbp += amt
            if amt > 0:
                gross_spend_gbp += amt
            elif amt < 0:
                refunds_gbp += abs(amt)
            if r.get("is_joint"):
                joint_gbp += amt
            c = str(r.get("category", "Uncategorized"))
            cat_val = round(by_cat.get(c, 0.0) + amt, 2)
            by_cat[c] = 0.0 if cat_val == 0.0 else cat_val

        net_total = round(total_gbp, 2)
        net_joint = round(joint_gbp, 2)
        net_indiv = round(total_gbp - joint_gbp, 2)
        return {
            "scope": scope,
            "currency": currency,
            "month": month,
            "net_worth": nw,
            "month_spend": {
                "month": month,
                "count": len(exp_rows),
                "total_gbp": 0.0 if net_total == 0.0 else net_total,
                "gross_spend_gbp": round(gross_spend_gbp, 2),
                "refunds_gbp": round(refunds_gbp, 2),
                "joint_gbp": 0.0 if net_joint == 0.0 else net_joint,
                "individual_gbp": 0.0 if net_indiv == 0.0 else net_indiv,
                "by_category_gbp": dict(sorted(by_cat.items(), key=lambda x: x[1], reverse=True)),
            },
            "brain": brief,
            "documents_expiring": brief.get("documents_expiring")
            or documents.get_expiring_briefing_summary(ctx, days=90),
        }

    if name == "get_net_worth":
        scope = str(args.get("scope") or "household")
        currency = str(args.get("currency") or "GBP")
        return _compute_net_worth_payload(scope, currency, ctx)

    if name == "list_accounts":
        rows = wealth.list_accounts(scope=str(args.get("scope") or "household"), ctx=ctx)
        return [
            {
                "id": a.get("id"),
                "name": a.get("name"),
                "institution": a.get("institution"),
                "classification": a.get("classification"),
                "account_class": a.get("account_class"),
                "balance": a.get("balance"),
                "currency": a.get("currency"),
                "commodity_type": a.get("commodity_type"),
                "weight_grams": a.get("weight_grams"),
                "updated_at": a.get("updated_at"),
            }
            for a in rows
            if a.get("account_class") != "brokerage"
        ]

    if name == "update_account_balance":
        account_id = str(args["account_id"])
        payload_data: dict[str, Any] = {}
        if args.get("balance") is not None:
            payload_data["balance"] = float(args["balance"])
        if args.get("weight_grams") is not None:
            payload_data["weight_grams"] = float(args["weight_grams"])
        if not payload_data:
            raise ValueError("Provide either balance or weight_grams")
        return wealth.update_account(
            account_id=account_id,
            payload=AccountUpdate(**payload_data),
            ctx=ctx,
        )

    if name == "get_account_ledger":
        account_id = str(args["account_id"])
        limit = max(1, min(int(args.get("limit") or 30), 100))
        rows = wealth.list_account_transactions(account_id=account_id, ctx=ctx)
        total_in = round(
            sum(float(t.get("amount", 0.0)) for t in rows if float(t.get("amount", 0.0)) > 0), 2
        )
        total_out = round(
            sum(abs(float(t.get("amount", 0.0))) for t in rows if float(t.get("amount", 0.0)) < 0),
            2,
        )
        interest = round(
            sum(
                float(t.get("amount", 0.0))
                for t in rows
                if str(t.get("category", "")).lower() == "interest"
            ),
            2,
        )
        return {
            "account_id": account_id,
            "total_entries": len(rows),
            "total_in": total_in,
            "total_out": total_out,
            "interest_earned": interest,
            "recent": rows[:limit],
        }

    if name == "log_account_transaction":
        tx_kwargs: dict[str, Any] = {
            "amount": float(args["amount"]),
            "transaction_type": str(args.get("transaction_type") or "expense"),
            "category": str(args.get("category") or "General"),
            "description": str(args.get("description") or ""),
        }
        if args.get("date"):
            tx_kwargs["date"] = str(args["date"])
        return wealth.add_account_transaction(
            account_id=str(args["account_id"]),
            payload=AccountTransactionCreate(**tx_kwargs),
            ctx=ctx,
        )

    if name == "log_transfer":
        tfr_kwargs: dict[str, Any] = {
            "from_account_id": str(args["from_account_id"]),
            "to_account_id": str(args["to_account_id"]),
            "amount": float(args["amount"]),
            "currency": str(args.get("currency") or "GBP"),
            "note": str(args.get("note") or ""),
        }
        if args.get("date"):
            tfr_kwargs["date"] = str(args["date"])
        return wealth.transfer_between_accounts(
            payload=TransferCreate(**tfr_kwargs),
            ctx=ctx,
        )

    if name == "get_commodity_prices":
        return wealth.commodity_prices()

    if name == "list_expenses":
        month = args.get("month")
        scope = str(args.get("scope") or "household")
        category = args.get("category")
        limit = max(1, min(int(args.get("limit") or 50), 100))
        rows = expenses.list_expenses(
            month=str(month) if month else None,
            scope=scope,
            ctx=ctx,
        )
        if category:
            rows = [r for r in rows if str(r.get("category", "")).lower() == str(category).lower()]
        by_cat: dict[str, float] = {}
        total_gbp = 0.0
        gross_spend_gbp = 0.0
        refunds_gbp = 0.0
        joint_gbp = 0.0
        for r in rows:
            amt = float(r.get("amount_gbp", r.get("amount", 0.0)))
            total_gbp += amt
            if amt > 0:
                gross_spend_gbp += amt
            elif amt < 0:
                refunds_gbp += abs(amt)
            if r.get("is_joint"):
                joint_gbp += amt
            c = str(r.get("category", "Uncategorized"))
            cat_val = round(by_cat.get(c, 0.0) + amt, 2)
            by_cat[c] = 0.0 if cat_val == 0.0 else cat_val
        net_total = round(total_gbp, 2)
        net_joint = round(joint_gbp, 2)
        return {
            "count": len(rows),
            "total_gbp": 0.0 if net_total == 0.0 else net_total,
            "gross_spend_gbp": round(gross_spend_gbp, 2),
            "refunds_gbp": round(refunds_gbp, 2),
            "joint_gbp": 0.0 if net_joint == 0.0 else net_joint,
            "by_category_gbp": dict(sorted(by_cat.items(), key=lambda x: x[1], reverse=True)),
            "items": rows[:limit],
        }

    if name == "add_expense":
        merchant = str(args["merchant"]).strip()
        raw_cat = str(args.get("category") or "").strip()
        if not raw_cat:
            rules = expenses.list_category_rules(ctx=ctx)
            raw_cat = expenses._match_rule(merchant, rules) or "Uncategorized"
        exp_kwargs: dict[str, Any] = {
            "merchant": merchant,
            "amount": float(args["amount"]),
            "category": raw_cat,
            "currency": str(args.get("currency") or "GBP"),
            "is_joint": bool(args.get("is_joint", True)),
            "is_refund": bool(args.get("is_refund", False)),
        }
        if args.get("entry_type") is not None:
            exp_kwargs["entry_type"] = str(args["entry_type"])
        if args.get("date"):
            exp_kwargs["date"] = str(args["date"])
        return expenses.create_expense(payload=ExpenseCreate(**exp_kwargs), ctx=ctx)

    if name == "log_expenses_bulk":
        raw_items = args.get("items")
        if not isinstance(raw_items, list) or not raw_items:
            raise ValueError("Provide a non-empty items array")
        if len(raw_items) > 200:
            raise ValueError("Maximum 200 items per bulk call")
        today = datetime.now(UTC).strftime("%Y-%m-%d")
        commit_items: list[ExpenseCommitItem] = []
        for entry in raw_items:
            if not isinstance(entry, dict):
                raise ValueError("Each item must be an object")
            item_kwargs: dict[str, Any] = {
                "date": str(entry.get("date") or today),
                "merchant": str(entry["merchant"]).strip(),
                "amount": float(entry["amount"]),
                "currency": str(entry.get("currency") or "GBP"),
                "category": str(entry.get("category") or "Uncategorized").strip()
                or "Uncategorized",
                "is_joint": bool(entry.get("is_joint", True)),
                "is_refund": bool(entry.get("is_refund", False)),
            }
            if entry.get("entry_type") is not None:
                item_kwargs["entry_type"] = str(entry["entry_type"])
            commit_items.append(ExpenseCommitItem(**item_kwargs))
        return expenses.commit_previewed_expenses(
            payload=ExpenseCommitRequest(items=commit_items),
            ctx=ctx,
        )

    if name == "update_expense":
        raw_items = args.get("items")
        if raw_items is not None:
            if not isinstance(raw_items, list) or not raw_items:
                raise ValueError("items must be a non-empty array (1-50 items)")
            if len(raw_items) > 50:
                raise ValueError("Maximum 50 items per update_expense batch")
            batch_items: list[ExpenseUpdateItem] = []
            for entry in raw_items:
                if not isinstance(entry, dict):
                    raise ValueError("Each item in items must be an object")
                eid = str(entry.get("expense_id") or "").strip()
                if not eid:
                    raise ValueError("Each item requires a non-empty expense_id")
                item_kw: dict[str, Any] = {
                    "expense_id": eid,
                    "save_rule": bool(entry.get("save_rule", False)),
                }
                if entry.get("merchant") is not None:
                    item_kw["merchant"] = str(entry["merchant"])
                if entry.get("category") is not None:
                    item_kw["category"] = str(entry["category"])
                if entry.get("amount") is not None:
                    item_kw["amount"] = float(entry["amount"])
                if entry.get("is_joint") is not None:
                    item_kw["is_joint"] = bool(entry["is_joint"])
                if entry.get("is_refund") is not None:
                    item_kw["is_refund"] = bool(entry["is_refund"])
                if entry.get("entry_type") is not None:
                    item_kw["entry_type"] = str(entry["entry_type"])
                batch_items.append(ExpenseUpdateItem(**item_kw))
            return expenses.batch_update_expenses(
                payload=ExpenseBatchUpdateRequest(items=batch_items),
                ctx=ctx,
            )

        single_id = str(args.get("expense_id") or "").strip()
        if not single_id:
            raise ValueError("Provide expense_id (for single update) or items array (1-50 items)")
        upd_kwargs: dict[str, Any] = {"save_rule": bool(args.get("save_rule", False))}
        if args.get("merchant") is not None:
            upd_kwargs["merchant"] = str(args["merchant"])
        if args.get("category") is not None:
            upd_kwargs["category"] = str(args["category"])
        if args.get("amount") is not None:
            upd_kwargs["amount"] = float(args["amount"])
        if args.get("is_joint") is not None:
            upd_kwargs["is_joint"] = bool(args["is_joint"])
        if args.get("is_refund") is not None:
            upd_kwargs["is_refund"] = bool(args["is_refund"])
        if args.get("entry_type") is not None:
            upd_kwargs["entry_type"] = str(args["entry_type"])
        return expenses.update_expense(
            expense_id=single_id,
            payload=ExpenseUpdate(**upd_kwargs),
            ctx=ctx,
        )

    if name == "delete_expense":
        raw_eid = args.get("expense_id")
        raw_eids = args.get("expense_ids")
        if raw_eids is not None:
            if not isinstance(raw_eids, list) or not raw_eids:
                raise ValueError("expense_ids must be a non-empty array (1-50 IDs)")
            if len(raw_eids) > 50:
                raise ValueError("Maximum 50 expense IDs per delete_expense call")
            eids_list: list[str] | None = [str(x) for x in raw_eids]
        else:
            eids_list = None
        eid_str = str(raw_eid).strip() if raw_eid is not None and str(raw_eid).strip() else None
        if not eid_str and not eids_list:
            raise ValueError("Provide expense_id or expense_ids (1-50 IDs)")
        return expenses.delete_expenses(
            payload=ExpenseDeleteRequest(expense_id=eid_str, expense_ids=eids_list),
            ctx=ctx,
        )

    if name == "list_category_rules":
        return expenses.list_category_rules(ctx=ctx)

    if name == "create_category_rule":
        return expenses.create_category_rule(
            payload=CategoryRuleCreate(
                pattern=str(args["pattern"]),
                category=str(args["category"]),
            ),
            ctx=ctx,
        )

    if name == "get_portfolios":
        return portfolio.unified_portfolio(
            currency=str(args.get("currency") or "GBP"),
            scope=str(args.get("scope") or "household"),
            ctx=ctx,
        )

    if name == "create_portfolio":
        return portfolio.create_portfolio(
            payload=PortfolioCreate(
                name=str(args["name"]),
                broker=str(args.get("broker") or "Manual"),
            ),
            ctx=ctx,
        )

    if name == "get_portfolio_analytics":
        data = portfolio.unified_portfolio_analytics(
            portfolio_id=str(args.get("portfolio_id") or "all"),
            currency=str(args.get("currency") or "GBP"),
            scope=str(args.get("scope") or "household"),
            horizon=str(args.get("horizon") or "all"),
            ctx=ctx,
        )
        # Keep response compact for LLM context windows
        data = dict(data)
        data.pop("series", None)
        if isinstance(data.get("realized"), dict):
            realized = dict(data["realized"])
            realized["recent_sells"] = list(realized.get("recent_sells", []))[:20]
            data["realized"] = realized
        return data

    if name == "get_uk_tax_summary":
        return portfolio.uk_tax_summary(
            currency=str(args.get("currency") or "GBP"),
            scope=str(args.get("scope") or "household"),
            ctx=ctx,
        )

    if name == "list_trades":
        return portfolio.unified_portfolio_trades(
            portfolio_id=str(args.get("portfolio_id") or "all"),
            currency=str(args.get("currency") or "GBP"),
            scope=str(args.get("scope") or "household"),
            action=str(args.get("action") or "all"),
            search=str(args.get("search") or ""),
            page=max(1, int(args.get("page") or 1)),
            page_size=max(1, min(int(args.get("page_size") or 25), 100)),
            ctx=ctx,
        )

    if name == "record_trade":
        pid = str(args["portfolio_id"])
        raw_trades = args.get("trades")
        if raw_trades is not None:
            if not isinstance(raw_trades, list) or not raw_trades:
                raise ValueError("trades must be a non-empty array")
            if len(raw_trades) > 100:
                raise ValueError("Maximum 100 trades per bulk call")
            batch_list: list[ManualTradeCreate] = []
            for entry in raw_trades:
                if not isinstance(entry, dict):
                    raise ValueError("Each trade in trades must be an object")
                tk: dict[str, Any] = {
                    "action": str(entry["action"]),
                    "currency": str(entry.get("currency") or "USD"),
                    "ticker": str(entry.get("ticker") or ""),
                    "name": str(entry.get("name") or ""),
                    "shares": float(entry.get("shares") or 0.0),
                    "price": float(entry.get("price") or 0.0),
                    "total": float(entry.get("total") or 0.0),
                }
                if entry.get("executed_at"):
                    tk["executed_at"] = str(entry["executed_at"])
                if entry.get("external_id"):
                    tk["external_id"] = str(entry["external_id"])
                batch_list.append(ManualTradeCreate(**tk))
            return portfolio.record_manual_trades_bulk(
                portfolio_id=pid,
                payload=ManualTradeBulkRequest(trades=batch_list),
                ctx=ctx,
            )

        if not args.get("action"):
            raise ValueError("Provide action (for single trade) or trades array (for bulk)")
        trade_kwargs: dict[str, Any] = {
            "action": str(args["action"]),
            "currency": str(args.get("currency") or "USD"),
            "ticker": str(args.get("ticker") or ""),
            "name": str(args.get("name") or ""),
            "shares": float(args.get("shares") or 0.0),
            "price": float(args.get("price") or 0.0),
            "total": float(args.get("total") or 0.0),
        }
        if args.get("executed_at"):
            trade_kwargs["executed_at"] = str(args["executed_at"])
        if args.get("external_id"):
            trade_kwargs["external_id"] = str(args["external_id"])
        return portfolio.record_manual_trade(
            portfolio_id=pid,
            payload=ManualTradeCreate(**trade_kwargs),
            ctx=ctx,
        )

    if name == "delete_trade":
        pid = str(args["portfolio_id"])
        raw_tid = args.get("trade_id")
        raw_tids = args.get("trade_ids")
        if raw_tids is not None:
            if not isinstance(raw_tids, list) or not raw_tids:
                raise ValueError("trade_ids must be a non-empty array (1-50 IDs)")
            if len(raw_tids) > 50:
                raise ValueError("Maximum 50 trade IDs per delete_trade call")
            tids_list: list[str] | None = [str(x) for x in raw_tids]
        else:
            tids_list = None
        tid_str = str(raw_tid) if raw_tid is not None and str(raw_tid).strip() else None
        if not tid_str and not tids_list:
            raise ValueError("Provide trade_id or trade_ids (1-50 IDs)")
        return portfolio.delete_trades(
            portfolio_id=pid,
            payload=TradeDeleteRequest(trade_id=tid_str, trade_ids=tids_list),
            ctx=ctx,
        )

    if name == "move_trade":
        src_pid = str(args["source_portfolio_id"])
        tgt_pid = str(args["target_portfolio_id"])
        raw_tids = args.get("trade_ids")
        if not isinstance(raw_tids, list) or not raw_tids:
            raise ValueError("trade_ids must be a non-empty array (1-50 IDs)")
        if len(raw_tids) > 50:
            raise ValueError("Maximum 50 trade IDs per move_trade call")
        return portfolio.move_trades(
            payload=TradeMoveRequest(
                source_portfolio_id=src_pid,
                target_portfolio_id=tgt_pid,
                trade_ids=[str(x) for x in raw_tids],
            ),
            ctx=ctx,
        )

    if name == "list_goals":
        return goals.list_goals(ctx=ctx)

    if name == "log_goal_contribution":
        contrib_kwargs: dict[str, Any] = {
            "amount": float(args["amount"]),
            "currency": str(args.get("currency") or "GBP"),
            "note": str(args.get("note") or ""),
        }
        if args.get("date"):
            contrib_kwargs["date"] = str(args["date"])
        return goals.add_goal_contribution(
            goal_id=str(args["goal_id"]),
            payload=GoalContributionCreate(**contrib_kwargs),
            ctx=ctx,
        )

    if name == "brain_briefing":
        return brain.get_brain_briefing(
            scope=str(args.get("scope") or "household"),
            ctx=ctx,
        )

    if name == "brain_search":
        raw_tags = args.get("tags")
        tags_csv = (
            ",".join(str(t) for t in raw_tags if str(t).strip())
            if isinstance(raw_tags, list)
            else (str(raw_tags) if raw_tags else None)
        )
        return brain.search_brain_items(
            q=str(args.get("query") or ""),
            type=str(args["type"]) if args.get("type") else None,
            status=str(args["status"]) if args.get("status") else None,
            tags=tags_csv,
            date_from=str(args["date_from"]) if args.get("date_from") else None,
            date_to=str(args["date_to"]) if args.get("date_to") else None,
            pinned=bool(args["pinned"]) if args.get("pinned") is not None else None,
            scope=str(args.get("scope") or "household"),
            limit=max(1, min(int(args.get("limit") or 30), 100)),
            ctx=ctx,
        )

    if name == "brain_upsert":
        raw_items = args.get("items")
        if raw_items is not None:
            if not isinstance(raw_items, list) or not raw_items:
                raise ValueError("Provide a non-empty items array")
            if len(raw_items) > 50:
                raise ValueError("Maximum 50 items per brain_upsert batch")
            saved_items = []
            for entry in raw_items:
                if not isinstance(entry, dict):
                    raise ValueError("Each item in items must be an object")
                saved_items.append(_upsert_single_brain_item(entry, ctx))
            return {"count": len(saved_items), "items": saved_items}

        return _upsert_single_brain_item(args, ctx)

    if name == "brain_delete":
        return brain.delete_brain_item(item_id=str(args["id"]), ctx=ctx)

    if name == "vault_list_labels":
        return vault.list_vault_labels(ctx=ctx)

    if name == "vault_upsert":
        raw_items = args.get("items")
        if raw_items is not None:
            if not isinstance(raw_items, list) or not raw_items:
                raise ValueError("Provide a non-empty items array")
            if len(raw_items) > 50:
                raise ValueError("Maximum 50 items per vault_upsert batch")
            seal_payloads: list[VaultSealUpsert] = []
            for entry in raw_items:
                if not isinstance(entry, dict):
                    raise ValueError("Each vault item must be an object")
                sk: dict[str, Any] = {
                    "label": str(entry["label"]),
                    "password": str(entry["password"]),
                    "username": str(entry.get("username") or ""),
                    "url": str(entry.get("url") or ""),
                    "category": str(entry.get("category") or "Login"),
                    "notes": str(entry.get("notes") or ""),
                    "source": "gemini",
                }
                if entry.get("id"):
                    sk["id"] = str(entry["id"])
                seal_payloads.append(VaultSealUpsert(**sk))
            return vault.seal_vault_items_bulk(seal_payloads, ctx)

        if not args.get("label") or not args.get("password"):
            raise ValueError("Provide label and password, or an items array for batch sealing")
        seal_kwargs: dict[str, Any] = {
            "label": str(args["label"]),
            "password": str(args["password"]),
            "username": str(args.get("username") or ""),
            "url": str(args.get("url") or ""),
            "category": str(args.get("category") or "Login"),
            "notes": str(args.get("notes") or ""),
            "source": "gemini",
        }
        if args.get("id"):
            seal_kwargs["id"] = str(args["id"])
        return vault.seal_vault_item(payload=VaultSealUpsert(**seal_kwargs), ctx=ctx)

    if name == "get_tracked_portfolios":
        slug = str(args["slug"]) if args.get("slug") else None
        return trackers.get_tracked_portfolios_data(ctx.household_id, slug=slug)

    if name == "get_research_brief":
        return trackers.build_research_brief(
            ctx,
            ticker=str(args.get("ticker") or ""),
            q=str(args.get("q") or ""),
            limit=int(args.get("limit", 20)),
        )

    if name == "brain_synthesis_inbox":
        return brain.get_synthesis_inbox(
            include_recent_days=int(args.get("include_recent_days", 0)),
            limit=int(args.get("limit", 50)),
            ctx=ctx,
        )

    if name == "brain_commit_synthesis":
        commit_req = BrainSynthesisCommitRequest(
            upserts=args.get("upserts") or [],
            archive_raw_ids=[str(x) for x in (args.get("archive_raw_ids") or [])],
            prune_noise_ids=[str(x) for x in (args.get("prune_noise_ids") or [])],
            summary=str(args.get("summary") or ""),
            source="gemini",
        )
        return brain.commit_synthesis(payload=commit_req, ctx=ctx)

    if name == "request_arca_feature":
        raw_scope = args.get("scope")
        scope_list = (
            [str(s) for s in raw_scope if str(s).strip()]
            if isinstance(raw_scope, list) and raw_scope
            else ["backend", "frontend"]
        )
        raw_ac = args.get("acceptance_criteria")
        ac_list = [str(c) for c in raw_ac if str(c).strip()] if isinstance(raw_ac, list) else []
        job_req = DevJobCreate(
            title=str(args["title"]),
            description=str(args["description"]),
            rationale=str(args.get("rationale") or ""),
            acceptance_criteria=ac_list,
            scope=scope_list,  # type: ignore[arg-type]
            mode=str(args.get("mode") or "plan_first"),  # type: ignore[arg-type]
            priority=str(args.get("priority") or "medium"),  # type: ignore[arg-type]
            allow_protected_paths=bool(args.get("allow_protected_paths", False)),
            source="gemini",
        )
        return dev_jobs.create_dev_job(payload=job_req, ctx=ctx)

    if name == "list_feature_requests":
        job_id = str(args.get("job_id") or "").strip()
        if job_id:
            return dev_jobs.get_dev_job(job_id=job_id, ctx=ctx)
        status_filter = str(args["status"]) if args.get("status") else None
        limit = max(1, min(int(args.get("limit") or 20), 50))
        return dev_jobs.list_dev_jobs(
            status=status_filter,
            limit=limit,
            offset=0,
            include_plan=False,
            ctx=ctx,
        )

    if name == "manage_feature_request":
        job_id = str(args["job_id"]).strip()
        action_kwargs: dict[str, Any] = {
            "action": str(args["action"]),
            "comment": str(args.get("comment") or ""),
        }
        if args.get("allow_protected_paths") is not None:
            action_kwargs["allow_protected_paths"] = bool(args["allow_protected_paths"])
        return dev_jobs.act_on_dev_job(
            job_id=job_id,
            payload=DevJobActionRequest(**action_kwargs),
            ctx=ctx,
        )

    if name == "get_goal_map":
        return goal_map.get_goal_map(
            scope=str(args.get("scope") or "household"),  # type: ignore[arg-type]
            currency=str(args.get("currency") or "GBP"),  # type: ignore[arg-type]
            lens=str(args.get("lens") or "telemetry"),  # type: ignore[arg-type]
            ctx=ctx,
        )

    if name == "upsert_goal_node":
        raw_nodes = args.get("nodes")
        if raw_nodes is not None:
            if not isinstance(raw_nodes, list) or not raw_nodes:
                raise ValueError("nodes must be a non-empty array (1-25 nodes)")
            if len(raw_nodes) > 25:
                raise ValueError("Maximum 25 nodes per upsert_goal_node batch")
            batch_models: list[GoalNodeUpsert] = []
            for entry in raw_nodes:
                if not isinstance(entry, dict):
                    raise ValueError("Each item in nodes must be an object")
                node_kw: dict[str, Any] = {
                    "tier": str(entry["tier"]),
                    "title": str(entry["title"]),
                    "description": str(entry.get("description") or ""),
                    "status": str(entry.get("status") or "active"),
                    "visibility": str(entry.get("visibility") or "solo"),
                    "sort_order": int(entry.get("sort_order") or 0),
                }
                if entry.get("id"):
                    node_kw["id"] = str(entry["id"])
                if entry.get("parent_id"):
                    node_kw["parent_id"] = str(entry["parent_id"])
                if entry.get("due_date"):
                    node_kw["due_date"] = str(entry["due_date"])
                if entry.get("color"):
                    node_kw["color"] = str(entry["color"])
                if entry.get("likely_failure_point") is not None:
                    node_kw["likely_failure_point"] = str(entry["likely_failure_point"])
                if entry.get("recovery_rule") is not None:
                    node_kw["recovery_rule"] = str(entry["recovery_rule"])
                if entry.get("friction_level"):
                    node_kw["friction_level"] = str(entry["friction_level"])
                if entry.get("scheduled_date"):
                    node_kw["scheduled_date"] = str(entry["scheduled_date"])
                if entry.get("estimated_sprints") is not None:
                    node_kw["estimated_sprints"] = int(entry["estimated_sprints"])
                if entry.get("pillar_state"):
                    node_kw["pillar_state"] = str(entry["pillar_state"])
                if entry.get("indicator_type"):
                    node_kw["indicator_type"] = str(entry["indicator_type"])
                if entry.get("demote_pillar_id"):
                    node_kw["demote_pillar_id"] = str(entry["demote_pillar_id"])
                if entry.get("override_rationale"):
                    node_kw["override_rationale"] = str(entry["override_rationale"])
                if isinstance(entry.get("binding"), dict):
                    node_kw["binding"] = GoalNodeBinding(**entry["binding"])
                batch_models.append(GoalNodeUpsert(**node_kw))
            try:
                return goal_map.batch_upsert_goal_nodes(
                    payload=GoalNodeBatchUpsert(nodes=batch_models),
                    ctx=ctx,
                )
            except HTTPException as exc:
                if (
                    exc.status_code == 409
                    and isinstance(exc.detail, dict)
                    and exc.detail.get("code") == "TRADE_OFF_GATE_REQUIRED"
                ):
                    return {"trade_off_gate_required": True, **exc.detail}
                raise

        existing_id = str(args.get("id") or "").strip()
        if existing_id:
            patch_kw: dict[str, Any] = {}
            for key in (
                "tier",
                "parent_id",
                "title",
                "description",
                "status",
                "visibility",
                "due_date",
                "sort_order",
                "color",
                "likely_failure_point",
                "recovery_rule",
                "friction_level",
                "scheduled_date",
                "estimated_sprints",
                "pillar_state",
                "indicator_type",
                "demote_pillar_id",
                "override_rationale",
            ):
                if key in args and args[key] is not None:
                    patch_kw[key] = args[key]
            if args.get("clear_binding"):
                patch_kw["binding"] = None
            elif isinstance(args.get("binding"), dict):
                patch_kw["binding"] = GoalNodeBinding(**args["binding"])
            try:
                return goal_map.patch_goal_node(
                    node_id=existing_id,
                    payload=GoalNodePatch(**patch_kw),
                    ctx=ctx,
                )
            except HTTPException as exc:
                if (
                    exc.status_code == 409
                    and isinstance(exc.detail, dict)
                    and exc.detail.get("code") == "TRADE_OFF_GATE_REQUIRED"
                ):
                    return {"trade_off_gate_required": True, **exc.detail}
                raise

        if not args.get("tier") or not args.get("title"):
            raise ValueError("Provide tier and title when creating a new goal node, or nodes array")
        create_kw: dict[str, Any] = {
            "tier": str(args["tier"]),
            "title": str(args["title"]),
            "description": str(args.get("description") or ""),
            "status": str(args.get("status") or "active"),
            "visibility": str(args.get("visibility") or "solo"),
            "sort_order": int(args.get("sort_order") or 0),
        }
        if args.get("parent_id"):
            create_kw["parent_id"] = str(args["parent_id"])
        if args.get("due_date"):
            create_kw["due_date"] = str(args["due_date"])
        if args.get("color"):
            create_kw["color"] = str(args["color"])
        if args.get("likely_failure_point") is not None:
            create_kw["likely_failure_point"] = str(args["likely_failure_point"])
        if args.get("recovery_rule") is not None:
            create_kw["recovery_rule"] = str(args["recovery_rule"])
        if args.get("friction_level"):
            create_kw["friction_level"] = str(args["friction_level"])
        if args.get("scheduled_date"):
            create_kw["scheduled_date"] = str(args["scheduled_date"])
        if args.get("estimated_sprints") is not None:
            create_kw["estimated_sprints"] = int(args["estimated_sprints"])
        if args.get("pillar_state"):
            create_kw["pillar_state"] = str(args["pillar_state"])
        if args.get("indicator_type"):
            create_kw["indicator_type"] = str(args["indicator_type"])
        if args.get("demote_pillar_id"):
            create_kw["demote_pillar_id"] = str(args["demote_pillar_id"])
        if args.get("override_rationale"):
            create_kw["override_rationale"] = str(args["override_rationale"])
        if isinstance(args.get("binding"), dict):
            create_kw["binding"] = GoalNodeBinding(**args["binding"])
        try:
            return goal_map.upsert_goal_node(
                payload=GoalNodeUpsert(**create_kw),
                ctx=ctx,
            )
        except HTTPException as exc:
            if (
                exc.status_code == 409
                and isinstance(exc.detail, dict)
                and exc.detail.get("code") == "TRADE_OFF_GATE_REQUIRED"
            ):
                return {"trade_off_gate_required": True, **exc.detail}
            raise

    if name == "delete_goal_node":
        return goal_map.delete_goal_node(
            node_id=str(args["node_id"]).strip(),
            cascade=bool(args.get("cascade", False)),
            ctx=ctx,
        )

    if name == "log_focus_sprint":
        sprint_kw: dict[str, Any] = {
            "node_id": str(args["node_id"]).strip(),
            "duration_minutes": int(args["duration_minutes"]),
            "planned_minutes": int(args.get("planned_minutes") or 90),
            "status": str(args.get("status") or "completed"),
            "friction_note": str(args.get("friction_note") or ""),
            "mark_leaf_done": bool(args.get("mark_leaf_done", False)),
        }
        if args.get("date"):
            sprint_kw["date"] = str(args["date"])
        if args.get("effort_rpe") is not None:
            sprint_kw["effort_rpe"] = int(args["effort_rpe"])
        return focus.create_focus_sprint(
            payload=FocusSprintCreate(**sprint_kw),
            ctx=ctx,
        )

    if name == "get_focus_telemetry":
        days_val = max(1, min(90, int(args.get("days") or 14)))
        target_dt = str(args["target_date"]).strip() if args.get("target_date") else None
        return focus.get_focus_telemetry(
            days=days_val,
            target_date=target_dt,
            scope=str(args.get("scope") or "solo"),  # type: ignore[arg-type]
            ctx=ctx,
        )

    if name == "update_milestone_premortem":
        return focus.update_milestone_premortem(
            node_id=str(args["node_id"]).strip(),
            payload=MilestonePremortemUpdate(
                likely_failure_point=str(args.get("likely_failure_point") or ""),
                recovery_rule=str(args.get("recovery_rule") or ""),
            ),
            ctx=ctx,
        )

    if name == "get_goal_alignment_audit":
        return goal_strategy.get_alignment_audit(
            scope=str(args.get("scope") or "household"),  # type: ignore[arg-type]
            currency=str(args.get("currency") or "GBP"),  # type: ignore[arg-type]
            ctx=ctx,
        )

    if name == "resolve_orphan_todo":
        res_kw: dict[str, Any] = {
            "action": str(args["action"]).strip(),
            "defer_days": max(1, min(180, int(args.get("defer_days") or 7))),
        }
        if args.get("goal_node_id"):
            res_kw["goal_node_id"] = str(args["goal_node_id"]).strip()
        if args.get("defer_until"):
            res_kw["defer_until"] = str(args["defer_until"]).strip()
        return goal_strategy.resolve_orphan_todo(
            brain_item_id=str(args["brain_item_id"]).strip(),
            payload=OrphanResolveRequest(**res_kw),
            ctx=ctx,
        )

    if name == "generate_executive_review":
        rev_kw: dict[str, Any] = {
            "scope": str(args.get("scope") or "household"),
            "currency": str(args.get("currency") or "GBP"),
            "stagnant_days": max(7, min(180, int(args.get("stagnant_days") or 30))),
            "save_to_brain": bool(args.get("save_to_brain", False)),
        }
        if args.get("quarter"):
            rev_kw["quarter"] = str(args["quarter"]).strip()
        return goal_strategy.generate_executive_review(
            payload=ExecutiveReviewGenerateRequest(**rev_kw),
            ctx=ctx,
        )

    if name == "docs_search":
        return documents.search_documents_for_mcp(
            ctx,
            query=str(args.get("query") or ""),
            owner=str(args["owner"]).strip() if args.get("owner") else None,
            category=str(args["category"]).strip() if args.get("category") else None,
            tax_year=str(args["tax_year"]).strip() if args.get("tax_year") else None,
            packet=str(args["packet"]).strip() if args.get("packet") else None,
            include_expired=bool(args.get("include_expired", False)),
            limit=max(1, min(int(args.get("limit") or 20), 50)),
        )

    if name == "docs_get_brief":
        return documents.get_brief_for_mcp(
            ctx,
            owner=str(args["owner"]).strip() if args.get("owner") else None,
            packet=str(args["packet"]).strip() if args.get("packet") else None,
            topic=str(args["topic"]).strip() if args.get("topic") else None,
            include_expired=bool(args.get("include_expired", False)),
        )

    if name == "docs_expiring":
        return documents.get_expiring_documents_summary(
            ctx,
            days=max(1, min(int(args.get("days") or 90), 730)),
            owner=str(args["owner"]).strip() if args.get("owner") else None,
        )

    if name == "docs_upsert_metadata":
        doc_id = str(args.get("doc_id") or "").strip()
        if not doc_id:
            raise ValueError("doc_id is required")
        patch_kw: dict[str, Any] = {}
        for field in (
            "title",
            "owner",
            "category",
            "tax_year",
            "lifecycle",
            "issuer",
            "summary",
            "sensitivity",
        ):
            if args.get(field) is not None:
                patch_kw[field] = str(args[field])
        for date_field in ("issue_date", "expiry_date"):
            if date_field in args:
                patch_kw[date_field] = (
                    str(args[date_field]) if args[date_field] is not None else None
                )
        if args.get("packets") is not None:
            patch_kw["packets"] = [str(p) for p in args["packets"]]
        if args.get("search_keywords") is not None:
            patch_kw["search_keywords"] = [str(k) for k in args["search_keywords"]]
        if args.get("facts") is not None:
            raw_facts = args["facts"]
            facts_map: dict[str, Any] = {}
            if isinstance(raw_facts, dict):
                facts_map = dict(raw_facts)
            elif isinstance(raw_facts, list):
                for entry in raw_facts:
                    if isinstance(entry, dict) and entry.get("key"):
                        facts_map[str(entry["key"]).strip()] = entry.get("value", "")
            patch_kw["facts"] = facts_map
        if args.get("replace_facts") is not None:
            patch_kw["replace_facts"] = bool(args["replace_facts"])
        if args.get("pinned_wallet") is not None:
            patch_kw["pinned_wallet"] = bool(args["pinned_wallet"])
        if args.get("verified") is not None:
            patch_kw["verified"] = bool(args["verified"])

        updated = documents.patch_document(
            doc_id=doc_id,
            payload=DocumentPatch(**patch_kw),
            ctx=ctx,
        )
        return project_doc_for_mcp(updated, include_urls=False)

    raise KeyError(f"Unknown tool: {name}")


# ── JSON-RPC 2.0 Streamable HTTP Handler ─────────────────────────────────────


def _jsonrpc_error(req_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


def _handle_jsonrpc_message(
    msg: dict[str, Any], ctx: AuthContext
) -> tuple[dict[str, Any] | None, str | None]:
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or "method" not in msg:
        return _jsonrpc_error(None, -32600, "Invalid JSON-RPC 2.0 request"), None

    method = str(msg["method"])
    has_id = "id" in msg and msg["id"] is not None
    req_id = msg.get("id")
    params = msg.get("params") if isinstance(msg.get("params"), dict) else {}

    # Notifications have no id and expect no JSON-RPC reply
    if method.startswith("notifications/") or not has_id:
        return None, None

    if method == "initialize":
        client_ver = str(params.get("protocolVersion") or DEFAULT_PROTOCOL_VERSION)
        negotiated = (
            client_ver if client_ver in SUPPORTED_PROTOCOL_VERSIONS else DEFAULT_PROTOCOL_VERSION
        )
        session_id = f"arca_sess_{secrets.token_hex(12)}"
        return (
            {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": negotiated,
                    "capabilities": {"tools": {"listChanged": True}},
                    "serverInfo": {"name": "arca", "version": "1.6.1"},
                    "instructions": SERVER_INSTRUCTIONS,
                },
            },
            session_id,
        )

    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}, None

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOL_DEFINITIONS}}, None

    if method == "tools/call":
        tool_name = str(params.get("name") or "")
        tool_args = params.get("arguments")
        if not isinstance(tool_args, dict):
            tool_args = {}
        try:
            result = _execute_tool(tool_name, tool_args, ctx)
            structured = result if isinstance(result, dict) else {"items": result}
            return (
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [{"type": "text", "text": json.dumps(result, default=str)}],
                        "structuredContent": structured,
                        "isError": False,
                    },
                },
                None,
            )
        except KeyError as exc:
            return _jsonrpc_error(req_id, -32602, str(exc)), None
        except HTTPException as exc:
            return (
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [{"type": "text", "text": f"Error: {exc.detail}"}],
                        "isError": True,
                    },
                },
                None,
            )
        except Exception as exc:
            return (
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [{"type": "text", "text": f"Error: {exc}"}],
                        "isError": True,
                    },
                },
                None,
            )

    if method in {"resources/list", "prompts/list"}:
        key = "resources" if method.startswith("resources") else "prompts"
        return {"jsonrpc": "2.0", "id": req_id, "result": {key: []}}, None

    return _jsonrpc_error(req_id, -32601, f"Method not found: {method}"), None


@router.options("/mcp")
@router.options("/mcp/")
def mcp_options() -> Response:
    return Response(status_code=204, headers=MCP_CORS_HEADERS)


@router.get("/mcp")
@router.get("/mcp/")
def mcp_get(request: Request) -> Response:
    ctx = _authenticate_mcp(request)
    if not ctx:
        return _unauthorized_response(request)
    # Stateless Lambda Streamable HTTP server: server-initiated SSE stream not offered
    return Response(
        status_code=405,
        headers={**MCP_CORS_HEADERS, "Allow": "POST, DELETE, OPTIONS"},
    )


@router.delete("/mcp")
@router.delete("/mcp/")
def mcp_delete(request: Request) -> Response:
    ctx = _authenticate_mcp(request)
    if not ctx:
        return _unauthorized_response(request)
    return Response(status_code=204, headers=MCP_CORS_HEADERS)


@router.post("/mcp")
@router.post("/mcp/")
async def mcp_post(request: Request) -> Response:
    ctx = _authenticate_mcp(request)
    if not ctx:
        return _unauthorized_response(request)

    try:
        payload = await request.json()
    except Exception:
        return JSONResponse(
            status_code=400,
            content=_jsonrpc_error(None, -32700, "Parse error: invalid JSON"),
            headers=MCP_CORS_HEADERS,
        )

    headers = dict(MCP_CORS_HEADERS)
    if isinstance(payload, list):
        responses: list[dict[str, Any]] = []
        for item in payload:
            reply, sid = _handle_jsonrpc_message(item, ctx)
            if sid:
                headers["Mcp-Session-Id"] = sid
            if reply is not None:
                responses.append(reply)
        if not responses:
            return Response(status_code=202, headers=headers)
        return JSONResponse(content=responses, headers=headers)

    reply, sid = _handle_jsonrpc_message(payload, ctx)
    if sid:
        headers["Mcp-Session-Id"] = sid
    if reply is None:
        return Response(status_code=202, headers=headers)
    return JSONResponse(content=reply, headers=headers)
