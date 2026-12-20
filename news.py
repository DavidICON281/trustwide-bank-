"""Latest business and crypto headlines from free public RSS feeds, cached for a few minutes."""

import time
import urllib.request
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime

CACHE_SECONDS = 600
_cache = {"time": 0, "items": []}

FEEDS = [
    ("BBC Business", "https://feeds.bbci.co.uk/news/business/rss.xml"),
    ("CoinDesk", "https://www.coindesk.com/arc/outboundfeeds/rss/"),
]


def _fetch_feed(source, url):
    request = urllib.request.Request(url, headers={"User-Agent": "TrustwideBank/1.0"})
    with urllib.request.urlopen(request, timeout=8) as response:
        root = ET.fromstring(response.read())

    items = []
    for item in root.iter("item"):
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        if not title or not link.startswith(("https://", "http://")):  # only real web links
            continue
        try:
            published = parsedate_to_datetime(item.findtext("pubDate"))
            timestamp = published.timestamp()
        except (TypeError, ValueError):
            timestamp = 0
        items.append({"source": source, "title": title, "link": link, "timestamp": timestamp})
    return items[:10]


def get_news(limit=8):
    """Newest headlines from all feeds. Falls back to the last good list if a feed fails."""
    if _cache["items"] and time.time() - _cache["time"] < CACHE_SECONDS:
        return _cache["items"][:limit]

    items = []
    for source, url in FEEDS:
        try:
            items.extend(_fetch_feed(source, url))
        except Exception:  # network problem or the feed changed format
            items.extend(i for i in _cache["items"] if i["source"] == source)

    items.sort(key=lambda i: i["timestamp"], reverse=True)
    _cache.update(time=time.time(), items=items)
    return items[:limit]
