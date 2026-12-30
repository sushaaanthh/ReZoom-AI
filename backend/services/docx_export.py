"""
Pure-Python OOXML (.docx) resume exporter using stdlib zipfile + XML escaping.
Requires zero third-party dependencies and produces valid Word-compatible DOCX files.
"""

from io import BytesIO
from xml.sax.saxutils import escape
import zipfile


CONTENT_TYPES_XML = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
</Types>"""

RELS_XML = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>"""


def _p(text: str, bold: bool = False, size_half_pt: int = 21, space_after: int = 80, color: str = "0A0A0A", border_bottom: bool = False, align: str = "left", font: str = "Aptos", border_color: str = "0A0A0A") -> str:
    safe = escape(str(text or ""))
    b_tag = "<w:b/>" if bold else ""
    p_bdr = (
        f'<w:pBdr><w:bottom w:val="single" w:sz="6" w:space="4" w:color="{border_color}"/></w:pBdr>'
        if border_bottom
        else ""
    )
    return (
        f"<w:p>"
        f"<w:pPr><w:jc w:val=\"{align}\"/>{p_bdr}<w:spacing w:after=\"{space_after}\"/></w:pPr>"
        f"<w:r><w:rPr><w:rFonts w:ascii=\"{font}\" w:hAnsi=\"{font}\"/>{b_tag}<w:color w:val=\"{color}\"/><w:sz w:val=\"{size_half_pt}\"/></w:rPr>"
        f"<w:t xml:space=\"preserve\">{safe}</w:t></w:r>"
        f"</w:p>"
    )


def generate_docx_bytes(data: dict) -> bytes:
    paragraphs: list[str] = []
    template = str(data.get("template") or "classic").strip().lower()
    if template not in {"classic", "modern", "minimal", "executive", "technical", "creative"}:
        template = "classic"

    # Keep each export's typography, alignment, density and accent treatment
    # consistent with its corresponding live-preview template.
    config = {
        "classic":   {"header_align": "center", "font": "Georgia", "accent": "0A0A0A", "section_color": "0A0A0A", "name_size": 38, "margin": 1080},
        "modern":    {"header_align": "left",   "font": "Aptos",   "accent": "FF5A1F", "section_color": "FF5A1F", "name_size": 36, "margin": 680},
        "minimal":   {"header_align": "left",   "font": "Aptos",   "accent": "666666", "section_color": "666666", "name_size": 34, "margin": 1220},
        "executive": {"header_align": "left",   "font": "Arial",   "accent": "FF5A1F", "section_color": "0A0A0A", "name_size": 42, "margin": 1080},
        "technical": {"header_align": "left",   "font": "Arial",   "accent": "FF5A1F", "section_color": "0A0A0A", "name_size": 34, "margin": 820},
        "creative":  {"header_align": "left",   "font": "Aptos",   "accent": "FF5A1F", "section_color": "FF5A1F", "name_size": 40, "margin": 680},
    }[template]

    name = (data.get("name") or "Untitled Resume").strip()
    paragraphs.append(_p(name, bold=True, size_half_pt=config["name_size"], space_after=40, color="0A0A0A", align=config["header_align"], font=config["font"]))

    if (data.get("headline") or "").strip():
        paragraphs.append(_p(data["headline"].strip(), bold=True, size_half_pt=22, space_after=40, color=config["accent"], align=config["header_align"], font=config["font"]))

    contact = " | ".join(
        str(p).strip()
        for p in [data.get("email"), data.get("phone"), data.get("location"), data.get("linkedin"), data.get("website")]
        if p and str(p).strip()
    )
    if contact:
        paragraphs.append(_p(contact, size_half_pt=18, space_after=140, color="444444", align=config["header_align"], font=config["font"]))

    def add_heading(title: str):
        paragraphs.append(_p(title.upper(), bold=True, size_half_pt=22 if template != "technical" else 19, space_after=90 if template != "technical" else 55, color=config["section_color"], border_bottom=True, font=config["font"], border_color=config["accent"]))

    if (data.get("summary") or "").strip():
        add_heading("Professional Summary")
        paragraphs.append(_p(data["summary"].strip(), size_half_pt=20, space_after=120))

    exp_list = [e for e in (data.get("experience") or []) if isinstance(e, dict) and (e.get("company") or e.get("role") or e.get("description"))]
    if exp_list:
        add_heading("Work Experience")
        for exp in exp_list:
            role_company = " — ".join(p for p in [exp.get("role"), exp.get("company")] if p)
            dates = " - ".join(p for p in [exp.get("start"), exp.get("end")] if p)
            header = f"{role_company} ({dates})" if dates else role_company
            paragraphs.append(_p(header, bold=True, size_half_pt=21, space_after=30))
            for line in (exp.get("description") or "").splitlines():
                if line.strip():
                    paragraphs.append(_p(line.strip(), size_half_pt=20, space_after=40))
            paragraphs.append(_p("", size_half_pt=10, space_after=40))

    edu_list = [e for e in (data.get("education") or []) if isinstance(e, dict) and (e.get("university") or e.get("degree"))]
    if edu_list:
        add_heading("Education")
        for edu in edu_list:
            dates = " - ".join(p for p in [edu.get("start"), edu.get("end")] if p)
            title = " — ".join(p for p in [edu.get("degree"), edu.get("university")] if p)
            if dates:
                title = f"{title} ({dates})"
            paragraphs.append(_p(title, bold=True, size_half_pt=20, space_after=30))
            meta = " | ".join(
                p for p in [edu.get("city"), edu.get("country"), f"Grades: {edu['grades']}" if edu.get("grades") else ""] if p
            )
            if meta:
                paragraphs.append(_p(meta, size_half_pt=19, space_after=80, color="555555"))

    proj_list = [p for p in (data.get("projects") or []) if isinstance(p, dict) and p.get("name")]
    if proj_list:
        add_heading("Projects")
        for proj in proj_list:
            head = proj["name"] + (f" ({proj['tech']})" if proj.get("tech") else "")
            paragraphs.append(_p(head, bold=True, size_half_pt=20, space_after=30))
            if proj.get("description"):
                paragraphs.append(_p(proj["description"], size_half_pt=20, space_after=80))

    tech_list = [s for s in (data.get("tech_skills") or []) if isinstance(s, dict) and s.get("skills")]
    soft_list = [str(s).strip() for s in (data.get("soft_skills") or []) if str(s).strip()]
    if tech_list or soft_list:
        add_heading("Skills")
        for sk in tech_list:
            paragraphs.append(_p(f"{sk.get('type', 'Skills')}: {sk['skills']}", size_half_pt=20, space_after=40))
        if soft_list:
            paragraphs.append(_p(f"Soft Skills: {', '.join(soft_list)}", size_half_pt=20, space_after=80))

    cert_list = [c for c in (data.get("certifications") or []) if isinstance(c, dict) and c.get("name")]
    if cert_list:
        add_heading("Certifications")
        for c in cert_list:
            line = " — ".join(p for p in [c.get("name"), c.get("issuer"), c.get("date")] if p)
            paragraphs.append(_p(line, size_half_pt=20, space_after=40))

    ach_list = [a for a in (data.get("achievements") or []) if isinstance(a, dict) and a.get("title")]
    if ach_list:
        add_heading("Achievements")
        for a in ach_list:
            line = " — ".join(p for p in [a.get("title"), a.get("description"), a.get("date")] if p)
            paragraphs.append(_p(line, size_half_pt=20, space_after=40))

    lang_list = [l for l in (data.get("languages") or []) if isinstance(l, dict) and l.get("name")]
    if lang_list:
        add_heading("Languages")
        paragraphs.append(
            _p(
                ", ".join(
                    f"{l['name']} ({l['proficiency']})" if l.get("proficiency") else l["name"]
                    for l in lang_list
                ),
                size_half_pt=20,
                space_after=80,
            )
        )

    for custom in data.get("custom_sections") or []:
        if isinstance(custom, dict) and custom.get("title"):
            items = [i for i in (custom.get("items") or []) if isinstance(i, dict) and (i.get("title") or i.get("description"))]
            if items:
                add_heading(custom["title"])
                for item in items:
                    head = " — ".join(p for p in [item.get("title"), item.get("subtitle"), item.get("date")] if p)
                    if head:
                        paragraphs.append(_p(head, bold=True, size_half_pt=20, space_after=30))
                    if item.get("description"):
                        paragraphs.append(_p(item["description"], size_half_pt=20, space_after=60))

    document_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{''.join(paragraphs)}<w:sectPr><w:pgSz w:w=\"11906\" w:h=\"16838\"/><w:pgMar w:top=\"900\" w:right=\"{config['margin']}\" w:bottom=\"900\" w:left=\"{config['margin']}\" w:header=\"420\" w:footer=\"420\" w:gutter=\"0\"/></w:sectPr></w:body>"
        "</w:document>"
    )

    buf = BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", CONTENT_TYPES_XML)
        zf.writestr("_rels/.rels", RELS_XML)
        zf.writestr("word/document.xml", document_xml)
    return buf.getvalue()
