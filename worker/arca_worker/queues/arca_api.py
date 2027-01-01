"""Arca API JobQueue implementation (polls `/api/key/v1/dev/jobs/*`)."""

from __future__ import annotations

import time
from typing import Any
from urllib.parse import quote

import httpx

from arca_worker.interfaces import ClaimedWork, ExecutorKind, FeatureJob, RunnerUpdate

DEFAULT_API_URL = "https://arca.hardikkhandelwal.com/api/key/v1"


class ArcaApiError(RuntimeError):
    """HTTP error returned by the Arca API with status code preserved."""

    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code


class ArcaApiQueue:
    """Pulls and updates feature dev jobs via Arca's Personal API Key routes."""

    def __init__(
        self,
        *,
        api_key: str,
        api_url: str = DEFAULT_API_URL,
        timeout: float = 30.0,
        max_retries: int = 3,
        retry_backoff_seconds: float = 0.5,
        client: httpx.Client | None = None,
    ) -> None:
        if not api_key or not api_key.strip().startswith("arca_"):
            raise ValueError("ARCA_API_KEY must be a valid Arca Personal API key (arca_...)")
        self._api_url = api_url.rstrip("/")
        self._headers = {
            "X-API-Key": api_key.strip(),
            "User-Agent": "ArcaFeatureWorker/0.1",
        }
        self._timeout = timeout
        self._max_retries = max(1, int(max_retries))
        self._retry_backoff = max(0.0, float(retry_backoff_seconds))
        self._client = client

    def _post(self, path: str, json_body: dict[str, Any]) -> dict[str, Any]:
        url = f"{self._api_url}/{path.lstrip('/')}"
        last_exc: Exception | None = None
        for attempt in range(self._max_retries):
            try:
                if self._client is not None:
                    resp = self._client.post(url, headers=self._headers, json=json_body)
                else:
                    with httpx.Client(timeout=self._timeout) as client:
                        resp = client.post(url, headers=self._headers, json=json_body)
            except httpx.TransportError as exc:
                last_exc = exc
                if attempt + 1 < self._max_retries:
                    time.sleep(self._retry_backoff * (2**attempt))
                    continue
                raise RuntimeError(f"Arca API transport error on {path}: {exc}") from exc

            if resp.status_code >= 500 and attempt + 1 < self._max_retries:
                last_exc = ArcaApiError(
                    resp.status_code,
                    f"Arca API error ({resp.status_code}) on {path}: {resp.text[:400]}",
                )
                time.sleep(self._retry_backoff * (2**attempt))
                continue

            if resp.status_code >= 400:
                raise ArcaApiError(
                    resp.status_code,
                    f"Arca API error ({resp.status_code}) on {path}: {resp.text[:400]}",
                )
            return dict(resp.json())

        assert last_exc is not None
        raise last_exc

    def claim_next(
        self,
        *,
        runner_id: str,
        executor_kind: ExecutorKind,
        lease_seconds: int,
        target_repo: str,
    ) -> ClaimedWork | None:
        data = self._post(
            "/dev/jobs/claim",
            {
                "runner_id": runner_id,
                "executor_kind": executor_kind,
                "lease_seconds": lease_seconds,
                "target_repo": target_repo,
            },
        )
        if not data.get("claimed") or not data.get("job"):
            return None
        phase = str(data.get("phase") or "plan")
        if phase not in {"plan", "build", "revise"}:
            raise RuntimeError(f"Unexpected claimed phase from Arca API: {phase}")
        return ClaimedWork(
            phase=phase,  # type: ignore[arg-type]
            job=FeatureJob.from_dict(dict(data["job"])),
        )

    def report_update(self, job_id: str, update: RunnerUpdate) -> dict[str, Any]:
        safe_id = quote(job_id.strip(), safe="")
        return self._post(f"/dev/jobs/{safe_id}/runner-update", update.to_payload())
