import re

from services.registry.adapter_matcher import _infer_service_type


_MAN_RE = re.compile(
    r"\b(must|required|shall|mandatory|compulsory)\b",
    re.IGNORECASE,
)
_OPT_RE = re.compile(
    r"\b(optional|not\s+required|if\s+applicable|not\s+mandatory|may\s+be\s+omitted)\b",
    re.IGNORECASE,
)

_SERVICE_HINTS: dict[str, list[str]] = {
    "auth": ["login", "register", "authentication", "jwt", "session"],
    "kyc": ["kyc", "know your customer", "identity verification"],
    "bureau": ["bureau", "experian", "cibil", "credit score"],
    "payment": ["payment", "gateway", "upi", "pg"],
    "fraud": ["fraud", "risk", "aml"],
    "gst": ["gst", "tax"],
    "banking": ["bank statement", "account aggregator", "open banking"],
    "notification": ["notification", "sms", "email", "alert", "notify"],
    "inventory": ["inventory", "stock", "sku", "warehouse"],
    "scheduling": ["scheduling", "appointment", "booking", "calendar"],
}


def _intent_from_line(line: str) -> str | None:
    if _MAN_RE.search(line):
        return "mandatory"
    if _OPT_RE.search(line):
        return "optional"
    return None


def classify_intents(parsed: dict, raw_text: str | None = None) -> dict:
    services = parsed.get("services", [])
    text = raw_text or ""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    lowered_full = text.lower()

    for service in services:
        stype = str(service.get("service_type", "")).lower()
        if not stype or stype == "generic":
            stype = _infer_service_type(f"{service.get('name', '')} {service.get('description', '')}")
        hints = _SERVICE_HINTS.get(stype, [stype, str(service.get("name", "")).lower()])
        relevant = [
            ln for ln in lines if any(h in ln.lower() for h in hints if h)
        ]
        line_intents = [_intent_from_line(ln) for ln in relevant]
        line_intents = [i for i in line_intents if i]

        if "mandatory" in line_intents:
            service["intent"] = "mandatory"
            continue
        if "optional" in line_intents:
            service["intent"] = "optional"
            continue

        # Document-level proximity: mandatory/optional near any service hint
        service_pat = "|".join(re.escape(h) for h in hints if h)
        if service_pat:
            man_near = bool(
                re.search(rf"(must|required|shall|mandatory|compulsory).{{0,120}}({service_pat})", lowered_full)
                or re.search(rf"({service_pat}).{{0,120}}(must|required|shall|mandatory|compulsory)", lowered_full)
            )
            opt_near = bool(
                re.search(
                    rf"(optional|not\s+required|if\s+applicable|not\s+mandatory|may\s+be\s+omitted).{{0,120}}({service_pat})",
                    lowered_full,
                )
                or re.search(
                    rf"({service_pat}).{{0,120}}(optional|not\s+required|if\s+applicable|not\s+mandatory|may\s+be\s+omitted)",
                    lowered_full,
                )
            )
            if man_near:
                service["intent"] = "mandatory"
                continue
            if opt_near:
                service["intent"] = "optional"
                continue

        if service.get("intent") in {"mandatory", "conditional", "optional"}:
            continue

        name = str(service.get("name", "")).lower()
        ctx = f"{name} {service.get('description', '')} {service.get('context', '')}".lower()
        if "must" in ctx or "required" in ctx or "mandatory" in ctx or "shall" in ctx:
            service["intent"] = "mandatory"
        elif "if" in ctx or "conditional" in ctx:
            service["intent"] = "conditional"
        elif "optional" in ctx or "may" in ctx:
            service["intent"] = "optional"
        else:
            service["intent"] = service.get("intent") or "optional"

    return parsed
