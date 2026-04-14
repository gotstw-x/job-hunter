"""
today_jobs.py — 查看今日新增岗位
用法:
  cd ~/job-hunter
  uv run python today_jobs.py
"""

import os
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv
load_dotenv(Path(__file__).parent / ".env")

from sqlalchemy import create_engine, select, Column, String, Float, Text, DateTime, Boolean
from sqlalchemy.orm import sessionmaker, DeclarativeBase

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./data/jobs.db")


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
    published_at   = Column(DateTime, nullable=True)
    is_active      = Column(Boolean, default=True)


engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False} if "sqlite" in DATABASE_URL else {},
)
Session = sessionmaker(bind=engine)


def main():
    today = datetime.now().date()

    with Session() as s:
        all_jobs = list(s.scalars(
            select(Job)
            .where(Job.status != "ignored")
            .where(Job.is_active == True)
            .order_by(Job.discovered_at.desc())
        ))

    today_jobs = [
        j for j in all_jobs
        if j.discovered_at and j.discovered_at.date() == today
    ]

    if not today_jobs:
        print(f"\n📭 今日（{today}）暂无新增岗位\n")
        return

    today_jobs.sort(
        key=lambda j: j.priority_score or j.match_score or 0,
        reverse=True,
    )

    print(f"\n📋 今日新增岗位 {today} — 共 {len(today_jobs)} 个\n")
    print(f"{'#':<4} {'评分':<6} {'公司':<22} {'职位':<35} {'地点':<18} {'状态':<20} 申请链接")
    print("─" * 135)

    for i, job in enumerate(today_jobs, 1):
        score     = job.priority_score or job.match_score or 0
        score_str = f"{score:.1f}" if score else "—"
        company   = (job.company or "")[:20]
        title     = (job.title or "")[:33]
        location  = (job.location or "—")[:16]
        status    = job.status or ""
        url       = job.url or ""
        prefix    = "🔥" if score >= 9 else ("⭐" if score >= 7 else "  ")

        print(f"{prefix}{i:<3} {score_str:<6} {company:<22} {title:<35} {location:<18} {status:<20} {url}")

    print("─" * 135)
    high = [j for j in today_jobs if (j.priority_score or j.match_score or 0) >= 8]
    print(f"\n合计 {len(today_jobs)} 个 | 高分(≥8分) {len(high)} 个")
    if high:
        print("🔥 " + "  ".join(f"{j.company}({j.priority_score or j.match_score:.1f})" for j in high[:8]))
    print()


if __name__ == "__main__":
    main()
