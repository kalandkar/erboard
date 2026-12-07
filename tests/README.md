# ERBoard (Engineering Review Board) Test Architecture

This document describes the three-tier automated test suite for Engineering Review Board (`erboard`), covering unit tests, black-box HTTP wire integration tests, review pipeline end-to-end integration tests, dashboard server API tests, and Playwright browser tests.

---

## Test Suite Tiers

| Tier | Directory | Scope & Behavior | Dependencies |
| :--- | :--- | :--- | :--- |
| **Tier 1: Unit Tests** | `tests/test_*.py`, `tests/llm/`, `tests/agents/`, `tests/review/`, `tests/reporting/` | Isolated functional testing of parsers, models, policies, agents, formats, and heuristics. | Fast, in-memory, mock-heavy. |
| **Tier 2: Integration Tests** | `tests/integration/` | Real HTTP transport via `FakeLLMServer` (`127.0.0.1:0`), retry/fallback mechanics, format healing, dashboard server REST API, and full review pipeline without internal patching. | Ephemeral loopback HTTP server. |
| **Tier 3: End-to-End (E2E) Tests** | `tests/e2e/` | Full black-box CLI subprocess execution (`erboard`), exit codes, SIGINT handling, packaging/wheel installation, and Playwright Chromium headless UI validation. | Subprocess execution & Playwright Chromium (`e2e_browser`). |

*Optional Tier: Live LLM Evaluation (`tests/e2e/test_live_eval.py`) verifies real LLM output quality against planted-issue fixtures when credentials (`ERB_GEMINI_API_KEY` or `ERB_OPENROUTER_API_KEY`) are present.*

---

## Pytest Markers

The test suite uses custom pytest markers registered in `pyproject.toml`:

- `integration`: Wire-level and cross-module integration tests using ephemeral loopback servers.
- `e2e`: Black-box CLI subprocess runs, full pipelines, and packaging tests.
- `e2e_browser`: Headless Chromium UI tests driving the HTML dashboard via Playwright.
- `live_llm`: Quality evaluations querying live commercial/local LLMs (skipped by default in offline CI).

---

## Exact Commands

### 1. Run Unit Tests Only
```bash
uv run pytest -q -p no:randomly --ignore=tests/integration --ignore=tests/e2e
```

### 2. Run Integration Tests
```bash
uv run pytest tests/integration -v
```

### 3. Run E2E Tests (CLI Subprocess & Installation)
```bash
uv run pytest tests/e2e -m "not e2e_browser and not live_llm" -v
```

### 4. Run Browser Tests (Playwright Chromium)
Requires a one-time Playwright browser setup (`uv run playwright install --with-deps chromium`, or `uv run playwright install chromium`):
```bash
uv run pytest tests/e2e/test_dashboard_browser.py -m e2e_browser -v
```

### 5. Run Combined Integration + E2E Suite in Parallel
Requires the one-time Playwright Chromium prerequisite (`uv run playwright install --with-deps chromium`, or `uv run playwright install chromium`):
```bash
uv run pytest -m "(integration or e2e) and not live_llm" -n auto
```

### 6. Run Complete Test Suite (All Offline Tests)
```bash
uv run pytest -p no:randomly -m "not live_llm"
```

### 7. Run Live LLM Evaluation (Optional, Requires Credentials)
```bash
uv run pytest tests/e2e/test_live_eval.py -m live_llm -v
```
