# pipescraper

**Pipe-based news scraping and article metadata extraction for Python.**

[![CI](https://github.com/Yasser03/pipescraper/actions/workflows/ci.yml/badge.svg)](https://github.com/Yasser03/pipescraper/actions/workflows/ci.yml)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

pipescraper turns "find the articles on this news site, extract them, and save them" into one readable pipeline built with the `>>` operator. Under the hood it combines [trafilatura](https://github.com/adbar/trafilatura) for content, RSS/Atom feeds and sitemaps for discovery, JSON-LD/OpenGraph for structured metadata, and [newspaper4k](https://github.com/AndyTheFactory/newspaper4k) as a last-resort source of publication times.

```python
from pipescraper import FetchLinks, ExtractArticles, FilterArticles, ToDataFrame, SaveAs

df = ("https://www.bbc.com/news"          # replace with your target site
      >> FetchLinks(max_links=20, method="auto")
      >> ExtractArticles(delay=1.0, workers=4)
      >> FilterArticles(lambda a: a.language == "en" and bool(a.author))
      >> ToDataFrame()
      >> SaveAs("articles.csv"))
```

Read `>>` as **"then"**: take the URL, *then* fetch its links, *then* extract the articles, and so on.

---

## Installation

```bash
pip install pipescraper                 # core
pip install "pipescraper[gnews]"        # Google News search
pip install "pipescraper[excel,parquet]"  # .xlsx and .parquet output
pip install "pipescraper[all]"          # pipeframe, pipeplotly, gnews, excel, parquet
```

From source:

```bash
git clone https://github.com/Yasser03/pipescraper.git
cd pipescraper
pip install -e ".[dev]"
```

Requires Python 3.10 or newer.

---

## Features

- **Pipe syntax**: chain verbs with `>>`. Each step is a plain object you can reuse or test.
- **Three ways to find articles**: scan anchors (`heuristic`), read RSS/Atom feeds and sitemaps (`feed`), or try feeds first and fall back to scanning (`auto`).
- **Richer metadata**: trafilatura for content, then JSON-LD and OpenGraph to fill gaps, then newspaper4k for the publication time.
- **Polite by default**: robots.txt is checked (and cached per host) before link discovery, with configurable delays and a custom user agent.
- **Resilient batches**: one broken page no longer aborts a batch; choose `skip_errors=False` to fail fast instead.
- **Google News search**: keyword and top-story search with parallel decoding of Google's redirect links.
- **Pandas output**: CSV, JSON, Excel and Parquet.
- **Optional integrations**: PipeFrame verbs for dplyr-style manipulation, and PipePlotly charts.

---

## Core concepts

### Verbs

| Verb | Purpose | Example |
|------|---------|---------|
| `FetchLinks` | Discover article URLs on a site | `>> FetchLinks(max_links=50, method="auto")` |
| `FetchGoogleNews` | Google News top stories or keyword search | `>> FetchGoogleNews(search="SpaceX", period="1d")` |
| `ExtractArticles` | Extract metadata and text from URLs | `>> ExtractArticles(workers=5, delay=1.0)` |
| `FilterArticles` | Keep articles matching a predicate | `>> FilterArticles(lambda a: a.language == "en")` |
| `LimitArticles` | Keep the first *n* | `>> LimitArticles(10)` |
| `Deduplicate` | Remove duplicate URLs | `>> Deduplicate()` |
| `ToDataFrame` | Convert to pandas | `>> ToDataFrame(include_text=False)` |
| `ToPipeFrame` | Convert to PipeFrame | `>> ToPipeFrame()` |
| `SaveAs` | Write `.csv`, `.json`, `.xlsx`, `.parquet` | `>> SaveAs("out.csv")` |

Full signatures are in [docs/API_REFERENCE.md](docs/API_REFERENCE.md).

### Link discovery: choosing a `method`

`FetchLinks` supports three strategies:

| `method` | How it works | Use when |
|----------|--------------|----------|
| `"heuristic"` (default) | Scores every anchor by its URL shape | The site has no feed, or you want the historical behaviour |
| `"feed"` | Reads the site's RSS/Atom feed, or its XML sitemap | You want dated, newest-first results and the site publishes a feed |
| `"auto"` | Feeds and sitemaps first, heuristics if they yield nothing | **Recommended** for most sites |

Feeds and sitemaps are preferred because publishers maintain them for exactly this purpose, and they carry publication dates that HTML scraping cannot see.

### Metadata sources

Each field comes from the first source that has it:

| Field | Order of preference |
|-------|---------------------|
| `title`, `author`, `description`, `image_url`, `tags` | trafilatura → JSON-LD → OpenGraph |
| `date_published` | trafilatura → JSON-LD → OpenGraph → newspaper4k |
| `time_published` | JSON-LD → OpenGraph → newspaper4k |
| `text`, `language`, `source` | trafilatura |

Pass `ExtractArticles(extract_time=False)` to skip the newspaper4k step.

---

## Examples

### Discover from feeds, then extract

```python
from pipescraper import FetchLinks, ExtractArticles, LimitArticles, ToDataFrame, SaveAs

df = ("https://www.bbc.com/news"
      >> FetchLinks(method="feed", max_links=30)
      >> ExtractArticles(workers=6)
      >> LimitArticles(20)
      >> ToDataFrame(include_text=False)
      >> SaveAs("latest.csv"))
```

### Google News across several topics

```python
from pipescraper import FetchGoogleNews, ExtractArticles, Deduplicate, ToDataFrame

df = (FetchGoogleNews(search=["AI regulation", "quantum computing"], period="7d", max_results=20)
      >> ExtractArticles(workers=5)
      >> Deduplicate()
      >> ToDataFrame())
```

### Respectful crawl

```python
from pipescraper import FetchLinks, ExtractArticles, ToDataFrame, SaveAs

df = ("https://example-news.com"
      >> FetchLinks(
          max_links=50,
          respect_robots=True,
          delay=2.0,
          user_agent="MyResearchBot/1.0 (+https://example.org/bot)",
          method="auto",
      )
      >> ExtractArticles(delay=2.0, skip_errors=True)
      >> ToDataFrame(include_text=False)
      >> SaveAs("crawl.parquet"))
```

### Fail fast instead of skipping

```python
articles = urls >> ExtractArticles(skip_errors=False)  # raises on the first failure
```

### Direct extraction of known URLs

```python
articles = ["https://example.com/story-one", "https://example.com/story-two"] >> ExtractArticles()
```

### Structured metadata on its own

```python
from pipescraper import extract_structured_metadata

meta = extract_structured_metadata(html)   # dict with title, time_published, ...
```

### PipeFrame and PipePlotly

```python
from pipescraper import FetchLinks, ExtractArticles, ToPipeFrame
from pipeframe import filter, arrange
from pipeplotly import ggplot, aes, geom_bar, theme_minimal

fig = ("https://www.bbc.com/news"
       >> FetchLinks(method="auto")
       >> ExtractArticles()
       >> ToPipeFrame()
       >> filter(lambda df: df["author"].notna())
       >> arrange("date_published", ascending=False)
       >> ggplot(aes(x="source"))
       >> geom_bar()
       >> theme_minimal())
```

---

## How pipescraper compares

| | pipescraper | trafilatura alone | newspaper4k alone |
|---|---|---|---|
| Content extraction | ✅ via trafilatura | ✅ | ✅ |
| Publication time | ✅ structured data, then newspaper4k | ❌ date only | ✅ |
| Feed and sitemap discovery | ✅ | ❌ | ❌ |
| Link discovery fallback | ✅ | ❌ | ❌ |
| robots.txt for discovery | ✅ cached per host | ❌ | ❌ |
| Parallel batches | ✅ | Manual | Manual |
| Pipe syntax and DataFrame export | ✅ | ❌ | ❌ |

---

## Documentation

- [Quick start](docs/QUICKSTART.md)
- [API reference](docs/API_REFERENCE.md)
- [Architecture](docs/ARCHITECTURE.md)
- [PipeFrame and PipePlotly integration](docs/INTEGRATION_GUIDE.md)
- [Tutorial notebook](examples/notebooks/Tutorial.ipynb) and [examples notebook](examples/notebooks/examples.ipynb)
- [Example scripts](examples/)
- [Changelog](CHANGELOG.md)
- [Review and roadmap](docs/REVIEW.md)

---

## Contributing

Contributions are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md) for setup, the test and lint commands, and the pull request checklist. Security issues should go through [SECURITY.md](SECURITY.md).

---

## License

MIT. See [LICENSE](LICENSE).

---

## Author

**Dr. Yasser Mustafa**, AI and data science specialist, based in Newcastle upon Tyne, UK.

- [LinkedIn](https://www.linkedin.com/in/yasser-mustafa-phd-72886344/) · [GitHub](https://github.com/Yasser03)

---

## Citation

```bibtex
@software{pipescraper2026,
  author  = {Mustafa, Yasser},
  title   = {pipescraper: A pipe-based news article scraping and metadata extraction library},
  url     = {https://github.com/Yasser03/pipescraper},
  version = {0.3.0},
  year    = {2026}
}
```

---

## Acknowledgments

- [trafilatura](https://github.com/adbar/trafilatura): content extraction
- [newspaper4k](https://github.com/AndyTheFactory/newspaper4k): publication time fallback and Google News source
- [feedparser](https://github.com/kurtmckee/feedparser): RSS and Atom parsing
- [defusedxml](https://github.com/tiran/defusedxml): safe sitemap parsing
- [pipeframe](https://github.com/Yasser03/pipeframe) and [pipeplotly](https://github.com/Yasser03/pipeplotly): pipe-pattern inspiration and integrations
