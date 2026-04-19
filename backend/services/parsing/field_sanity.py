import re


_PAN_EVIDENCE = re.compile(r"\bpan\b|permanent\s+account(?:\s+number)?", re.IGNORECASE)
# Avoid matching generic "name" in words like filename; require field labels.
_NAME_EVIDENCE = re.compile(
    r"(?:^|[\n\r])(?:full\s+name|customer\s+name|applicant\s+name|holder\s+name|borrower\s+name)\s*[:,\s\-]"
    r"|(?:^|[\n\r])name\s+of\s+(?:customer|applicant|borrower)\s*[:,\s\-]"
    r"|\bname\s*[:\-]\s*\S"
    r"|(?:^|[\n\r])\s*name\s*[:\-]\s*\S"
    r"|\bcustomer\s+name\b|\bfull\s+name\b|\bapplicant\s+name\b",
    re.IGNORECASE,
)
_DOB_EVIDENCE = re.compile(
    r"\bdob\b|date\s*of\s*birth|birth\s+date|date_of_birth|\d{1,2}[/-]\d{1,2}[/-]\d{2,4}",
    re.IGNORECASE,
)


def filter_input_fields_to_evidence(
    raw_text: str,
    fields: list[str],
    *,
    preserve_canonical_from_llm: set[str] | None = None,
) -> list[str]:
    """
    Drop fields not supported by raw text, except canonical labels listed in
    preserve_canonical_from_llm (LLM output is never stripped by this filter).
    """
    if not fields:
        return []
    preserve = preserve_canonical_from_llm or set()
    raw = raw_text or ""
    raw_l = raw.lower()
    out: list[str] = []
    seen: set[str] = set()
    for f in fields:
        s = str(f).strip()
        if not s:
            continue
        sl = s.lower().replace(" ", "_")
        canon = None
        if sl in ("pan", "pan_number", "pan_number."):
            canon = "PAN"
        elif sl in ("name", "full_name", "customer_name", "applicant_name", "holder_name", "customer name", "full name"):
            canon = "Name"
        elif sl in ("dob", "date_of_birth", "birth_date", "dateofbirth"):
            canon = "DOB"

        if canon and canon in preserve:
            if canon not in seen:
                seen.add(canon)
                out.append(canon)
            continue

        if sl in ("pan", "pan_number", "pan_number."):
            if _PAN_EVIDENCE.search(raw):
                out.append(s)
        elif sl in ("name", "full_name", "customer_name", "applicant_name", "holder_name", "customer name", "full name"):
            if _NAME_EVIDENCE.search(raw):
                out.append(s)
        elif sl in ("dob", "date_of_birth", "birth_date", "dateofbirth"):
            if _DOB_EVIDENCE.search(raw):
                out.append(s)
        else:
            if sl in raw_l or sl.replace("_", " ") in raw_l:
                out.append(s)
    return out


def normalize_field_labels(fields: list[str]) -> list[str]:
    """Canonical display keys: PAN, Name, DOB."""
    out: list[str] = []
    seen: set[str] = set()
    for f in fields:
        sl = str(f).strip().lower().replace(" ", "_")
        if sl in ("pan", "pan_number"):
            canon = "PAN"
        elif sl in ("name", "full_name", "customer_name", "applicant_name", "holder_name"):
            canon = "Name"
        elif sl in ("dob", "date_of_birth", "birth_date"):
            canon = "DOB"
        else:
            canon = str(f).strip()
        if canon not in seen:
            seen.add(canon)
            out.append(canon)
    return out
