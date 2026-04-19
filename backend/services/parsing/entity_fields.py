"""
Deterministic extraction of business entities and data fields from BRD-style text.

Maps nouns / labeled requirements → canonical field names (mostly snake_case).
Complements keyword PAN/Name/DOB detection and LLM extraction.
"""
from __future__ import annotations

import re
from collections import OrderedDict
from typing import Iterable

# service_type → phrases that indicate the capability (lowercase matching)
SERVICE_KEYWORD_MAP: dict[str, list[str]] = {
    "auth": [
        "login",
        "log in",
        "sign in",
        "signin",
        "register",
        "registration",
        "sign up",
        "signup",
        "authentication",
        "authenticate",
        "jwt",
        "session",
        "bearer token",
        "oauth",
        "user account",
        "credential",
    ],
    "kyc": [
        "kyc",
        "kyc verification",
        "know your customer",
        "identity verification",
        "verify identity",
        "verify patient identity",
        "id verification",
        "document verification",
    ],
    "bureau": ["bureau", "experian", "cibil", "credit score", "credit bureau", "credit check"],
    "payment": ["payment", "gateway", "upi", "pg", "razorpay", "checkout", "pay ", "txn", "transaction"],
    "fraud": ["fraud", "risk", "aml", "perfios", "suspicious"],
    "gst": ["gst", "gstin", "tax"],
    "banking": ["bank statement", "account aggregator", "open banking", "statement fetch"],
    "notification": [
        "notification",
        "notify",
        "sms",
        "email alert",
        "push notification",
        "messaging",
        "alert user",
    ],
    "inventory": [
        "inventory",
        "stock",
        "sku",
        "warehouse",
        "catalog",
        "product availability",
    ],
    "scheduling": [
        "scheduling",
        "schedule",
        "appointment",
        "booking",
        "calendar",
        "slot",
        "reservation",
    ],
    "pan": ["pan", "permanent account"],
}

# Default topological preference (refined by build_workflow_dag).
SERVICE_DEPENDENCY_ORDER: tuple[str, ...] = (
    "auth",
    "kyc",
    "pan",
    "bureau",
    "inventory",
    "scheduling",
    "payment",
    "fraud",
    "gst",
    "banking",
    "notification",
)

# service_type → preferred auth for integrations (when BRD does not specify)
SERVICE_DEFAULT_AUTH: dict[str, str] = {
    "auth": "oauth2",
    "kyc": "oauth2",
    "bureau": "oauth2",
    "payment": "api_key",
    "fraud": "oauth2",
    "gst": "oauth2",
    "banking": "oauth2",
    "notification": "api_key",
    "inventory": "api_key",
    "scheduling": "oauth2",
    "pan": "oauth2",
}

# Meaningful REST paths (not single-segment placeholders)
SERVICE_ENDPOINT_SPECS: dict[str, tuple[str, str]] = {
    "auth": ("POST", "/v1/auth/sessions"),
    "kyc": ("POST", "/v1/identity/verify"),
    "bureau": ("POST", "/v1/bureau/inquiries"),
    "payment": ("POST", "/v1/payments/process"),
    "fraud": ("POST", "/v1/fraud/analyze"),
    "gst": ("POST", "/v1/compliance/gst/lookup"),
    "banking": ("POST", "/v1/open-banking/statements"),
    "notification": ("POST", "/v1/notifications/dispatch"),
    "inventory": ("POST", "/v1/inventory/reservations"),
    "scheduling": ("POST", "/v1/appointments/book"),
    "pan": ("POST", "/v1/identity/pan/verify"),
}

# Per-service outputs (orchestration / UI — not one global blob for every service).
SERVICE_OUTPUT_FIELDS: dict[str, list[str]] = {
    "auth": ["session_token"],
    "kyc": ["verification_status", "kyc_reference_id"],
    "pan": ["verification_status"],
    "bureau": ["credit_score"],
    "payment": ["payment_id", "transaction_id"],
    "fraud": ["risk_score", "fraud_decision"],
    "gst": ["gstin_status"],
    "banking": ["statement_reference_id"],
    "notification": ["delivery_status"],
    "inventory": ["reservation_token", "stock_available"],
    "scheduling": ["appointment_id", "slot_confirmation"],
}

# Typical outputs per service (union used for document-level output_fields hint)
SERVICE_TYPICAL_OUTPUTS: dict[str, list[str]] = {k: list(v) for k, v in SERVICE_OUTPUT_FIELDS.items()}

# BRD narrative entities → canonical inputs (deterministic; avoids requiring field tokens in prose).
ENTITY_SCHEMA: dict[str, list[str]] = {
    "USER": ["user_id", "email"],
    "PAYMENT": ["customer_id", "amount"],
    "TRANSACTION": ["transaction_id"],
    "MESSAGE": ["message_id"],
}

_ENTITY_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "USER",
        re.compile(
            r"\b(users?|user\s+accounts?|login|log\s*in|sign\s*in|signin|sign\s*up|signup|register|registration|"
            r"authentication|authenticate|credential|jwt|session|oauth)\b",
            re.I,
        ),
    ),
    (
        "PAYMENT",
        re.compile(
            r"\bpayments?\b|\bpayable\b|\bcharge\b|\bcheckout\b|\bbilling\b|\bpaying\b|\bgateway\b|\bpg\b|\bupi\b|"
            r"\brazorpay\b|payment\s+required|collect\s+payment",
            re.I,
        ),
    ),
    (
        "TRANSACTION",
        re.compile(r"\btransactions?\b|\btxn\b|\btransfer\b|\bledger\b|transaction\s+id|txn\s*id", re.I),
    ),
    (
        "MESSAGE",
        re.compile(
            r"\bnotifications?\b|\bnotify\b|\bsms\b|\bemail\s+alert\b|\bpush\s+notifications?\b|\bmessaging\b|\balerts?\b",
            re.I,
        ),
    ),
]


def detect_entities(raw_text: str) -> list[str]:
    """Detect high-level BRD entities from prose (users login, payment required, …)."""
    if not (raw_text or "").strip():
        return []
    found: OrderedDict[str, None] = OrderedDict()
    for ent, pat in _ENTITY_PATTERNS:
        if pat.search(raw_text):
            found.setdefault(ent, None)
    return list(found.keys())


def expand_entity_schema_fields(entities: Iterable[str]) -> list[str]:
    """Expand detected entities to schema fields, stable order."""
    out: OrderedDict[str, None] = OrderedDict()
    for ent in entities:
        key = str(ent).strip().upper()
        for fld in ENTITY_SCHEMA.get(key, []):
            out.setdefault(fld, None)
    return list(out.keys())


def infer_output_fields_for_service(service_type: str | None) -> list[str]:
    """Outputs produced by a single service type (not the union of all services)."""
    st = str(service_type or "").strip().lower()
    return list(SERVICE_OUTPUT_FIELDS.get(st, []))


def extend_inputs_for_dataflow(service_types: list[str], input_fields: list[str]) -> list[str]:
    """
    Ensure cross-step keys exist when the workflow implies handoff
    (e.g. payment → transaction_id → fraud).
    """
    st = {str(s).strip().lower() for s in (service_types or []) if s and str(s).strip()}
    out: OrderedDict[str, None] = OrderedDict()
    for f in input_fields or []:
        s = str(f).strip()
        if s:
            out.setdefault(s, None)
    if "payment" in st and "fraud" in st:
        out.setdefault("transaction_id", None)
    if "scheduling" in st and "notification" in st:
        out.setdefault("appointment_id", None)
    return list(out.keys())


# (regex, canonical_field_name) — order defines priority for display
_FIELD_RULES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\buser\s*id\b|user_id", re.I), "user_id"),
    (re.compile(r"\bcustomer\s*id\b|customer_id|client\s*id\b", re.I), "customer_id"),
    (re.compile(r"\baccount\s*id\b|account_id", re.I), "account_id"),
    (re.compile(r"\border\s*id\b|order_id|order\s+number", re.I), "order_id"),
    (re.compile(r"\btransaction\s*id\b|transaction_id|txn\s*id\b|txn_id", re.I), "transaction_id"),
    (re.compile(r"\bcertificate\s*id\b|certificate_id|cert\s*id\b", re.I), "certificate_id"),
    (re.compile(r"\bamount\b|\btransaction\s+amount\b", re.I), "amount"),
    (re.compile(r"\bcurrency\b", re.I), "currency"),
    (re.compile(r"\bemail\b|e-mail", re.I), "email"),
    (re.compile(r"\bmobile\b|\bphone\b|contact\s+number", re.I), "phone_number"),
    (re.compile(r"\baddress\b|mailing\s+address", re.I), "address"),
    (re.compile(r"\bpin\s*code\b|postal\s+code|zip\s+code", re.I), "pin_code"),
    (re.compile(r"\bid\s+number\b|id_number|national\s+id", re.I), "id_number"),
    (re.compile(r"\bpassport\b", re.I), "passport_number"),
    (re.compile(r"\baadhaar\b|aadhar", re.I), "aadhaar_number"),
    (re.compile(r"\bgstin\b", re.I), "gstin"),
    (re.compile(r"\bcard\s+number\b|card_number", re.I), "card_number"),
    (re.compile(r"\baccount\s+number\b|account_number", re.I), "account_number"),
    (re.compile(r"\bquantity\b|\bqty\b", re.I), "quantity"),
    (re.compile(r"\bsku\b|stock\s+keeping\s+unit", re.I), "sku"),
    (re.compile(r"\bstock\b|\binventory\s+level\b", re.I), "stock_level"),
    (re.compile(r"\bappointment\s*id\b|appointment_id", re.I), "appointment_id"),
    (re.compile(r"\bslot\b|\btime\s+slot\b", re.I), "slot_time"),
    (re.compile(r"\bpatient\s+id\b|patient_id", re.I), "patient_id"),
    (re.compile(r"\bmember\s+id\b|member_id", re.I), "member_id"),
]


def infer_default_auth_for_service(service_type: str | None, brd_auth: str | None) -> str | None:
    """Prefer explicit BRD/auth detection; else use integration-style defaults per service."""
    if brd_auth and str(brd_auth).strip().lower() not in {"", "null", "none"}:
        return str(brd_auth).strip().lower()
    st = str(service_type or "").lower()
    return SERVICE_DEFAULT_AUTH.get(st)


def extract_entity_input_fields(raw_text: str) -> list[str]:
    """Return deduplicated canonical field names found in the document."""
    if not (raw_text or "").strip():
        return []
    text = raw_text
    lowered = text.lower()
    found: OrderedDict[str, None] = OrderedDict()
    for rx, name in _FIELD_RULES:
        if rx.search(text):
            found[name] = None
    # Labeled key:value lines (BRD tables)
    for line in text.splitlines():
        if ":" not in line or len(line.split(":")[0]) > 50:
            continue
        key = line.split(":")[0].strip().lower().replace(" ", "_")
        key_map = {
            "user_id": "user_id",
            "customer_id": "customer_id",
            "transaction_id": "transaction_id",
            "order_id": "order_id",
            "appointment_id": "appointment_id",
            "certificate_id": "certificate_id",
            "amount": "amount",
            "email": "email",
            "phone": "phone_number",
            "mobile": "phone_number",
            "dob": "date_of_birth",
            "date_of_birth": "date_of_birth",
            "name": "name",
            "full_name": "name",
            "patient_name": "name",
            "id_number": "id_number",
        }
        if key in key_map:
            found[key_map[key]] = None
    # Context keywords → implied IDs (critical for fraud / inventory / scheduling)
    if re.search(r"\border\b|\borders\b|\bcheckout\b|\bcart\b", lowered):
        found.setdefault("order_id", None)
    if re.search(r"\btransaction\b|\btxn\b|\btransfer\b|\bpayment\s+ref", lowered):
        found.setdefault("transaction_id", None)
    if re.search(r"\bappointment\b|\bbooking\b|\bschedule\b", lowered):
        found.setdefault("appointment_id", None)
    if re.search(r"\bcertificate\b|\bcertification\b|\blicense\b", lowered):
        found.setdefault("certificate_id", None)
    if re.search(r"\b(register|login|sign\s*in|sign\s*up)\b", lowered):
        if "email" in lowered or re.search(r"\b@\b", text):
            found.setdefault("email", None)
        found.setdefault("user_id", None)
    if re.search(r"\b(verify\s+identity|kyc|patient\s+identity)\b", lowered):
        for f in ("name", "date_of_birth", "id_number"):
            found.setdefault(f, None)
    if re.search(r"\bpayment\b|\bcharge\b|\bpay\b", lowered):
        found.setdefault("amount", None)
        found.setdefault("customer_id", None)
        found.setdefault("transaction_id", None)
    if re.search(r"\bfraud\b|\brisk\b|\baml\b", lowered):
        found.setdefault("transaction_id", None)
        found.setdefault("order_id", None)
    if re.search(r"\binventory\b|\bstock\b|\bsku\b", lowered):
        found.setdefault("sku", None)
        found.setdefault("order_id", None)
    if re.search(r"\bnotify\b|\bnotification\b|\bsms\b", lowered):
        found.setdefault("email", None)
        found.setdefault("phone_number", None)
        found.setdefault("order_id", None)
    return list(found.keys())


def infer_output_fields(service_types: list[str]) -> list[str]:
    """Union of per-service outputs (document-level hint); use infer_output_fields_for_service per node."""
    out: OrderedDict[str, None] = OrderedDict()
    st_set = {str(s).lower() for s in (service_types or []) if s}
    for st in sorted(st_set):
        for fld in SERVICE_TYPICAL_OUTPUTS.get(st, []):
            out.setdefault(fld, None)
    if not out:
        out.setdefault("status", None)
    return list(out.keys())


def infer_data_flow_hints(service_types: list[str]) -> list[dict]:
    """
    Cross-service data propagation hints (orchestration narrative).
    Downstream may map source output names to target input names in the UI.
    """
    st = {str(x).lower() for x in service_types}
    flows: list[dict] = []
    if "payment" in st and "fraud" in st:
        flows.append(
            {
                "from_service": "payment",
                "output_field": "transaction_id",
                "to_service": "fraud",
                "input_field": "transaction_id",
                "note": "Fraud analysis typically requires the payment/ledger transaction id.",
            }
        )
        flows.append(
            {
                "from_service": "payment",
                "output_field": "payment_id",
                "to_service": "fraud",
                "input_field": "customer_id",
                "note": "Optional linkage when correlation uses merchant payment id.",
            }
        )
    if "payment" in st and "notification" in st:
        flows.append(
            {
                "from_service": "payment",
                "output_field": "transaction_id",
                "to_service": "notification",
                "input_field": "order_id",
                "note": "Notify using transaction/order reference from payment step.",
            }
        )
    if "scheduling" in st and "notification" in st:
        flows.append(
            {
                "from_service": "scheduling",
                "output_field": "appointment_id",
                "to_service": "notification",
                "input_field": "appointment_id",
                "note": "Confirmation messages reference the booked appointment.",
            }
        )
    if "inventory" in st and "payment" in st:
        flows.append(
            {
                "from_service": "inventory",
                "output_field": "reservation_token",
                "to_service": "payment",
                "input_field": "order_id",
                "note": "E‑commerce: reserve stock before charging payment.",
            }
        )
    return flows


def _first_pos_in_text(st: str, text_l: str) -> int:
    words = SERVICE_KEYWORD_MAP.get(st, [st])
    positions = [text_l.find(w) for w in words if w in text_l]
    return min(positions) if positions else 10**9


def refine_order_contextual(unique_types: list[str], raw_text: str) -> list[str]:
    """
    Context-aware ordering: inventory before payment when both appear (e‑commerce),
    fraud after payment, notification last.
    """
    text_l = (raw_text or "").lower()
    types_set = set(unique_types)
    dep_rank = {t: i for i, t in enumerate(SERVICE_DEPENDENCY_ORDER)}

    def sort_key(st: str) -> tuple[int, int, int]:
        tier = 0
        if st == "notification":
            tier = 2
        elif st == "fraud" and "payment" in types_set:
            tier = 1
        pos = _first_pos_in_text(st, text_l)
        return (tier, dep_rank.get(st, 50), pos)

    ordered = sorted(unique_types, key=sort_key)
    # Enforce inventory → payment when both exist
    if "inventory" in types_set and "payment" in types_set:
        li, pi = ordered.index("inventory"), ordered.index("payment")
        if li > pi:
            ordered.remove("inventory")
            ordered.insert(pi, "inventory")
    # Enforce payment → fraud
    if "payment" in types_set and "fraud" in types_set:
        pi, fi = ordered.index("payment"), ordered.index("fraud")
        if pi > fi:
            ordered.remove("payment")
            ordered.insert(fi, "payment")
    # Notification last (only if present)
    if "notification" in types_set:
        ordered = [x for x in ordered if x != "notification"]
        ordered.append("notification")
    return ordered


def order_service_types_by_dependency(service_types: list[str], raw_text: str) -> list[str]:
    """Backward-compatible linear order (uses contextual refinement)."""
    unique: list[str] = []
    seen: set[str] = set()
    for st in service_types:
        s = str(st).lower()
        if s and s not in seen:
            seen.add(s)
            unique.append(s)
    return refine_order_contextual(unique, raw_text)


def build_workflow_dag(service_types: list[str], raw_text: str) -> dict:
    """
    Build a DAG: nodes = services, edges = sequencing and data dependencies.
    """
    unique: list[str] = []
    seen: set[str] = set()
    for st in service_types:
        s = str(st).lower()
        if s and s not in seen:
            seen.add(s)
            unique.append(s)
    ordered = refine_order_contextual(unique, raw_text)
    nodes = [{"id": st, "label": st.replace("_", " ").title()} for st in ordered]
    edges: list[dict] = []
    for i in range(len(ordered) - 1):
        a, b = ordered[i], ordered[i + 1]
        kind = "sequential"
        if a == "inventory" and b == "payment":
            kind = "inventory_before_payment"
        elif a == "payment" and b == "fraud":
            kind = "fraud_after_payment"
        elif b == "notification":
            kind = "terminal_notify"
        edges.append({"from": a, "to": b, "kind": kind})
    if "payment" in ordered and "fraud" in ordered:
        pi, fi = ordered.index("payment"), ordered.index("fraud")
        if fi > pi + 1:
            edges.append({"from": "payment", "to": "fraud", "kind": "data_dependency", "parallel_ok": True})
    return {
        "nodes": nodes,
        "edges": edges,
        "ordered_steps": ordered,
        "data_flow_hints": infer_data_flow_hints(ordered),
    }


def pseudo_endpoint_for_service(service_type: str) -> dict:
    """REST method + meaningful path when the BRD does not list HTTP routes."""
    st = str(service_type).lower()
    method, path = SERVICE_ENDPOINT_SPECS.get(st, ("POST", f"/v1/{st.replace('_', '-')}/execute"))
    return {"method": method, "path": path, "service_type": st, "inferred": True, "style": "resource_oriented"}
