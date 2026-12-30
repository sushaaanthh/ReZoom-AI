"""
Concurrency-safe LaTeX -> PDF compiler with pure-Python PDF 1.4 fallback.
Every compilation runs inside an isolated temporary directory so concurrent
requests never overwrite each other's files.
"""

from io import BytesIO
import logging
import os
import shutil
import subprocess
import tempfile
import textwrap
from jinja2 import Environment, FileSystemLoader

logger = logging.getLogger("rezoom.latex")

TEMPLATE_MAP = {
    "classic": "classic.tex",
    "modern": "modern.tex",
    "minimal": "minimal.tex",
    "executive": "executive.tex",
    "technical": "technical.tex",
    "creative": "creative.tex",
    "elegant": "creative.tex",  # backward-compatible alias
}


def escape_latex(text):
    if not isinstance(text, str):
        return text
    # Replace backslash first using a temporary placeholder
    placeholder = "__REZOOM_BACKSLASH__"
    text = text.replace("\\", placeholder)
    chars = {
        "&": r"\&",
        "%": r"\%",
        "$": r"\$",
        "#": r"\#",
        "_": r"\_",
        "{": r"\{",
        "}": r"\}",
        "~": r"\textasciitilde{}",
        "^": r"\^{}",
    }
    for k, v in chars.items():
        text = text.replace(k, v)
    text = text.replace(placeholder, r"\textbackslash{}")
    # Preserve user line breaks cleanly in LaTeX
    lines = [line.strip() for line in text.replace("\r\n", "\n").split("\n")]
    lines = [l for l in lines if l]
    return r"\newline ".join(lines) if len(lines) > 1 else (lines[0] if lines else "")


def clean_data(data):
    if isinstance(data, dict):
        return {k: clean_data(v) for k, v in data.items()}
    if isinstance(data, list):
        return [clean_data(v) for v in data]
    return escape_latex(data)


def is_pdflatex_available() -> bool:
    return shutil.which("pdflatex") is not None


def _pdf_escape(s: str) -> str:
    # Keep printable ASCII for fallback PDF 1.4 Type1 Helvetica
    ascii_s = s.encode("latin-1", errors="replace").decode("latin-1")
    return ascii_s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _generate_fallback_pdf(data: dict) -> bytes:
    """
    Pure-Python zero-dependency multi-page PDF 1.4 generator used only if pdflatex
    is unavailable or fails on a host environment.
    """
    lines: list[tuple[str, bool]] = []  # (text, is_heading)
    template = str(data.get("template") or "classic").strip().lower()

    name = (data.get("name") or "Untitled Resume").strip()
    lines.append((name.upper(), True))
    contact_parts = [
        p for p in [data.get("headline"), data.get("email"), data.get("phone"), data.get("location"), data.get("linkedin"), data.get("website")]
        if p and str(p).strip()
    ]
    if contact_parts:
        lines.append((" | ".join(str(p).strip() for p in contact_parts), False))
    lines.append(("", False))

    def add_section(title: str, entries: list[str]):
        nonlocal lines
        if not entries:
            return
        lines.append((title.upper(), True))
        for entry in entries:
            for raw_line in str(entry).splitlines():
                wrapped = textwrap.wrap(raw_line, width=88) or [""]
                for w in wrapped:
                    lines.append((w, False))
        lines.append(("", False))

    if (data.get("summary") or "").strip():
        add_section("Professional Summary", [data["summary"]])

    exp_lines = []
    for exp in data.get("experience") or []:
        if isinstance(exp, dict) and (exp.get("company") or exp.get("role") or exp.get("description")):
            header = " - ".join(p for p in [exp.get("role"), exp.get("company")] if p)
            dates = " - ".join(p for p in [exp.get("start"), exp.get("end")] if p)
            exp_lines.append(f"{header} ({dates})" if dates else header)
            if exp.get("description"):
                exp_lines.append(exp["description"])
            exp_lines.append("")
    add_section("Work Experience", exp_lines)

    edu_lines = []
    for edu in data.get("education") or []:
        if isinstance(edu, dict) and (edu.get("university") or edu.get("degree")):
            dates = " - ".join(p for p in [edu.get("start"), edu.get("end")] if p)
            edu_lines.append(f"{edu.get('degree', '')} — {edu.get('university', '')} ({dates})")
            meta = " | ".join(p for p in [edu.get("city"), edu.get("country"), f"Grades: {edu['grades']}" if edu.get("grades") else ""] if p)
            if meta:
                edu_lines.append(meta)
    add_section("Education", edu_lines)

    proj_lines = []
    for p in data.get("projects") or []:
        if isinstance(p, dict) and p.get("name"):
            proj_lines.append(f"{p['name']}" + (f" [{p['tech']}]" if p.get("tech") else ""))
            if p.get("description"):
                proj_lines.append(p["description"])
    add_section("Projects", proj_lines)

    skill_lines = []
    for sk in data.get("tech_skills") or []:
        if isinstance(sk, dict) and sk.get("skills"):
            skill_lines.append(f"{sk.get('type', 'Skills')}: {sk['skills']}")
    if data.get("soft_skills"):
        skill_lines.append("Soft Skills: " + ", ".join(str(s) for s in data["soft_skills"]))
    add_section("Skills", skill_lines)

    cert_lines = [
        " — ".join(p for p in [c.get("name"), c.get("issuer"), c.get("date")] if p)
        for c in (data.get("certifications") or [])
        if isinstance(c, dict) and c.get("name")
    ]
    add_section("Certifications", cert_lines)

    ach_lines = [
        " — ".join(p for p in [a.get("title"), a.get("description"), a.get("date")] if p)
        for a in (data.get("achievements") or [])
        if isinstance(a, dict) and a.get("title")
    ]
    add_section("Achievements", ach_lines)

    lang_lines = [
        f"{l.get('name', '')} ({l.get('proficiency', '')})".strip()
        for l in (data.get("languages") or [])
        if isinstance(l, dict) and l.get("name")
    ]
    add_section("Languages", lang_lines)

    for custom in data.get("custom_sections") or []:
        if isinstance(custom, dict) and custom.get("title"):
            c_lines = []
            for item in custom.get("items") or []:
                if isinstance(item, dict) and (item.get("title") or item.get("description")):
                    c_lines.append(" — ".join(p for p in [item.get("title"), item.get("subtitle"), item.get("date")] if p))
                    if item.get("description"):
                        c_lines.append(item["description"])
            add_section(custom["title"], c_lines)

    # Paginate using the selected template's density and visual treatment.
    page_capacity = 54 if template == "technical" else 48 if template in {"modern", "creative"} else 46 if template == "executive" else 44 if template == "minimal" else 48
    pages = [lines[i : i + page_capacity] for i in range(0, max(1, len(lines)), page_capacity)]
    objects: list[bytes] = []

    # 1: Catalog, 2: Pages, 3: Font Regular, 4: Font Bold
    font_reg_id = 3
    font_bold_id = 4
    page_ids = []
    content_ids = []
    next_id = 5
    for _ in pages:
        page_ids.append(next_id)
        content_ids.append(next_id + 1)
        next_id += 2

    objects.append(b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n")
    kids_str = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects.append(f"2 0 obj\n<< /Type /Pages /Kids [{kids_str}] /Count {len(pages)} >>\nendobj\n".encode("ascii"))
    objects.append(b"3 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n")
    objects.append(b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>\nendobj\n")

    for pid, cid, page_lines in zip(page_ids, content_ids, pages):
        stream_cmds = []
        # Template-specific page frame, alignment, spacing and accent rule.
        left = 38 if template in {"modern", "creative"} else 43 if template == "technical" else 52 if template == "minimal" else 50
        right = 557
        if template == "creative":
            stream_cmds.extend(["0.04 0.04 0.04 rg", "0 0 178 842 re f", "1 1 1 rg"])
        if template == "executive":
            stream_cmds.extend(["0.04 0.04 0.04 RG", "2.5 w", "50 806 m 545 806 l S"])
        if template in {"modern", "executive", "technical", "creative"}:
            stream_cmds.extend(["1 0.35 0.12 RG", "1.1 w", f"{left} 795 m {right} 795 l S"])
        stream_cmds.append("BT")
        y = 775 if template == "executive" else 782
        for index, (txt, is_head) in enumerate(page_lines):
            font = "/F2" if is_head else "/F1"
            size = (15 if template == "executive" else 13 if template == "creative" else 12) if is_head else (9 if template == "technical" else 10)
            x = left + (145 if template == "creative" else 0)
            if index == 0 and template == "classic":
                x = 190
            elif index == 0 and template in {"minimal", "modern", "executive", "technical"}:
                x = left
            stream_cmds.append(f"{font} {size} Tf")
            stream_cmds.append(f"1 0 0 1 {x} {y} Tm")
            stream_cmds.append(f"({_pdf_escape(txt)}) Tj")
            y -= (13 if template == "technical" else 14 if template == "minimal" else 15)
        stream_cmds.append("ET")
        stream_bytes = "\n".join(stream_cmds).encode("latin-1", errors="replace")

        objects.append(
            f"{pid} 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
            f"/Resources << /Font << /F1 {font_reg_id} 0 R /F2 {font_bold_id} 0 R >> >> "
            f"/Contents {cid} 0 R >>\nendobj\n".encode("ascii")
        )
        objects.append(
            f"{cid} 0 obj\n<< /Length {len(stream_bytes)} >>\nstream\n".encode("ascii")
            + stream_bytes
            + b"\nendstream\nendobj\n"
        )

    out = BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objects:
        offsets.append(out.tell())
        out.write(obj)
    xref_pos = out.tell()
    out.write(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        out.write(f"{off:010d} 00000 n \n".encode("ascii"))
    out.write(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii"))
    return out.getvalue()


def generate_latex_bytes(data: dict) -> tuple[bytes, str]:
    """
    Render resume data into PDF bytes in a concurrency-safe temporary directory.
    Returns (pdf_bytes, engine_used).
    """
    templates_dir = os.path.join(os.path.dirname(__file__), "..", "templates")
    env = Environment(
        loader=FileSystemLoader(templates_dir),
        block_start_string=r"\BLOCK{",
        block_end_string="}",
        variable_start_string=r"\VAR{",
        variable_end_string="}",
        comment_start_string=r"\COMMENT{",
        comment_end_string="}",
    )

    requested_template = str(data.get("template") or "classic").strip().lower()
    template_file = TEMPLATE_MAP.get(requested_template, "classic.tex")
    template = env.get_template(template_file)

    safe_data = clean_data(data)
    rendered_tex = template.render(**safe_data)

    if is_pdflatex_available():
        with tempfile.TemporaryDirectory(prefix="rezoom_pdf_") as tmpdir:
            tex_path = os.path.join(tmpdir, "resume.tex")
            pdf_path = os.path.join(tmpdir, "resume.pdf")
            with open(tex_path, "w", encoding="utf-8") as f:
                f.write(rendered_tex)

            try:
                process = subprocess.run(
                    ["pdflatex", "-interaction=nonstopmode", "-halt-on-error", "resume.tex"],
                    cwd=tmpdir,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    timeout=25,
                )
                if os.path.exists(pdf_path) and os.path.getsize(pdf_path) > 0:
                    with open(pdf_path, "rb") as pf:
                        return pf.read(), "pdflatex"
                log_tail = process.stdout.decode("utf-8", errors="ignore")[-400:]
                logger.warning("pdflatex did not produce PDF (fallback triggered): %s", log_tail)
            except subprocess.TimeoutExpired:
                logger.warning("pdflatex timed out; using pure-Python PDF fallback.")
            except Exception as exc:
                logger.warning("pdflatex execution error (%s); using pure-Python PDF fallback.", type(exc).__name__)

    return _generate_fallback_pdf(data), "fallback"
