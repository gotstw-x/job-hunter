"""
AI 岗位评分器 - 按评分卡打分（满分10分）
Gemini -> Groq -> Anthropic 自动 fallback

评分卡维度（高权重：年限要求、专业匹配、发布日期）：
  · 年限要求       (3-5年最佳=高, 1-3年次之, 5年以上最低)
  · 是否Sponsor    (sponsor优先, 不/未提及最低)
  · 学历匹配       (硕士=高, 本科=中, 博士/未提及=低)
  · 专业匹配       (MBA/会计=高, 商科/数据=中, 其他=低)
  · 职级           (Senior及以下=高, Senior以上=低)
  · 行业           (互联网/金融/AI/FinTech/会计所=高, 其他=低)
  · 位置           (Remote/CA/NY/Chicago/Seattle=高, 其他=低)
  · 薪资           (10万+=高, 未提及=中)
  · 发布日期       (越新越高)
"""
from __future__ import annotations
import asyncio
import json
import re
from datetime import date
from pathlib import Path
from loguru import logger
from src.collectors.base import RawJob
from src.config import Env, PreferencesConfig, load_experience

GEMINI_DAILY_LIMIT = 1400
REQUEST_INTERVAL   = 4.0
_COUNTER_FILE = Path("./data/gemini_usage.json")


def _load_usage() -> dict:
    try:
        if _COUNTER_FILE.exists():
            data = json.loads(_COUNTER_FILE.read_text())
            if data.get("date") == str(date.today()):
                return data
    except Exception:
        pass
    return {"date": str(date.today()), "count": 0}


def _save_usage(usage: dict) -> None:
    _COUNTER_FILE.parent.mkdir(parents=True, exist_ok=True)
    _COUNTER_FILE.write_text(json.dumps(usage))


# ── 评分卡系统提示 ─────────────────────────────────────────────────────────────
SCORECARD_SYSTEM = """\
You are a job-fit scoring expert. Score the job against the candidate using the rubric below.
Total score = 10 points. Return ONLY valid JSON, no markdown, no extra text.

=== SCORING RUBRIC ===
HIGH-WEIGHT dimensions (these drive the score most):
1. years_required  [0-2.0 pts]
   · 3-5 yrs required → 2.0
   · 1-3 yrs required → 1.5
   · 5+ yrs required  → 0.5
   · Not mentioned    → 1.0

2. major_match [0-2.0 pts]
   · MBA / Accounting / CPA explicitly preferred → 2.0
   · General Business / Finance / Data / Information Systems → 1.5
   · Other / Not mentioned → 0.5

3. post_recency [0-2.0 pts]
   · Posted within 7 days  → 2.0
   · Posted within 30 days → 1.5
   · Posted within 90 days → 1.0
   · Older or unknown      → 0.5

MEDIUM-WEIGHT dimensions:
4. sponsorship [0-0.5 pts]
   · Explicitly sponsors visa → 0.5
   · Not mentioned            → 0.2
   · Explicitly NO sponsor    → 0.0

5. education_match [0-0.5 pts]
   · Master's preferred/required → 0.5
   · Bachelor's sufficient       → 0.3
   · PhD required / not mentioned / below bachelor → 0.1

LOW-WEIGHT dimensions:
6. seniority [0-0.5 pts]
   · Analyst / Associate / Senior Analyst / Senior Associate → 0.5
   · Manager / Senior Manager → 0.3
   · Director / VP / C-level  → 0.1

7. industry [0-0.5 pts]
   · Big Tech, AI Co, FinTech, International Corp, Traditional Finance,
     Investment Firm, Big 4 / Accounting Firm → 0.5
   · Other industry → 0.2

8. location [0-0.5 pts]
   · Remote / California / New York / Boston / Chicago / Seattle → 0.5
   · Other location → 0.2

9. salary [0-0.5 pts]
   · ≥ $100k mentioned → 0.5
   · Not mentioned      → 0.3
   · Below $100k        → 0.1

INSTANT DISQUALIFY (score = 0):
· Blacklist keyword in title (engineer, developer, designer, HR, recruiter, marketing, sales, attorney etc.)
· Requires 10+ years of experience

=== OUTPUT FORMAT ===
{
  "score": <float, sum of all dimensions, 0.0-10.0, round to 1 decimal>,
  "breakdown": {
    "years_required": <float>,
    "major_match": <float>,
    "post_recency": <float>,
    "sponsorship": <float>,
    "education_match": <float>,
    "seniority": <float>,
    "industry": <float>,
    "location": <float>,
    "salary": <float>
  },
  "reason": "<concise Chinese explanation, max 50 chars>",
  "highlight": "<strongest match point in Chinese, max 30 chars>",
  "recommend": <true if score >= 6.0, else false>
}
"""


def _build_prompt(job: RawJob, prefs: PreferencesConfig) -> str:
    exp = load_experience()
    work_summary = "\n".join(
        f"- {w['company']} | {w['title']} ({w['start']} - {w['end']})"
        for w in exp.get("work_experience", [])
    )
    skills = exp.get("skills", {})
    all_skills = (
        skills.get("finance", [])
        + skills.get("accounting_audit", [])
        + skills.get("data_tech", [])
    )
    return f"""{SCORECARD_SYSTEM}

=== CANDIDATE PROFILE ===
Summary: {exp['basic'].get('summary_resume', '')}
Education: MS Information Systems (UW Foster) + MBA FinTech (in progress)
Credentials: {', '.join(exp.get('credentials', []))}
Experience:\n{work_summary}
Skills: {', '.join(all_skills[:15])}

=== JOB POSTING ===
Company: {job.company}
Title: {job.title}
Location: {job.location or 'Not specified'}
JD (first 2000 chars):
{job.description[:2000]}
"""


def _parse_result(text: str) -> dict | None:
    text = re.sub(r"```json|```", "", text).strip()
    m = re.search(r"\{.*\}", text, re.DOTALL)
    if m:
        try:
            return json.loads(m.group())
        except Exception:
            pass
    return None


def _call_gemini(prompt: str, usage: dict) -> dict | None:
    import os
    api_key = Env.GEMINI_API_KEY or os.environ.get("GEMINI_API_KEY", "")
    if not api_key:
        return None
    Env.GEMINI_API_KEY = api_key  # 补写回去，后续调用不再重读
    if GEMINI_DAILY_LIMIT - usage["count"] <= 0:
        logger.warning(f"[Gemini] 今日配额已用尽（{usage['count']} 次），切换备用")
        return None
    try:
        from google import genai
        client = genai.Client(api_key=Env.GEMINI_API_KEY)
        resp = client.models.generate_content(
            model="gemini-2.5-flash",
            contents=prompt,
            config={"temperature": 0.1, "max_output_tokens": 600},
        )
        result = _parse_result(resp.text)
        if result:
            usage["count"] += 1
            _save_usage(usage)
            return result
    except Exception as e:
        err = str(e)
        if "429" in err or "RESOURCE_EXHAUSTED" in err or "quota" in err.lower():
            logger.warning("[Gemini] 配额超限，切换备用")
            usage["count"] = GEMINI_DAILY_LIMIT
            _save_usage(usage)
        else:
            logger.debug(f"[Gemini] 调用失败: {e}")
    return None


def _call_groq(prompt: str) -> dict | None:
    import os
    api_key = Env.GROQ_API_KEY or os.environ.get("GROQ_API_KEY", "")
    if not api_key:
        return None
    Env.GROQ_API_KEY = api_key
    try:
        from groq import Groq
        client = Groq(api_key=Env.GROQ_API_KEY)
        resp = client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=[{"role": "user", "content": prompt}],
            max_tokens=600, temperature=0.1,
        )
        return _parse_result(resp.choices[0].message.content or "")
    except Exception as e:
        err = str(e)
        if "rate_limit" in err.lower() or "429" in err:
            logger.warning("[Groq] 速率限制，切换 Anthropic")
        else:
            logger.debug(f"[Groq] 调用失败: {e}")
    return None


def _call_anthropic(prompt: str) -> dict | None:
    import os
    api_key = Env.ANTHROPIC_API_KEY or os.environ.get("ANTHROPIC_API_KEY", "")
    if not api_key:
        return None
    Env.ANTHROPIC_API_KEY = api_key
    try:
        import anthropic
        client = anthropic.Anthropic(api_key=Env.ANTHROPIC_API_KEY)
        resp = client.messages.create(
            model="claude-haiku-4-5-20251001", max_tokens=600,
            messages=[{"role": "user", "content": prompt}],
        )
        return _parse_result(resp.content[0].text)
    except Exception as e:
        logger.debug(f"[Anthropic] 调用失败: {e}")
    return None


_FALLBACK_DEFAULT = {
    "score": 0.0,
    "breakdown": {},
    "reason": "全部提供商失败",
    "highlight": "",
    "recommend": False,
}


async def score_job(job: RawJob, prefs: PreferencesConfig, usage: dict) -> dict:
    prompt = _build_prompt(job, prefs)
    result = await asyncio.to_thread(_call_gemini, prompt, usage)
    if result:
        return result
    result = await asyncio.to_thread(_call_groq, prompt)
    if result:
        logger.debug(f"[Scorer] Groq 备用成功: {job.title}")
        return result
    result = await asyncio.to_thread(_call_anthropic, prompt)
    if result:
        logger.debug(f"[Scorer] Anthropic 备用成功: {job.title}")
        return result
    logger.warning(f"[Scorer] 三个提供商均失败: {job.title} @ {job.company}")
    return _FALLBACK_DEFAULT


# 首次运行时每批最多评分的岗位数（避免首次全量评分耗时过长）
FIRST_RUN_BATCH_CAP = 200


async def batch_score(
    jobs: list[RawJob],
    prefs: PreferencesConfig,
    cap: int = FIRST_RUN_BATCH_CAP,
) -> list[tuple[RawJob, dict]]:
    """
    批量评分。cap 控制单次最多评分数量（防止首次全量运行卡死）。
    超出 cap 的岗位以 0 分入库，等下次扫描时补评。
    """
    usage = _load_usage()
    providers = Env.available_providers()

    # 超出 cap 的岗位跳过评分（返回 0 分占位）
    jobs_to_score = jobs[:cap]
    jobs_skipped  = jobs[cap:]

    eta_mins = round(len(jobs_to_score) * REQUEST_INTERVAL / 60, 1)
    logger.info(
        f"[Scorer] 可用提供商：{' -> '.join(providers)} | "
        f"Gemini 今日剩余：{max(0, GEMINI_DAILY_LIMIT - usage['count'])} 次"
    )
    logger.info(
        f"[Scorer] 本次评分 {len(jobs_to_score)} 个"
        + (f"（跳过 {len(jobs_skipped)} 个，下次补评）" if jobs_skipped else "")
        + f" | 预计 ~{eta_mins} 分钟"
    )

    results: list[tuple[RawJob, dict]] = []

    for i, job in enumerate(jobs_to_score):
        result = await score_job(job, prefs, usage)
        score = result.get("score", 0)

        # 每10个打一条 INFO 进度，其余用 DEBUG
        if (i + 1) % 10 == 0 or (i + 1) == len(jobs_to_score):
            logger.info(
                f"[Scorer] 进度 {i+1}/{len(jobs_to_score)} | "
                f"最新: {job.company[:20]} · {job.title[:25]} → {score:.1f}分"
            )
        else:
            logger.debug(
                f"[Scorer] [{i+1}/{len(jobs_to_score)}] "
                f"{job.company} | {job.title} → {score:.1f}分"
            )

        results.append((job, result))
        gemini_ok = usage["count"] < GEMINI_DAILY_LIMIT and Env.GEMINI_API_KEY
        if i < len(jobs_to_score) - 1:
            await asyncio.sleep(REQUEST_INTERVAL if gemini_ok else 0.5)

    # 跳过的岗位以 0 分占位入库，等下次补评
    _skip_result = {"score": 0.0, "breakdown": {}, "reason": "本批跳过，待下次评分", "highlight": "", "recommend": False}
    for job in jobs_skipped:
        results.append((job, _skip_result))

    success = sum(1 for _, r in results if r.get("score", 0) > 0)
    logger.info(f"[Scorer] 评分完成 ✅  成功 {success}/{len(jobs_to_score)} 个")
    return results
