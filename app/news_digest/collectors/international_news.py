from __future__ import annotations

from app.news_digest.collectors.rss_keyword import RssKeywordCollector

RoboticsTomorrowCollector = RssKeywordCollector(
    source_id="robotics_tomorrow",
    source_name="Robotics Tomorrow",
    feed="https://www.roboticstomorrow.com/rss/news/",
    home="https://www.roboticstomorrow.com/",
    limit=60,
    max_out=25,
)

NewAtlasRoboticsCollector = RssKeywordCollector(
    source_id="newatlas_robotics",
    source_name="New Atlas Robotics",
    feed="https://newatlas.com/robotics/index.rss",
    home="https://newatlas.com/robotics/",
    limit=60,
    max_out=25,
)

TheVergeAICollector = RssKeywordCollector(
    source_id="theverge_ai",
    source_name="The Verge AI",
    feed="https://www.theverge.com/rss/ai-artificial-intelligence/index.xml",
    home="https://www.theverge.com/ai-artificial-intelligence",
    limit=30,
    max_out=12,
)

WiredAICollector = RssKeywordCollector(
    source_id="wired_ai",
    source_name="Wired AI",
    feed="https://www.wired.com/feed/tag/ai/latest/rss",
    home="https://www.wired.com/tag/artificial-intelligence/",
    limit=30,
    max_out=12,
)

MitTrAICollector = RssKeywordCollector(
    source_id="mit_tr_ai",
    source_name="MIT Technology Review AI",
    feed="https://www.technologyreview.com/topic/artificial-intelligence/feed",
    home="https://www.technologyreview.com/topic/artificial-intelligence/",
    limit=30,
    max_out=12,
)

ArsTechnicaCollector = RssKeywordCollector(
    source_id="ars_technica",
    source_name="Ars Technica",
    feed="https://feeds.arstechnica.com/arstechnica/technology-lab",
    home="https://arstechnica.com/tech-policy/",
    limit=30,
    max_out=12,
)

IeeeSpectrumAICollector = RssKeywordCollector(
    source_id="ieee_ai",
    source_name="IEEE Spectrum AI",
    feed="https://spectrum.ieee.org/feeds/topic/artificial-intelligence.rss",
    home="https://spectrum.ieee.org/topic/artificial-intelligence",
    limit=30,
    max_out=12,
)

BbcTechCollector = RssKeywordCollector(
    source_id="bbc_tech",
    source_name="BBC Technology",
    feed="https://feeds.bbci.co.uk/news/technology/rss.xml",
    home="https://www.bbc.com/news/technology",
    limit=30,
    max_out=12,
)
