# API Reference

This reference covers the public surface of `pipescraper` as of the version in [`pipescraper/_version.py`](../pipescraper/_version.py). Defaults shown are the actual defaults in the code.

- [Pipe verbs](#pipe-verbs): used with `>>`
- [Core classes](#core-classes): usable directly, without pipes
- [Discovery and metadata helpers](#discovery-and-metadata-helpers)
- [Integrations](#integrations)

---

## Pipe verbs

Every verb can be called directly with `verb._execute(data)` or used with `>>`. A verb receives the output of the previous step.

### `FetchLinks`

```python
FetchLinks(
    max_links: int | None = None,
    respect_robots: bool = True,
    user_agent: str = DEFAULT_USER_AGENT,
    timeout: int = 10,
    delay: float = 0.05,
    print_url: bool = False,
    method: str = "heuristic",
)
```

Input: a base URL string. Output: `List[str]` of article URLs.

| `method` | Behaviour |
|----------|-----------|
| `"heuristic"` | Score anchors on the page by URL shape. |
| `"feed"` | Use RSS/Atom feeds advertised by the page, or fall back to sitemaps. Returns `[]` if neither exists. |
| `"auto"` | `feed` first; if it yields nothing, `heuristic`. |

Feed and sitemap results are filtered to the same site and ordered newest first. Undated entries come last.

Raises `ValueError` for an invalid URL or unknown `method`, and `requests.RequestException` if the base page cannot be fetched.

### `FetchGoogleNews`

```python
FetchGoogleNews(
    country: str = "US",
    period: str = "1d",
    max_results: int = 10,
    search: str | list[str] | None = None,
    print_url: bool = False,
)
```

Input: ignored (start of a pipeline). Output: `List[str]` of decoded publisher URLs.

Tries the `gnews` package first, then newspaper4k's Google News source. Returns `[]` if both are unavailable; it does not raise. Install with `pip install "pipescraper[gnews]"`.

### `ExtractArticles`

```python
ExtractArticles(
    timeout: int = 10,
    delay: float = 0.1,
    extract_time: bool = True,
    user_agent: str = DEFAULT_USER_AGENT,
    skip_errors: bool = True,
    workers: int | None = None,
    print_url: bool = False,
)
```

Input: a URL string or a list of URLs. Output: `List[Article]`, in input order.

- `skip_errors=True` drops URLs that raise. `False` re-raises the first exception.
- `extract_time=False` disables the newspaper4k fallback for `time_published`.
- `workers` sets the thread count. Values of 4 to 10 suit most sites.

### `ToDataFrame`

```python
ToDataFrame(include_text: bool = True, print_url: bool = False)
```

Input: `List[Article]`. Output: `pandas.DataFrame` with columns `url, source, title, text, description, author, date_published, time_published, language, tags, image_url`. An empty list returns an empty frame with that schema.

### `ToPipeFrame`

```python
ToPipeFrame(include_text: bool = True, print_url: bool = False)
```

Input: `List[Article]`. Output: a PipeFrame `DataFrame`. Requires `pipeframe`.

### `SaveAs`

```python
SaveAs(filepath: str, index: bool = False, print_url: bool = False, **kwargs)
```

Input: a DataFrame. Output: the same DataFrame, so you can keep chaining.

Format is chosen by extension: `.csv`, `.json` (records orientation), `.xlsx`/`.xls` (needs `openpyxl`), `.parquet` (needs `pyarrow`). Extra keyword arguments go to the pandas writer.

### `FilterArticles`

```python
FilterArticles(condition: Callable[[Article], bool], print_url: bool = False)
```

Works on a list of articles, or row-wise on a DataFrame or PipeFrame.

### `LimitArticles`

```python
LimitArticles(n: int, print_url: bool = False)
```

Keeps the first `n` items of a list, or the first `n` rows of a frame. `n` must be at least 1.

### `Deduplicate`

```python
Deduplicate(print_url: bool = False)
```

Removes duplicates by `url`, keeping the first occurrence. Works on lists of articles or URL strings, and on DataFrames.

### `Head`, `SortBy` (import from `pipescraper.pipes`)

- `Head(n=5)`: first `n` rows of a DataFrame.
- `SortBy(by, ascending=True)`: sorts a DataFrame.

### `WithDelay` (deprecated)

```python
WithDelay(seconds: float, print_url: bool = False)
```

A pass-through. It validates `seconds` and logs it, but it does **not** change any later step. Set the delay on the step that uses it: `ExtractArticles(delay=2.0)`.

---

## Core classes

### `Article` (alias of `ScrapedArticle`)

A dataclass with fields `url, source, title, text, description, author, date_published, time_published, language, tags, image_url, raw_metadata`.

- `date_published`: `YYYY-MM-DD`.
- `time_published`: `HH:MM:SS`, as the publisher wrote it (its local time). Timezone offsets are dropped.
- `raw_metadata`: trafilatura's `sitename`, `hostname`, `categories` and `pagetype`. Not included by `to_dict()`.

`to_dict()` returns the dictionary used by `ToDataFrame`.

### `LinkFetcher`

```python
LinkFetcher(
    respect_robots: bool = True,
    user_agent: str = DEFAULT_USER_AGENT,
    timeout: int = 10,
    delay: float = 0.1,
    print_url: bool = False,
    method: str = "heuristic",
    max_sitemaps: int = 5,
)
```

- `fetch_links(base_url, max_links=None, method=None) -> List[str]`: `method` overrides the constructor value for one call.
- `can_fetch(url) -> bool`: robots.txt check. The file is downloaded once per host and cached on the instance.

### `ArticleExtractor`

```python
ArticleExtractor(
    timeout: int = 10,
    delay: float = 0.1,
    extract_time: bool = True,
    user_agent: str = DEFAULT_USER_AGENT,
    print_url: bool = False,
)
```

- `extract(url) -> Article | None`: returns `None` if the page cannot be fetched or has no extractable content. Other exceptions propagate.
- `extract_batch(urls, max_workers=None, skip_errors=True) -> List[Article]`: runs `extract` in a thread pool. With `skip_errors=True`, a URL that raises is logged and dropped.

### `GoogleNewsFetcher`

```python
GoogleNewsFetcher(
    country: str = "US",
    period: str = "1d",
    max_results: int = 10,
    search: str | list[str] | None = None,
    print_url: bool = False,
)
```

- `fetch_top_news() -> List[str]`: see `FetchGoogleNews`.

---

## Discovery and metadata helpers

These are exported from the top-level package and are usable without pipes.

### `discover_article_urls`

```python
discover_article_urls(
    base_url: str,
    fetch: Callable[[str], bytes | None],
    homepage_html: str | None = None,
    sitemap_hints: Sequence[str] = (),
    allowed: Callable[[str], bool] = lambda url: True,
    max_sitemaps: int = 5,
    max_feeds: int = 3,
) -> List[str]
```

Pure logic with no HTTP of its own: you supply `fetch`. It checks feeds advertised in the homepage's `<link rel="alternate">` tags, then `/feed`, `/feed.xml`, `/rss.xml`, `/atom.xml`. If no feed yields entries, it walks sitemaps from `sitemap_hints` (or `/sitemap.xml`), up to `max_sitemaps` documents.

### `DiscoveredEntry`

A frozen dataclass: `url`, `title`, `published` (`YYYY-MM-DD` or `""`), `source` (`"feed"` or `"sitemap"`).

### `extract_structured_metadata`

```python
extract_structured_metadata(html: str) -> dict
```

Reads JSON-LD (`NewsArticle`, `Article`, `BlogPosting` and related types, including `@graph`) and OpenGraph/article meta tags. Returns only the fields it found, from: `title`, `author`, `description`, `date_published`, `time_published`, `image_url`, `tags`. JSON-LD wins over OpenGraph.

---

## Integrations

### PipeFrame verbs

When `pipeframe` is installed, these are importable from `pipescraper`: `select`, `filter_df`, `filter`, `mutate`, `arrange`, `group_by`, `summarize`, `rename`, `distinct`, `pf_head`, `tail`, `sample`, `slice_rows`.

### PipePlotly verbs

When `pipeplotly` is installed: `ggplot`, `aes`, `geom_point`, `geom_line`, `geom_bar`, `geom_histogram`, `geom_box`, `geom_violin`, `geom_heatmap`, `labs`, `set_theme`, `theme_minimal`, `theme_dark`, `show`.

Pre-built charts: `create_articles_by_source_chart()`, `create_articles_timeline()`, `create_text_length_distribution()`, `create_articles_by_language()`.

See [INTEGRATION_GUIDE.md](INTEGRATION_GUIDE.md) for examples.
