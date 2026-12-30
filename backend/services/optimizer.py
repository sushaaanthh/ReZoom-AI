"""
AI Resume Optimizer & Writing Assistant Service.
Uses centralized Groq configuration and strictly prevents fabricating facts.
"""

import json
import logging

from services.ai_client import chat_json

logger = logging.getLogger("rezoom.optimizer")


def optimize_resume_content(parsed_data: dict, job_desc: str) -> dict:
    """
    Legacy/direct optimizer returning reordered and refined experience, tech_skills, soft_skills.
    Preserves zero-fabrication constraints.
    """
    jd_text = (job_desc or "").strip() or "General software/professional industry clarity and ATS best practices."
    prompt_content = f"""
You are an AI Resume Optimization Agent.

Your job is to ANALYZE, SCORE, RANK, and RESTRUCTURE existing resume content for the target Job Description.

### STRICT ZERO-FABRICATION RULES
- DO NOT invent tools, companies, job titles, dates, metrics, or responsibilities.
- DO NOT add skills not already mentioned or clearly demonstrated in the input data.
- Improve action verbs, clarity, and relevance ordering ONLY using facts in the input.

### OUTPUT FORMAT (STRICT JSON ONLY)
{{
    "experience": [
        {{
            "company": "Company Name & Role",
            "role": "Role Title if separate",
            "start": "Date",
            "end": "Date",
            "description": "Rewritten bullet points ordered by relevance, separated by \\n"
        }}
    ],
    "tech_skills": [
        {{
            "type": "Category Name",
            "skills": "Skill1, Skill2, Skill3"
        }}
    ],
    "soft_skills": ["Skill 1", "Skill 2"]
}}

JOB DESCRIPTION:
{jd_text[:6000]}

RESUME DATA:
Experience: {json.dumps(parsed_data.get('experience', []), ensure_ascii=False)}
Tech Skills: {json.dumps(parsed_data.get('tech_skills', []), ensure_ascii=False)}
Soft Skills: {json.dumps(parsed_data.get('soft_skills', []), ensure_ascii=False)}
"""
    result = chat_json(
        system_prompt="You are a strict JSON generator. Output ONLY valid JSON. Never fabricate facts.",
        user_prompt=prompt_content,
        temperature=0.1,
        max_tokens=2500,
    )
    return {
        "experience": result.get("experience", parsed_data.get("experience", [])),
        "tech_skills": result.get("tech_skills", parsed_data.get("tech_skills", [])),
        "soft_skills": result.get("soft_skills", parsed_data.get("soft_skills", [])),
    }


def generate_optimization_suggestions(resume_data: dict, job_desc: str = "") -> dict:
    """
    Produce granular, user-reviewable optimization suggestions (accept/reject individually).
    Never invents numbers or credentials; uses [X%] placeholders when suggesting quantification.
    """
    jd_section = (job_desc or "").strip()
    jd_context = jd_section[:5000] if jd_section else "No target job description provided — focus on general impact, action verbs, clarity, and ATS readability."

    prompt = f"""
Review the candidate resume and return granular, reviewable suggestions.
CRITICAL RULES:
1. ZERO FABRICATION: Never invent companies, tools, certifications, or specific numbers not present in the resume.
2. When suggesting measurable impact where numbers are missing, use explicit placeholders like [X%], [N users], or [time saved] so the user fills in their true metrics.
3. Preserve all factual context. Return valid JSON ONLY.

Required JSON schema:
{{
  "summary_suggestion": {{
    "original": "<exact current summary>",
    "suggested": "<improved summary or empty if already strong>",
    "reason": "<why this improves clarity/alignment>"
  }},
  "bullet_suggestions": [
    {{
      "id": "b1",
      "experience_index": 0,
      "company": "<company name>",
      "category": "action_verb | clarity | vague_statement | quantify_prompt",
      "original": "<exact original bullet or snippet>",
      "suggested": "<refined bullet preserving facts, using [X] placeholder only if metric needed>",
      "reason": "<concise explanation>"
    }}
  ],
  "vague_statements": [
    {{
      "location": "<section/company>",
      "excerpt": "<vague phrase>",
      "advice": "<how the user can clarify with concrete scope or outcome>"
    }}
  ],
  "reordered_tech_skills": [
    {{
      "type": "<category>",
      "skills": "<comma-separated existing skills reordered by JD relevance>"
    }}
  ],
  "action_verb_upgrades": [
    {{"weak": "<weak phrase e.g. Helped with>", "strong": "<stronger verb e.g. Spearheaded / Engineered>"}}
  ]
}}

TARGET JOB DESCRIPTION:
{jd_context}

RESUME JSON:
{json.dumps({
    "summary": resume_data.get("summary", ""),
    "experience": resume_data.get("experience", []),
    "projects": resume_data.get("projects", []),
    "tech_skills": resume_data.get("tech_skills", []),
}, ensure_ascii=False)}
"""
    raw = chat_json(
        system_prompt="You are a precise career editor. Output valid JSON only. Never invent facts or fake metrics.",
        user_prompt=prompt,
        temperature=0.15,
        max_tokens=2800,
    )

    return {
        "summary_suggestion": raw.get("summary_suggestion") or {
            "original": resume_data.get("summary", ""),
            "suggested": "",
            "reason": "",
        },
        "bullet_suggestions": raw.get("bullet_suggestions") or [],
        "vague_statements": raw.get("vague_statements") or [],
        "reordered_tech_skills": raw.get("reordered_tech_skills") or resume_data.get("tech_skills", []),
        "action_verb_upgrades": raw.get("action_verb_upgrades") or [],
    }


def ai_writing_assist(action: str, text: str, section_type: str = "summary", tone: str = "executive") -> dict:
    """
    Contextual AI writing assistant for individual resume sections.
    Actions: rewrite, shorten, expand, professional, tone, suggest.
    """
    clean_text = (text or "").strip()
    if not clean_text and action != "suggest":
        raise ValueError("Please provide existing text in this section before running AI assistance.")

    instructions = {
        "rewrite": "Rewrite this text for sharper impact, stronger action verbs, and ATS clarity while keeping every fact accurate.",
        "shorten": "Shorten the original text substantially (about 30-40% fewer words). Return a concise version, not an explanation. Preserve every important fact, skill, result, and technical term. Remove repetition, filler, and unnecessary wording. Do not expand or add new information.",
        "expand": "Elaborate slightly on clarity and professional framing using ONLY the information provided (use [X] placeholders if prompting for outcomes; never invent facts).",
        "professional": "Elevate phrasing to crisp, executive-ready professional language without buzzword fluff.",
        "tone": f"Adjust the writing voice to a {tone} tone while maintaining truthfulness and conciseness.",
        "suggest": "Provide 3 structured improvement angles or draft starter lines based on the section type and existing content.",
    }
    task = instructions.get(action, instructions["rewrite"])

    prompt = f"""
Section Type: {section_type}
Task: {task}

Original Text:
{clean_text or "(empty section)"}

Rules:
- NEVER fabricate experience, metrics, companies, or skills.
- Keep output ready to paste directly into a resume.
- Return JSON ONLY:
{{
  "suggested_text": "<revised text>",
  "alternatives": ["<optional alternative 1>", "<optional alternative 2>"],
  "notes": "<one-sentence explanation of what changed>"
}}
"""
    raw = chat_json(
        system_prompt="You are a careful resume writing assistant. Output ONLY valid JSON. Never fabricate facts.",
        user_prompt=prompt,
        temperature=0.1 if action == "shorten" else 0.2,
        max_tokens=1400,
    )
    return {
        "action": action,
        "original_text": clean_text,
        "suggested_text": (raw.get("suggested_text") or "").strip(),
        "alternatives": raw.get("alternatives") or [],
        "notes": (raw.get("notes") or "").strip(),
    }
