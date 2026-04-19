import re

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from core.database import get_db
from core.dependencies import get_current_user
from models.all_models import Adapter, ConfigSnapshot, Document, IntegrationConfig, SimulationRun, Tenant, User
from services.audit.audit_service import log_event
from services.registry.adapter_matcher import infer_adapter_type, ordered_service_types, required_service_types, service_display_label
from services.registry.adapter_selector import pick_best_adapter
from services.registry.version_selector import select_version
from services.config.field_mapper import missing_required_fields, remediation_for_missing, suggest_field_mappings
from services.config.schema_transformer import build_transform_rules
from services.config.config_generator import generate_unified_config_yaml
from tasks.simulation_tasks import execute_simulation

router = APIRouter(prefix="/orchestrator", tags=["orchestrator"])


class OrchestratorRequest(BaseModel):
    message: str
    document_id: int


def _service_meta(parsed_json: dict) -> dict[str, dict]:
    meta: dict[str, dict] = {}
    for svc in parsed_json.get("services", []) or []:
        st = str(svc.get("service_type") or "").lower()
        if st:
            meta[st] = svc
    return meta


@router.post("/chat")
def chat(payload: OrchestratorRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    msg = payload.message.lower()
    action = {"action": "none", "steps": []}
    reply = "I can parse documents, match adapters, generate configs, and run simulations."
    doc = db.query(Document).filter(Document.id == payload.document_id, Document.tenant_id == user.tenant_id).first()

    if not doc:
        return {"reply": "Document not found for this tenant.", "action_result": {"action": "error", "steps": ["document_missing"]}}

    parsed_json = doc.parsed_json or {}
    if not (parsed_json.get("services") or []):
        return {"reply": "Document not parsed yet (no services found).", "action_result": {"action": "error", "steps": ["document_not_parsed"]}}
    doc_meta = _service_meta(parsed_json)
    base_source_fields = (parsed_json.get("fields") or {}).get("input_fields", []) or []

    # Only trust parsed document for adapter matching.
    req = required_service_types(parsed_json)
    service_order_all = ordered_service_types(parsed_json, doc.raw_text_compressed or "")
    include_optional = "include optional" in msg
    service_order: list[str] = []
    for st in service_order_all:
        intent = str(doc_meta.get(st, {}).get("intent") or "optional").lower()
        if intent == "mandatory" and st in req:
            service_order.append(st)
        elif include_optional and intent in ("optional", "conditional") and st in req:
            service_order.append(st)

    wants_simulate = "simulate" in msg

    if service_order:
        adapters = db.query(Adapter).all()

        selections: list[dict] = []
        adapters_json: list[dict] = []
        flat_mappings: list[dict] = []
        orchestrator_field_issues: list[dict] = []

        for stype in service_order:
            candidates = [a for a in adapters if infer_adapter_type(a) == stype]
            if not candidates:
                continue

            svc = doc_meta.get(stype) or {}
            svc_auth = str(svc.get("auth_type") or "").lower() or None
            svc_version_hint = svc.get("version_hint")
            svc_source_fields = base_source_fields
            svc_fields = svc.get("fields") or {}
            if svc_fields.get("input_fields"):
                svc_source_fields = svc_fields.get("input_fields")

            try:
                pick = pick_best_adapter(service_type=stype, candidates=candidates, source_fields=svc_source_fields, auth_type=svc_auth)
            except ValueError:
                # If auth compatibility is impossible for this service, skip it to keep pipeline deterministic.
                continue
            chosen = pick.adapter

            version = select_version(
                chosen.supported_versions,
                chosen.deprecated_versions,
                hinted=str(svc_version_hint) if svc_version_hint else None,
                auth_type=svc_auth,
            )
            pick.breakdown["chosen_version"] = version

            target_fields = list((chosen.input_schema or {}).get("fields", []) or [])
            try:
                per_service_mappings = build_transform_rules(suggest_field_mappings(svc_source_fields or [], target_fields))
            except Exception:
                per_service_mappings = []
            tmpl = (chosen.default_config_template or {}) if chosen is not None else {}
            raw_auth = tmpl.get("auth_types") or tmpl.get("auth") or []
            if isinstance(raw_auth, str):
                raw_auth = [raw_auth]
            adapter_auth_supported = [str(a).lower() for a in (raw_auth or []) if str(a).strip()]

            label = service_display_label(stype)
            intent_l = str(svc.get("intent") or "optional").lower()
            gaps = missing_required_fields(target_fields, per_service_mappings)
            if gaps:
                orchestrator_field_issues.append(
                    {
                        "service_type": stype,
                        "service": label,
                        "missing_required": gaps,
                        "reason": "adapter_inputs_not_fully_mapped_from_document",
                        "remediation": remediation_for_missing(stype, gaps, svc_source_fields or []),
                        "action": "user_input_required" if intent_l == "mandatory" else "missing_optional_ok",
                    }
                )
            if gaps and intent_l != "mandatory":
                continue
            adapters_json.append(
                {
                    "service": label,
                    "service_type": stype,
                    "intent": intent_l,
                    "adapter_id": chosen.adapter_id,
                    "version": version,
                    "auth_type": svc_auth,
                    "adapter_auth_supported": adapter_auth_supported,
                    "version_hint": svc_version_hint,
                    "target_fields": target_fields,
                    "field_mappings": per_service_mappings,
                    "selection": pick.breakdown,
                    "field_gaps": gaps,
                }
            )
            flat_mappings.extend(per_service_mappings)

            selections.append(
                {
                    "service_type": stype,
                    "service": label,
                    "adapter_id": chosen.adapter_id,
                    "version": version,
                    "score": round(pick.score, 2),
                    "auth_type": svc_auth,
                    "intent": intent_l,
                    "selection": pick.breakdown,
                }
            )

        if selections:
            action["steps"].append("adapter_matched")
            action.update({"suggestions": selections})
            action["document_status"] = doc.status
            action["detected_services"] = parsed_json.get("services", [])
            if orchestrator_field_issues:
                action["field_issues"] = orchestrator_field_issues
            action["workflow_dag"] = parsed_json.get("workflow_dag")
            action["data_flow"] = parsed_json.get("data_flow")

        blocking = [fi for fi in orchestrator_field_issues if fi.get("action") == "user_input_required"]
        if blocking:
            return {
                "reply": "Config was not generated: mandatory services still have adapter fields that are not mapped from the BRD. "
                "Upload richer requirements or add explicit field labels, then retry.",
                "action_result": {
                    "action": "validation_failed",
                    "steps": ["adapter_matched"],
                    "field_issues": blocking,
                    "suggestions": selections,
                    "detected_services": parsed_json.get("services", []),
                },
            }

        # Generate config when validation passes, then optionally run simulation.
        if adapters_json:
            tenant = db.query(Tenant).filter(Tenant.id == user.tenant_id).first()
            slug = tenant.slug if tenant else str(user.tenant_id)
            timeout_ms = (parsed_json.get("sla") or {}).get("timeout_ms") or 5000
            sla = {"timeout_ms": int(timeout_ms), "max_retries": 3}

            cfg = IntegrationConfig(
                tenant_id=user.tenant_id,
                document_id=doc.id,
                name=f"Orchestrated Config ({doc.id})",
                adapters_json=adapters_json,
                field_mappings_json=flat_mappings,
                hooks_json={"on_error": [{"type": "retry"}]},
                created_by=user.id,
            )
            db.add(cfg)
            db.commit()
            db.refresh(cfg)

            wf_dag = parsed_json.get("workflow_dag") or {}
            dflow = parsed_json.get("data_flow") or []
            cfg_yaml = generate_unified_config_yaml(
                slug,
                adapters_json,
                hooks={"on_error": [{"type": "retry"}]},
                sla=sla,
                data_flow=dflow if isinstance(dflow, list) else [],
                workflow_dag=wf_dag if isinstance(wf_dag, dict) else None,
            )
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

            action["steps"].append("config_generated")
            action["config_id"] = cfg.id
            action["action"] = "config_generated"
            reply = "Matched adapters and generated config using parsed document."

            if wants_simulate:
                sim = SimulationRun(tenant_id=user.tenant_id, config_id=cfg.id, triggered_by=user.id, status="running")
                db.add(sim)
                db.commit()
                db.refresh(sim)

                action["steps"].append("simulation_requested")
                execute_simulation(sim.id)
                db.refresh(sim)
                log_event(db, user.tenant_id, user.id, "SIMULATION_RUN", "simulation", str(sim.id))

                action["simulation_result"] = sim.results_json
                action["simulation_id"] = sim.id
                action["action"] = "match_and_simulate"
                summ = (sim.results_json or {}).get("summary")
                action["simulation_status"] = summ
                human = (sim.results_json or {}).get("human_message") or ""
                if summ == "pass":
                    reply = human or "Matched adapters, generated config, and simulation passed."
                else:
                    reply = human or "Simulation failed: see simulation_result.failure_reason and checks for details."

    # Optional deploy support stays strict (config_id comes from user message).
    if "deploy" in msg:
        nums = re.findall(r"\d+", msg)
        config_id = int(nums[0]) if nums else None
        if config_id:
            cfg = db.query(IntegrationConfig).filter(IntegrationConfig.id == config_id, IntegrationConfig.tenant_id == user.tenant_id).first()
            if cfg:
                cfg.status = "DEPLOYED"
                db.commit()
                log_event(db, user.tenant_id, user.id, "CONFIG_DEPLOYED", "integration_config", str(cfg.id))
                action["steps"].append("config_deployed")
                reply += f" Config {cfg.id} deployed."

    return {"reply": reply, "action_result": action}
