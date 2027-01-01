from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field

CurrencyCode = Literal["GBP", "USD", "INR", "EUR"]
AccountClass = Literal[
    "cash", "brokerage", "pension", "property", "gold", "credit_card", "loan", "other"
]
CommodityType = Literal["gold_24k", "gold_22k", "gold_18k", "silver"]


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


# ── Auth & Household ──────────────────────────────────────────────────────────
class UserProfile(BaseModel):
    user_id: str
    email: str
    name: str
    household_id: str
    default_currency: CurrencyCode = "GBP"


class UpdateProfileRequest(BaseModel):
    name: str | None = None
    default_currency: CurrencyCode | None = None


class JoinHouseholdRequest(BaseModel):
    invite_code: str = Field(min_length=4, max_length=32)


class ApiKeyCreate(BaseModel):
    name: str = Field(default="Gemini CLI MCP", min_length=1, max_length=80)


# ── Accounts & Ledger ─────────────────────────────────────────────────────────
class AccountCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    institution: str = Field(default="", max_length=120)
    classification: Literal["asset", "liability"] = "asset"
    account_class: AccountClass = "cash"
    balance: float = 0.0
    currency: CurrencyCode = "GBP"
    commodity_type: CommodityType | None = None
    weight_grams: float | None = Field(default=None, ge=0)
    cost_basis: float | None = Field(default=None, ge=0)


class AccountUpdate(BaseModel):
    name: str | None = None
    institution: str | None = None
    balance: float | None = None
    currency: CurrencyCode | None = None
    account_class: AccountClass | None = None
    commodity_type: CommodityType | None = None
    weight_grams: float | None = Field(default=None, ge=0)
    cost_basis: float | None = Field(default=None, ge=0)


class AccountTransactionCreate(BaseModel):
    amount: float
    transaction_type: Literal["income", "expense", "transfer_in", "transfer_out"] = "expense"
    category: str = "General"
    description: str = ""
    date: str | None = None


class TransferCreate(BaseModel):
    from_account_id: str
    to_account_id: str
    amount: float = Field(gt=0)
    currency: CurrencyCode = "GBP"
    note: str = ""
    date: str | None = None


# ── Expenses & Rules ──────────────────────────────────────────────────────────
class ExpenseCreate(BaseModel):
    merchant: str = Field(min_length=1, max_length=200)
    category: str = Field(default="Uncategorized", max_length=100)
    amount: float = Field(gt=0)
    currency: CurrencyCode = "GBP"
    date: str | None = None
    is_joint: bool = False


class ExpenseUpdate(BaseModel):
    merchant: str | None = None
    category: str | None = None
    amount: float | None = None
    is_joint: bool | None = None
    uncategorized: bool | None = None
    save_rule: bool = False


class ExpenseCommitItem(BaseModel):
    date: str
    merchant: str = Field(min_length=1, max_length=200)
    amount: float = Field(gt=0)
    currency: CurrencyCode = "GBP"
    category: str = Field(default="Uncategorized", max_length=100)
    is_joint: bool = False


class ExpenseCommitRequest(BaseModel):
    items: list[ExpenseCommitItem] = Field(default_factory=list)


class CategoryRuleCreate(BaseModel):
    pattern: str = Field(min_length=1, max_length=200)
    category: str = Field(min_length=1, max_length=100)


class BudgetUpsert(BaseModel):
    monthly_limit: float = Field(ge=0)
    currency: CurrencyCode = "GBP"
    category_limits: dict[str, float] = Field(default_factory=dict)


# ── Portfolio & Holdings ──────────────────────────────────────────────────────
class PortfolioCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    broker: str = Field(default="Manual", max_length=120)


class HoldingUpsert(BaseModel):
    ticker: str = Field(min_length=1, max_length=24)
    name: str = ""
    shares: float = Field(gt=0)
    avg_cost: float = Field(ge=0)
    currency: CurrencyCode = "USD"
    market: Literal["US", "UK", "IN", "EU"] = "US"
    sector: str = "Equity"


class ManualTradeCreate(BaseModel):
    action: Literal["buy", "sell", "deposit", "withdraw", "dividend"] = "buy"
    ticker: str = Field(default="", max_length=24)
    name: str = ""
    shares: float = Field(default=0.0, ge=0)
    price: float = Field(default=0.0, ge=0)
    total: float = Field(default=0.0, ge=0)
    currency: CurrencyCode = "USD"
    executed_at: str | None = None
    external_id: str | None = Field(default=None, max_length=128)


class ManualTradeBulkRequest(BaseModel):
    trades: list[ManualTradeCreate] = Field(min_length=1, max_length=100)


class TradeDeleteRequest(BaseModel):
    trade_id: str | None = None
    trade_ids: list[str] | None = Field(default=None, min_length=1, max_length=50)


class TradeMoveRequest(BaseModel):
    source_portfolio_id: str = Field(min_length=1)
    target_portfolio_id: str = Field(min_length=1)
    trade_ids: list[str] = Field(min_length=1, max_length=50)


# ── Goals & Automations ───────────────────────────────────────────────────────
class GoalCreate(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    category: str = "Savings"
    target_amount: float = Field(gt=0)
    current_amount: float = Field(default=0.0, ge=0)
    currency: CurrencyCode = "GBP"
    target_date: str
    linked_label: str = "Manual"
    linked_account_ids: list[str] = Field(default_factory=list)
    linked_portfolio_ids: list[str] = Field(default_factory=list)
    is_shared: bool = True
    monthly_contribution: float = Field(default=0.0, ge=0)


class GoalUpdate(BaseModel):
    title: str | None = None
    category: str | None = None
    target_amount: float | None = None
    current_amount: float | None = None
    currency: CurrencyCode | None = None
    target_date: str | None = None
    linked_label: str | None = None
    linked_account_ids: list[str] | None = None
    linked_portfolio_ids: list[str] | None = None
    is_shared: bool | None = None
    monthly_contribution: float | None = None


class GoalContributionCreate(BaseModel):
    amount: float = Field(gt=0)
    currency: CurrencyCode = "GBP"
    note: str = ""
    date: str | None = None


class AutomationToggle(BaseModel):
    enabled: bool


# ── Second Brain (Unified Knowledge Base) ─────────────────────────────────────
BrainItemType = Literal["memory", "todo", "workout", "note"]
BrainVisibility = Literal["solo", "household"]
BrainStatus = Literal["active", "open", "done", "archived"]


class BrainItemUpsert(BaseModel):
    id: str | None = None
    type: BrainItemType = "memory"
    title: str = Field(min_length=1, max_length=240)
    content: str = Field(default="", max_length=16000)
    status: BrainStatus | None = None
    date: str | None = None
    pinned: bool = False
    tags: list[str] = Field(default_factory=list)
    search_keywords: list[str] = Field(default_factory=list)
    visibility: BrainVisibility = "solo"
    source: Literal["web", "gemini", "cli", "mcp", "whatsapp"] = "web"
    metadata: dict[str, object] = Field(default_factory=dict)


class BrainItemPatch(BaseModel):
    type: BrainItemType | None = None
    title: str | None = Field(default=None, min_length=1, max_length=240)
    content: str | None = Field(default=None, max_length=16000)
    status: BrainStatus | None = None
    date: str | None = None
    pinned: bool | None = None
    tags: list[str] | None = None
    search_keywords: list[str] | None = None
    visibility: BrainVisibility | None = None
    metadata: dict[str, object] | None = None


class SynthesisUpsertItem(BaseModel):
    id: str | None = None
    type: BrainItemType = "memory"
    title: str = Field(min_length=1, max_length=240)
    content: str = Field(default="", max_length=16000)
    date: str | None = None
    pinned: bool = False
    tags: list[str] = Field(default_factory=list)
    search_keywords: list[str] = Field(default_factory=list)
    visibility: BrainVisibility = "solo"
    tickers: list[str] = Field(default_factory=list)
    sentiment: Literal["bullish", "bearish", "cautious", "neutral", "none"] | None = None
    priority: Literal["low", "medium", "high"] | None = None
    recurrence: Literal["daily", "weekly", "monthly"] | None = None
    source_refs: list[str] = Field(default_factory=list)
    carry_attachments: bool = True


class BrainSynthesisCommitRequest(BaseModel):
    upserts: list[SynthesisUpsertItem] = Field(default_factory=list, max_length=30)
    archive_raw_ids: list[str] = Field(default_factory=list, max_length=100)
    prune_noise_ids: list[str] = Field(default_factory=list, max_length=100)
    summary: str = Field(default="", max_length=500)
    source: Literal["gemini", "cli", "mcp", "web"] = "gemini"


# ── Zero-Knowledge E2EE Password Vault ────────────────────────────────────────
class VaultSetupRequest(BaseModel):
    salt_b64: str = Field(min_length=16, max_length=128)
    kdf: Literal["PBKDF2-SHA256"] = "PBKDF2-SHA256"
    iterations: int = Field(default=600000, ge=300000, le=2000000)
    verifier_iv_b64: str = Field(min_length=12, max_length=64)
    verifier_ct_b64: str = Field(min_length=16, max_length=512)
    public_key_spki_b64: str = Field(min_length=100, max_length=4096)
    enc_priv_iv_b64: str = Field(min_length=12, max_length=64)
    enc_priv_ct_b64: str = Field(min_length=100, max_length=16384)


class VaultCipherItemUpsert(BaseModel):
    id: str | None = Field(default=None, max_length=64)
    label: str = Field(min_length=1, max_length=160)
    category: str = Field(default="Login", max_length=60)
    iv_b64: str = Field(min_length=12, max_length=64)
    ciphertext_b64: str = Field(min_length=16, max_length=65536)


class VaultSealUpsert(BaseModel):
    id: str | None = Field(default=None, max_length=64)
    label: str = Field(min_length=1, max_length=160)
    password: str = Field(min_length=1, max_length=4096)
    username: str = Field(default="", max_length=320)
    url: str = Field(default="", max_length=1000)
    category: str = Field(default="Login", max_length=60)
    notes: str = Field(default="", max_length=4000)
    source: Literal["gemini", "cli", "mcp", "web"] = "gemini"


class VaultSealBulkRequest(BaseModel):
    items: list[VaultSealUpsert] = Field(min_length=1, max_length=50)
