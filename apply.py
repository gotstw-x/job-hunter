"""
apply.py — 自动填写基本信息 + 上传简历和 Cover Letter

用法:
  cd ~/job-hunter
  uv run python apply.py --url "https://..."
"""

import argparse
import asyncio
import hashlib
import re
import sys
from pathlib import Path

OUTPUT_DIR = Path(__file__).parent / "output"

PROFILE = {
    "first_name":     "Zixi",
    "last_name":      "Jin",
    "preferred_name": "Selene",
    "email":          "selenejin07@gmail.com",
    "phone":          "2068070396",
    "country":        "United States",
}


def compute_job_id(source, external_id):
    return hashlib.sha256(f"{source}::{external_id}".encode()).hexdigest()[:32]


def find_files(job_id: str) -> dict:
    hash6 = job_id[:6]
    files = {}
    for fmt in ["pdf", "docx"]:
        for p in OUTPUT_DIR.glob(f"*{hash6}*.{fmt}"):
            name = p.name.lower()
            if "resume" in name and "resume" not in files:
                files["resume"] = str(p)
            elif ("coverletter" in name or "cover_letter" in name) and "cover_letter" not in files:
                files["cover_letter"] = str(p)
    return files


def get_target_frame(page):
    for f in page.frames:
        url = f.url.lower()
        if "greenhouse.io" in url or "lever.co" in url or "ashbyhq.com" in url:
            print(f"  [frame] 找到 iframe: {f.url[:70]}")
            return f
    return page


async def safe_fill(frame, selector: str, value: str):
    try:
        loc = frame.locator(selector).first
        if await loc.count() > 0:
            await loc.fill(value, timeout=3000)
            return True
    except Exception:
        pass
    return False


async def fill_basic_info(frame):
    p = PROFILE
    print("  [基本信息] 填写中...")

    # First Name
    filled = await safe_fill(frame,
        '#first_name, input[name="first_name"], input[placeholder*="First" i], '
        '[aria-label*="First Name" i]', p["first_name"])
    print(f"    {'✅' if filled else '⚠'} First Name: {p['first_name']}")

    # Last Name
    filled = await safe_fill(frame,
        '#last_name, input[name="last_name"], input[placeholder*="Last" i], '
        '[aria-label*="Last Name" i]', p["last_name"])
    print(f"    {'✅' if filled else '⚠'} Last Name: {p['last_name']}")

    # Preferred First Name
    filled = await safe_fill(frame,
        '#preferred_name, input[name="preferred_name"], '
        'input[placeholder*="Preferred" i], [aria-label*="Preferred" i]',
        p["preferred_name"])
    print(f"    {'✅' if filled else '⚠'} Preferred Name: {p['preferred_name']}")

    # Email
    filled = await safe_fill(frame,
        '#email, input[type="email"], input[name="email"], '
        '[aria-label*="Email" i]', p["email"])
    print(f"    {'✅' if filled else '⚠'} Email: {p['email']}")

    # Phone
    filled = await safe_fill(frame,
        '#phone, input[type="tel"], input[name="phone"], '
        '[aria-label*="Phone" i]', p["phone"])
    print(f"    {'✅' if filled else '⚠'} Phone: {p['phone']}")

    # Country — 先试 <select>，再试下拉组件
    country_filled = False

    # 原生 select
    try:
        sel = frame.locator('select#country, select[name="country"]').first
        if await sel.count() > 0:
            # 尝试按 label 匹配，再按 value 匹配
            for method in [
                lambda s: s.select_option(label="United States", timeout=3000),
                lambda s: s.select_option(value="US", timeout=3000),
                lambda s: s.select_option(value="United States", timeout=3000),
            ]:
                try:
                    await method(sel)
                    country_filled = True
                    break
                except Exception:
                    continue
    except Exception:
        pass

    # React Select / 自定义下拉
    if not country_filled:
        try:
            # 找 Country 字段容器，点击触发下拉，输入搜索
            ctrl = frame.locator(
                '#country, [aria-label*="Country" i], '
                '.select__control:near(:text("Country")), '
                'div:has-text("Country") .select__control'
            ).first
            await ctrl.click(timeout=2000)
            await frame.wait_for_timeout(300)
            # 输入搜索词
            await frame.keyboard.type("United States", delay=50)
            await frame.wait_for_timeout(400)
            opt = frame.locator(
                '[class*="option"]:has-text("United States"), '
                '[role="option"]:has-text("United States")'
            ).first
            await opt.click(timeout=3000)
            country_filled = True
        except Exception:
            pass

    print(f"    {'✅' if country_filled else '⚠'} Country: United States")


async def upload_one(frame, page, file_path: str, label: str, attach_index: int) -> bool:
    name = Path(file_path).name
    print(f"  [{label}] 上传 {name} ...")

    # 策略1：file chooser 拦截
    for sel in ['button:has-text("Attach")', 'a:has-text("Attach")',
                'button:has-text("Choose file")', 'button:has-text("Upload")']:
        btns = frame.locator(sel)
        count = await btns.count()
        if count == 0:
            continue
        idx = min(attach_index, count - 1)
        try:
            async with page.expect_file_chooser(timeout=5000) as fc_info:
                await btns.nth(idx).click(timeout=3000)
            fc = await fc_info.value
            await fc.set_files(file_path)
            await frame.wait_for_timeout(800)
            print(f"  ✅ {label} → {name}  (chooser[{idx}])")
            return True
        except Exception as e:
            print(f"    ↩ chooser[{idx}]: {e}")

    # 策略2：JS 暴露隐藏 input
    try:
        total = await frame.evaluate(
            'document.querySelectorAll(\'input[type="file"]\').length'
        )
        if total > 0:
            idx = min(attach_index, total - 1)
            await frame.evaluate(f"""
                const el = document.querySelectorAll('input[type="file"]')[{idx}];
                if (el) el.style.cssText =
                    'display:block!important;opacity:1!important;'
                    +'visibility:visible!important;position:fixed;'
                    +'top:0;left:0;width:10px;height:10px;z-index:99999;';
            """)
            await frame.wait_for_timeout(300)
            loc = frame.locator('input[type="file"]').nth(idx)
            await loc.set_input_files(file_path, timeout=5000)
            await frame.wait_for_timeout(500)
            print(f"  ✅ {label} → {name}  (hidden input[{idx}])")
            return True
    except Exception as e:
        print(f"    ↩ JS expose failed: {e}")

    print(f"  ⚠ {label} 上传失败，请手动点 Attach 上传")
    return False


async def upload_files(frame, page, files: dict):
    resume_path = files.get("resume")
    cl_path     = files.get("cover_letter")
    if resume_path:
        await upload_one(frame, page, resume_path, "Resume", attach_index=0)
    if cl_path:
        await page.wait_for_timeout(1000)
        await upload_one(frame, page, cl_path, "Cover Letter", attach_index=1)


async def run(url: str, job_id: str):
    from playwright.async_api import async_playwright

    files = find_files(job_id)
    print(f"\n[apply] URL    : {url}")
    print(f"[apply] Resume : {files.get('resume', '⚠ 未找到')}")
    print(f"[apply] CL     : {files.get('cover_letter', '⚠ 未找到')}")

    if not files.get("resume") and not files.get("cover_letter"):
        print("\n[apply] ⚠ output/ 目录里没有对应文件，请先生成简历。")
        return

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=False, slow_mo=50)
        page = await (await browser.new_context()).new_page()

        print("\n[apply] 打开页面...")
        await page.goto(url, wait_until="domcontentloaded", timeout=30000)
        await page.wait_for_timeout(2000)

        print("\n" + "─" * 52)
        print("[apply] 浏览器已打开。")
        print("[apply] 请手动导航到申请表单页")
        print("[apply] （需要点 'Apply for this role' 进入表单）")
        print("[apply] 看到 First Name / Resume 上传栏后")
        print("[apply] 回到终端按 Enter，自动填写并上传")
        print("─" * 52)
        input("[apply] ▶ 按 Enter 开始...")
        print()

        await page.wait_for_timeout(800)

        # 找到实际操作的 frame
        frame = get_target_frame(page)

        # 填写基本信息
        await fill_basic_info(frame)
        await page.wait_for_timeout(500)

        # 上传文件
        await upload_files(frame, page, files)

        print("\n[apply] ✅ 完成，请在浏览器里填完剩余信息后提交。")
        print("[apply] 按 Ctrl+C 关闭浏览器。\n")
        try:
            await asyncio.Event().wait()
        except (KeyboardInterrupt, SystemExit):
            pass

        await browser.close()


def main():
    parser = argparse.ArgumentParser(description="自动填写基本信息并上传简历")
    parser.add_argument("--url",    help="申请页面 URL")
    parser.add_argument("--id",     help="ATS external job ID")
    parser.add_argument("--source", default="greenhouse")
    args = parser.parse_args()

    if args.url:
        url = args.url
        external_id = None
        for pat in [r'/jobs/(\d+)', r'gh_jid=(\d+)', r'token=(\d+)',
                    r'/(\d{7,})', r'/([0-9a-f-]{8,})']:
            m = re.search(pat, url)
            if m:
                external_id = m.group(1)
                break
        job_id = compute_job_id(args.source, external_id) if external_id else "unknown"
    elif args.id:
        job_id = compute_job_id(args.source, args.id)
        url = f"https://boards.greenhouse.io/embed/job_app?token={args.id}"
    else:
        print("请传入 --url 或 --id")
        sys.exit(1)

    asyncio.run(run(url, job_id))


if __name__ == "__main__":
    main()
