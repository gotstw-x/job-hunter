import os
import re
import psycopg2

conn = psycopg2.connect("postgresql://postgres:V4MRJ_Xeq6_Y9nF@db.hrmrtqvohivuidxodxku.supabase.co:5432/postgres")
cur = conn.cursor()

output_dir = "/Users/selene/job-hunter/output"
files = os.listdir(output_dir)

job_ids = set()
for f in files:
    match = re.search(r'_([a-f0-9]{6})_Resume\.docx$', f)
    if match:
        job_ids.add(match.group(1))

print(f"找到 {len(job_ids)} 个已生成简历的职位")

updated = 0
for short_id in job_ids:
    cur.execute(
        "UPDATE jobs SET status='resume_generated' WHERE id LIKE %s AND status != 'resume_generated'",
        (f'%{short_id}%',)
    )
    updated += cur.rowcount

conn.commit()
cur.close()
conn.close()
print(f"✅ 更新了 {updated} 条记录")
