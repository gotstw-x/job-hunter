"""
Lever 岗位采集器

Lever 公开招聘 API:
  GET https://api.lever.co/v0/postings/{slug}?mode=json
  返回 JSON 数组，每个对象包含职位信息

常见失败原因：
  · AttributeError  → 原文件被截断，_fetch_company 方法缺失（已修复）
  · HTTPStatusError → slug 不正确或该公司已停用 Lever
  · 403/404         → slug 错误；Lever 要求必须带 User-Agent
"""
from __future__ import annotations

import asyncio
import re
from datetime import datetime, timezone

import httpx
from loguru import logger
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from src.collectors.base import BaseCollector, RawJob
from src.config import LeverTarget

# Lever 公开 API（无需认证）
_API_URL = "https://api.lever.co/v0/postings/{slug}?mode=json&limit=500"

# 必须带 User-Agent，否则 Lever 返回 403
_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/123.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json",
}


class LeverCollector(BaseCollector):
    name = "lever"

    def __init__(self, targets: list[LeverTarget]) -> None:
        self.targets = targets

    async def fetch(self) -> list[RawJob]:
        all_jobs: list[RawJob] = []
        semaphore = asyncio.Semaphore(5)
        async with httpx.AsyncClient(
            timeout=30,
            headers=_HEADERS,
            follow_redirects=True,
        ) as client:
            tasks = [
                self._fetch_with_semaphore(client, t, semaphore)
                for t in self.targets
            ]
            results = await asyncio.gather(*tasks, return_exceptions=True)
            for i, result in enumerate(results):
                if isinstance(result, Exception):
                    logger.warning(
                        f"[Lever] {self.targets[i].alias} 拉取失败: {result}"
                    )
                elif result:
                    all_jobs.extend(result)

        logger.info(f"[Lever] 共采集 {len(all_jobs)} 个岗位")
        return all_jobs

    async def _fetch_with_semaphore(
        self,
        client: httpx.AsyncClient,
        target: LeverTarget,
        semaphore: asyncio.Semaphore,
    ) -> list[RawJob]:
        async with semaphore:
            return await self._fetch_company(client, target)

    @retry(
        stop=stop_after_attempt(2),
        wait=wait_exponential(multiplier=1, min=2, max=8),
        retry=retry_if_exception_type(httpx.TransportError),
        reraise=True,
    )
    async def _fetch_company(
        self,
        client: httpx.AsyncClient,
        target: LeverTarget,
    ) -> list[RawJob]:
        url = _API_URL.format(slug=target.slug)
        resp = await client.get(url)

        # 404 = slug 不存在，静默跳过
        if resp.status_code == 404:
            logger.debug(f"[Lever] {target.alias} slug='{target.slug}' 404，跳过")
            return []

        resp.raise_for_status()

        data = resp.json()
        if not isinstance(data, list):
            logger.debug(f"[Lever] {target.alias} 响应格式异常: {type(data)}")
            return []

        jobs: list[RawJob] = []
        for posting in data:
            try:
                jobs.append(self._parse_posting(posting, target))
            except Exception as e:
                logger.debug(
                    f"[Lever] {target.alias} 解析失败: {e} | id={posting.get('id', '?')}"
                )

        if jobs:
            logger.debug(f"[Lever] {target.alias} → {len(jobs)} 个岗位")
        return jobs

    @staticmethod
    def _parse_posting(posting: dict, target: LeverTarget) -> RawJob:
        categories = posting.get("categories") or {}

        title = posting.get("text") or posting.get("title") or ""
        url = posting.get("hostedUrl") or posting.get("applyUrl") or ""

        location = (
            categories.get("location")
            or (categories.get("allLocations") or [""])[0]
            or ""
        )

        description_raw = (
            posting.get("descriptionPlain")
            or posting.get("description")
            or ""
        )
        description = _strip_html(description_raw)[:3000]

        created_at = posting.get("createdAt")
        published_at = None
        if isinstance(created_at, (int, float)) and created_at > 0:
            try:
                published_at = datetime.fromtimestamp(
                    created_at / 1000, tz=timezone.utc
                ).replace(tzinfo=None)
            except Exception:
                pass

        return RawJob(
            source="lever",
            external_id=posting["id"],
            company=target.alias,
            title=title,
            location=location,
            url=url,
            description=description,
            published_at=published_at,
        )


def _strip_html(text: str) -> str:
    if not text:
        return ""
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"&nbsp;", " ", text)
    text = re.sub(r"&amp;", "&", text)
    text = re.sub(r"&lt;", "<", text)
    text = re.sub(r"&gt;", ">", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()
