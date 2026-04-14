import asyncio
from src.config import load_config, Env
from src.database import get_session, Job, JobStatus
from src.resume.generator import generate_resume
from sqlalchemy import select

async def run():
    Env.validate()
    load_config()
    with get_session() as s:
        jobs = list(s.scalars(
            select(Job)
            .where(Job.priority_score >= 6.0)
            .where(Job.status != JobStatus.IGNORED)
            .where(Job.status != JobStatus.RESUME_GENERATED)
            .where(Job.is_active == True)
            .order_by(Job.priority_score.desc())
        ))
    print(f"待生成简历: {len(jobs)} 个", flush=True)
    ok, fail = 0, 0
    for i, job in enumerate(jobs, 1):
        print(f"[{i}/{len(jobs)}] {job.company} | {job.title} ({job.priority_score:.1f}分)", flush=True)
        try:
            paths = await generate_resume(job, notify=False)
            if paths:
                ok += 1
                print(f"  ✅ 已生成 {len(paths)} 个文件", flush=True)
            else:
                fail += 1
                print(f"  ❌ 生成失败", flush=True)
        except Exception as e:
            fail += 1
            print(f"  ❌ 异常: {e}", flush=True)
        await asyncio.sleep(3)
    print(f"✅ 完成: {ok} 成功 / {fail} 失败", flush=True)

asyncio.run(run())
