def build_transform_rules(mappings: list[dict]) -> list[dict]:
    """Hackathon-simple: no lambdas or date parsing in emitted config."""
    out = []
    for m in mappings:
        tr = m.get("transformation_rule") or m.get("transform") or "identity"
        out.append({**m, "transformation_rule": tr})
    return out
