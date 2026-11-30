"""A tiny news site served from 127.0.0.1, for end-to-end tests with real sockets."""

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PARAGRAPH = (
    "The council voted on Tuesday to approve the long-delayed bridge, ending "
    "years of debate over funding, routing and the environmental impact on the "
    "river corridor. Residents packed the chamber and officials said work would "
    "begin next spring, with the first phase expected to open within two years."
)


def article_html(title: str, published: str) -> bytes:
    body = "".join(f"<p>{PARAGRAPH} Paragraph {i}.</p>" for i in range(1, 5))
    jsonld = (
        '<script type="application/ld+json">'
        '{"@type": "NewsArticle", "headline": "%s", "datePublished": "%s", '
        '"author": {"@type": "Person", "name": "Ada Reporter"}}'
        "</script>" % (title, published)
    )
    return (
        "<!doctype html><html><head><title>%s</title>%s</head>"
        "<body><article><h1>%s</h1>%s</article></body></html>"
        % (title, jsonld, title, body)
    ).encode()


def build_routes(origin: str, with_feed: bool) -> dict:
    """Map request paths to (content_type, body)."""
    feed_link = (
        '<link rel="alternate" type="application/rss+xml" href="/feed.xml">'
        if with_feed
        else ""
    )
    home = (
        "<!doctype html><html><head><title>Example News</title>%s</head><body>"
        '<a href="/news/older-council-bridge-story-with-long-slug">older</a>'
        '<a href="/news/newest-council-bridge-story-with-long-slug">newest</a>'
        '<a href="/private/secret-story-that-is-disallowed-here">private</a>'
        "</body></html>" % feed_link
    ).encode()
    routes = {
        "/": ("text/html", home),
        "/robots.txt": (
            "text/plain",
            (
                "User-agent: *\nDisallow: /private/\nSitemap: %s/sitemap.xml\n" % origin
            ).encode(),
        ),
        "/news/older-council-bridge-story-with-long-slug": (
            "text/html",
            article_html("Older council bridge story", "2025-03-10T09:15:00+00:00"),
        ),
        "/news/newest-council-bridge-story-with-long-slug": (
            "text/html",
            article_html("Newest council bridge story", "2025-03-12T18:45:00+00:00"),
        ),
    }
    if with_feed:
        feed = (
            f"""<?xml version="1.0"?><rss version="2.0"><channel><title>Example</title>
<item><link>{origin}/news/older-council-bridge-story-with-long-slug</link>
<pubDate>Mon, 10 Mar 2025 09:15:00 GMT</pubDate></item>
<item><link>{origin}/news/newest-council-bridge-story-with-long-slug</link>
<pubDate>Wed, 12 Mar 2025 18:45:00 GMT</pubDate></item>
</channel></rss>""".encode()
        )
        routes["/feed.xml"] = ("application/rss+xml", feed)
    else:
        sitemap = f"""<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
<url><loc>{origin}/news/older-council-bridge-story-with-long-slug</loc>
<lastmod>2025-03-10</lastmod></url>
<url><loc>{origin}/news/newest-council-bridge-story-with-long-slug</loc>
<lastmod>2025-03-12</lastmod></url>
</urlset>""".encode()
        routes["/sitemap.xml"] = ("application/xml", sitemap)
    return routes


class LocalSite:
    """Context manager that serves ``build_routes`` on an ephemeral port."""

    def __init__(self, with_feed: bool = True):
        self.with_feed = with_feed
        self.hits: list[str] = []
        self._server: ThreadingHTTPServer | None = None

    @property
    def origin(self) -> str:
        assert self._server is not None
        host, port = self._server.server_address[:2]
        return f"http://{host}:{port}"

    def __enter__(self) -> "LocalSite":
        site = self
        routes_holder: dict = {}

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802 (http.server naming)
                site.hits.append(self.path)
                routes = routes_holder["routes"]
                if self.path not in routes:
                    self.send_response(404)
                    self.end_headers()
                    return
                content_type, body = routes[self.path]
                self.send_response(200)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args) -> None:  # keep test output quiet
                return

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        routes_holder["routes"] = build_routes(self.origin, self.with_feed)
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *exc) -> None:
        assert self._server is not None
        self._server.shutdown()
        self._server.server_close()
