# Security policy

## Supported versions

Security fixes are released for the latest minor version on PyPI.

| Version | Supported |
|---------|-----------|
| 0.3.x   | ✅        |
| < 0.3   | ❌        |

## Reporting a vulnerability

Please **do not** open a public issue for security problems.

Report privately through GitHub's *Security → Report a vulnerability* form on this repository, or email the maintainer at the address in `pyproject.toml`. Include:

- the affected version and Python version,
- steps or a minimal input that reproduces the issue,
- the impact you expect.

You can expect an acknowledgement within 7 days. Confirmed issues will be fixed in a patch release, and you will be credited in the changelog unless you ask otherwise.

## Scope notes

pipescraper fetches pages and parses untrusted HTML, JSON-LD, RSS/Atom and XML sitemaps. Sitemaps are parsed with `defusedxml`, which rejects XML entity declarations. Reports about parsing untrusted input, request handling, or credential exposure in logs are in scope.
