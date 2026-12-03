"""OAuth 2.1 Authorization Server + RFC 9728/8414 Discovery + RFC 7591 DCR for Remote MCP.

Enables Gemini App ("Add a custom app"), Claude Connectors, ChatGPT Connectors, and
Streamable HTTP MCP clients to connect securely to `https://arca.hardikkhandelwal.com/mcp`.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import html
import secrets
import time
from typing import Any
from urllib.parse import urlencode, urlparse

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from app.config import get_settings
from app.db import delete_item, get_item, put_item, query_prefix
from app.deps import AuthContext, _ensure_user_and_household, get_auth_context, hash_api_key
from app.models import utc_now_iso

router = APIRouter(tags=["oauth"])

ACCESS_TOKEN_TTL_SECONDS = 86400  # 24 hours
REFRESH_TOKEN_TTL_SECONDS = 86400 * 90  # 90 days
AUTH_CODE_TTL_SECONDS = 300  # 5 minutes
CSRF_TTL_SECONDS = 900  # 15 minutes
CLIENT_TTL_SECONDS = 86400 * 180  # 180 days
DEFAULT_SCOPES = "arca:read arca:write"
SUPPORTED_SCOPES = ["arca:read", "arca:write"]

MCP_CORS_HEADERS = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "GET, POST, DELETE, OPTIONS",
    "Access-Control-Allow-Headers": (
        "Authorization, Content-Type, Accept, Mcp-Session-Id, MCP-Protocol-Version, X-API-Key"
    ),
    "Access-Control-Expose-Headers": "Mcp-Session-Id, WWW-Authenticate",
}


def public_base_url(request: Request) -> str:
    configured = get_settings().public_base_url.strip().rstrip("/")
    if configured:
        return configured
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme or "https"
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or "localhost"
    return f"{proto}://{host}".rstrip("/")


def _sha256_hex(val: str) -> str:
    return hashlib.sha256(val.encode("utf-8")).hexdigest()


def _verify_pkce_s256(code_verifier: str, expected_challenge: str) -> bool:
    if not code_verifier or len(code_verifier) < 43 or len(code_verifier) > 128:
        return False
    digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    computed = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return hmac.compare_digest(computed, expected_challenge)


def _is_valid_redirect_uri(uri: str) -> bool:
    try:
        parsed = urlparse(uri)
    except ValueError:
        return False
    if parsed.fragment:
        return False
    if parsed.scheme == "https" and bool(parsed.netloc):
        return True
    if parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1", "::1"}:
        return True
    return False


def _cognito_call(target: str, payload: dict[str, Any]) -> dict[str, Any]:
    settings = get_settings()
    if not settings.cognito_client_id:
        raise HTTPException(
            status_code=503,
            detail="Cognito login is not configured on this server; use an Arca API Key instead.",
        )
    url = f"https://cognito-idp.{settings.aws_region}.amazonaws.com/"
    headers = {
        "Content-Type": "application/x-amz-json-1.1",
        "X-Amz-Target": f"AWSCognitoIdentityProviderService.{target}",
    }
    try:
        with httpx.Client(timeout=12.0) as client:
            resp = client.post(url, headers=headers, json=payload)
    except httpx.HTTPError as exc:
        raise ValueError(f"Could not reach AWS Cognito: {exc}") from exc
    data = resp.json() if resp.content else {}
    if resp.status_code >= 400:
        msg = str(data.get("message") or data.get("__type") or "Cognito authentication failed")
        raise ValueError(msg)
    return data


def _resolve_cognito_access_token(access_token: str) -> tuple[str, str]:
    info = _cognito_call("GetUser", {"AccessToken": access_token})
    attrs = {
        str(a.get("Name", "")): str(a.get("Value", ""))
        for a in info.get("UserAttributes", [])
        if isinstance(a, dict)
    }
    sub = attrs.get("sub") or str(info.get("Username", ""))
    email = attrs.get("email") or ""
    if not sub:
        raise ValueError("Could not resolve Cognito user identity")
    return sub, email


def verify_oauth_access_token(raw_token: str, expected_resource: str) -> AuthContext | None:
    """Verify an OAuth 2.1 Bearer access token issued by `/oauth/token`."""
    if not raw_token.startswith("arca_at_"):
        return None
    rec = get_item(f"OAUTH_TOKEN#{_sha256_hex(raw_token)}", "META")
    if not rec or rec.get("revoked"):
        return None
    if int(rec.get("expires_at", 0)) < int(time.time()):
        return None
    token_resource = str(rec.get("resource", "")).rstrip("/")
    if token_resource and expected_resource:
        norm_expected = expected_resource.rstrip("/")
        # Allow matching either the /mcp resource or base origin
        if token_resource != norm_expected and not norm_expected.startswith(token_resource):
            return None
    return _ensure_user_and_household(
        str(rec["user_id"]),
        str(rec.get("email", "oauth@arca.app")),
    )


# ── Discovery Metadata (RFC 9728 + RFC 8414) ─────────────────────────────────


@router.options("/.well-known/{rest:path}")
@router.options("/oauth/{rest:path}")
def oauth_cors_preflight() -> Response:
    return Response(status_code=204, headers=MCP_CORS_HEADERS)


@router.get("/.well-known/oauth-protected-resource")
@router.get("/.well-known/oauth-protected-resource/mcp")
def oauth_protected_resource_metadata(request: Request) -> JSONResponse:
    base = public_base_url(request)
    return JSONResponse(
        content={
            "resource": f"{base}/mcp",
            "authorization_servers": [base],
            "bearer_methods_supported": ["header"],
            "scopes_supported": SUPPORTED_SCOPES,
            "resource_name": "Arca Personal Finance & Wealth OS",
            "resource_documentation": base,
        },
        headers={**MCP_CORS_HEADERS, "Cache-Control": "public, max-age=300"},
    )


@router.get("/.well-known/oauth-authorization-server")
@router.get("/.well-known/oauth-authorization-server/mcp")
@router.get("/.well-known/openid-configuration")
def oauth_authorization_server_metadata(request: Request) -> JSONResponse:
    base = public_base_url(request)
    return JSONResponse(
        content={
            "issuer": base,
            "authorization_endpoint": f"{base}/oauth/authorize",
            "token_endpoint": f"{base}/oauth/token",
            "registration_endpoint": f"{base}/oauth/register",
            "revocation_endpoint": f"{base}/oauth/revoke",
            "response_types_supported": ["code"],
            "response_modes_supported": ["query"],
            "grant_types_supported": ["authorization_code", "refresh_token"],
            "token_endpoint_auth_methods_supported": [
                "none",
                "client_secret_post",
                "client_secret_basic",
            ],
            "code_challenge_methods_supported": ["S256"],
            "scopes_supported": SUPPORTED_SCOPES,
            "service_documentation": base,
        },
        headers={**MCP_CORS_HEADERS, "Cache-Control": "public, max-age=300"},
    )


# ── Dynamic Client Registration (RFC 7591) ───────────────────────────────────


@router.post("/oauth/register")
async def register_oauth_client(request: Request) -> JSONResponse:
    try:
        body = await request.json()
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Invalid JSON body") from exc

    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="Registration payload must be a JSON object")

    raw_redirects = body.get("redirect_uris")
    if not isinstance(raw_redirects, list) or not raw_redirects:
        return JSONResponse(
            status_code=400,
            content={
                "error": "invalid_redirect_uri",
                "error_description": "redirect_uris required",
            },
            headers=MCP_CORS_HEADERS,
        )

    redirect_uris: list[str] = []
    for u in raw_redirects:
        if not isinstance(u, str) or not _is_valid_redirect_uri(u):
            return JSONResponse(
                status_code=400,
                content={
                    "error": "invalid_redirect_uri",
                    "error_description": f"Invalid redirect_uri: {u}",
                },
                headers=MCP_CORS_HEADERS,
            )
        redirect_uris.append(u)

    client_name = str(body.get("client_name") or "MCP Client").strip()[:120]
    auth_method = str(body.get("token_endpoint_auth_method") or "none").strip()
    if auth_method not in {"none", "client_secret_post", "client_secret_basic"}:
        auth_method = "none"

    grant_types = body.get("grant_types") or ["authorization_code", "refresh_token"]
    response_types = body.get("response_types") or ["code"]

    client_id = f"arca_cli_{secrets.token_hex(12)}"
    client_secret: str | None = None
    client_secret_hash = ""
    if auth_method != "none":
        client_secret = f"arca_sec_{secrets.token_urlsafe(24)}"
        client_secret_hash = _sha256_hex(client_secret)

    now_ts = int(time.time())
    put_item(
        {
            "pk": f"OAUTH_CLIENT#{client_id}",
            "sk": "META",
            "client_id": client_id,
            "client_name": client_name,
            "redirect_uris": redirect_uris,
            "grant_types": grant_types,
            "response_types": response_types,
            "token_endpoint_auth_method": auth_method,
            "client_secret_hash": client_secret_hash,
            "created_at": utc_now_iso(),
            "ttl": now_ts + CLIENT_TTL_SECONDS,
        }
    )

    resp_payload: dict[str, Any] = {
        "client_id": client_id,
        "client_id_issued_at": now_ts,
        "client_name": client_name,
        "redirect_uris": redirect_uris,
        "grant_types": grant_types,
        "response_types": response_types,
        "token_endpoint_auth_method": auth_method,
    }
    if client_secret is not None:
        resp_payload["client_secret"] = client_secret
        resp_payload["client_secret_expires_at"] = 0

    return JSONResponse(status_code=201, content=resp_payload, headers=MCP_CORS_HEADERS)


# ── Authorization & Consent UI (OAuth 2.1 + PKCE) ────────────────────────────


def _render_consent_html(
    *,
    csrf_token: str,
    client_name: str,
    scope: str,
    redirect_host: str,
    error: str = "",
    otp_email: str = "",
    active_tab: str = "otp",
    cognito_enabled: bool = True,
) -> HTMLResponse:
    esc_client = html.escape(client_name, quote=True)
    esc_scope = html.escape(scope or DEFAULT_SCOPES, quote=True)
    esc_host = html.escape(redirect_host, quote=True)
    esc_csrf = html.escape(csrf_token, quote=True)
    esc_err = html.escape(error, quote=True)
    esc_email = html.escape(otp_email, quote=True)

    if not cognito_enabled and active_tab in {"otp", "password"}:
        active_tab = "api_key"

    err_html = (
        f'<div class="err">{esc_err}</div>'
        if esc_err
        else ""
    )

    if otp_email:
        otp_form = f"""
        <form method="post" action="/oauth/authorize" class="stack">
          <input type="hidden" name="csrf_token" value="{esc_csrf}" />
          <input type="hidden" name="auth_action" value="verify_otp" />
          <div class="info">We sent a 6-digit login code to <strong>{esc_email}</strong>.</div>
          <label>6-digit verification code
            <input type="text" name="otp_code" inputmode="numeric" autocomplete="one-time-code"
                   placeholder="123456" required autofocus />
          </label>
          <button type="submit" class="btn-primary">Verify &amp; Approve Access</button>
        </form>
        """
    else:
        otp_form = f"""
        <form method="post" action="/oauth/authorize" class="stack">
          <input type="hidden" name="csrf_token" value="{esc_csrf}" />
          <input type="hidden" name="auth_action" value="send_otp" />
          <label>Arca Email
            <input type="email" name="email" placeholder="you@example.com" required />
          </label>
          <button type="submit" class="btn-primary">Send 6-Digit Email Code</button>
        </form>
        """

    password_form = f"""
    <form method="post" action="/oauth/authorize" class="stack">
      <input type="hidden" name="csrf_token" value="{esc_csrf}" />
      <input type="hidden" name="auth_action" value="password" />
      <label>Arca Email
        <input type="email" name="email" placeholder="you@example.com" required />
      </label>
      <label>Password
        <input type="password" name="password" placeholder="••••••••" required />
      </label>
      <button type="submit" class="btn-primary">Sign In &amp; Approve Access</button>
    </form>
    """

    apikey_form = f"""
    <form method="post" action="/oauth/authorize" class="stack">
      <input type="hidden" name="csrf_token" value="{esc_csrf}" />
      <input type="hidden" name="auth_action" value="api_key" />
      <label>Arca Personal API Key
        <input type="password" name="api_key" placeholder="arca_..." required />
      </label>
      <p class="hint">Generate a key anytime in Arca &rarr; Hub &rarr; MCP &amp; API Keys.</p>
      <button type="submit" class="btn-primary">Authorize with API Key</button>
    </form>
    """

    page = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width,initial-scale=1" />
  <title>Connect {esc_client} to Arca</title>
  <style>
    :root {{ color-scheme: dark; }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0; min-height: 100vh; display: flex; align-items: center; justify-content: center;
      background: #0b0e13; color: #f3f5f8; padding: 20px;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    }}
    .card {{
      width: 100%; max-width: 420px; background: #121720; border: 1px solid #242d3d;
      border-radius: 16px; padding: 24px; box-shadow: 0 20px 50px rgba(0,0,0,.45);
    }}
    .badge {{
      display: inline-block; font-size: 11px; font-weight: 600; letter-spacing: .06em;
      text-transform: uppercase; color: #38bdf8; background: rgba(56,189,248,.12);
      border: 1px solid rgba(56,189,248,.25); padding: 4px 9px; border-radius: 999px;
    }}
    h1 {{ font-size: 20px; margin: 12px 0 6px; }}
    .sub {{ font-size: 13px; color: #94a3b8; margin: 0 0 16px; line-height: 1.5; }}
    .scopes {{
      background: #0d121a; border: 1px solid #1f2937; border-radius: 10px;
      padding: 12px; margin-bottom: 16px; font-size: 12px; color: #cbd5e1;
    }}
    .scopes strong {{ color: #f8fafc; display: block; margin-bottom: 4px; }}
    .tabs {{ display: flex; gap: 6px; margin-bottom: 14px; }}
    .tab {{
      flex: 1; background: #0d121a; color: #94a3b8; border: 1px solid #242d3d;
      border-radius: 8px; padding: 8px 6px; font-size: 12px; font-weight: 600; cursor: pointer;
    }}
    .tab.active {{ background: #1d2738; color: #f8fafc; border-color: #38bdf8; }}
    .panel {{ display: none; }}
    .panel.active {{ display: block; }}
    .stack {{ display: flex; flex-direction: column; gap: 12px; }}
    label {{ display: flex; flex-direction: column; gap: 5px; font-size: 12px; color: #cbd5e1; }}
    input {{
      width: 100%; padding: 10px 12px; border-radius: 10px; border: 1px solid #2c3749;
      background: #0b0f16; color: #f8fafc; font-size: 14px;
    }}
    input:focus {{ outline: none; border-color: #38bdf8; }}
    .btn-primary {{
      width: 100%; padding: 11px 14px; border-radius: 10px; border: 0;
      background: #0ea5e9; color: #04131d; font-weight: 700; font-size: 14px; cursor: pointer;
    }}
    .btn-deny {{
      width: 100%; padding: 9px 14px; border-radius: 10px; border: 1px solid #2c3749;
      background: transparent; color: #94a3b8; font-size: 13px; cursor: pointer; margin-top: 10px;
    }}
    .err {{
      background: rgba(239,68,68,.12); border: 1px solid rgba(239,68,68,.4);
      color: #fca5a5; border-radius: 10px; padding: 10px 12px; font-size: 12px; margin-bottom: 14px;
    }}
    .info {{
      background: rgba(56,189,248,.10); border: 1px solid rgba(56,189,248,.3);
      color: #bae6fd; border-radius: 10px; padding: 10px 12px; font-size: 12px;
    }}
    .hint {{ font-size: 11px; color: #64748b; margin: -4px 0 0; }}
  </style>
</head>
<body>
  <div class="card">
    <span class="badge">Arca Remote MCP</span>
    <h1>Authorize {esc_client}</h1>
    <p class="sub">
      <strong>{esc_client}</strong> (redirecting to <code>{esc_host}</code>) wants permission to
      read and update your Arca household finance data.
    </p>
    <div class="scopes">
      <strong>Requested permissions ({esc_scope})</strong>
      View net worth, accounts, portfolios, UK tax &amp; goals;
      log expenses, transfers &amp; trades.
    </div>
    {err_html}
    <div class="tabs">
      <button type="button" class="tab {"active" if active_tab == "otp" else ""}"
              onclick="showTab('otp', this)">Email Code</button>
      <button type="button" class="tab {"active" if active_tab == "password" else ""}"
              onclick="showTab('password', this)">Password</button>
      <button type="button" class="tab {"active" if active_tab == "api_key" else ""}"
              onclick="showTab('api_key', this)">API Key</button>
    </div>
    <div id="panel-otp" class="panel {"active" if active_tab == "otp" else ""}">
      {otp_form}
    </div>
    <div id="panel-password" class="panel {"active" if active_tab == "password" else ""}">
      {password_form}
    </div>
    <div id="panel-api_key" class="panel {"active" if active_tab == "api_key" else ""}">
      {apikey_form}
    </div>
    <form method="post" action="/oauth/authorize">
      <input type="hidden" name="csrf_token" value="{esc_csrf}" />
      <input type="hidden" name="auth_action" value="deny" />
      <button type="submit" class="btn-deny">Cancel &amp; Deny</button>
    </form>
  </div>
  <script>
    function showTab(name, btn) {{
      document.querySelectorAll('.panel').forEach(p => p.classList.remove('active'));
      document.querySelectorAll('.tab').forEach(t => t.classList.remove('active'));
      document.getElementById('panel-' + name).classList.add('active');
      btn.classList.add('active');
    }}
  </script>
</body>
</html>"""
    return HTMLResponse(
        content=page,
        headers={
            "Cache-Control": "no-store",
            "Pragma": "no-cache",
            "X-Frame-Options": "DENY",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/oauth/authorize")
def authorize_get(
    request: Request,
    response_type: str = "",
    client_id: str = "",
    redirect_uri: str = "",
    scope: str = DEFAULT_SCOPES,
    state: str = "",
    code_challenge: str = "",
    code_challenge_method: str = "S256",
    resource: str = "",
) -> Response:
    if not client_id or not redirect_uri:
        raise HTTPException(status_code=400, detail="Missing client_id or redirect_uri")

    client = get_item(f"OAUTH_CLIENT#{client_id}", "META")
    if not client:
        raise HTTPException(
            status_code=400, detail="Unknown client_id; register via /oauth/register"
        )

    registered_uris = [str(u) for u in client.get("redirect_uris", [])]
    if redirect_uri not in registered_uris:
        raise HTTPException(status_code=400, detail="redirect_uri does not match registered client")

    def _err_redirect(err: str, desc: str) -> RedirectResponse:
        params = {"error": err, "error_description": desc}
        if state:
            params["state"] = state
        sep = "&" if "?" in redirect_uri else "?"
        return RedirectResponse(f"{redirect_uri}{sep}{urlencode(params)}", status_code=302)

    if response_type != "code":
        return _err_redirect("unsupported_response_type", "Only response_type=code is supported")

    if not code_challenge or code_challenge_method != "S256":
        return _err_redirect("invalid_request", "PKCE S256 code_challenge is required")

    csrf_token = secrets.token_urlsafe(32)
    base = public_base_url(request)
    target_resource = resource.strip() or f"{base}/mcp"
    put_item(
        {
            "pk": f"OAUTH_CSRF#{_sha256_hex(csrf_token)}",
            "sk": "META",
            "client_id": client_id,
            "client_name": str(client.get("client_name", "MCP Client")),
            "redirect_uri": redirect_uri,
            "scope": scope.strip() or DEFAULT_SCOPES,
            "state": state,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
            "resource": target_resource,
            "ttl": int(time.time()) + CSRF_TTL_SECONDS,
        }
    )
    redirect_host = urlparse(redirect_uri).netloc or redirect_uri
    return _render_consent_html(
        csrf_token=csrf_token,
        client_name=str(client.get("client_name", "MCP Client")),
        scope=scope.strip() or DEFAULT_SCOPES,
        redirect_host=redirect_host,
        cognito_enabled=bool(get_settings().cognito_client_id),
    )


@router.post("/oauth/authorize")
async def authorize_post(request: Request) -> Response:
    form = await request.form()
    csrf_token = str(form.get("csrf_token") or "").strip()
    auth_action = str(form.get("auth_action") or "").strip()

    if not csrf_token:
        raise HTTPException(status_code=400, detail="Missing authorization session token")

    csrf_pk = f"OAUTH_CSRF#{_sha256_hex(csrf_token)}"
    sess = get_item(csrf_pk, "META")
    if not sess or int(sess.get("ttl", 0)) < int(time.time()):
        raise HTTPException(status_code=400, detail="Authorization session expired; please retry.")

    redirect_uri = str(sess["redirect_uri"])
    state = str(sess.get("state", ""))
    client_name = str(sess.get("client_name", "MCP Client"))
    scope = str(sess.get("scope", DEFAULT_SCOPES))
    redirect_host = urlparse(redirect_uri).netloc or redirect_uri
    cognito_enabled = bool(get_settings().cognito_client_id)

    if auth_action == "deny":
        delete_item(csrf_pk, "META")
        params = {"error": "access_denied", "error_description": "User denied authorization"}
        if state:
            params["state"] = state
        sep = "&" if "?" in redirect_uri else "?"
        return RedirectResponse(f"{redirect_uri}{sep}{urlencode(params)}", status_code=302)

    if auth_action == "send_otp":
        email = str(form.get("email") or "").strip().lower()
        if not email:
            return _render_consent_html(
                csrf_token=csrf_token,
                client_name=client_name,
                scope=scope,
                redirect_host=redirect_host,
                error="Please enter your Arca email address.",
                active_tab="otp",
                cognito_enabled=cognito_enabled,
            )
        try:
            resp = _cognito_call(
                "InitiateAuth",
                {
                    "AuthFlow": "USER_AUTH",
                    "ClientId": get_settings().cognito_client_id,
                    "AuthParameters": {"USERNAME": email, "PREFERRED_CHALLENGE": "EMAIL_OTP"},
                },
            )
            cog_session = str(resp.get("Session") or "")
            if not cog_session:
                raise ValueError("Could not start Email OTP sign-in for that address.")
            cog_username = str(
                (resp.get("ChallengeParameters") or {}).get("USERNAME") or email
            )
            sess["otp_email"] = email
            sess["otp_username"] = cog_username
            sess["otp_session"] = cog_session
            put_item(sess)
            return _render_consent_html(
                csrf_token=csrf_token,
                client_name=client_name,
                scope=scope,
                redirect_host=redirect_host,
                otp_email=email,
                active_tab="otp",
                cognito_enabled=cognito_enabled,
            )
        except Exception as exc:
            return _render_consent_html(
                csrf_token=csrf_token,
                client_name=client_name,
                scope=scope,
                redirect_host=redirect_host,
                error=str(exc),
                active_tab="otp",
                cognito_enabled=cognito_enabled,
            )

    user_id = ""
    user_email = ""
    try:
        if auth_action == "verify_otp":
            otp_code = str(form.get("otp_code") or "").strip()
            cog_session = str(sess.get("otp_session") or "")
            cog_username = str(sess.get("otp_username") or "")
            if not otp_code or not cog_session:
                raise ValueError("Missing OTP code or expired OTP challenge.")
            resp = _cognito_call(
                "RespondToAuthChallenge",
                {
                    "ClientId": get_settings().cognito_client_id,
                    "ChallengeName": "EMAIL_OTP",
                    "Session": cog_session,
                    "ChallengeResponses": {
                        "USERNAME": cog_username,
                        "EMAIL_OTP_CODE": otp_code,
                    },
                },
            )
            access_tok = str((resp.get("AuthenticationResult") or {}).get("AccessToken") or "")
            if not access_tok:
                raise ValueError("Invalid or expired verification code.")
            user_id, user_email = _resolve_cognito_access_token(access_tok)
            if not user_email:
                user_email = str(sess.get("otp_email") or "")

        elif auth_action == "password":
            email = str(form.get("email") or "").strip().lower()
            password = str(form.get("password") or "")
            if not email or not password:
                raise ValueError("Email and password are required.")
            resp = _cognito_call(
                "InitiateAuth",
                {
                    "AuthFlow": "USER_PASSWORD_AUTH",
                    "ClientId": get_settings().cognito_client_id,
                    "AuthParameters": {"USERNAME": email, "PASSWORD": password},
                },
            )
            access_tok = str((resp.get("AuthenticationResult") or {}).get("AccessToken") or "")
            if not access_tok:
                raise ValueError("Invalid email or password.")
            user_id, user_email = _resolve_cognito_access_token(access_tok)
            if not user_email:
                user_email = email

        elif auth_action == "api_key":
            raw_key = str(form.get("api_key") or "").strip()
            if not raw_key.startswith("arca_"):
                raise ValueError("API key must start with 'arca_'.")
            key_item = get_item(f"APIKEY#{hash_api_key(raw_key)}", "META")
            if not key_item or key_item.get("revoked"):
                raise ValueError("Invalid or revoked Arca API key.")
            user_id = str(key_item["user_id"])
            user_email = str(key_item.get("email", "api-key@arca.app"))

        else:
            raise ValueError("Unsupported sign-in action.")
    except Exception as exc:
        tab = "otp" if auth_action == "verify_otp" else auth_action
        if tab not in {"otp", "password", "api_key"}:
            tab = "otp"
        return _render_consent_html(
            csrf_token=csrf_token,
            client_name=client_name,
            scope=scope,
            redirect_host=redirect_host,
            error=str(exc),
            otp_email=str(sess.get("otp_email", "")) if tab == "otp" else "",
            active_tab=tab,
            cognito_enabled=cognito_enabled,
        )

    # Consume CSRF session and issue a single-use authorization code
    delete_item(csrf_pk, "META")
    code = secrets.token_urlsafe(32)
    put_item(
        {
            "pk": f"OAUTH_CODE#{_sha256_hex(code)}",
            "sk": "META",
            "user_id": user_id,
            "email": user_email,
            "client_id": str(sess["client_id"]),
            "redirect_uri": redirect_uri,
            "scope": scope,
            "code_challenge": str(sess["code_challenge"]),
            "resource": str(sess.get("resource", "")),
            "expires_at": int(time.time()) + AUTH_CODE_TTL_SECONDS,
            "ttl": int(time.time()) + AUTH_CODE_TTL_SECONDS,
        }
    )

    params: dict[str, str] = {"code": code}
    if state:
        params["state"] = state
    sep = "&" if "?" in redirect_uri else "?"
    return RedirectResponse(f"{redirect_uri}{sep}{urlencode(params)}", status_code=302)


# ── Token Endpoint (authorization_code + refresh_token) ──────────────────────


def _extract_client_credentials(
    request: Request, params: dict[str, str]
) -> tuple[str, str | None]:
    auth = request.headers.get("authorization") or ""
    if auth.lower().startswith("basic "):
        try:
            decoded = base64.b64decode(auth[6:].strip()).decode("utf-8")
            cid, csec = decoded.split(":", 1)
            return cid, csec
        except Exception:
            pass
    return params.get("client_id", "").strip(), params.get("client_secret")


def _oauth_error(status_code: int, error: str, description: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"error": error, "error_description": description},
        headers={**MCP_CORS_HEADERS, "Cache-Control": "no-store"},
    )


def _issue_token_pair(
    *,
    user_id: str,
    email: str,
    client_id: str,
    client_name: str = "MCP Client",
    scope: str,
    resource: str,
) -> JSONResponse:
    now_ts = int(time.time())
    now_iso = utc_now_iso()
    access_token = f"arca_at_{secrets.token_urlsafe(32)}"
    refresh_token = f"arca_rt_{secrets.token_urlsafe(32)}"
    access_hash = _sha256_hex(access_token)
    refresh_hash = _sha256_hex(refresh_token)

    put_item(
        {
            "pk": f"OAUTH_TOKEN#{access_hash}",
            "sk": "META",
            "user_id": user_id,
            "email": email,
            "client_id": client_id,
            "scope": scope,
            "resource": resource,
            "revoked": False,
            "expires_at": now_ts + ACCESS_TOKEN_TTL_SECONDS,
            "ttl": now_ts + ACCESS_TOKEN_TTL_SECONDS,
            "created_at": now_iso,
        }
    )
    put_item(
        {
            "pk": f"OAUTH_REFRESH#{refresh_hash}",
            "sk": "META",
            "user_id": user_id,
            "email": email,
            "client_id": client_id,
            "scope": scope,
            "resource": resource,
            "revoked": False,
            "expires_at": now_ts + REFRESH_TOKEN_TTL_SECONDS,
            "ttl": now_ts + REFRESH_TOKEN_TTL_SECONDS,
            "created_at": now_iso,
        }
    )
    # Track per-user connected OAuth client session for Hub management & 1-tap revocation
    prev_sess = get_item(f"USER#{user_id}", f"OAUTH_SESSION#{client_id}")
    prev_access_hash = str(prev_sess.get("access_hash", "")) if prev_sess else ""
    connected_at = str(prev_sess.get("connected_at", now_iso)) if prev_sess else now_iso
    put_item(
        {
            "pk": f"USER#{user_id}",
            "sk": f"OAUTH_SESSION#{client_id}",
            "client_id": client_id,
            "client_name": client_name,
            "scope": scope,
            "resource": resource,
            "access_hash": access_hash,
            "prev_access_hash": prev_access_hash,
            "refresh_hash": refresh_hash,
            "connected_at": connected_at,
            "last_refreshed_at": now_iso,
            "expires_at": now_ts + REFRESH_TOKEN_TTL_SECONDS,
            "ttl": now_ts + REFRESH_TOKEN_TTL_SECONDS,
        }
    )
    return JSONResponse(
        content={
            "access_token": access_token,
            "token_type": "Bearer",
            "expires_in": ACCESS_TOKEN_TTL_SECONDS,
            "refresh_token": refresh_token,
            "scope": scope,
        },
        headers={**MCP_CORS_HEADERS, "Cache-Control": "no-store", "Pragma": "no-cache"},
    )


@router.post("/oauth/token")
async def oauth_token(request: Request) -> JSONResponse:
    ctype = (request.headers.get("content-type") or "").lower()
    params: dict[str, str] = {}
    if "application/json" in ctype:
        body = await request.json()
        if isinstance(body, dict):
            params = {str(k): str(v) for k, v in body.items() if v is not None}
    else:
        form = await request.form()
        params = {str(k): str(v) for k, v in form.items()}

    grant_type = params.get("grant_type", "").strip()
    client_id, client_secret = _extract_client_credentials(request, params)
    if not client_id:
        return _oauth_error(400, "invalid_client", "Missing client_id")

    client = get_item(f"OAUTH_CLIENT#{client_id}", "META")
    if not client:
        return _oauth_error(401, "invalid_client", "Unknown client_id")

    expected_secret_hash = str(client.get("client_secret_hash", ""))
    if expected_secret_hash:
        if not client_secret or not hmac.compare_digest(
            _sha256_hex(client_secret), expected_secret_hash
        ):
            return _oauth_error(401, "invalid_client", "Invalid client_secret")

    if grant_type == "authorization_code":
        code = params.get("code", "").strip()
        redirect_uri = params.get("redirect_uri", "").strip()
        code_verifier = params.get("code_verifier", "").strip()
        if not code or not redirect_uri or not code_verifier:
            return _oauth_error(
                400, "invalid_request", "code, redirect_uri, and code_verifier are required"
            )

        code_pk = f"OAUTH_CODE#{_sha256_hex(code)}"
        rec = get_item(code_pk, "META")
        if not rec:
            return _oauth_error(400, "invalid_grant", "Invalid or already-used authorization code")
        # Single-use: consume immediately
        delete_item(code_pk, "META")

        if int(rec.get("expires_at", 0)) < int(time.time()):
            return _oauth_error(400, "invalid_grant", "Authorization code expired")
        if str(rec.get("client_id")) != client_id:
            return _oauth_error(400, "invalid_grant", "client_id mismatch")
        if str(rec.get("redirect_uri")) != redirect_uri:
            return _oauth_error(400, "invalid_grant", "redirect_uri mismatch")
        if not _verify_pkce_s256(code_verifier, str(rec.get("code_challenge", ""))):
            return _oauth_error(400, "invalid_grant", "PKCE code_verifier verification failed")

        resource = params.get("resource", "").strip() or str(rec.get("resource", ""))
        return _issue_token_pair(
            user_id=str(rec["user_id"]),
            email=str(rec.get("email", "oauth@arca.app")),
            client_id=client_id,
            client_name=str(client.get("client_name", "MCP Client")),
            scope=str(rec.get("scope", DEFAULT_SCOPES)),
            resource=resource,
        )

    if grant_type == "refresh_token":
        refresh_token = params.get("refresh_token", "").strip()
        if not refresh_token:
            return _oauth_error(400, "invalid_request", "refresh_token is required")
        ref_pk = f"OAUTH_REFRESH#{_sha256_hex(refresh_token)}"
        rec = get_item(ref_pk, "META")
        if not rec or rec.get("revoked"):
            return _oauth_error(400, "invalid_grant", "Invalid or revoked refresh token")
        if int(rec.get("expires_at", 0)) < int(time.time()):
            delete_item(ref_pk, "META")
            return _oauth_error(400, "invalid_grant", "Refresh token expired")
        if str(rec.get("client_id")) != client_id:
            return _oauth_error(400, "invalid_grant", "client_id mismatch")

        # Rotate refresh token
        delete_item(ref_pk, "META")
        return _issue_token_pair(
            user_id=str(rec["user_id"]),
            email=str(rec.get("email", "oauth@arca.app")),
            client_id=client_id,
            client_name=str(client.get("client_name", "MCP Client")),
            scope=str(rec.get("scope", DEFAULT_SCOPES)),
            resource=str(rec.get("resource", "")),
        )

    return _oauth_error(400, "unsupported_grant_type", f"Unsupported grant_type: {grant_type}")


@router.post("/oauth/revoke")
async def oauth_revoke(request: Request) -> Response:
    ctype = (request.headers.get("content-type") or "").lower()
    token = ""
    if "application/json" in ctype:
        body = await request.json()
        if isinstance(body, dict):
            token = str(body.get("token") or "").strip()
    else:
        form = await request.form()
        token = str(form.get("token") or "").strip()

    if token:
        h = _sha256_hex(token)
        delete_item(f"OAUTH_TOKEN#{h}", "META")
        delete_item(f"OAUTH_REFRESH#{h}", "META")
    return Response(status_code=200, headers=MCP_CORS_HEADERS)


@router.get("/api/v1/oauth/clients")
def list_connected_oauth_clients(
    ctx: AuthContext = Depends(get_auth_context),
) -> list[dict[str, Any]]:
    """List active OAuth 2.1 AI clients (e.g. Gemini App, Claude) authorized by this user."""
    now_ts = int(time.time())
    sessions = query_prefix(f"USER#{ctx.user_id}", "OAUTH_SESSION#")
    active: list[dict[str, Any]] = []
    for s in sessions:
        if int(s.get("expires_at", 0)) < now_ts:
            continue
        active.append(
            {
                "client_id": str(s.get("client_id", "")),
                "client_name": str(s.get("client_name", "MCP Client")),
                "scope": str(s.get("scope", DEFAULT_SCOPES)),
                "connected_at": str(s.get("connected_at", "")),
                "last_refreshed_at": str(s.get("last_refreshed_at", "")),
                "expires_at": int(s.get("expires_at", 0)),
            }
        )
    active.sort(key=lambda x: x["last_refreshed_at"], reverse=True)
    return active


@router.delete("/api/v1/oauth/clients/{client_id}")
def revoke_connected_oauth_client(
    client_id: str,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, str]:
    """Immediately revoke an OAuth 2.1 client's access & refresh tokens."""
    sess = get_item(f"USER#{ctx.user_id}", f"OAUTH_SESSION#{client_id}")
    if not sess:
        raise HTTPException(status_code=404, detail="Connected OAuth client not found")

    for field, prefix in (
        ("access_hash", "OAUTH_TOKEN#"),
        ("prev_access_hash", "OAUTH_TOKEN#"),
        ("refresh_hash", "OAUTH_REFRESH#"),
    ):
        h = str(sess.get(field) or "").strip()
        if h:
            delete_item(f"{prefix}{h}", "META")

    delete_item(f"USER#{ctx.user_id}", f"OAUTH_SESSION#{client_id}")
    return {"status": "revoked", "client_id": client_id}
