"""
apply_server.py — 本地申请触发服务
监听 localhost:8765，邮件里的"一键申请"按钮点击后触发 apply.py

启动方式：
  uv run python src/apply_server.py          # 单独启动
  uv run main.py --apply-server              # 随主程序一起启动
"""
from __future__ import annotations

import asyncio
import subprocess
import sys
import urllib.parse
from pathlib import Path

from aiohttp import web
from loguru import logger

PORT = 8765
ROOT = Path(__file__).parent.parent   # job-hunter/
APPLY_SCRIPT = ROOT / "apply.py"


# ── 状态追踪（内存，重启清空）──────────────────────────────────────────────
_launched: dict[str, str] = {}   # job_id → "pending" | "launched" | "submitted"


async def handle_apply(request: web.Request) -> web.Response:
    """
    GET /apply?job_id=xxx&url=https://...
    浏览器点击邮件链接后到达这里，弹出确认页，再点 Launch 才真正开 Playwright。
    """
    job_id = request.rel_url.query.get("job_id", "")
    url    = request.rel_url.query.get("url", "")
    company = request.rel_url.query.get("company", "")
    title   = request.rel_url.query.get("title", "")

    if not job_id or not url:
        return web.Response(text="Missing job_id or url", status=400)

    status = _launched.get(job_id, "pending")

    # ── 确认页 HTML ────────────────────────────────────────────────────────
    html = f"""<!DOCTYPE html>
<html lang="zh">
<head>
  <meta charset="utf-8">
  <title>一键申请 · {company}</title>
  <style>
    body {{ font-family: -apple-system, sans-serif; max-width: 560px;
            margin: 60px auto; padding: 0 24px; color: #111; }}
    h2   {{ font-size: 22px; margin-bottom: 4px; }}
    p    {{ color: #6b7280; margin: 4px 0 24px; }}
    .card {{ background: #f9fafb; border: 1px solid #e5e7eb;
             border-radius: 10px; padding: 20px 24px; margin-bottom: 24px; }}
    .files {{ font-size: 13px; color: #374151; line-height: 1.8; }}
    .files span {{ color: #22c55e; }}
    .btn {{ display: inline-block; padding: 12px 28px; border-radius: 8px;
            font-size: 15px; font-weight: 600; text-decoration: none;
            cursor: pointer; border: none; }}
    .btn-green  {{ background: #16a34a; color: white; margin-right: 12px; }}
    .btn-gray   {{ background: #e5e7eb; color: #374151; }}
    .launched   {{ color: #2563eb; font-weight: 600; margin-top: 16px; }}
    .tag {{ display: inline-block; font-size: 12px; padding: 2px 10px;
            border-radius: 20px; font-weight: 500; }}
    .tag-green {{ background: #dcfce7; color: #15803d; }}
    .tag-blue  {{ background: #dbeafe; color: #1d4ed8; }}
  </style>
</head>
<body>
  <h2>🚀 一键申请</h2>
  <p>{company} · {title}</p>

  <div class="card">
    <div class="files" id="file-info">正在查询本地简历文件…</div>
  </div>

  <div id="action">
    {'<p class="launched">✅ Playwright 已启动，请在浏览器窗口中完成填写。</p>' if status == "launched" else f'''
    <a class="btn btn-green" href="/launch?job_id={job_id}&url={urllib.parse.quote(url)}&company={urllib.parse.quote(company)}&title={urllib.parse.quote(title)}">
      ▶ Launch 自动填写
    </a>
    <a class="btn btn-gray" href="{url}" target="_blank">手动申请 →</a>
    '''}
  </div>

  <script>
    fetch('/files?job_id={job_id}')
      .then(r => r.json())
      .then(d => {{
        const el = document.getElementById('file-info');
        if (d.resume || d.cover_letter) {{
          el.innerHTML =
            (d.resume      ? '<span>✅</span> Resume: '      + d.resume      + '<br>' : '<span style="color:#ef4444">❌</span> Resume 未找到<br>') +
            (d.cover_letter? '<span>✅</span> Cover Letter: ' + d.cover_letter : '<span style="color:#ef4444">❌</span> Cover Letter 未找到');
        }} else {{
          el.innerHTML = '<span style="color:#ef4444">⚠ 未找到对应简历文件，请先生成简历</span>';
        }}
      }});
  </script>
</body>
</html>"""
    return web.Response(text=html, content_type="text/html")


async def handle_files(request: web.Request) -> web.Response:
    """GET /files?job_id=xxx → 返回本地简历文件路径 JSON"""
    job_id = request.rel_url.query.get("job_id", "")
    files = _find_files(job_id)
    return web.json_response(files)


async def handle_launch(request: web.Request) -> web.Response:
    """GET /launch?job_id=xxx&url=... → 真正启动 apply.py 子进程"""
    job_id  = request.rel_url.query.get("job_id", "")
    url     = request.rel_url.query.get("url", "")
    company = request.rel_url.query.get("company", "")
    title   = request.rel_url.query.get("title", "")

    if not job_id or not url:
        return web.Response(text="Missing params", status=400)

    logger.info(f"[ApplyServer] 启动 apply.py: {company} | {title}")

    # 用 uv run 启动，确保使用虚拟环境里的 Playwright
    uv_bin = ROOT / ".venv" / "bin" / "python"
    python_bin = str(uv_bin) if uv_bin.exists() else sys.executable
    cmd = [python_bin, str(APPLY_SCRIPT), "--url", url]
    try:
        subprocess.Popen(
            cmd,
            cwd=str(ROOT),
            start_new_session=True,
        )
        _launched[job_id] = "launched"
        logger.info(f"[ApplyServer] ✅ Playwright 已启动: {url[:60]}")
    except Exception as e:
        logger.error(f"[ApplyServer] 启动失败: {e}")
        return web.Response(text=f"Launch failed: {e}", status=500)

    # 重定向回确认页（显示已启动状态）
    redirect_url = (
        f"/apply?job_id={job_id}"
        f"&url={urllib.parse.quote(url)}"
        f"&company={urllib.parse.quote(company)}"
        f"&title={urllib.parse.quote(title)}"
    )
    raise web.HTTPFound(location=redirect_url)


async def handle_status(request: web.Request) -> web.Response:
    """GET /status → 显示所有已触发的申请状态"""
    rows = "".join(
        f"<tr><td style='padding:6px 12px'>{k[:8]}</td>"
        f"<td style='padding:6px 12px;color:#2563eb'>{v}</td></tr>"
        for k, v in _launched.items()
    )
    html = f"""<!DOCTYPE html><html><body style="font-family:sans-serif;padding:24px">
    <h2>申请状态 ({len(_launched)} 条)</h2>
    <table border="1" cellspacing="0" cellpadding="0"
           style="border-collapse:collapse;font-size:13px">
      <tr style="background:#f3f4f6">
        <th style="padding:6px 12px">Job ID</th>
        <th style="padding:6px 12px">状态</th>
      </tr>
      {rows or "<tr><td colspan='2' style='padding:12px;color:#9ca3af'>暂无记录</td></tr>"}
    </table></body></html>"""
    return web.Response(text=html, content_type="text/html")


def _find_files(job_id: str) -> dict:
    """在 output/ 目录里按 job_id 前6位匹配简历文件"""
    output_dir = ROOT / "output"
    hash6 = job_id[:6]
    files: dict[str, str] = {}
    if not output_dir.exists():
        return files
    for fmt in ["pdf", "docx"]:
        for p in output_dir.glob(f"*{hash6}*.{fmt}"):
            name = p.name.lower()
            if "resume" in name and "resume" not in files:
                files["resume"] = p.name
            elif ("coverletter" in name or "cover_letter" in name) and "cover_letter" not in files:
                files["cover_letter"] = p.name
    return files


def build_apply_link(job_id: str, url: str, company: str, title: str) -> str:
    """生成邮件里使用的一键申请链接"""
    params = urllib.parse.urlencode({
        "job_id":  job_id,
        "url":     url,
        "company": company,
        "title":   title,
    })
    return f"http://localhost:{PORT}/apply?{params}"


async def start_server() -> None:
    app = web.Application()
    app.router.add_get("/apply",  handle_apply)
    app.router.add_get("/launch", handle_launch)
    app.router.add_get("/files",  handle_files)
    app.router.add_get("/status", handle_status)

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", PORT)
    await site.start()
    logger.info(f"[ApplyServer] ✅ 已启动 → http://localhost:{PORT}/status")


if __name__ == "__main__":
    import logging
    logging.basicConfig(level=logging.INFO)
    asyncio.run(start_server())
    asyncio.get_event_loop().run_forever()
