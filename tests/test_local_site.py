"""End-to-end tests over real HTTP sockets against a local news site (offline)."""

import pytest

from pipescraper import ExtractArticles, FetchLinks, LinkFetcher
from tests.local_site import LocalSite


@pytest.fixture
def site_with_feed():
    with LocalSite(with_feed=True) as site:
        yield site


@pytest.fixture
def site_sitemap_only():
    with LocalSite(with_feed=False) as site:
        yield site


def test_auto_discovers_feed_newest_first(site_with_feed):
    links = (site_with_feed.origin + "/") >> FetchLinks(method="auto", delay=0)
    assert links == [
        site_with_feed.origin + "/news/newest-council-bridge-story-with-long-slug",
        site_with_feed.origin + "/news/older-council-bridge-story-with-long-slug",
    ]


def test_robots_disallowed_paths_are_never_requested(site_with_feed):
    fetcher = LinkFetcher(respect_robots=True, delay=0)
    assert (
        fetcher.can_fetch(
            site_with_feed.origin + "/private/secret-story-that-is-disallowed-here"
        )
        is False
    )
    fetcher.fetch_links(site_with_feed.origin + "/")
    assert not any(p.startswith("/private/") for p in site_with_feed.hits)


def test_robots_fetched_once_for_whole_session(site_with_feed):
    fetcher = LinkFetcher(delay=0, method="auto")
    fetcher.fetch_links(site_with_feed.origin + "/")
    fetcher.fetch_links(site_with_feed.origin + "/")
    assert site_with_feed.hits.count("/robots.txt") == 1


def test_sitemap_fallback_when_no_feed(site_sitemap_only):
    links = (site_sitemap_only.origin + "/") >> FetchLinks(method="auto", delay=0)
    assert links[0].endswith("newest-council-bridge-story-with-long-slug")
    assert len(links) == 2


def test_extraction_uses_json_ld_for_time_without_newspaper(site_with_feed):
    url = site_with_feed.origin + "/news/newest-council-bridge-story-with-long-slug"
    (article,) = [url] >> ExtractArticles(delay=0, extract_time=False)
    assert article.title
    assert article.author == "Ada Reporter"
    assert article.date_published == "2025-03-12"
    assert article.time_published == "18:45:00"
    assert "bridge" in article.text.lower()


def test_one_bad_url_does_not_abort_batch(site_with_feed):
    good = site_with_feed.origin + "/news/newest-council-bridge-story-with-long-slug"
    missing = site_with_feed.origin + "/news/this-page-does-not-exist-at-all"
    articles = [missing, good] >> ExtractArticles(delay=0, extract_time=False)
    assert [a.url for a in articles] == [good]
