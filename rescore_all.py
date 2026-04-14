import asyncio, json
from src.config import load_config, Env
from src.database import get_session, Job, JobStatus, update_job_score
from src.collectors.base import RawJob
from src.matcher.ai_matcher import batch_score
from sqlalchemy import select

async def rescore():
    Env.validate()
    cfg = load_config()
    with get_session() as s:
        jobs = list(s.scalars(
            select(Job)
            .where(Job.status != JobStatus.IGNORED)
            .where(Job.status != JobStatus.EXPIRED)
            .where(Job.is_active == True)
            .where(Job.priority_score == 0.0)
        ))
    print(f"待重评分: {len(jobs)} 个岗位，开始...", flush=True)
    raw_jobs = [
        RawJob(source=j.source, external_id=j.external_id,
               company=j.company, title=j.title,
               location=j.location, url=j.url,
               description=j.description or "")
        for j in jobs
    ]
    BATCH, ok = 200, 0
    for i in range(0, len(raw_jobs), BATCH):
        batch = raw_jobs[i:i+BATCH]
        job_slice = jobs[i:i+BATCH]
        print(f"[批次 {i//BATCH+1}] 评分 {i+1}~{i+len(batch)}...", flush=True)
        results = await batch_score(batch, cfg.preferences)
        for raw, result in results:
            score = result.get("score", 0.0)
            if score > 0:
                job_id = next(j.id for j in job_slice if j.external_id == raw.external_id)
                update_job_score(job_id, score,
                    json.dumps(result.get("breakdown", {}), ensure_ascii=False),
                    result.get("reason", ""))
                ok += 1
        print(f"[批次 {i//BATCH+1}] 完成，累计成功 {ok}", flush=True)
    print(f"✅ 全部完成: {ok}/{len(jobs)} 成功", flush=True)

asyncio.run(rescore())
