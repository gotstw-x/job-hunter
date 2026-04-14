"""
邮件推送模块（aiosmtplib + HTML 邮件）
简历生成报告里每行附带"一键申请"按钮（指向本地 apply_server）
"""
from __future__ import annotations

from datetime import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

import aiosmtplib
from loguru import logger

from src.config import Env
from src.database import Job


def _score_color(score: float) -> str:
    if score >= 9:
        return "#16a34a"
    if score >= 7:
        return "#2563eb"
    if score >= 5:
        return "#d97706"
    return "#9ca3af"


# ── 单岗位通知 ────────────────────────────────────────

def _build_html(job: Job, highlight: str) -> str:
    color = _score_color(job.priority_score or job.match_score)
    return f"""
<html><body style="font-family:sans-serif;max-width:600px;margin:auto;padding:20px">
  <div style="border-left:4px solid {color};padding:12px 16px;margin-bottom:16px;background:#f9fafb">
    <h2 style="margin:0 0 4px;font-size:18px">{job.title}</h2>
    <p style="margin:0;color:#6b7280">{job.company} · {job.location or '地点未知'}</p>
  </div>
  <p><strong>评分：</strong>
    <span style="color:{color};font-weight:bold">{(job.priority_score or job.match_score):.1f} / 10</span>
  </p>
  <p><strong>推荐理由：</strong> {highlight}</p>
  <p><strong>匹配说明：</strong> {job.match_reason}</p>
  <a href="{job.url}" style="display:inline-block;background:{color};color:white;
     padding:10px 20px;border-radius:6px;text-decoration:none;margin-top:8px">
    查看岗位 →
  </a>
</body></html>
"""


async def send_job_notification(job: Job, highlight: str) -> bool:
    if not all([Env.SMTP_USER, Env.SMTP_PASSWORD, Env.NOTIFY_EMAIL_TO]):
        return False
    msg = MIMEMultipart("alternative")
    score = job.priority_score or job.match_score
    msg["Subject"] = f"[{score:.1f}分] {job.company} | {job.title}"
    msg["From"] = Env.SMTP_USER
    msg["To"] = Env.NOTIFY_EMAIL_TO
    msg.attach(MIMEText(_build_html(job, highlight), "html", "utf-8"))
    try:
        await aiosmtplib.send(
            msg, hostname=Env.SMTP_HOST, port=Env.SMTP_PORT,
            username=Env.SMTP_USER, password=Env.SMTP_PASSWORD, use_tls=True, timeout=60,
        )
        return True
    except Exception as e:
        logger.error(f"[Email] 推送失败: {e}")
        return False


# ── 每日扫描报告 ──────────────────────────────────────

def _build_scan_table_html(jobs: list[Job]) -> str:
    rows = ""
    for job in jobs:
        pub  = job.published_at.strftime("%Y-%m-%d") if job.published_at else "—"
        disc = job.discovered_at.strftime("%m/%d %H:%M") if job.discovered_at else "—"
        rows += f"""
        <tr>
          <td style="padding:6px 8px;font-size:12px;color:#6b7280">{job.id[:8]}</td>
          <td style="padding:6px 8px;font-weight:500">{job.company}</td>
          <td style="padding:6px 8px">{job.title}</td>
          <td style="padding:6px 8px;color:#6b7280;font-size:12px">{job.location or '—'}</td>
          <td style="padding:6px 8px;font-size:12px">{pub}</td>
          <td style="padding:6px 8px;font-size:12px;color:#6b7280">{disc}</td>
          <td style="padding:6px 8px">
            <a href="{job.url}" style="color:#2563eb;text-decoration:none;font-size:12px">查看 →</a>
          </td>
        </tr>"""
    return f"""
<html><body style="font-family:sans-serif;padding:20px;max-width:900px;margin:auto">
  <h2>📋 今日岗位扫描报告</h2>
  <p style="color:#6b7280">{datetime.now().strftime('%Y-%m-%d %H:%M')} | 共 <strong>{len(jobs)}</strong> 个财务岗位</p>
  <table style="width:100%;border-collapse:collapse;font-size:13px">
    <thead><tr style="background:#f3f4f6">
      <th style="padding:8px;text-align:left;border-bottom:2px solid #e5e7eb">Job ID</th>
      <th style="padding:8px;text-align:left;border-bottom:2px solid #e5e7eb">公司</th>
      <th style="padding:8px;text-align:left;border-bottom:2px solid #e5e7eb">职位</th>
      <th style="padding:8px;text-align:left;border-bottom:2px solid #e5e7eb">地点</th>
      <th style="padding:8px;text-align:left;border-bottom:2px solid #e5e7eb">发布日期</th>
      <th style="padding:8px;text-align:left;border-bottom:2px solid #e5e7eb">发现时间</th>
      <th style="padding:8px;text-align:left;border-bottom:2px solid #e5e7eb">链接</th>
    </tr></thead>
    <tbody>{rows}</tbody>
  </table>
</body></html>"""


async def send_daily_scan_report(jobs: list[Job]) -> bool:
    if not all([Env.SMTP_USER, Env.SMTP_PASSWORD, Env.NOTIFY_EMAIL_TO]) or not jobs:
        return False
    msg = MIMEMultipart("alternative")
    msg["Subject"] = f"[job-hunter] 今日扫描 {datetime.now().strftime('%m/%d')} · {len(jobs)} 个财务岗位"
    msg["From"] = Env.SMTP_USER
    msg["To"] = Env.NOTIFY_EMAIL_TO
    msg.attach(MIMEText(_build_scan_table_html(jobs), "html", "utf-8"))
    try:
        await aiosmtplib.send(
            msg, hostname=Env.SMTP_HOST, port=Env.SMTP_PORT,
            username=Env.SMTP_USER, password=Env.SMTP_PASSWORD, use_tls=True, timeout=60,
        )
        logger.info(f"[Email] 扫描报告已发送，{len(jobs)} 个岗位")
        return True
    except Exception as e:
        logger.error(f"[Email] 扫描报告失败: {e}")
        return False


# ── 每日评分报告 ──────────────────────────────────────

def _build_score_table_html(jobs: list[Job]) -> str:
    rows = ""
    for rank, job in enumerate(jobs, 1):
        score = job.priority_score or job.match_score
        color = _score_color(score)
        generated = "✅ 已生成" if job.resume_generated else "—"
        pub = job.published_at.strftime("%Y-%m-%d") if job.published_at else "—"
        rows += f"""
        <tr>
          <td style="padding:6px 8px;text-align:center;color:#6b7280">{rank}</td>
          <td style="padding:6px 8px;font-size:12px;color:#9ca3af">{job.id[:8]}</td>
          <td style="padding:6px 8px;font-weight:500">{job.company}</td>
          <td style="padding:6px 8px">{job.title}</td>
          <td style="padding:6px 8px;text-align:center">
            <span style="color:{color};font-weight:bold">{score:.1f}</span>
          </td>
          <td style="padding:6px 8px;font-size:12px;color:#6b7280">{pub}</td>
          <td style="padding:6px 8px;font-size:12px;color:#6b7280">{job.match_reason[:30] if job.match_reason else '—'}</td>
          <td style="padding:6px 8px;font-size:12px;color:#22c55e">{generated}</td>
          <td style="padding:6px 8px">
            <a href="{job.url}" style="color:#2563eb;text-decoration:none;font-size:12px">申请 →</a>
          </td>
        </tr>"""
    return f"""
<html><body style="font-family:sans-serif;padding:20px;max-width:1000px;margin:auto">
  <h2>🏆 今日评分报告（满分10分）</h2>
  <p style="color:#6b7280">{datetime.now().strftime('%Y-%m-%d %H:%M')} | 共 <strong>{len(jobs)}</strong> 个已评分岗位</p>
  <table style="width:100%;border-collapse:collapse;font-size:13px">
    <thead><tr style="background:#f3f4f6">
      <th style="padding:8px;text-align:center;border-bottom:2px solid #e5e7eb">#</th>
      <th style="padding:8px;text-align:left;border-bottom:2px solid #e5e7eb">Job ID</th>
      <th style="padding:8px;text-align:left;border-bottom:2px solid #e5e7eb">公司</th>
      <th style="padding:8px;text-align:left;border-bottom:2px solid #e5e7eb">职位</th>
      <th style="padding:8px;text-align:center;border-bottom:2px solid #e5e7eb">评分</th>
      <th style="padding:8px;text-align:left;border-bottom:2px solid #e5e7eb">发布日期</th>
      <th style="padding:8px;text-align:left;border-bottom:2px solid #e5e7eb">评分理由</th>
      <th style="padding:8px;text-align:center;border-bottom:2px solid #e5e7eb">简历</th>
      <th style="padding:8px;text-align:left;border-bottom:2px solid #e5e7eb">链接</th>
    </tr></thead>
    <tbody>{rows}</tbody>
  </table>
</body></html>"""


async def send_daily_score_report(jobs: list[Job]) -> bool:
    if not all([Env.SMTP_USER, Env.SMTP_PASSWORD, Env.NOTIFY_EMAIL_TO]):
        return False
    scored = sorted(
        [j for j in jobs if (j.priority_score or j.match_score) > 0],
        key=lambda j: j.priority_score or j.match_score, reverse=True
    )
    if not scored:
        return True
    msg = MIMEMultipart("alternative")
    msg["Subject"] = (
        f"[job-hunter] 每日评分 {datetime.now().strftime('%m/%d')} · "
        f"TOP: {scored[0].company} {(scored[0].priority_score or scored[0].match_score):.1f}分"
    )
    msg["From"] = Env.SMTP_USER
    msg["To"] = Env.NOTIFY_EMAIL_TO
    msg.attach(MIMEText(_build_score_table_html(scored), "html", "utf-8"))
    try:
        await aiosmtplib.send(
            msg, hostname=Env.SMTP_HOST, port=Env.SMTP_PORT,
            username=Env.SMTP_USER, password=Env.SMTP_PASSWORD, use_tls=True, timeout=60,
        )
        logger.info(f"[Email] 评分报告已发送，{len(scored)} 个岗位")
        return True
    except Exception as e:
        logger.error(f"[Email] 评分报告失败: {e}")
        return False


# ── 简历生成报告（含一键申请按钮）────────────────────────────────────────────

def _build_resume_report_html(jobs: list[Job]) -> str:
    from src.apply_server import build_apply_link

    banner = """
    <div style="background:#eff6ff;border:1px solid #bfdbfe;border-radius:8px;
                padding:14px 18px;margin-bottom:20px;font-size:13px;color:#1e40af">
      <strong>💡 使用前：</strong> 请在终端先运行
      <code style="background:#dbeafe;padding:2px 8px;border-radius:4px;font-size:12px">
        uv run main.py --apply-server
      </code>
      保持运行，然后点"🚀 一键申请"，Playwright 自动打开填写好的申请表，你只需检查后提交。
    </div>"""

    rows = ""
    for rank, job in enumerate(jobs, 1):
        score = job.priority_score or job.match_score
        color = _score_color(score)
        resume_badge = (
            '<span style="color:#16a34a;font-size:13px">✅</span>'
            if job.resume_generated else
            '<span style="color:#ef4444;font-size:13px">❌</span>'
        )
        apply_link = build_apply_link(job.id, job.url, job.company, job.title)

        rows += f"""
        <tr style="border-bottom:1px solid #f3f4f6">
          <td style="padding:8px 10px;text-align:center;color:#9ca3af;font-size:13px">{rank}</td>
          <td style="padding:8px 10px;font-size:11px;color:#9ca3af">{job.id[:8]}</td>
          <td style="padding:8px 10px;font-weight:600;white-space:nowrap">{job.company}</td>
          <td style="padding:8px 10px;font-size:13px">{job.title}</td>
          <td style="padding:8px 10px;text-align:center">
            <span style="color:{color};font-weight:bold;font-size:15px">{score:.1f}</span>
          </td>
          <td style="padding:8px 10px;text-align:center">{resume_badge}</td>
          <td style="padding:8px 10px;text-align:center">
            <a href="{apply_link}"
               style="display:inline-block;background:#16a34a;color:white;
                      padding:5px 14px;border-radius:6px;text-decoration:none;
                      font-size:12px;font-weight:600;white-space:nowrap">
              🚀 一键申请
            </a>
          </td>
          <td style="padding:8px 10px;text-align:center">
            <a href="{job.url}" style="color:#6b7280;text-decoration:none;font-size:12px">
              查看JD →
            </a>
          </td>
        </tr>"""

    generated_count = sum(1 for j in jobs if j.resume_generated)
    return f"""
<html><body style="font-family:-apple-system,BlinkMacSystemFont,sans-serif;
                   padding:24px;max-width:1000px;margin:auto;color:#111">
  <h2 style="margin-bottom:4px">📄 简历生成报告 · 一键申请</h2>
  <p style="color:#6b7280;margin-top:0;font-size:14px">
    {datetime.now().strftime('%Y-%m-%d %H:%M')} &nbsp;·&nbsp;
    共 <strong>{len(jobs)}</strong> 个岗位 &nbsp;·&nbsp;
    简历已生成 <strong style="color:#16a34a">{generated_count}</strong> 份
  </p>

  {banner}

  <table style="width:100%;border-collapse:collapse;font-size:13px">
    <thead>
      <tr style="background:#f9fafb;border-bottom:2px solid #e5e7eb">
        <th style="padding:10px;text-align:center">#</th>
        <th style="padding:10px;text-align:left">Job ID</th>
        <th style="padding:10px;text-align:left">公司</th>
        <th style="padding:10px;text-align:left">职位</th>
        <th style="padding:10px;text-align:center">评分</th>
        <th style="padding:10px;text-align:center">简历</th>
        <th style="padding:10px;text-align:center">申请</th>
        <th style="padding:10px;text-align:center">JD</th>
      </tr>
    </thead>
    <tbody>{rows}</tbody>
  </table>

  <p style="font-size:11px;color:#9ca3af;margin-top:24px">
    job-hunter · 申请服务运行于 http://localhost:8765
  </p>
</body></html>"""


# ── 每次流水线扫描后：新增岗位 Batch 邮件 ────────────────────────────────────

def _build_pipeline_batch_html(jobs: list[Job], run_stats: dict) -> str:
    """每次2小时扫描结束后，发送本批新增+评分岗位汇总邮件。"""
    rows = ""
    for rank, job in enumerate(jobs, 1):
        score = job.priority_score or job.match_score
        color = _score_color(score)
        pub   = job.published_at.strftime("%Y-%m-%d")  if job.published_at  else "—"
        disc  = job.discovered_at.strftime("%m/%d %H:%M") if job.discovered_at else "—"
        reason_short = (job.match_reason or "—")[:40]
        rows += f"""
        <tr style="border-bottom:1px solid #f3f4f6">
          <td style="padding:6px 10px;text-align:center;color:#9ca3af;font-size:12px">{rank}</td>
          <td style="padding:6px 10px;font-size:11px;color:#9ca3af">{job.id[:8]}</td>
          <td style="padding:6px 10px;font-weight:600;white-space:nowrap">{job.company}</td>
          <td style="padding:6px 10px;font-size:13px">{job.title}</td>
          <td style="padding:6px 10px;text-align:center">
            <span style="color:{color};font-weight:bold;font-size:15px">{score:.1f}</span>
          </td>
          <td style="padding:6px 10px;font-size:12px;color:#6b7280">{job.location or '—'}</td>
          <td style="padding:6px 10px;font-size:12px;color:#6b7280">{pub}</td>
          <td style="padding:6px 10px;font-size:12px;color:#6b7280">{disc}</td>
          <td style="padding:6px 10px;font-size:12px;color:#6b7280">{reason_short}</td>
          <td style="padding:6px 10px">
            <a href="{job.url}" style="color:#2563eb;text-decoration:none;font-size:12px">申请 →</a>
          </td>
        </tr>"""

    total_raw      = run_stats.get("total_raw", 0)
    total_new      = run_stats.get("total_new", 0)
    total_finance  = run_stats.get("total_finance", 0)
    high_score_cnt = run_stats.get("high_score_count", 0)

    return f"""
<html><body style="font-family:-apple-system,BlinkMacSystemFont,sans-serif;
                   padding:24px;max-width:1020px;margin:auto;color:#111">
  <h2 style="margin-bottom:4px">🔍 本次扫描新增岗位 · {datetime.now().strftime('%m/%d %H:%M')}</h2>
  <p style="color:#6b7280;margin-top:0;font-size:13px">
    本轮采集 <strong>{total_raw}</strong> 个原始岗位 &nbsp;·&nbsp;
    去重新增 <strong>{total_new}</strong> 个 &nbsp;·&nbsp;
    财务相关 <strong>{total_finance}</strong> 个 &nbsp;·&nbsp;
    已评分入表 <strong>{len(jobs)}</strong> 个 &nbsp;·&nbsp;
    🔥 高分立即推送 <strong style="color:#16a34a">{high_score_cnt}</strong> 个
  </p>

  <table style="width:100%;border-collapse:collapse;font-size:13px">
    <thead>
      <tr style="background:#f9fafb;border-bottom:2px solid #e5e7eb">
        <th style="padding:8px 10px;text-align:center">#</th>
        <th style="padding:8px 10px;text-align:left">Job ID</th>
        <th style="padding:8px 10px;text-align:left">公司</th>
        <th style="padding:8px 10px;text-align:left">职位</th>
        <th style="padding:8px 10px;text-align:center">评分</th>
        <th style="padding:8px 10px;text-align:left">地点</th>
        <th style="padding:8px 10px;text-align:left">发布日期</th>
        <th style="padding:8px 10px;text-align:left">发现时间</th>
        <th style="padding:8px 10px;text-align:left">评分理由</th>
        <th style="padding:8px 10px;text-align:left">链接</th>
      </tr>
    </thead>
    <tbody>{rows}</tbody>
  </table>

  <p style="font-size:11px;color:#9ca3af;margin-top:20px">
    job-hunter · 自动化扫描 · 每2小时触发一次
  </p>
</body></html>"""


async def send_pipeline_batch_report(jobs: list[Job], run_stats: dict) -> bool:
    """每次 run_pipeline() 扫描结束后，批量发送本轮新增评分岗位至邮箱。

    Args:
        jobs:      本次流水线新增并已完成评分的财务岗位列表（按评分降序）
        run_stats: 流水线统计摘要，包含 total_raw / total_new / total_finance / high_score_count
    """
    if not all([Env.SMTP_USER, Env.SMTP_PASSWORD, Env.NOTIFY_EMAIL_TO]):
        logger.warning("[Email] SMTP 未配置，跳过流水线批量报告")
        return False
    if not jobs:
        logger.info("[Email] 本次流水线无新增评分岗位，跳过邮件")
        return True

    scored_jobs = sorted(
        [j for j in jobs if (j.priority_score or j.match_score) > 0],
        key=lambda j: j.priority_score or j.match_score,
        reverse=True,
    )
    if not scored_jobs:
        return True

    top_job = scored_jobs[0]
    top_score = top_job.priority_score or top_job.match_score

    msg = MIMEMultipart("alternative")
    msg["Subject"] = (
        f"[job-hunter] 新增 {len(scored_jobs)} 个岗位 · "
        f"{datetime.now().strftime('%m/%d %H:%M')} · "
        f"TOP: {top_job.company} {top_score:.1f}分"
    )
    msg["From"] = Env.SMTP_USER
    msg["To"]   = Env.NOTIFY_EMAIL_TO
    msg.attach(MIMEText(_build_pipeline_batch_html(scored_jobs, run_stats), "html", "utf-8"))

    try:
        await aiosmtplib.send(
            msg,
            hostname=Env.SMTP_HOST, port=Env.SMTP_PORT,
            username=Env.SMTP_USER, password=Env.SMTP_PASSWORD,
            use_tls=True, timeout=60,
        )
        logger.info(f"[Email] 流水线批量报告已发送: {len(scored_jobs)} 个新增岗位")
        return True
    except Exception as e:
        logger.error(f"[Email] 流水线批量报告失败: {e}")
        return False


async def send_resume_batch_report(jobs: list[Job]) -> bool:
    if not all([Env.SMTP_USER, Env.SMTP_PASSWORD, Env.NOTIFY_EMAIL_TO]):
        logger.warning("[Email] SMTP 未配置，跳过简历报告")
        return False
    if not jobs:
        return True

    generated = sum(1 for j in jobs if j.resume_generated)
    msg = MIMEMultipart("alternative")
    msg["Subject"] = (
        f"[job-hunter] 简历报告 {datetime.now().strftime('%m/%d')} · "
        f"{generated}/{len(jobs)} 份已生成 · 🚀 点击一键申请"
    )
    msg["From"] = Env.SMTP_USER
    msg["To"] = Env.NOTIFY_EMAIL_TO
    msg.attach(MIMEText(_build_resume_report_html(jobs), "html", "utf-8"))

    try:
        await aiosmtplib.send(
            msg, hostname=Env.SMTP_HOST, port=Env.SMTP_PORT,
            username=Env.SMTP_USER, password=Env.SMTP_PASSWORD, use_tls=True, timeout=60,
        )
        logger.info(f"[Email] 简历报告已发送: {generated}/{len(jobs)} 已生成")
        return True
    except Exception as e:
        logger.error(f"[Email] 简历报告失败: {e}")
        return False
