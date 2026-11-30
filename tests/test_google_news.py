"""Google News fetching: fallback order, offline behaviour and pipe wiring."""

import sys
from unittest.mock import patch

import pytest

# newspaper4k's Google News module needs the optional `gnews` package.
pytest.importorskip("gnews", reason="install pipescraper[gnews] to run these tests")
import newspaper.google_news  # noqa: E402,F401  (ensures the patch target exists)

from pipescraper import FetchGoogleNews, GoogleNewsFetcher  # noqa: E402


@pytest.fixture
def no_gnews():
    """Make ``from gnews import GNews`` raise ImportError, keeping tests offline."""
    with patch.dict(sys.modules, {"gnews": None}):
        yield


def test_falls_back_to_newspaper_source(no_gnews):
    with patch("newspaper.google_news.GoogleNewsSource") as source_cls:
        instance = source_cls.return_value
        instance.article_urls.return_value = [
            "https://test.com/article1",
            "https://test.com/article2",
        ]

        urls = GoogleNewsFetcher(
            country="US", period="1d", max_results=2
        ).fetch_top_news()

    assert urls == ["https://test.com/article1", "https://test.com/article2"]
    source_cls.assert_called_once_with(country="US", period="1d", max_results=2)
    instance.build.assert_called_once_with(top_news=True)


def test_returns_empty_list_when_every_source_is_unavailable(no_gnews):
    """Regression: this used to raise UnboundLocalError on the final check."""
    with patch(
        "newspaper.google_news.GoogleNewsSource", side_effect=RuntimeError("down")
    ):
        assert GoogleNewsFetcher().fetch_top_news() == []


def test_returns_empty_list_when_import_fails(no_gnews):
    with patch.dict(sys.modules, {"newspaper.google_news": None}):
        assert GoogleNewsFetcher().fetch_top_news() == []


def test_fetch_pipe_uses_fetcher():
    with patch(
        "pipescraper.core.GoogleNewsFetcher.fetch_top_news",
        return_value=["https://test.com/1", "https://test.com/2"],
    ):
        assert FetchGoogleNews(max_results=2)._execute() == [
            "https://test.com/1",
            "https://test.com/2",
        ]
        assert (None >> FetchGoogleNews(max_results=2)) == [
            "https://test.com/1",
            "https://test.com/2",
        ]
