"""
PDF Resume Parser & Normalization Service.
Handles validation, safe PyPDF2 extraction, scanned-PDF detection, and LLM structuring.
"""

from io import BytesIO
import logging
import os
import PyPDF2

from config import MAX_UPLOAD_BYTES
from services.ai_client import AIServiceError, chat_json

logger = logging.getLogger("rezoom.parser")


class PDFValidationError(ValueError):
    """Structured error for invalid or unreadable uploaded PDFs."""

    def __init__(self, message: str, code: str = "INVALID_PDF", status: int = 400):
        super().__init__(message)
        self.message = message
        self.code = code
        self.status = status


def _normalize_str(val) -> str:
    if val is None:
        return ""
    return str(val).strip()


def normalize_resume_schema(raw: dict) -> dict:
    """Ensure every section exists with predictable types and preserves user data."""
    if not isinstance(raw, dict):
        raw = {}

    education = []
    for item in raw.get("education") or []:
        if isinstance(item, dict):
            education.append(
                {
                    "university": _normalize_str(item.get("university")),
                    "degree": _normalize_str(item.get("degree")),
                    "city": _normalize_str(item.get("city")),
                    "country": _normalize_str(item.get("country")),
                    "grades": _normalize_str(item.get("grades")),
                    "start": _normalize_str(item.get("start")),
                    "end": _normalize_str(item.get("end")),
                }
            )

    experience = []
    for item in raw.get("experience") or []:
        if isinstance(item, dict):
            experience.append(
                {
                    "company": _normalize_str(item.get("company")),
                    "role": _normalize_str(item.get("role")),
                    "location": _normalize_str(item.get("location")),
                    "start": _normalize_str(item.get("start")),
                    "end": _normalize_str(item.get("end")),
                    "description": _normalize_str(item.get("description")),
                }
            )

    projects = []
    for item in raw.get("projects") or []:
        if isinstance(item, dict):
            projects.append(
                {
                    "name": _normalize_str(item.get("name")),
                    "link": _normalize_str(item.get("link")),
                    "tech": _normalize_str(item.get("tech")),
                    "description": _normalize_str(item.get("description")),
                }
            )

    tech_skills = []
    for item in raw.get("tech_skills") or []:
        if isinstance(item, dict):
            skills_val = item.get("skills", "")
            if isinstance(skills_val, list):
                skills_val = ", ".join(_normalize_str(s) for s in skills_val if _normalize_str(s))
            tech_skills.append(
                {
                    "type": _normalize_str(item.get("type") or "Skills"),
                    "skills": _normalize_str(skills_val),
                }
            )

    raw_soft = raw.get("soft_skills") or []
    if isinstance(raw_soft, str):
        soft_skills = [s.strip() for s in raw_soft.split(",") if s.strip()]
    elif isinstance(raw_soft, list):
        soft_skills = [_normalize_str(s) for s in raw_soft if _normalize_str(s)]
    else:
        soft_skills = []

    certifications = []
    for item in raw.get("certifications") or []:
        if isinstance(item, dict):
            certifications.append(
                {
                    "name": _normalize_str(item.get("name")),
                    "issuer": _normalize_str(item.get("issuer")),
                    "date": _normalize_str(item.get("date")),
                    "credential_id": _normalize_str(item.get("credential_id")),
                }
            )

    achievements = []
    for item in raw.get("achievements") or []:
        if isinstance(item, dict):
            achievements.append(
                {
                    "title": _normalize_str(item.get("title")),
                    "description": _normalize_str(item.get("description")),
                    "date": _normalize_str(item.get("date")),
                }
            )

    languages = []
    for item in raw.get("languages") or []:
        if isinstance(item, dict):
            languages.append(
                {
                    "name": _normalize_str(item.get("name")),
                    "proficiency": _normalize_str(item.get("proficiency")),
                }
            )

    custom_sections = []
    for item in raw.get("custom_sections") or []:
        if isinstance(item, dict):
            items_list = []
            for sub in item.get("items") or []:
                if isinstance(sub, dict):
                    items_list.append(
                        {
                            "title": _normalize_str(sub.get("title")),
                            "subtitle": _normalize_str(sub.get("subtitle")),
                            "date": _normalize_str(sub.get("date")),
                            "description": _normalize_str(sub.get("description")),
                        }
                    )
            custom_sections.append(
                {
                    "id": _normalize_str(item.get("id")) or f"custom_{len(custom_sections) + 1}",
                    "title": _normalize_str(item.get("title") or "Additional Section"),
                    "items": items_list,
                }
            )

    default_order = [
        "summary",
        "experience",
        "education",
        "skills",
        "projects",
        "certifications",
        "achievements",
        "languages",
    ]
    section_order = raw.get("section_order")
    if not isinstance(section_order, list) or not section_order:
        section_order = default_order

    return {
        "name": _normalize_str(raw.get("name")),
        "headline": _normalize_str(raw.get("headline")),
        "email": _normalize_str(raw.get("email")),
        "phone": _normalize_str(raw.get("phone")),
        "location": _normalize_str(raw.get("location")),
        "linkedin": _normalize_str(raw.get("linkedin")),
        "website": _normalize_str(raw.get("website")),
        "summary": _normalize_str(raw.get("summary")),
        "education": education,
        "experience": experience,
        "projects": projects,
        "tech_skills": tech_skills,
        "soft_skills": soft_skills,
        "certifications": certifications,
        "achievements": achievements,
        "languages": languages,
        "custom_sections": custom_sections,
        "section_order": section_order,
    }


def extract_pdf_text(file_storage) -> str:
    raw_filename = (getattr(file_storage, "filename", "") or "").strip()
    filename = os.path.basename(raw_filename.replace("\\", "/"))
    if not filename:
        raise PDFValidationError("No PDF file was selected.", code="NO_FILE")
    if not filename.lower().endswith(".pdf"):
        raise PDFValidationError("Only .pdf files are supported for resume parsing.", code="UNSUPPORTED_FILE_TYPE")

    file_bytes = file_storage.read()
    if not file_bytes:
        raise PDFValidationError("The uploaded PDF file is empty.", code="EMPTY_FILE")
    if len(file_bytes) > MAX_UPLOAD_BYTES:
        mb = MAX_UPLOAD_BYTES // (1024 * 1024)
        raise PDFValidationError(f"PDF file exceeds the {mb} MB upload limit.", code="FILE_TOO_LARGE", status=413)
    if not file_bytes.lstrip().startswith(b"%PDF-"):
        raise PDFValidationError("The uploaded file does not appear to be a valid PDF document.", code="INVALID_PDF_HEADER")

    try:
        pdf_reader = PyPDF2.PdfReader(BytesIO(file_bytes), strict=True)
    except Exception as exc:
        logger.warning("PyPDF2 failed to open PDF '%s': %s", filename, type(exc).__name__)
        raise PDFValidationError("Could not read this PDF file. It may be corrupted.", code="CORRUPT_PDF") from exc

    if getattr(pdf_reader, "is_encrypted", False):
        try:
            decrypted = pdf_reader.decrypt("")
            if decrypted == 0:
                raise PDFValidationError(
                    "This PDF is password-protected. Please upload an unlocked PDF.",
                    code="ENCRYPTED_PDF",
                )
        except PDFValidationError:
            raise
        except Exception as exc:
            raise PDFValidationError(
                "This PDF is encrypted and cannot be parsed.",
                code="ENCRYPTED_PDF",
            ) from exc

    pages_text = []
    for idx, page in enumerate(pdf_reader.pages[:15]):  # Cap at 15 pages for safety
        try:
            txt = page.extract_text() or ""
            if txt.strip():
                pages_text.append(txt.strip())
        except Exception as exc:
            logger.warning("Skipping unreadable page %d in '%s': %s", idx + 1, filename, type(exc).__name__)

    raw_text = "\n\n".join(pages_text).strip()
    if len(raw_text) < 25:
        raise PDFValidationError(
            "No selectable text could be extracted from this PDF. If it is a scanned image PDF, "
            "OCR is not enabled—please export a text-based PDF or enter your details in the builder.",
            code="SCANNED_OR_EMPTY_PDF",
        )

    return raw_text[:20000]


def extract_and_structure(file_storage) -> dict:
    raw_text = extract_pdf_text(file_storage)
    return structure_with_llm(raw_text)


def structure_with_llm(text: str) -> dict:
    prompt = f"""
Extract the resume text below into this EXACT JSON schema.
Rules:
- Extract ONLY facts present in the text. Do NOT fabricate companies, roles, dates, metrics, or skills.
- If a field is missing, return an empty string "" or empty list [].
- Preserve bullet points in experience.description separated by newlines ("\\n").

Schema:
{{
  "name": "",
  "headline": "",
  "email": "",
  "phone": "",
  "location": "",
  "linkedin": "",
  "website": "",
  "summary": "",
  "education": [{{"university": "", "city": "", "country": "", "degree": "", "grades": "", "start": "", "end": ""}}],
  "experience": [{{"company": "", "role": "", "location": "", "description": "", "start": "", "end": ""}}],
  "projects": [{{"name": "", "tech": "", "link": "", "description": ""}}],
  "tech_skills": [{{"type": "Category", "skills": "Comma separated skills"}}],
  "soft_skills": ["Skill 1"],
  "certifications": [{{"name": "", "issuer": "", "date": "", "credential_id": ""}}],
  "achievements": [{{"title": "", "description": "", "date": ""}}],
  "languages": [{{"name": "", "proficiency": ""}}]
}}

Resume Text:
{text}
"""
    try:
        parsed = chat_json(
            system_prompt="You are a strict ATS resume parser. Return ONLY valid JSON with zero hallucination.",
            user_prompt=prompt,
            temperature=0.0,
            max_tokens=3000,
        )
        return normalize_resume_schema(parsed)
    except AIServiceError:
        raise
    except Exception as exc:
        raise AIServiceError("Resume structuring failed unexpectedly.", code="PARSE_ERROR", status=500) from exc
