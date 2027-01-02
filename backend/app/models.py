import math
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

CurrencyCode = Literal["GBP", "USD", "INR", "EUR"]
AccountClass = Literal[
    "cash", "brokerage", "pension", "property", "gold", "credit_card", "loan", "other"
]
CommodityType = Literal["gold_24k", "gold_22k", "gold_18k", "silver"]
ExpenseEntryType = Literal["expense", "credit", "refund"]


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
def _normalize_signed_expense_amount(
    amount: float,
    is_refund: bool,
    entry_type: ExpenseEntryType | None,
) -> tuple[float, bool, Literal["expense", "credit"]]:
    if not math.isfinite(amount) or amount == 0:
        raise ValueError("amount must be a finite non-zero number")
    if entry_type == "expense" and (is_refund or amount < 0):
        raise ValueError(
            "entry_type='expense' cannot be combined with a negative amount or is_refund=True"
        )
    if amount < 0 or is_refund or entry_type in ("credit", "refund"):
        return -abs(amount), True, "credit"
    return abs(amount), False, "expense"


class ExpenseCreate(BaseModel):
    merchant: str = Field(min_length=1, max_length=200)
    category: str = Field(default="Uncategorized", max_length=100)
    amount: float
    currency: CurrencyCode = "GBP"
    date: str | None = None
    is_joint: bool = False
    is_refund: bool = False
    entry_type: ExpenseEntryType | None = None

    @model_validator(mode="after")
    def _normalize_refund(self) -> "ExpenseCreate":
        amount, is_refund, entry_type = _normalize_signed_expense_amount(
            self.amount, self.is_refund, self.entry_type
        )
        self.amount = amount
        self.is_refund = is_refund
        self.entry_type = entry_type
        return self


class ExpenseUpdate(BaseModel):
    merchant: str | None = None
    category: str | None = None
    amount: float | None = None
    is_joint: bool | None = None
    is_refund: bool | None = None
    entry_type: ExpenseEntryType | None = None
    uncategorized: bool | None = None
    save_rule: bool = False

    @model_validator(mode="after")
    def _validate_refund_patch(self) -> "ExpenseUpdate":
        if self.entry_type == "expense" and self.is_refund is True:
            raise ValueError("entry_type='expense' cannot be combined with is_refund=True")
        if self.entry_type in ("credit", "refund") and self.is_refund is False:
            raise ValueError(
                f"entry_type='{self.entry_type}' cannot be combined with is_refund=False"
            )

        if self.amount is not None:
            if not math.isfinite(self.amount) or self.amount == 0:
                raise ValueError("amount must be a finite non-zero number")
            if self.amount < 0 and (self.entry_type == "expense" or self.is_refund is False):
                raise ValueError(
                    "Negative amount cannot be combined with expense / is_refund=False"
                )
            is_credit = (
                self.amount < 0
                or self.is_refund is True
                or self.entry_type in ("credit", "refund")
            )
            if is_credit:
                self.amount = -abs(self.amount)
                self.is_refund = True
                self.entry_type = "credit"
            else:
                self.amount = abs(self.amount)
                self.is_refund = False
                self.entry_type = "expense"
        elif self.is_refund is not None or self.entry_type is not None:
            want_refund = (
                self.is_refund
                if self.is_refund is not None
                else self.entry_type in ("credit", "refund")
            )
            self.is_refund = bool(want_refund)
            self.entry_type = "credit" if want_refund else "expense"
        return self


class ExpenseDeleteRequest(BaseModel):
    expense_id: str | None = None
    expense_ids: list[str] | None = Field(default=None, min_length=1, max_length=50)

    @model_validator(mode="after")
    def _require_any_id(self) -> "ExpenseDeleteRequest":
        has_single = bool(self.expense_id and self.expense_id.strip())
        has_batch = bool(self.expense_ids and any(str(x).strip() for x in self.expense_ids))
        if not has_single and not has_batch:
            raise ValueError("Provide expense_id or a non-empty expense_ids list (1-50 IDs)")
        return self


class ExpenseUpdateItem(ExpenseUpdate):
    expense_id: str = Field(min_length=1, max_length=64)

    @field_validator("expense_id", mode="before")
    @classmethod
    def _strip_expense_id(cls, v: object) -> object:
        return v.strip() if isinstance(v, str) else v


class ExpenseBatchUpdateRequest(BaseModel):
    items: list[ExpenseUpdateItem] = Field(min_length=1, max_length=50)


class ExpenseCommitItem(BaseModel):
    date: str
    merchant: str = Field(min_length=1, max_length=200)
    amount: float
    currency: CurrencyCode = "GBP"
    category: str = Field(default="Uncategorized", max_length=100)
    is_joint: bool = False
    is_refund: bool = False
    entry_type: ExpenseEntryType | None = None

    @model_validator(mode="after")
    def _normalize_refund(self) -> "ExpenseCommitItem":
        amount, is_refund, entry_type = _normalize_signed_expense_amount(
            self.amount, self.is_refund, self.entry_type
        )
        self.amount = amount
        self.is_refund = is_refund
        self.entry_type = entry_type
        return self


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


# ── Autonomous Feature Dev Jobs (Runner-Agnostic Control Plane) ──────────────
DevJobStatus = Literal[
    "queued",
    "planning",
    "awaiting_approval",
    "approved",
    "building",
    "pr_open",
    "needs_revision",
    "completed",
    "failed",
    "cancelled",
]
DevJobMode = Literal["plan_first", "auto_pr"]
DevJobScope = Literal["backend", "frontend", "mcp", "infra", "docs", "worker"]
DevJobPriority = Literal["low", "medium", "high"]
DevJobExecutorKind = Literal["agy_local", "agy_remote", "github_actions", "custom"]
DevJobAction = Literal["approve", "request_revision", "cancel", "requeue", "complete"]


class DevJobCreate(BaseModel):
    title: str = Field(min_length=3, max_length=180)
    description: str = Field(min_length=5, max_length=8000)
    rationale: str = Field(default="", max_length=2000)
    acceptance_criteria: list[str] = Field(default_factory=list, max_length=20)
    scope: list[DevJobScope] = Field(default_factory=lambda: ["backend", "frontend"], max_length=6)
    mode: DevJobMode = "plan_first"
    priority: DevJobPriority = "medium"
    target_repo: str = Field(default="hk1997/arca", min_length=3, max_length=120)
    base_branch: str = Field(default="main", min_length=1, max_length=80)
    allow_protected_paths: bool = False
    issue_url: str = Field(default="", max_length=500)
    issue_number: int | None = Field(default=None, ge=1)
    source: Literal["gemini", "cli", "mcp", "web", "github"] = "gemini"
    metadata: dict[str, object] = Field(default_factory=dict)

    @field_validator("title", "description", mode="before")
    @classmethod
    def _strip_required_text(cls, v: object) -> object:
        return v.strip() if isinstance(v, str) else v


class DevJobActionRequest(BaseModel):
    action: DevJobAction
    comment: str = Field(default="", max_length=4000)
    allow_protected_paths: bool | None = None


class DevJobClaimRequest(BaseModel):
    runner_id: str = Field(min_length=2, max_length=120)
    executor_kind: DevJobExecutorKind = "agy_local"
    lease_seconds: int = Field(default=1800, ge=60, le=7200)
    target_repo: str = Field(default="hk1997/arca", min_length=3, max_length=120)

    @field_validator("runner_id", "target_repo", mode="before")
    @classmethod
    def _strip_claim_fields(cls, v: object) -> object:
        return v.strip() if isinstance(v, str) else v


class DevJobRunnerUpdate(BaseModel):
    runner_id: str = Field(min_length=2, max_length=120)
    status: Literal["planning", "awaiting_approval", "building", "pr_open", "failed"]
    summary: str = Field(default="", max_length=1000)
    plan_markdown: str | None = Field(default=None, max_length=24000)
    branch_name: str | None = Field(default=None, max_length=160)
    pr_url: str | None = Field(default=None, max_length=500)
    pr_number: int | None = Field(default=None, ge=1)
    issue_url: str | None = Field(default=None, max_length=500)
    issue_number: int | None = Field(default=None, ge=1)
    blocked_paths: list[str] | None = Field(default=None, max_length=50)
    error: str | None = Field(default=None, max_length=4000)
    extend_lease_seconds: int | None = Field(default=None, ge=60, le=7200)
    artifacts: dict[str, object] | None = None

    @field_validator("runner_id", mode="before")
    @classmethod
    def _strip_runner_id(cls, v: object) -> object:
        return v.strip() if isinstance(v, str) else v


# ── Goal Mind Map (Living Goal Graph & Telemetry Lens) ────────────────────────
GoalNodeTier = Literal["core", "pillar", "milestone", "leaf"]
GoalNodeStatus = Literal["active", "completed", "paused", "archived"]
GoalBindingKind = Literal[
    "financial_goal",
    "account",
    "portfolio",
    "net_worth",
    "workout_pr",
    "workout_metric",
    "brain_todo",
    "brain_memory",
]
GoalBindingMetric = Literal[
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
]
GoalMapLens = Literal["telemetry", "focus", "alignment"]
GoalFrictionLevel = Literal["low", "medium", "high"]
FocusSprintStatus = Literal["completed", "aborted"]
GoalPillarState = Literal["active", "maintenance", "archived"]
GoalIndicatorType = Literal["lagging", "leading", "unclassified"]
OrphanResolveAction = Literal["link", "defer", "archive"]


def _validate_iso_date_opt(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    if len(cleaned) != 10 or cleaned[4] != "-" or cleaned[7] != "-":
        raise ValueError("date must be formatted as YYYY-MM-DD")
    try:
        datetime.strptime(cleaned, "%Y-%m-%d")
    except ValueError as exc:
        raise ValueError("date must be a valid YYYY-MM-DD date") from exc
    return cleaned


class GoalNodeBinding(BaseModel):
    kind: GoalBindingKind
    entity_id: str | None = Field(default=None, max_length=128)
    exercise_name: str | None = Field(default=None, max_length=120)
    metric: GoalBindingMetric | None = None
    target_value: float | None = Field(default=None, gt=0)
    currency: CurrencyCode = "GBP"
    todo_tag: str | None = Field(default=None, max_length=60)

    @field_validator("entity_id", "exercise_name", "todo_tag", mode="before")
    @classmethod
    def _clean_optional_str(cls, v: object) -> object:
        if isinstance(v, str):
            stripped = v.strip()
            return stripped or None
        return v

    @field_validator("target_value")
    @classmethod
    def _check_finite_target(cls, v: float | None) -> float | None:
        if v is not None and not math.isfinite(v):
            raise ValueError("target_value must be a finite positive number")
        return v


class GoalNodeUpsert(BaseModel):
    id: str | None = Field(default=None, max_length=64)
    tier: GoalNodeTier
    parent_id: str | None = Field(default=None, max_length=64)
    title: str = Field(min_length=1, max_length=160)
    description: str = Field(default="", max_length=2000)
    status: GoalNodeStatus = "active"
    visibility: BrainVisibility = "solo"
    due_date: str | None = Field(default=None, max_length=32)
    sort_order: int = 0
    color: str | None = Field(default=None, max_length=32)
    binding: GoalNodeBinding | None = None
    # Phase 2 Huberman Neuroscience & Focus Execution fields (additive)
    likely_failure_point: str = Field(default="", max_length=600)
    recovery_rule: str = Field(default="", max_length=600)
    friction_level: GoalFrictionLevel = "medium"
    scheduled_date: str | None = Field(default=None, max_length=32)
    estimated_sprints: int = Field(default=1, ge=1, le=20)
    # Phase 3 HBR Strategy, Porter Trade-Off Gate & Leading/Lagging fields (additive)
    pillar_state: GoalPillarState = "active"
    indicator_type: GoalIndicatorType | None = None
    demote_pillar_id: str | None = Field(default=None, max_length=64)
    override_rationale: str | None = Field(default=None, max_length=600)

    @field_validator("title", "description", "likely_failure_point", "recovery_rule", mode="before")
    @classmethod
    def _strip_text(cls, v: object) -> object:
        return v.strip() if isinstance(v, str) else v

    @field_validator(
        "id", "parent_id", "color", "demote_pillar_id", "override_rationale", mode="before"
    )
    @classmethod
    def _clean_opt_ids(cls, v: object) -> object:
        if isinstance(v, str):
            stripped = v.strip()
            return stripped or None
        return v

    @field_validator("due_date", "scheduled_date")
    @classmethod
    def _check_dates(cls, v: str | None) -> str | None:
        return _validate_iso_date_opt(v)


class GoalNodeBatchUpsert(BaseModel):
    nodes: list[GoalNodeUpsert] = Field(min_length=1, max_length=25)


class GoalNodePatch(BaseModel):
    tier: GoalNodeTier | None = None
    parent_id: str | None = Field(default=None, max_length=64)
    title: str | None = Field(default=None, min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=2000)
    status: GoalNodeStatus | None = None
    visibility: BrainVisibility | None = None
    due_date: str | None = Field(default=None, max_length=32)
    sort_order: int | None = None
    color: str | None = Field(default=None, max_length=32)
    binding: GoalNodeBinding | None = None
    # Phase 2 Huberman Neuroscience & Focus Execution fields (additive)
    likely_failure_point: str | None = Field(default=None, max_length=600)
    recovery_rule: str | None = Field(default=None, max_length=600)
    friction_level: GoalFrictionLevel | None = None
    scheduled_date: str | None = Field(default=None, max_length=32)
    estimated_sprints: int | None = Field(default=None, ge=1, le=20)
    # Phase 3 HBR Strategy, Porter Trade-Off Gate & Leading/Lagging fields (additive)
    pillar_state: GoalPillarState | None = None
    indicator_type: GoalIndicatorType | None = None
    demote_pillar_id: str | None = Field(default=None, max_length=64)
    override_rationale: str | None = Field(default=None, max_length=600)

    @field_validator("title", "description", "likely_failure_point", "recovery_rule", mode="before")
    @classmethod
    def _strip_patch_text(cls, v: object) -> object:
        return v.strip() if isinstance(v, str) else v

    @field_validator("parent_id", "color", "demote_pillar_id", "override_rationale", mode="before")
    @classmethod
    def _clean_patch_opt_str(cls, v: object) -> object:
        if isinstance(v, str):
            stripped = v.strip()
            return stripped or None
        return v

    @field_validator("due_date", "scheduled_date")
    @classmethod
    def _check_patch_dates(cls, v: str | None) -> str | None:
        return _validate_iso_date_opt(v)


class OrphanResolveRequest(BaseModel):
    action: OrphanResolveAction
    goal_node_id: str | None = Field(default=None, max_length=64)
    defer_days: int = Field(default=7, ge=1, le=180)
    defer_until: str | None = Field(default=None, max_length=32)

    @field_validator("goal_node_id", mode="before")
    @classmethod
    def _clean_goal_node_id(cls, v: object) -> object:
        if isinstance(v, str):
            stripped = v.strip()
            return stripped or None
        return v

    @field_validator("defer_until")
    @classmethod
    def _check_defer_until(cls, v: str | None) -> str | None:
        return _validate_iso_date_opt(v)

    @model_validator(mode="after")
    def _validate_link_target(self) -> "OrphanResolveRequest":
        if self.action == "link" and not self.goal_node_id:
            raise ValueError("goal_node_id is required when action='link'")
        return self


class ExecutiveReviewGenerateRequest(BaseModel):
    quarter: str | None = Field(default=None, max_length=16)
    scope: BrainVisibility = "household"
    currency: CurrencyCode = "GBP"
    stagnant_days: int = Field(default=30, ge=7, le=180)
    save_to_brain: bool = False

    @field_validator("quarter", mode="before")
    @classmethod
    def _clean_quarter(cls, v: object) -> object:
        if isinstance(v, str):
            stripped = v.strip().upper()
            return stripped or None
        return v

    @field_validator("quarter")
    @classmethod
    def _validate_quarter(cls, v: str | None) -> str | None:
        if v is None:
            return None
        if len(v) != 7 or v[4] != "-" or v[5] != "Q" or v[6] not in {"1", "2", "3", "4"}:
            raise ValueError("quarter must be formatted as YYYY-Q1..Q4")
        if not v[:4].isdigit():
            raise ValueError("quarter year must be 4 digits")
        return v


class MilestonePremortemUpdate(BaseModel):
    likely_failure_point: str = Field(default="", max_length=600)
    recovery_rule: str = Field(default="", max_length=600)

    @field_validator("likely_failure_point", "recovery_rule", mode="before")
    @classmethod
    def _strip_premortem_text(cls, v: object) -> object:
        return v.strip() if isinstance(v, str) else v


class FocusSprintCreate(BaseModel):
    node_id: str = Field(min_length=1, max_length=64)
    duration_minutes: int = Field(ge=1, le=240)
    planned_minutes: int = Field(default=90, ge=5, le=180)
    date: str | None = Field(default=None, max_length=32)
    started_at: str | None = Field(default=None, max_length=64)
    completed_at: str | None = Field(default=None, max_length=64)
    status: FocusSprintStatus = "completed"
    effort_rpe: int | None = Field(default=None, ge=1, le=10)
    friction_note: str = Field(default="", max_length=1000)
    mark_leaf_done: bool = False

    @field_validator("node_id", "friction_note", mode="before")
    @classmethod
    def _strip_sprint_text(cls, v: object) -> object:
        return v.strip() if isinstance(v, str) else v

    @field_validator("date")
    @classmethod
    def _check_sprint_date(cls, v: str | None) -> str | None:
        return _validate_iso_date_opt(v)


# ── Arca Document Hub (S3 + Facts-First Index) ────────────────────────────────
DocumentSensitivity = Literal["mcp_readable", "mcp_masked", "vault_only"]
DocumentLifecycle = Literal["active", "expiring_soon", "expired", "archived"]
DocumentFactValue = str | int | float | bool


def _validate_facts_dict(
    facts: dict[str, DocumentFactValue] | None,
) -> dict[str, DocumentFactValue] | None:
    if facts is None:
        return None
    if len(facts) > 60:
        raise ValueError("facts cannot contain more than 60 entries")
    cleaned: dict[str, DocumentFactValue] = {}
    for raw_k, raw_v in facts.items():
        k = str(raw_k).strip()[:80]
        if not k:
            continue
        if isinstance(raw_v, bool):
            cleaned[k] = raw_v
        elif isinstance(raw_v, (int, float)):
            if not math.isfinite(float(raw_v)):
                raise ValueError(f"fact '{k}' must be a finite number")
            cleaned[k] = raw_v
        else:
            cleaned[k] = str(raw_v).strip()[:500]
    return cleaned


class DocumentPresignRequest(BaseModel):
    filename: str = Field(min_length=1, max_length=200)
    mime_type: str = Field(default="application/pdf", min_length=3, max_length=120)
    size_bytes: int | None = Field(default=None, ge=1, le=25 * 1024 * 1024)

    @field_validator("filename", "mime_type", mode="before")
    @classmethod
    def _strip_presign_str(cls, v: object) -> object:
        return v.strip() if isinstance(v, str) else v


class DocumentRegisterRequest(BaseModel):
    s3_key: str = Field(min_length=1, max_length=400)
    filename: str = Field(min_length=1, max_length=200)
    mime_type: str = Field(default="application/pdf", max_length=120)
    size_bytes: int | None = Field(default=None, ge=0, le=25 * 1024 * 1024)
    title: str | None = Field(default=None, max_length=240)
    owner: str | None = Field(default=None, max_length=80)
    category: str | None = Field(default=None, max_length=80)
    tax_year: str | None = Field(default=None, max_length=40)
    issuer: str | None = Field(default=None, max_length=160)
    issue_date: str | None = Field(default=None, max_length=32)
    expiry_date: str | None = Field(default=None, max_length=32)
    packets: list[str] = Field(default_factory=list, max_length=20)
    facts: dict[str, DocumentFactValue] = Field(default_factory=dict)
    summary: str = Field(default="", max_length=16000)
    search_keywords: list[str] = Field(default_factory=list, max_length=32)
    sensitivity: DocumentSensitivity = "mcp_readable"
    pinned_wallet: bool = False
    verified: bool = False
    source_path: str = Field(default="", max_length=500)
    auto_extract: bool = True

    @field_validator(
        "s3_key",
        "filename",
        "mime_type",
        "title",
        "owner",
        "category",
        "tax_year",
        "issuer",
        "summary",
        "source_path",
        mode="before",
    )
    @classmethod
    def _strip_doc_str(cls, v: object) -> object:
        return v.strip() if isinstance(v, str) else v

    @field_validator("issue_date", "expiry_date")
    @classmethod
    def _check_doc_dates(cls, v: str | None) -> str | None:
        return _validate_iso_date_opt(v)

    @field_validator("facts")
    @classmethod
    def _check_doc_facts(
        cls, v: dict[str, DocumentFactValue]
    ) -> dict[str, DocumentFactValue]:
        return _validate_facts_dict(v) or {}


class DocumentExtractRequest(BaseModel):
    force_overwrite: bool = False


class DocumentPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=240)
    owner: str | None = Field(default=None, min_length=1, max_length=80)
    category: str | None = Field(default=None, min_length=1, max_length=80)
    tax_year: str | None = Field(default=None, min_length=1, max_length=40)
    lifecycle: DocumentLifecycle | None = None
    issuer: str | None = Field(default=None, max_length=160)
    issue_date: str | None = Field(default=None, max_length=32)
    expiry_date: str | None = Field(default=None, max_length=32)
    packets: list[str] | None = Field(default=None, max_length=20)
    facts: dict[str, DocumentFactValue] | None = None
    replace_facts: bool = False
    summary: str | None = Field(default=None, max_length=16000)
    search_keywords: list[str] | None = Field(default=None, max_length=32)
    sensitivity: DocumentSensitivity | None = None
    pinned_wallet: bool | None = None
    verified: bool | None = None

    @field_validator(
        "title",
        "owner",
        "category",
        "tax_year",
        "issuer",
        "summary",
        mode="before",
    )
    @classmethod
    def _strip_patch_doc_str(cls, v: object) -> object:
        return v.strip() if isinstance(v, str) else v

    @field_validator("issue_date", "expiry_date")
    @classmethod
    def _check_patch_doc_dates(cls, v: str | None) -> str | None:
        return _validate_iso_date_opt(v)

    @field_validator("facts")
    @classmethod
    def _check_patch_doc_facts(
        cls, v: dict[str, DocumentFactValue] | None
    ) -> dict[str, DocumentFactValue] | None:
        return _validate_facts_dict(v)


class DocumentExtractorConfigUpdate(BaseModel):
    gemini_api_key: str | None = Field(default=None, max_length=256)
    gemini_model: str | None = Field(default=None, min_length=2, max_length=80)
    enabled: bool | None = None

    @field_validator("gemini_api_key", "gemini_model", mode="before")
    @classmethod
    def _strip_cfg_str(cls, v: object) -> object:
        return v.strip() if isinstance(v, str) else v


