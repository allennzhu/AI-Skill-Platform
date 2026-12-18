from __future__ import annotations

import json
import logging
import re
import time
from typing import Any

import httpx

from app.news_digest.models import Article

logger = logging.getLogger(__name__)


def _chat_completion(
    *,
    base_url: str,
    api_key: str,
    model: str,
    prompt: str,
    http: httpx.Client,
    temperature: float = 0.3,
    retries: int = 3,
) -> str:
    url = base_url.rstrip("/") + "/chat/completions"
    last_exc: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            resp = http.post(
                url,
                headers={"Authorization": f"Bearer {api_key}"},
                json={
                    "model": model,
                    "messages": [{"role": "user", "content": prompt}],
                    "temperature": temperature,
                },
            )
            if resp.status_code in {429, 500, 502, 503, 504}:
                raise httpx.HTTPStatusError(
                    f"transient {resp.status_code}",
                    request=resp.request,
                    response=resp,
                )
            resp.raise_for_status()
            data = resp.json()
            if data.get("error"):
                raise RuntimeError(f"llm error: {data['error']}")
            choices = data.get("choices") or []
            if not choices:
                raise RuntimeError(f"no choices in response: {str(data)[:200]}")
            raw = choices[0].get("message", {}).get("content")
            text = ("" if raw is None else str(raw)).strip()
            if not text or text.lower() == "none":
                raise RuntimeError("empty model content")
            return text
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            logger.warning("LLM attempt %s/%s failed: %s", attempt, retries, exc)
            if attempt < retries:
                time.sleep(1.5 * attempt)
    assert last_exc is not None
    raise last_exc


def generate_insight(
    items: list[Article],
    *,
    base_url: str,
    api_key: str,
    model: str,
    http: httpx.Client | None = None,
    timeout: float = 60.0,
    channel: str = "news",
) -> str:
    if not items:
        raise ValueError("no items for insight")
    owns = http is None
    client = http or httpx.Client(timeout=timeout)
    try:
        lines = [
            f"- {a.title}（{a.source_name}"
            + (f"，分{a.importance_score}" if a.importance_score is not None else "")
            + "）"
            for a in items
        ]
        if channel == "tech":
            prompt = (
                "你是 Physical AI 技术情报编辑。根据下列技术/研究资讯，"
                "用中文写一段「今日技术看点」（80～140 字），侧重世界模型、VLA、仿真训练、"
                "数字孪生、虚幻引擎（UE5）、开源与论文突破。不要编造条目中未出现的公司名或数字。\n\n"
                + "\n".join(lines)
            )
        else:
            prompt = (
                "你是 Physical AI 行业分析助手。根据下列行业资讯，"
                "用中文写一段「今日资讯看点」（60～120 字），侧重融资、产品、商业化与产业趋势。"
                "不要编造条目中未出现的公司名或数字。\n\n"
                + "\n".join(lines)
            )
        return _chat_completion(
            base_url=base_url,
            api_key=api_key,
            model=model,
            prompt=prompt,
            http=client,
            temperature=0.4,
        )
    finally:
        if owns:
            client.close()


def build_insight(
    items: list[Article],
    *,
    base_url: str,
    api_key: str,
    model: str,
    http: httpx.Client | None = None,
    channel: str = "news",
) -> str | None:
    try:
        return generate_insight(
            items,
            base_url=base_url,
            api_key=api_key,
            model=model,
            http=http,
            channel=channel,
        )
    except Exception:
        logger.exception("insight generation failed")
        return None


def _extract_json_array(text: str) -> list[Any]:
    text = text.strip()
    try:
        data = json.loads(text)
        if isinstance(data, list):
            return data
    except json.JSONDecodeError:
        pass
    match = re.search(r"\[[\s\S]*\]", text)
    if not match:
        raise ValueError("no JSON array in model response")
    data = json.loads(match.group(0))
    if not isinstance(data, list):
        raise ValueError("parsed JSON is not a list")
    return data


def _looks_truncated(snippet: str) -> bool:
    s = snippet.strip()
    if not s:
        return False
    # 站点列表页常见截断标记
    if re.search(r"(…|\.{2,}|……|。。。)\s*$", s):
        return True
    return False


def _cjk_ratio(text: str) -> float:
    stripped = text.strip()
    if not stripped:
        return 0.0
    cjk = sum(1 for ch in stripped if "\u4e00" <= ch <= "\u9fff")
    return cjk / len(stripped)


def _needs_chinese_snippet(article: Article) -> bool:
    """缺失、截断或主要为英文的摘要都需要 AI 转成中文。"""
    current = (article.snippet or "").strip()
    if not current:
        return True
    if _looks_truncated(current):
        return True
    if _cjk_ratio(current) < 0.12:
        return True
    return False


def generate_snippets(
    items: list[Article],
    *,
    base_url: str,
    api_key: str,
    model: str,
    http: httpx.Client | None = None,
    timeout: float = 60.0,
    mode: str = "write",
) -> list[str]:
    if not items:
        return []
    owns = http is None
    client = http or httpx.Client(timeout=timeout)
    try:
        numbered = "\n".join(
            f"{i + 1}. {a.title}（{a.source_name}）"
            + (f"\n   现有摘要：{a.snippet}" if a.snippet else "")
            for i, a in enumerate(items)
        )
        if mode == "complete":
            prompt = (
                "下列资讯已有摘要，但可能被截断或不完整，或含英文需转中文。"
                "请在保留原意的基础上把每条摘要补充完整，写成通顺的中文（可到 80～150 字），"
                "不要无故缩短，句末不要使用省略号，不要编造未出现的公司名或精确数字。"
                "只返回 JSON 字符串数组，长度与条目数一致，不要其它说明。\n\n"
                + numbered
            )
        else:
            prompt = (
                "为下列每条资讯写一句完整中文摘要（约 40～100 字），便于在群消息里快速预览。"
                "若标题为英文请翻译后概括。只根据标题合理概括，不要编造具体融资额/日期等精确数字，"
                "句末不要省略号。只返回 JSON 字符串数组，长度与条目数一致，不要其它说明。\n\n"
                + numbered
            )
        content = _chat_completion(
            base_url=base_url,
            api_key=api_key,
            model=model,
            prompt=prompt,
            http=client,
        )
        arr = _extract_json_array(content)
        if len(arr) != len(items):
            raise ValueError(f"snippet count mismatch: got {len(arr)} want {len(items)}")
        return [str(x).strip() for x in arr]
    finally:
        if owns:
            client.close()


def _normalize_ai_read(text: str) -> str:
    text = text.strip()
    if not text or text.lower() == "none":
        raise ValueError("empty ai read text")
    if not text.startswith("AI阅读"):
        text = f"AI阅读：{text}"
    text = re.sub(r"(…|\.{2,}|……)\s*$", "", text).rstrip("，,;；") + "。"
    text = re.sub(r"。{2,}$", "。", text)
    return text


def summarize_article_body(
    *,
    title: str,
    source_name: str,
    body: str,
    base_url: str,
    api_key: str,
    model: str,
    http: httpx.Client | None = None,
    timeout: float = 90.0,
) -> str:
    owns = http is None
    client = http or httpx.Client(timeout=timeout)
    try:
        prompt = (
            "你是资讯编辑。请阅读下列文章正文，用中文写一段「智能阅读总结」（80～160 字）。"
            "若正文为英文或其它语言，请先理解再翻译为中文总结。"
            "概括核心事实、进展意义与行业影响。只依据正文，不要编造正文未出现的公司名、数字或结论。"
            "总结必须完整收尾，句末不要使用省略号。\n\n"
            f"标题：{title}\n来源：{source_name}\n\n正文：\n{body}"
        )
        text = _chat_completion(
            base_url=base_url,
            api_key=api_key,
            model=model,
            prompt=prompt,
            http=client,
        )
        return _normalize_ai_read(text)
    finally:
        if owns:
            client.close()


def translate_snippet_to_chinese(
    article: Article,
    *,
    base_url: str,
    api_key: str,
    model: str,
    http: httpx.Client | None = None,
    timeout: float = 60.0,
) -> str:
    owns = http is None
    client = http or httpx.Client(timeout=timeout)
    try:
        prompt = (
            "你是资讯编辑。下列条目为英文或其它非中文资讯，请根据标题与摘要片段，"
            "写一段中文「AI阅读」总结（80～160 字），准确翻译并概括核心信息。"
            "不要编造未出现的数字或公司名，句末不要使用省略号。\n\n"
            f"标题：{article.title}\n来源：{article.source_name}\n"
            f"摘要片段：{(article.snippet or '').strip() or '（无）'}"
        )
        text = _chat_completion(
            base_url=base_url,
            api_key=api_key,
            model=model,
            prompt=prompt,
            http=client,
        )
        return _normalize_ai_read(text)
    finally:
        if owns:
            client.close()


def _fallback_snippet(article: Article) -> str:
    title = article.title.strip()
    if len(title) <= 36:
        return f"「{title}」相关进展，详见原文。"
    return f"「{title[:34]}…」相关进展，详见原文。"


def _ai_read_one(
    article: Article,
    *,
    base_url: str,
    api_key: str,
    model: str,
    http: httpx.Client,
) -> tuple[str | None, str]:
    """返回 (摘要, 来源标记)。失败返回 (None, reason)。"""
    from app.news_digest.article_reader import fetch_article_text

    body = fetch_article_text(article.url, http=http)
    if len(body) < 60:
        return None, f"body_too_short:{len(body)}"
    try:
        text = summarize_article_body(
            title=article.title,
            source_name=article.source_name,
            body=body,
            base_url=base_url,
            api_key=api_key,
            model=model,
            http=http,
        )
        return text, "ai_read"
    except Exception as exc:  # noqa: BLE001
        return None, f"ai_read_fail:{exc}"


def enrich_snippets(
    items: list[Article],
    *,
    base_url: str,
    api_key: str,
    model: str,
    http: httpx.Client | None = None,
) -> list[Article]:
    """英文/缺失/截断摘要一律 AI 阅读或翻译为中文；中文完整摘要保留。"""
    if not items:
        return items

    result = list(items)
    can_llm = bool(base_url and api_key and model)
    owns_http = http is None
    client = http or httpx.Client(timeout=180.0, follow_redirects=True)

    try:
        for i, article in enumerate(result):
            current = (article.snippet or "").strip()
            if current and not _needs_chinese_snippet(article):
                logger.info("snippet[%s] kept existing Chinese summary", i + 1)
                continue

            reason = "english" if current and _cjk_ratio(current) < 0.12 else (
                "missing" if not current else "truncated"
            )
            if not can_llm:
                logger.warning("snippet[%s] skip AI (%s): no LLM credentials", i + 1, reason)
                continue

            text, how = _ai_read_one(
                article,
                base_url=base_url,
                api_key=api_key,
                model=model,
                http=client,
            )
            if text:
                logger.info("snippet[%s] %s via %s", i + 1, reason, how)
                result[i] = article.model_copy(update={"snippet": text})
                continue

            logger.warning("snippet[%s] AI read failed (%s): %s", i + 1, reason, how)
            if current and reason == "english":
                try:
                    text3 = translate_snippet_to_chinese(
                        article,
                        base_url=base_url,
                        api_key=api_key,
                        model=model,
                        http=client,
                    )
                    if text3:
                        result[i] = article.model_copy(update={"snippet": text3})
                        logger.info("snippet[%s] translated via snippet_llm", i + 1)
                        continue
                except Exception:
                    logger.exception("snippet[%s] snippet translate failed", i + 1)

            try:
                snippets = generate_snippets(
                    [article],
                    base_url=base_url,
                    api_key=api_key,
                    model=model,
                    http=client,
                    mode="write",
                )
                text2 = (snippets[0] if snippets else "").strip()
                if text2:
                    result[i] = article.model_copy(update={"snippet": _normalize_ai_read(text2)})
                    logger.info("snippet[%s] filled via title_llm", i + 1)
                    continue
            except Exception:
                logger.exception("snippet[%s] title_llm failed", i + 1)

        filled: list[Article] = []
        for idx, article in enumerate(result, start=1):
            text = (article.snippet or "").strip()
            if not text:
                text = _fallback_snippet(article)
                logger.warning("snippet[%s] using fallback placeholder", idx)
            elif _looks_truncated(text):
                text = re.sub(r"(…|\.{2,}|……)\s*$", "", text).rstrip("，,;；")
                if text and not text.endswith(("。", "！", "？", ".", "!", "?")):
                    text += "。"
                logger.warning("snippet[%s] still truncated after AI; cleaned ellipsis", idx)
            filled.append(article.model_copy(update={"snippet": text}))
        return filled
    finally:
        if owns_http:
            client.close()
