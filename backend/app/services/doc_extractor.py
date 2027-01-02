"""Document Hub OCR/Vision extraction, path facet inference, and MCP sensitivity redaction.

Primary extractor uses Gemini REST `generateContent` via `httpx` when an API key is configured.
Deterministic fallback infers facets from `source_path`/filename and parses text/regex facts so
every upload works cleanly offline, on timeout/failure, and in unit tests with zero live network.
"""

from __future__ import annotations

import base64
import json
import logging
import re
from datetime import datetime
from typing import Any

import httpx

logger = logging.getLogger(__name__)

OWNER_PRESETS: tuple[str, ...] = (
    "Hardik",
    "Saumya",
    "Household",
    "Ram Khandelwal",
    "Anuradha Khandelwal",
    "Mataji",
)

PARENTS_OWNERS: tuple[str, ...] = (
    "Ram Khandelwal",
    "Anuradha Khandelwal",
    "Mataji",
)

CATEGORY_PRESETS: tuple[str, ...] = (
    "Identity & Cards",
    "Immigration & Visas",
    "Tax & ITR",
    "Employment",
    "Health",
    "Housing & Bills",
    "Vehicles",
    "Education",
    "Other",
)

_CANONICAL_CATEGORIES = {c.lower(): c for c in CATEGORY_PRESETS}
_OWNER_SYNONYMS: dict[str, tuple[str, ...]] = {
    "Hardik": ("hardik",),
    "Saumya": ("saumya",),
    "Household": ("household", "family", "joint", "home"),
    "Ram Khandelwal": ("ram", "papa", "dad", "father", "ram khandelwal"),
    "Anuradha Khandelwal": ("anuradha", "mom", "mum", "mother", "mummy", "anuradha khandelwal"),
    "Mataji": ("mataji", "dadi", "nani", "grandma", "grandmother"),
}

_OWNER_DEFAULT_KEYWORDS: dict[str, tuple[str, ...]] = {
    "Ram Khandelwal": ("papa", "ram", "parents"),
    "Anuradha Khandelwal": ("mom", "anuradha", "parents"),
    "Mataji": ("mataji", "parents"),
}

GEMINI_MAX_INLINE_BYTES = 8 * 1024 * 1024  # 8 MB cap for Lambda memory/base64 safety
GEMINI_TIMEOUT_SECONDS = 18.0
GEMINI_SUPPORTED_MIME_PREFIXES = ("image/", "text/")
GEMINI_SUPPORTED_EXACT_MIMES = {"application/pdf"}

_ISO_DATE_RE = re.compile(r"\b(20\d{2}|19\d{2})-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])\b")
_PAN_RE = re.compile(r"\b([A-Z]{5}\d{4}[A-Z])\b")
_UK_NI_RE = re.compile(r"\b([A-CEGHJ-PR-TW-Z]{2}\s?\d{2}\s?\d{2}\s?\d{2}\s?[A-D])\b")
_FY_RE = re.compile(
    r"(?<![a-z0-9])fy[\s_-]*((?:20)?\d{2})[\s_-]*(\d{2,4})(?![a-z0-9])",
    re.IGNORECASE,
)
_YEAR_SPAN_RE = re.compile(r"(?<![a-z0-9])(20\d{2})[\s_-](\d{2})(?![a-z0-9])")
_KV_LINE_RE = re.compile(r"^\s*([A-Za-z][A-Za-z0-9 _/-]{1,40})\s*:\s*([^\n]{1,200})\s*$")
_WORD_RE = re.compile(r"[a-z0-9]+")


def normalize_category(raw: str | None) -> str:
    cleaned = str(raw or "").strip()
    if not cleaned:
        return "Other"
    exact = _CANONICAL_CATEGORIES.get(cleaned.lower())
    if exact:
        return exact
    low = cleaned.lower()
    if any(k in low for k in ("identity", "passport", "card", "pan", "aadhaar", "aadhar", "id")):
        return "Identity & Cards"
    if any(k in low for k in ("visa", "immigration", "ilr", "brp", "evisa")):
        return "Immigration & Visas"
    if any(k in low for k in ("tax", "itr", "hmrc", "p60", "form 16")):
        return "Tax & ITR"
    if any(k in low for k in ("employ", "salary", "payslip", "offer", "job")):
        return "Employment"
    if any(k in low for k in ("vehicle", "car", "motor", "sonet", "mot", "rc")):
        return "Vehicles"
    if any(k in low for k in ("health", "medical", "lab", "blood", "hospital", "doctor")):
        return "Health"
    if any(k in low for k in ("housing", "rent", "bill", "utility", "tenancy", "property")):
        return "Housing & Bills"
    if any(k in low for k in ("education", "degree", "university", "school", "transcript")):
        return "Education"
    return cleaned[:80]


def normalize_iso_date(raw: Any) -> str | None:
    if not raw:
        return None
    s = str(raw).strip()[:10]
    if len(s) != 10 or s[4] != "-" or s[7] != "-":
        return None
    try:
        datetime.strptime(s, "%Y-%m-%d")
        return s
    except ValueError:
        return None


def clean_str_list(values: list[str] | None, *, limit: int = 32, lower: bool = True) -> list[str]:
    if not values:
        return []
    seen: set[str] = set()
    out: list[str] = []
    for raw in values:
        text = str(raw).strip()
        if not text:
            continue
        key = text.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append((key if lower else text)[:80])
        if len(out) >= limit:
            break
    return out


def sanitize_facts(raw: Any) -> dict[str, str | int | float | bool]:
    if not isinstance(raw, dict):
        return {}
    out: dict[str, str | int | float | bool] = {}
    for k, v in raw.items():
        if len(out) >= 60:
            break
        key = re.sub(r"[^a-zA-Z0-9_ -]+", "", str(k).strip()).strip()
        key = re.sub(r"[\s-]+", "_", key).lower()[:80]
        if not key or v is None or v == "":
            continue
        if isinstance(v, bool):
            out[key] = v
        elif isinstance(v, (int, float)):
            out[key] = v
        elif isinstance(v, (list, dict)):
            out[key] = json.dumps(v, ensure_ascii=False)[:500]
        else:
            out[key] = str(v).strip()[:500]
    return out


def mask_fact_value(value: Any) -> str:
    """Mask sensitive fact values to last-4 characters (`****5678`, or `****` if <= 4 chars)."""
    s = str(value if value is not None else "").strip()
    if len(s) <= 4:
        return "****"
    return f"****{s[-4:]}"


def build_arca_ui_url(doc_id: str, public_base: str = "") -> str:
    base = public_base.rstrip("/")
    path = f"/?tab=documents&doc={doc_id}"
    return f"{base}{path}" if base else path


def project_doc_for_mcp(
    doc: dict[str, Any],
    *,
    public_base: str = "",
    include_urls: bool = False,
) -> dict[str, Any]:
    """Project a Document Hub item for MCP responses, enforcing sensitivity tiers server-side."""
    doc_id = str(doc.get("id") or "")
    sensitivity = str(doc.get("sensitivity") or "mcp_readable")
    ui_url = build_arca_ui_url(doc_id, public_base)

    base: dict[str, Any] = {
        "id": doc_id,
        "title": str(doc.get("title") or ""),
        "owner": str(doc.get("owner") or "Household"),
        "category": str(doc.get("category") or "Other"),
        "tax_year": str(doc.get("tax_year") or "Evergreen"),
        "lifecycle": str(doc.get("lifecycle") or "active"),
        "expiry_date": doc.get("expiry_date"),
        "days_remaining": doc.get("days_remaining"),
        "packets": list(doc.get("packets") or []),
        "sensitivity": sensitivity,
        "verified": bool(doc.get("verified", False)),
        "pinned_wallet": bool(doc.get("pinned_wallet", False)),
        "arca_ui_url": ui_url,
    }

    if sensitivity == "vault_only":
        return {
            **base,
            "issuer": "",
            "issue_date": None,
            "facts": {},
            "summary": "",
            "vault_only": True,
            **({"preview_url": None, "download_url": None} if include_urls else {}),
        }

    raw_facts = doc.get("facts") if isinstance(doc.get("facts"), dict) else {}

    if sensitivity == "mcp_masked":
        masked_facts = {str(k): mask_fact_value(v) for k, v in raw_facts.items()}
        return {
            **base,
            "issuer": str(doc.get("issuer") or ""),
            "issue_date": doc.get("issue_date"),
            "facts": masked_facts,
            "summary": "",
            "masked": True,
            **({"preview_url": None, "download_url": None} if include_urls else {}),
        }

    # Default: mcp_readable
    result: dict[str, Any] = {
        **base,
        "issuer": str(doc.get("issuer") or ""),
        "issue_date": doc.get("issue_date"),
        "facts": dict(raw_facts),
        "summary": str(doc.get("summary") or ""),
        "search_keywords": list(doc.get("search_keywords") or []),
        "filename": str(doc.get("filename") or ""),
        "mime_type": str(doc.get("mime_type") or ""),
    }
    if include_urls:
        result["preview_url"] = doc.get("preview_url")
        result["download_url"] = doc.get("download_url")
    return result


def infer_facets_from_path(filename: str, source_path: str = "") -> dict[str, Any]:
    """Deterministically infer initial facets, title, packets, and keywords from path/filename."""
    combined = f"{source_path} / {filename}".strip(" /")
    lowered = combined.lower()
    tokens = set(_WORD_RE.findall(lowered))

    # 1. Title from filename stem
    basename = filename.replace("\\", "/").split("/")[-1]
    stem = basename.rsplit(".", 1)[0] if "." in basename else basename
    clean_title = re.sub(r"[_\-]+", " ", stem).strip()
    title = (
        clean_title.title()
        if clean_title and clean_title.islower()
        else (clean_title or basename)
    )
    title = title[:240]

    # 2. Owner inference
    owner = "Household"
    for preset, aliases in _OWNER_SYNONYMS.items():
        if any(
            (alias in tokens) if " " not in alias else (alias in lowered)
            for alias in aliases
        ):
            owner = preset
            break

    # 3. Category inference (Vehicles checked before Health so car insurance maps to Vehicles)
    category = "Other"
    if tokens & {"car", "vehicle", "sonet", "kia", "mot", "dvla", "v5c", "motor", "rc", "auto"}:
        category = "Vehicles"
    elif tokens & {"visa", "evisa", "brp", "ilr", "immigration", "cos", "sharecode"} or (
        "skilled worker" in lowered or "home office" in lowered or "share code" in lowered
    ):
        category = "Immigration & Visas"
    elif tokens & {"itr", "tax", "p60", "p45", "hmrc", "form16", "sa302", "26as", "ais"} or (
        "form 16" in lowered or "self assessment" in lowered
    ):
        category = "Tax & ITR"
    elif tokens & {
        "passport",
        "pan",
        "aadhaar",
        "aadhar",
        "driving",
        "licence",
        "license",
        "voter",
        "photo",
        "signature",
        "sign",
        "ni",
    } or "national insurance" in lowered:
        category = "Identity & Cards"
    elif tokens & {
        "offer",
        "payslip",
        "salary",
        "employment",
        "relieving",
        "appraisal",
        "contract",
    }:
        category = "Employment"
    elif tokens & {
        "health",
        "medical",
        "blood",
        "lab",
        "biomarker",
        "hospital",
        "prescription",
        "vaccine",
        "ecard",
        "insurance",
        "mediclaim",
        "doctor",
    }:
        category = "Health"
    elif tokens & {
        "rent",
        "tenancy",
        "lease",
        "council",
        "utility",
        "electricity",
        "gas",
        "water",
        "broadband",
        "mortgage",
        "deed",
        "property",
        "bill",
        "e65",
    }:
        category = "Housing & Bills"
    elif tokens & {
        "degree",
        "diploma",
        "transcript",
        "marksheet",
        "university",
        "college",
        "school",
        "ielts",
        "certificate",
        "education",
    }:
        category = "Education"

    # 4. Tax year inference
    tax_year = "Evergreen"
    fy_match = _FY_RE.search(combined)
    if fy_match:
        y1_raw, y2_raw = fy_match.group(1), fy_match.group(2)
        y1 = f"20{y1_raw}" if len(y1_raw) == 2 else y1_raw
        y2 = y2_raw[-2:]
        tax_year = f"FY {y1}-{y2}"
    else:
        span_match = _YEAR_SPAN_RE.search(combined)
        if span_match:
            y1, y2 = span_match.group(1), span_match.group(2)
            if category == "Tax & ITR":
                tax_year = f"FY {y1}-{y2}"
            else:
                tax_year = f"{y1}-{y2}"

    # 5. Packets inference
    packets: list[str] = []
    if category == "Tax & ITR" and tax_year != "Evergreen":
        packets.append(f"ITR {tax_year.replace('FY ', '')}")
    if "ilr" in tokens:
        packets.append("ILR 2028 Pack")
    # If source_path contains a "Packets/<Pack Name>" segment, include it
    if source_path:
        parts = [p.strip() for p in source_path.replace("\\", "/").split("/") if p.strip()]
        for idx, seg in enumerate(parts[:-1]):
            if seg.lower() in {"packets", "packs", "bundles"} and idx + 1 < len(parts):
                packets.append(parts[idx + 1][:60])

    # 6. Keywords (stem tokens + owner synonyms)
    kw_seed = [t for t in _WORD_RE.findall(combined.lower()) if len(t) >= 2]
    kw_seed.extend(_OWNER_DEFAULT_KEYWORDS.get(owner, ()))
    search_keywords = clean_str_list(kw_seed, limit=24, lower=True)

    return {
        "title": title,
        "owner": owner,
        "category": category,
        "tax_year": tax_year,
        "packets": clean_str_list(packets, limit=10, lower=False),
        "search_keywords": search_keywords,
    }


def _extract_text_heuristics(data: bytes | None, mime_type: str) -> dict[str, Any]:
    """Extract deterministic facts & dates from plain-text/CSV payloads."""
    if not data:
        return {}
    clean_mime = mime_type.split(";", 1)[0].strip().lower()
    if not clean_mime.startswith("text/"):
        return {}
    try:
        text = data[:32768].decode("utf-8", errors="ignore")
    except Exception:
        return {}

    facts: dict[str, str | int | float | bool] = {}
    issue_date: str | None = None
    expiry_date: str | None = None
    issuer = ""

    for line in text.splitlines()[:120]:
        m = _KV_LINE_RE.match(line)
        if not m:
            continue
        raw_k, raw_v = m.group(1).strip(), m.group(2).strip()
        norm_k = re.sub(r"[\s/-]+", "_", raw_k.lower()).strip("_")[:60]
        if not norm_k or not raw_v:
            continue
        if norm_k in {"issuer", "issued_by", "authority", "provider", "insurer"}:
            issuer = raw_v[:160]
        elif norm_k in {"expiry", "expiry_date", "valid_until", "valid_thru", "expires_on"}:
            expiry_date = normalize_iso_date(raw_v) or expiry_date
        elif norm_k in {"issue_date", "issued_on", "date_of_issue"}:
            issue_date = normalize_iso_date(raw_v) or issue_date
        else:
            facts[norm_k] = raw_v[:300]

    pan_m = _PAN_RE.search(text)
    if pan_m and "pan_number" not in facts:
        facts["pan_number"] = pan_m.group(1)

    ni_m = _UK_NI_RE.search(text)
    if ni_m and "ni_number" not in facts:
        facts["ni_number"] = re.sub(r"\s+", "", ni_m.group(1))

    if not expiry_date:
        for line in text.splitlines():
            if any(w in line.lower() for w in ("expir", "valid until", "valid thru", "renewal")):
                dm = _ISO_DATE_RE.search(line)
                if dm:
                    expiry_date = dm.group(0)
                    break

    preview_lines = [ln.strip() for ln in text.splitlines() if ln.strip()][:6]
    summary = "\n".join(preview_lines)[:1000]
    return {
        "issuer": issuer,
        "issue_date": issue_date,
        "expiry_date": expiry_date,
        "facts": sanitize_facts(facts),
        "summary": summary,
    }


def _strip_json_fences(raw_text: str) -> str:
    txt = raw_text.strip()
    if txt.startswith("```"):
        txt = re.sub(r"^```(?:json)?\s*", "", txt)
        txt = re.sub(r"\s*```$", "", txt)
    return txt.strip()


def _call_gemini_extract(
    *,
    data: bytes,
    mime_type: str,
    filename: str,
    source_path: str,
    api_key: str,
    model: str,
) -> dict[str, Any]:
    """Call Gemini REST generateContent with inline base64 document payload."""
    clean_mime = mime_type.split(";", 1)[0].strip().lower()
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    prompt = (
        "Extract structured personal/family document metadata as strict JSON only. "
        f"Filename: {filename}. Source path hint: {source_path or 'none'}.\n"
        f"Allowed owners (prefer exact match if applicable): {', '.join(OWNER_PRESETS)}.\n"
        f"Allowed categories: {', '.join(CATEGORY_PRESETS)}.\n"
        "Return a JSON object with keys:\n"
        "- title (string, concise document title)\n"
        "- owner (string)\n"
        "- category (string from allowed categories)\n"
        "- tax_year (string like 'FY 2024-25', '2026-27', or 'Evergreen')\n"
        "- issuer (string, issuing authority/bank/insurer/employer)\n"
        "- issue_date (YYYY-MM-DD or null)\n"
        "- expiry_date (YYYY-MM-DD or null)\n"
        "- packets (array of short collection names like 'ITR 2024-25', 'ILR 2028 Pack')\n"
        "- facts (flat key-value object of snake_case keys to string/number/bool values: "
        "passport_number, pan_number, policy_number, visa_expiry, ni_number, biomarkers, "
        "registration_number, account_number, etc.)\n"
        "- summary (concise Markdown summary of key details, <= 800 chars)\n"
        "- search_keywords (array of 5-12 lowercase synonyms/aliases like papa, mom, sonet, e65)"
    )

    parts: list[dict[str, Any]] = [{"text": prompt}]
    if clean_mime.startswith("text/"):
        parts.append({"text": data[:32768].decode("utf-8", errors="ignore")})
    else:
        parts.append(
            {
                "inline_data": {
                    "mime_type": clean_mime,
                    "data": base64.b64encode(data).decode("ascii"),
                }
            }
        )

    body = {
        "contents": [{"parts": parts}],
        "generationConfig": {
            "temperature": 0.1,
            "responseMimeType": "application/json",
        },
    }

    resp = httpx.post(
        url,
        headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
        json=body,
        timeout=GEMINI_TIMEOUT_SECONDS,
    )
    resp.raise_for_status()
    payload = resp.json()
    candidates = payload.get("candidates") or []
    if not candidates:
        raise ValueError("Gemini returned no candidates")
    cand_parts = candidates[0].get("content", {}).get("parts") or []
    raw_text = "".join(str(p.get("text") or "") for p in cand_parts)
    parsed = json.loads(_strip_json_fences(raw_text))
    if not isinstance(parsed, dict):
        raise ValueError("Gemini extraction response was not a JSON object")
    return parsed


def extract_document_metadata(
    *,
    data: bytes | None,
    filename: str,
    mime_type: str,
    source_path: str = "",
    gemini_api_key: str = "",
    gemini_model: str = "gemini-2.5-flash",
) -> dict[str, Any]:
    """Run Gemini vision/OCR extraction when configured, with deterministic heuristic fallback."""
    draft = infer_facets_from_path(filename, source_path=source_path)
    text_hints = _extract_text_heuristics(data, mime_type)

    result: dict[str, Any] = {
        "title": draft["title"],
        "owner": draft["owner"],
        "category": draft["category"],
        "tax_year": draft["tax_year"],
        "issuer": str(text_hints.get("issuer") or ""),
        "issue_date": text_hints.get("issue_date"),
        "expiry_date": text_hints.get("expiry_date"),
        "packets": list(draft["packets"]),
        "facts": dict(text_hints.get("facts") or {}),
        "summary": str(text_hints.get("summary") or ""),
        "search_keywords": list(draft["search_keywords"]),
        "extraction_status": "extracted",
        "extraction_provider": "heuristic",
        "extraction_error": "",
    }

    clean_mime = mime_type.split(";", 1)[0].strip().lower()
    can_call_gemini = (
        bool(gemini_api_key.strip())
        and data is not None
        and 0 < len(data) <= GEMINI_MAX_INLINE_BYTES
        and (
            clean_mime in GEMINI_SUPPORTED_EXACT_MIMES
            or clean_mime.startswith(GEMINI_SUPPORTED_MIME_PREFIXES)
        )
    )
    if not can_call_gemini:
        return result

    try:
        ai = _call_gemini_extract(
            data=data,  # type: ignore[arg-type]
            mime_type=clean_mime,
            filename=filename,
            source_path=source_path,
            api_key=gemini_api_key.strip(),
            model=gemini_model.strip() or "gemini-2.5-flash",
        )
        if isinstance(ai.get("title"), str) and ai["title"].strip():
            result["title"] = ai["title"].strip()[:240]
        if isinstance(ai.get("owner"), str) and ai["owner"].strip():
            result["owner"] = ai["owner"].strip()[:80]
        if isinstance(ai.get("category"), str) and ai["category"].strip():
            result["category"] = normalize_category(ai["category"])
        if isinstance(ai.get("tax_year"), str) and ai["tax_year"].strip():
            result["tax_year"] = ai["tax_year"].strip()[:40]
        if isinstance(ai.get("issuer"), str) and ai["issuer"].strip():
            result["issuer"] = ai["issuer"].strip()[:160]
        parsed_issue = normalize_iso_date(ai.get("issue_date"))
        if parsed_issue:
            result["issue_date"] = parsed_issue
        parsed_expiry = normalize_iso_date(ai.get("expiry_date"))
        if parsed_expiry:
            result["expiry_date"] = parsed_expiry
        if isinstance(ai.get("packets"), list):
            result["packets"] = clean_str_list(
                [*result["packets"], *[str(p) for p in ai["packets"]]],
                limit=20,
                lower=False,
            )
        if isinstance(ai.get("facts"), dict):
            merged_facts = {**result["facts"], **sanitize_facts(ai["facts"])}
            result["facts"] = dict(list(merged_facts.items())[:60])
        if isinstance(ai.get("summary"), str) and ai["summary"].strip():
            result["summary"] = ai["summary"].strip()[:16000]
        if isinstance(ai.get("search_keywords"), list):
            result["search_keywords"] = clean_str_list(
                [*result["search_keywords"], *[str(k) for k in ai["search_keywords"]]],
                limit=32,
                lower=True,
            )
        result["extraction_status"] = "extracted"
        result["extraction_provider"] = "gemini"
        return result
    except Exception as exc:
        logger.warning(
            "Gemini extraction failed for %s (%s); keeping heuristic draft", filename, exc
        )
        result["extraction_status"] = "failed"
        result["extraction_provider"] = "heuristic"
        result["extraction_error"] = str(exc)[:300]
        return result
