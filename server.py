"""
job-hunter local file server
放入 ~/job-hunter/ 目录，运行: uv run python server.py
端口: 8765
"""

import base64
import hashlib
import json
import sys
from pathlib import Path
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

sys.path.insert(0, str(Path(__file__).parent))

PORT       = 8765
OUTPUT_DIR = Path(__file__).parent / "output"


def compute_job_id(source: str, external_id: str) -> str:
    return hashlib.sha256(f"{source}::{external_id}".encode()).hexdigest()[:32]


def find_files_by_hash(job_hash6: str) -> dict:
    """直接在 output/ 目录里按6位hash找文件，优先PDF"""
    result = {}
    for fmt in ["pdf", "docx"]:
        for p in OUTPUT_DIR.glob(f"*{job_hash6}*.{fmt}"):
            name = p.name.lower()
            if "resume" in name and "resume" not in result:
                result["resume"] = p
            elif "coverletter" in name and "cover_letter" not in result:
                result["cover_letter"] = p
    return result


def get_job_from_db(job_id: str):
    try:
        from src.database import get_session, Job
        with get_session() as s:
            return s.get(Job, job_id)
    except Exception:
        return None


def file_to_base64(path: Path) -> str | None:
    if not path.exists():
        return None
    return base64.b64encode(path.read_bytes()).decode()


class Handler(BaseHTTPRequestHandler):

    def log_message(self, format, *args):
        print(f"[server] {args[0]} {args[1]}")

    def send_json(self, code, data):
        body = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Content-Length", len(body))
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.end_headers()

    def do_GET(self):
        parsed = urlparse(self.path)
        params = parse_qs(parsed.query)

        if parsed.path == "/ping":
            self.send_json(200, {"ok": True, "output_dir": str(OUTPUT_DIR)})
            return

        # 直接用 hash6 测试，跳过 external_id 计算
        if parsed.path == "/files_by_hash":
            hash6 = params.get("hash", [None])[0]
            if not hash6:
                self.send_json(400, {"error": "Missing hash"})
                return
            files_on_disk = find_files_by_hash(hash6)
            if not files_on_disk:
                self.send_json(404, {"error": f"No files found for hash6={hash6}"})
                return
            result = {"hash6": hash6, "files": {}}
            for key, path in files_on_disk.items():
                b64 = file_to_base64(path)
                if b64:
                    result["files"][key] = {"filename": path.name, "format": path.suffix.lstrip("."), "data": b64[:50] + "..."}
            self.send_json(200, result)
            return

        if parsed.path != "/files":
            self.send_json(404, {"error": "Not found"})
            return

        source      = params.get("source",      [None])[0]
        external_id = params.get("external_id", [None])[0]

        if not source or not external_id:
            self.send_json(400, {"error": "Missing source or external_id"})
            return

        job_id    = compute_job_id(source, external_id)
        job_hash6 = job_id[:6]
        print(f"[server] {source}::{external_id} → job_id={job_id} (hash6={job_hash6})")

        # 优先从 output/ 目录直接搜文件（不依赖数据库）
        files_on_disk = find_files_by_hash(job_hash6)

        # 尝试从 DB 拿 company/title（可选，失败不影响文件返回）
        company, title, status = "", "", ""
        job = get_job_from_db(job_id)
        if job:
            company, title, status = job.company, job.title, job.status

        if not files_on_disk:
            self.send_json(404, {
                "error": "No files found in output/",
                "job_id": job_id,
                "hash6": job_hash6,
                "hint": "Resume may not have been generated yet for this job"
            })
            return

        result = {
            "job_id":  job_id,
            "hash6":   job_hash6,
            "company": company,
            "title":   title,
            "status":  status,
            "files":   {}
        }

        for key, path in files_on_disk.items():
            b64 = file_to_base64(path)
            if b64:
                result["files"][key] = {
                    "filename": path.name,
                    "format":   path.suffix.lstrip("."),
                    "data":     b64,
                }
                print(f"[server]   ✓ {key}: {path.name}")

        self.send_json(200, result)


if __name__ == "__main__":
    server = HTTPServer(("localhost", PORT), Handler)
    print(f"[server] ✓ http://localhost:{PORT}")
    print(f"[server] Output dir: {OUTPUT_DIR} ({len(list(OUTPUT_DIR.glob('*')))} files)")
    print(f"[server] Test: curl 'http://localhost:{PORT}/ping'")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[server] Stopped.")
