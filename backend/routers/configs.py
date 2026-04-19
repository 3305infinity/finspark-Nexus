import logging
import traceback

import yaml
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from core.database import get_db
from core.dependencies import get_current_user, require_roles
from models.all_models import Adapter, ConfigSnapshot, Document, IntegrationConfig, Tenant, User
from services.audit.audit_service import log_event
from services.config.config_generator import generate_unified_config_yaml
from services.config.diff_engine import build_diff
from services.config.field_mapper import missing_required_fields, remediation_for_missing, suggest_field_mappings
from services.config.schema_transformer import build_transform_rules
from services.registry.adapter_matcher import (
    infer_adapter_type,
    ordered_service_types,
    required_service_types,
    service_display_label,
)
from services.registry.adapter_selector import adapter_meets_hard_constraints, pick_best_adapter, rank_adapters_for_service
from services.registry.version_selector import select_version

router = APIRouter(prefix="/configs", tags=["configs"])
log = logging.getLogger(__name__)


class CreateConfigRequest(BaseModel):
    document_id: int
    name: str
    adapter_id: str | None = None
    adapter_overrides: dict[str, str] | None = None
    include_optional: bool = False
    """If True, optional services with unmapped required fields are omitted from the bundle instead of failing later."""
    skip_optional_with_gaps: bool = True
    source_fields: list[str] = []
    target_fields: list[str] = []


class UpdateMappingsRequest(BaseModel):
    field_mappings_json: list[dict]


def _service_meta(parsed_json: dict) -> dict[str, dict]:
    meta: dict[str, dict] = {}
    for svc in (parsed_json or {}).get("services", []):
        st = str(svc.get("service_type") or "").lower()
        if not st:
            continue
        meta[st] = svc
    return meta


@router.post("/generate")
def generate(payload: CreateConfigRequest, db: Session = Depends(get_db), user: User = Depends(require_roles("admin", "analyst"))):
    try:
        return _generate_config_bundle(payload, db, user)
    except HTTPException:
        raise
    except Exception as exc:
        log.exception("POST /configs/generate failed: %s", exc)
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Config generation failed: {exc!s}") from exc


def _generate_config_bundle(payload: CreateConfigRequest, db: Session, user: User):
    doc = db.query(Document).filter(Document.id == payload.document_id, Document.tenant_id == user.tenant_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    parsed_json = doc.parsed_json or {}
    doc_required = required_service_types(parsed_json)
    if not doc_required:
        raise HTTPException(status_code=400, detail="No service types detected in document")
    meta = _service_meta(parsed_json)
    service_order_all = ordered_service_types(parsed_json, doc.raw_text_compressed or "")
    service_order: list[str] = []
    for st in service_order_all:
        intent = str((meta.get(st) or {}).get("intent") or "optional").lower()
        if intent == "mandatory":
            service_order.append(st)
        elif payload.include_optional and intent in ("optional", "conditional"):
            service_order.append(st)
    if not service_order:
        raise HTTPException(
            status_code=400,
            detail="No services in scope for this config. Enable 'include optional services' or ensure the document marks services as mandatory.",
        )
    all_adapters = db.query(Adapter).all()
    preferred: Adapter | None = None
    if payload.adapter_id:
        preferred = db.query(Adapter).filter(Adapter.adapter_id == payload.adapter_id).first()
        if not preferred:
            raise HTTPException(status_code=404, detail="Adapter not found")
        pref_type = infer_adapter_type(preferred)
        if pref_type not in doc_required:
            raise HTTPException(
                status_code=400,
                detail=f"Adapter type '{pref_type}' does not match parsed service requirements",
            )

    tenant = db.query(Tenant).filter(Tenant.id == user.tenant_id).first()
    if not tenant:
        raise HTTPException(status_code=400, detail="Tenant not found for current user")
    tenant_slug = tenant.slug
    base_source_fields = payload.source_fields or (parsed_json or {}).get("fields", {}).get("input_fields", [])
    bundle_entries: list[dict] = []
    adapters_json: list[dict] = []
    picked_adapters: list[Adapter] = []
    field_issues: list[dict] = []
    skipped_optional: list[str] = []
    override_map = {str(k).lower(): str(v) for k, v in (payload.adapter_overrides or {}).items()}

    timeout_ms = (parsed_json or {}).get("sla", {}).get("timeout_ms") or 5000
    effective_sla = {"timeout_ms": int(timeout_ms), "max_retries": 3}

    for stype in service_order:
        candidates = [a for a in all_adapters if infer_adapter_type(a) == stype]
        if not candidates:
            raise HTTPException(status_code=400, detail=f"No adapter found for service type '{stype}'")

        svc_auth = str((meta.get(stype) or {}).get("auth_type") or "").lower() or None
        svc_version_hint = (meta.get(stype) or {}).get("version_hint")

        # Override precedence:
        # 1) adapter_overrides[service_type] (UI override per service)
        # 2) adapter_id (legacy single override)
        # 3) scorer (default orchestration)
        chosen: Adapter | None = None
        if stype in override_map:
            chosen = db.query(Adapter).filter(Adapter.adapter_id == override_map[stype]).first()
            if not chosen:
                raise HTTPException(status_code=404, detail=f"Override adapter not found for '{stype}'")
            if infer_adapter_type(chosen) != stype:
                raise HTTPException(status_code=400, detail=f"Override adapter '{chosen.adapter_id}' does not match service type '{stype}'")
        elif preferred is not None and infer_adapter_type(preferred) == stype:
            chosen = preferred

        if chosen is None:
            svc_source_fields = base_source_fields
            if not payload.source_fields:
                svc_source_fields = (meta.get(stype) or {}).get("fields", {}).get("input_fields", base_source_fields)
            try:
                pick = pick_best_adapter(service_type=stype, candidates=candidates, source_fields=svc_source_fields, auth_type=svc_auth)
            except ValueError as exc:
                # Do not fail the entire request if one service can't be matched.
                # This keeps the Suggest -> Generate -> Deploy chain alive.
                continue
            chosen = pick.adapter
            version = select_version(chosen.supported_versions, chosen.deprecated_versions, hinted=str(svc_version_hint) if svc_version_hint else None, auth_type=svc_auth)
            score_breakdown = pick.breakdown
            score_breakdown["chosen_version"] = version
        else:
            version = select_version(chosen.supported_versions, chosen.deprecated_versions, hinted=str(svc_version_hint) if svc_version_hint else None, auth_type=svc_auth)
            score_breakdown = {"override": True}

        svc_source_fields_check = base_source_fields
        if not payload.source_fields:
            svc_source_fields_check = (meta.get(stype) or {}).get("fields", {}).get("input_fields", base_source_fields)
        if not adapter_meets_hard_constraints(chosen, svc_source_fields_check, svc_auth):
            raise HTTPException(
                status_code=400,
                detail=f"Adapter '{chosen.adapter_id}' does not satisfy field mapping or auth constraints for service '{stype}'.",
            )

        picked_adapters.append(chosen)
        label = service_display_label(stype)
        bundle_entries.append({"service": label, "adapter": chosen.adapter_id, "version": version})

        target_fields = list((chosen.input_schema or {}).get("fields", []) or [])
        tmpl = (chosen.default_config_template or {}) if chosen is not None else {}
        raw_auth = tmpl.get("auth_types") or tmpl.get("auth") or []
        if isinstance(raw_auth, str):
            raw_auth = [raw_auth]
        adapter_auth_supported = [str(a).lower() for a in (raw_auth or []) if str(a).strip()]
        svc_source_fields = base_source_fields
        if not payload.source_fields:
            svc_source_fields = (meta.get(stype) or {}).get("fields", {}).get("input_fields", base_source_fields)
        try:
            raw_mappings = suggest_field_mappings(svc_source_fields or [], target_fields)
            per_service_mappings = build_transform_rules(raw_mappings)
        except Exception as map_exc:
            log.warning(
                "Field mapping fallback for %s/%s: %s",
                stype,
                chosen.adapter_id,
                map_exc,
            )
            per_service_mappings = []

        required_targets = [str(f).strip() for f in (target_fields or []) if str(f).strip()]
        missing_required = missing_required_fields(required_targets, per_service_mappings)
        svc_intent = str((meta.get(stype) or {}).get("intent") or "optional").lower()
        if missing_required and svc_intent != "mandatory" and payload.skip_optional_with_gaps:
            skipped_optional.append(stype)
            continue
        if missing_required:
            field_issues.append(
                {
                    "service_type": stype,
                    "service": label,
                    "missing_required": missing_required,
                    "reason": "adapter_input_schema_requires_fields_not_found_in_document_mappings",
                    "remediation": remediation_for_missing(stype, missing_required, svc_source_fields or []),
                    "action": "user_input_required" if svc_intent == "mandatory" else "missing_optional_ok",
                }
            )

        adapters_json.append(
            {
                "service": label,
                "adapter_id": chosen.adapter_id,
                "version": version,
                "service_type": stype,
                "intent": str((meta.get(stype) or {}).get("intent") or "optional"),
                "auth_type": svc_auth,
                "adapter_auth_supported": adapter_auth_supported,
                "version_hint": svc_version_hint,
                "target_fields": target_fields,
                "field_mappings": per_service_mappings,
                "selection": score_breakdown,
                "field_issues": field_issues[-1] if field_issues and field_issues[-1].get("service_type") == stype else None,
            }
        )

    # Back-compat: keep a top-level mapping list too, but YAML is service-scoped.
    flat_mappings: list[dict] = []
    for entry in adapters_json:
        flat_mappings.extend(entry.get("field_mappings") or [])

    if not adapters_json:
        raise HTTPException(status_code=400, detail="No compatible adapters found for any detected service type")
    blocking = [fi for fi in field_issues if fi.get("action") == "user_input_required"]
    if blocking:
        raise HTTPException(
            status_code=422,
            detail={
                "message": "Config blocked: mandatory services have adapter fields that are not mapped from the document.",
                "field_issues": blocking,
            },
        )
    wf_dag = (parsed_json or {}).get("workflow_dag") or {}
    dflow = (parsed_json or {}).get("data_flow") or []
    cfg_yaml = generate_unified_config_yaml(
        tenant_slug,
        adapters_json,
        hooks={"on_error": [{"type": "retry"}]},
        sla=effective_sla,
        data_flow=dflow if isinstance(dflow, list) else [],
        workflow_dag=wf_dag if isinstance(wf_dag, dict) else None,
    )
    cfg = IntegrationConfig(
        tenant_id=user.tenant_id,
        document_id=doc.id,
        name=payload.name,
        adapters_json=adapters_json,
        field_mappings_json=flat_mappings,
        hooks_json={"on_error": [{"type": "retry"}]},
        created_by=user.id,
    )
    db.add(cfg)
    db.commit()
    db.refresh(cfg)
    snap = ConfigSnapshot(
        config_id=cfg.id,
        tenant_id=user.tenant_id,
        version_number=1,
        config_yaml=cfg_yaml,
        diff_from_previous={},
        created_by=user.id,
    )
    db.add(snap)
    db.commit()
    log_event(db, user.tenant_id, user.id, "CONFIG_CREATED", "integration_config", str(cfg.id))
    return {
        "config_id": cfg.id,
        "snapshot_version": 1,
        "yaml": cfg_yaml,
        "field_mappings": flat_mappings,
        "adapters_json": adapters_json,
        "service_order": service_order,
        "field_issues": field_issues,
        "skipped_optional_services": skipped_optional,
    }


@router.get("/suggest/{document_id}")
def suggest(
    document_id: int,
    include_optional: bool = Query(False, description="Include optional/conditional services (same as config generate)"),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    doc = db.query(Document).filter(Document.id == document_id, Document.tenant_id == user.tenant_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    doc_required = required_service_types(doc.parsed_json or {})
    parsed_json = doc.parsed_json or {}
    meta = _service_meta(parsed_json)
    service_order_all = ordered_service_types(parsed_json, doc.raw_text_compressed or "")
    service_order: list[str] = []
    for st in service_order_all:
        intent = str((meta.get(st) or {}).get("intent") or "optional").lower()
        if intent == "mandatory":
            service_order.append(st)
        elif include_optional and intent in ("optional", "conditional"):
            service_order.append(st)
    base_source_fields = (parsed_json or {}).get("fields", {}).get("input_fields", [])
    all_adapters = db.query(Adapter).all()

    if not doc_required:
        return {
            "document_id": document_id,
            "service_order": [],
            "suggestions": [],
            "warnings": ["Document not parsed (no services detected)"],
        }

    suggestions: list[dict] = []
    for stype in service_order:
        intent = str((meta.get(stype) or {}).get("intent") or "optional").lower()
        svc_auth = str((meta.get(stype) or {}).get("auth_type") or "").lower() or None
        svc_version_hint = (meta.get(stype) or {}).get("version_hint")
        svc_source_fields = (meta.get(stype) or {}).get("fields", {}).get("input_fields", base_source_fields)
        candidates = [a for a in all_adapters if infer_adapter_type(a) == stype]
        if not candidates:
            continue
        try:
            pick = pick_best_adapter(service_type=stype, candidates=candidates, source_fields=svc_source_fields, auth_type=svc_auth)
        except ValueError as exc:
            # If no adapter can satisfy compatibility constraints for this service,
            # return empty suggestions instead of failing the request.
            continue
        version = select_version(pick.adapter.supported_versions, pick.adapter.deprecated_versions, hinted=str(svc_version_hint) if svc_version_hint else None, auth_type=svc_auth)
        pick.breakdown["chosen_version"] = version
        ranked = rank_adapters_for_service(
            service_type=stype,
            candidates=candidates,
            source_fields=svc_source_fields,
            auth_type=svc_auth,
            limit=5,
        )
        suggestions.append(
            {
                "service_type": stype,
                "service": service_display_label(stype),
                "adapter_id": pick.adapter.adapter_id,
                "version": version,
                "intent": intent,
                "auth_type": svc_auth,
                "version_hint": svc_version_hint,
                "score": round(pick.score, 2),
                "selection": pick.breakdown,
                "ranked_alternatives": ranked,
            }
        )

    return {
        "document_id": document_id,
        "service_order": service_order,
        "suggestions": suggestions,
        "workflow_dag": (doc.parsed_json or {}).get("workflow_dag"),
        "data_flow": (doc.parsed_json or {}).get("data_flow"),
    }


@router.get("/")
def list_configs(document_id: int | None = None, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    if document_id is None:
        raise HTTPException(status_code=400, detail="document_id is required")
    return (
        db.query(IntegrationConfig)
        .filter(IntegrationConfig.tenant_id == user.tenant_id, IntegrationConfig.document_id == document_id)
        .order_by(IntegrationConfig.updated_at.desc())
        .all()
    )


@router.get("/{config_id}")
def get_config(config_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    cfg = db.query(IntegrationConfig).filter(IntegrationConfig.id == config_id, IntegrationConfig.tenant_id == user.tenant_id).first()
    if not cfg:
        raise HTTPException(status_code=404, detail="Config not found")
    latest = (
        db.query(ConfigSnapshot).filter(ConfigSnapshot.config_id == config_id).order_by(ConfigSnapshot.version_number.desc()).first()
    )
    return {"config": cfg, "latest_snapshot": latest}


@router.patch("/{config_id}/mappings")
def update_mappings(
    config_id: int, payload: UpdateMappingsRequest, db: Session = Depends(get_db), user: User = Depends(require_roles("admin", "analyst"))
):
    cfg = db.query(IntegrationConfig).filter(IntegrationConfig.id == config_id, IntegrationConfig.tenant_id == user.tenant_id).first()
    if not cfg:
        raise HTTPException(status_code=404, detail="Config not found")
    cfg.field_mappings_json = payload.field_mappings_json
    db.commit()
    log_event(db, user.tenant_id, user.id, "CONFIG_MODIFIED", "integration_config", str(config_id))
    return {"status": "updated"}


@router.post("/{config_id}/snapshot")
def create_snapshot(config_id: int, db: Session = Depends(get_db), user: User = Depends(require_roles("admin", "analyst"))):
    cfg = db.query(IntegrationConfig).filter(IntegrationConfig.id == config_id, IntegrationConfig.tenant_id == user.tenant_id).first()
    if not cfg:
        raise HTTPException(status_code=404, detail="Config not found")
    last = (
        db.query(ConfigSnapshot).filter(ConfigSnapshot.config_id == config_id).order_by(ConfigSnapshot.version_number.desc()).first()
    )
    tenant = db.query(Tenant).filter(Tenant.id == user.tenant_id).first()
    slug = tenant.slug if tenant else str(user.tenant_id)
    bundle = cfg.adapters_json or []
    if bundle and all(isinstance(a, dict) and a.get("service") and (a.get("adapter_id") or a.get("adapter")) for a in bundle):
        # bundle already contains per-service auth + mappings (if generated by new flow)
        new_yaml = generate_unified_config_yaml(slug, bundle, hooks=cfg.hooks_json)
    else:
        yaml_obj = {
            "tenant_id": user.tenant_id,
            "adapter_bundle": bundle,
            "field_mappings": cfg.field_mappings_json,
            "hooks": cfg.hooks_json,
        }
        new_yaml = yaml.safe_dump(yaml_obj, sort_keys=False)
    next_ver = 1 if not last else last.version_number + 1
    diff = build_diff(last.config_yaml if last else "", new_yaml)
    snap = ConfigSnapshot(
        config_id=config_id,
        tenant_id=user.tenant_id,
        version_number=next_ver,
        config_yaml=new_yaml,
        diff_from_previous=diff,
        created_by=user.id,
    )
    db.add(snap)
    cfg.current_snapshot_version = next_ver
    db.commit()
    log_event(db, user.tenant_id, user.id, "CONFIG_MODIFIED", "integration_config", str(config_id), diff_json=diff)
    return {"snapshot_version": next_ver, "diff": diff}


@router.get("/{config_id}/snapshots")
def list_snapshots(config_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    cfg = db.query(IntegrationConfig).filter(IntegrationConfig.id == config_id, IntegrationConfig.tenant_id == user.tenant_id).first()
    if not cfg:
        raise HTTPException(status_code=404, detail="Config not found")
    return db.query(ConfigSnapshot).filter(ConfigSnapshot.config_id == config_id).order_by(ConfigSnapshot.version_number.desc()).all()


@router.get("/{config_id}/diff/{v1}/{v2}")
def get_diff(config_id: int, v1: int, v2: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    s1 = db.query(ConfigSnapshot).filter(ConfigSnapshot.config_id == config_id, ConfigSnapshot.version_number == v1).first()
    s2 = db.query(ConfigSnapshot).filter(ConfigSnapshot.config_id == config_id, ConfigSnapshot.version_number == v2).first()
    if not s1 or not s2:
        raise HTTPException(status_code=404, detail="Snapshot not found")
    return build_diff(s1.config_yaml, s2.config_yaml)


@router.post("/{config_id}/approve")
def approve(config_id: int, db: Session = Depends(get_db), user: User = Depends(require_roles("admin"))):
    cfg = db.query(IntegrationConfig).filter(IntegrationConfig.id == config_id, IntegrationConfig.tenant_id == user.tenant_id).first()
    if not cfg:
        raise HTTPException(status_code=404, detail="Config not found")
    cfg.status = "APPROVED"
    db.commit()
    log_event(db, user.tenant_id, user.id, "CONFIG_APPROVED", "integration_config", str(config_id))
    return {"status": "APPROVED"}


@router.post("/{config_id}/deploy")
def deploy(config_id: int, db: Session = Depends(get_db), user: User = Depends(require_roles("admin"))):
    cfg = db.query(IntegrationConfig).filter(IntegrationConfig.id == config_id, IntegrationConfig.tenant_id == user.tenant_id).first()
    if not cfg:
        raise HTTPException(status_code=404, detail="Config not found")
    if cfg.status not in ["APPROVED", "SIMULATED"]:
        raise HTTPException(status_code=400, detail="Config must be APPROVED or SIMULATED before deploy")
    cfg.status = "DEPLOYED"
    db.commit()
    log_event(db, user.tenant_id, user.id, "CONFIG_DEPLOYED", "integration_config", str(config_id))
    return {"status": "DEPLOYED"}


@router.post("/{config_id}/rollback/{version_number}")
def rollback(config_id: int, version_number: int, db: Session = Depends(get_db), user: User = Depends(require_roles("admin"))):
    cfg = db.query(IntegrationConfig).filter(IntegrationConfig.id == config_id, IntegrationConfig.tenant_id == user.tenant_id).first()
    snap = (
        db.query(ConfigSnapshot)
        .filter(ConfigSnapshot.config_id == config_id, ConfigSnapshot.version_number == version_number, ConfigSnapshot.tenant_id == user.tenant_id)
        .first()
    )
    if not cfg or not snap:
        raise HTTPException(status_code=404, detail="Config or snapshot not found")
    cfg.current_snapshot_version = version_number
    cfg.status = "ROLLBACK"
    db.commit()
    log_event(db, user.tenant_id, user.id, "ROLLBACK_TRIGGERED", "integration_config", str(config_id), metadata_json={"version": version_number})
    return {"status": "ROLLBACK", "active_version": version_number}
