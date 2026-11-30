"""
Feed and sitemap discovery for news sites.

Most news publishers expose machine-readable indexes of their latest articles:
RSS/Atom feeds, XML sitemaps and Google News sitemaps. These are far more
reliable than scoring anchor tags on a homepage, and they usually carry
publication timestamps that HTML scraping cannot see.

The functions here are deliberately free of HTTP logic: callers pass in a
``fetch`` callable, which keeps the parsing logic easy to unit test.
"""

import logging
import re
import time
from dataclasses import dataclass
from typing import Callable, List, Optional, Sequence, Set, Tuple
from urllib.parse import urljoin, urlparse

import feedparser
from bs4 import BeautifulSoup
from defusedxml import ElementTree as SafeET

from pipescraper.utils import normalize_url

logger = logging.getLogger(__name__)

#: Paths probed when a homepage advertises no feed in its <head>.
FALLBACK_FEED_PATHS = ("/feed", "/feed.xml", "/rss.xml", "/atom.xml")

#: Paths probed when robots.txt does not declare a sitemap.
FALLBACK_SITEMAP_PATHS = ("/sitemap.xml", "/sitemap_index.xml")

_FEED_TYPES = ("application/rss+xml", "application/atom+xml")

Fetch = Callable[[str], Optional[bytes]]


@dataclass(frozen=True)
class DiscoveredEntry:
    """A single article reported by a feed or sitemap."""

    url: str
    title: str = ""
    published: str = ""  # YYYY-MM-DD, or "" when unknown
    source: str = ""  # "feed" or "sitemap"


def find_feed_urls(homepage_html: str, base_url: str) -> List[str]:
    """Return feed URLs advertised via ``<link rel="alternate">`` tags."""
    soup = BeautifulSoup(homepage_html, "html.parser")
    found: List[str] = []
    for link in soup.find_all("link", href=True):
        rel_attr = link.get("rel")
        rel_values: List[str] = (
            [rel_attr] if isinstance(rel_attr, str) else list(rel_attr or [])
        )
        link_type = str(link.get("type") or "").lower()
        if "alternate" in rel_values and link_type in _FEED_TYPES:
            found.append(urljoin(base_url, str(link.get("href", ""))))
    return list(dict.fromkeys(found))


def parse_feed(content: bytes) -> List[DiscoveredEntry]:
    """Parse an RSS or Atom document into entries, newest first as published."""
    parsed = feedparser.parse(content)
    entries: List[DiscoveredEntry] = []
    for item in parsed.entries:
        link = item.get("link")
        if not link:
            continue
        stamp = item.get("published_parsed") or item.get("updated_parsed")
        published = time.strftime("%Y-%m-%d", stamp) if stamp else ""
        entries.append(
            DiscoveredEntry(
                url=link,
                title=item.get("title", "") or "",
                published=published,
                source="feed",
            )
        )
    return entries


def _local(tag: str) -> str:
    """Strip an XML namespace: '{ns}url' -> 'url'."""
    return tag.rsplit("}", 1)[-1]


def parse_sitemap(content: bytes) -> Tuple[List[str], List[DiscoveredEntry]]:
    """
    Parse an XML sitemap or sitemap index.

    Returns:
        A tuple ``(child_sitemap_urls, entries)``. Index files produce child
        sitemap URLs; URL sets produce entries. Google News sitemap fields
        (``news:title`` and ``news:publication_date``) are used when present.
    """
    root = SafeET.fromstring(content)
    children: List[str] = []
    entries: List[DiscoveredEntry] = []

    for node in root:
        kind = _local(node.tag)
        if kind == "sitemap":
            loc = _child_text(node, "loc")
            if loc:
                children.append(loc)
        elif kind == "url":
            loc = _child_text(node, "loc")
            if not loc:
                continue
            published = _date_prefix(
                _child_text(node, "publication_date") or _child_text(node, "lastmod")
            )
            entries.append(
                DiscoveredEntry(
                    url=loc,
                    title=_child_text(node, "title"),
                    published=published,
                    source="sitemap",
                )
            )
    return children, entries


def _child_text(node, name: str) -> str:
    """Text of the first descendant whose local tag name matches ``name``."""
    for element in node.iter():
        if _local(element.tag) == name and element.text:
            return str(element.text).strip()
    return ""


_DATE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})")


def _date_prefix(value: str) -> str:
    """Reduce an ISO-8601 timestamp to its YYYY-MM-DD date, or ''."""
    match = _DATE_RE.match(value or "")
    return match.group(1) if match else ""


def _same_site(url: str, base_url: str) -> bool:
    host = urlparse(url).netloc.lower()
    base = urlparse(base_url).netloc.lower()
    return host == base or host.endswith("." + base)


def discover_article_urls(
    base_url: str,
    fetch: Fetch,
    homepage_html: Optional[str] = None,
    sitemap_hints: Sequence[str] = (),
    allowed: Callable[[str], bool] = lambda url: True,
    max_sitemaps: int = 5,
    max_feeds: int = 3,
) -> List[str]:
    """
    Discover article URLs from a site's feeds, falling back to sitemaps.

    Args:
        base_url: The site (or section) being scraped.
        fetch: Callable returning the raw bytes for a URL, or None on failure.
        homepage_html: Already-downloaded homepage HTML, to avoid refetching.
        sitemap_hints: Sitemap URLs declared in robots.txt.
        allowed: Predicate deciding whether a URL may be fetched (robots.txt).
        max_sitemaps: Upper bound on sitemap documents fetched in one run.
        max_feeds: Upper bound on feed documents fetched in one run.

    Returns:
        Same-site article URLs, newest first where dates are known.
        Returns an empty list if nothing could be discovered.
    """
    entries: List[DiscoveredEntry] = []

    # 1. Feeds advertised by the homepage, then conventional paths.
    feed_urls: List[str] = []
    if homepage_html:
        feed_urls = find_feed_urls(homepage_html, base_url)
    if not feed_urls:
        origin = _origin(base_url)
        feed_urls = [origin + path for path in FALLBACK_FEED_PATHS]

    for feed_url in feed_urls[:max_feeds]:
        if not allowed(feed_url):
            continue
        content = fetch(feed_url)
        if content:
            entries.extend(parse_feed(content))
            if entries:
                break  # one good feed is enough

    # 2. Sitemaps, if feeds gave nothing.
    if not entries:
        entries.extend(
            _walk_sitemaps(
                base_url,
                fetch,
                sitemap_hints,
                allowed,
                max_sitemaps,
            )
        )

    return _finalise(entries, base_url)


def _walk_sitemaps(
    base_url: str,
    fetch: Fetch,
    hints: Sequence[str],
    allowed: Callable[[str], bool],
    max_sitemaps: int,
) -> List[DiscoveredEntry]:
    """Breadth-first walk over sitemap indexes, bounded by ``max_sitemaps``."""
    origin = _origin(base_url)
    queue: List[str] = list(hints) or [origin + p for p in FALLBACK_SITEMAP_PATHS]
    seen: Set[str] = set()
    collected: List[DiscoveredEntry] = []
    fetched = 0

    while queue and fetched < max_sitemaps:
        sitemap_url = queue.pop(0)
        if sitemap_url in seen or not allowed(sitemap_url):
            continue
        seen.add(sitemap_url)
        content = fetch(sitemap_url)
        fetched += 1
        if not content:
            continue
        try:
            children, entries = parse_sitemap(content)
        except Exception as exc:  # malformed XML from the wild
            logger.debug("Could not parse sitemap %s: %s", sitemap_url, exc)
            continue
        queue.extend(children)
        collected.extend(entries)
    return collected


def _finalise(entries: List[DiscoveredEntry], base_url: str) -> List[str]:
    """Filter to the same site, dedupe, and sort newest first (stable)."""
    same_site = [e for e in entries if _same_site(e.url, base_url)]
    # Undated entries sort last; the sort is stable so source order is kept.
    same_site.sort(key=lambda e: e.published, reverse=True)
    seen: Set[str] = set()
    urls: List[str] = []
    for entry in same_site:
        url = normalize_url(entry.url)
        if url not in seen:
            seen.add(url)
            urls.append(url)
    return urls


def _origin(url: str) -> str:
    parsed = urlparse(url)
    return f"{parsed.scheme}://{parsed.netloc}"
