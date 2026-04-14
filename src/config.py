"""
配置加载器
统一读取 config.yaml + .env + user_profile/experience.yaml
支持三个 AI 提供商：Gemini / Groq / Anthropic
"""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, Field



ROOT = Path(__file__).parent.parent

load_dotenv(dotenv_path=ROOT / ".env")


# ── Pydantic 配置模型 ──────────────────────────────────

class SchedulerConfig(BaseModel):
    interval_hours: int = 2          # 每2小时扫描一次
    timezone: str = "America/Los_Angeles"
    start_on_boot: bool = True


class NotifierConfig(BaseModel):
    telegram: bool = False
    email: bool = False


class PreferencesConfig(BaseModel):
    target_roles: list[str] = []
    locations: list[str] = []
    work_types: list[str] = ["full_time"]
    match_threshold: float = 6.0
    blacklist_keywords: list[str] = []
    bonus_keywords: list[str] = []


class GreenhouseTarget(BaseModel):
    token: str
    alias: str


class LeverTarget(BaseModel):
    slug: str
    alias: str


class WebsiteTarget(BaseModel):
    alias: str
    url: str
    job_list_selector: str
    title_selector: str
    link_selector: str
    link_prefix: str = ""


class TargetsConfig(BaseModel):
    greenhouse: list[GreenhouseTarget] = []
    lever: list[LeverTarget] = []
    websites: list[WebsiteTarget] = []


class ResumeConfig(BaseModel):
    output_dir: str = "./output"
    formats: list[str] = ["docx", "pdf"]
    language: str = "en"
    generate_cv: bool = True
    style_hint: str = ""
    top_n_for_batch: int = 50        # 每晚批量生成简历的最大数量

    def get(self, key: str, default=None):
        return getattr(self, key, default)


class LoggingConfig(BaseModel):
    level: str = "INFO"
    file: str = "./data/job_hunter.log"
    rotation: str = "10 MB"


class AppConfig(BaseModel):
    scheduler: SchedulerConfig = Field(default_factory=SchedulerConfig)
    notifier: NotifierConfig = Field(default_factory=NotifierConfig)
    preferences: PreferencesConfig = Field(default_factory=PreferencesConfig)
    targets: TargetsConfig = Field(default_factory=TargetsConfig)
    resume: ResumeConfig = Field(default_factory=ResumeConfig)
    logging: LoggingConfig = Field(default_factory=LoggingConfig)


# ── 环境变量 ───────────────────────────────────────────

class Env:
    # AI 提供商（至少一个）
    GEMINI_API_KEY: str     = os.getenv("GEMINI_API_KEY", "")
    GROQ_API_KEY: str       = os.getenv("GROQ_API_KEY", "")
    ANTHROPIC_API_KEY: str  = os.getenv("ANTHROPIC_API_KEY", "")

    # 推送
    TELEGRAM_BOT_TOKEN: str = os.getenv("TELEGRAM_BOT_TOKEN", "")
    TELEGRAM_CHAT_ID: str   = os.getenv("TELEGRAM_CHAT_ID", "")
    SMTP_HOST: str          = os.getenv("SMTP_HOST", "smtp.gmail.com")
    SMTP_PORT: int          = int(os.getenv("SMTP_PORT", "587"))
    SMTP_USER: str          = os.getenv("SMTP_USER", "")
    SMTP_PASSWORD: str      = os.getenv("SMTP_PASSWORD", "")
    NOTIFY_EMAIL_TO: str    = os.getenv("NOTIFY_EMAIL_TO", "selenejin007@gmail.com")

    # 数据库 ── 优先 Supabase PostgreSQL，缺省退回本地 SQLite
    DATABASE_URL: str       = os.getenv("DATABASE_URL", "sqlite:///./data/jobs.db")

    # Supabase 凭据（DATABASE_URL 里已经包含了连接信息，这两个备用）
    SUPABASE_URL: str       = os.getenv("SUPABASE_URL", "")
    SUPABASE_KEY: str       = os.getenv("SUPABASE_KEY", "")

    WEBHOOK_SECRET: str     = os.getenv("WEBHOOK_SECRET", "")
    WEBHOOK_PORT: int       = int(os.getenv("WEBHOOK_PORT", "8080"))

    # 高匹配立即推送阈值（满分10分）
    INSTANT_PUSH_THRESHOLD: float = float(os.getenv("INSTANT_PUSH_THRESHOLD", "9.0"))

    @classmethod
    def validate(cls) -> None:
        if not any([cls.GEMINI_API_KEY, cls.GROQ_API_KEY, cls.ANTHROPIC_API_KEY]):
            raise EnvironmentError(
                "至少需要配置一个 AI API Key：\n"
                "  · GEMINI_API_KEY    → https://aistudio.google.com/apikey （免费）\n"
                "  · GROQ_API_KEY      → https://console.groq.com/keys （免费）\n"
                "  · ANTHROPIC_API_KEY → https://console.anthropic.com （付费）"
            )

    @classmethod
    def available_providers(cls) -> list[str]:
        providers = []
        if cls.GEMINI_API_KEY:
            providers.append("gemini")
        if cls.GROQ_API_KEY:
            providers.append("groq")
        if cls.ANTHROPIC_API_KEY:
            providers.append("anthropic")
        return providers


# ── 加载函数 ───────────────────────────────────────────

@lru_cache(maxsize=1)
def load_config() -> AppConfig:
    cfg_path = ROOT / "config.yaml"
    if not cfg_path.exists():
        raise FileNotFoundError(f"配置文件不存在：{cfg_path}")
    with open(cfg_path, encoding="utf-8") as f:
        raw: dict[str, Any] = yaml.safe_load(f)
    return AppConfig(**raw)


@lru_cache(maxsize=1)
def load_experience() -> dict[str, Any]:
    exp_path = ROOT / "user_profile" / "experience.yaml"
    if not exp_path.exists():
        raise FileNotFoundError(f"经历档案不存在：{exp_path}")
    with open(exp_path, encoding="utf-8") as f:
        return yaml.safe_load(f)
