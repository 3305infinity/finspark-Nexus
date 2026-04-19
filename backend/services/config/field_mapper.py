from rapidfuzz import fuzz


def _target_set(target_fields: list[str]) -> dict[str, str]:
    return {str(t).strip().lower(): str(t).strip() for t in (target_fields or []) if str(t).strip()}


# Document / BRD label → common adapter schema keys (first match wins).
_SOURCE_ALIASES: dict[str, tuple[str, ...]] = {
    "user_id": ("user_id", "customer_id", "client_id", "member_id"),
    "email": ("email", "customer_email"),
    "phone_number": ("phone", "mobile", "contact_number", "phone_number"),
    "customer_id": ("customer_id", "user_id", "client_id"),
    "client_id": ("client_id", "customer_id"),
    "member_id": ("member_id", "customer_id"),
    "account_id": ("account_id", "customer_id"),
    "transaction_id": ("transaction_id", "customer_id"),
    "order_id": ("order_id", "customer_id"),
    "amount": ("amount", "transaction_amount"),
    "address": ("address", "mailing_address"),
    "pin_code": ("pin_code", "postal_code", "zip"),
    "id_number": ("id_number", "national_id", "customer_id"),
    "passport_number": ("passport_number", "id_number"),
    "aadhaar_number": ("aadhaar_number", "id_number"),
    "gstin": ("gstin", "customer_id"),
    "pan": ("pan", "pan_number", "customer_id"),
    "name": ("name", "full_name", "customer_name", "applicant_name"),
    "dob": ("dob", "date_of_birth", "birth_date"),
    "date_of_birth": ("date_of_birth", "dob", "birth_date"),
    "patient_id": ("patient_id", "customer_id"),
    "certificate_id": ("certificate_id", "id_number", "customer_id"),
    "appointment_id": ("appointment_id", "customer_id"),
}


def _semantic_score(source: str, target: str) -> float:
    sl = source.strip().lower().replace(" ", "_")
    tl = target.strip().lower().replace(" ", "_")
    return max(
        fuzz.ratio(sl, tl) / 100.0,
        fuzz.partial_ratio(sl, tl) / 100.0,
        fuzz.token_sort_ratio(sl, tl) / 100.0,
    )


def map_source_field_to_adapter_field(source_field: str, target_fields: list[str]) -> str | None:
    """Legacy single best alias match (used by coverage)."""
    scored = suggest_field_mappings_with_scores([source_field], target_fields)
    if not scored:
        return None
    return scored[0]["target_field"]


def missing_required_fields(target_fields: list[str], mappings: list[dict]) -> list[str]:
    """Adapter schema fields with no mapping target yet."""
    mapped = {
        str(m.get("target_field") or m.get("target") or "").strip().lower()
        for m in (mappings or [])
        if isinstance(m, dict)
    }
    return [str(f).strip() for f in (target_fields or []) if str(f).strip() and str(f).strip().lower() not in mapped]


def suggest_field_mappings_with_scores(source_fields: list[str], target_fields: list[str]) -> list[dict]:
    """
    Map document fields to adapter schema using alias rules first, then fuzzy semantic scoring.
    One source → one target (highest score wins); each target consumed at most once.
    """
    tset = _target_set(target_fields)
    if not tset or not source_fields:
        return []
    targets_list = [str(t).strip() for t in target_fields if str(t).strip()]
    candidates: list[tuple[str, str, float, str]] = []
    for sf in source_fields:
        s = str(sf).strip()
        if not s:
            continue
        key = s.lower().replace(" ", "_")
        dob_target = tset.get("dob") or tset.get("date_of_birth") or tset.get("birth_date")

        # 1) Exact schema key
        if key in tset:
            candidates.append((s, tset[key], 1.0, "exact_key"))
            continue

        # 2) Alias table
        alias_hit = None
        alias_conf = 0.92
        for src_key, dests in _SOURCE_ALIASES.items():
            if key == src_key or key in dests:
                for c in dests:
                    if c in tset:
                        alias_hit = tset[c]
                        break
            if alias_hit:
                break
        if alias_hit:
            candidates.append((s, alias_hit, alias_conf, "alias"))
            continue

        pan_candidates = ("pan", "pan_number", "customer_id", "customerid")
        name_candidates = ("name", "full_name", "customer_name", "applicant_name", "holder_name")
        dob_candidates = ("dob", "date_of_birth", "birth_date")

        if key in ("pan", "pan_number"):
            for c in pan_candidates:
                if c in tset:
                    candidates.append((s, tset[c], 0.9, "canonical_pan"))
                    break
            continue
        if key in ("name", "full_name", "customer_name", "applicant_name", "holder_name"):
            for c in name_candidates:
                if c in tset:
                    candidates.append((s, tset[c], 0.9, "canonical_name"))
                    break
            continue
        if key in ("dob", "date_of_birth", "birth_date", "dateofbirth"):
            dob_added = False
            for c in dob_candidates:
                if c in tset:
                    candidates.append((s, tset[c], 0.9, "canonical_dob"))
                    dob_added = True
                    break
            if not dob_added and dob_target:
                candidates.append((s, dob_target, 0.88, "dob_fallback"))
            continue

        # 3) Semantic best target
        best_t = None
        best_sc = 0.0
        for tk in targets_list:
            sc = _semantic_score(s, tk)
            if sc > best_sc:
                best_sc = sc
                best_t = tk
        if best_t and best_sc >= 0.42:
            candidates.append((s, tset[best_t.lower()], min(0.87, best_sc), "semantic"))

    # Greedy assignment by score, unique targets
    candidates.sort(key=lambda x: -x[2])
    used_targets: set[str] = set()
    out: list[dict] = []
    for src, tgt, conf, method in candidates:
        tl = tgt.lower()
        if tl in used_targets:
            continue
        used_targets.add(tl)
        out.append(
            {
                "source_field": src,
                "target_field": tgt,
                "transformation_rule": "identity",
                "confidence": round(conf, 4),
                "match_method": method,
            }
        )
    return out


def suggest_field_mappings(source_fields: list[str], target_fields: list[str]) -> list[dict]:
    return suggest_field_mappings_with_scores(source_fields, target_fields)


def field_mapping_coverage(source_fields: list[str], target_fields: list[str]) -> tuple[int, int]:
    """(mapped_count, len(source_fields)) — mapped_count = sources that map to a real adapter field."""
    src = [s for s in (source_fields or []) if str(s).strip()]
    if not src:
        return (0, 0)
    mapped = suggest_field_mappings_with_scores(src, target_fields)
    return (len(mapped), len(src))


def remediation_for_missing(service_type: str, missing: list[str], source_fields: list[str]) -> str:
    """Human-readable fix hint for API/UI."""
    exposed = ", ".join(source_fields) if source_fields else "(none)"
    return (
        f"Adapter for '{service_type}' still needs mapped inputs: {', '.join(missing)}. "
        f"The document lists: {exposed}. "
        "Add explicit labels in the BRD (e.g. Transaction ID:, Order ID:), or mark this service optional if it is not in scope."
    )
