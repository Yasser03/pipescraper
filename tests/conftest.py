"""Shared test helpers. No test in the default run touches the network."""

from unittest.mock import Mock

import pytest
import requests


def make_response(content: bytes = b"", status: int = 200, text=None):
    """Minimal stand-in for requests.Response."""
    response = Mock()
    response.status_code = status
    response.content = content
    response.text = text if text is not None else content.decode("utf-8", "replace")

    def raise_for_status():
        if status >= 400:
            raise requests.HTTPError(f"{status} error")

    response.raise_for_status = raise_for_status
    return response


class Router:
    """Routes ``Session.get`` calls by exact URL; unknown URLs return 404."""

    def __init__(self, routes=None):
        self.routes = dict(routes or {})
        self.calls = []

    def __call__(self, url, *args, **kwargs):
        self.calls.append(url)
        body = self.routes.get(url)
        if body is None:
            return make_response(b"not found", status=404)
        if isinstance(body, int):
            return make_response(b"", status=body)
        if isinstance(body, str):
            body = body.encode("utf-8")
        return make_response(body)


@pytest.fixture
def router_factory():
    return Router
