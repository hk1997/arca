from datetime import UTC, datetime
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from mangum import Mangum

from app.config import get_settings
from app.db import check_table_health
from app.modules import auth, automations, expenses, goals, portfolio, wealth


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title=settings.app_name, version="0.2.0")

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

    app.include_router(auth.router)
    app.include_router(wealth.router)
    app.include_router(expenses.router)
    app.include_router(portfolio.router)
    app.include_router(goals.router)
    app.include_router(automations.router)

    return app


app = create_app()
handler = Mangum(app, lifespan="off")
