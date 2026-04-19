def _version_rank(v: str) -> tuple[int, str]:
    s = (v or "").strip().lower()
    if s.startswith("v") and s[1:].isdigit():
        return (int(s[1:]), s)
    return (0, s)


def select_version(
    supported_versions: list,
    deprecated_versions: list,
    hinted: str | None = None,
    auth_type: str | None = None,
) -> str:
    """
    Rule-driven selection:
    1) If hinted version explicitly mentioned AND is supported AND not deprecated → use it
    2) Else pick latest non-deprecated
    3) Else fallback to latest supported (even if deprecated) or v1

    Note: auth/field compatibility is validated in higher-level selection logic when metadata exists.
    """
    _ = auth_type  # kept for call-site compatibility
    versions = list(supported_versions or [])
    deprecated = set(deprecated_versions or [])
    active = [v for v in versions if v not in deprecated]

    if hinted:
        h = hinted.strip()
        if h in versions and h not in deprecated:
            return h

    if active:
        return sorted(active, key=_version_rank)[-1]
    if versions:
        return sorted(versions, key=_version_rank)[-1]
    return "v1"
