import yaml


def generate_unified_config_yaml(
    tenant_slug: str,
    services: list[dict],
    hooks: dict | None = None,
    sla: dict | None = None,
    *,
    data_flow: list[dict] | None = None,
    workflow_dag: dict | None = None,
) -> str:
    """
    Enterprise bundle: configs[] where each service is an independent block:
    service → adapter → version → auth → field_mappings
    """
    effective_hooks = hooks or {"on_error": [{"type": "retry", "config": {"max_attempts": 3, "backoff_seconds": 2}}]}
    effective_sla = sla or {"timeout_ms": 5000, "max_retries": 3}

    def _svc(entry: dict) -> dict:
        # Accept either {adapter_id} or legacy {adapter}
        adapter_id = entry.get("adapter_id") or entry.get("adapter")
        fm = entry.get("field_mappings") or []
        return {
            "service": entry.get("service"),
            "service_type": entry.get("service_type"),
            "intent": entry.get("intent"),
            # Optional services are included when requested, but start disabled.
            "enabled": True if str(entry.get("intent") or "").lower() == "mandatory" else False,
            "adapter": adapter_id,
            "version": entry.get("version"),
            "auth": {"type": entry.get("auth_type")} if entry.get("auth_type") else None,
            "adapter_auth_supported": list(entry.get("adapter_auth_supported") or []),
            "required_fields": list(entry.get("target_fields") or []),
            "hooks": entry.get("hooks") or effective_hooks,
            "field_mappings": [
                {
                    "source": m.get("source_field") or m.get("source"),
                    "target": m.get("target_field") or m.get("target"),
                    "transform": m.get("transformation_rule") or m.get("transform") or "identity",
                }
                for m in fm
            ],
        }

    payload = {
        "tenant_id": tenant_slug,
        "configs": [_svc(s) for s in (services or [])],
        "hooks": effective_hooks,
        "sla": effective_sla,
    }
    if data_flow:
        payload["data_flow"] = data_flow
    if workflow_dag:
        payload["workflow_dag"] = workflow_dag
    return yaml.safe_dump(payload, sort_keys=False)
