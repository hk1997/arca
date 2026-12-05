"""Zero-Knowledge End-to-End Encrypted (E2EE) Password Vault.

Security architecture:
- Strictly per-user partition (`pk = USER#{user_id}`), never shared across household members.
- Client derives an unextractable AES-256-GCM Master Key in-browser via PBKDF2-SHA256 (600k iters)
  plus an RSA-OAEP-256 (2048-bit) keypair. The private key is encrypted with the Master Key before
  upload; the server only ever stores ciphertext and the RSA *public* key.
- Browser reads/writes (`GET/POST/DELETE /api/v1/vault/items`) strictly require a live web Cognito
  session (API keys rejected with 403).
- MCP / AI clients only get write-only Sealed Box access (`vault_list_labels` + `vault_upsert`):
  Lambda encrypts the secret with the user's RSA-OAEP public key + ephemeral AES-256-GCM key.
  Neither Lambda, DynamoDB, nor MCP can ever decrypt or read back any stored password.
"""

from __future__ import annotations

import base64
import json
import os
import uuid
from typing import Any

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import APIRouter, Depends, HTTPException, Request

from app.db import delete_item, get_item, put_item, query_prefix
from app.deps import AuthContext, get_auth_context
from app.models import (
    VaultCipherItemUpsert,
    VaultSealBulkRequest,
    VaultSealUpsert,
    VaultSetupRequest,
    utc_now_iso,
)

router = APIRouter(prefix="/api/v1", tags=["vault"])


def _require_web_session(request: Request) -> None:
    """Block Personal API keys from accessing raw vault metadata/ciphertext endpoints."""
    if request.scope.get("arca_api_key_route") or request.headers.get("x-api-key"):
        raise HTTPException(
            status_code=403,
            detail="Vault decryption & management requires a live Arca web session.",
        )
    auth_hdr = (request.headers.get("authorization") or "").strip()
    if auth_hdr.lower().startswith("bearer arca_"):
        raise HTTPException(
            status_code=403,
            detail="Vault decryption & management requires a live Arca web session.",
        )


def _load_rsa_public_key(spki_b64: str) -> rsa.RSAPublicKey:
    try:
        der = base64.b64decode(spki_b64.encode("ascii"), validate=True)
        pub = serialization.load_der_public_key(der)
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Invalid RSA public key") from exc
    if not isinstance(pub, rsa.RSAPublicKey) or pub.key_size < 2048:
        raise HTTPException(status_code=400, detail="RSA public key must be at least 2048 bits")
    return pub


@router.get("/vault/meta")
def get_vault_meta(
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """Return the user's KDF parameters, verifier ciphertext, and encrypted RSA private key."""
    _require_web_session(request)
    meta = get_item(f"USER#{ctx.user_id}", "VAULT#META")
    if not meta:
        return {"initialized": False}
    return {
        "initialized": True,
        "salt_b64": meta["salt_b64"],
        "kdf": meta.get("kdf", "PBKDF2-SHA256"),
        "iterations": int(meta.get("iterations", 600000)),
        "verifier_iv_b64": meta["verifier_iv_b64"],
        "verifier_ct_b64": meta["verifier_ct_b64"],
        "public_key_spki_b64": meta["public_key_spki_b64"],
        "enc_priv_iv_b64": meta["enc_priv_iv_b64"],
        "enc_priv_ct_b64": meta["enc_priv_ct_b64"],
        "created_at": meta.get("created_at"),
    }


@router.post("/vault/setup")
def setup_vault(
    payload: VaultSetupRequest,
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """Initialize the user's Zero-Knowledge Password Vault (one-time setup)."""
    _require_web_session(request)
    existing = get_item(f"USER#{ctx.user_id}", "VAULT#META")
    if existing:
        raise HTTPException(
            status_code=409,
            detail="Vault is already initialized for this account.",
        )

    # Verify the uploaded public key is a valid >=2048-bit RSA SPKI key
    _load_rsa_public_key(payload.public_key_spki_b64)

    now = utc_now_iso()
    item = {
        "pk": f"USER#{ctx.user_id}",
        "sk": "VAULT#META",
        "salt_b64": payload.salt_b64,
        "kdf": payload.kdf,
        "iterations": payload.iterations,
        "verifier_iv_b64": payload.verifier_iv_b64,
        "verifier_ct_b64": payload.verifier_ct_b64,
        "public_key_spki_b64": payload.public_key_spki_b64,
        "enc_priv_iv_b64": payload.enc_priv_iv_b64,
        "enc_priv_ct_b64": payload.enc_priv_ct_b64,
        "created_at": now,
    }
    put_item(item)
    return {"initialized": True, "created_at": now}


@router.get("/vault/items")
def list_vault_cipher_items(
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
) -> list[dict[str, Any]]:
    """Return encrypted vault items for client-side decryption (web session only)."""
    _require_web_session(request)
    rows = query_prefix(f"USER#{ctx.user_id}", "VAULT#ITEM#")
    items = [
        {
            "id": str(r.get("id", "")),
            "label": str(r.get("label", "")),
            "category": str(r.get("category", "Login")),
            "encryption_mode": str(r.get("encryption_mode", "master")),
            "iv_b64": str(r.get("iv_b64", "")),
            "ciphertext_b64": str(r.get("ciphertext_b64", "")),
            "wrapped_key_b64": r.get("wrapped_key_b64"),
            "source": str(r.get("source", "web")),
            "created_at": r.get("created_at"),
            "updated_at": r.get("updated_at"),
        }
        for r in rows
    ]
    items.sort(key=lambda x: str(x.get("label") or "").lower())
    return items


@router.post("/vault/items")
def upsert_vault_cipher_item(
    payload: VaultCipherItemUpsert,
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """Store a browser-encrypted vault item (AES-256-GCM under user's Master Key)."""
    _require_web_session(request)
    meta = get_item(f"USER#{ctx.user_id}", "VAULT#META")
    if not meta:
        raise HTTPException(status_code=400, detail="Vault not initialized")

    now = utc_now_iso()
    item_id = (payload.id or "").strip() or f"vlt_{uuid.uuid4().hex[:10]}"
    existing = get_item(f"USER#{ctx.user_id}", f"VAULT#ITEM#{item_id}") if payload.id else None
    created_at = str(existing.get("created_at", now)) if existing else now

    record = {
        "pk": f"USER#{ctx.user_id}",
        "sk": f"VAULT#ITEM#{item_id}",
        "id": item_id,
        "label": payload.label.strip(),
        "category": payload.category.strip() or "Login",
        "encryption_mode": "master",
        "iv_b64": payload.iv_b64,
        "ciphertext_b64": payload.ciphertext_b64,
        "source": "web",
        "created_at": created_at,
        "updated_at": now,
    }
    put_item(record)
    return {
        "id": item_id,
        "label": record["label"],
        "category": record["category"],
        "encryption_mode": "master",
        "iv_b64": record["iv_b64"],
        "ciphertext_b64": record["ciphertext_b64"],
        "source": "web",
        "created_at": created_at,
        "updated_at": now,
    }


@router.delete("/vault/items/{item_id}")
def delete_vault_item(
    item_id: str,
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, str]:
    """Delete a vault entry (web session only; MCP cannot delete credentials)."""
    _require_web_session(request)
    existing = get_item(f"USER#{ctx.user_id}", f"VAULT#ITEM#{item_id}")
    if not existing:
        raise HTTPException(status_code=404, detail="Vault item not found")
    delete_item(f"USER#{ctx.user_id}", f"VAULT#ITEM#{item_id}")
    return {"status": "deleted", "id": item_id}


# ── Write-Only Sealed Box Endpoints (Safe for MCP / Gemini / API Key) ────────


@router.get("/vault/labels")
def list_vault_labels(
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """List non-secret entry labels & IDs only (zero usernames, passwords, URLs, or ciphertext)."""
    meta = get_item(f"USER#{ctx.user_id}", "VAULT#META")
    if not meta:
        return {"vault_initialized": False, "count": 0, "items": []}
    rows = query_prefix(f"USER#{ctx.user_id}", "VAULT#ITEM#")
    labels = [
        {
            "id": str(r.get("id", "")),
            "label": str(r.get("label", "")),
            "category": str(r.get("category", "Login")),
            "updated_at": r.get("updated_at"),
        }
        for r in rows
    ]
    labels.sort(key=lambda x: str(x.get("label") or "").lower())
    return {"vault_initialized": True, "count": len(labels), "items": labels}


@router.post("/vault/seal")
def seal_vault_item(
    payload: VaultSealUpsert,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """Write-only public-key sealed encryption (RSA-OAEP-256 + AES-256-GCM).

    Encrypts the credential with the user's RSA public key so only the user's browser
    (after unlocking with their Master Passphrase) can ever decrypt it. Never returns secrets.
    """
    meta = get_item(f"USER#{ctx.user_id}", "VAULT#META")
    if not meta or not meta.get("public_key_spki_b64"):
        raise HTTPException(
            status_code=400,
            detail=(
                "Password Vault is not initialized yet. Open Arca -> Brain -> Vault once to "
                "set your Master Passphrase."
            ),
        )

    pub_key = _load_rsa_public_key(str(meta["public_key_spki_b64"]))
    label_clean = payload.label.strip()
    category_clean = payload.category.strip() or "Login"

    existing: dict[str, Any] | None = None
    if payload.id and payload.id.strip():
        existing = get_item(f"USER#{ctx.user_id}", f"VAULT#ITEM#{payload.id.strip()}")
        if not existing:
            raise HTTPException(status_code=404, detail="Vault item not found")
        item_id = str(existing["id"])
    else:
        # Match existing label case-insensitively to update cleanly without duplicates
        all_rows = query_prefix(f"USER#{ctx.user_id}", "VAULT#ITEM#")
        existing = next(
            (r for r in all_rows if str(r.get("label", "")).strip().lower() == label_clean.lower()),
            None,
        )
        item_id = str(existing["id"]) if existing else f"vlt_{uuid.uuid4().hex[:10]}"

    secret_doc = {
        "title": label_clean,
        "username": payload.username.strip(),
        "password": payload.password,
        "url": payload.url.strip(),
        "category": category_clean,
        "notes": payload.notes.strip(),
    }
    plaintext = json.dumps(secret_doc, separators=(",", ":")).encode()
    aad = f"{ctx.user_id}:{item_id}".encode()

    # Hybrid encryption: ephemeral AES-256-GCM key wrapped with user's RSA-OAEP-256 public key
    ephemeral_key = os.urandom(32)
    iv = os.urandom(12)
    ciphertext = AESGCM(ephemeral_key).encrypt(iv, plaintext, aad)
    wrapped_key = pub_key.encrypt(
        ephemeral_key,
        padding.OAEP(
            mgf=padding.MGF1(algorithm=hashes.SHA256()),
            algorithm=hashes.SHA256(),
            label=None,
        ),
    )

    now = utc_now_iso()
    created_at = str(existing.get("created_at", now)) if existing else now
    put_item(
        {
            "pk": f"USER#{ctx.user_id}",
            "sk": f"VAULT#ITEM#{item_id}",
            "id": item_id,
            "label": label_clean,
            "category": category_clean,
            "encryption_mode": "sealed",
            "wrapped_key_b64": base64.b64encode(wrapped_key).decode("ascii"),
            "iv_b64": base64.b64encode(iv).decode("ascii"),
            "ciphertext_b64": base64.b64encode(ciphertext).decode("ascii"),
            "source": payload.source,
            "created_at": created_at,
            "updated_at": now,
        }
    )

    return {
        "id": item_id,
        "label": label_clean,
        "category": category_clean,
        "status": "sealed",
        "action": "updated" if existing else "created",
        "updated_at": now,
    }


def seal_vault_items_bulk(
    items: list[VaultSealUpsert],
    ctx: AuthContext,
) -> dict[str, Any]:
    """Batch write-only sealed encryption (loads RSA public key & existing labels once)."""
    if not items:
        raise HTTPException(status_code=400, detail="Provide at least one vault item")
    if len(items) > 50:
        raise HTTPException(status_code=400, detail="Maximum 50 vault items per batch")

    meta = get_item(f"USER#{ctx.user_id}", "VAULT#META")
    if not meta or not meta.get("public_key_spki_b64"):
        raise HTTPException(
            status_code=400,
            detail=(
                "Password Vault is not initialized yet. Open Arca -> Brain -> Vault once to "
                "set your Master Passphrase."
            ),
        )

    pub_key = _load_rsa_public_key(str(meta["public_key_spki_b64"]))
    existing_rows = query_prefix(f"USER#{ctx.user_id}", "VAULT#ITEM#")
    by_id = {str(r.get("id", "")): r for r in existing_rows}
    by_label = {
        str(r.get("label", "")).strip().lower(): r
        for r in existing_rows
        if str(r.get("label", "")).strip()
    }

    now = utc_now_iso()
    created_count = 0
    updated_count = 0
    results: list[dict[str, Any]] = []

    for payload in items:
        label_clean = payload.label.strip()
        category_clean = payload.category.strip() or "Login"
        existing: dict[str, Any] | None = None
        if payload.id and payload.id.strip():
            existing = by_id.get(payload.id.strip())
            if not existing:
                raise HTTPException(
                    status_code=404, detail=f"Vault item not found: {payload.id.strip()}"
                )
            item_id = str(existing["id"])
        else:
            existing = by_label.get(label_clean.lower())
            item_id = str(existing["id"]) if existing else f"vlt_{uuid.uuid4().hex[:10]}"

        secret_doc = {
            "title": label_clean,
            "username": payload.username.strip(),
            "password": payload.password,
            "url": payload.url.strip(),
            "category": category_clean,
            "notes": payload.notes.strip(),
        }
        plaintext = json.dumps(secret_doc, separators=(",", ":")).encode()
        aad = f"{ctx.user_id}:{item_id}".encode()

        ephemeral_key = os.urandom(32)
        iv = os.urandom(12)
        ciphertext = AESGCM(ephemeral_key).encrypt(iv, plaintext, aad)
        wrapped_key = pub_key.encrypt(
            ephemeral_key,
            padding.OAEP(
                mgf=padding.MGF1(algorithm=hashes.SHA256()),
                algorithm=hashes.SHA256(),
                label=None,
            ),
        )

        created_at = str(existing.get("created_at", now)) if existing else now
        record = {
            "pk": f"USER#{ctx.user_id}",
            "sk": f"VAULT#ITEM#{item_id}",
            "id": item_id,
            "label": label_clean,
            "category": category_clean,
            "encryption_mode": "sealed",
            "wrapped_key_b64": base64.b64encode(wrapped_key).decode("ascii"),
            "iv_b64": base64.b64encode(iv).decode("ascii"),
            "ciphertext_b64": base64.b64encode(ciphertext).decode("ascii"),
            "source": payload.source,
            "created_at": created_at,
            "updated_at": now,
        }
        put_item(record)
        by_id[item_id] = record
        by_label[label_clean.lower()] = record

        action = "updated" if existing else "created"
        if existing:
            updated_count += 1
        else:
            created_count += 1
        results.append(
            {
                "id": item_id,
                "label": label_clean,
                "category": category_clean,
                "status": "sealed",
                "action": action,
                "updated_at": now,
            }
        )

    return {
        "count": len(results),
        "created": created_count,
        "updated": updated_count,
        "items": results,
    }


@router.post("/vault/seal/bulk")
def seal_vault_items_bulk_route(
    payload: VaultSealBulkRequest,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """Batch write-only sealed encryption endpoint for MCP / CLI clients."""
    return seal_vault_items_bulk(payload.items, ctx)
