from datetime import datetime

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from core.database import get_db
from core.dependencies import get_current_user
from models.all_models import AuditLog, IntegrationConfig, SimulationRun, User

router = APIRouter(prefix="/tenants", tags=["tenants"])


@router.get("/me")
def me(user: User = Depends(get_current_user)):
    return {"tenant_id": user.tenant_id, "user_id": user.id, "email": user.email, "role": user.role.value}


@router.get("/dashboard")
def dashboard(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    cfg_count = db.query(IntegrationConfig).filter(IntegrationConfig.tenant_id == user.tenant_id).count()
    sims = db.query(SimulationRun).filter(SimulationRun.tenant_id == user.tenant_id).all()
    pass_rate = 0
    if sims:
        total_pass = sum(s.pass_count for s in sims)
        total_fail = sum(s.fail_count for s in sims)
        total = total_pass + total_fail
        pass_rate = round((total_pass / total) * 100, 2) if total else 0
    logs = db.query(AuditLog).filter(AuditLog.tenant_id == user.tenant_id).order_by(AuditLog.created_at.asc()).all()
    process_minutes = None
    if len(logs) >= 2:
        process_minutes = round((logs[-1].created_at - logs[0].created_at).total_seconds() / 60, 2)
    return {
        "integration_configs_deployed_this_month": cfg_count,
        "simulation_pass_rate": pass_rate,
        "active_adapters": 8,
        "finspark_processing_minutes": process_minutes,
        "manual_process_estimate_days": 21,
        "generated_at": datetime.utcnow().isoformat(),
    }
