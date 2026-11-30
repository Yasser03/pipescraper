"""Regression tests for LinkFetcher / ArticleExtractor behaviour (offline)."""

from unittest.mock import MagicMock, patch

import pytest

from pipescraper import ExtractArticles, LinkFetcher
from pipescraper.core import ArticleExtractor

BASE = "https://news.example.com/"

HOMEPAGE_WITH_FEED = """<html><head>
<link rel="alternate" type="application/rss+xml" href="/rss.xml"></head>
<body><a href="/news/heuristic-only-story-with-a-long-slug-here">x</a></body></html>"""

RSS = b"""<?xml version="1.0"?><rss version="2.0"><channel>
<item><link>https://news.example.com/news/from-feed-story-one</link>
<pubDate>Wed, 12 Mar 2025 10:00:00 GMT</pubDate></item></channel></rss>"""

HOMEPAGE_NO_FEED = """<html><body>
<a href="/news/heuristic-only-story-with-a-long-slug-here">x</a></body></html>"""

ROBOTS_BLOCK_NEWS = "User-agent: *\nDisallow: /news/\n"


@pytest.fixture
def http(router_factory):
    """Patch requests.Session.get with a URL router; yields the router."""
    routes = {}
    router = router_factory(routes)
    with patch("requests.Session.get", side_effect=router):
        yield router


def test_robots_txt_is_fetched_once_per_host(http):
    http.routes.update(
        {BASE + "robots.txt": "User-agent: *\nAllow: /\n", BASE: HOMEPAGE_NO_FEED}
    )
    fetcher = LinkFetcher(respect_robots=True, delay=0)

    fetcher.fetch_links(BASE)
    fetcher.fetch_links(BASE)
    fetcher.can_fetch(BASE + "anything")

    robots_hits = [u for u in http.calls if u.endswith("/robots.txt")]
    assert len(robots_hits) == 1


def test_robots_disallow_returns_no_links(http):
    http.routes.update({BASE + "robots.txt": ROBOTS_BLOCK_NEWS, BASE + "news/x": "ok"})
    fetcher = LinkFetcher(respect_robots=True, delay=0)
    assert fetcher.can_fetch(BASE + "news/some-story") is False
    assert fetcher.fetch_links(BASE + "news/") == []


def test_robots_ignored_when_respect_disabled(http):
    fetcher = LinkFetcher(respect_robots=False, delay=0)
    assert fetcher.can_fetch(BASE + "news/some-story") is True


def test_unknown_method_is_rejected():
    with pytest.raises(ValueError):
        LinkFetcher(method="magic")
    fetcher = LinkFetcher(delay=0)
    with pytest.raises(ValueError):
        fetcher.fetch_links(BASE, method="magic")


def test_feed_method_uses_advertised_feed(http):
    http.routes.update(
        {
            BASE + "robots.txt": "User-agent: *\nAllow: /\n",
            BASE: HOMEPAGE_WITH_FEED,
            BASE + "rss.xml": RSS,
        }
    )
    links = LinkFetcher(delay=0, method="feed").fetch_links(BASE)
    assert links == ["https://news.example.com/news/from-feed-story-one"]


def test_auto_prefers_feed_over_heuristics(http):
    http.routes.update(
        {
            BASE + "robots.txt": "User-agent: *\nAllow: /\n",
            BASE: HOMEPAGE_WITH_FEED,
            BASE + "rss.xml": RSS,
        }
    )
    links = LinkFetcher(delay=0, method="auto").fetch_links(BASE)
    assert links == ["https://news.example.com/news/from-feed-story-one"]


def test_auto_falls_back_to_heuristics_when_no_feed_or_sitemap(http):
    http.routes.update(
        {
            BASE + "robots.txt": "User-agent: *\nAllow: /\n",
            BASE: HOMEPAGE_NO_FEED,
        }
    )
    links = LinkFetcher(delay=0, method="auto").fetch_links(BASE)
    assert links == [
        "https://news.example.com/news/heuristic-only-story-with-a-long-slug-here"
    ]


def test_feed_method_returns_empty_without_feed(http):
    http.routes.update(
        {BASE + "robots.txt": "User-agent: *\nAllow: /\n", BASE: HOMEPAGE_NO_FEED}
    )
    assert LinkFetcher(delay=0, method="feed").fetch_links(BASE) == []


def test_max_links_truncates_feed_results(http):
    two_items = RSS.replace(
        b"</channel>",
        b"<item><link>https://news.example.com/news/second-feed-story-here</link></item></channel>",
    )
    http.routes.update(
        {
            BASE + "robots.txt": "User-agent: *\nAllow: /\n",
            BASE: HOMEPAGE_WITH_FEED,
            BASE + "rss.xml": two_items,
        }
    )
    links = LinkFetcher(delay=0, method="feed").fetch_links(BASE, max_links=1)
    # Dated entries sort ahead of undated ones, so the dated story is kept.
    assert links == ["https://news.example.com/news/from-feed-story-one"]


def _article_html(json_ld_time: bool) -> str:
    time_part = "T09:15:00+00:00" if json_ld_time else ""
    return f"""<html><head>
<script type="application/ld+json">
{{"@type": "NewsArticle", "headline": "Json headline", "datePublished": "2025-04-01{time_part}"}}
</script></head><body>Body text</body></html>"""


def _run_extractor(html: str, extract_time: bool = True):
    fake_meta = MagicMock(
        title="Trafilatura title",
        url=None,
        sitename="Example",
        hostname="news.example.com",
        description="",
        author="",
        date=None,
        language="en",
        tags=[],
        image="",
        categories=[],
        pagetype="article",
    )
    response = MagicMock(status_code=200, text=html)
    response.raise_for_status = lambda: None
    with (
        patch("requests.Session.get", return_value=response),
        patch("pipescraper.core.trafilatura.extract_metadata", return_value=fake_meta),
        patch("pipescraper.core.trafilatura.extract", return_value="Body text"),
    ):
        return ArticleExtractor(delay=0, extract_time=extract_time).extract(
            BASE + "news/some-article"
        )


def test_structured_time_avoids_newspaper_fallback():
    with patch("newspaper.Article") as np_article:
        article = _run_extractor(_article_html(json_ld_time=True))
    np_article.assert_not_called()
    assert article.time_published == "09:15:00"
    assert article.date_published == "2025-04-01"


def test_trafilatura_title_is_not_overridden_by_structured_data():
    with patch("newspaper.Article"):
        article = _run_extractor(_article_html(json_ld_time=True))
    assert article.title == "Trafilatura title"


def test_newspaper_used_when_no_structured_time():
    with patch("newspaper.Article") as np_article:
        np_article.return_value.publish_date = None
        _run_extractor(_article_html(json_ld_time=False))
    np_article.assert_called_once()


def test_extract_batch_skips_failing_urls_by_default():
    extractor = ArticleExtractor(delay=0)

    def fake_extract(url):
        if "bad" in url:
            raise RuntimeError("parser crash")
        return MagicMock(url=url)

    with patch.object(ArticleExtractor, "extract", side_effect=fake_extract):
        results = extractor.extract_batch(
            [
                "https://a.example.com/ok-1",
                "https://a.example.com/bad",
                "https://a.example.com/ok-2",
            ]
        )
    assert [r.url for r in results] == [
        "https://a.example.com/ok-1",
        "https://a.example.com/ok-2",
    ]


def test_extract_batch_raises_when_skip_errors_false():
    extractor = ArticleExtractor(delay=0)
    with patch.object(ArticleExtractor, "extract", side_effect=RuntimeError("boom")):
        with pytest.raises(RuntimeError):
            extractor.extract_batch(["https://a.example.com/x"], skip_errors=False)


def test_extract_articles_pipe_passes_skip_errors():
    with patch(
        "pipescraper.core.ArticleExtractor.extract_batch", return_value=[]
    ) as batch:
        ExtractArticles(skip_errors=False)._execute(["https://a.example.com/x"])
    assert batch.call_args.kwargs["skip_errors"] is False


def test_extract_does_not_mutate_third_party_logger_levels():
    """Regression: toggling logger levels from worker threads raced and could stick.

    The levels are inspected *during* the fetch, which is when the old code
    had lowered them.
    """
    import logging

    names = ["newspaper", "trafilatura", "urllib3", "requests"]
    seen_during_fetch = {}

    def fake_get(url, *args, **kwargs):
        seen_during_fetch.update({n: logging.getLogger(n).level for n in names})
        raise RuntimeError("stop after observing the levels")

    before = {n: logging.getLogger(n).level for n in names}
    with patch("requests.Session.get", side_effect=fake_get):
        with pytest.raises(RuntimeError):
            ArticleExtractor(delay=0).extract(BASE + "news/x")
    assert seen_during_fetch == before


def test_host_throttle_spaces_requests_across_threads():
    """Regression: per-thread sleeps let N workers send N requests per delay."""
    import threading
    import time

    from pipescraper.core import HostThrottle

    throttle = HostThrottle(delay=0.05)
    start = time.monotonic()
    threads = [
        threading.Thread(target=throttle.wait, args=("https://one-host.example/a",))
        for _ in range(4)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    elapsed = time.monotonic() - start
    # Four requests to one host need three gaps of 0.05 s between them.
    assert elapsed >= 0.14


def test_host_throttle_does_not_couple_different_hosts():
    import time

    from pipescraper.core import HostThrottle

    throttle = HostThrottle(delay=0.5)
    start = time.monotonic()
    throttle.wait("https://a.example/x")
    throttle.wait("https://b.example/x")
    assert time.monotonic() - start < 0.2


@pytest.mark.parametrize("status", [401, 403, 500, 503])
def test_robots_server_errors_disallow_everything(http, status):
    """RFC 9309: auth failures and 5xx on robots.txt mean complete disallow."""
    http.routes.update({BASE + "robots.txt": status, BASE + "news/x": "ok"})
    fetcher = LinkFetcher(respect_robots=True, delay=0)
    assert fetcher.can_fetch(BASE + "news/some-story") is False


def test_robots_missing_allows_everything(http):
    """RFC 9309: other 4xx (here 404, the router default) means allow all."""
    fetcher = LinkFetcher(respect_robots=True, delay=0)
    assert fetcher.can_fetch(BASE + "news/some-story") is True


def test_robots_unreachable_disallows(router_factory):
    import requests as _requests

    with patch("requests.Session.get", side_effect=_requests.ConnectionError("down")):
        fetcher = LinkFetcher(respect_robots=True, delay=0)
        assert fetcher.can_fetch(BASE + "news/some-story") is False
