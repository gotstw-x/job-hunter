"""
主调度编排器 v2

三环节流水线：
  扫描环节  → 每2小时  run_pipeline()
    · 采集岗位 → 关键词筛选 → AI评分卡评分 → 入库
    · 过期岗位下架（is_active=False）
    · 9分以上立即推送 Telegram + 生成简历

  评分报告  → 每晚10点  run_evening_report()
    · 发送当日岗位扫描表 + 评分排行表 至邮箱

  简历批量  → 每晚0点   run_midnight_resume_batch()
    · 取评分最高前50个未生成简历的岗位
    · 调用 Anthropic 生成 Resume + Cover Letter
    · 发送简历汇总报告邮件
    · 完成后更新数据库状态
"""
from __future__ import annotations

import asyncio
import json
from datetime import datetime

from loguru import logger

from src.collectors.base import RawJob
from src.collectors.greenhouse import GreenhouseCollector
from src.collectors.lever import LeverCollector
from src.collectors.web_scraper import WebsiteCollector
from src.config import Env, load_config
from src.database import (
    Job, JobStatus,
    get_all_active_jobs, get_scored_jobs_for_report,
    get_top_ungenerated_jobs, get_seen_ids, make_job_id,
    mark_expired_jobs, bulk_save_jobs, save_job, update_job_score, update_job_status,
)
from src.notifier import email_notifier

# ── 财务关键词筛选（保持不变）────────────────────────────────────────────────

FINANCE_KEYWORDS = {
    "finance", "financial", "fp&a", "fpa",
    "planning", "forecast", "forecasting", "budget", "budgeting",
    "reporting", "revenue", "cost analyst", "business analyst",
    "accounting", "accountant", "audit", "auditor", "assurance",
    "cpa", "controller", "controllership", "bookkeeper", "payroll",
    "billing", "accounts payable", "accounts receivable", "general ledger",
    "tax", "sox",
    "investment", "portfolio", "equity", "valuation", "credit",
    "asset management", "fund", "capital", "treasury",
    "actuary", "actuarial",
    "consulting", "consultant", "strategy", "strategist", "advisory",
    "risk", "compliance",
    "operations analyst", "operating analyst", "ops analyst",
    "operational analyst", "business operations",
    "it consulting", "technology consulting", "erp", "sap finance",
    "oracle finance", "workday finance",
    "cfo", "vp finance", "finance manager", "finance director",
    "chief financial",
}

BLACKLIST = {
    # 技术类
    "engineer", "engineering", "software", "developer", "devops",
    "machine learning", "data scientist", "data engineer", "ml ",
    "backend", "frontend", "fullstack", "full-stack", "mobile",
    "ios", "android", "qa ", "quality assurance", "security engineer",
    "network engineer", "sre ", "site reliability", "infrastructure",
    # 设计/产品/HR
    "designer", "ux", "ui ", "product manager", "hr ", "recruiter",
    "recruiting", "marketing", "customer success",
    "customer support", "legal counsel", "attorney", "lawyer",
    # 销售类（新增）
    "account executive", "account manager", "sales executive",
    "sales manager", "sales director", "sales representative",
    "business development", "bd manager", "bd director",
    "solutions architect", "solutions engineer",
    "customer engineer", "field engineer",
    "pre-sales", "presales", "post-sales",
    # 运营/市场类（新增）
    "event manager", "experiential", "community manager",
    "content manager", "brand manager", "growth manager",
    "partnerships manager", "alliance manager",
    "program manager",   # 太泛，容易误伤销售/项目类
}


def _is_finance_related(title: str) -> bool:
    t = title.lower()
    if any(b in t for b in BLACKLIST):
        return False
    return any(kw in t for kw in FINANCE_KEYWORDS)


# ── 扫描流水线 ──────────────────────────────────────────────────────────────

async def run_pipeline() -> None:
    cfg = load_config()
    logger.info("=" * 55)
    logger.info(f"[Pipeline] ▶ 扫描开始 @ {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")

    # ── Step 1: 采集 ────────────────────────────────────────────────────────
    all_raw: list[RawJob] = []
    collectors = []
    if cfg.targets.greenhouse:
        collectors.append(GreenhouseCollector(cfg.targets.greenhouse))
    if cfg.targets.lever:
        collectors.append(LeverCollector(cfg.targets.lever))
    if cfg.targets.websites:
        collectors.append(WebsiteCollector(cfg.targets.websites))

    for collector in collectors:
        try:
            jobs = await collector.fetch()
            all_raw.extend(jobs)
        except Exception as e:
            logger.error(f"[Pipeline] 采集器 {collector.name} 失败: {e}")

    logger.info(f"[Pipeline] 采集完成，共 {len(all_raw)} 个原始岗位")

    # 本次流水线统计（用于结尾邮件摘要）
    run_stats: dict = {"total_raw": len(all_raw), "total_new": 0, "total_finance": 0, "high_score_count": 0}

    # ── Step 2: 过期岗位下架 ────────────────────────────────────────────────
    active_external_ids = {j.external_id for j in all_raw}
    expired_count = mark_expired_jobs(active_external_ids)
    if expired_count:
        logger.info(f"[Pipeline] 标记 {expired_count} 个过期岗位已下线")

    # ── Step 3: 批量去重（一次 SQL IN 查询，替代 N+1 逐条查询）────────────
    all_candidate_ids = [make_job_id(j.source, j.external_id) for j in all_raw]
    seen_ids = get_seen_ids(all_candidate_ids)
    new_jobs = [
        j for j, jid in zip(all_raw, all_candidate_ids)
        if jid not in seen_ids
    ]
    logger.info(f"[Pipeline] 去重后新增 {len(new_jobs)} 个岗位（已知 {len(seen_ids)} 个跳过）")
    run_stats["total_new"] = len(new_jobs)

    if not new_jobs:
        logger.info("[Pipeline] 无新岗位，本次结束")
        return

    # ── Step 4: 关键词筛选 ──────────────────────────────────────────────────
    finance_jobs = [j for j in new_jobs if _is_finance_related(j.title)]
    skipped = len(new_jobs) - len(finance_jobs)
    logger.info(
        f"[Pipeline] 关键词筛选: {len(finance_jobs)} 财务相关 / {skipped} 无关跳过"
    )
    run_stats["total_finance"] = len(finance_jobs)

    # 无关岗位批量入库（IGNORED）
    finance_ids = {make_job_id(j.source, j.external_id) for j in finance_jobs}
    now = datetime.utcnow()
    ignored_jobs = [
        Job(
            id=make_job_id(raw.source, raw.external_id),
            source=raw.source, external_id=raw.external_id,
            company=raw.company, title=raw.title,
            location=raw.location or "", url=raw.url,
            description="", match_score=0.0, priority_score=0.0,
            match_reason="非财务相关", status=JobStatus.IGNORED,
            discovered_at=now,
        )
        for raw in new_jobs
        if make_job_id(raw.source, raw.external_id) not in finance_ids
    ]
    if ignored_jobs:
        bulk_save_jobs(ignored_jobs)
        logger.info(f"[Pipeline] 批量入库 {len(ignored_jobs)} 个无关岗位（IGNORED）")

    if not finance_jobs:
        logger.info("[Pipeline] 无财务相关新岗位，本次结束")
        return

    # ── Step 5: 批量入库财务岗位（NEW 状态），再评分 ──────────────────────
    finance_job_objects = [
        Job(
            id=make_job_id(raw.source, raw.external_id),
            source=raw.source, external_id=raw.external_id,
            company=raw.company, title=raw.title,
            location=raw.location or "", url=raw.url,
            description=raw.description,
            match_score=0.0, priority_score=0.0,
            match_reason="待评分", status=JobStatus.NEW,
            published_at=raw.published_at,
            discovered_at=now,
        )
        for raw in finance_jobs
    ]
    inserted = bulk_save_jobs(finance_job_objects)
    logger.info(f"[Pipeline] 财务岗位批量入库 {inserted} 个")

    # ── Step 6: AI 评分卡评分 ───────────────────────────────────────────────
    from src.matcher.ai_matcher import batch_score
    eta = round(len(finance_jobs) * 4 / 60, 1)
    logger.info(
        f"[Pipeline] ▶ 评分卡评分开始 | {len(finance_jobs)} 个待评分 "
        f"| 预计 ~{eta} 分钟"
    )
    scored_results = await batch_score(finance_jobs, cfg.preferences)

    instant_threshold = Env.INSTANT_PUSH_THRESHOLD
    high_score_jobs: list[tuple[RawJob, dict]] = []

    for raw, result in scored_results:
        job_id = make_job_id(raw.source, raw.external_id)
        score = result.get("score", 0.0)
        breakdown = json.dumps(result.get("breakdown", {}), ensure_ascii=False)
        reason = result.get("reason", "")

        update_job_score(job_id, score, breakdown, reason)

        if score >= instant_threshold:
            high_score_jobs.append((raw, result))
            logger.info(
                f"[Pipeline] 🔥 高分岗位 {score:.1f}分: {raw.company} | {raw.title}"
            )

    logger.info(
        f"[Pipeline] 评分完成，{len(high_score_jobs)} 个岗位达到立即推送阈值"
        f"（≥{instant_threshold}分）"
    )
    run_stats["high_score_count"] = len(high_score_jobs)

    # ── Step 7: 高分岗位立即推送 Telegram + 生成简历 ───────────────────────
    for raw, result in high_score_jobs:
        job_id = make_job_id(raw.source, raw.external_id)

        # 从数据库重新读取（含 priority_score）
        from src.database import get_session
        from sqlalchemy import select as sa_select
        with get_session() as s:
            job = s.get(Job, job_id)

        if not job:
            continue

        # Telegram 立即推送
        try:
            from src.notifier.telegram_notifier import send_job_notification as tg_notify
            await tg_notify(job, result.get("highlight", ""))
            update_job_status(job_id, JobStatus.NOTIFIED, notified_at=datetime.utcnow())
        except Exception as e:
            logger.warning(f"[Pipeline] Telegram 推送失败: {e}")

        # 立即生成简历
        try:
            from src.resume.generator import generate_resume
            paths = await generate_resume(job, notify=True)
            if paths:
                logger.info(
                    f"[Pipeline] 🚀 高分简历已生成: {job.company} | {job.title}"
                    f" → {len(paths)} 个文件"
                )
        except Exception as e:
            logger.warning(f"[Pipeline] 高分简历生成失败: {e}")

    # ── Step 8: 批量邮件通知（本次新增+评分岗位汇总）──────────────────────
    logger.info(f"[Pipeline] Step 8 ▶ 准备发送批量邮件，finance_jobs={len(finance_jobs)}")
    if finance_jobs:
        try:
            from src.database import get_session
            from sqlalchemy import select as sa_select
            scored_job_ids = {make_job_id(raw.source, raw.external_id) for raw in finance_jobs}
            logger.info(f"[Pipeline] 查询 {len(scored_job_ids)} 个岗位的DB状态")
            with get_session() as s:
                scored_db_jobs = list(s.scalars(
                    sa_select(Job).where(Job.id.in_(scored_job_ids))
                ))
                s.expunge_all()
            logger.info(f"[Pipeline] DB查询完成，获取 {len(scored_db_jobs)} 个岗位")
            await email_notifier.send_pipeline_batch_report(scored_db_jobs, run_stats)
        except Exception as e:
            logger.warning(f"[Pipeline] 批量邮件发送失败: {e}", exc_info=True)

    logger.info("=" * 55)


# ── 每晚10点：发送扫描 + 评分报告邮件 ──────────────────────────────────────

async def run_evening_report() -> None:
    logger.info("[Report] ▶ 每晚10点报告开始")
    all_active = get_all_active_jobs()

    # 扫描报告（所有活跃岗位）
    await email_notifier.send_daily_scan_report(all_active)

    # 评分报告（已评分岗位，按分数排序）
    scored = get_scored_jobs_for_report()
    await email_notifier.send_daily_score_report(scored)

    logger.info(
        f"[Report] 报告已发送: {len(all_active)} 个活跃岗位, "
        f"{len(scored)} 个已评分"
    )


# ── 每晚0点：批量生成 Top50 简历 ───────────────────────────────────────────

async def run_midnight_resume_batch() -> None:
    cfg = load_config()
    top_n = cfg.resume.top_n_for_batch
    logger.info(f"[Resume Batch] ▶ 午夜简历批量生成开始（最多 {top_n} 个）")

    pending_jobs = get_top_ungenerated_jobs(top_n)
    if not pending_jobs:
        logger.info("[Resume Batch] 无待生成简历的岗位，跳过")
        return

    from src.resume.generator import generate_resume

    processed: list[Job] = []
    ok, fail = 0, 0

    for i, job in enumerate(pending_jobs, 1):
        logger.info(
            f"[Resume Batch] [{i}/{len(pending_jobs)}] "
            f"{job.company} | {job.title} ({(job.priority_score or job.match_score):.1f}分)"
        )
        try:
            # 批量生成时不发 Telegram（避免刷屏），报告邮件统一发送
            paths = await generate_resume(job, notify=False)
            if paths:
                ok += 1
                logger.info(f"[Resume Batch] ✅ 已生成 {len(paths)} 个文件")
            else:
                fail += 1
                logger.warning(f"[Resume Batch] ❌ 生成失败")
        except Exception as e:
            fail += 1
            logger.error(f"[Resume Batch] ❌ 异常: {e}")
        processed.append(job)
        # 适当间隔，避免 API 速率限制
        if i < len(pending_jobs):
            await asyncio.sleep(3)

    logger.info(f"[Resume Batch] 完成: {ok} 成功 / {fail} 失败")

    # 重新查询（状态已更新）
    from src.database import get_session
    from sqlalchemy import select as sa_select
    job_ids = [j.id for j in processed]
    with get_session() as s:
        refreshed = list(s.scalars(
            sa_select(Job).where(Job.id.in_(job_ids))
            .order_by(Job.priority_score.desc())
        ))

    await email_notifier.send_resume_batch_report(refreshed)


# ── 调度器启动 ────────────────────────────────────────────────────────────

def start_scheduler():
    from apscheduler.schedulers.asyncio import AsyncIOScheduler
    from apscheduler.triggers.cron import CronTrigger
    from apscheduler.triggers.interval import IntervalTrigger

    cfg = load_config()
    tz = cfg.scheduler.timezone
    scheduler = AsyncIOScheduler(timezone=tz)

    # Job 1: 每2小时扫描 + 评分
    scheduler.add_job(
        run_pipeline,
        trigger=IntervalTrigger(hours=cfg.scheduler.interval_hours),
        id="scan_pipeline",
        name="扫描+评分流水线（每2小时）",
        replace_existing=True,
    )

    # Job 2: 每晚22:00 发送扫描报告 + 评分报告
    scheduler.add_job(
        run_evening_report,
        trigger=CronTrigger(hour=22, minute=0, timezone=tz),
        id="evening_report",
        name="每晚10点报告邮件",
        replace_existing=True,
    )

    # Job 3: 每晚00:00 批量生成简历
    scheduler.add_job(
        run_midnight_resume_batch,
        trigger=CronTrigger(hour=0, minute=0, timezone=tz),
        id="midnight_resume_batch",
        name="每日0点批量生成简历",
        replace_existing=True,
    )

    scheduler.start()
    logger.info(
        f"[Scheduler] 已启动 · 3个任务：\n"
        f"  · 扫描+评分    每 {cfg.scheduler.interval_hours}h\n"
        f"  · 晚报邮件     每日 22:00 {tz}\n"
        f"  · 批量简历     每日 00:00 {tz}"
    )
    return scheduler
