"""
AI 简历 + Cover Letter 生成器
支持 Gemini -> Groq -> Anthropic 自动 fallback
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from loguru import logger

from src.config import Env, load_config, load_experience
from src.database import Job, JobStatus, update_job_status
from src.resume import docx_writer, pdf_writer

AI_PROFILE_RESUME = (
    "AI-native builder who ships functional applications using tools like Lovable, "
    "Cursor, and Windsurf — including job-search automation pipelines, EdTech tools, "
    "and an agentic fragrance recommendation system with RAG + explainable scoring. "
    "Comfortable calling OpenAI Codex and other model APIs directly, building RPA-style "
    "workflow automation with n8n, and translating business problems into working "
    "prototypes end-to-end."
)

AI_PROFILE_CL = (
    "Outside of finance, I build things. Using Lovable, Cursor, and n8n, I've shipped "
    "a job-search automation pipeline, EdTech verbal reasoning tools, and an agentic "
    "recommender with RAG scoring — calling model APIs directly and wiring up RPA-style "
    "automation. Same instinct I bring to financial systems: find the inefficiency, "
    "build the fix, measure the result."
)

GITHUB_URL = "https://github.com/gotstw-x"

RESUME_SYSTEM = """\
You are an expert resume writer for finance, accounting, consulting, and investment roles.
Generate tailored resume content based on the candidate's REAL experience and the job description.

STRICT RULES:
1. NEVER fabricate facts, numbers, schools, dates, credentials, or LinkedIn URL.
2. LOCKED fields (do NOT alter): start/end dates, school names, degrees, majors,
   graduation years, LinkedIn URL, credentials/certifications.
3. Experience bullets: re-weight to emphasise skills most relevant to THIS JD.
   First understand what the role does for the company and market, then surface evidence.
4. Achievements (e.g. grew deposits Y50M->Y1.6B) must appear AT MOST ONCE across all bullets.
5. Lead every bullet with a strong action verb; concise and data-grounded.
6. Mirror JD terminology naturally; no keyword-stuffing.
7. AI section: adapt the AI builder profile to this JD. End with: GitHub: <url>
8. Fit within TWO pages. Tone: professional, concise, friendly and passionate.
9. Return ONLY valid JSON, no markdown fences.

JSON structure:
{
  "summary": "2-3 sentence professional summary tailored to this role (max 60 words)",
  "work_experience": [
    {"company": "...", "title": "...", "location": "...", "start": "YYYY-MM",
     "end": "YYYY-MM or Present", "bullets": ["..."]}
  ],
  "skills_highlight": ["skill1", "skill2", "skill3", "skill4", "skill5", "skill6"],
  "credentials_note": "one-line note on CPA/education if relevant",
  "ai_section": "1-2 sentences adapted from the AI profile to fit this JD. End with: GitHub: <url>"
}
"""

CL_SYSTEM = """\
You are an expert cover letter writer for finance, consulting, and investment roles.
Write a compelling, human cover letter. Max 400 words. Exactly 4 paragraphs. No bullet points.

Style: warm, specific, confident. Founder-meets-analyst energy. Written to a person, not a form.

STRICT RULES:
1. NEVER fabricate facts, companies, dates, or credentials.
2. Para 1 - Opening: name the exact role and company. Show you know the company -
   what it does, why it matters, what excites you about it specifically.
3. Para 2 - Experience: highlight the most relevant past role for THIS JD.
   Frame accomplishments to match what this company needs. Use real numbers sparingly.
4. Para 3 - Personal: weave in 2-3 personal traits naturally from:
   certified yoga instructor (RYS 200), snowboarder (black runs), writer,
   vibe coder who builds AI agents, founder of two early-stage ventures.
   Connect traits to professional identity organically.
5. Para 4 - Closing: specific excitement about THIS role/team/mission. Call to action.
6. Tone: professional, warm, concise, friendly and passionate.
7. Return ONLY valid JSON, no markdown fences.

JSON structure:
{
  "paragraphs": [
    "Opening paragraph (60-80 words)",
    "Experience paragraph (80-100 words)",
    "Personal paragraph (60-80 words)",
    "Closing paragraph (50-70 words)"
  ]
}
"""


def _build_resume_prompt(job: Job) -> str:
    exp = load_experience()
    cfg = load_config()
    basic = exp.get("basic", {})
    skills = exp.get("skills", {})
    all_skills = (skills.get("finance", []) + skills.get("accounting_audit", []) +
                  skills.get("data_tech", []) + skills.get("domain", []))
    work_lines = []
    for w in exp.get("work_experience", []):
        work_lines.append(f"\n{w['company']} | {w['title']} | {w['start']} - {w['end']}")
        for b in w.get("bullets", []):
            work_lines.append(f"  * {b}")
        for p in w.get("selected_projects", []):
            work_lines.append(f"  -> {p['name']}: {p['detail']}")
    return f"""{RESUME_SYSTEM}

===== CANDIDATE =====
Name: {basic.get('name')}
LinkedIn: {basic.get('linkedin')}  <- LOCKED
Base summary: {basic.get('summary_resume', '')}
Education (LOCKED): {' | '.join(f"{e['school']} {e['degree']} {e['major']} ({e['graduation']})" for e in exp.get('education', []))}
Credentials (LOCKED): {', '.join(exp.get('credentials', []))}
Work Experience:{''.join(work_lines)}
Skills: {', '.join(all_skills[:16])}
Style: {cfg.resume.style_hint}

===== AI BUILDER PROFILE =====
{AI_PROFILE_RESUME}
GitHub: {GITHUB_URL}

===== TARGET JOB =====
Company: {job.company}
Role: {job.title} | Location: {job.location}
Match score: {job.match_score:.1f}/10 | Reason: {job.match_reason}
JD (first 3000 chars):
{job.description[:3000]}

Return ONLY the JSON object."""


def _build_cl_prompt(job: Job) -> str:
    exp = load_experience()
    basic = exp.get("basic", {})
    work_lines = []
    for w in exp.get("work_experience", []):
        work_lines.append(f"\n{w['company']} | {w['title']} | {w['start']} - {w['end']}")
        for b in w.get("bullets", []):
            work_lines.append(f"  * {b}")
    personal = exp.get("personal", {})
    highlights = " | ".join(personal.get("highlights", [])[:5])
    return f"""{CL_SYSTEM}

===== CANDIDATE =====
Name: {basic.get('name')}
CV summary: {basic.get('summary_cv', '')}
Education (LOCKED): {' | '.join(f"{e['school']} {e['degree']}" for e in exp.get('education', []))}
Credentials (LOCKED): {', '.join(exp.get('credentials', []))}
Work Experience:{''.join(work_lines)}
Personal highlights: {highlights}
Entrepreneurial note: {personal.get('entrepreneurial_note', '')}

===== AI BUILDER PROFILE =====
{AI_PROFILE_CL}

===== TARGET JOB =====
Company: {job.company}
Role: {job.title} | Location: {job.location}
Match score: {job.match_score:.1f}/10 | Reason: {job.match_reason}
JD (first 3000 chars):
{job.description[:3000]}

Return ONLY the JSON object with "paragraphs" array."""


def _parse(text: str) -> dict | None:
    text = re.sub(r"```json|```", "", text).strip()
    m = re.search(r"\{.*\}", text, re.DOTALL)
    if m:
        try:
            return json.loads(m.group())
        except Exception:
            pass
    return None


def _call_gemini(prompt: str) -> dict | None:
    if not Env.GEMINI_API_KEY:
        return None
    try:
        from google import genai
        client = genai.Client(api_key=Env.GEMINI_API_KEY)
        resp = client.models.generate_content(
            model="gemini-2.0-flash",
            contents=prompt,
            config={"temperature": 0.3, "max_output_tokens": 4096},
        )
        return _parse(resp.text)
    except Exception as e:
        if "429" in str(e) or "RESOURCE_EXHAUSTED" in str(e) or "quota" in str(e).lower():
            logger.warning("[Resume/Gemini] 配额耗尽，切换备用")
        else:
            logger.debug(f"[Resume/Gemini] {e}")
    return None


def _call_groq(prompt: str) -> dict | None:
    if not Env.GROQ_API_KEY:
        return None
    try:
        from groq import Groq
        client = Groq(api_key=Env.GROQ_API_KEY)
        resp = client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=[{"role": "user", "content": prompt}],
            max_tokens=4096,
            temperature=0.3,
        )
        return _parse(resp.choices[0].message.content or "")
    except Exception as e:
        logger.debug(f"[Resume/Groq] {e}")
    return None


def _call_anthropic(prompt: str) -> dict | None:
    if not Env.ANTHROPIC_API_KEY:
        return None
    try:
        import anthropic
        client = anthropic.Anthropic(api_key=Env.ANTHROPIC_API_KEY)
        resp = client.messages.create(
            model="claude-sonnet-4-6",
            max_tokens=4096,
            messages=[{"role": "user", "content": prompt}],
        )
        return _parse(resp.content[0].text)
    except Exception as e:
        logger.debug(f"[Resume/Anthropic] {e}")
    return None


def _call_ai(prompt: str, label: str) -> dict | None:
    """
    简历生成专用 AI 调用链。
    优先使用 Claude（Anthropic），质量更高；不可用时依次回退 Gemini -> Groq。
    评分阶段仍使用 Gemini -> Groq 链（见 ai_matcher.py）。
    """
    result = _call_anthropic(prompt)
    if result:
        logger.info(f"[Resume] Claude 生成成功 ({label})")
        return result
    logger.info(f"[Resume] Claude 不可用，切换 Gemini ({label})")
    result = _call_gemini(prompt)
    if result:
        return result
    logger.info(f"[Resume] Gemini 不可用，切换 Groq ({label})")
    return _call_groq(prompt)


async def generate_resume(job: Job, notify: bool = True) -> list[str]:
    cfg = load_config()
    exp = load_experience()
    output_dir = Path(cfg.resume.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    logger.info(f"[Resume] 开始生成: {job.company} | {job.title}")

    safe_company = re.sub(r"[^\w\-]", "_", job.company)
    safe_title   = re.sub(r"[^\w\-]", "_", job.title[:25])
    base = f"{safe_company}_{safe_title}_{job.id[:6]}"
    output_paths: list[str] = []

    resume_content = _call_ai(_build_resume_prompt(job), "resume")
    if resume_content:
        data = _merge_resume(exp, resume_content, job)
        for fmt in cfg.resume.formats:
            path = str(output_dir / f"{base}_Resume.{fmt}")
            _write(data, path, fmt)
            output_paths.append(path)
            logger.info(f"[Resume] {fmt.upper()} Resume -> {Path(path).name}")

    cl_content = _call_ai(_build_cl_prompt(job), "cover_letter")
    if cl_content:
        data = _merge_cl(exp, cl_content, job)
        for fmt in cfg.resume.formats:
            path = str(output_dir / f"{base}_CoverLetter.{fmt}")
            _write(data, path, fmt)
            output_paths.append(path)
            logger.info(f"[Resume] {fmt.upper()} CoverLetter -> {Path(path).name}")

    if output_paths:
        update_job_status(job.id, JobStatus.RESUME_GENERATED,
                          resume_paths=",".join(output_paths))
        if notify:
            try:
                from src.notifier.telegram_notifier import send_job_with_files
                await send_job_with_files(job, job.match_reason or "", output_paths)
            except Exception as e:
                logger.warning(f"[Resume] Telegram 推送失败（不影响本地生成）: {e}")

    return output_paths


def _merge_resume(exp: dict, content: dict, job: Job) -> dict:
    return {
        "basic": exp.get("basic", {}),
        "mode": "resume",
        "summary": content.get("summary", ""),
        "target_company": job.company,
        "target_title": job.title,
        "education": exp.get("education", []),
        "credentials": exp.get("credentials", []),
        "work_experience": content.get("work_experience", exp.get("work_experience", [])),
        "skills": {"highlight": content.get("skills_highlight", [])},
        "credentials_note": content.get("credentials_note", ""),
        "ai_section": content.get("ai_section", ""),
    }


def _merge_cl(exp: dict, content: dict, job: Job) -> dict:
    return {
        "basic": exp.get("basic", {}),
        "mode": "cl",
        "target_company": job.company,
        "target_title": job.title,
        "paragraphs": content.get("paragraphs", []),
    }


def _write(data: dict, path: str, fmt: str) -> None:
    if fmt == "docx":
        docx_writer.write(data, path)
    elif fmt == "pdf":
        pdf_writer.write(data, path)
