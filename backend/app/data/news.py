import logging
from concurrent.futures import Future
from datetime import datetime, timedelta, timezone
from threading import Lock

import yfinance as yf
from app.utils.cache import SimpleCache

NEWS_MAX_LIMIT = 50
_NEWS_PER_SOURCE = 20
_FEED_KEY = "combined"
_UNIX_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
news_cache = SimpleCache(ttl_seconds=600, max_entries=1)
_news_lock = Lock()
_news_inflight: Future[list[dict]] | None = None
logger = logging.getLogger(__name__)

# Tickers whose Yahoo Finance news feed we pull from.
# Keep this list short — every ticker here is a separate news fetch.
company_name = ["Indian stock market","Reliance Industries","Infosis","TCS"]


def _normalize_published(value: object) -> datetime | None:
    try:
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return _UNIX_EPOCH + timedelta(seconds=value)
        if isinstance(value, str):
            published = datetime.fromisoformat(value.strip())
            if published.tzinfo is None:
                return published.replace(tzinfo=timezone.utc)
            return published.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        pass
    return None


def _extract_fields(entry: dict) -> dict:
    """
    Extracts relevant fields from a raw news entry returned by yfinance.
    NOTE: if headlines come back empty, this is the first place to check —
    print(entry) for one raw item and adjust the key lookups below to match
    whatever version of yfinance is installed.
    """
    content = entry.get("content", entry)

    title = content.get("title")

    link = content.get("link")
    canonical = content.get("canonicalUrl")
    if isinstance(canonical, dict):
        link = canonical.get("url") or link

    publisher = content.get("publisher")
    provider = content.get("provider")
    if isinstance(provider, dict):
        publisher = provider.get("displayName") or publisher

    published = _normalize_published(content.get("providerPublishTime"))
    if published is None:
        published = _normalize_published(content.get("pubDate"))

    return {
        "title": title,
        "link": link,
        "publisher": publisher,
        "published": published,
    }


def _fetch_feed() -> list[dict]:
    seen_titles = set()
    items = []

    for source in company_name:
        try:
            raw = yf.Search(source, news_count=_NEWS_PER_SOURCE).news or []
        except Exception:
            logger.warning("Could not fetch market headlines for %s", source)
            continue

        for entry in raw[:_NEWS_PER_SOURCE]:
            fields = _extract_fields(entry)
            title = fields["title"]
            if not title or title in seen_titles:
                continue
            seen_titles.add(title)
            items.append(fields)

    # Stable sorting keeps source order for equal or missing timestamps.
    items.sort(key=lambda item: (item["published"] is not None, item["published"]), reverse=True)

    return items[:NEWS_MAX_LIMIT]


def _get_feed() -> list[dict]:
    global _news_inflight

    with _news_lock:
        cached = news_cache.get(_FEED_KEY)
        if cached is not None:
            return cached
        flight = _news_inflight
        if flight is None:
            flight = _news_inflight = Future()
            fetch_feed = True
        else:
            fetch_feed = False

    if not fetch_feed:
        return flight.result()

    try:
        feed = _fetch_feed()
        if feed:
            news_cache.set(_FEED_KEY, feed)
        flight.set_result(feed)
        return feed
    except BaseException as exc:
        flight.set_exception(exc)
        raise
    finally:
        with _news_lock:
            _news_inflight = None


def fetch_raw_news(limit: int = 15) -> list[dict]:
    return _get_feed()[:limit]