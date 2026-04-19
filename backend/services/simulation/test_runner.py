def run_tests(config: dict) -> dict:
    pass_count = 0
    fail_count = 0
    checks = []
    configs = config.get("configs", []) or []

    missing: list[dict] = []
    for svc in configs:
        required = [str(f) for f in (svc.get("required_fields") or []) if str(f).strip()]
        mappings = svc.get("field_mappings") or []
        mapped_targets = {str(m.get("target", "")).strip().lower() for m in mappings if isinstance(m, dict)}
        req_missing = [f for f in required if f.strip().lower() not in mapped_targets]
        if req_missing:
            missing.append({"service": svc.get("service"), "service_type": svc.get("service_type"), "missing_targets": req_missing})
    checks.append(
        {
            "name": "required_fields_mapped",
            "status": "pass" if not missing else "fail",
            "details": {"missing": missing} if missing else {},
        }
    )

    auth_issues: list[dict] = []
    for svc in configs:
        auth = svc.get("auth") or {}
        auth_type = (auth.get("type") if isinstance(auth, dict) else None) or None
        if auth_type is None:
            continue
        auth_type_l = str(auth_type).lower()
        if auth_type_l not in {"oauth2", "api_key", "basic"}:
            auth_issues.append({"service": svc.get("service"), "service_type": svc.get("service_type"), "reason": "unknown_auth_type"})
            continue

        adapter_supported = svc.get("adapter_auth_supported") or []
        if isinstance(adapter_supported, list) and adapter_supported:
            supported_l = {str(x).lower() for x in adapter_supported if str(x).strip()}
            if auth_type_l not in supported_l:
                auth_issues.append(
                    {
                        "service": svc.get("service"),
                        "service_type": svc.get("service_type"),
                        "reason": "auth_not_supported_by_adapter",
                        "auth_type": auth_type_l,
                        "adapter_auth_supported": sorted(supported_l),
                    }
                )
    checks.append(
        {
            "name": "auth_type_valid",
            "status": "pass" if not auth_issues else "fail",
            "details": {"issues": auth_issues} if auth_issues else {},
        }
    )

    sla = config.get("sla") or {}
    timeout_ok = isinstance(sla.get("timeout_ms"), int) and sla.get("timeout_ms") > 0
    checks.append({"name": "timeout_behavior", "status": "pass" if timeout_ok else "fail", "details": {"timeout_ms": sla.get("timeout_ms")}})

    hooks = config.get("hooks") or {}
    on_error = hooks.get("on_error") or []
    has_retry = any(isinstance(h, dict) and h.get("type") == "retry" for h in on_error) or any(h == "retry" for h in on_error)
    checks.append({"name": "retry_logic", "status": "pass" if has_retry else "fail", "details": {"has_retry": has_retry}})

    workflow_ok = len(configs) > 0
    checks.append(
        {
            "name": "workflow_valid",
            "status": "pass" if workflow_ok else "fail",
            "details": {"service_blocks": len(configs), "note": "At least one integration step is present."},
        }
    )

    mapped_ratio_ok = True
    if configs:
        for svc in configs:
            req = [str(f) for f in (svc.get("required_fields") or []) if str(f).strip()]
            mappings = svc.get("field_mappings") or []
            if req and not mappings:
                mapped_ratio_ok = False
                break
    checks.append(
        {
            "name": "field_coverage_non_empty",
            "status": "pass" if mapped_ratio_ok else "fail",
            "details": {"note": "Mandatory services should declare at least one mapping when schema requires fields."},
        }
    )

    by_type = {str(c.get("service_type") or "").lower(): c for c in configs if c.get("service_type")}
    data_flow = config.get("data_flow") or []
    flow_issues: list[dict] = []
    for edge in data_flow:
        if not isinstance(edge, dict):
            continue
        fs = str(edge.get("from_service") or "").lower()
        ts = str(edge.get("to_service") or "").lower()
        out_f = str(edge.get("output_field") or "").lower()
        in_f = str(edge.get("input_field") or "").lower()
        if not fs or not ts or fs not in by_type or ts not in by_type:
            continue

        def _mapped_targets(block: dict) -> set[str]:
            return {
                str(m.get("target", "")).strip().lower()
                for m in (block.get("field_mappings") or [])
                if isinstance(m, dict)
            }

        down = by_type[ts]
        up = by_type[fs]
        req_t = {str(f).strip().lower() for f in (down.get("required_fields") or []) if str(f).strip()}
        if in_f in req_t and in_f not in _mapped_targets(down):
            upstream_covers = out_f in _mapped_targets(up) or any(
                out_f in str(m.get("source", "")).lower() for m in (up.get("field_mappings") or []) if isinstance(m, dict)
            )
            if not upstream_covers and in_f not in _mapped_targets(up):
                flow_issues.append(
                    {
                        "edge": edge,
                        "reason": "downstream_requires_input_not_mapped_and_upstream_does_not_emit_mapped_field",
                    }
                )
    checks.append(
        {
            "name": "data_flow_propagation",
            "status": "pass" if not flow_issues else "fail",
            "details": {"issues": flow_issues} if flow_issues else {"note": "Cross-service data_flow edges are satisfiable given current mappings."},
        }
    )

    flow_ok = not flow_issues
    preconditions_ok = (
        timeout_ok and has_retry and (not missing) and (not auth_issues) and workflow_ok and mapped_ratio_ok and flow_ok
    )

    mock_ok = preconditions_ok
    checks.append(
        {
            "name": "mock_api_response_simulation",
            "status": "pass" if mock_ok else "fail",
            "details": {
                "reason": "all_checks_pass" if mock_ok else "preconditions_failed",
                "missing_required_fields": bool(missing),
                "auth_issues": bool(auth_issues),
                "timeout_ok": timeout_ok,
                "retry_ok": has_retry,
                "workflow_ok": workflow_ok,
                "mapped_ratio_ok": mapped_ratio_ok,
                "data_flow_ok": flow_ok,
            },
        }
    )

    for c in checks:
        if c["status"] == "pass":
            pass_count += 1
        else:
            fail_count += 1

    failure_parts: list[str] = []
    if missing:
        failure_parts.append("missing required field mappings")
    if auth_issues:
        failure_parts.append("auth type incompatible with adapter")
    if not timeout_ok:
        failure_parts.append("invalid SLA timeout")
    if not has_retry:
        failure_parts.append("retry hooks missing")
    if not workflow_ok:
        failure_parts.append("no workflow steps")
    if not mapped_ratio_ok:
        failure_parts.append("field coverage gap")
    if flow_issues:
        failure_parts.append("cross-service data_flow not satisfied by mappings")

    summary = "pass" if fail_count == 0 else "fail"
    failure_reason = "; ".join(failure_parts) if failure_parts else ""

    return {
        "checks": checks,
        "pass_count": pass_count,
        "fail_count": fail_count,
        "summary": summary,
        "failure_reason": failure_reason or ("ok" if summary == "pass" else "unknown"),
        "human_message": (
            "All simulation checks passed."
            if summary == "pass"
            else f"Simulation failed: {failure_reason or 'preconditions failed — see checks[].details'}."
        ),
        "latency_ms_estimate": 120 + (25 * len(configs)) + (5 if timeout_ok else 50),
    }
