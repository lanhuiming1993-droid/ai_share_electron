from __future__ import annotations

import hashlib
import html
import json
import re
from datetime import datetime
from typing import Any, Callable
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup

from backend.http_policy import browser_headers, browser_http_session
from backend.industry_news_sources import ThrottledSession

THS_FLASH_URL = "https://news.10jqka.com.cn/tapp/news/push/stock/"
THS_ALLOWED_HOST = "news.10jqka.com.cn"
THS_ARTICLE_TEXT_LIMIT = 20_000


def _clean_text(value: object, limit: int = 8_000) -> str:
    text = html.unescape(re.sub(r"<[^>]+>", "", str(value or "")))
    return re.sub(r"\s+", " ", text).strip()[:limit]


def _parse_timestamp(value: object, fallback_tz) -> datetime | None:
    if value in (None, ""):
        return None
    try:
        timestamp = float(value)
        if timestamp > 10_000_000_000:
            timestamp /= 1000
        return datetime.fromtimestamp(timestamp, tz=fallback_tz)
    except (TypeError, ValueError, OSError, OverflowError):
        return None


def _event_id(item: dict[str, Any]) -> str:
    for key in ("seq", "id"):
        value = str(item.get(key) or "").strip()
        if value:
            return value
    raw = json.dumps(item, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def _is_safe_ths_article_url(url: str) -> bool:
    parsed = urlparse(str(url or "").strip())
    return parsed.scheme == "https" and parsed.netloc == THS_ALLOWED_HOST


def _snapshot(channel_id: str, source_url: str, payload: dict[str, Any], occurred_at: datetime) -> dict[str, str]:
    payload.setdefault("source_url", source_url)
    payload.setdefault("occurred_at", occurred_at.isoformat(timespec="seconds"))
    return {
        "channel_id": channel_id,
        "occurred_at": occurred_at.isoformat(timespec="seconds"),
        "source_url": source_url,
        "content": json.dumps(payload, ensure_ascii=False, default=str),
    }


def _query_terms(query: str) -> list[str]:
    text = str(query or "").strip()
    if not text:
        return []
    terms = [text]
    terms.extend(re.findall(r"(?<!\d)\d{6}(?!\d)", text))
    terms.extend(part for part in re.split(r"[\s,，;；/|]+", text) if len(part.strip()) >= 2)
    for chunk in re.findall(r"[\u4e00-\u9fffA-Za-z0-9]{2,}", text):
        if len(chunk) <= 12:
            terms.append(chunk)
        chinese = re.sub(r"[^\u4e00-\u9fff]", "", chunk)
        for size in range(2, min(6, len(chinese)) + 1):
            terms.extend(chinese[index : index + size] for index in range(0, len(chinese) - size + 1))
    seen: set[str] = set()
    result = []
    for term in terms:
        normalized = term.strip().casefold()
        if normalized and normalized not in seen:
            seen.add(normalized)
            result.append(term.strip())
    return result


def _item_search_text(item: dict[str, Any], body_text: str = "") -> str:
    parts: list[str] = [
        str(item.get("title") or ""),
        str(item.get("digest") or ""),
        str(item.get("short") or ""),
        str(item.get("tag") or ""),
        body_text,
    ]
    for stock in item.get("stock") or []:
        if isinstance(stock, dict):
            parts.extend(str(stock.get(key) or "") for key in ("name", "stockCode"))
    for tag in item.get("tagInfo") or []:
        if isinstance(tag, dict):
            parts.append(str(tag.get("name") or ""))
    return " ".join(parts).casefold()


def _matches_query(item: dict[str, Any], terms: list[str], body_text: str = "") -> bool:
    if not terms:
        return True
    text = _item_search_text(item, body_text)
    return any(term.casefold() in text for term in terms)


class TonghuashunFlashCollector:
    def __init__(
        self,
        *,
        session: requests.Session | None = None,
        throttled: ThrottledSession | None = None,
        sleep: Callable[[float], None] | None = None,
    ) -> None:
        self.session = session or browser_http_session()
        self.session.headers.update(browser_headers(Accept="application/json, text/plain, */*", Referer="https://news.10jqka.com.cn/"))
        throttle_kwargs: dict[str, Any] = {
            "session": self.session,
            "min_interval_seconds": 0.35,
            "jitter_seconds": 0.05,
        }
        if sleep:
            throttle_kwargs["sleep"] = sleep
        self.throttled = throttled or ThrottledSession(**throttle_kwargs)

    def fetch_page(self, page: int = 1, page_size: int = 50) -> list[dict[str, Any]]:
        response = self.throttled.get(
            THS_FLASH_URL,
            params={"page": page, "pageSize": page_size},
            headers={"Referer": "https://news.10jqka.com.cn/"},
            timeout=15,
        )
        data = response.json()
        if str(data.get("code")) != "200":
            raise RuntimeError(f"Tonghuashun flash API rejected request: {data.get('msg') or data.get('code')}")
        items = data.get("data", {}).get("list", [])
        return items if isinstance(items, list) else []

    def fetch_article_text(self, url: str) -> tuple[str, str]:
        if not _is_safe_ths_article_url(url):
            return "", "unsafe_url"
        try:
            response = self.throttled.get(url, headers={"Referer": "https://news.10jqka.com.cn/"}, timeout=12)
        except Exception as exc:
            return "", f"{type(exc).__name__}: {str(exc)[:200]}"
        soup = BeautifulSoup(response.text, "html.parser")
        node = soup.select_one(".article-content")
        text = _clean_text(node.get_text(" ", strip=True) if node else soup.get_text(" ", strip=True), THS_ARTICLE_TEXT_LIMIT)
        return text, ""


def check_ths_flash() -> dict[str, Any]:
    checked_at = datetime.now().astimezone().isoformat(timespec="seconds")
    try:
        items = TonghuashunFlashCollector().fetch_page(page=1, page_size=20)
        return {
            "status": "online",
            "message": f"Tonghuashun flash API available; sampled {len(items)} items.",
            "checked_at": checked_at,
        }
    except Exception as exc:
        return {
            "status": "offline",
            "message": f"Tonghuashun flash API unavailable: {str(exc)[:300]}",
            "checked_at": checked_at,
        }


def collect_ths_flash(
    channel_id: str,
    window: dict[str, str],
    query: str = "",
    *,
    collector: TonghuashunFlashCollector | None = None,
    page_size: int = 50,
    max_pages: int = 30,
    fetch_article_limit: int = 20,
) -> list[dict[str, str]]:
    collector = collector or TonghuashunFlashCollector()
    window_start = datetime.fromisoformat(window["window_start"])
    window_end = datetime.fromisoformat(window["window_end"])
    terms = _query_terms(query)
    snapshots: list[dict[str, str]] = []
    seen_ids: set[str] = set()
    fetched_articles = 0
    coverage_complete = True

    for page in range(1, max_pages + 1):
        items = collector.fetch_page(page=page, page_size=page_size)
        if not items:
            break
        parsed_times = [_parse_timestamp(item.get("rtime") or item.get("ctime"), window_start.tzinfo) for item in items]
        valid_times = [value for value in parsed_times if value]

        for item, occurred_at in zip(items, parsed_times):
            if not occurred_at or not (window_start <= occurred_at <= window_end):
                continue
            event_id = _event_id(item)
            if event_id in seen_ids:
                continue
            seen_ids.add(event_id)
            source_url = str(item.get("url") or item.get("shareUrl") or "").strip() or f"ths-flash://{event_id}"
            body_text = ""
            article_error = ""
            if fetched_articles < fetch_article_limit and source_url.startswith("https://"):
                body_text, article_error = collector.fetch_article_text(source_url)
                fetched_articles += 1
            if not _matches_query(item, terms, body_text):
                continue
            digest = _clean_text(item.get("digest") or item.get("short"), 8_000)
            title = _clean_text(item.get("title"), 500)
            priority = "high" if str(item.get("color") or "") == "2" else "normal"
            payload = {
                "platform": "tonghuashun_flash",
                "adapter": "ths_flash_public_api",
                "category": "market_flash",
                "priority": priority,
                "title": title,
                "content": body_text or digest or title,
                "digest": digest,
                "source": "tonghuashun_7x24",
                "collection_window": window,
                "query": query,
                "metadata": {
                    "event_id": event_id,
                    "id": item.get("id", ""),
                    "seq": item.get("seq", ""),
                    "color": str(item.get("color") or ""),
                    "import": str(item.get("import") or ""),
                    "nature": str(item.get("nature") or ""),
                    "tags": item.get("tags") or [],
                    "tag": item.get("tag", ""),
                    "tagInfo": item.get("tagInfo") or [],
                    "stock": item.get("stock") or [],
                    "article_fetched": bool(body_text),
                    "article_error": article_error,
                    "page": page,
                    "raw": item,
                },
            }
            snapshots.append(_snapshot(channel_id, source_url, payload, occurred_at))

        if valid_times and min(valid_times) < window_start:
            break
        if len(items) < page_size and valid_times and max(valid_times) < window_start:
            break
    else:
        coverage_complete = False

    if not coverage_complete:
        snapshots.append(
            _snapshot(
                channel_id,
                f"ths-flash://collector-diagnostics/{window_end.isoformat(timespec='seconds')}",
                {
                    "platform": "tonghuashun_flash",
                    "category": "collector_diagnostics",
                    "title": "Tonghuashun flash collector diagnostics",
                    "content": "Pagination limit reached before the requested window boundary.",
                    "source": "alphadesk",
                    "collection_window": window,
                    "query": query,
                    "metadata": {"errors": {"ths_flash_coverage": "pagination limit reached before the requested window start"}},
                },
                window_end,
            )
        )
    return snapshots
