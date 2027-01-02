from datetime import UTC, datetime
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from mangum import Mangum

from app.config import get_settings
from app.db import check_table_health
from app.modules import (
    auth,
    automations,
    brain,
    dev_jobs,
    documents,
    expenses,
    focus,
    goal_map,
    goal_strategy,
    goals,
    mcp_remote,
    oauth,
    portfolio,
    trackers,
    vault,
    wealth,
    whatsapp,
)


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

    @app.middleware("http")
    async def rewrite_api_key_prefix(request, call_next):  # type: ignore[no-untyped-def]
        path = request.scope.get("path", "")
        if path.startswith("/api/key/v1/"):
            request.scope["arca_api_key_route"] = True
            request.scope["path"] = "/api/v1/" + path[len("/api/key/v1/") :]
        return await call_next(request)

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
    app.include_router(oauth.router)
    app.include_router(mcp_remote.router)
    app.include_router(wealth.router)
    app.include_router(expenses.router)
    app.include_router(portfolio.router)
    app.include_router(goals.router)
    app.include_router(goal_map.router)
    app.include_router(goal_strategy.router)
    app.include_router(focus.router)
    app.include_router(automations.router)
    app.include_router(brain.router)
    app.include_router(documents.router)
    app.include_router(vault.router)
    app.include_router(whatsapp.router)
    app.include_router(trackers.router)
    app.include_router(dev_jobs.router)

    return app


app = create_app()
handler = Mangum(app, lifespan="off")
