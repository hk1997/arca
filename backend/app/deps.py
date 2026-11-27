import uuid
from dataclasses import dataclass

from fastapi import Request

from app.db import get_item, put_item
from app.models import utc_now_iso


@dataclass(frozen=True)
class AuthContext:
    user_id: str
    email: str
    name: str
    household_id: str
    default_currency: str


def _ensure_user_and_household(user_id: str, email: str) -> AuthContext:
    existing = get_item(f"USER#{user_id}", "PROFILE")
    if existing:
        return AuthContext(
            user_id=user_id,
            email=str(existing.get("email", email)),
            name=str(existing.get("name", email.split("@")[0])),
            household_id=str(existing["household_id"]),
            default_currency=str(existing.get("default_currency", "GBP")),
        )

    household_id = f"hh_{uuid.uuid4().hex[:10]}"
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
    """Resolve Cognito JWT claims from API Gateway, with local dev fallback."""
    aws_event = request.scope.get("aws.event", {})
    claims = (
        aws_event.get("requestContext", {})
        .get("authorizer", {})
        .get("jwt", {})
        .get("claims", {})
    )
    user_id = claims.get("sub") or request.headers.get("x-dev-user-id") or "local-dev-user"
    email = claims.get("email") or request.headers.get("x-dev-user-email") or "dev@arca.local"
    return _ensure_user_and_household(str(user_id), str(email))
