import hashlib
import time
from dataclasses import dataclass

from fastapi import HTTPException, Request

from app.config import get_settings
from app.db import get_item, put_item
from app.models import utc_now_iso

_PROFILE_CACHE_TTL = 60.0
_PROFILE_CACHE: dict[str, tuple[float, "AuthContext"]] = {}


def invalidate_profile_cache(user_id: str | None = None) -> None:
    if user_id:
        _PROFILE_CACHE.pop(user_id, None)
    else:
        _PROFILE_CACHE.clear()


@dataclass(frozen=True)
class AuthContext:
    user_id: str
    email: str
    name: str
    household_id: str
    default_currency: str


def hash_api_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.strip().encode("utf-8")).hexdigest()


def _extract_api_key(request: Request) -> str | None:
    direct = request.headers.get("x-api-key")
    if direct and direct.strip():
        return direct.strip()
    auth = request.headers.get("authorization") or ""
    if auth.lower().startswith("bearer "):
        tok = auth[7:].strip()
        if tok.startswith("arca_"):
            return tok
    return None


def _ensure_user_and_household(user_id: str, email: str) -> AuthContext:
    use_cache = get_settings().app_env != "test"
    if use_cache:
        hit = _PROFILE_CACHE.get(user_id)
        if hit and hit[0] > time.monotonic():
            return hit[1]

    existing = get_item(f"USER#{user_id}", "PROFILE")
    if existing:
        ctx = AuthContext(
            user_id=user_id,
            email=str(existing.get("email", email)),
            name=str(existing.get("name", email.split("@")[0])),
            household_id=str(existing["household_id"]),
            default_currency=str(existing.get("default_currency", "GBP")),
        )
        if use_cache:
            _PROFILE_CACHE[user_id] = (time.monotonic() + _PROFILE_CACHE_TTL, ctx)
        return ctx

    household_id = f"hh_{user_id.replace('-', '')[:10]}"
    now = utc_now_iso()
    display_name = email.split("@")[0].replace(".", " ").title()

    put_item(
        {
            "pk": f"USER#{user_id}",
            "sk": "PROFILE",
            "gsi1pk": "USERS",
            "gsi1sk": f"USER#{user_id}",
            "user_id": user_id,
            "email": email,
            "name": display_name,
            "household_id": household_id,
            "default_currency": "GBP",
            "created_at": now,
        }
    )
    put_item(
        {
            "pk": f"HH#{household_id}",
            "sk": "META",
            "gsi1pk": "HOUSEHOLDS",
            "gsi1sk": f"HH#{household_id}",
            "household_id": household_id,
            "created_by": user_id,
            "members": [{"user_id": user_id, "email": email, "name": display_name}],
            "created_at": now,
        }
    )
    return AuthContext(
        user_id=user_id,
        email=email,
        name=display_name,
        household_id=household_id,
        default_currency="GBP",
    )


def get_auth_context(request: Request) -> AuthContext:
    """Resolve Cognito JWT claims or Personal API Key (for MCP / CLI), with local dev fallback."""
    is_key_route = bool(request.scope.get("arca_api_key_route"))
    raw_key = _extract_api_key(request)

    if is_key_route or raw_key:
        if not raw_key or not raw_key.startswith("arca_"):
            raise HTTPException(status_code=401, detail="Missing or invalid API key")
        key_hash = hash_api_key(raw_key)
        key_item = get_item(f"APIKEY#{key_hash}", "META")
        if not key_item or key_item.get("revoked"):
            raise HTTPException(status_code=401, detail="Invalid or revoked API key")
        return _ensure_user_and_household(
            str(key_item["user_id"]),
            str(key_item.get("email", "api-key@arca.app")),
        )

    aws_event = request.scope.get("aws.event", {})
    claims = (
        aws_event.get("requestContext", {})
        .get("authorizer", {})
        .get("jwt", {})
        .get("claims", {})
    )
    if claims.get("sub"):
        return _ensure_user_and_household(
            str(claims["sub"]),
            str(claims.get("email", "user@arca.app")),
        )

    if get_settings().app_env == "prod":
        raise HTTPException(status_code=401, detail="Authentication required")

    user_id = request.headers.get("x-dev-user-id") or "local-dev-user"
    email = request.headers.get("x-dev-user-email") or "dev@arca.local"
    return _ensure_user_and_household(str(user_id), str(email))
