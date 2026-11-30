# Project review and roadmap

This document is an honest assessment of pipescraper at version 0.3.0, what changed in the "Unreleased" work, and what is still open.

Each finding is marked:

- **Verified**: reproduced by running code.
- **Read**: confirmed by reading the source; not reproduced.
- **Status**: *Fixed* (in this change), *Open*, or *Decision* (a deliberate choice to leave as is).

---

## 1. Summary

pipescraper has a clear idea: a readable `>>` pipeline on top of good extraction libraries. The pipe layer is pleasant and easy to test. The weak points were operational rather than conceptual: a CI that could not have passed, duplicated packaging, a few real bugs in error handling, and politeness controls that did not do what the README said.

The most important changes in this work are:

1. CI now lints, formats, type-checks and tests the real code on a Python matrix that can actually install the dependencies.
2. Link discovery can use RSS/Atom feeds and sitemaps, which publish their own article lists with dates.
3. Metadata comes from structured data before a newspaper4k fallback.
4. Politeness controls are shared across threads, not multiplied by them.
5. Known bugs are fixed and covered by regression tests. The test suite grew from 30 to 82 tests, with end-to-end tests over real local sockets.

---

## 2. Findings

### 2.1 Correctness and reliability

| # | Finding | Evidence | Status |
|---|---------|----------|--------|
| C1 | `GoogleNewsFetcher.fetch_top_news()` raised `UnboundLocalError` when neither `gnews` nor newspaper4k's Google News source was importable. | **Verified** (`urls` was assigned only inside a branch that could be skipped). | *Fixed*: `urls` is initialised up front; regression test added. |
| C2 | One failing URL aborted an entire `extract_batch`, because `executor.map` re-raises. | **Verified**: a `RuntimeError` in one worker propagated out of the batch. | *Fixed*: failures are logged and skipped by default. |
| C3 | `ExtractArticles(skip_errors=...)` was accepted and ignored. | **Read** and grep. | *Fixed*: the flag is passed through. |
| C4 | Logger levels for third-party libraries were lowered and restored in `extract()` from worker threads. Interleaved threads could save another thread's temporary WARNING and restore it permanently. | **Read**. The regression test fails when the old toggling is reintroduced and passes with the fix. | *Fixed*: no global logger mutation. |
| C5 | `robots.txt` was downloaded on every `can_fetch` call (**Verified**: two `fetch_links` calls fetched it twice). | **Verified**. | *Fixed*: cached per host on the fetcher. |
| C6 | The first robots fix I wrote mapped 5xx responses to *allow all*. RFC 9309 requires *disallow all* for 5xx and for an unreachable robots.txt. I introduced this during the cache change, and it is caught by tests. | **Read** the stdlib and RFC 9309 section 2.3.1; tests failed on the first draft. | *Fixed*: 401/403, 5xx and network failures disallow; other 4xx allow. |
| C7 | `WithDelay` documented behaviour it did not have. | **Verified** (`ExtractArticles.delay` unchanged after `WithDelay(2.0)`). | *Fixed*: docstring and docs say it is a pass-through. The verb is kept for compatibility. |
| C8 | `ArticleExtractor` documented `extract_time=False` as the default; the code used `True`. | **Read**. | *Fixed*. |
| C9 | `FilterArticles` on DataFrames falls back to row-wise `apply` on *any* exception, which hides errors in the condition. | **Read**. | *Open*. Recommend catching only the vectorisation error types. |
| C10 | `SaveAs(..., index=...)` is ignored for `.json` output. | **Read**. | *Open*, low priority. |

### 2.2 Politeness and scale

| # | Finding | Evidence | Status |
|---|---------|----------|--------|
| P1 | `delay` was applied per worker thread. `workers=10, delay=1.0` meant about 10 requests per second to one host, while the README said "polite by default". | **Read**. | *Fixed*: `HostThrottle` reserves time slots per host across threads. Tests cover same-host spacing and cross-host independence. |
| P2 | No retries or backoff. A 429 or 503 is treated as a failure and the URL is dropped. | **Read**. | *Open*. Recommend a `urllib3.Retry` adapter with `Retry-After` honoured. |
| P3 | `requests.Session` is shared across worker threads. Requests does not guarantee this is safe. | **Read**. | *Open*. Recommend one session per thread (`threading.local`) or an `httpx.Client` per worker. |
| P4 | robots.txt is checked for discovery URLs but not for article URLs fetched by `ExtractArticles`. Feed entries are therefore not robots-checked when they are extracted. | **Read**. | *Decision* for now: `ExtractArticles` extracts whatever URLs the caller passes. A `respect_robots` flag on `ExtractArticles` is the natural next step. |
| P5 | No incremental crawling: there is no memory of URLs seen in an earlier run. | **Read**. | *Open* feature. |

### 2.3 Design and maintainability

| # | Finding | Evidence | Status |
|---|---------|----------|--------|
| D1 | `_is_article_link` contains site-specific path segments (`/all-about/`, `/whats-on/`) alongside generic ones. | **Read**. The existing test is written around one regional newspaper. | *Open*. Move site rules into per-domain profiles. |
| D2 | `time_published` drops the timezone, so `2025-06-01T07:30:00+02:00` becomes `07:30:00`. Information is lost. | **Read**; this is documented. | *Open*. Add an ISO-8601 `published_at` field that keeps the offset. Kept as is for compatibility. |
| D3 | Packaging was duplicated across `setup.py`, `requirements.txt` and `pyproject.toml`, and the version was hard-coded in four places. | **Read**. | *Fixed*: `pyproject.toml` only; version in `_version.py`. |
| D4 | Public functions lacked type hints in places, and mypy ran with `continue-on-error`. | **Read** and run: 6 mypy errors in `core.py`. | *Fixed*: mypy is a hard gate and passes. |
| D5 | The optional `pipeframe` and `pipeplotly` modules rebind imported names in try blocks. | **Read** and flake8. | *Decision*: kept, with explicit `noqa` comments explaining the intent. |
| D6 | Documentation repeats the same examples in README, QUICKSTART and API reference, and they drift. | **Read**. | *Open*. Consider a docs site (MkDocs or Sphinx) and doctests. |

### 2.4 Tooling and CI

| # | Finding | Evidence | Status |
|---|---------|----------|--------|
| T1 | CI ran `flake8`, `black` and `pytest --cov` on `pipescrape`, a path that does not exist, so those steps failed or checked nothing. | **Verified**: `black --check pipescrape tests` exits with "Path 'pipescrape' does not exist". | *Fixed*. |
| T2 | The matrix included Python 3.8 and 3.9, but `newspaper4k` requires 3.10 or newer (its package metadata says so). Those jobs could not install. | **Read** the installed metadata. | *Fixed*: matrix is 3.10 to 3.13. |
| T3 | `actions/upload-artifact@v3` is deprecated. | **Read**. | *Fixed*: v4. |
| T4 | `black` would reformat 10 files, and flake8 reported 541 issues, mostly whitespace. | **Verified**. | *Fixed*: formatted; flake8 hard errors gate CI, style is advisory. |
| T5 | The Google News test patched a submodule that was not imported (**Verified**: `AttributeError`). It also had no guard against the live `gnews` service, which it would reach if `gnews` were installed (**Read**). | Verified and read. | *Fixed*: the test skips without `gnews`, blocks the `gnews` import, and covers the failure path. |
| T6 | `publish.yml` built and published in one job, with no check of the built artifacts. | **Read**. | *Fixed*: separate build (with `twine check --strict`) and publish jobs. |
| T7 | Workflows had no `permissions` block. | **Read**. | *Fixed*: `contents: read` by default; `id-token: write` only on the publish job. |
| T8 | No Dependabot, security policy, issue forms or PR template. | **Read**. | *Fixed*. |

**Not verified here:** I could not run GitHub Actions. The workflow YAML parses, and each command was run locally on Python 3.13 on Linux. The Windows and macOS matrix entries have not run.

---

## 3. Package research

I searched for current Python scraping and extraction libraries and checked PyPI for the latest versions. Benchmark claims come mainly from one vendor's blog and should be treated as indicative.

| Package | Version seen | Decision | Reasoning |
|---------|--------------|----------|-----------|
| [feedparser](https://feedparser.readthedocs.io/en/latest/introduction.html) | 6.0.14 | **Adopted** | The standard RSS/Atom parser. Tolerant of malformed feeds. Supports Python 3.10+. |
| [defusedxml](https://pypi.org/project/defusedxml/) | 0.7.x | **Adopted** | Sitemaps are untrusted XML. The test `test_parse_sitemap_rejects_xml_entities` checks that entity declarations are refused. |
| [extruct](https://pypi.org/project/extruct/) | 0.18.0 | **Not adopted** | A mirror listed its last release as November 2024. I could not confirm current maintenance. JSON-LD and OpenGraph are small enough to implement with BeautifulSoup, which is already a dependency. Revisit if you need microdata or RDFa. |
| [turbohtml](https://turbohtml.readthedocs.io/en/stable/how-to/structured-data.html) | n/a | **Evaluate later** | Its docs describe it as an extruct successor covering JSON-LD, microdata, OpenGraph and RDFa in one pass. I did not evaluate its maturity. |
| [selectolax](https://pypi.org/project/selectolax/) | 1.0.2 | **Benchmark, then consider** | Lexbor-based HTML parser. A vendor review reports it is faster than BeautifulSoup, with the size of the gap depending heavily on the backend and workload ([source](https://thunderbit.com/blog/selectolax-review)). Good candidate for `LinkFetcher`'s anchor scan, once benchmarked on your own pages. |
| [httpx](https://pypi.org/project/httpx/) | 0.29.0 | **Candidate for a later release** | HTTP/2, connection pooling and an async client. Worth it if throughput matters. Migrating would change the public API surface, so it is out of scope here. |
| [curl_cffi](https://pypi.org/project/curl_cffi/) | 0.17.0 | **Not adopted** | Impersonates browser TLS fingerprints, which helps with some anti-bot systems. I did not add it: its main use is getting past blocking, and that can conflict with a site's terms. Use it only where you are permitted to access the content. |
| [Crawl4AI](https://pypi.org/project/crawl4ai/), [scrapling](https://pypi.org/project/scrapling/) | 0.9.6 and 0.5.2 | **Not adopted** | Full crawling frameworks with heavy dependency trees, and they overlap with the pipe design. If you need JavaScript rendering, an optional Playwright fallback fits better. |
| [dateparser](https://pypi.org/project/dateparser/) | 1.5.1 | **Recommended next** | Parses non-ISO date strings such as "3 hours ago" or "12 March 2025", which the current code ignores. |
| [lingua-language-detector](https://pypi.org/project/lingua-language-detector/) | 2.2.0 | **Recommended next** | Language detection for articles where trafilatura does not report a language. |
| [goose3](https://pypi.org/project/goose3/) | 3.1.22 | **Not adopted** | An alternative article extractor. A 22-fixture vendor benchmark reported trafilatura at 0.987 recall and 0.059 boilerplate leakage ([source](https://thunderbit.com/blog/article-extraction-libraries-compared)). I did not reproduce it, so I kept trafilatura. |

What I did adopt is deliberately small: two dependencies, feedparser and defusedxml, plus an in-house structured-data reader. That gives real new capability (feed-first discovery, dated results, sitemaps) without a large new dependency surface.

---

## 4. What changed

- **Discovery**: `FetchLinks(method="feed" | "auto")`, with `discovery.py`.
- **Metadata**: `structured.py` (JSON-LD and OpenGraph), used before newspaper4k.
- **Robustness**: C1 to C8 and P1 above.
- **Packaging, CI, governance**: D3, T1 to T8.
- **Docs**: README rewritten; reference docs in `docs/`; notebooks in `examples/notebooks/`; new `examples/discovery_and_metadata.py`.
- **Tests**: 82 tests. Unit tests for discovery, structured data, core regressions and Google News. End-to-end tests over real sockets against a local site (`tests/local_site.py`), covering feed discovery, sitemap fallback, robots enforcement, JSON-LD time, and batch failure isolation.

Verification run locally: `pytest` (82 passed), `flake8 --select=E9,F63,F7,F82,F` (0 errors), `black --check` (clean), `mypy pipescraper` (clean), `python -m build` and `twine check --strict` (passed), and a clean-venv wheel install that imports the new exports.

---

## 5. Roadmap

Ordered by value for the effort.

1. **Retries and backoff** (P2): `urllib3.Retry` on 429, 502, 503 and 504, honouring `Retry-After`.
2. **Thread-safe sessions** (P3), and `respect_robots` on `ExtractArticles` (P4).
3. **Timezone-aware time** (D2): add `published_at` as ISO-8601 with offset, keeping `time_published` for compatibility.
4. **Per-site profiles** (D1): allow discovery rules to be configured per domain rather than hard-coded.
5. **Benchmark harness**: a small, reproducible corpus of saved pages and a script that compares `heuristic`, `feed` and `auto`, and trafilatura against selectolax for link scanning. Decide on selectolax with measurements.
6. **Incremental crawls** (P5): optional "seen URLs" store so repeated runs only return new articles.
7. **dateparser and lingua** for relative dates and missing languages.
8. **Docs site** with doctests so examples cannot drift (D6).
9. **Strict typing** for the pipe layer (`Any` is used a lot in `pipes.py`).

Items 1 and 2 are the most important for anyone running this against real sites.

---

## 6. Sources

- Thunderbit, [selectolax review](https://thunderbit.com/blog/selectolax-review): vendor benchmark, cited for the speed-range caveat.
- Thunderbit, [article extraction libraries compared](https://thunderbit.com/blog/article-extraction-libraries-compared): vendor benchmark, 22 fixtures.
- feedparser documentation: <https://feedparser.readthedocs.io/en/latest/introduction.html>
- turbohtml documentation: <https://turbohtml.readthedocs.io/en/stable/how-to/structured-data.html>
- RFC 9309, Robots Exclusion Protocol: <https://www.rfc-editor.org/rfc/rfc9309>
