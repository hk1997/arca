from datetime import UTC, datetime
from typing import Any

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from mangum import Mangum

from app.config import get_settings
from app.db import check_table_health


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title=settings.app_name, version="0.1.0")

    origins = [o.strip() for o in settings.cors_origins.split(",") if o.strip()]
    if origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "service": "arca-api",
            "env": settings.app_env,
            "db": check_table_health(),
            "timestamp": datetime.now(UTC).isoformat(),
        }

    @app.get("/api/v1/me")
    def get_current_user(request: Request) -> dict[str, Any]:
        aws_event = request.scope.get("aws.event", {})
        claims = (
            aws_event.get("requestContext", {})
            .get("authorizer", {})
            .get("jwt", {})
            .get("claims", {})
        )
        return {
            "user_id": claims.get("sub", "local-dev-user"),
            "email": claims.get("email", "local@arca.dev"),
            "env": settings.app_env,
        }

    return app


app = create_app()
handler = Mangum(app, lifespan="off")
