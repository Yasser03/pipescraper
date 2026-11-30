"""JSON-LD / OpenGraph metadata extraction and datetime splitting."""

from pipescraper.structured import extract_structured_metadata, split_datetime

JSON_LD_ARTICLE = """
<html><head>
<script type="application/ld+json">
{
  "@context": "https://schema.org",
  "@type": "NewsArticle",
  "headline": "Council approves new bridge",
  "description": "The bridge will open in 2027.",
  "datePublished": "2025-03-12T14:30:00+01:00",
  "author": [{"@type": "Person", "name": "Ada Reporter"}, {"@type": "Person", "name": "Ben Desk"}],
  "image": {"@type": "ImageObject", "url": "https://img.example.com/bridge.jpg"},
  "keywords": "transport, infrastructure, council"
}
</script>
</head><body></body></html>
"""

JSON_LD_GRAPH = """
<script type="application/ld+json">
{"@graph": [
  {"@type": "WebSite", "name": "Example"},
  {"@type": ["Article", "Thing"], "name": "Graph headline",
   "datePublished": "2025-01-02", "author": "Solo Writer"}
]}
</script>
"""

OPENGRAPH_ONLY = """
<html><head>
<meta property="og:title" content="OG Title">
<meta property="og:description" content="OG description">
<meta property="og:image" content="https://img.example.com/og.png">
<meta property="article:published_time" content="2025-02-03T09:05:00Z">
<meta property="article:tag" content="health">
<meta property="article:tag" content="science">
</head></html>
"""


def test_json_ld_news_article_fields():
    meta = extract_structured_metadata(JSON_LD_ARTICLE)
    assert meta["title"] == "Council approves new bridge"
    assert meta["description"] == "The bridge will open in 2027."
    assert meta["author"] == "Ada Reporter, Ben Desk"
    assert meta["date_published"] == "2025-03-12"
    assert meta["time_published"] == "14:30:00"
    assert meta["image_url"] == "https://img.example.com/bridge.jpg"
    assert meta["tags"] == ["transport", "infrastructure", "council"]


def test_json_ld_inside_graph_with_list_types_and_string_author():
    meta = extract_structured_metadata(JSON_LD_GRAPH)
    assert meta["title"] == "Graph headline"
    assert meta["author"] == "Solo Writer"
    assert meta["date_published"] == "2025-01-02"
    assert "time_published" not in meta


def test_opengraph_fallback_when_no_json_ld():
    meta = extract_structured_metadata(OPENGRAPH_ONLY)
    assert meta["title"] == "OG Title"
    assert meta["description"] == "OG description"
    assert meta["image_url"] == "https://img.example.com/og.png"
    assert meta["date_published"] == "2025-02-03"
    assert meta["time_published"] == "09:05:00"
    assert meta["tags"] == ["health", "science"]


def test_json_ld_takes_precedence_over_opengraph():
    html = JSON_LD_ARTICLE.replace(
        "</head>", '<meta property="og:title" content="OG loses"></head>'
    )
    assert extract_structured_metadata(html)["title"] == "Council approves new bridge"


def test_malformed_json_ld_is_ignored():
    html = '<script type="application/ld+json">{not valid json</script>'
    assert extract_structured_metadata(html) == {}


def test_empty_and_plain_html():
    assert extract_structured_metadata("") == {}
    assert extract_structured_metadata("<html><body>Hello</body></html>") == {}


def test_split_datetime_variants():
    assert split_datetime("2025-03-12T14:30:00+01:00") == {
        "date_published": "2025-03-12",
        "time_published": "14:30:00",
    }
    assert split_datetime("2025-03-12 08:05") == {
        "date_published": "2025-03-12",
        "time_published": "08:05:00",
    }
    assert split_datetime("2025-03-12") == {"date_published": "2025-03-12"}
    assert split_datetime("12 March 2025") == {}
    assert split_datetime(None) == {}
