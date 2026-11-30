"""
Structured-data metadata extraction (JSON-LD and OpenGraph).

Publishers increasingly embed machine-readable metadata in their pages:

* ``<script type="application/ld+json">`` blocks with schema.org ``NewsArticle``
  or ``Article`` nodes, which carry headline, author, datePublished (with time)
  and image.
* OpenGraph / article ``<meta>`` tags such as ``article:published_time``.

Trafilatura reports dates but not times, so this module is also the first
source for ``time_published``. Values here only fill gaps; they never override
what trafilatura already found.
"""

import json
import re
from typing import Any, Dict, Iterator, List, Optional

from bs4 import BeautifulSoup

ARTICLE_TYPES = frozenset(
    {
        "newsarticle",
        "article",
        "reportagenewsarticle",
        "analysisnewsarticle",
        "opinionnewsarticle",
        "reviewnewsarticle",
        "blogposting",
        "liveblogposting",
    }
)

_DATETIME_RE = re.compile(
    r"^(?P<date>\d{4}-\d{2}-\d{2})(?:[T ](?P<time>\d{2}:\d{2}(?::\d{2})?))?"
)


def split_datetime(value: Optional[str]) -> Dict[str, str]:
    """
    Split an ISO-8601 timestamp into ``date_published`` and ``time_published``.

    The time is taken as written by the publisher (its local time); timezone
    offsets are dropped, matching the newspaper4k fallback. Seconds are padded.

    >>> split_datetime("2024-03-12T14:30:00+01:00")
    {'date_published': '2024-03-12', 'time_published': '14:30:00'}
    """
    match = _DATETIME_RE.match((value or "").strip())
    if not match:
        return {}
    result = {"date_published": match.group("date")}
    time_part = match.group("time")
    if time_part:
        result["time_published"] = (
            time_part if len(time_part) == 8 else time_part + ":00"
        )
    return result


def extract_structured_metadata(html: str) -> Dict[str, Any]:
    """
    Pull article metadata from JSON-LD and OpenGraph tags.

    Returns:
        A dict with any of: ``title``, ``author``, ``description``,
        ``date_published``, ``time_published``, ``image_url``, ``tags``.
        Missing fields are omitted rather than set to empty strings.
    """
    if not html:
        return {}
    soup = BeautifulSoup(html, "html.parser")
    result: Dict[str, Any] = {}

    article = next((n for n in _json_ld_nodes(soup) if _is_article(n)), None)
    if article:
        result.update(_from_json_ld(article))

    for key, value in _from_opengraph(soup).items():
        result.setdefault(key, value)

    return {k: v for k, v in result.items() if v}


def _json_ld_nodes(soup: BeautifulSoup) -> Iterator[Dict[str, Any]]:
    """Yield every JSON-LD object, flattening lists and ``@graph`` containers."""
    for script in soup.find_all("script", type="application/ld+json"):
        raw = script.string or script.get_text() or ""
        try:
            data = json.loads(raw)
        except (json.JSONDecodeError, ValueError):
            continue
        stack: List[Any] = [data]
        while stack:
            item = stack.pop()
            if isinstance(item, list):
                stack.extend(item)
            elif isinstance(item, dict):
                if "@graph" in item:
                    stack.extend(
                        item["@graph"]
                        if isinstance(item["@graph"], list)
                        else [item["@graph"]]
                    )
                yield item


def _is_article(node: Dict[str, Any]) -> bool:
    types = node.get("@type", [])
    types = [types] if isinstance(types, str) else types
    return any(str(t).lower() in ARTICLE_TYPES for t in types)


def _from_json_ld(node: Dict[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    headline = _text(node.get("headline")) or _text(node.get("name"))
    if headline:
        out["title"] = headline
    description = _text(node.get("description"))
    if description:
        out["description"] = description
    author = _names(node.get("author"))
    if author:
        out["author"] = ", ".join(author)
    image = _image(node.get("image"))
    if image:
        out["image_url"] = image
    keywords = node.get("keywords")
    if isinstance(keywords, str):
        out["tags"] = [k.strip() for k in keywords.split(",") if k.strip()]
    elif isinstance(keywords, list):
        out["tags"] = [str(k).strip() for k in keywords if str(k).strip()]
    out.update(split_datetime(_text(node.get("datePublished"))))
    return out


def _from_opengraph(soup: BeautifulSoup) -> Dict[str, Any]:
    def meta(*names: str) -> str:
        for name in names:
            tag = soup.find("meta", attrs={"property": name}) or soup.find(
                "meta", attrs={"name": name}
            )
            if tag and tag.get("content"):
                return str(tag["content"]).strip()
        return ""

    out: Dict[str, Any] = {}
    title = meta("og:title", "twitter:title")
    if title:
        out["title"] = title
    description = meta("og:description", "description")
    if description:
        out["description"] = description
    image = meta("og:image", "twitter:image")
    if image:
        out["image_url"] = image
    author = meta("article:author", "author")
    if author and not author.startswith("http"):
        out["author"] = author
    out.update(split_datetime(meta("article:published_time", "og:published_time")))
    tags = [
        str(t.get("content")).strip()
        for t in soup.find_all("meta", attrs={"property": "article:tag"})
        if t.get("content")
    ]
    if tags:
        out["tags"] = tags
    return out


def _text(value: Any) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (int, float)):
        return str(value)
    return ""


def _names(value: Any) -> List[str]:
    """Author may be a string, an object with ``name``, or a list of either."""
    items = value if isinstance(value, list) else [value]
    names: List[str] = []
    for item in items:
        if isinstance(item, dict):
            name = _text(item.get("name"))
        else:
            name = _text(item)
        if name:
            names.append(name)
    return names


def _image(value: Any) -> str:
    """Image may be a URL string, an ImageObject, or a list of either."""
    items = value if isinstance(value, list) else [value]
    for item in items:
        if isinstance(item, dict):
            url = _text(item.get("url")) or _text(item.get("contentUrl"))
        else:
            url = _text(item)
        if url:
            return url
    return ""
