# pipescraper Architecture

This document explains the architecture, design decisions, and implementation details of pipescraper.

## 🏗️ Core Design Philosophy

pipescraper is built on three foundational principles:

1. **Natural Language Syntax** — Operations read like plain English
2. **Composability** — Small, focused verbs chain together
3. **Data Pipeline Thinking** — Data flows through transformations

### Inspiration

The pipe syntax is inspired by:
- **[pipeframe](https://github.com/Yasser03/pipeframe)** — Pandas with `>>` operator for dplyr-style chaining
- **[pipeplotly](https://github.com/Yasser03/pipeplotly)** — Grammar of Graphics visualization with pipes
- **Unix pipes** — Classic `|` operator philosophy
- **R's dplyr** — `%>%` magrittr pipe operator

## 📦 Package Structure

```
pipescraper/
├── pipescraper/
│   ├── __init__.py      # Package exports and API surface
│   ├── _version.py      # Single source of truth for the version
│   ├── core.py          # Article model, LinkFetcher, GoogleNewsFetcher, ArticleExtractor
│   ├── discovery.py     # Feed (RSS/Atom) and sitemap discovery; no HTTP of its own
│   ├── structured.py    # JSON-LD and OpenGraph metadata
│   ├── pipes.py         # Pipeable verb classes
│   ├── utils.py         # URL and text helpers, DEFAULT_USER_AGENT
│   ├── pipeframe_integration.py
│   └── pipeplotly_integration.py
├── tests/               # Offline unit tests; conftest.py provides a URL router fake
├── examples/            # Runnable scripts; notebooks/ holds the tutorials
├── docs/                # Reference, guides and review
├── .github/             # CI, publishing, dependabot, issue and PR templates
└── pyproject.toml       # The only packaging configuration
```

### Module Responsibilities

#### `core.py` — The Engine

Contains:
- **`Article`** dataclass — Article representation
- **`LinkFetcher`** — Discovers article URLs (heuristic, feed or auto), caches robots.txt per host
- **`ArticleExtractor`** — Metadata from trafilatura, then structured data, then newspaper4k

**Why?** Separates extraction logic from user-facing API.

#### `discovery.py` — Feeds and sitemaps

Pure parsing: `parse_feed`, `parse_sitemap`, `find_feed_urls`, and `discover_article_urls`, which takes a `fetch` callable. Keeping HTTP out of this module makes it testable without the network. XML is parsed with `defusedxml`, because sitemaps are untrusted input.

#### `structured.py` — Structured data

`extract_structured_metadata(html)` reads JSON-LD and OpenGraph. It only fills gaps, so trafilatura's values always win.

#### `pipes.py` — The Interface

Contains:
- **`PipeBase`** — Abstract base class for all pipe verbs
- **Pipe verbs** — `FetchLinks`, `ExtractArticles`, `ToDataFrame`, etc.

**Why?** Provides clean, composable API while encapsulating complexity.

#### `utils.py` — The Helpers

Contains:
- URL validation and normalization
- Text sanitization
- Domain extraction

**Why?** Keeps core modules focused; provides reusable utilities.

## 🔧 Implementation Details

### The Pipe Operator (`>>`)

All pipe verbs implement `__rrshift__` to enable the `>>` operator:

```python
class PipeBase:
    def __rrshift__(self, left):
        """Enable >> operator."""
        return self._execute(left)
    
    def _execute(self, data):
        """Subclasses implement this."""
        raise NotImplementedError
```

**How it works:**

1. Python evaluates `A >> B` as `B.__rrshift__(A)`
2. Our `__rrshift__` calls `_execute(A)`
3. `_execute` transforms the data and returns result
4. Result can be piped to next verb

**Example flow:**
```python
"url" >> FetchLinks() >> ExtractArticles()

# Evaluates as:
step1 = FetchLinks().__rrshift__("url")        # Returns list of URLs
step2 = ExtractArticles().__rrshift__(step1)   # Returns list of Articles
```

### Layered Metadata Extraction

**Problem:** Trafilatura doesn't extract publication *time*, only *date*.

**Solution (v0.4):** three layers, each filling only what the previous layer left empty.

1. **trafilatura**: content, title, author, date, language, tags, image.
2. **Structured data**: JSON-LD `datePublished` (which usually includes a time) and OpenGraph `article:published_time`. This is cheap, has no extra dependency, and is usually more accurate than a heuristic.
3. **newspaper4k**: last resort for `time_published`, enabled by `extract_time=True`.

```python
metadata = trafilatura.extract_metadata(html)
article = ScrapedArticle(...)                  # layer 1
_fill_from_structured_data(article, html)      # layer 2: gaps only
_fill_time_with_newspaper(article, html, url)  # layer 3: time only, if still missing
```

### Google News URL Decoding (v0.3.0)

**Problem:** Google News URLs (e.g., `news.google.com/rss/articles/...`) often redirect to a consent wall ("Before you continue to Google"), which blocks headless extractors like trafilatura.

**Solution:** Mimetic `batchexecute` decoder.

PipeScraper implements a specialized `_decode_gnews_url` method that:
1.  Bypasses the consent wall using a specific `SOCS` (State of Consent) cookie.
2.  Mimics a browser's `batchexecute` request to resolve the encoded redirect.
3.  Performs this resolution in **parallel** using a `ThreadPoolExecutor` during discovery.

**Benefit:** Resolves 100% of Google News redirects into direct article URLs, enabling clean extraction.

**Trade-offs:**
- ✅ Get complete temporal metadata
- ✅ Keep trafilatura's superior text extraction
- ⚠️ Additional dependency (newspaper4k)
- ⚠️ Slower: HTML is parsed up to three times (trafilatura, structured data, newspaper4k). Structured data is skipped when all fields are already present, and newspaper4k only runs when no time was found.

**Decision:** Worth it for complete metadata.

### Error Handling Strategy

Three-tier approach:

1. **Graceful Degradation** — Continue on individual failures
2. **Informative Logging** — Log warnings for debugging
3. **Optional Strict Mode** — `skip_errors=False` for strict pipelines

```python
def _safe(url):
    try:
        return self.extract(url)
    except Exception as exc:
        if not skip_errors:
            raise
        logger.warning(f"Skipping {url}: {type(exc).__name__}: {exc}")
        return None

results = list(executor.map(_safe, urls))
articles = [a for a in results if a is not None]
```

`extract()` itself returns `None` for fetch failures and empty pages; only unexpected exceptions reach `_safe`.

### Type Safety

We use:
- **Dataclasses** for `Article` — Immutable, typed attributes
- **Type hints** throughout, checked by `mypy pipescraper` in CI as a hard gate
- **Runtime checks** in pipes — Fail fast with helpful errors

```python
def _execute(self, data: List[Article]) -> pd.DataFrame:
    if not isinstance(data, list):
        raise TypeError(f"Expected list, got {type(data)}")
    # ...
```

## 🎯 Design Decisions

### Why Dataclasses for Article?

**Alternatives considered:**
- `dict` — Too flexible, no type safety
- `NamedTuple` — Immutable but no defaults
- Regular class — More boilerplate

**Chosen: Dataclasses**
- ✅ Immutable with frozen=False (flexibility for supplementation)
- ✅ Type hints built-in
- ✅ Clean `to_dict()` conversion
- ✅ Less boilerplate than regular classes

### Why Separate PipeBase Class?

**Could've:** Put `__rrshift__` in each verb class.

**Chose:** Base class for DRY and consistency.

Benefits:
- Single source of truth for pipe protocol
- Easy to add logging/profiling to all verbs
- Clear inheritance hierarchy
- Future extensibility (add hooks, validation)

### Why only pyproject.toml?

Earlier versions kept `setup.py` and `requirements.txt` alongside `pyproject.toml`, so the version and dependencies lived in two places and drifted. v0.4 uses `pyproject.toml` alone (PEP 517/518/621). The version is read from `pipescraper/_version.py`. `setup.py` and `requirements.txt` were removed; use `pip install -e ".[dev]"`.

### Why Pandas DataFrame?

**Alternatives:**
- List of dicts — Less structured
- Custom class — Reinventing the wheel
- Polars — Newer, less adoption

**Chose: Pandas**
- ✅ Industry standard for data analysis
- ✅ Rich export options (CSV, JSON, Excel, Parquet)
- ✅ Familiar to target audience (data scientists)
- ✅ Easy filtering, sorting, grouping

## 🔄 Data Flow

### Complete Pipeline Flow

```
URL String
    ↓
FetchLinks (HTTP request + parsing)
    ↓
List[str] (article URLs)
    ↓
ExtractArticles (parallel extraction)
    ↓
List[Article] (structured metadata)
    ↓
FilterArticles (conditional filtering)
    ↓
List[Article] (filtered)
    ↓
ToDataFrame (conversion)
    ↓
pd.DataFrame
    ↓
SaveAs (export)
    ↓
pd.DataFrame (pass-through for chaining)
```

### Type Signatures

```python
str >> FetchLinks() → List[str]
List[str] >> ExtractArticles() → List[Article]
List[Article] >> FilterArticles(fn) → List[Article]
List[Article] >> ToDataFrame() → pd.DataFrame
pd.DataFrame >> SaveAs(path) → pd.DataFrame
```

## 🧪 Testing Strategy

Tests run offline in every configuration. There are three layers:

1. **Pure-function tests**: parsing in `discovery.py` and `structured.py` runs on inline HTML and XML.
2. **Faked-HTTP tests**: `tests/conftest.py` provides a URL router that replaces `requests.Session.get`. Used for `LinkFetcher`, `ArticleExtractor` and regression tests.
3. **Local-site end-to-end tests**: `tests/local_site.py` serves a small news site on `127.0.0.1`, so real sockets, robots.txt, feeds, sitemaps and trafilatura all run without internet access.

Pure-function and faked-HTTP tests dominate. Each bug fix adds a regression test. `tests/test_local_site.py` is the one place where the real HTTP stack is exercised.

### Coverage (measured, `pytest --cov=pipescraper`)

| Module | Coverage |
|--------|----------|
| `discovery.py` | 98% |
| `structured.py` | 97% |
| `core.py` | 73% |
| `pipes.py` | 63% |
| `utils.py` | 68% |
| `pipeframe_integration.py` | 20% (optional package not installed in CI) |
| `pipeplotly_integration.py` | 14% (optional package not installed in CI) |
| **Total** | **65%** |

The optional integrations are untested because CI does not install `pipeframe` or `pipeplotly`. Adding a CI job with those extras is the easiest way to raise the number.

## 🚀 Performance Considerations

### Request Throttling

Built-in delays prevent:
- Rate limiting
- IP bans
- Server overload

`ArticleExtractor` uses a shared `HostThrottle`: `delay` is the minimum gap between requests to the **same host**, across all worker threads. Earlier versions slept per thread, so `workers=10, delay=1.0` sent about ten requests a second to one site. Requests to different hosts do not wait for each other.

`LinkFetcher` is single-threaded and sleeps `delay` after each request.

### Parallel Processing (v0.2.1 & v0.3.0)

PipeScraper uses `ThreadPoolExecutor` in two critical areas:
1.  **Article Extraction**: Parallelizing `ExtractArticles` across multiple URLs.
2.  **Google News Decoding**: Parallelizing the resolution of encoded URLs in `FetchGoogleNews`.

This combination reduces total pipeline time for 20 articles from ~45 seconds to ~10 seconds.

### Batch Processing

`extract_batch()` runs `extract()` for each URL on a `ThreadPoolExecutor`. Results come back in input order. Failures are dropped (`skip_errors=True`) or re-raised (`skip_errors=False`). Politeness does not depend on the worker count: each request first reserves a slot from the shared `HostThrottle`, so the spacing per host is still `delay`.

```python
with ThreadPoolExecutor(max_workers=max_workers) as executor:
    results = list(executor.map(_safe, urls))   # _safe wraps extract()
articles = [a for a in results if a is not None]
```

**Future optimization:** an async client (`httpx`) would allow more concurrency per thread. See the roadmap in [REVIEW.md](REVIEW.md#5-roadmap).

### Memory Efficiency

- Stream URLs rather than loading all at once
- Optional `include_text=False` to exclude large text fields
- Generators possible for very large datasets (future)

## 🔮 Future Enhancements

The prioritised roadmap, with the reasons behind each item, is in [REVIEW.md](REVIEW.md#5-roadmap). Items below are the ones that are still open:

1. **Async Support** — `asyncio` for parallel extraction
2. **Progress Bars** — `tqdm` integration
3. **Caching** — Cache extracted articles
4. **More Filters** — Date ranges, keyword matching
5. **Custom Extractors** — Plugin system for custom parsers
6. **Streaming** — Generator-based processing for large datasets

### Extensibility Points

```python
# Custom extractor
class MyExtractor(ArticleExtractor):
    def extract(self, url: str) -> Optional[Article]:
        # Custom logic
        pass

# Custom pipe verb
class MyFilter(PipeBase):
    def _execute(self, data: List[Article]) -> List[Article]:
        # Custom filtering
        pass
```

## 📚 References

- **Trafilatura**: https://github.com/adbar/trafilatura
- **Newspaper4k**: https://github.com/AndyTheFactory/newspaper4k
- **PipeFrame**: https://github.com/Yasser03/pipeframe
- **PipePlotly**: https://github.com/Yasser03/pipeplotly

---

**Questions?** Open an issue on GitHub!

