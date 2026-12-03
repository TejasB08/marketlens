from datetime import datetime
from app.data.news import fetch_raw_news


def _format_published(value: datetime | None) -> str | None:
    return value.strftime("%b %d, %Y") if value is not None else None


def get_market_news(limit: int = 15) -> dict:
    """
    Fetches raw headlines and shapes them into the NewsResponseSchema dict.
    """
    raw = fetch_raw_news(limit=limit)

    results = [
        {
            "title": item["title"],
            "link": item["link"],
            "publisher": item["publisher"],
            "published": _format_published(item["published"]),
        }
        for item in raw
    ]

    return {
        "count": len(results),
        "results": results
    }