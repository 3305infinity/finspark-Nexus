from __future__ import annotations

from dataclasses import dataclass

from models.all_models import Adapter
from services.config.field_mapper import field_mapping_coverage
from services.registry.version_selector import select_version


def _version_rank(v: str) -> tuple[int, str]:
    """
    Sort key for versions like v1, v2, v10. Unknown formats fall back to lexical.
    Higher is better.
    """
    s = (v or "").strip().lower()
    if s.startswith("v") and s[1:].isdigit():
        return (int(s[1:]), s)
    return (0, s)


def _normalize_fields(fields: list[str] | None) -> set[str]:
    return {str(f).strip().lower() for f in (fields or []) if str(f).strip()}


def _adapter_input_fields(adapter: Adapter) -> set[str]:
    schema = adapter.input_schema or {}
    fields = schema.get("fields", [])
    return _normalize_fields([str(f) for f in fields])


def _adapter_auth_types(adapter: Adapter) -> set[str]:
    tmpl = adapter.default_config_template or {}
    raw = tmpl.get("auth_types") or tmpl.get("auth") or []
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, list):
        return set()
    return {str(a).strip().lower() for a in raw if str(a).strip()}


@dataclass(frozen=True)
class AdapterPick:
    adapter: Adapter
    service_type: str
    version: str
    score: float
    breakdown: dict


def adapter_meets_hard_constraints(adapter: Adapter, source_fields: list[str] | None, auth_type: str | None) -> bool:
    """Same gates as pick_best_adapter: mapping coverage + auth when both sides declare."""
    raw_sources = [str(s).strip() for s in (source_fields or []) if str(s).strip()]
    input_list = list((adapter.input_schema or {}).get("fields", []) or [])
    covered, total = field_mapping_coverage(raw_sources, input_list)
    if total > 0 and covered == 0:
        return False
    auth_supported = _adapter_auth_types(adapter)
    if auth_type and auth_supported and auth_type.lower() not in auth_supported:
        return False
    return True


def pick_best_adapter(
    *,
    service_type: str,
    candidates: list[Adapter],
    source_fields: list[str] | None,
    auth_type: str | None,
) -> AdapterPick:
    """
    Deterministically pick ONE best adapter.

    Scoring (higher is better):
    - service match: assumed by caller (candidates already filtered)
    - field coverage: prefer adapters that cover more required/source fields
    - auth compatibility: prefer adapters that explicitly support requested auth_type (if known)
    - version freshness: prefer latest non-deprecated version
    - tie-break: adapter_id ascending for determinism
    """
    if not candidates:
        raise ValueError("No candidates provided")

    raw_sources = [str(s).strip() for s in (source_fields or []) if str(s).strip()]
    scored: list[AdapterPick] = []

    for ad in candidates:
        input_list = list((ad.input_schema or {}).get("fields", []) or [])
        covered, total_sources = field_mapping_coverage(raw_sources, input_list)
        # Mandatory: when document provides fields, at least one must map to adapter schema.
        if total_sources > 0 and covered == 0:
            continue
        coverage_ratio = (covered / total_sources) if total_sources else 1.0

        chosen_version = select_version(ad.supported_versions, ad.deprecated_versions, hinted=None, auth_type=auth_type)
        active_versions = [v for v in (ad.supported_versions or []) if v not in set(ad.deprecated_versions or [])]
        is_all_deprecated = bool((ad.supported_versions or []) and not active_versions)
        v_rank = _version_rank(chosen_version)[0]

        auth_supported = _adapter_auth_types(ad)
        auth_match = 0
        auth_unknown = 0
        auth_required_mismatch = False
        # Enforce auth only when (a) document specifies auth and (b) adapter declares supported types.
        if auth_type and auth_supported:
            auth_match = 1 if auth_type.lower() in auth_supported else 0
            auth_required_mismatch = auth_match == 0
        elif auth_type and not auth_supported:
            # Adapter template omits auth → treat as compatible (not a mismatch).
            auth_unknown = 1
        elif not auth_type:
            # No auth in document → any adapter passes auth gate (declared or not).
            auth_unknown = 1

        if auth_required_mismatch:
            continue

        # UI: when document omits auth or adapter omits auth template, do not show "auth_match: no".
        auth_match_display = bool(auth_match) if (auth_type and auth_supported) else True

        # Transparent 0–100 score: service (50) + field coverage (40) + auth (10).
        # Field term: matched document fields / document fields, or vs adapter schema size if no doc fields.
        if total_sources > 0:
            field_ratio = covered / max(total_sources, 1)
        elif input_list:
            field_ratio = covered / max(len(input_list), 1)
        else:
            field_ratio = 1.0
        if auth_type and auth_supported:
            auth_pts = 10.0 if auth_type.lower() in auth_supported else 0.0
        else:
            auth_pts = 10.0
        base_score = 50.0 + 40.0 * field_ratio + auth_pts
        # Version quality should influence which adapter wins.
        # (Do not cap score at 100; otherwise version tie-break never matters.)
        tie = 0.5 * float(v_rank) - (0.5 if is_all_deprecated else 0.0)
        score = base_score + tie

        scored.append(
            AdapterPick(
                adapter=ad,
                service_type=service_type,
                version=chosen_version,
                score=round(score, 2),
                breakdown={
                    "service_points": 50.0,
                    "field_points": round(40.0 * field_ratio, 2),
                    "auth_points": round(auth_pts, 2),
                    "coverage_ratio": round(coverage_ratio, 3),
                    "field_ratio": round(field_ratio, 3),
                    "covered_fields": covered,
                    "source_fields": len(raw_sources),
                    "auth_type": auth_type,
                    "auth_supported_declared": sorted(auth_supported),
                    "auth_match": auth_match_display,
                    "auth_unknown": bool(auth_unknown),
                    "auth_required_mismatch": auth_required_mismatch,
                    "chosen_version": chosen_version,
                    "version_rank": v_rank,
                    "all_versions": list(ad.supported_versions or []),
                    "deprecated_versions": list(ad.deprecated_versions or []),
                    "all_deprecated": is_all_deprecated,
                },
            )
        )

    if not scored:
        raise ValueError("No adapter matched service type, field mapping coverage, and auth constraints")
    scored.sort(key=lambda p: (-p.score, p.adapter.adapter_id))
    return scored[0]


def rank_adapters_for_service(
    *,
    service_type: str,
    candidates: list[Adapter],
    source_fields: list[str] | None,
    auth_type: str | None,
    limit: int = 5,
) -> list[dict]:
    """
    Same scoring as pick_best_adapter, but returns a ranked list for UI / explainability.
    """
    if not candidates:
        return []
    raw_sources = [str(s).strip() for s in (source_fields or []) if str(s).strip()]
    ranked: list[dict] = []
    for ad in candidates:
        input_list = list((ad.input_schema or {}).get("fields", []) or [])
        covered, total_sources = field_mapping_coverage(raw_sources, input_list)
        if total_sources > 0 and covered == 0:
            continue
        coverage_ratio = (covered / total_sources) if total_sources else 1.0
        chosen_version = select_version(ad.supported_versions, ad.deprecated_versions, hinted=None, auth_type=auth_type)
        active_versions = [v for v in (ad.supported_versions or []) if v not in set(ad.deprecated_versions or [])]
        is_all_deprecated = bool((ad.supported_versions or []) and not active_versions)
        v_rank = _version_rank(chosen_version)[0]
        auth_supported = _adapter_auth_types(ad)
        auth_match = 0
        auth_pts = 10.0
        if auth_type and auth_supported:
            auth_pts = 10.0 if auth_type.lower() in auth_supported else 0.0
            if auth_pts == 0:
                continue
        elif not auth_type:
            auth_pts = 10.0
        if total_sources > 0:
            field_ratio = covered / max(total_sources, 1)
        elif input_list:
            field_ratio = covered / max(len(input_list), 1)
        else:
            field_ratio = 1.0
        base_score = 50.0 + 40.0 * field_ratio + auth_pts
        tie = 0.5 * float(v_rank) - (0.5 if is_all_deprecated else 0.0)
        score = base_score + tie
        ranked.append(
            {
                "adapter_id": ad.adapter_id,
                "name": ad.name,
                "score": round(score, 2),
                "version_recommended": chosen_version,
                "field_coverage": {"covered": covered, "sources": total_sources, "ratio": round(coverage_ratio, 3)},
            }
        )
    ranked.sort(key=lambda x: (-x["score"], x["adapter_id"]))
    return ranked[:limit]

