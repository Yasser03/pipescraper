"""
Core extraction logic and data structures for pipescraper.

This module contains the fundamental classes for article representation,
link discovery, and metadata extraction. Metadata comes from trafilatura first,
then structured data (JSON-LD / OpenGraph), and finally newspaper4k for the
publication time when nothing else supplies it.
"""

import json
import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Union
from urllib.parse import quote, urljoin, urlparse
from urllib.robotparser import RobotFileParser

import requests
import trafilatura
from bs4 import BeautifulSoup

from pipescraper.discovery import discover_article_urls
from pipescraper.structured import extract_structured_metadata
from pipescraper.utils import (
    DEFAULT_USER_AGENT,
    is_valid_url,
    normalize_url,
    sanitize_text,
)

logger = logging.getLogger(__name__)

#: Accepted values for ``LinkFetcher(method=...)``.
LINK_METHODS = ("heuristic", "feed", "auto")


@dataclass
class ScrapedArticle:
    """
    Represents a scraped news article with extracted metadata.

    Attributes:
        url: The article's URL
        source: The domain/source of the article
        title: Article headline
        text: Main article text content
        description: Article description/summary
        author: Article author(s)
        date_published: Publication date (YYYY-MM-DD)
        time_published: Publication time (HH:MM:SS), from structured data or newspaper4k
        language: Detected language code
        tags: Article tags/categories
        image_url: Main article image URL
        raw_metadata: Additional metadata from trafilatura
    """

    url: str
    source: str = ""
    title: str = ""
    text: str = ""
    description: str = ""
    author: str = ""
    date_published: str = ""
    time_published: str = ""
    language: str = ""
    tags: List[str] = field(default_factory=list)
    image_url: str = ""
    raw_metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        """Convert article to dictionary representation."""
        return {
            "url": self.url,
            "source": self.source,
            "title": self.title,
            "text": self.text,
            "description": self.description,
            "author": self.author,
            "date_published": self.date_published,
            "time_published": self.time_published,
            "language": self.language,
            "tags": self.tags,
            "image_url": self.image_url,
        }


# Alias for backwards compatibility
Article = ScrapedArticle


class LinkFetcher:
    """
    Discovers article links on a site.

    Three strategies are available via ``method``:

    * ``"heuristic"`` (default): score every anchor on the page by URL shape.
      Works everywhere, but depends on URL conventions.
    * ``"feed"``: use RSS/Atom feeds advertised by the site, or XML sitemaps.
      Usually more accurate and ordered newest-first.
    * ``"auto"``: try feeds and sitemaps first, fall back to heuristics.

    Attributes:
        respect_robots: Whether to respect robots.txt
        user_agent: User agent string for requests
        timeout: Request timeout in seconds
        delay: Delay between requests in seconds
        method: Discovery strategy (see above)
    """

    def __init__(
        self,
        respect_robots: bool = True,
        user_agent: str = DEFAULT_USER_AGENT,
        timeout: int = 10,
        delay: float = 0.1,
        print_url: bool = False,
        method: str = "heuristic",
        max_sitemaps: int = 5,
    ):
        """
        Initialize the LinkFetcher.

        Args:
            respect_robots: Whether to check robots.txt before fetching
            user_agent: User agent for HTTP requests
            timeout: Request timeout in seconds
            delay: Delay between requests
            print_url: Whether to log progress
            method: One of ``"heuristic"``, ``"feed"`` or ``"auto"``
            max_sitemaps: Upper bound on sitemap documents fetched per call
        """
        if method not in LINK_METHODS:
            raise ValueError(f"method must be one of {LINK_METHODS}, got {method!r}")
        self.respect_robots = respect_robots
        self.user_agent = user_agent
        self.timeout = timeout
        self.delay = delay
        self.print_url = print_url
        self.method = method
        self.max_sitemaps = max_sitemaps
        self._session = requests.Session()
        self._session.headers.update({"User-Agent": user_agent})
        self._robots_cache: Dict[str, RobotFileParser] = {}

    # ------------------------------------------------------------------
    # robots.txt
    # ------------------------------------------------------------------
    def _robots_for(self, url: str) -> RobotFileParser:
        """Return the parsed robots.txt for ``url``'s host, cached per host."""
        parsed = urlparse(url)
        origin = f"{parsed.scheme}://{parsed.netloc}"
        if origin in self._robots_cache:
            return self._robots_cache[origin]

        robots_url = f"{origin}/robots.txt"
        rp = RobotFileParser()
        rp.set_url(robots_url)
        # RFC 9309 section 2.3.1: 401/403 and 5xx responses, and robots.txt
        # that cannot be reached at all, mean "disallow everything"; other
        # 4xx responses mean "no robots.txt, allow everything".
        disallow_all = ["User-agent: *", "Disallow: /"]
        try:
            response = self._session.get(robots_url, timeout=self.timeout)
            status = response.status_code
            if status in (401, 403) or status >= 500:
                rp.parse(disallow_all)
            elif status >= 400:
                rp.parse([])
            else:
                rp.parse(response.text.splitlines())
        except requests.RequestException as e:
            logger.warning(f"robots.txt unreachable for {origin}; not fetching: {e}")
            rp.parse(disallow_all)
        self._robots_cache[origin] = rp
        return rp

    def can_fetch(self, url: str) -> bool:
        """
        Check if URL can be fetched according to robots.txt.

        robots.txt is downloaded once per host and cached for the lifetime
        of this fetcher.

        Args:
            url: URL to check

        Returns:
            True if fetching is allowed, False otherwise
        """
        if not self.respect_robots:
            return True
        try:
            return self._robots_for(url).can_fetch(self.user_agent, url)
        except Exception as e:
            logger.warning(f"Error checking robots.txt for {url}: {e}")
            return True

    # ------------------------------------------------------------------
    # Link discovery
    # ------------------------------------------------------------------
    def _get(self, url: str) -> requests.Response:
        """GET a URL, pausing ``delay`` seconds afterwards."""
        response = self._session.get(url, timeout=self.timeout)
        time.sleep(self.delay)
        return response

    def _fetch_bytes(self, url: str) -> Optional[bytes]:
        """Fetch a URL for discovery; returns None instead of raising."""
        try:
            response = self._get(url)
            response.raise_for_status()
            return response.content
        except requests.RequestException as e:
            logger.debug(f"Discovery fetch failed for {url}: {e}")
            return None

    def fetch_links(
        self,
        base_url: str,
        max_links: Optional[int] = None,
        method: Optional[str] = None,
    ) -> List[str]:
        """
        Fetch article links from a base URL.

        Args:
            base_url: The base URL to scrape
            max_links: Maximum number of links to return (None for unlimited)
            method: Override the fetcher's ``method`` for this call

        Returns:
            List of article URLs found on the page

        Raises:
            ValueError: If URL is invalid
            requests.RequestException: If the base page cannot be fetched
        """
        if not is_valid_url(base_url):
            raise ValueError(f"Invalid URL: {base_url}")

        strategy = method or self.method
        if strategy not in LINK_METHODS:
            raise ValueError(f"method must be one of {LINK_METHODS}, got {strategy!r}")

        if not self.can_fetch(base_url):
            if self.print_url:
                logger.warning(f"Robots.txt disallows fetching {base_url}")
            return []

        if self.print_url:
            logger.info(f"Fetching links from {base_url} (method={strategy})")

        try:
            response = self._get(base_url)
            response.raise_for_status()
        except requests.RequestException as e:
            if self.print_url:
                logger.error(f"Failed to fetch {base_url}: {e}")
            raise

        link_list: List[str] = []
        if strategy in ("feed", "auto"):
            link_list = self._discover_feed_links(base_url, response.text)

        if strategy == "heuristic" or (strategy == "auto" and not link_list):
            link_list = self._heuristic_links(base_url, response.content)

        if max_links:
            link_list = link_list[:max_links]

        if self.print_url:
            logger.info(f"Found {len(link_list)} article links")
        return link_list

    def _discover_feed_links(self, base_url: str, homepage_html: str) -> List[str]:
        """Feeds and sitemaps for ``base_url``, honouring robots.txt."""
        robots = self._robots_for(base_url)
        return discover_article_urls(
            base_url,
            fetch=self._fetch_bytes,
            homepage_html=homepage_html,
            sitemap_hints=list(robots.site_maps() or []),
            allowed=self.can_fetch,
            max_sitemaps=self.max_sitemaps,
        )

    def _heuristic_links(self, base_url: str, content: bytes) -> List[str]:
        """Score anchors on the page with :meth:`_is_article_link`."""
        soup = BeautifulSoup(content, "html.parser")
        links = set()
        for anchor in soup.find_all("a", href=True):
            absolute_url = urljoin(base_url, str(anchor.get("href", "")))
            if self._is_article_link(absolute_url, base_url):
                links.add(normalize_url(absolute_url))
        return list(links)

    def _is_article_link(self, url: str, base_url: str) -> bool:
        """
        Heuristic to determine if a URL likely points to an article.

        Args:
            url: URL to check
            base_url: The base URL being scraped

        Returns:
            True if URL appears to be an article, False otherwise
        """
        parsed_base = urlparse(base_url)
        parsed_url = urlparse(url)

        # Must be same domain or subdomain
        if not (
            parsed_url.netloc == parsed_base.netloc
            or parsed_url.netloc.endswith("." + parsed_base.netloc)
        ):
            return False

        # Exclude common non-article patterns
        exclude_patterns = [
            "/tag/",
            "/category/",
            "/author/",
            "/page/",
            "/all-about/",
            "/whats-on/",
            "/gallery/",
            "/video/",
            "/search",
            "/login",
            "/register",
            "/subscribe",
            ".pdf",
            ".jpg",
            ".png",
            ".gif",
            ".css",
            ".js",
            "#",
            "mailto:",
            "javascript:",
        ]

        url_lower = url.lower()
        if any(pattern in url_lower for pattern in exclude_patterns):
            return False

        # Path analysis
        path_parts = [p for p in parsed_url.path.split("/") if p]
        path_depth = len(path_parts)

        if path_depth == 0:
            return False

        # Strong headline signals
        last_part = path_parts[-1]

        # 1. Numeric ID indicator (common in news CMS)
        has_id = bool(re.search(r"-\d{6,15}$", last_part) or last_part.isdigit())

        # 2. Date indicator in URL
        has_date = bool(
            re.search(r"/\d{4}/\d{2}/\d{2}/", url_lower)
            or re.search(r"/\d{4}/\d{2}/", url_lower)
        )

        # 3. "Long slug" indicator (headline-like rather than category-like).
        # Category hubs have short slugs ('uk-news'); articles have long ones.
        slug_words = [w for w in last_part.split("-") if w]
        is_long_slug = len(slug_words) >= 4

        if has_id or has_date:
            return True

        # Hubs like /news/uk-news have depth 2 and short slugs.
        include_patterns = ["/article/", "/news/", "/story/", "/post/"]
        is_news_area = any(pattern in url_lower for pattern in include_patterns)

        if is_news_area:
            # Inside a known news area: article if the slug is headline-like
            # or the path is deep enough.
            if is_long_slug:
                return True
            return path_depth >= 3

        # Non-news areas: require depth 3 AND a long slug.
        return path_depth >= 3 and is_long_slug


class GoogleNewsFetcher:
    """
    Fetches article links from Google News.

    Tries the ``gnews`` package first, then newspaper4k's Google News source.
    Google News links are redirects; they are decoded to the publisher URL.
    """

    def __init__(
        self,
        country: str = "US",
        period: str = "1d",
        max_results: int = 10,
        search: Optional[Union[str, List[str]]] = None,
        print_url: bool = False,
    ):
        """
        Initialize the GoogleNewsFetcher.

        Args:
            country: Country code (e.g., "US", "GB")
            period: Time period (e.g., "1h", "1d", "7d")
            max_results: Maximum number of results to fetch
            search: Keywords or sentences to search for
            print_url: Whether to show detailed output
        """
        self.country = country
        self.period = period
        self.max_results = max_results
        self.search = search
        self.print_url = print_url

        # URL encoding related constants (ported from newspaper4k)
        self._ENCODED_URL_PREFIX = "https://news.google.com/rss/articles/"
        self._ENCODED_URL_RE = re.compile(
            rf"^{re.escape(self._ENCODED_URL_PREFIX)}(?P<encoded_url>[^?]+)"
        )

    def _decode_gnews_url(self, url: str) -> Optional[str]:
        """
        Internal helper to decode a Google News redirect URL.
        Ported from newspaper4k's batchexecute implementation.
        """
        if not url.startswith(self._ENCODED_URL_PREFIX):
            return url

        try:
            match = self._ENCODED_URL_RE.match(url)
            if not match:
                return url

            data_id = match.groupdict()["encoded_url"]

            # Use requests to get the page with specific data-n-a-id
            # Add SOCS cookie to bypass Google consent wall
            headers = {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
                "Accept-Language": "en-US,en;q=0.9",
                "Referer": "https://news.google.com/",
            }
            cookies = {"SOCS": "CAESEwgDEgk0ODE3Nzk3OTQaAmVuIAEaBgiA_LyaBg"}
            response = requests.get(url, headers=headers, cookies=cookies, timeout=10)
            if response.status_code != 200:
                return url

            soup = BeautifulSoup(response.content, "html.parser")
            data_node = soup.find("div", attrs={"data-n-a-id": data_id})

            if not data_node:
                return url

            signature = data_node.get("data-n-a-sg")
            timestamp = data_node.get("data-n-a-ts")

            if signature and timestamp:
                google_url = "https://news.google.com/_/DotsSplashUi/data/batchexecute"
                payload = [
                    "Fbv4je",
                    f'["garturlreq",[["X","X",["X","X"],null,null,1,1,"US:en",null,1,null,null,null,null,null,0,1],"X","X",1,[1,1,1],1,1,null,0,0,null,0],"{data_id}",{timestamp},"{signature}"]',
                ]
                req_data = f"f.req={quote(json.dumps([[payload]]))}"

                headers["Content-Type"] = (
                    "application/x-www-form-urlencoded;charset=UTF-8"
                )
                post_res = requests.post(
                    google_url, data=req_data, headers=headers, timeout=10
                )

                if post_res.status_code == 200:
                    # Parse the batchexecute response
                    parts = post_res.text.split("\n", 1)[-1]
                    try:
                        res_json = json.loads(parts)
                        inner_data = json.loads(res_json[0][2])
                        decoded = str(inner_data[1])
                        if self.print_url:
                            logger.info(f"Decoded {url} -> {decoded}")
                        return decoded
                    except (json.JSONDecodeError, IndexError, TypeError) as e:
                        logger.debug(f"JSON parse error for {url}: {e}")
                else:
                    logger.debug(
                        f"Post failed for {url}: status {post_res.status_code}"
                    )
            else:
                logger.debug(
                    f"Missing signature/timestamp for {url}: sig={signature}, ts={timestamp}"
                )

            return url
        except Exception as e:
            logger.debug(f"Failed to decode Google News URL {url}: {e}")
            return url

    def fetch_top_news(self) -> List[str]:
        """
        Fetch news article URLs from Google News (top news or search).

        Returns:
            List of unique article URLs (empty if every source failed)
        """
        # Initialised up front so the final check never reads an unbound name
        # when both sources are unavailable.
        urls: List[str] = []

        # Method 1: direct gnews package (faster)
        try:
            from gnews import GNews

            google_news = GNews(
                language="en",
                country=self.country,
                period=self.period,
                max_results=self.max_results,
            )

            all_urls: List[str] = []
            if self.search:
                search_queries = (
                    [self.search] if isinstance(self.search, str) else self.search
                )
                for query in search_queries:
                    if self.print_url:
                        logger.info(
                            f"Searching Google News for: '{query}' ({self.country}, {self.period})"
                        )
                    news_items = google_news.get_news(query)
                    all_urls.extend(
                        [item["url"] for item in news_items if "url" in item]
                    )
            else:
                if self.print_url:
                    logger.info(
                        f"Fetching top news from Google News using gnews ({self.country}, {self.period})"
                    )
                news_items = google_news.get_top_news()
                all_urls.extend([item["url"] for item in news_items if "url" in item])

            # Deduplicate while preserving order
            urls = list(dict.fromkeys(all_urls))[: self.max_results]

            if urls:
                if self.print_url:
                    logger.info(
                        f"Found {len(urls)} articles from Google News using gnews. Decoding URLs..."
                    )

                # Parallel decoding avoids the consent wall serially
                with ThreadPoolExecutor(max_workers=len(urls)) as executor:
                    decoded_urls = list(executor.map(self._decode_gnews_url, urls))

                final_urls = [u for u in decoded_urls if u]
                if self.print_url:
                    logger.info(
                        f"Successfully decoded {len(final_urls)} Google News URLs"
                    )
                return final_urls
        except ImportError:
            logger.debug("gnews package not installed. Trying newspaper4k fallback...")
        except Exception as e:
            logger.debug(
                f"Direct gnews execution failed: {e}. Trying newspaper4k fallback..."
            )

        # Method 2: newspaper4k's Google News source (slower, decodes URLs)
        try:
            from newspaper.google_news import GoogleNewsSource

            if self.print_url:
                logger.info(
                    f"Fetching top news from Google News using newspaper4k ({self.country}, {self.period})"
                )

            source = GoogleNewsSource(
                country=self.country,
                period=self.period,
                max_results=self.max_results,
            )
            source.build(top_news=True)
            urls = source.article_urls()

            if not urls:
                logger.debug(
                    "Google News (newspaper4k) returned 0 articles. Trying default build..."
                )
                source.build()
                urls = source.article_urls()

            if urls:
                if self.print_url:
                    logger.info(f"Found {len(urls)} articles using newspaper4k")
                return urls
        except ImportError as e:
            logger.debug(f"newspaper.google_news import failed: {e}.")
        except Exception as e:
            logger.debug(f"GoogleNewsSource execution failed: {e}.")

        if not urls and self.print_url:
            logger.error(
                "Failed to fetch Google News articles. This may be due to missing dependencies.\n"
                "Please run: pip install 'pipescraper[gnews]'"
            )

        return urls


class HostThrottle:
    """
    Enforces a minimum interval between requests to the same host.

    Shared across worker threads, so ``delay=1.0`` means one request per
    second per host, however many workers are running. Each caller reserves
    the next free time slot under a lock and sleeps until that slot.

    Args:
        delay: Minimum seconds between two requests to one host (0 disables)
    """

    def __init__(self, delay: float):
        self.delay = max(0.0, float(delay))
        self._lock = threading.Lock()
        self._next_slot: Dict[str, float] = {}

    def wait(self, url: str) -> None:
        """Block until this request's slot for ``url``'s host arrives."""
        if self.delay <= 0:
            return
        host = urlparse(url).netloc.lower()
        with self._lock:
            now = time.monotonic()
            slot = max(now, self._next_slot.get(host, now))
            self._next_slot[host] = slot + self.delay
        remaining = slot - now
        if remaining > 0:
            time.sleep(remaining)


class ArticleExtractor:
    """
    Extracts structured metadata from article URLs.

    Metadata sources, in priority order for each field:

    1. trafilatura (content, title, author, date, language, tags, image)
    2. JSON-LD / OpenGraph structured data (fills gaps, adds ``time_published``)
    3. newspaper4k (publication time, only if still missing and enabled)

    Attributes:
        timeout: Request timeout in seconds
        delay: Delay between requests
        extract_time: Whether to use newspaper4k as a last-resort time source
        user_agent: User agent for requests
        print_url: Whether to log progress
    """

    def __init__(
        self,
        timeout: int = 10,
        delay: float = 0.1,
        extract_time: bool = True,
        user_agent: str = DEFAULT_USER_AGENT,
        print_url: bool = False,
    ):
        """
        Initialize the ArticleExtractor.

        Args:
            timeout: Request timeout in seconds
            delay: Delay between article extractions
            extract_time: Whether to fall back to newspaper4k for the time
            user_agent: User agent for requests
            print_url: Whether to show detailed output
        """
        self.timeout = timeout
        self.delay = delay
        self.extract_time = extract_time
        self.user_agent = user_agent
        self.print_url = print_url
        self._session = requests.Session()
        self._session.headers.update({"User-Agent": user_agent})
        self._throttle = HostThrottle(delay)

    def extract(self, url: str) -> Optional[ScrapedArticle]:
        """
        Extract article metadata from a URL.

        Args:
            url: Article URL to extract

        Returns:
            Article object with extracted metadata, or None if the page could
            not be fetched or contained no extractable content
        """
        # Note: we deliberately do not change third-party logger levels here.
        # Doing so from worker threads races (one thread can save another's
        # temporary WARNING level and restore it permanently).
        if self.print_url:
            logger.info(f"Extracting article from {url}")

        try:
            self._throttle.wait(url)
            response = self._session.get(url, timeout=self.timeout)
            response.raise_for_status()
            html_content = response.text
        except requests.RequestException as e:
            if self.print_url:
                logger.error(f"Failed to fetch {url}: {e}")
            return None

        metadata = trafilatura.extract_metadata(html_content)
        extracted_text = trafilatura.extract(html_content, include_comments=False)

        if not extracted_text and not metadata:
            if self.print_url:
                logger.warning(f"No content extracted from {url}")
            return None

        # Canonical URL and source: trafilatura's sitename is cleaner than a raw netloc
        canonical_url = metadata.url if metadata and metadata.url else url
        source_fallback = urlparse(url).netloc
        source = (
            metadata.sitename
            if metadata and metadata.sitename
            else (
                metadata.hostname if metadata and metadata.hostname else source_fallback
            )
        )

        article = ScrapedArticle(
            url=canonical_url,
            source=source,
            title=metadata.title if metadata and metadata.title else "",
            text=sanitize_text(extracted_text) if extracted_text else "",
            description=(
                metadata.description if metadata and metadata.description else ""
            ),
            author=metadata.author if metadata and metadata.author else "",
            date_published=metadata.date if metadata and metadata.date else "",
            language=metadata.language if metadata and metadata.language else "",
            tags=metadata.tags if metadata and metadata.tags else [],
            image_url=metadata.image if metadata and metadata.image else "",
        )

        self._fill_from_structured_data(article, html_content)
        self._fill_time_with_newspaper(article, html_content, url)

        if metadata:
            article.raw_metadata = {
                "sitename": metadata.sitename,
                "hostname": metadata.hostname,
                "categories": metadata.categories,
                "pagetype": metadata.pagetype,
            }

        if self.print_url:
            logger.info(f"Successfully extracted: {article.title[:50]}...")
        return article

    @staticmethod
    def _fill_from_structured_data(article: ScrapedArticle, html: str) -> None:
        """Fill empty fields from JSON-LD / OpenGraph. Never overrides values."""
        if all(
            [
                article.title,
                article.author,
                article.description,
                article.date_published,
                article.time_published,
                article.image_url,
                article.tags,
            ]
        ):
            return  # nothing to gain; skip the parse

        structured = extract_structured_metadata(html)
        for name in (
            "title",
            "author",
            "description",
            "date_published",
            "time_published",
            "image_url",
        ):
            if not getattr(article, name) and structured.get(name):
                setattr(article, name, structured[name])
        if not article.tags and structured.get("tags"):
            article.tags = list(structured["tags"])

    def _fill_time_with_newspaper(
        self, article: ScrapedArticle, html: str, url: str
    ) -> None:
        """Last-resort publication time from newspaper4k."""
        if not self.extract_time or article.time_published:
            return
        try:
            import newspaper  # lazy: heavy import, optional path

            np_article = newspaper.Article(url)
            np_article.download(input_html=html)
            np_article.parse()

            pub_datetime = getattr(np_article, "publish_date", None)
            if pub_datetime:
                if not article.date_published:
                    article.date_published = pub_datetime.strftime("%Y-%m-%d")
                article.time_published = pub_datetime.strftime("%H:%M:%S")
                logger.debug(
                    f"Extracted date: {article.date_published}, time: {article.time_published}"
                )
        except Exception as e:
            logger.warning(f"Optional newspaper4k extraction failed for {url}: {e}")

    def extract_batch(
        self,
        urls: List[str],
        max_workers: Optional[int] = None,
        skip_errors: bool = True,
    ) -> List[ScrapedArticle]:
        """
        Extract article metadata from a list of URLs in parallel.

        Args:
            urls: List of article URLs
            max_workers: Maximum number of parallel workers (None for default)
            skip_errors: If True, a URL that raises is logged and dropped. If
                False, the first exception propagates to the caller.

        Returns:
            List of ScrapedArticle objects, in input order, without failures
        """
        if not urls:
            return []

        if self.print_url:
            logger.info(
                f"Extracting batch of {len(urls)} articles (max_workers={max_workers})"
            )

        def _safe(url: str) -> Optional[ScrapedArticle]:
            try:
                return self.extract(url)
            except Exception as exc:
                if not skip_errors:
                    raise
                logger.warning(f"Skipping {url}: {type(exc).__name__}: {exc}")
                return None

        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            results = list(executor.map(_safe, urls))

        articles = [a for a in results if a is not None]
        if self.print_url:
            logger.info(f"Extracted {len(articles)} of {len(urls)} articles")
        return articles
