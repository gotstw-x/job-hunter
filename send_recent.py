"""
send_recent.py — 从数据库捞出最近N小时新增岗位，直接发邮件

用法：
  uv run python send_recent.py           # 默认最近6小时
  uv run python send_recent.py --hours 12
  uv run python send_recent.py --hours 24
  uv run python send_recent.py --all-scored  # 所有 scored 状态岗位（按评分降序，最多100条）
"""
import argparse
import asyncio
from datetime import datetime, timedelta

from dotenv import load_dotenv
load_dotenv()

from src.config import Env
from src.database import init_db, get_session, Job, JobStatus
from src.notifier.email_notifier import send_daily_score_report
from sqlalchemy import select

from loguru import logger


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--hours", type=float, default=6, help="查最近N小时（默认6）")
    parser.add_argument("--all-scored", action="store_true", help="捞所有scored状态岗位（最多100条）")
    args = parser.parse_args()

    init_db()

    with get_session() as s:
        if args.all_scored:
            jobs = list(s.scalars(
                select(Job)
                .where(Job.status.in_([JobStatus.SCORED, JobStatus.NOTIFIED, JobStatus.RESUME_GENERATED]))
                .where(Job.is_active == True)
                .order_by(Job.priority_score.desc(), Job.match_score.desc())
                .limit(100)
            ))
            label = f"全部 scored 岗位（前100）"
        else:
            since = datetime.utcnow() - timedelta(hours=args.hours)
            jobs = list(s.scalars(
                select(Job)
                .where(Job.status != JobStatus.IGNORED)
                .where(Job.is_active == True)
                .where(Job.discovered_at >= since)
                .order_by(Job.priority_score.desc(), Job.match_score.desc())
            ))
            label = f"最近 {args.hours}h 新增"
        s.expunge_all()

    if not jobs:
        print(f"❌ 没有找到岗位（{label}），不发送")
        return

    print(f"✅ 找到 {len(jobs)} 个岗位（{label}），准备发送邮件...")

    ok = await send_daily_score_report(jobs)
    if ok:
        print(f"📧 邮件已发送至 {Env.NOTIFY_EMAIL_TO}")
    else:
        print("❌ 发送失败，请检查 SMTP 配置")


if __name__ == "__main__":
    asyncio.run(main())
