from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class Article(BaseModel):
    title: str
    url: str
    source_id: str
    source_name: str
    published_at: datetime | None = None
    snippet: str | None = None
    source_home_url: str | None = None
    importance_score: float | None = None
    topics: list[str] = Field(default_factory=list)


class DigestPayload(BaseModel):
    slot_label: str
    insight: str | None
    items: list[Article]
    generated_at: datetime
    channel: Literal["news", "tech"] = "news"
    subtitle: str = "物理 AI 行业简报 · 工作日"


class ScheduleConfig(BaseModel):
    weekdays: list[int] = Field(default_factory=lambda: [1, 2, 3, 4, 5])
    times: list[str] = Field(default_factory=list)


class PushConfig(BaseModel):
    id: str
    channel: Literal["news", "tech"]
    times: list[str]
    title_suffix: str = ""
    subtitle: str = "物理 AI 行业简报 · 工作日"


class SourceConfig(BaseModel):
    id: str
    name: str
    enabled: bool = True
    channel: Literal["news", "tech", "both"] = "news"


class DigestConfig(BaseModel):
    max_items: int = 8
    lookback_hours: int = 168
    # 行业资讯候选池：允许更久以前的文章（0=不按发布时间过滤）
    news_lookback_hours: int = 2160
    # 技术情报仍偏近期
    tech_lookback_hours: int = 168
    skip_if_empty: bool = True
    card_style: str = "blue_header"
    min_score: float = 40.0
    # 同一飞书群内，已推送文章在此窗口内不再入选（默认 7 天）
    suppress_hours: int = 168

    def lookback_for(self, channel: Literal["news", "tech"]) -> int:
        if channel == "news":
            return self.news_lookback_hours
        return self.tech_lookback_hours


class NewsDigestSettings(BaseModel):
    enabled: bool = False
    timezone: str = "Asia/Shanghai"
    schedule: ScheduleConfig = Field(default_factory=ScheduleConfig)
    pushes: list[PushConfig] = Field(default_factory=list)
    targets: list[str] = Field(default_factory=list)
    sources: list[SourceConfig] = Field(default_factory=list)
    digest: DigestConfig = Field(default_factory=DigestConfig)
    feishu_app_id: str = ""
    feishu_app_secret: str = ""
    chat_ids: dict[str, str] = Field(default_factory=dict)
    llm_base_url: str = ""
    llm_api_key: str = ""
    llm_model: str = ""
