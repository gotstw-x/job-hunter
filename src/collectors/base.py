"""
采集器抽象基类
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional


@dataclass
class RawJob:
    source: str
    external_id: str
    company: str
    title: str
    location: str
    url: str
    description: str
    discovered_at: datetime = field(default_factory=datetime.utcnow)
    published_at: Optional[datetime] = None   # 新增：JD 发布日期（Lever/Greenhouse 提供）
    extra: dict = field(default_factory=dict)


class BaseCollector(ABC):
    name: str = "base"

    @abstractmethod
    async def fetch(self) -> list[RawJob]:
        ...

    def __repr__(self) -> str:
        return f"<{self.__class__.__name__} name={self.name}>"
