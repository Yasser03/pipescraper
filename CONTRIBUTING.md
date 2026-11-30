# Contributing to pipescraper

Thanks for considering a contribution. This guide covers setup, the checks CI runs, and how to get a change merged.

## Quick start

```bash
git clone https://github.com/Yasser03/pipescraper.git
cd pipescraper
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
pytest
```

Python 3.10 or newer is required. The test suite runs offline and takes a few seconds.

## Checks

CI runs these on every pull request. Run them locally first:

```bash
black --check pipescraper tests     # formatting; `black pipescraper tests` to fix
flake8 pipescraper tests            # style (advisory); errors F/E9 fail CI
mypy pipescraper                    # type checking; must pass
pytest                              # tests on your Python version
```

Test selection:

```bash
pytest tests/test_core.py                       # one module
pytest -k robots                                # by name
pytest -m "not network"                         # skip live-network tests, if any are added
pytest --cov=pipescraper --cov-report=term-missing
```

## Project layout

```
pipescraper/   the package (see docs/ARCHITECTURE.md)
tests/         offline unit tests; conftest.py has a URL-routing fake for requests
examples/      runnable scripts and notebooks
docs/          reference, guides and the project review
```

## Writing tests

- No test should touch the real network. Use `router_factory` from `tests/conftest.py`, or `unittest.mock.patch`, to fake `requests.Session.get`.
- Put a regression test next to every bug fix. Name it after the behaviour, for example `test_extract_batch_skips_failing_urls_by_default`.
- Parsing logic belongs in pure functions (see `discovery.py` and `structured.py`) so it can be tested with inline HTML or XML.
- Mark tests that really contact the internet with `@pytest.mark.network`.

## Style

- Black formatting, 88 columns.
- Type hints on public functions. `mypy pipescraper` must stay clean.
- Google-style docstrings with `Args:` and `Returns:` sections.
- Keep public names stable. If you must rename or remove one, add a deprecation note in `CHANGELOG.md`.

## Adding a pipe verb

1. Subclass `PipeBase` in `pipescraper/pipes.py` and implement `_execute(self, data)`.
2. Keep the constructor arguments keyword-only where they are optional.
3. Export it from `pipescraper/__init__.py` and add it to `__all__`.
4. Add a test to `tests/test_pipescraper.py` (or a new `tests/test_<topic>.py`) covering both `verb._execute(x)` and `x >> verb`.
5. Document it in `docs/API_REFERENCE.md` and, if it is user-facing, in the README verb table.

## Commits and branches

- Branch from `main`: `feature/<short-name>` or `fix/<short-name>`.
- Write commit messages in the imperative mood, with a subject under 72 characters, for example `Fix UnboundLocalError in GoogleNewsFetcher`.
- Keep pull requests focused. A refactor and a feature should be two pull requests.

## Pull requests

Open a pull request using the template. Before requesting review, make sure:

- [ ] `pytest`, `black --check`, `flake8` and `mypy` pass locally.
- [ ] New behaviour has tests, and bug fixes have a regression test.
- [ ] Docs and `CHANGELOG.md` (under *Unreleased*) are updated where relevant.
- [ ] No secrets, personal data or live-site fixtures are committed.

## Reporting bugs and requesting features

Use the issue forms. For bugs, include the pipescraper version, your Python version, the URL pattern (not necessarily the full URL), and a minimal snippet. Network-dependent bugs are much easier to diagnose with `print_url=True` output.

Security vulnerabilities should **not** be reported in public issues. See [SECURITY.md](SECURITY.md).

## Responsible scraping

Contributions that change how pipescraper fetches pages should keep robots.txt compliance on by default and should not add features whose main purpose is to bypass access controls.

## License

By contributing you agree that your contributions are licensed under the MIT License in [LICENSE](LICENSE).
