from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from core.database import get_db
from core.dependencies import get_current_user
from models.all_models import AuditLog, IntegrationConfig, SimulationRun, User

router = APIRouter(prefix="/audit", tags=["audit"])


@router.get("/")
def list_audit(document_id: int | None = Query(None), db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    if document_id is None:
        raise HTTPException(status_code=400, detail="document_id is required")

    cfg_ids = [
        c.id
        for c in db.query(IntegrationConfig.id)
        .filter(IntegrationConfig.tenant_id == user.tenant_id, IntegrationConfig.document_id == document_id)
        .all()
    ]
    sim_ids = []
    if cfg_ids:
        sim_ids = [
            s.id
            for s in db.query(SimulationRun.id)
            .filter(SimulationRun.tenant_id == user.tenant_id, SimulationRun.config_id.in_(cfg_ids))
            .all()
        ]

    # Keep audit immutable; just filter view by document-related resources.
    q = db.query(AuditLog).filter(AuditLog.tenant_id == user.tenant_id)
    q = q.filter(
        (AuditLog.resource_type == "document") & (AuditLog.resource_id == str(document_id))
        | ((AuditLog.resource_type == "integration_config") & (AuditLog.resource_id.in_([str(i) for i in cfg_ids])))
        | ((AuditLog.resource_type == "simulation") & (AuditLog.resource_id.in_([str(i) for i in sim_ids])))
    )
    return q.order_by(AuditLog.created_at.desc()).limit(200).all()
