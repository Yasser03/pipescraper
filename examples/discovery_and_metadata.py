"""
Feed-first link discovery and structured-metadata extraction.

Run with:  python examples/discovery_and_metadata.py https://example-news-site.com

This makes live requests, so point it at a site you are allowed to scrape.
"""

import sys

from pipescraper import (
    ExtractArticles,
    FetchLinks,
    LimitArticles,
    ToDataFrame,
    extract_structured_metadata,
)
from pipescraper.core import LinkFetcher


def main(site: str) -> None:
    # 1. Compare discovery strategies on the same site.
    for method in ("heuristic", "auto"):
        links = site >> FetchLinks(max_links=50, method=method, delay=1.0)
        print(f"{method:>10}: {len(links)} links")

    # 2. Full pipeline: feed-first discovery, bounded extraction, DataFrame.
    df = (
        site
        >> FetchLinks(method="auto", max_links=30, delay=1.0)
        >> ExtractArticles(workers=4, delay=1.0)
        >> LimitArticles(10)
        >> ToDataFrame(include_text=False)
    )
    print(df[["date_published", "time_published", "title"]].to_string(index=False))

    # 3. Structured metadata from raw HTML, without any network access.
    html = """<script type="application/ld+json">
    {"@type": "NewsArticle", "headline": "Demo",
     "datePublished": "2025-06-01T07:30:00+02:00"}
    </script>"""
    print(extract_structured_metadata(html))

    # 4. Lower-level access, if you want the raw URLs and their robots status.
    fetcher = LinkFetcher(respect_robots=True, method="auto", delay=1.0)
    print("robots allows homepage:", fetcher.can_fetch(site))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python examples/discovery_and_metadata.py <site-url>")
    main(sys.argv[1])
