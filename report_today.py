"""
report_today.py — 发送今日新增岗位邮件报告

用法:
  cd ~/job-hunter
  uv run python report_today.py
  uv run python report_today.py --hours 24   # 最近24小时（默认）
  uv run python report_today.py --hours 12   # 最近12小时
"""

import argparse
import asyncio
from datetime import datetime, timedelta
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path

import aiosmtplib
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env")

import os
SMTP_HOST = os.getenv("SMTP_HOST", "smtp.gmail.com")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER = os.getenv("SMTP_USER", "")
SMTP_PASS = os.getenv("SMTP_PASSWORD", "")
EMAIL_TO  = os.getenv("NOTIFY_EMAIL_TO", "selenejin007@gmail.com")
DB_URL    = os.getenv("DATABASE_URL", "sqlite:///./data/jobs.db")


def get_recent_jobs(hours: int = 24):
    from sqlalchemy import create_engine, select, Column, String, Float, Text, DateTime, Boolean
    from sqlalchemy.orm import sessionmaker, DeclarativeBase

    class Base(DeclarativeBase):
        pass

    class Job(Base):
        __tablename__ = "jobs"
        id             = Column(String(64), primary_key=True)
        company        = Column(String(128))
        title          = Column(String(256))
        location       = Column(String(256))
        url            = Column(String(1024))
        priority_score = Column(Float, default=0.0)
        match_score    = Column(Float, default=0.0)
        match_reason   = Column(Text, default="")
        status         = Column(String(32))
        discovered_at  = Column(DateTime)
        published_at   = Column(DateTime)
        is_active      = Column(Boolean, default=True)
        resume_paths   = Column(Text, default="")

        @property
        def resume_generated(self):
            return self.status == "resume_generated"

    connect_args = {"check_same_thread": False} if "sqlite" in DB_URL else {}
    engine = create_engine(DB_URL, connect_args=connect_args, echo=False)
    Session = sessionmaker(bind=engine)

    # 用 UTC 时间往前推 N 小时，兼容所有时区存储方式
    since_utc = datetime.utcnow() - timedelta(hours=hours)

    with Session() as s:
        jobs = list(s.scalars(
            select(Job)
            .where(Job.discovered_at >= since_utc)
            .where(Job.status != "ignored")
            .order_by(Job.priority_score.desc(), Job.match_score.desc())
        ))
    return jobs


def score_color(score: float) -> str:
    if score >= 9: return "#16a34a"
    if score >= 7: return "#2563eb"
    if score >= 5: return "#d97706"
    return "#9ca3af"


def build_html(jobs: list, hours: int) -> str:
    rows = ""
    for rank, job in enumerate(jobs, 1):
        score = job.priority_score or job.match_score or 0
        color = score_color(score)
        pub  = job.published_at.strftime("%Y-%m-%d") if job.published_at else "—"
        disc = job.discovered_at.strftime("%m/%d %H:%M") if job.discovered_at else "—"
        resume_badge = "✅" if job.resume_generated else "—"
        rows += f"""
        <tr style="border-bottom:1px solid #f3f4f6">
          <td style="padding:7px 10px;text-align:center;color:#9ca3af;font-size:12px">{rank}</td>
          <td style="padding:7px 10px;font-size:11px;color:#9ca3af">{job.id[:8]}</td>
          <td style="padding:7px 10px;font-weight:600;white-space:nowrap">{job.company}</td>
          <td style="padding:7px 10px;font-size:13px">{job.title}</td>
          <td style="padding:7px 10px;color:#6b7280;font-size:12px">{job.location or '—'}</td>
          <td style="padding:7px 10px;text-align:center">
            <span style="color:{color};font-weight:bold;font-size:14px">{score:.1f}</span>
          </td>
          <td style="padding:7px 10px;font-size:12px;color:#6b7280">{pub}</td>
          <td style="padding:7px 10px;font-size:12px;color:#6b7280;text-align:center">{disc}</td>
          <td style="padding:7px 10px;text-align:center;font-size:13px">{resume_badge}</td>
          <td style="padding:7px 10px">
            <a href="{job.url}" style="color:#2563eb;text-decoration:none;font-size:12px">申请 →</a>
          </td>
        </tr>"""

    return f"""
<html><body style="font-family:-apple-system,sans-serif;padding:24px;max-width:1050px;margin:auto;color:#111">
  <h2 style="margin-bottom:4px">📋 最近 {hours} 小时新增岗位报告</h2>
  <p style="color:#6b7280;margin-top:0;font-size:14px">
    发送时间：{datetime.now().strftime('%Y-%m-%d %H:%M')} &nbsp;·&nbsp;
    共 <strong>{len(jobs)}</strong> 个新增财务岗位
  </p>
  <table style="width:100%;border-collapse:collapse;font-size:13px">
    <thead>
      <tr style="background:#f9fafb;border-bottom:2px solid #e5e7eb">
        <th style="padding:9px 10px;text-align:center">#</th>
        <th style="padding:9px 10px;text-align:left">Job ID</th>
        <th style="padding:9px 10px;text-align:left">公司</th>
        <th style="padding:9px 10px;text-align:left">职位</th>
        <th style="padding:9px 10px;text-align:left">地点</th>
        <th style="padding:9px 10px;text-align:center">评分</th>
        <th style="padding:9px 10px;text-align:left">发布日期</th>
        <th style="padding:9px 10px;text-align:center">发现时间</th>
        <th style="padding:9px 10px;text-align:center">简历</th>
        <th style="padding:9px 10px;text-align:left">链接</th>
      </tr>
    </thead>
    <tbody>{rows if rows else '<tr><td colspan="10" style="padding:20px;text-align:center;color:#9ca3af">暂无新增岗位</td></tr>'}</tbody>
  </table>
  <p style="font-size:11px;color:#9ca3af;margin-top:24px">job-hunter · 新增岗位报告</p>
</body></html>"""


async def send_report(jobs: list, hours: int):
    if not all([SMTP_USER, SMTP_PASS, EMAIL_TO]):
        print("⚠ SMTP 未配置，无法发送邮件")
        return False

    msg = MIMEMultipart("alternative")
    msg["Subject"] = (
        f"[job-hunter] 最近{hours}h新增岗位 {datetime.now().strftime('%m/%d %H:%M')} "
        f"· {len(jobs)} 个"
    )
    msg["From"] = SMTP_USER
    msg["To"]   = EMAIL_TO
    msg.attach(MIMEText(build_html(jobs, hours), "html", "utf-8"))

    try:
        await aiosmtplib.send(
            msg,
            hostname=SMTP_HOST, port=SMTP_PORT,
            username=SMTP_USER, password=SMTP_PASS,
            start_tls=True,
        )
        print(f"✅ 邮件已发送至 {EMAIL_TO}，共 {len(jobs)} 个岗位")
        return True
    except Exception as e:
        print(f"❌ 邮件发送失败: {e}")
        return False


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--hours", type=int, default=24, help="查询最近N小时（默认24）")
    args = parser.parse_args()

    print(f"🔍 查询最近 {args.hours} 小时新增岗位（UTC 时间基准）...")
    jobs = get_recent_jobs(args.hours)
    print(f"   找到 {len(jobs)} 个")

    if not jobs:
        print("暂无新增岗位，不发送邮件。")
        return

    # 终端预览
    print(f"\n{'─'*65}")
    print(f"{'#':>3}  {'公司':<22} {'评分':>5}  {'职位'}")
    print(f"{'─'*65}")
    for i, job in enumerate(jobs[:30], 1):
        score = job.priority_score or job.match_score or 0
        print(f"{i:>3}  {job.company[:22]:<22} {score:>5.1f}  {job.title[:35]}")
    if len(jobs) > 30:
        print(f"    ... 还有 {len(jobs)-30} 个")
    print(f"{'─'*65}\n")

    await send_report(jobs, args.hours)


if __name__ == "__main__":
    asyncio.run(main())
