from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class Article(BaseModel):
    title: str
    url: str
    source_id: str
    source_name: str
    published_at: datetime | None = None
    snippet: str | None = None
    source_home_url: str | None = None


class DigestPayload(BaseModel):
    slot_label: str
    insight: str | None
    items: list[Article]
    generated_at: datetime


class ScheduleConfig(BaseModel):
    weekdays: list[int] = Field(default_factory=lambda: [1, 2, 3, 4, 5])
    times: list[str] = Field(default_factory=lambda: ["09:00", "18:00"])


class SourceConfig(BaseModel):
    id: str
    name: str
    enabled: bool = True


class DigestConfig(BaseModel):
    max_items: int = 8
    lookback_hours: int = 168
    skip_if_empty: bool = True
    card_style: str = "blue_header"


class NewsDigestSettings(BaseModel):
    enabled: bool = False
    timezone: str = "Asia/Shanghai"
    schedule: ScheduleConfig = Field(default_factory=ScheduleConfig)
    targets: list[str] = Field(default_factory=list)
    sources: list[SourceConfig] = Field(default_factory=list)
    digest: DigestConfig = Field(default_factory=DigestConfig)
    feishu_app_id: str = ""
    feishu_app_secret: str = ""
    chat_ids: dict[str, str] = Field(default_factory=dict)
    llm_base_url: str = ""
    llm_api_key: str = ""
    llm_model: str = ""
