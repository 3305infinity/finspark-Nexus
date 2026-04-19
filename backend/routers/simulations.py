from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from core.database import get_db
from core.dependencies import get_current_user
from models.all_models import Adapter, ConfigSnapshot, IntegrationConfig, SimulationRun, User
from services.audit.audit_service import log_event
from tasks.simulation_tasks import execute_simulation

router = APIRouter(prefix="/simulations", tags=["simulations"])


class SimulationRequest(BaseModel):
    config_id: int
    document_id: int


@router.post("/run")
def run(payload: SimulationRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    cfg = db.query(IntegrationConfig).filter(IntegrationConfig.id == payload.config_id, IntegrationConfig.tenant_id == user.tenant_id).first()
    if not cfg:
        raise HTTPException(status_code=404, detail="Config not found")
    if cfg.document_id != payload.document_id:
        raise HTTPException(status_code=400, detail="Config does not belong to provided document_id")
    has_snap = db.query(ConfigSnapshot).filter(ConfigSnapshot.config_id == payload.config_id).first()
    if not has_snap:
        raise HTTPException(status_code=400, detail="Create a snapshot before simulation")
    sim = SimulationRun(tenant_id=user.tenant_id, config_id=payload.config_id, triggered_by=user.id, status="running")
    db.add(sim)
    db.commit()
    db.refresh(sim)
    execute_simulation(sim.id)
    db.refresh(sim)
    if sim.status not in {"success", "failed"}:
        sim.status = "failed"
        sim.results_json = {"error": "Simulation did not finish with terminal status"}
        sim.pass_count = 0
        sim.fail_count = 1
        db.commit()
        db.refresh(sim)
    log_event(db, user.tenant_id, user.id, "SIMULATION_RUN", "simulation", str(sim.id))
    return {"simulation_id": sim.id, "status": sim.status, "results": sim.results_json, "pass_count": sim.pass_count, "fail_count": sim.fail_count}


@router.get("/")
def list_runs(document_id: int | None = Query(None), db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    if document_id is None:
        raise HTTPException(status_code=400, detail="document_id is required")
    cfg_ids = [
        c.id
        for c in db.query(IntegrationConfig.id)
        .filter(IntegrationConfig.tenant_id == user.tenant_id, IntegrationConfig.document_id == document_id)
        .all()
    ]
    if not cfg_ids:
        return []
    return (
        db.query(SimulationRun)
        .filter(SimulationRun.tenant_id == user.tenant_id, SimulationRun.config_id.in_(cfg_ids))
        .order_by(SimulationRun.created_at.desc())
        .all()
    )


@router.get("/compare/{config_id}")
def compare_versions(
    config_id: int,
    compare_to: str | None = Query(None, description="If set, compare schema hints for this version vs configured version"),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    cfg = db.query(IntegrationConfig).filter(IntegrationConfig.id == config_id, IntegrationConfig.tenant_id == user.tenant_id).first()
    if not cfg or not cfg.adapters_json:
        raise HTTPException(status_code=404, detail="Config not found")

    adapters_out = []
    for entry in cfg.adapters_json:
        if not isinstance(entry, dict):
            continue
        aid = entry.get("adapter_id") or entry.get("adapter")
        if not aid:
            continue
        adapter = db.query(Adapter).filter(Adapter.adapter_id == aid).first()
        if not adapter:
            continue
        selected = entry.get("version")
        row = {
            "adapter_id": aid,
            "service": entry.get("service"),
            "selected_version": selected,
            "supported_versions": list(adapter.supported_versions or []),
            "deprecated_versions": list(adapter.deprecated_versions or []),
        }
        if compare_to and compare_to in (adapter.supported_versions or []) and selected:
            in_f = set(adapter.input_schema.get("fields") or [])
            # Minimal factual check: shared field names only when comparing two declared versions.
            row["compare_to_version"] = compare_to
            row["input_fields_current_version"] = sorted(in_f)
        adapters_out.append(row)

    report: dict = {"config_id": config_id, "adapters": adapters_out}
    log_event(
        db,
        user.tenant_id,
        user.id,
        "SIMULATION_COMPARE",
        "integration_config",
        str(config_id),
        metadata_json={"compare_to": compare_to},
    )
    return report
