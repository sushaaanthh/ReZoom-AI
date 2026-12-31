"""
backend/services/matcher.py
----------------------------
Unified ATS Compatibility + Job Description Matcher + Skill Gap Analysis Engine — ReZoom AI v4

Computes:
1. Standalone ATS compatibility score (structure, formatting, completeness, depth)
2. Job description match score (weighted keyword & skill overlap + alias matching + experience/education relevance)
3. Detailed resume quality analysis (formatting issues, weak sections, missing information, keyword optimization, content improvements)
4. Explicit job description comparison (required skills, found skills, missing skills, relevant experience)
5. Strengths & weaknesses lists with transparent heuristic disclaimers.
"""

import json
import logging
import math
import re

from services.ai_client import AIServiceError, chat_json

logger = logging.getLogger("rezoom.matcher")

ATS_DISCLAIMER = (
    "Estimate Notice: ATS compatibility and match scores are algorithmic estimates based on "
    "keyword matching, section structure, and experience heuristics—not guarantees "
    "of passing an employer's screening system."
)

_ALIASES: dict[str, list[str]] = {
    "javascript": ["js"],
    "typescript": ["ts"],
    "python": ["py"],
    "c++": ["cpp", "c plus plus"],
    "c#": ["csharp", "c sharp"],
    ".net": ["dotnet", "dot net"],
    "golang": ["go"],
    "kotlin": ["kt"],
    "react": ["reactjs", "react.js"],
    "vue": ["vuejs", "vue.js"],
    "angular": ["angularjs"],
    "node.js": ["nodejs", "node"],
    "next.js": ["nextjs"],
    "express": ["expressjs", "express.js"],
    "postgresql": ["postgres", "psql"],
    "mongodb": ["mongo"],
    "mysql": ["my sql"],
    "microsoft sql server": ["mssql", "sql server"],
    "redis": ["redis cache"],
    "amazon web services": ["aws"],
    "google cloud platform": ["gcp", "google cloud"],
    "microsoft azure": ["azure"],
    "kubernetes": ["k8s"],
    "docker": ["dockerfile", "containerization"],
    "ci/cd": ["cicd", "continuous integration", "continuous deployment"],
    "github actions": ["gh actions"],
    "machine learning": ["ml"],
    "deep learning": ["dl"],
    "natural language processing": ["nlp"],
    "computer vision": ["cv"],
    "tensorflow": ["tf"],
    "pytorch": ["torch"],
    "large language models": ["llm", "llms"],
    "rest apis": ["rest", "restful", "restful apis", "rest api"],
    "graphql": ["graph ql"],
    "microservices": ["micro services", "micro-services"],
    "object oriented programming": ["oop", "oops"],
    "test driven development": ["tdd"],
    "agile": ["scrum", "kanban"],
    "sql": ["structured query language"],
}

_ALIAS_REVERSE: dict[str, str] = {}
for _canonical, _syns in _ALIASES.items():
    for _syn in _syns:
        _ALIAS_REVERSE[_syn.lower()] = _canonical.lower()


def _safe_parse_resume(resume_data) -> dict:
    if isinstance(resume_data, dict):
        return resume_data
    if isinstance(resume_data, str):
        try:
            parsed = json.loads(resume_data)
            if isinstance(parsed, dict):
                return parsed
        except (json.JSONDecodeError, ValueError) as exc:
            logger.warning("Could not parse resume_data string: %s", exc)
    return {}


def _exact_match(term: str, text: str) -> bool:
    t = term.strip().lower()
    if not t or not text:
        return False
    escaped = re.escape(t)
    has_special = bool(re.search(r"[^a-z0-9]", t))
    pattern = (
        r"(?<![a-z0-9])" + escaped + r"(?![a-z0-9])"
        if has_special
        else r"\b" + escaped + r"\b"
    )
    return bool(re.search(pattern, text))


def _term_found(term: str, text: str) -> tuple[bool, str]:
    t_lower = term.strip().lower()
    if _exact_match(t_lower, text):
        return True, "exact"
    for alias in _ALIASES.get(t_lower, []):
        if _exact_match(alias, text):
            return True, "alias"
    canonical = _ALIAS_REVERSE.get(t_lower)
    if canonical and _exact_match(canonical, text):
        return True, "alias"
    return False, "none"


def _extract_jd_requirements(job_desc: str, job_title: str = "") -> dict:
    title_hint = f"Target Job Title: {job_title}\n" if job_title.strip() else ""
    prompt = (
        "You are a strict data-extraction bot. "
        "Read the Job Description below and extract ONLY what is explicitly "
        "stated or strongly implied.\n\n"
        "Return EXACT JSON:\n"
        "{\n"
        '  "jd_req_years": <integer — minimum years of experience, 0 if fresher/unspecified>,\n'
        '  "jd_req_education": "<short degree/education expectation or empty string>",\n'
        '  "jd_keywords": [<up to 12 core domain concepts e.g. "Agile", "Microservices">],\n'
        '  "jd_skills":   [<up to 18 hard tools/languages e.g. "Python", "AWS", "C++">],\n'
        '  "role_focus":  "<short role title or focus area>"\n'
        "}\n\n"
        f"{title_hint}Job Description:\n{job_desc[:7000]}"
    )

    parsed = chat_json(
        system_prompt="Output pure JSON only. No markdown fences. No preamble.",
        user_prompt=prompt,
        temperature=0.0,
        max_tokens=750,
    )

    try:
        req_years = int(parsed.get("jd_req_years", 0) or 0)
    except (TypeError, ValueError):
        req_years = 0

    return {
        "jd_req_years": max(0, req_years),
        "jd_req_education": str(parsed.get("jd_req_education") or "").strip(),
        "jd_keywords": [str(k).strip() for k in (parsed.get("jd_keywords") or []) if str(k).strip()],
        "jd_skills": [str(s).strip() for s in (parsed.get("jd_skills") or []) if str(s).strip()],
        "role_focus": str(parsed.get("role_focus") or job_title or "").strip(),
    }


_MONTH_LOOKUP = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7,
    "july": 7, "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}


def _parse_resume_month(value: str, *, is_end: bool = False) -> int | None:
    """Parse common resume date formats into a sortable month index."""
    import re
    from datetime import datetime, timezone

    raw = str(value or "").strip().lower().replace(".", "")
    if not raw:
        return None
    if raw in {"present", "current", "now", "ongoing"}:
        now = datetime.now(timezone.utc)
        return now.year * 12 + now.month - 1

    month_year = re.fullmatch(r"([a-z]+)\s+(\d{4})", raw)
    if month_year and month_year.group(1) in _MONTH_LOOKUP:
        return int(month_year.group(2)) * 12 + _MONTH_LOOKUP[month_year.group(1)] - 1

    year_month = re.fullmatch(r"(\d{4})[-/](\d{1,2})", raw)
    if year_month:
        month = int(year_month.group(2))
        if 1 <= month <= 12:
            return int(year_month.group(1)) * 12 + month - 1

    month_year_numeric = re.fullmatch(r"(\d{1,2})[-/](\d{4})", raw)
    if month_year_numeric:
        month = int(month_year_numeric.group(1))
        if 1 <= month <= 12:
            return int(month_year_numeric.group(2)) * 12 + month - 1

    year_only = re.fullmatch(r"\d{4}", raw)
    if year_only:
        year = int(raw)
        return year * 12 + (11 if is_end else 0)
    return None


def _estimate_experience_years(experience: list) -> float | None:
    """Estimate non-overlapping experience duration only from explicit dates."""
    intervals = []
    for entry in experience or []:
        if not isinstance(entry, dict):
            continue
        start = _parse_resume_month(entry.get("start"))
        end = _parse_resume_month(entry.get("end"), is_end=True)
        if start is None or end is None or end < start:
            continue
        intervals.append((start, end))

    if not intervals:
        return None

    intervals.sort()
    merged = []
    for start, end in intervals:
        if merged and start <= merged[-1][1] + 1:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))

    total_months = sum(end - start + 1 for start, end in merged)
    return round(total_months / 12.0, 1)


def _experience_score(estimated: float | None, required: int) -> tuple[float, str | None]:
    if required <= 0:
        return 20.0, None
    if estimated is None:
        return 10.0, "EXPERIENCE: Duration could not be estimated because role dates are missing or unrecognized. Add start and end dates for a more reliable comparison."
    ratio = estimated / required
    if ratio >= 1.00:
        return 20.0, None
    if ratio >= 0.75:
        return 16.0, f"EXPERIENCE: JD prefers ~{required} yr(s); resume shows ~{estimated:.1f} yr(s) (minor gap)."
    if ratio >= 0.50:
        return 11.0, f"EXPERIENCE DEFICIT: JD requires ~{required} yr(s); resume shows ~{estimated:.1f} yr(s)."
    if ratio >= 0.25:
        return 6.0, f"EXPERIENCE DEFICIT: JD requires ~{required} yr(s); resume shows ~{estimated:.1f} yr(s) — significant gap."
    return 2.0, f"SEVERE EXPERIENCE GAP: JD requires ~{required} yr(s); resume shows ~{estimated:.1f} yr(s)."



    if required <= 0:
        return 20.0, None
    ratio = estimated / required
    if ratio >= 1.00:
        return 20.0, None
    if ratio >= 0.75:
        return 16.0, f"EXPERIENCE: JD prefers ~{required} yr(s); resume shows ~{estimated:.1f} yr(s) (minor gap)."
    if ratio >= 0.50:
        return 11.0, f"EXPERIENCE DEFICIT: JD requires ~{required} yr(s); resume shows ~{estimated:.1f} yr(s)."
    if ratio >= 0.25:
        return 6.0, f"EXPERIENCE DEFICIT: JD requires ~{required} yr(s); resume shows ~{estimated:.1f} yr(s) — significant gap."
    return 2.0, f"SEVERE EXPERIENCE GAP: JD requires ~{required} yr(s); resume shows ~{estimated:.1f} yr(s)."


def _richness_bonus(resume: dict) -> float:
    bonus = 0.0
    for entry in (resume.get("experience") or [])[:4]:
        if isinstance(entry, dict):
            desc = str(entry.get("description", "") or entry.get("summary", ""))
            if len(desc.strip()) > 30:
                bonus += 0.5
    skills = resume.get("tech_skills") or []
    if isinstance(skills, list):
        bonus += min(2.0, len(skills) * 0.25)
    summary = resume.get("summary") or ""
    if isinstance(summary, str) and len(summary.strip()) > 20:
        bonus += 1.0
    return min(5.0, bonus)


def _audit_structure(resume: dict) -> dict:
    """Evaluate formatting, missing info, weak sections, strengths, and quantitative signal."""
    formatting_issues: list[str] = []
    missing_information: list[str] = []
    weak_sections: list[dict] = []
    recommendations: list[str] = []
    strengths: list[str] = []
    fmt_pts = 15.0

    def _has_entries(key: str) -> bool:
        val = resume.get(key)
        if not isinstance(val, list):
            return False
        return any(
            isinstance(item, dict) and any(str(v or "").strip() for v in item.values())
            for item in val
        )

    if not (resume.get("name") or "").strip():
        fmt_pts -= 2.0
        missing_information.append("Full name is missing from Personal Information.")
        formatting_issues.append("Header lacks a candidate full name.")
    if not (resume.get("email") or "").strip():
        fmt_pts -= 2.0
        missing_information.append("Email address is missing.")
        formatting_issues.append("Contact header lacks an email address.")
    if not (resume.get("phone") or "").strip() and not (resume.get("linkedin") or "").strip():
        missing_information.append("Neither phone number nor LinkedIn profile URL is listed.")

    if (resume.get("name") or "").strip() and (resume.get("email") or "").strip():
        strengths.append("Contact header includes clear candidate identity and email.")

    if not _has_entries("education"):
        fmt_pts -= 3.5
        formatting_issues.append("Education section is missing or empty.")
        missing_information.append("No education credentials listed.")
        weak_sections.append({"section": "Education", "issue": "No education entries found", "severity": "medium"})
    else:
        strengths.append("Structured education history is present.")

    if not _has_entries("experience"):
        fmt_pts -= 4.0
        formatting_issues.append("Work Experience section is missing or empty.")
        missing_information.append("No work experience entries listed.")
        weak_sections.append({"section": "Work Experience", "issue": "No work experience entries", "severity": "high"})
    else:
        strengths.append("Work experience entries are structured clearly.")

    if not _has_entries("tech_skills"):
        fmt_pts -= 3.5
        formatting_issues.append("Technical Skills section is missing or empty.")
        missing_information.append("No categorized technical skills found.")
        weak_sections.append({"section": "Skills", "issue": "No technical skills listed", "severity": "high"})
    else:
        strengths.append("Technical skills are grouped for ATS parsing.")

    summary = (resume.get("summary") or "").strip()
    if len(summary) < 30:
        missing_information.append("Professional Summary is missing or under 30 characters.")
        weak_sections.append({"section": "Professional Summary", "issue": "Summary is missing or too brief", "severity": "medium"})
        recommendations.append("Add a concise 2–3 sentence professional summary highlighting your domain focus and strengths.")
    else:
        strengths.append("Professional summary establishes context upfront.")

    exp_list = [e for e in (resume.get("experience") or []) if isinstance(e, dict) and (e.get("company") or e.get("role") or e.get("description"))]
    has_numbers = False
    for entry in exp_list:
        desc = (entry.get("description") or "").strip()
        if re.search(r"\d+%|\$\d+|\d+\+|\d+x", desc, flags=re.IGNORECASE):
            has_numbers = True
        if len(desc) < 40:
            weak_sections.append(
                {
                    "section": f"Experience ({entry.get('company') or entry.get('role') or 'Role'})",
                    "issue": "Role description is brief; consider expanding key responsibilities and measurable outcomes.",
                    "severity": "medium",
                }
            )
    if exp_list and has_numbers:
        strengths.append("Experience bullets include measurable impact or numeric scope.")
    elif exp_list:
        recommendations.append(
            "Where accurate, quantify outcomes in your experience bullets (e.g., latency reduced, users served, cycle time saved)."
        )

    return {
        "fmt_pts": max(0.0, fmt_pts),
        "formatting_issues": formatting_issues,
        "missing_information": missing_information,
        "weak_sections": weak_sections,
        "recommendations": recommendations,
        "strengths": strengths,
    }


def _evaluate_education_relevance(resume: dict, req_education: str = "") -> dict:
    edu_entries = [
        e for e in (resume.get("education") or [])
        if isinstance(e, dict) and ((e.get("university") or "").strip() or (e.get("degree") or "").strip())
    ]
    degrees = [
        " — ".join(p for p in [e.get("degree"), e.get("university")] if p)
        for e in edu_entries
    ]
    if not edu_entries:
        return {
            "score_pct": 0 if req_education else 20,
            "has_education": False,
            "degrees": [],
            "required": req_education,
            "summary": "No formal education entries recorded in this resume.",
        }

    if not req_education:
        return {
            "score_pct": 90,
            "has_education": True,
            "degrees": degrees,
            "required": "",
            "summary": f"{len(edu_entries)} education credential(s) documented.",
        }

    edu_blob = json.dumps(edu_entries, ensure_ascii=False).lower()
    req_tokens = [t for t in re.findall(r"[a-z0-9+.#]+", req_education.lower()) if len(t) > 2]
    matched = [t for t in req_tokens if t in edu_blob]
    ratio = (len(matched) / len(req_tokens)) if req_tokens else 1.0
    score_pct = max(55, min(100, int(round(55 + ratio * 45))))
    return {
        "score_pct": score_pct,
        "has_education": True,
        "degrees": degrees,
        "required": req_education,
        "summary": f"Matches {len(matched)}/{len(req_tokens)} education signals against '{req_education}'." if req_tokens else "Education credentials present.",
    }


def _find_relevant_experience(resume: dict, jd_terms: list[str]) -> list[dict]:
    relevant = []
    if not jd_terms:
        return relevant
    for idx, entry in enumerate(resume.get("experience") or []):
        if not isinstance(entry, dict):
            continue
        blob = f"{entry.get('company', '')} {entry.get('role', '')} {entry.get('description', '')}".lower()
        hits = [term for term in jd_terms if _term_found(term, blob)[0]]
        if hits:
            relevant.append(
                {
                    "index": idx,
                    "company": entry.get("company") or entry.get("role") or f"Role {idx + 1}",
                    "role": entry.get("role") or "",
                    "matched_terms": hits[:10],
                }
            )
    return relevant


def _compute_ats_score(resume: dict, audit: dict, richness: float) -> int:
    fmt_pts = audit["fmt_pts"]
    exp_count = len([e for e in (resume.get("experience") or []) if isinstance(e, dict) and (e.get("company") or e.get("description"))])
    proj_count = len([p for p in (resume.get("projects") or []) if isinstance(p, dict) and p.get("name")])
    skill_count = len([s for s in (resume.get("tech_skills") or []) if isinstance(s, dict) and s.get("skills")])

    completeness_pts = min(40.0, (exp_count * 12.0) + (proj_count * 6.0) + (skill_count * 6.0))
    summary_pts = 15.0 if len((resume.get("summary") or "").strip()) >= 40 else 5.0
    quant_pts = 15.0 if any("measurable impact" in s.lower() for s in audit["strengths"]) else 6.0
    return max(0, min(100, int(round(fmt_pts + richness + completeness_pts + summary_pts + quant_pts))))


def calculate_match(resume_data, job_desc: str, filename: str = "resume", job_title: str = "") -> dict:
    """
    Unified ATS compatibility + Job Description Matcher + Skill Gap Analysis.
    Works with OR without a Job Description.
    """
    resume = _safe_parse_resume(resume_data)
    audit = _audit_structure(resume)
    fmt_pts = audit["fmt_pts"]
    richness = _richness_bonus(resume)

    formatting_issues = list(audit["formatting_issues"])
    missing_information = list(audit["missing_information"])
    weak_sections = list(audit["weak_sections"])
    recommendations = list(audit["recommendations"])
    strengths = list(audit["strengths"])
    violations = list(formatting_issues)

    ats_score = _compute_ats_score(resume, audit, richness)
    clean_jd = (job_desc or "").strip()
    clean_title = (job_title or "").strip()

    # Standalone ATS-only mode when no JD is supplied
    if len(clean_jd) < 15:
        edu_rel = _evaluate_education_relevance(resume)
        exp_count = len([e for e in (resume.get("experience") or []) if isinstance(e, dict) and (e.get("company") or e.get("description"))])
        recommendations.append(
            "Paste a target Job Description above to unlock job match percentage, required vs. found skills, and skill gap analysis."
        )
        return {
            "mode": "ats_audit",
            "job_title": clean_title or "General ATS Compatibility Audit",
            "role_focus": clean_title or "General ATS Compatibility Audit",
            "score": ats_score,
            "ats_score": ats_score,
            "jd_match_score": None,
            "breakdown": {
                "formatting": round((fmt_pts / 15.0) * 100),
                "keywords": None,
                "experience": round(min(100, exp_count * 35)),
                "education": edu_rel["score_pct"],
                "content_depth": round(min(100, ((richness + (15.0 if len((resume.get("summary") or "").strip()) >= 40 else 5.0)) / 20.0) * 100)),
            },
            "required_skills": [],
            "matched_keywords": [],
            "matched_skills": [],
            "relevant_skills": [],
            "missing_keywords": [],
            "missing_skills": [],
            "missing_concepts": [],
            "keyword_coverage_pct": None,
            "experience_relevance": {
                "score_pct": round(min(100, exp_count * 35)),
                "estimated_years": float(exp_count),
                "required_years": 0,
                "summary": f"{exp_count} experience entry/entries evaluated without a target JD.",
                "matching_roles": [],
            },
            "education_relevance": edu_rel,
            "formatting_issues": formatting_issues,
            "missing_information": missing_information,
            "weak_sections": weak_sections,
            "rule_violations": violations,
            "relevant_experience": [],
            "keyword_optimization_opportunities": [],
            "recommendations": recommendations,
            "strengths": strengths,
            "disclaimer": ATS_DISCLAIMER,
        }

    # Full JD Match + ATS Analysis
    try:
        jd = _extract_jd_requirements(clean_jd, job_title=clean_title)
    except AIServiceError:
        raise
    except Exception as exc:
        logger.error("LLM extraction failed for '%s': %s", filename, exc)
        raise AIServiceError("Failed to analyze the job description.", code="JD_EXTRACTION_FAILED") from exc

    req_years = jd["jd_req_years"]
    req_edu = jd["jd_req_education"]
    jd_kws = jd["jd_keywords"]
    jd_skills = jd["jd_skills"]
    required_skills_all = list(dict.fromkeys(jd_skills + jd_kws))
    jd_has_content = (len(jd_kws) + len(jd_skills)) > 0

    resume_text_lower = json.dumps(resume, ensure_ascii=False).lower()

    matched_kws: list[str] = []
    unmatched_kws: list[str] = []
    matched_skills: list[str] = []
    unmatched_skills: list[str] = []
    alias_matches: list[tuple[str, str]] = []
    missing_keywords_labels: list[str] = []

    score = fmt_pts
    kw_score = 0.0
    skill_score = 0.0

    if not jd_has_content:
        violations.append("WARNING: No specific technical requirements could be extracted from this Job Description.")
    else:
        earned_w_kws = 0.0
        total_w_kws = 1.0
        if jd_kws:
            w_kws = [1.0 + 0.5 * math.exp(-i / 3) for i in range(len(jd_kws))]
            total_w_kws = sum(w_kws)
            for i, kw in enumerate(jd_kws):
                found, mtype = _term_found(kw, resume_text_lower)
                if found:
                    matched_kws.append(kw)
                    earned_w_kws += w_kws[i] * (1.0 if mtype == "exact" else 0.80)
                    if mtype == "alias":
                        alias_matches.append((kw, "alias"))
                else:
                    unmatched_kws.append(kw)
                    missing_keywords_labels.append(f"Concept: {kw}")
            kw_score = (earned_w_kws / total_w_kws) * 35.0

        earned_w_sks = 0.0
        total_w_sks = 1.0
        if jd_skills:
            w_sks = [1.0 + 0.5 * math.exp(-i / 4) for i in range(len(jd_skills))]
            total_w_sks = sum(w_sks)
            for i, sk in enumerate(jd_skills):
                found, mtype = _term_found(sk, resume_text_lower)
                if found:
                    matched_skills.append(sk)
                    earned_w_sks += w_sks[i] * (1.0 if mtype == "exact" else 0.80)
                    if mtype == "alias":
                        alias_matches.append((sk, "alias"))
                else:
                    unmatched_skills.append(sk)
                    missing_keywords_labels.append(f"Skill: {sk}")
            skill_score = (earned_w_sks / total_w_sks) * 30.0

        if not jd_kws and jd_skills:
            skill_score = (earned_w_sks / total_w_sks) * 65.0
            kw_score = 0.0
        elif not jd_skills and jd_kws:
            kw_score = (earned_w_kws / total_w_kws) * 65.0
            skill_score = 0.0

        score += kw_score + skill_score

    experience_list = resume.get("experience") or []
    estimated_years = 0.0
    for entry in experience_list:
        if isinstance(entry, dict):
            title_str = f"{entry.get('company', '')} {entry.get('role', '')}".lower()
            if any(w in title_str for w in ("intern", "trainee", "volunteer", "project")):
                estimated_years += 0.5
            else:
                estimated_years += 1.0
        else:
            estimated_years += 0.75

    exp_pts, exp_violation = _experience_score(estimated_years, req_years)
    score += exp_pts
    if exp_violation:
        violations.append(exp_violation)

    score += richness

    raw_score = score
    total_req = len(jd_kws) + len(jd_skills)
    total_matched = len(matched_kws) + len(matched_skills)

    if total_req >= 3:
        relevance_ratio = total_matched / total_req
        if relevance_ratio == 0.0:
            raw_score = min(raw_score, 5.0 + (fmt_pts / 15.0) * 13.0)
            violations.append("FATAL: Resume matches zero extracted technical requirements from this job description.")
        elif relevance_ratio < 0.20:
            multiplier = 0.40 + (relevance_ratio / 0.20) * 0.25
            raw_score = raw_score * multiplier
            violations.append(
                f"RELEVANCE WARNING: Only {total_matched}/{total_req} requirements matched — alignment score suppressed."
            )

    total_missing_count = len(unmatched_kws) + len(unmatched_skills)
    if total_req > 0 and total_missing_count > 0:
        missing_ratio = total_missing_count / total_req
        if raw_score > 55:
            raw_score -= missing_ratio * 18.0

    high_match = total_req > 0 and (total_matched / total_req) >= 0.85
    enough_exp = (req_years <= 0) or (estimated_years >= req_years * 0.9)
    if raw_score > 85:
        if not high_match and not enough_exp:
            raw_score = 72 + (raw_score - 85) * 0.3
        elif not high_match or not enough_exp:
            raw_score = 80 + (raw_score - 85) * 0.4

    if raw_score >= 100 and (len(missing_keywords_labels) > 0 or exp_violation):
        raw_score = 95.0

    jd_match_score = max(0, min(100, int(round(raw_score))))
    coverage_pct = round((total_matched / total_req) * 100) if total_req > 0 else 0

    relevant_skills = list(dict.fromkeys(matched_skills + matched_kws))
    relevant_exp = _find_relevant_experience(resume, required_skills_all)
    edu_rel = _evaluate_education_relevance(resume, req_edu)

    keyword_ops: list[str] = []
    for term, _ in alias_matches[:4]:
        keyword_ops.append(
            f"Exact Terminology: You matched '{term}' via an alias; include the exact JD phrasing '{term}' if accurate for stricter keyword filters."
        )
    if unmatched_kws:
        keyword_ops.append(
            f"Surface genuine experience with {', '.join(unmatched_kws[:4])} in your summary or role bullets where truthful."
        )

    if unmatched_skills:
        recommendations.append(
            f"Skill Gap: The role lists {', '.join(unmatched_skills[:5])}. Only add skills you genuinely possess or have applied in projects; never fabricate qualifications."
        )
    if relevant_skills:
        strengths.append(f"Matched {len(relevant_skills)} of {total_req} required skills & domain terms ({coverage_pct}% coverage).")
    if relevant_exp:
        strengths.append(f"{len(relevant_exp)} work experience role(s) directly align with target job terms.")

    exp_rel_pct = round((exp_pts / 20.0) * 100)
    exp_summary = (
        f"Estimated ~{estimated_years:.1f} yr(s) vs ~{req_years} yr(s) requested."
        if req_years > 0
        else f"~{estimated_years:.1f} yr(s) across {len(experience_list)} role(s); no minimum tenure stated in JD."
    )

    resolved_title = clean_title or jd["role_focus"] or filename

    logger.info(
        "[ATS+JD] file='%s' title='%s' ats=%d jd_match=%d coverage=%d%% matched=%d/%d",
        filename,
        resolved_title,
        ats_score,
        jd_match_score,
        coverage_pct,
        total_matched,
        total_req,
    )

    return {
        "mode": "jd_match",
        "job_title": resolved_title,
        "role_focus": resolved_title,
        "score": jd_match_score,
        "ats_score": ats_score,
        "jd_match_score": jd_match_score,
        "breakdown": {
            "formatting": round((fmt_pts / 15.0) * 100),
            "keywords": coverage_pct,
            "experience": exp_rel_pct,
            "education": edu_rel["score_pct"],
            "content_depth": round((richness / 5.0) * 100),
        },
        "required_skills": required_skills_all,
        "matched_keywords": matched_kws,
        "matched_skills": matched_skills,
        "relevant_skills": relevant_skills,
        "missing_keywords": missing_keywords_labels,
        "missing_skills": unmatched_skills,
        "missing_concepts": unmatched_kws,
        "keyword_coverage_pct": coverage_pct,
        "experience_relevance": {
            "score_pct": exp_rel_pct,
            "estimated_years": estimated_years,
            "required_years": req_years,
            "summary": exp_summary,
            "matching_roles": relevant_exp,
        },
        "education_relevance": edu_rel,
        "formatting_issues": formatting_issues,
        "missing_information": missing_information,
        "weak_sections": weak_sections,
        "rule_violations": violations,
        "relevant_experience": relevant_exp,
        "keyword_optimization_opportunities": keyword_ops,
        "recommendations": recommendations,
        "strengths": strengths,
        "disclaimer": ATS_DISCLAIMER,
    }
