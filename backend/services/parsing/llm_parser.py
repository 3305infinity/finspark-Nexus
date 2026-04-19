import re
from collections import defaultdict
import json

import httpx

from core.config import settings
from services.parsing.entity_fields import (
    SERVICE_KEYWORD_MAP,
    build_workflow_dag,
    detect_entities,
    expand_entity_schema_fields,
    extract_entity_input_fields,
    infer_data_flow_hints,
    infer_default_auth_for_service,
    infer_output_fields,
    order_service_types_by_dependency,
    pseudo_endpoint_for_service,
)
from services.registry.adapter_matcher import service_display_label


def _detect_auth(text: str) -> str | None:
    t = (text or "").lower()
    if any(k in t for k in ["oauth2", "oauth 2", "bearer token", "client credentials", "authorization: bearer", "oauth"]):
        return "oauth2"
    if any(k in t for k in ["api key", "apikey", "x-api-key", "x_api_key"]):
        return "api_key"
    if any(k in t for k in ["basic auth", "authorization: basic"]):
        return "basic"
    # BRD-style hints (integrations almost always use OAuth2 or API keys)
    if any(k in t for k in ["secure channel", "secure api", "login", "sign in", "authentication", "authenticate", "jwt", "session"]):
        return "oauth2"
    return None


_VERSION_HINT_RE = re.compile(r"\bv\s*(\d+)\b", re.IGNORECASE)


def _detect_version_hint(text: str) -> str | None:
    m = _VERSION_HINT_RE.search(text or "")
    if not m:
        return None
    return f"v{m.group(1)}"


_TIMEOUT_HINT_RE = re.compile(
    r"(?:timeout_ms|timeout milliseconds|timeout)\s*[:=]?\s*(\d{2,7})",
    re.IGNORECASE,
)


def _detect_timeout_ms(text: str) -> int | None:
    m = _TIMEOUT_HINT_RE.search(text or "")
    if not m:
        return None
    try:
        val = int(m.group(1))
    except Exception:
        return None
    return val if val > 0 else None


_RESPONSE_TIME_RE = re.compile(
    r"(?:response\s*time|latency|p95|p99|round[\s-]?trip)\s*(?:<|<=|under|within|of|must\s+be|target|:)?\s*(\d+(?:\.\d+)?)\s*(ms|milliseconds?|s(?:ec)?|seconds?)\b",
    re.IGNORECASE,
)


def _detect_response_time_ms(text: str) -> int | None:
    """Extract SLA from phrases like 'response time < 2 sec' or 'within 500ms'."""
    m = _RESPONSE_TIME_RE.search(text or "")
    if not m:
        return None
    try:
        val = float(m.group(1))
    except Exception:
        return None
    unit = (m.group(2) or "").lower()
    if unit.startswith("m"):
        return int(val) if val > 0 else None
    return int(val * 1000) if val > 0 else None


def _merge_sla_hints(raw_text: str) -> dict:
    hints: dict = {}
    t1 = _detect_timeout_ms(raw_text)
    t2 = _detect_response_time_ms(raw_text)
    ms = max([x for x in (t1, t2) if x is not None], default=None)
    if ms is not None:
        hints["timeout_ms"] = ms
    return hints


def _extract_json_payload(text: str) -> dict | None:
    try:
        return json.loads(text)
    except Exception:
        pass
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        try:
            return json.loads(text[start : end + 1])
        except Exception:
            return None
    return None


def _gemini_parse(raw_text: str) -> dict | None:
    if settings.AI_MODE != "live" or not settings.GEMINI_API_KEY:
        return None
    prompt = (
        "Extract only keywords, never full sentences. "
        "Return strict JSON with keys: services, endpoints, fields, sla. "
        "services entries must be objects with: name, service_type (auth|kyc|bureau|payment|fraud|gst|banking|notification|inventory|scheduling|pan), "
        "intent (mandatory|optional), auth_type (oauth2|api_key|basic|null), version_hint (like v2|null). "
        "Prefer accurate services/endpoints; input_fields in BRDs are often implied by capabilities (login, payment) not column names — leave fields.input_fields sparse or empty if unsure. "
        "fields.output_fields: optional hints only; downstream maps outputs per service_type. "
        "sla: include timeout_ms when response time / latency is stated. "
        "Auth must be detected per service where possible."
    )
    try:
        with httpx.Client(timeout=20) as client:
            res = client.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{settings.GEMINI_MODEL}:generateContent?key={settings.GEMINI_API_KEY}",
                headers={"content-type": "application/json"},
                json={
                    "contents": [{"parts": [{"text": f"{prompt}\n\nTEXT:\n{raw_text[:12000]}"}]}],
                    "generationConfig": {"temperature": 0.1, "maxOutputTokens": 1200},
                },
            )
            res.raise_for_status()
            data = res.json()
            text = data["candidates"][0]["content"]["parts"][0]["text"]
            return _extract_json_payload(text)
    except Exception:
        return None


def parse_services(raw_text: str) -> dict:
    live = _gemini_parse(raw_text)
    if live:
        lines = [l.strip() for l in raw_text.splitlines() if l.strip()]
        all_lower = raw_text.lower()

        live_services = live.get("services") if isinstance(live, dict) else []
        normalized_services: list[dict] = []
        for svc in (live_services or []):
            if not isinstance(svc, dict):
                continue
            raw_auth = svc.get("auth_type", None)
            if raw_auth is None:
                norm_auth = None
            else:
                a = str(raw_auth).strip().lower()
                norm_auth = None if a in {"", "null", "none"} else a
            normalized_services.append(
                {
                    **svc,
                    "auth_type": norm_auth,
                }
            )

        # If LLM didn't find auth per service (kept as null), try again with
        # a per-service section context (no document-level auth fallback).
        for svc in normalized_services:
            if svc.get("auth_type") is not None:
                continue
            stype = str(svc.get("service_type") or "").lower()
            words = SERVICE_KEYWORD_MAP.get(stype)
            if not words:
                continue
            keyword_l = [w.lower() for w in words]
            hits = [i for i, ln in enumerate(lines) if any(w in ln.lower() for w in keyword_l)]
            if not hits:
                continue

            other_types = [t for t in SERVICE_KEYWORD_MAP.keys() if t != stype]
            ctx_idxs: list[int] = []
            for start in hits:
                end = len(lines)
                for j in range(start + 1, len(lines)):
                    ln_j = lines[j].lower()
                    if any(any(w2 in ln_j for w2 in SERVICE_KEYWORD_MAP[ot]) for ot in other_types):
                        end = j
                        break
                ctx_idxs.extend(list(range(start, end)))

            seen: set[int] = set()
            ordered_idxs: list[int] = []
            for i in ctx_idxs:
                if i not in seen:
                    seen.add(i)
                    ordered_idxs.append(i)
            ctx = "\n".join(lines[i] for i in ordered_idxs)[:6000]
            svc["auth_type"] = _detect_auth(ctx)

        # Global auth heuristic: apply document-level auth to services with
        # missing auth_type (only when auth is mentioned at document level).
        global_auth_context = bool(re.search(r"\bauthentication\b|auth method|auth method should", raw_text.lower()))
        doc_global_auth = _detect_auth(raw_text) if global_auth_context else None
        if doc_global_auth:
            for svc in normalized_services:
                if svc.get("auth_type") is None:
                    svc["auth_type"] = doc_global_auth

        if normalized_services:
            live_fields = (live or {}).get("fields") if isinstance(live, dict) else None
            lf = live_fields if isinstance(live_fields, dict) else {}
            entity_in = extract_entity_input_fields(raw_text)
            entity_schema_in = expand_entity_schema_fields(detect_entities(raw_text))
            merged_in = list(dict.fromkeys([*(lf.get("input_fields") or []), *entity_in, *entity_schema_in]))[:60]
            st_list = [str(s.get("service_type") or "") for s in normalized_services if isinstance(s, dict)]
            for svc in normalized_services:
                if isinstance(svc, dict):
                    st = str(svc.get("service_type") or "")
                    svc["auth_type"] = infer_default_auth_for_service(st, svc.get("auth_type"))
            out_ll = lf.get("output_fields") or []
            out_inf = infer_output_fields(st_list) if not out_ll else out_ll
            live_sla = (live or {}).get("sla") if isinstance(live, dict) else {}
            merged_sla = {**(live_sla if isinstance(live_sla, dict) else {}), **_merge_sla_hints(raw_text)}
            ep = list((live or {}).get("endpoints") or []) if isinstance(live, dict) else []
            if not ep:
                ep = [pseudo_endpoint_for_service(s) for s in st_list if s][:12]
            wf_dag = build_workflow_dag(st_list, raw_text)
            return {
                "services": normalized_services[:12],
                "endpoints": ep[:20],
                "fields": {"input_fields": merged_in, "output_fields": out_inf[:30]},
                "sla": merged_sla,
                "workflow_dag": wf_dag,
                "data_flow": infer_data_flow_hints(st_list),
            }
    # Offline parser: extract normalized keywords and service types (not full sentences).
    lowered = raw_text.lower()
    lines = [l.strip() for l in raw_text.splitlines() if l.strip()]
    services: list[dict] = []

    _opt = r"(optional|not\s+required|may\s+be\s+omitted|if\s+applicable|not\s+mandatory)"
    # Include "requires" so sentences like "KYC verification requires ..." become mandatory.
    _man = r"(must|required|requires|shall|mandatory|compulsory)"
    for service_type, words in SERVICE_KEYWORD_MAP.items():
        if any(w in lowered for w in words):
            service_pat = "|".join(re.escape(w) for w in words)
            man_hit = bool(
                re.search(rf"{_man}.{{0,80}}({service_pat})", lowered)
                or re.search(rf"({service_pat}).{{0,80}}{_man}", lowered)
            )
            opt_hit = bool(
                re.search(rf"{_opt}.{{0,80}}({service_pat})", lowered)
                or re.search(rf"({service_pat}).{{0,80}}{_opt}", lowered)
            )
            if man_hit:
                intent = "mandatory"
            elif opt_hit:
                intent = "optional"
            else:
                intent = "optional"
            label = service_display_label(service_type)
            # Service-local context: build a "section" context by taking lines
            # from this service's first hit up to the next different service hit.
            # This is more reliable than a small keyword-only window.
            keyword_l = [w.lower() for w in words]
            hits = [i for i, ln in enumerate(lines) if any(w in ln.lower() for w in keyword_l)]
            if not hits:
                ctx = ""
            else:
                # Pre-compute where other services start so we can stop at boundaries.
                other_types = [t for t in SERVICE_KEYWORD_MAP.keys() if t != service_type]
                ctx_idxs: list[int] = []
                for start in hits:
                    # Find next line index where any other service keyword appears.
                    end = len(lines)
                    for j in range(start + 1, len(lines)):
                        ln_j = lines[j].lower()
                        if any(any(w.lower() in ln_j for w in SERVICE_KEYWORD_MAP[ot]) for ot in other_types):
                            end = j
                            break
                    ctx_idxs.extend(list(range(start, end)))

                # Preserve order while de-duplicating.
                seen: set[int] = set()
                ordered_idxs: list[int] = []
                for i in ctx_idxs:
                    if i not in seen:
                        seen.add(i)
                        ordered_idxs.append(i)
                ctx = "\n".join(lines[i] for i in ordered_idxs)[:6000]
            ctx_auth = _detect_auth(ctx)
            svc_auth = infer_default_auth_for_service(service_type, ctx_auth)
            svc_version_hint = _detect_version_hint(ctx)
            services.append(
                {
                    "name": label,
                    "service_type": service_type,
                    "display_name": label,
                    "confidence": 0.9,
                    "intent": intent,
                    "auth_type": svc_auth,
                    "version_hint": svc_version_hint,
                }
            )

    # Endpoint extraction: method + path. We also try to assign a service
    # based on which service keyword alias appears on the same line.
    endpoint_pattern = re.compile(r"\b(GET|POST|PUT|DELETE)\b\s*[:\-]?\s*(/[\w\-/\.?]+)", re.IGNORECASE)
    endpoints: list[dict] = []
    for ln in lines:
        m = endpoint_pattern.search(ln)
        if not m:
            continue
        method = m.group(1).upper()
        path = m.group(2)
        stype: str | None = None
        for candidate_type, words in SERVICE_KEYWORD_MAP.items():
            if any(w.lower() in ln.lower() for w in words):
                stype = candidate_type
                break
        endpoints.append(
            {
                "method": method,
                "path": path,
                "service_type": stype,
                "service": service_display_label(stype) if stype else None,
            }
        )
    fields = defaultdict(list)
    # PAN evidence: keyword OR actual PAN format.
    if re.search(r"\bpan\b|permanent\s+account(?:\s+number)?", raw_text, re.I) or re.search(r"\b[A-Z]{5}\d{4}[A-Z]\b", raw_text):
        fields["input_fields"].append("PAN")
    if re.search(r"\b(full\s+name|customer\s+name|applicant\s+name|holder\s+name|name)\b", raw_text, re.I):
        fields["input_fields"].append("Name")
    # DOB evidence: keyword OR common date patterns.
    if re.search(r"\bdob\b|date\s*of\s*birth|birth\s+date|date_of_birth", raw_text, re.I) or re.search(
        r"\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b", raw_text
    ):
        fields["input_fields"].append("DOB")
    for line in lines:
        if ":" in line and len(line.split(":")[0]) < 40:
            key = line.split(":")[0].strip().lower().replace(" ", "_")
            if key in {"pan", "pan_number"}:
                fields["input_fields"].append("PAN")
            if key in {"name", "full_name", "customer_name", "applicant_name", "holder_name"}:
                fields["input_fields"].append("Name")
            if key in {"dob", "date_of_birth", "birth_date"}:
                fields["input_fields"].append("DOB")

    for ef in extract_entity_input_fields(raw_text):
        fields["input_fields"].append(ef)
    for ef in expand_entity_schema_fields(detect_entities(raw_text)):
        fields["input_fields"].append(ef)

    sla = _merge_sla_hints(raw_text)

    # Field-based fallback inference:
    # If we didn't detect any service but we have PAN + Name, infer KYC.
    if not services:
        pan_in = "PAN" in set(fields.get("input_fields") or [])
        name_in = "Name" in set(fields.get("input_fields") or [])
        if pan_in and name_in:
            evidence_ctx = "\n".join(
                ln for ln in lines if re.search(r"\bpan\b", ln, re.I) or re.search(r"\bname\b", ln, re.I)
            )[:4000]
            inferred_auth = _detect_auth(evidence_ctx) if evidence_ctx else None
            inferred_auth = infer_default_auth_for_service("kyc", inferred_auth)
            inferred_version = _detect_version_hint(evidence_ctx) if evidence_ctx else None
            inferred_intent = "mandatory" if re.search(_man, raw_text, re.I) else "optional"
            services.append(
                {
                    "name": service_display_label("kyc"),
                    "service_type": "kyc",
                    "display_name": service_display_label("kyc"),
                    "confidence": 0.6,
                    "intent": inferred_intent,
                    "auth_type": inferred_auth,
                    "version_hint": inferred_version,
                }
            )

    # Global auth heuristic: if the document explicitly mentions authentication
    # at the document level, apply it to all services missing auth_type.
    global_auth_context = bool(re.search(r"\bauthentication\b|auth method|auth method should", lowered))
    doc_global_auth = _detect_auth(raw_text) if global_auth_context else None
    if doc_global_auth:
        for svc in services:
            if svc.get("auth_type") is None:
                svc["auth_type"] = doc_global_auth
    for svc in services:
        st = str(svc.get("service_type") or "")
        svc["auth_type"] = infer_default_auth_for_service(st, svc.get("auth_type"))

    # Improve endpoints extraction a bit for non-HTTP patterns.
    if not endpoints:
        endpoint_paths: list[dict] = []
        path_re = re.compile(r"(?:endpoint|api|path)\s*[:=]?\s*(/[\w\-/]+)", re.I)
        for ln in lines:
            m = path_re.search(ln)
            if m:
                path = m.group(1)
                stype: str | None = None
                for candidate_type, words in SERVICE_KEYWORD_MAP.items():
                    if any(w.lower() in ln.lower() for w in words):
                        stype = candidate_type
                        break
                endpoint_paths.append(
                    {
                        "method": "POST",
                        "path": path,
                        "service_type": stype,
                        "service": service_display_label(stype) if stype else None,
                    }
                )
        endpoints = endpoint_paths

    seen_types: list[str] = []
    for svc in services:
        st = svc.get("service_type")
        if st and st not in seen_types:
            seen_types.append(str(st))
    if not endpoints and seen_types:
        endpoints = [pseudo_endpoint_for_service(st) for st in order_service_types_by_dependency(seen_types, raw_text)]

    workflow: list[dict] = []
    workflow_dag: dict = {}
    if seen_types:
        ordered = order_service_types_by_dependency(seen_types, raw_text)
        for i, st in enumerate(ordered, start=1):
            workflow.append({"step": i, "service_type": st, "service": service_display_label(st)})
        workflow_dag = build_workflow_dag(seen_types, raw_text)

    out_fields = infer_output_fields(seen_types)

    return {
        "services": services[:12],
        "endpoints": endpoints[:20],
        "fields": {
            "input_fields": sorted(set(fields["input_fields"]))[:60],
            "output_fields": out_fields[:30],
        },
        "workflow": workflow,
        "workflow_dag": workflow_dag,
        "data_flow": infer_data_flow_hints(seen_types),
        "detected_keywords": {
            "KYC": "kyc" in lowered,
            "PAN": bool(re.search(r"\bpan\b|permanent\s+account", lowered)),
            "Name": bool(
                re.search(
                    r"(?:^|[\n\r])(?:full\s+name|customer\s+name)\s*[:,\s]|\bname\s*:\s*\S",
                    lowered,
                )
            ),
            "DOB": bool(re.search(r"\bdob\b|date\s*of\s*birth|date_of_birth", lowered)),
            "OAuth2": "oauth2" in lowered or "oauth 2" in lowered,
        },
        "sla": sla,
    }
