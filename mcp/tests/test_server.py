"""Unit tests for local stdio `arca-mcp` feature tools and remote/local MCP parity."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import httpx
import pytest

from arca_mcp import server


def test_local_mcp_feature_tools_and_url_encoding(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, str, dict[str, Any] | None]] = []

    def fake_request(
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        timeout: float = 25.0,
    ) -> Any:
        calls.append((method, path, json_body if json_body is not None else params))
        return {"ok": True, "path": path}

    monkeypatch.setattr(server, "_request", fake_request)

    server.request_arca_feature(
        title="Add widget",
        description="Show widget",
        mode="plan_first",
    )
    assert calls[-1][0] == "POST"
    assert calls[-1][1] == "/dev/jobs"
    assert calls[-1][2]["source"] == "cli"  # type: ignore[index]

    # Whitespace job_id falls back to list endpoint instead of GET /dev/jobs/
    server.list_feature_requests(job_id="   ", status="queued", limit=999)
    assert calls[-1][0] == "GET"
    assert calls[-1][1] == "/dev/jobs"
    assert calls[-1][2] == {"limit": 50, "status": "queued"}

    # Special characters in job_id are URL-encoded safely
    server.list_feature_requests(job_id="feat/../../evil")
    assert calls[-1][1] == "/dev/jobs/feat%2F..%2F..%2Fevil"

    server.manage_feature_request(job_id="feat_123", action="approve", comment="LGTM")
    assert calls[-1][0] == "POST"
    assert calls[-1][1] == "/dev/jobs/feat_123/action"
    assert calls[-1][2] == {"action": "approve", "comment": "LGTM"}

    with pytest.raises(ValueError, match="job_id is required"):
        server.manage_feature_request(job_id="   ", action="cancel")


def test_local_mcp_missing_api_key_and_http_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ARCA_API_KEY", raising=False)
    with pytest.raises(ValueError, match="ARCA_API_KEY"):
        server._headers()

    monkeypatch.setenv("ARCA_API_KEY", "arca_test_key")

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, text=json.dumps({"detail": "Forbidden"}))

    orig_client = httpx.Client

    def mock_client(*_args: Any, **_kwargs: Any) -> httpx.Client:
        return orig_client(transport=httpx.MockTransport(handler))

    monkeypatch.setattr(httpx, "Client", mock_client)
    with pytest.raises(RuntimeError, match="403"):
        server.list_feature_requests()


def test_remote_and_local_mcp_feature_tool_parity() -> None:
    remote_file = Path(__file__).resolve().parents[2] / "backend/app/modules/mcp_remote.py"
    source = remote_file.read_text(encoding="utf-8")
    remote_names = set(re.findall(r'"name":\s*"([a-z0-9_]+)"', source))
    for name in ("request_arca_feature", "list_feature_requests", "manage_feature_request"):
        assert name in remote_names, f"{name} missing from remote MCP"
        assert hasattr(server, name), f"{name} missing from local MCP"
