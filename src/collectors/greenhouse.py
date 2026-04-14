"""
Greenhouse 采集器
使用 Greenhouse Job Board API（无需鉴权，完全公开）
文档：https://developers.greenhouse.io/job-board.html
"""
from __future__ import annotations

import asyncio
from typing import Any

import httpx
from loguru import logger
from tenacity import retry, stop_after_attempt, wait_exponential

from src.collectors.base import BaseCollector, RawJob
from src.config import GreenhouseTarget

BASE_URL = "https://boards-api.greenhouse.io/v1/boards/{token}/jobs"


class GreenhouseCollector(BaseCollector):
    name = "greenhouse"

    def __init__(self, targets: list[GreenhouseTarget]) -> None:
        self.targets = targets

    async def fetch(self) -> list[RawJob]:
        """并发拉取所有配置的 Greenhouse 公司"""
        all_jobs: list[RawJob] = []
        async with httpx.AsyncClient(timeout=30) as client:
            tasks = [self._fetch_company(client, t) for t in self.targets]
            results = await asyncio.gather(*tasks, return_exceptions=True)
            for i, result in enumerate(results):
                if isinstance(result, Exception):
                    logger.warning(f"[Greenhouse] {self.targets[i].alias} 拉取失败: {result}")
                else:
                    all_jobs.extend(result)
        logger.info(f"[Greenhouse] 共采集 {len(all_jobs)} 个岗位")
        return all_jobs

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(min=2, max=10))
    async def _fetch_company(
        self, client: httpx.AsyncClient, target: GreenhouseTarget
    ) -> list[RawJob]:
        url = BASE_URL.format(token=target.token)
        resp = await client.get(url, params={"content": "true"})
        resp.raise_for_status()
        data: dict[str, Any] = resp.json()

        jobs: list[RawJob] = []
        for item in data.get("jobs", []):
            # 拼接地点字符串
            location = item.get("location", {}).get("name", "")
            # 部门信息
            departments = [d.get("name", "") for d in item.get("departments", [])]
            description = item.get("content", "")  # HTML 格式的 JD

            jobs.append(RawJob(
                source=self.name,
                external_id=str(item["id"]),
                company=target.alias,
                title=item["title"],
                location=location,
                url=item.get("absolute_url", ""),
                description=description,
                extra={
                    "departments": departments,
                    "updated_at": item.get("updated_at", ""),
                },
            ))

        logger.debug(f"[Greenhouse] {target.alias}: {len(jobs)} 个岗位")
        return jobs
