"""
backend/services/matcher.py
----------------------------
ATS Scoring, Job Description Matcher, and Skill Gap Analysis Engine — ReZoom AI v3

Design principles:
1. Centralized Groq AI client (no hardcoded retired models).
2. Python performs ALL scoring math — no LLM math.
3. Supports BOTH full Job Description Matching + Skill Gap Analysis AND standalone
   Resume ATS Audit when no JD is supplied.
4. Returns honest, transparent estimates with explicit disclaimer that ATS scores
   are heuristic estimates, not guarantees of passing employer screening systems.
"""

import json
import logging
import math
import re

from services.ai_client import AIServiceError, chat_json

logger = logging.getLogger("rezoom.matcher")

ATS_DISCLAIMER = (
    "Estimate Notice: ATS compatibility scores are algorithmic estimates based on "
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


def _extract_jd_requirements(job_desc: str) -> dict:
    prompt = (
        "You are a strict data-extraction bot. "
        "Read the Job Description below and extract ONLY what is explicitly "
        "stated or strongly implied.\n\n"
        "Return EXACT JSON:\n"
        "{\n"
        '  "jd_req_years": <integer — minimum years of experience, 0 if fresher/unspecified>,\n'
        '  "jd_keywords": [<up to 12 core domain concepts e.g. "Agile", "Microservices">],\n'
        '  "jd_skills":   [<up to 18 hard tools/languages e.g. "Python", "AWS", "C++">],\n'
        '  "role_focus":  "<short role title or focus area>"\n'
        "}\n\n"
        f"Job Description:\n{job_desc[:7000]}"
    )

    parsed = chat_json(
        system_prompt="Output pure JSON only. No markdown fences. No preamble.",
        user_prompt=prompt,
        temperature=0.0,
        max_tokens=700,
    )

    try:
        req_years = int(parsed.get("jd_req_years", 0) or 0)
    except (TypeError, ValueError):
        req_years = 0

    return {
        "jd_req_years": max(0, req_years),
        "jd_keywords": [str(k).strip() for k in (parsed.get("jd_keywords") or []) if str(k).strip()],
        "jd_skills": [str(s).strip() for s in (parsed.get("jd_skills") or []) if str(s).strip()],
        "role_focus": str(parsed.get("role_focus") or "").strip(),
    }


def _experience_score(estimated: float, required: int) -> tuple[float, str | None]:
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
    """Evaluate formatting, contact completeness, weak sections, and quantitative signal."""
    violations: list[str] = []
    weak_sections: list[dict] = []
    recommendations: list[str] = []
    fmt_pts = 15.0

    def _non_empty(key: str) -> bool:
        val = resume.get(key)
        return isinstance(val, list) and len(val) > 0

    if not (resume.get("name") or "").strip() or not (resume.get("email") or "").strip():
        fmt_pts -= 3.0
        violations.append("CONTACT: Full name or email address is missing.")
        weak_sections.append({"section": "Personal Info", "issue": "Missing name or email", "severity": "high"})

    if not _non_empty("education"):
        fmt_pts -= 4.0
        violations.append("FORMATTING: 'Education' section is missing or empty.")
        weak_sections.append({"section": "Education", "issue": "No education entries found", "severity": "medium"})

    if not _non_empty("experience"):
        fmt_pts -= 4.0
        violations.append("FORMATTING: 'Work Experience' section is missing or empty.")
        weak_sections.append({"section": "Work Experience", "issue": "No work experience entries", "severity": "high"})

    if not _non_empty("tech_skills"):
        fmt_pts -= 4.0
        violations.append("FORMATTING: 'Skills' section is missing or empty.")
        weak_sections.append({"section": "Skills", "issue": "No technical skills listed", "severity": "high"})

    summary = (resume.get("summary") or "").strip()
    if len(summary) < 30:
        weak_sections.append({"section": "Professional Summary", "issue": "Summary is missing or under 30 characters", "severity": "medium"})
        recommendations.append("Add a concise 2–3 sentence professional summary highlighting your domain focus and strengths.")

    exp_list = resume.get("experience") or []
    has_numbers = False
    for entry in exp_list:
        if isinstance(entry, dict):
            desc = (entry.get("description") or "").strip()
            if re.search(r"\d+%|\$\d+|\d+\+", desc):
                has_numbers = True
            if len(desc) < 40:
                weak_sections.append(
                    {
                        "section": f"Experience ({entry.get('company') or 'Role'})",
                        "issue": "Role description is brief; consider expanding key responsibilities and outcomes.",
                        "severity": "medium",
                    }
                )
    if exp_list and not has_numbers:
        recommendations.append(
            "Where accurate, quantify outcomes in your experience bullets (e.g., latency reduced, users served, cycle time saved)."
        )

    return {
        "fmt_pts": max(0.0, fmt_pts),
        "violations": violations,
        "weak_sections": weak_sections,
        "recommendations": recommendations,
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
                    "matched_terms": hits[:8],
                }
            )
    return relevant


def calculate_match(resume_data, job_desc: str, filename: str = "resume") -> dict:
    """
    Comprehensive ATS compatibility + Job Description Matcher + Skill Gap Analysis.
    Works with OR without a Job Description.
    """
    resume = _safe_parse_resume(resume_data)
    audit = _audit_structure(resume)
    fmt_pts = audit["fmt_pts"]
    violations = list(audit["violations"])
    weak_sections = list(audit["weak_sections"])
    recommendations = list(audit["recommendations"])

    clean_jd = (job_desc or "").strip()

    # Standalone ATS audit mode when no JD is supplied
    if len(clean_jd) < 15:
        richness = _richness_bonus(resume)
        exp_count = len(resume.get("experience") or [])
        proj_count = len(resume.get("projects") or [])
        skill_count = len(resume.get("tech_skills") or [])

        completeness_pts = min(40.0, (exp_count * 12.0) + (proj_count * 6.0) + (skill_count * 6.0))
        summary_pts = 15.0 if len((resume.get("summary") or "").strip()) >= 40 else 5.0
        quant_pts = 15.0 if not any("quantify" in r.lower() for r in recommendations) else 6.0
        standalone_score = max(0, min(100, int(round(fmt_pts + richness + completeness_pts + summary_pts + quant_pts))))

        recommendations.append(
            "Paste a target Job Description to unlock keyword alignment, match percentage, and skill gap analysis."
        )

        return {
            "mode": "ats_audit",
            "score": standalone_score,
            "breakdown": {
                "formatting": round((fmt_pts / 15.0) * 100),
                "keywords": None,
                "experience": round(min(100, exp_count * 35)),
                "content_depth": round(min(100, ((richness + summary_pts) / 20.0) * 100)),
            },
            "matched_keywords": [],
            "matched_skills": [],
            "missing_keywords": [],
            "missing_skills": [],
            "keyword_coverage_pct": None,
            "rule_violations": violations,
            "weak_sections": weak_sections,
            "relevant_experience": [],
            "recommendations": recommendations,
            "disclaimer": ATS_DISCLAIMER,
        }

    # Full Job Description Match Mode
    try:
        jd = _extract_jd_requirements(clean_jd)
    except AIServiceError:
        raise
    except Exception as exc:
        logger.error("LLM extraction failed for '%s': %s", filename, exc)
        raise AIServiceError("Failed to analyze the job description.", code="JD_EXTRACTION_FAILED") from exc

    req_years = jd["jd_req_years"]
    jd_kws = jd["jd_keywords"]
    jd_skills = jd["jd_skills"]
    jd_has_content = (len(jd_kws) + len(jd_skills)) > 0

    resume_text_lower = json.dumps(resume, ensure_ascii=False).lower()

    matched_kws: list[str] = []
    unmatched_kws: list[str] = []
    matched_skills: list[str] = []
    unmatched_skills: list[str] = []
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

    richness = _richness_bonus(resume)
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

    final_score = max(0, min(100, int(round(raw_score))))
    coverage_pct = round((total_matched / total_req) * 100) if total_req > 0 else 0

    if unmatched_skills:
        recommendations.append(
            f"Skill Gap: The role lists {', '.join(unmatched_skills[:5])}. Only add skills you genuinely possess or have used in projects; avoid fabricating qualifications."
        )
    if unmatched_kws:
        recommendations.append(
            f"Domain Framing: Consider reflecting genuine experience related to {', '.join(unmatched_kws[:4])} in your summary or project bullets if applicable."
        )

    relevant_exp = _find_relevant_experience(resume, jd_kws + jd_skills)

    logger.info(
        "[ATS] file='%s' score=%d coverage=%d%% matched=%d/%d",
        filename,
        final_score,
        coverage_pct,
        total_matched,
        total_req,
    )

    return {
        "mode": "jd_match",
        "role_focus": jd["role_focus"],
        "score": final_score,
        "breakdown": {
            "formatting": round((fmt_pts / 15.0) * 100),
            "keywords": coverage_pct,
            "experience": round((exp_pts / 20.0) * 100),
            "content_depth": round((richness / 5.0) * 100),
        },
        "matched_keywords": matched_kws,
        "matched_skills": matched_skills,
        "missing_keywords": missing_keywords_labels,
        "missing_skills": unmatched_skills,
        "missing_concepts": unmatched_kws,
        "keyword_coverage_pct": coverage_pct,
        "rule_violations": violations,
        "weak_sections": weak_sections,
        "relevant_experience": relevant_exp,
        "recommendations": recommendations,
        "disclaimer": ATS_DISCLAIMER,
    }
