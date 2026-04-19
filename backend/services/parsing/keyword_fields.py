"""Deterministic field detection from raw text (aliases, not LLM)."""
import re
from collections import defaultdict

from services.parsing.entity_fields import extract_entity_input_fields


def extract_keyword_input_fields(raw_text: str) -> list[str]:
    """Return canonical labels PAN, Name, DOB when aliases or patterns match."""
    if not (raw_text or "").strip():
        return []
    lowered = raw_text.lower()
    lines = [l.strip() for l in raw_text.splitlines() if l.strip()]
    fields: defaultdict[str, list] = defaultdict(list)

    if re.search(r"\bpan\b|permanent\s+account(?:\s+number)?", raw_text, re.I) or re.search(
        r"\b[A-Z]{5}\d{4}[A-Z]\b", raw_text
    ):
        fields["input_fields"].append("PAN")

    # Name: broad alias set (avoid single generic "name" word unless labeled)
    name_hit = bool(
        re.search(
            r"(?:^|[\n\r])"
            r"(?:full\s+name|customer\s+name|applicant\s+name|holder\s+name|borrower\s+name|name\s+of\s+(?:customer|applicant|borrower))\s*[:,\s\-]",
            raw_text,
            re.I,
        )
        or re.search(r"\bname\s*[:\-]\s*\S", raw_text, re.I)
        or re.search(r"(?:^|[\n\r])\s*name\s*[:\-]\s*\S", raw_text, re.I)
        or re.search(r"\bcustomer\s+name\b|\bfull\s+name\b|\bapplicant\s+name\b", lowered)
    )
    if name_hit:
        fields["input_fields"].append("Name")

    if re.search(
        r"\bdob\b|date\s*of\s*birth|birth\s+date|date_of_birth|birthdate",
        raw_text,
        re.I,
    ) or re.search(r"\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b", raw_text):
        fields["input_fields"].append("DOB")

    for line in lines:
        if ":" not in line or len(line.split(":")[0]) >= 40:
            continue
        key = line.split(":")[0].strip().lower().replace(" ", "_")
        if key in {"pan", "pan_number"}:
            fields["input_fields"].append("PAN")
        if key in {"name", "full_name", "customer_name", "applicant_name", "holder_name", "borrower_name"}:
            fields["input_fields"].append("Name")
        if key in {"dob", "date_of_birth", "birth_date"}:
            fields["input_fields"].append("DOB")

    # Dedupe preserving order
    seen: set[str] = set()
    out: list[str] = []
    for f in fields["input_fields"]:
        if f not in seen:
            seen.add(f)
            out.append(f)
    for f in extract_entity_input_fields(raw_text):
        if f not in seen:
            seen.add(f)
            out.append(f)
    return out
