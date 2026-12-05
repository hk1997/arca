"""End-to-end cryptographic and access-control tests for the Zero-Knowledge Password Vault."""

from __future__ import annotations

import base64
import json
import os

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from fastapi.testclient import TestClient


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _build_client_vault_setup(user_id: str, passphrase: str) -> tuple[dict[str, object], bytes]:
    """Simulate browser Web Crypto vault setup (PBKDF2-600k + RSA-2048 OAEP + AES-256-GCM)."""
    salt = os.urandom(16)
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=600_000)
    master_key = kdf.derive(passphrase.encode("utf-8"))

    v_iv = os.urandom(12)
    v_ct = AESGCM(master_key).encrypt(v_iv, b"ARCA_VAULT_V1", f"{user_id}:verifier".encode())

    priv_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pub_spki = priv_key.public_key().public_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    priv_pkcs8 = priv_key.private_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    p_iv = os.urandom(12)
    p_ct = AESGCM(master_key).encrypt(p_iv, priv_pkcs8, f"{user_id}:privkey".encode())

    payload = {
        "salt_b64": _b64(salt),
        "kdf": "PBKDF2-SHA256",
        "iterations": 600_000,
        "verifier_iv_b64": _b64(v_iv),
        "verifier_ct_b64": _b64(v_ct),
        "public_key_spki_b64": _b64(pub_spki),
        "enc_priv_iv_b64": _b64(p_iv),
        "enc_priv_ct_b64": _b64(p_ct),
    }
    return payload, master_key


def test_vault_zero_knowledge_e2ee_mcp_sealed_box_and_isolation(client: TestClient) -> None:
    user_a = {"x-dev-user-id": "user-a", "x-dev-user-email": "hardik@arca.dev"}
    user_b = {"x-dev-user-id": "user-b", "x-dev-user-email": "saumya@arca.dev"}

    # Link user_a and user_b into the same household (vault must still remain strictly solo!)
    invite = client.post("/api/v1/household/invite", headers=user_a).json()
    assert (
        client.post(
            "/api/v1/household/join",
            json={"invite_code": invite["invite_code"]},
            headers=user_b,
        ).status_code
        == 200
    )

    # Create Personal API Key for user_a (for MCP testing)
    api_key = client.post("/api/v1/api-keys", json={"name": "Vault MCP"}, headers=user_a).json()[
        "api_key"
    ]
    mcp_headers = {"X-API-Key": api_key}

    # 1. Before setup: vault_list_labels reports uninitialized & vault_upsert fails cleanly
    pre_labels = client.post(
        "/mcp",
        headers=mcp_headers,
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "vault_list_labels", "arguments": {}},
        },
    ).json()["result"]
    assert json.loads(pre_labels["content"][0]["text"])["vault_initialized"] is False

    pre_seal = client.post(
        "/mcp",
        headers=mcp_headers,
        json={
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "vault_upsert",
                "arguments": {"label": "Netflix", "password": "secret"},
            },
        },
    ).json()["result"]
    assert pre_seal["isError"] is True
    assert "not initialized" in pre_seal["content"][0]["text"]

    # 2. Initialize vault in browser (web session)
    setup_payload, master_key = _build_client_vault_setup("user-a", "correct-horse-battery-staple")
    setup_res = client.post("/api/v1/vault/setup", json=setup_payload, headers=user_a)
    assert setup_res.status_code == 200
    assert setup_res.json()["initialized"] is True

    # Re-initializing returns 409 Conflict (cannot overwrite existing vault keypair)
    assert client.post("/api/v1/vault/setup", json=setup_payload, headers=user_a).status_code == 409

    # 3. Household partner (user_b) sees NO vault & cannot access user_a's vault
    assert client.get("/api/v1/vault/meta", headers=user_b).json()["initialized"] is False
    assert client.get("/api/v1/vault/items", headers=user_b).json() == []

    # 4. API keys are strictly BLOCKED (403) from reading ciphertext or metadata!
    assert client.get("/api/key/v1/vault/meta", headers=mcp_headers).status_code == 403
    assert client.get("/api/key/v1/vault/items", headers=mcp_headers).status_code == 403
    assert client.delete("/api/key/v1/vault/items/vlt_fake", headers=mcp_headers).status_code == 403

    # 5. Add a password via MCP `vault_upsert` (Write-Only Sealed Box!)
    seal_res = client.post(
        "/mcp",
        headers=mcp_headers,
        json={
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "vault_upsert",
                "arguments": {
                    "label": "Netflix",
                    "username": "hardik@example.com",
                    "password": "Initial!Password#2026",
                    "url": "https://netflix.com",
                    "category": "Streaming",
                    "notes": "Family plan",
                },
            },
        },
    ).json()["result"]
    assert seal_res["isError"] is False
    sealed_text = seal_res["content"][0]["text"]
    assert "Initial!Password#2026" not in sealed_text
    assert "hardik@example.com" not in sealed_text
    sealed_obj = json.loads(sealed_text)
    assert sealed_obj["status"] == "sealed"
    assert sealed_obj["action"] == "created"
    item_id = sealed_obj["id"]

    # 6. Update same service via MCP `vault_upsert` (matches label case-insensitively!)
    upd_res = client.post(
        "/mcp",
        headers=mcp_headers,
        json={
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {
                "name": "vault_upsert",
                "arguments": {
                    "label": "netflix",
                    "username": "hardik@example.com",
                    "password": "Rotated!SuperSecret#99",
                    "url": "https://netflix.com",
                    "category": "Streaming",
                },
            },
        },
    ).json()["result"]
    assert upd_res["isError"] is False
    upd_obj = json.loads(upd_res["content"][0]["text"])
    assert upd_obj["id"] == item_id
    assert upd_obj["action"] == "updated"
    assert "Rotated!SuperSecret#99" not in upd_res["content"][0]["text"]

    # 7. `vault_list_labels` exposes ONLY non-secret labels & IDs
    labels_res = client.post(
        "/mcp",
        headers=mcp_headers,
        json={
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {"name": "vault_list_labels", "arguments": {}},
        },
    ).json()["result"]
    labels_text = labels_res["content"][0]["text"]
    assert "Rotated!SuperSecret#99" not in labels_text
    assert "hardik@example.com" not in labels_text
    labels_data = json.loads(labels_text)
    assert labels_data["count"] == 1
    assert labels_data["items"][0]["id"] == item_id

    # 8. Browser fetches meta + encrypted items and decrypts the MCP-sealed item locally!
    meta = client.get("/api/v1/vault/meta", headers=user_a).json()
    items = client.get("/api/v1/vault/items", headers=user_a).json()
    assert len(items) == 1
    raw_item = items[0]
    assert raw_item["encryption_mode"] == "sealed"
    assert "Rotated!SuperSecret#99" not in json.dumps(raw_item)

    # Decrypt RSA private key using master_key, then unwrap AES key & decrypt item
    priv_pkcs8 = AESGCM(master_key).decrypt(
        base64.b64decode(meta["enc_priv_iv_b64"]),
        base64.b64decode(meta["enc_priv_ct_b64"]),
        b"user-a:privkey",
    )
    priv_key = serialization.load_der_private_key(priv_pkcs8, password=None)
    assert isinstance(priv_key, rsa.RSAPrivateKey)

    ephemeral_key = priv_key.decrypt(
        base64.b64decode(raw_item["wrapped_key_b64"]),
        padding.OAEP(
            mgf=padding.MGF1(algorithm=hashes.SHA256()),
            algorithm=hashes.SHA256(),
            label=None,
        ),
    )
    decrypted_bytes = AESGCM(ephemeral_key).decrypt(
        base64.b64decode(raw_item["iv_b64"]),
        base64.b64decode(raw_item["ciphertext_b64"]),
        f"user-a:{item_id}".encode(),
    )
    secret = json.loads(decrypted_bytes.decode("utf-8"))
    assert secret["username"] == "hardik@example.com"
    assert secret["password"] == "Rotated!SuperSecret#99"
    assert secret["url"] == "https://netflix.com"

    # 9. Batch seal multiple passwords (1 update + 2 new) in a single MCP call
    batch_res = client.post(
        "/mcp",
        headers=mcp_headers,
        json={
            "jsonrpc": "2.0",
            "id": 6,
            "method": "tools/call",
            "params": {
                "name": "vault_upsert",
                "arguments": {
                    "items": [
                        {
                            "label": "Netflix",
                            "username": "hardik@example.com",
                            "password": "Batch!Rotated#01",
                            "category": "Streaming",
                        },
                        {
                            "label": "Spotify",
                            "username": "hardik@example.com",
                            "password": "Music!Secret#02",
                            "category": "Streaming",
                        },
                        {
                            "label": "Home Wi-Fi",
                            "password": "Wifi!Password#03",
                            "category": "Wi-Fi",
                        },
                    ]
                },
            },
        },
    ).json()["result"]
    assert batch_res["isError"] is False
    batch_text = batch_res["content"][0]["text"]
    assert "Batch!Rotated#01" not in batch_text
    assert "Music!Secret#02" not in batch_text
    assert "Wifi!Password#03" not in batch_text
    batch_data = json.loads(batch_text)
    assert batch_data["count"] == 3
    assert batch_data["updated"] == 1
    assert batch_data["created"] == 2

    # Decrypt one of the newly batch-sealed items locally to verify end-to-end crypto
    all_cipher = client.get("/api/v1/vault/items", headers=user_a).json()
    assert len(all_cipher) == 3
    wifi_raw = next(x for x in all_cipher if x["label"] == "Home Wi-Fi")
    wifi_aes = priv_key.decrypt(
        base64.b64decode(wifi_raw["wrapped_key_b64"]),
        padding.OAEP(
            mgf=padding.MGF1(algorithm=hashes.SHA256()),
            algorithm=hashes.SHA256(),
            label=None,
        ),
    )
    wifi_plain = json.loads(
        AESGCM(wifi_aes)
        .decrypt(
            base64.b64decode(wifi_raw["iv_b64"]),
            base64.b64decode(wifi_raw["ciphertext_b64"]),
            f"user-a:{wifi_raw['id']}".encode(),
        )
        .decode("utf-8")
    )
    assert wifi_plain["password"] == "Wifi!Password#03"

    # 10. Browser deletes an entry cleanly
    del_res = client.delete(f"/api/v1/vault/items/{item_id}", headers=user_a)
    assert del_res.status_code == 200
    assert len(client.get("/api/v1/vault/items", headers=user_a).json()) == 2
