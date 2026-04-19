from sqlalchemy.orm import Session

from models.all_models import AuditLog


def log_event(
    db: Session,
    tenant_id: int,
    user_id: int,
    action_type: str,
    resource_type: str,
    resource_id: str,
    diff_json: dict | None = None,
    metadata_json: dict | None = None,
) -> None:
    db.add(
        AuditLog(
            tenant_id=tenant_id,
            user_id=user_id,
            action_type=action_type,
            resource_type=resource_type,
            resource_id=resource_id,
            diff_json=diff_json or {},
            metadata_json=metadata_json or {},
        )
    )
    db.commit()
