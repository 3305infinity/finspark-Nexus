from io import BytesIO

import fitz
from docx import Document as DocxDocument


def extract_text(filename: str, content: bytes) -> str:
    lower = filename.lower()
    if lower.endswith(".txt"):
        return content.decode("utf-8", errors="ignore")
    if lower.endswith(".docx"):
        doc = DocxDocument(BytesIO(content))
        return "\n".join([p.text for p in doc.paragraphs if p.text.strip()])
    if lower.endswith(".pdf"):
        text_parts = []
        with fitz.open(stream=content, filetype="pdf") as doc:
            for page in doc:
                text_parts.append(page.get_text("text"))
        return "\n".join(text_parts)
    return content.decode("utf-8", errors="ignore")
