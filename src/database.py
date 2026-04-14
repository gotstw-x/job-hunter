"""
数据库层
使用 SQLAlchemy Core（轻量），支持：
  · Supabase PostgreSQL（生产）→ DATABASE_URL=postgresql://...
  · 本地 SQLite（开发回退）    → DATABASE_URL=sqlite:///./data/jobs.db
"""
from __future__ import annotations

import hashlib
from datetime import datetime
from enum import Enum
from typing import Optional

from sqlalchemy import (
    Boolean, Column, DateTime, Float, String, Text,
    create_engine, select, update,
)
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from src.config import Env


# ── ORM 模型 ───────────────────────────────────────────

class Base(DeclarativeBase):
    pass


class JobStatus(str, Enum):
    NEW = "new"                           # 新发现，已筛选，待评分
    SCORED = "scored"                     # 已 AI 评分
    NOTIFIED = "notified"                 # 已推送（Telegram/邮件）
    RESUME_GENERATED = "resume_generated" # 已生成简历
    APPLIED = "applied"                   # 已投递（手动标记）
    IGNORED = "ignored"                   # 已忽略（非财务相关）
    EXPIRED = "expired"                   # 岗位已从招聘平台下线


class Job(Base):
    __tablename__ = "jobs"

    id = Column(String(64), primary_key=True)
    source = Column(String(32), nullable=False, index=True)
    external_id = Column(Text, nullable=False)
    company = Column(Text, nullable=False, index=True)
    title = Column(Text, nullable=False)
    location = Column(Text, default="")
    url = Column(Text, nullable=False)
    description = Column(Text, default="")

    # AI 评分（scorecard 10分制，替代旧 match_score）
    match_score = Column(Float, default=0.0)      # 旧字段保留兼容
    priority_score = Column(Float, default=0.0)   # 新评分卡得分（主要使用）
    score_breakdown = Column(Text, default="")    # 各维度得分明细 JSON
    match_reason = Column(Text, default="")

    status = Column(String(32), default=JobStatus.NEW, index=True)
    discovered_at = Column(DateTime, default=datetime.utcnow)
    scored_at = Column(DateTime, nullable=True)
    notified_at = Column(DateTime, nullable=True)
    applied_at = Column(DateTime, nullable=True)
    published_at = Column(DateTime, nullable=True)  # JD 发布日期（从招聘平台提取）

    resume_paths = Column(Text, default="")
    is_active = Column(Boolean, default=True)   # False = 岗位已下线/过期

    def __repr__(self) -> str:
        return f"<Job {self.company} | {self.title} | score={self.priority_score}>"

    @property
    def resume_generated(self) -> bool:
        return self.status == JobStatus.RESUME_GENERATED


# ── 数据库初始化 ───────────────────────────────────────

_engine = None
_SessionLocal = None


def get_engine():
    global _engine
    if _engine is None:
        url = Env.DATABASE_URL
        connect_args = {}
        if "sqlite" in url:
            connect_args["check_same_thread"] = False
        _engine = create_engine(url, connect_args=connect_args, echo=False)
    return _engine


def init_db() -> None:
    """建表（幂等），支持新旧字段自动 ALTER（SQLite 手动迁移说明见 README）"""
    Base.metadata.create_all(get_engine())
    _migrate_add_columns()


def _migrate_add_columns() -> None:
    """为现有 SQLite 数据库追加新列（幂等，PostgreSQL 由 create_all 处理）"""
    url = Env.DATABASE_URL
    if "sqlite" not in url:
        return  # PostgreSQL 走 create_all
    try:
        from sqlalchemy import text
        with get_engine().connect() as conn:
            existing = [
                row[1] for row in conn.execute(text("PRAGMA table_info(jobs)")).fetchall()
            ]
            new_cols = {
                "priority_score": "REAL DEFAULT 0.0",
                "score_breakdown": "TEXT DEFAULT ''",
                "scored_at": "DATETIME",
                "published_at": "DATETIME",
            }
            for col, typedef in new_cols.items():
                if col not in existing:
                    conn.execute(text(f"ALTER TABLE jobs ADD COLUMN {col} {typedef}"))
                    conn.commit()
    except Exception as e:
        from loguru import logger
        logger.warning(f"[DB] 列迁移失败（可忽略首次建库）: {e}")


def get_session() -> Session:
    global _SessionLocal
    if _SessionLocal is None:
        _SessionLocal = sessionmaker(bind=get_engine(), expire_on_commit=False)
    return _SessionLocal()


# ── 工具函数 ───────────────────────────────────────────

def make_job_id(source: str, external_id: str) -> str:
    raw = f"{source}::{external_id}"
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


# ── CRUD 操作 ──────────────────────────────────────────

def is_job_seen(job_id: str) -> bool:
    with get_session() as s:
        return s.get(Job, job_id) is not None


def _job_to_dict(job: Job) -> dict:
    """把 Job ORM 对象转为纯 dict（用于 Core INSERT）"""
    return {
        "id": job.id, "source": job.source, "external_id": job.external_id,
        "company": job.company, "title": job.title, "location": job.location or "",
        "url": job.url, "description": job.description or "",
        "match_score": job.match_score or 0.0, "priority_score": job.priority_score or 0.0,
        "score_breakdown": job.score_breakdown or "", "match_reason": job.match_reason or "",
        "status": job.status if isinstance(job.status, str) else job.status.value,
        "discovered_at": job.discovered_at, "scored_at": job.scored_at,
        "notified_at": job.notified_at, "applied_at": job.applied_at,
        "published_at": job.published_at, "resume_paths": job.resume_paths or "",
        "is_active": job.is_active if job.is_active is not None else True,
    }


def _upsert_ignore(row: dict):
    """单行 INSERT ... ON CONFLICT DO NOTHING"""
    url = Env.DATABASE_URL
    if "postgresql" in url:
        from sqlalchemy.dialects.postgresql import insert as pg_insert
        return pg_insert(Job.__table__).values(row).on_conflict_do_nothing(
            index_elements=["id"]
        )
    else:
        from sqlalchemy.dialects.sqlite import insert as sqlite_insert
        return sqlite_insert(Job.__table__).values(row).on_conflict_do_nothing()


def _upsert_ignore_many(rows: list[dict]):
    """多行 INSERT ... ON CONFLICT DO NOTHING"""
    url = Env.DATABASE_URL
    if "postgresql" in url:
        from sqlalchemy.dialects.postgresql import insert as pg_insert
        return pg_insert(Job.__table__).values(rows).on_conflict_do_nothing(
            index_elements=["id"]
        )
    else:
        from sqlalchemy.dialects.sqlite import insert as sqlite_insert
        return sqlite_insert(Job.__table__).values(rows).on_conflict_do_nothing()


def save_job(job: Job) -> bool:
    """
    插入单条岗位。使用 ON CONFLICT DO NOTHING，天然幂等。
    PostgreSQL + SQLite 均支持。
    """
    with get_session() as s:
        try:
            row = _job_to_dict(job)
            stmt = _upsert_ignore(row)
            result = s.execute(stmt)
            s.commit()
            return (result.rowcount or 0) > 0
        except Exception:
            s.rollback()
            return False


def update_job_status(job_id: str, status: JobStatus, **kwargs) -> None:
    with get_session() as s:
        values = {"status": status, **kwargs}
        s.execute(update(Job).where(Job.id == job_id).values(**values))
        s.commit()


def update_job_score(job_id: str, priority_score: float, breakdown: str, reason: str) -> None:
    """更新 AI 评分卡得分"""
    with get_session() as s:
        s.execute(
            update(Job).where(Job.id == job_id).values(
                priority_score=priority_score,
                match_score=priority_score,   # 保持旧字段同步
                score_breakdown=breakdown,
                match_reason=reason,
                status=JobStatus.SCORED,
                scored_at=datetime.utcnow(),
            )
        )
        s.commit()


def get_jobs_by_status(status: JobStatus) -> list[Job]:
    with get_session() as s:
        return list(s.scalars(select(Job).where(Job.status == status)))


def get_recent_jobs(limit: int = 50) -> list[Job]:
    with get_session() as s:
        return list(
            s.scalars(
                select(Job).order_by(Job.discovered_at.desc()).limit(limit)
            )
        )


def get_all_active_jobs() -> list[Job]:
    """获取所有在线（非过期、非忽略）岗位，按评分降序"""
    with get_session() as s:
        return list(
            s.scalars(
                select(Job)
                .where(Job.is_active == True)
                .where(Job.status != JobStatus.IGNORED)
                .where(Job.status != JobStatus.EXPIRED)
                .order_by(Job.priority_score.desc())
            )
        )


def get_top_ungenerated_jobs(n: int = 50) -> list[Job]:
    """获取评分最高、尚未生成简历的岗位（用于午夜批量生成）"""
    with get_session() as s:
        return list(
            s.scalars(
                select(Job)
                .where(Job.is_active == True)
                .where(Job.status == JobStatus.SCORED)
                .where(Job.status != JobStatus.IGNORED)
                .order_by(Job.priority_score.desc())
                .limit(n)
            )
        )


def get_unscored_jobs() -> list[Job]:
    """获取已筛选但尚未评分的岗位"""
    with get_session() as s:
        return list(
            s.scalars(
                select(Job)
                .where(Job.status == JobStatus.NEW)
                .where(Job.is_active == True)
            )
        )


def get_scored_jobs_for_report() -> list[Job]:
    """获取所有已评分的活跃岗位（用于每日评分报告）"""
    with get_session() as s:
        return list(
            s.scalars(
                select(Job)
                .where(Job.status.in_([
                    JobStatus.SCORED, JobStatus.NOTIFIED,
                    JobStatus.RESUME_GENERATED, JobStatus.APPLIED,
                ]))
                .where(Job.is_active == True)
                .order_by(Job.priority_score.desc())
            )
        )


def mark_expired_jobs(active_external_ids: set[str]) -> int:
    """
    将本次扫描中已消失的岗位标记为 EXPIRED + is_active=False。
    active_external_ids: 本次采集到的所有 external_id 集合。
    返回过期岗位数。
    """
    with get_session() as s:
        active_jobs = list(
            s.scalars(
                select(Job)
                .where(Job.is_active == True)
                .where(Job.status != JobStatus.IGNORED)
            )
        )
        expired_count = 0
        for job in active_jobs:
            if job.external_id not in active_external_ids:
                job.is_active = False
                job.status = JobStatus.EXPIRED
                expired_count += 1
        s.commit()
        return expired_count

def get_seen_ids(candidate_ids: list[str]) -> set[str]:
    """批量查询已存在的 job_id 集合（替代逐个 is_job_seen，避免 N+1 查询）"""
    if not candidate_ids:
        return set()
    with get_session() as s:
        from sqlalchemy import select as sa_select
        rows = s.scalars(
            sa_select(Job.id).where(Job.id.in_(candidate_ids))
        ).all()
        return set(rows)



def bulk_save_jobs(jobs: list[Job]) -> int:
    """
    批量插入岗位，ON CONFLICT DO NOTHING — 已存在的行静默跳过，不报错。
    返回实际插入数量。分批处理（每批500条）避免参数过多。
    """
    if not jobs:
        return 0
    BATCH = 500
    inserted = 0
    with get_session() as s:
        for i in range(0, len(jobs), BATCH):
            batch = jobs[i:i + BATCH]
            rows = [_job_to_dict(j) for j in batch]
            stmt = _upsert_ignore_many(rows)
            result = s.execute(stmt)
            inserted += result.rowcount or 0
        s.commit()
    return inserted
