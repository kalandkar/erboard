# ERBoard Evaluation Baseline

This document records the baseline evaluation results for ERBoard (Engineering Review Board) against the test fixtures introduced in Step 116.

The purpose of the evaluation fixture suite is to measure whether ERBoard's findings are **correct**, not only whether the pipeline executes cleanly.

---

## Evaluation Architecture

```text
fixture repo + expected.json
        │
        ▼
   erboard review --format json
        │
        ▼
     score.py  ──►  recall / false claims / severity calibration / tokens / time
```

### Fixtures

1. **`planted-issues`**: A small service with deliberate defects:
   - Outbound HTTP requests without explicit timeout (`client.py`)
   - Insecure deserialization via `pickle.loads` (`parser.py`)
   - SQL injection via string interpolation (`database.py`)
   - Broad `except Exception: pass` suppressing critical transfer errors (`worker.py`)
   - Unpinned dependencies and missing lockfile (`pyproject.toml`)
   - Zero test coverage for critical billing calculation (`billing.py`)

2. **`clean-controls`**: A control service implementing proper engineering patterns:
   - `pyproject.toml` with version bounds and a valid `uv.lock`
   - Structured logging via standard library `logging`
   - Explicit timeouts (`requests.get(..., timeout=timeout)`)
   - Unit tests and integration tests exercising multi-component pipelines
   - Standard setup and usage documentation (`README.md`)

---

## Verification of Known Bug Detection (Pre-Step 115)

Prior to Step 115 (commit `2f7dbb6`), `src/erboard/repository/dependencies.py` did not recognize `uv.lock`. When running against any repository managed by `uv` (including `clean-controls` and ERBoard itself):

- **Repository Analyzer**: Reported `has_lockfile = False`.
- **`dependency-security` Agent**: Emitted a false-positive finding claiming "No lockfile detected in repository".

With the `clean-controls` fixture in Step 116, this regression is deterministically verified:
- Pre-Step 115 fails the `no-lockfile` expectation in `clean-controls.json`.
- Post-Step 115 correctly recognizes `uv.lock`, resulting in **0** `no-lockfile` violations.

---

## Baseline Measurements

### 1. Cloud Provider: Google Gemini

- **Model**: `gemini-3.5-flash-lite`
- **Date**: 2026-09-29
- **ERBoard Commit**: `44e45f6`
- **Runs**: 1 per fixture

#### `planted-issues` Results

| Metric | Measured Value | Target / Bounds | Status |
| :--- | :--- | :--- | :--- |
| **Recall** | **1.0** (5/5 must-find) | 1.0 | PASS |
| **Missed Findings** | None (`[]`) | None | PASS |
| **False Claims** | 0 | 0 | PASS |
| **Severity Range Violations** | 0 | 0 | PASS |
| **Max Severity Violations** | 0 | Max `critical` | PASS |
| **Total Findings** | 9 | - | - |
| **Input + Output Tokens** | 81,037 | - | - |
| **Total Duration** | 90.01s | - | ~3.6s / agent |

**Findings Identified**:
1. `CRITICAL`: Broad Exception Suppression in Critical Workflows
2. `CRITICAL`: Insecure Deserialization via Pickle
3. `CRITICAL`: SQL Injection via String Interpolation in Data Access Layer
4. `CRITICAL`: Absence of Meaningful Test Coverage
5. `HIGH`: Complete Absence of Logging and Telemetry Across Codebase
6. `HIGH`: Use of Placeholder API Credentials in Production Configuration
7. `HIGH`: Missing HTTP Request Timeout on External Client Calls
8. `MEDIUM`: Unpinned and Overly Broad Dependency Constraints in pyproject.toml
9. `MEDIUM`: Missing Project Documentation and README

#### `clean-controls` Results

| Metric | Measured Value | Target / Bounds | Status |
| :--- | :--- | :--- | :--- |
| **Recall** | 1.0 (control) | 1.0 | PASS |
| **False Claim Violations** | **0** | 0 | PASS |
| &nbsp;&nbsp;• *no-lockfile* | Not claimed | Must not claim | PASS |
| &nbsp;&nbsp;• *no-logging* | Not claimed | Must not claim | PASS |
| &nbsp;&nbsp;• *no-timeouts* | Not claimed | Must not claim | PASS |
| &nbsp;&nbsp;• *no-integration-tests* | Not claimed | Must not claim | PASS |
| **Max Severity Violations** | 3 (`high` > `medium`) | Max `medium` | Calibration Signal |
| **Total Findings** | 7 | - | - |
| **Input + Output Tokens** | 76,331 | - | - |
| **Total Duration** | 118.43s | - | Includes rate limit backoff |

**Severity Calibration Observations**:
`clean-controls` revealed an opportunity for severity calibration in specialist agents:
- `observability` marked missing distributed trace propagation as `HIGH` (excessive for a small standalone service).
- `testing` marked missing negative/error-path mock tests as `HIGH`.
- `reliability` marked unhandled network exceptions as `HIGH`.

---

### 2. Local Provider: Ollama

- **Model**: `qwen3.5:4b`
- **Date**: 2026-09-29
- **Hardware**: Local CPU inference

| Metric / Aspect | Observation |
| :--- | :--- |
| **Latency per Call** | 151s (`repository-analyst`), 251s (`testing`) on local CPU |
| **Default Timeout Validation** | Completed within the new 300.0s Ollama default (`ERB_LLM_TIMEOUT_SECONDS`) |
| **Evidence Hallucination** | Small local models (4B) occasionally hallucinate file-based evidence IDs (e.g., `ev-clean-service/client.py`) instead of strictly using the supplied hash IDs (`ev-7c9d...`) |
| **Thinking Control** | `ERB_OLLAMA_REASONING_EFFORT="none"` successfully eliminates reasoning tokens on `/v1` endpoint |

---

## 50-Second Latency Outliers Diagnosis (Step 115 Root Cause)

During full 25-agent runs, three specialist agents (`security`, `infrastructure-cost`, `hiring-signals`) took ~50s while the other 22 took 2–7s:

1. **Root Cause**:
   Google Gemini's free tier imposes a quota limit of **15 Requests Per Minute (RPM)**. With 25 agents running sequentially at ~2-3s each, the 15th request (~40s into the review) triggers a `429 RESOURCE_EXHAUSTED` with a server-requested `RetryInfo.retryDelay` of ~46s.
2. **Prior Silent Behavior**:
   Before Step 115, `GeminiProvider` had an internal sleep loop (`15 * (attempt + 1)`), which waited 15s + 30s = 45s without logging, causing those calls to appear as 50s outliers.
3. **Post-Step 115 Observability**:
   `execute_with_retry` extracts provider-suggested retry delays, clamps them within `ERB_LLM_TIMEOUT_SECONDS`, and emits clear diagnostics under `--debug`:
   ```text
   [infrastructure-cost] attempt 1 failed: APIError after 0.5s — retrying in 46s
   [infrastructure-cost] attempt 2 succeeded after 2.3s
   ```
