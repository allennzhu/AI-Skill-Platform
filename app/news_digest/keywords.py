from __future__ import annotations

from pathlib import Path

import yaml

_REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_KEYWORDS_PATH = _REPO_ROOT / "config" / "news_digest_keywords.yaml"

# 来源可信度（文档 Source Reliability 简化）
SOURCE_RELIABILITY: dict[str, float] = {
    "nvidia_physical_ai": 1.0,
    "nvidia_newsroom": 1.0,
    "arxiv_physical_ai": 0.95,
    "ieee_robotics": 0.95,
    "huggingface_blog": 0.95,
    "zhiding_physical_ai": 0.85,
    "qbitai_robotics": 0.85,
    "zaker_physical_ai": 0.7,
    "techcrunch_ai": 0.8,
    "robotics_tomorrow": 0.85,
    "newatlas_robotics": 0.85,
    "theverge_ai": 0.8,
    "wired_ai": 0.85,
    "mit_tr_ai": 0.9,
    "ars_technica": 0.85,
    "ieee_ai": 0.95,
    "bbc_tech": 0.85,
    "ue_80lv": 0.9,
    "ue_cgchannel": 0.9,
    "ue_forums": 0.85,
}

# 整站/栏目本身就是 Physical AI，不依赖标题关键词过滤
# value = 重要性分数下限（确保进入精选优先档）
DEDICATED_PHYSICAL_AI_SOURCES: dict[str, float] = {
    "zhiding_physical_ai": 55.0,
}

# 分类标签（飞书卡片展示用）
TOPIC_LABELS: dict[str, tuple[str, ...]] = {
    "Physical AI": ("Physical AI", "物理AI", "物理 AI"),
    "具身智能": ("Embodied", "具身"),
    "世界模型": ("World Model", "世界模型"),
    "VLA": ("VLA", "Vision-Language", "Vision Language"),
    "人形机器人": ("Humanoid", "人形"),
    "数字孪生": ("Digital Twin", "数字孪生", "OpenUSD", "Omniverse"),
    "仿真训练": ("Isaac", "Simulation", "仿真", "Sim2Real", "MuJoCo", "Synthetic", "合成数据", "PhysX"),
    "机器人学习": ("Robot Learning", "GR00T", "LeRobot", "Cosmos"),
    "虚幻引擎": ("Unreal Engine", "Unreal", "UE5", "UE 5", "虚幻引擎", "MetaHuman", "Nanite", "Lumen", "Epic Games"),
}


def load_keyword_config(path: Path | None = None) -> dict:
    p = path or DEFAULT_KEYWORDS_PATH
    if not p.is_file():
        return {"weights": {}, "match_any": []}
    raw = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    weights: dict[str, float] = {}
    for section, rows in raw.items():
        if section == "match_any" or not isinstance(rows, list):
            continue
        for row in rows:
            if isinstance(row, dict) and row.get("keyword"):
                weights[str(row["keyword"])] = float(row.get("weight") or 10)
    match_any = [str(x) for x in (raw.get("match_any") or [])]
    return {"weights": weights, "match_any": match_any}


def title_matches(title: str, match_any: list[str] | None = None) -> bool:
    cfg = load_keyword_config()
    keys = match_any if match_any is not None else cfg["match_any"]
    if not keys:
        return True
    lower = title.lower()
    return any(k.lower() in lower for k in keys)


def matched_topics(title: str, source_id: str | None = None) -> list[str]:
    lower = title.lower()
    out: list[str] = []
    for label, needles in TOPIC_LABELS.items():
        if any(n.lower() in lower for n in needles):
            out.append(label)
    if source_id in DEDICATED_PHYSICAL_AI_SOURCES and "Physical AI" not in out:
        out.insert(0, "Physical AI")
    return out


def score_article(title: str, source_id: str, *, keywords_path: Path | None = None) -> float:
    """0～100：关键词命中 + 来源可信度；专用物理AI栏目给分数下限。"""
    cfg = load_keyword_config(keywords_path)
    reliability = SOURCE_RELIABILITY.get(source_id, 0.75)
    score = reliability * 35.0
    lower = title.lower()
    for kw, weight in cfg["weights"].items():
        if kw.lower() in lower:
            score += weight
    if source_id in DEDICATED_PHYSICAL_AI_SOURCES:
        score = max(score, DEDICATED_PHYSICAL_AI_SOURCES[source_id])
    return float(min(100.0, round(score, 1)))
