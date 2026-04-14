"""
官网爬虫采集器（Playwright）
用于没有开放 API 的公司官网招聘页
"""
from __future__ import annotations

import asyncio
from urllib.parse import urljoin

from loguru import logger
from playwright.async_api import async_playwright, Page

from src.collectors.base import BaseCollector, RawJob
from src.config import WebsiteTarget


class WebsiteCollector(BaseCollector):
    name = "website"

    def __init__(self, targets: list[WebsiteTarget]) -> None:
        self.targets = targets

    async def fetch(self) -> list[RawJob]:
        all_jobs: list[RawJob] = []
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(
                headless=True,
                args=["--no-sandbox", "--disable-setuid-sandbox"],
            )
            for target in self.targets:
                try:
                    jobs = await self._scrape(browser, target)
                    all_jobs.extend(jobs)
                except Exception as e:
                    logger.warning(f"[Website] {target.alias} 爬取失败: {e}")
            await browser.close()
        logger.info(f"[Website] 共采集 {len(all_jobs)} 个岗位")
        return all_jobs

    async def _scrape(self, browser, target: WebsiteTarget) -> list[RawJob]:
        page: Page = await browser.new_page()
        await page.set_extra_http_headers({
            "User-Agent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            )
        })

        logger.debug(f"[Website] 访问 {target.url}")
        await page.goto(target.url, wait_until="networkidle", timeout=30_000)
        # 等待职位列表出现
        await page.wait_for_selector(target.job_list_selector, timeout=15_000)
        # 简单滚动，触发懒加载
        await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        await asyncio.sleep(1.5)

        items = await page.query_selector_all(target.job_list_selector)
        jobs: list[RawJob] = []

        for item in items:
            try:
                title_el = await item.query_selector(target.title_selector)
                link_el = await item.query_selector(target.link_selector)
                if not title_el or not link_el:
                    continue

                title = (await title_el.inner_text()).strip()
                href = await link_el.get_attribute("href") or ""
                url = urljoin(target.link_prefix or target.url, href)

                # 尝试进入详情页获取 JD 全文（可选，可能较慢）
                description = await self._fetch_description(browser, url)

                jobs.append(RawJob(
                    source=self.name,
                    external_id=url,           # 用 URL 作为 external_id
                    company=target.alias,
                    title=title,
                    location="",               # 官网通常需要额外解析
                    url=url,
                    description=description,
                ))
            except Exception as e:
                logger.debug(f"[Website] 解析单条岗位失败: {e}")

        await page.close()
        logger.debug(f"[Website] {target.alias}: {len(jobs)} 个岗位")
        return jobs

    async def _fetch_description(self, browser, url: str) -> str:
        """进入详情页抓取 JD 全文（超时则返回空字符串）"""
        try:
            detail_page = await browser.new_page()
            await detail_page.goto(url, wait_until="domcontentloaded", timeout=15_000)
            # 取 body 纯文本，保留基本结构
            text: str = await detail_page.evaluate(
                "document.body.innerText"
            )
            await detail_page.close()
            return text[:8000]          # 截断，避免超出 Claude 上下文
        except Exception:
            return ""
