"""
job-hunter v2 入口

三环节自动化工作流：
  ① 扫描+评分   → 每2小时自动执行（9分以上立即推送 Telegram + 生成简历）
  ② 晚报邮件    → 每晚22:00 发岗位表 + 评分表
  ③ 简历批量    → 每晚00:00 生成前50名简历 + 发一键申请邮件

手动指令：
  uv run main.py                        # 启动常驻调度
  uv run main.py --now                  # 立即扫描+评分
  uv run main.py --report               # 立即发晚报邮件
  uv run main.py --batch-resume         # 立即批量生成简历
  uv run main.py --resume <job_id>      # 为单个岗位生成简历
  uv run main.py --apply-server         # 启动一键申请本地服务（端口8765）
  uv run main.py --resend-resume-report # 重新发送今日简历报告（含一键申请链接）
  uv run main.py --list                 # 查看岗位列表（按评分排序）
"""
from __future__ import annotations

import argparse
import asyncio
import sys

from loguru import logger
from rich.console import Console
from rich.table import Table

from src.config import Env, load_config
from src.database import init_db, get_recent_jobs

console = Console()


def setup_logging() -> None:
    cfg = load_config()
    logger.remove()
    logger.add(
        sys.stderr, level="DEBUG", colorize=True,
        format="<green>{time:HH:mm:ss}</green> | <level>{level: <7}</level> | {message}",
    )
    logger.add(cfg.logging.file, level="DEBUG", rotation=cfg.logging.rotation, encoding="utf-8")


def show_recent_jobs(limit: int = 30) -> None:
    jobs = get_recent_jobs(limit)
    if not jobs:
        console.print("[yellow]暂无岗位记录，请先运行 --now 采集[/yellow]")
        return
    jobs = sorted(
        [j for j in jobs if j.status != "ignored"],
        key=lambda j: j.priority_score or j.match_score,
        reverse=True,
    )
    table = Table(title=f"最近 {limit} 条财务岗位（按评分排序）", show_lines=True)
    table.add_column("ID", style="dim", width=10)
    table.add_column("公司", style="bold", min_width=12)
    table.add_column("职位", min_width=20)
    table.add_column("评分", style="magenta", width=6)
    table.add_column("地点", style="dim", min_width=10)
    table.add_column("状态", style="cyan", width=18)
    table.add_column("发现时间", style="dim", width=12)
    for job in jobs:
        score = job.priority_score or job.match_score
        time_str = job.discovered_at.strftime("%m/%d %H:%M") if job.discovered_at else ""
        table.add_row(
            job.id[:8], job.company, job.title,
            f"{score:.1f}" if score else "—",
            job.location or "", job.status, time_str,
        )
    console.print(table)


async def main() -> None:
    parser = argparse.ArgumentParser(
        description="job-hunter v2 · 智能岗位监控 + 评分 + 简历生成 + 一键申请",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--now",                 action="store_true", help="立即扫描+评分")
    parser.add_argument("--report",              action="store_true", help="立即发晚报邮件")
    parser.add_argument("--batch-resume",        action="store_true", help="立即批量生成简历")
    parser.add_argument("--resume",              metavar="JOB_ID",    help="为单个岗位生成简历")
    parser.add_argument("--apply-server",        action="store_true", help="启动一键申请本地服务（localhost:8765）")
    parser.add_argument("--resend-resume-report",action="store_true", help="重新发送今日简历报告（带一键申请链接）")
    parser.add_argument("--list",                action="store_true", help="查看岗位列表")
    parser.add_argument("--limit",               type=int, default=999)
    args = parser.parse_args()

    setup_logging()
    Env.validate()
    init_db()
    logger.info("job-hunter v2 启动")

    # ── 查看岗位列表 ──────────────────────────────────────────────────────
    if args.list:
        show_recent_jobs()
        return

    # ── 单个简历生成 ──────────────────────────────────────────────────────
    if args.resume:
        from src.database import get_session, Job
        from src.resume.generator import generate_resume
        from sqlalchemy import select

        with get_session() as s:
            job = s.get(Job, args.resume)
            if not job:
                job = s.scalars(select(Job).where(Job.id.startswith(args.resume))).first()
        if not job:
            console.print(f"[red]未找到 job_id 以 '{args.resume}' 开头的岗位[/red]")
            return
        console.print(f"[bold]正在为 [cyan]{job.company}[/cyan] · {job.title} 生成简历...[/bold]")
        paths = await generate_resume(job)
        if paths:
            console.print("[green]简历已生成：[/green]")
            for p in paths:
                console.print(f"  {p}")
        else:
            console.print("[red]简历生成失败，请检查日志[/red]")
        return

    # ── 启动一键申请服务 ──────────────────────────────────────────────────
    if args.apply_server:
        from src.apply_server import start_server
        console.print("[bold green]一键申请服务已启动[/bold green] → http://localhost:8765/status")
        console.print("[dim]保持此终端运行，在邮件中点击'🚀 一键申请'即可触发 Playwright 自动填表[/dim]")
        await start_server()
        try:
            await asyncio.Event().wait()
        except (KeyboardInterrupt, SystemExit):
            console.print("[yellow]申请服务已停止[/yellow]")
        return

    # ── 重新发送今日简历报告（今天已生成的50份）──────────────────────────
    if args.resend_resume_report:
        from src.database import get_session, Job, JobStatus
        from src.notifier.email_notifier import send_resume_batch_report
        from sqlalchemy import select

        with get_session() as s:
            jobs = list(s.scalars(
                select(Job)
                .where(Job.status == JobStatus.RESUME_GENERATED)
                .where(Job.is_active == True)
                .order_by(Job.priority_score.desc())
            ))

        if not jobs:
            console.print("[yellow]暂无已生成简历的岗位[/yellow]")
            return

        console.print(f"[bold]正在发送简历报告（{len(jobs)} 份）...[/bold]")
        ok = await send_resume_batch_report(jobs)
        if ok:
            console.print(f"[green]✅ 报告已发送至 {Env.NOTIFY_EMAIL_TO}[/green]")
        else:
            console.print("[red]发送失败，请检查 SMTP 配置[/red]")
        return

    # ── 立即发晚报 ────────────────────────────────────────────────────────
    if args.report:
        from src.scheduler import run_evening_report
        await run_evening_report()
        console.print("[green]晚报邮件已发送[/green]")
        return

    # ── 批量生成简历 ──────────────────────────────────────────────────────
    if args.batch_resume:
        from src.scheduler import run_midnight_resume_batch
        await run_midnight_resume_batch()
        return

    # ── 立即扫描+评分 ─────────────────────────────────────────────────────
    if args.now:
        from src.scheduler import run_pipeline
        await run_pipeline()
        return

    # ── 默认：常驻调度模式 ────────────────────────────────────────────────
    cfg = load_config()
    from src.scheduler import run_pipeline, start_scheduler

    if cfg.scheduler.start_on_boot:
        logger.info("[Main] 启动时立即执行一次扫描...")
        await run_pipeline()

    scheduler = start_scheduler()
    console.print(
        f"[bold green]job-hunter v2 已启动[/bold green]  "
        f"扫描间隔 [cyan]{cfg.scheduler.interval_hours}h[/cyan] · "
        f"晚报 [cyan]22:00[/cyan] · 简历批量 [cyan]00:00[/cyan]  "
        f"按 Ctrl+C 停止"
    )
    try:
        await asyncio.Event().wait()
    except (KeyboardInterrupt, SystemExit):
        scheduler.shutdown()
        logger.info("job-hunter v2 已停止")


if __name__ == "__main__":
    asyncio.run(main())
