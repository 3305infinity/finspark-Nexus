from rapidfuzz import fuzz

# Human-readable labels for configs and UI (not raw enum shouts).
SERVICE_DISPLAY_NAME: dict[str, str] = {
    "auth": "Authentication",
    "kyc": "KYC",
    "bureau": "Credit Bureau",
    "fraud": "Fraud",
    "payment": "Payment",
    "gst": "GST",
    "banking": "Open Banking",
    "notification": "Notification",
    "inventory": "Inventory",
    "scheduling": "Scheduling",
    "pan": "PAN Verification",
}

# Tie-break when first-seen position is identical / unknown.
_SERVICE_TYPE_ORDER: tuple[str, ...] = (
    "auth",
    "kyc",
    "pan",
    "bureau",
    "payment",
    "fraud",
    "gst",
    "banking",
    "inventory",
    "scheduling",
    "notification",
)

# First matching keyword wins document order (left-to-right in text).
_ORDER_KEYWORDS: dict[str, tuple[str, ...]] = {
    "auth": ("login", "register", "sign in", "authentication", "jwt", "session"),
    "kyc": ("kyc", "know your customer", "identity verification", "verify identity"),
    "bureau": ("bureau", "experian", "cibil", "credit score", "credit bureau"),
    "fraud": ("fraud", "risk", "aml", "perfios"),
    "payment": ("payment", "gateway", "upi", "razorpay"),
    "gst": ("gst", "tax"),
    "banking": ("bank statement", "account aggregator", "open banking"),
    "notification": ("notification", "sms", "email alert", "notify"),
    "inventory": ("inventory", "stock", "sku", "warehouse"),
    "scheduling": ("scheduling", "appointment", "booking", "calendar"),
    "pan": ("pan", "permanent account"),
}


def service_display_label(service_type: str) -> str:
    return SERVICE_DISPLAY_NAME.get(service_type, service_type.replace("_", " ").title())


def enrich_service_labels(parsed: dict) -> dict:
    for svc in (parsed or {}).get("services", []):
        st = svc.get("service_type") or _infer_service_type(str(svc.get("name", "")))
        if st != "generic":
            svc["service_type"] = st
            svc["display_name"] = service_display_label(st)
    return parsed


def ordered_service_types(parsed_json: dict, raw_text: str | None = None) -> list[str]:
    """Document order: earliest mention in raw_text; then tie-break dependency order."""
    req = required_service_types(parsed_json)
    if not req:
        return []
    text = (raw_text or "").lower()
    scored: list[tuple[int, int, str]] = []
    for st in req:
        words = _ORDER_KEYWORDS.get(st, (st,))
        pos = min((text.find(w) for w in words if w in text), default=-1)
        tie = _SERVICE_TYPE_ORDER.index(st) if st in _SERVICE_TYPE_ORDER else 99
        scored.append((pos if pos >= 0 else 10**9, tie, st))
    scored.sort(key=lambda x: (x[0], x[1]))
    return [t for *_, t in scored]


def _infer_service_type(text: str) -> str:
    t = (text or "").lower()
    if any(k in t for k in ["login", "register", "sign in", "sign up", "authentication", "jwt", "oauth", "session token"]):
        return "auth"
    if any(k in t for k in ["notification", "notify user", "sms gateway", "push notification", "email alert"]):
        return "notification"
    if any(k in t for k in ["inventory", "stock level", "sku", "warehouse"]):
        return "inventory"
    if any(k in t for k in ["scheduling", "appointment", "booking", "calendar", "time slot"]):
        return "scheduling"
    if any(k in t for k in ["kyc", "know your customer", "idfy", "karza", "identity verification"]):
        return "kyc"
    if any(k in t for k in ["pan", "permanent account"]):
        return "pan"
    if any(k in t for k in ["bureau", "experian", "cibil", "credit"]):
        return "bureau"
    if any(k in t for k in ["payment", "gateway", "upi", "razorpay"]):
        return "payment"
    if any(k in t for k in ["fraud", "risk", "aml", "perfios"]):
        return "fraud"
    if any(k in t for k in ["gst", "tax"]):
        return "gst"
    if any(k in t for k in ["openbanking", "open banking", "bank statement", "setu"]):
        return "banking"
    return "generic"


def infer_adapter_type(adapter) -> str:
    return _infer_service_type(f"{adapter.adapter_id} {adapter.name} {adapter.service_category} {adapter.description}")


def required_service_types(parsed_json: dict) -> set[str]:
    types = set()
    for svc in (parsed_json or {}).get("services", []):
        stype = svc.get("service_type") or _infer_service_type(svc.get("name", ""))
        if stype != "generic":
            types.add(stype)
    return types


def match_adapters(extracted_services: list, adapters: list) -> list:
    matches = []
    requested_types = set()
    for svc in extracted_services:
        sname = svc.get("name", "")
        stype = svc.get("service_type") or _infer_service_type(sname)
        if stype != "generic":
            requested_types.add(stype)

    for svc in extracted_services:
        sname = svc.get("name", "")
        stype = svc.get("service_type") or _infer_service_type(sname)
        if stype == "generic":
            continue
        relevant = [ad for ad in adapters if infer_adapter_type(ad) == stype]
        scored = []
        for ad in relevant:
            score = fuzz.token_set_ratio(sname, f"{ad.name} {ad.description}") / 100.0
            scored.append(
                {
                    "adapter_id": ad.adapter_id,
                    "name": ad.name,
                    "service_type": stype,
                    "confidence": round(score, 2),
                    "versions": ad.supported_versions,
                    "deprecated_versions": ad.deprecated_versions,
                }
            )
        scored.sort(key=lambda x: x["confidence"], reverse=True)
        top = scored[:3]
        matches.append({"service": sname, "service_type": stype, "top_matches": top, "unmatched": len(top) == 0})
    return matches
