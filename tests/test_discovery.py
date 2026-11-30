"""Feed and sitemap discovery: parsing, ordering, filtering and fallbacks."""

import re

import pytest

from pipescraper.discovery import (
    discover_article_urls,
    find_feed_urls,
    parse_feed,
    parse_sitemap,
)

BASE = "https://news.example.com/"

RSS = b"""<?xml version="1.0"?>
<rss version="2.0"><channel><title>Example</title>
  <item><title>Older story</title>
        <link>https://news.example.com/news/older-story-1</link>
        <pubDate>Mon, 10 Mar 2025 08:00:00 GMT</pubDate></item>
  <item><title>Newest story</title>
        <link>https://news.example.com/news/newest-story-2</link>
        <pubDate>Tue, 11 Mar 2025 09:30:00 GMT</pubDate></item>
</channel></rss>"""

ATOM = b"""<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom"><title>Example</title>
  <entry><title>Atom story</title>
    <link href="https://news.example.com/story/atom-story-here-now"/>
    <updated>2025-03-12T10:00:00Z</updated></entry>
</feed>"""

URLSET = b"""<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"
        xmlns:news="http://www.google.com/schemas/sitemap-news/0.9">
  <url><loc>https://news.example.com/a/first-article-long-slug-here</loc>
       <lastmod>2025-03-01T12:00:00+00:00</lastmod></url>
  <url><loc>https://news.example.com/a/second-article-long-slug-here</loc>
       <news:news><news:title>Second</news:title>
         <news:publication_date>2025-03-05T07:45:00+00:00</news:publication_date>
       </news:news></url>
  <url><loc>https://other-site.org/offsite-article</loc></url>
</urlset>"""

INDEX = b"""<?xml version="1.0" encoding="UTF-8"?>
<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <sitemap><loc>https://news.example.com/sitemap-2025.xml</loc></sitemap>
</sitemapindex>"""

HOMEPAGE = """<html><head>
  <link rel="alternate" type="application/rss+xml" href="/feed.xml">
  <link rel="alternate" type="application/atom+xml" href="https://news.example.com/atom">
  <link rel="stylesheet" href="/style.css">
</head><body></body></html>"""


def test_parse_feed_rss_extracts_links_and_dates():
    entries = parse_feed(RSS)
    assert [e.url for e in entries] == [
        "https://news.example.com/news/older-story-1",
        "https://news.example.com/news/newest-story-2",
    ]
    assert entries[1].published == "2025-03-11"
    assert entries[1].title == "Newest story"
    assert all(e.source == "feed" for e in entries)


def test_parse_feed_atom_uses_updated_date():
    (entry,) = parse_feed(ATOM)
    assert entry.url == "https://news.example.com/story/atom-story-here-now"
    assert entry.published == "2025-03-12"


def test_find_feed_urls_resolves_relative_and_dedupes():
    assert find_feed_urls(HOMEPAGE, BASE) == [
        "https://news.example.com/feed.xml",
        "https://news.example.com/atom",
    ]


def test_parse_sitemap_urlset_reads_lastmod_and_news_date():
    children, entries = parse_sitemap(URLSET)
    assert children == []
    by_url = {e.url: e for e in entries}
    assert (
        by_url["https://news.example.com/a/first-article-long-slug-here"].published
        == "2025-03-01"
    )
    second = by_url["https://news.example.com/a/second-article-long-slug-here"]
    assert second.published == "2025-03-05"
    assert second.title == "Second"


def test_parse_sitemap_index_returns_children():
    children, entries = parse_sitemap(INDEX)
    assert children == ["https://news.example.com/sitemap-2025.xml"]
    assert entries == []


def test_parse_sitemap_rejects_xml_entities():
    """defusedxml must refuse entity declarations (XXE / billion-laughs)."""
    xxe = b"""<?xml version="1.0"?>
<!DOCTYPE urlset [<!ENTITY x SYSTEM "file:///etc/passwd">]>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>&x;</loc></url></urlset>"""
    with pytest.raises(Exception):
        parse_sitemap(xxe)


def test_discover_prefers_feed_and_orders_newest_first():
    pages = {"https://news.example.com/feed.xml": RSS}
    urls = discover_article_urls(
        BASE,
        fetch=pages.get,
        homepage_html=HOMEPAGE,
    )
    assert urls == [
        "https://news.example.com/news/newest-story-2",
        "https://news.example.com/news/older-story-1",
    ]


def test_discover_falls_back_to_sitemap_when_no_feed():
    pages = {
        "https://news.example.com/sitemap.xml": URLSET,
    }
    urls = discover_article_urls(
        BASE,
        fetch=pages.get,
        homepage_html="<html></html>",
        sitemap_hints=[],
    )
    # Newest first; off-site URL filtered out.
    assert urls == [
        "https://news.example.com/a/second-article-long-slug-here",
        "https://news.example.com/a/first-article-long-slug-here",
    ]


def test_discover_walks_sitemap_index_and_respects_robots_predicate():
    pages = {
        "https://news.example.com/sitemap-index.xml": INDEX,
        "https://news.example.com/sitemap-2025.xml": URLSET,
    }
    blocked = "https://news.example.com/sitemap-2025.xml"
    urls = discover_article_urls(
        BASE,
        fetch=pages.get,
        sitemap_hints=["https://news.example.com/sitemap-index.xml"],
        allowed=lambda u: u != blocked,
    )
    assert urls == []  # child sitemap blocked, nothing else to find

    urls = discover_article_urls(
        BASE,
        fetch=pages.get,
        sitemap_hints=["https://news.example.com/sitemap-index.xml"],
    )
    assert len(urls) == 2


def test_discover_respects_sitemap_budget():
    """An endless chain of new child indexes must stop at max_sitemaps."""
    fetched = []

    def fetch(url):
        fetched.append(url)
        match = re.search(r"s(\d+)\.xml", url)
        if not match:
            return None  # feed probes are not part of this chain
        n = int(match.group(1))
        return (
            '<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
            f"<sitemap><loc>https://news.example.com/s{n + 1}.xml</loc></sitemap>"
            "</sitemapindex>"
        ).encode()

    discover_article_urls(
        BASE,
        fetch=fetch,
        sitemap_hints=["https://news.example.com/s0.xml"],
        max_sitemaps=3,
    )
    sitemaps = [u for u in fetched if re.search(r"s\d+\.xml", u)]
    assert sitemaps == [
        "https://news.example.com/s0.xml",
        "https://news.example.com/s1.xml",
        "https://news.example.com/s2.xml",
    ]


def test_discover_does_not_refetch_seen_sitemaps():
    fetched = []

    def fetch(url):
        fetched.append(url)
        return INDEX  # child is always sitemap-2025.xml: a cycle

    discover_article_urls(
        BASE, fetch=fetch, sitemap_hints=["https://news.example.com/sitemap-index.xml"]
    )
    assert fetched.count("https://news.example.com/sitemap-2025.xml") == 1


def test_discover_skips_malformed_sitemaps():
    pages = {
        "https://news.example.com/sitemap.xml": b"<urlset><url>",
        "https://news.example.com/sitemap_index.xml": URLSET,
    }
    urls = discover_article_urls(BASE, fetch=pages.get, sitemap_hints=[])
    assert urls == [
        "https://news.example.com/a/second-article-long-slug-here",
        "https://news.example.com/a/first-article-long-slug-here",
    ]


def test_discover_returns_empty_when_nothing_found():
    assert (
        discover_article_urls(BASE, fetch=lambda u: None, homepage_html="<html/>") == []
    )
