# CI/CD PR Verification & Incident Diagnostics Agent (`pr-verify-incident-agent`)

[![CI — PR Verify & Incident Diagnostics Agent](https://github.com/ritwikareddykancharla/pr-verify-incident-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/ritwikareddykancharla/pr-verify-incident-agent/actions/workflows/ci.yml)

**Live Serverless Demo (AWS CloudFront + S3 OAC + Lambda):** https://dc6lj0vh9indu.cloudfront.net/

Most AI code-review bots flood pull requests with noisy style nitpicks, and incident chatbots guess root causes without checking what actually shipped in the last deploy.

- **Execution-verified PR tests** — Reads the PR diff, target Python module, and existing test layout over read-only MCP tools, then generates structured risk findings and targeted `pytest` candidates with Claude Haiku 4.5. Every candidate test is written to an isolated temporary directory and executed via real subprocess `pytest`. On 15 live PR diffs, **32 of 39 candidates (82.1%)** passed execution verification, **7 of 7 broken drafts (100.0%)** were silently discarded before commenting, and breaking-bug precision hit **85.7%** with **100.0% recall (12/12)**.
- **Read-only incident diagnostics over MCP** — Exposes strictly read-only `FastMCP` tools (`list_recent_commits`, `get_commit_diff`, `query_structured_logs`, `get_error_rate_series`, `get_service_dependencies`) capped at 6 hops per investigation. Across 15 production incidents, Top-1 root-cause commit SHA accuracy rose from **0.0% alert-only baseline** to **100.0% (15/15)** with **100.0% structured log-ID citation accuracy** and **7.50s median triage latency**.
- **Hard operational bounds** — Zero write tools exist on the MCP server. Direct production mutation calls raise `ReadOnlyViolationError`, hop exhaustion raises `HopBudgetExceededError`, every `IncidentDiagnosticBrief` enforces `requires_human_approval=True` with a dry-run rollback command, and every hop emits OpenTelemetry spans.

---

## System Blueprint

![System Blueprint](docs/architecture.svg)

### Execution Gate & Hop-Capped Diagnostics Sequence

![Execution Gate and MCP Sequence](docs/sequence_diagram.svg)

---

## Live 30-Case AWS Bedrock Benchmark

Evaluated **100% live on AWS Bedrock (`us-west-2`)** with Claude Haiku 4.5 across 15 real executable Python PR diffs (12 breaking bugs across schema breaks, off-by-one billing/pagination, null derefs, race conditions, timezone bugs, auth bypasses, and float precision loss + 3 safe refactors) and 15 production incidents (13 deploy-caused across varied commit positions + 2 external non-deploy incidents).

| Workflow | Metric | Baseline / Raw Drafts | Execution-Gated / FastMCP Agent |
| :--- | :--- | :---: | :---: |
| **PR Verification** | Generated Test Compile Rate | 39 / 39 (100.0%) | **100.0% (39 / 39)** |
| **PR Verification** | Execution-Verified & Posted Tests | 7 broken drafts at runtime | **82.1% (32 / 39)** — 8 reproducers + 24 guards |
| **PR Verification** | Broken Drafts Filtered Before Commenting | 7 / 39 unverified | **100.0% filtered (0 / 7 leaked)** |
| **PR Verification** | Breaking-Bug Precision / Recall | — | **85.7% precision / 100.0% recall (12/12)** |
| **Incident Diagnostics** | Top-1 Root-Cause Commit SHA Accuracy | 0.0% (0 / 15 alert-only) | **100.0% (15 / 15)** (+100.0 pp) |
| **Incident Diagnostics** | Structured Log Line ID Citation Hit Rate | 0.0% (no log tool) | **100.0% (15 / 15)** |
| **Operational Bounds** | Autonomous Production Mutations | Unbounded | **0 / 15** (`requires_human_approval=True`) |
| **Operational Bounds** | MCP Hop Cap Compliance | Unbounded | **5.93 avg hops** (max 6 / 6 cap) |
| **Latency & Spend** | Median Latency & Total Live Bedrock Spend | \$0.0275 baseline | **7.50s triage · 8.76s PR · \$0.1620 total** |

> **Methodology Footnote:** All 45 live evaluation requests (15 PR diffs, 15 alert-only incident baselines, and 15 FastMCP deploy-aware incident diagnostics) executed live on AWS Bedrock in `us-west-2` using model ID `us.anthropic.claude-haiku-4-5-20251001-v1:0` (38,599 input tokens, 24,681 output tokens). Raw traces and aggregated metrics are committed in [`benchmarks/live_bedrock_30ops.jsonl`](benchmarks/live_bedrock_30ops.jsonl) and [`benchmarks/results.json`](benchmarks/results.json).

---

## Quick Start

### 1. Local Setup & Offline Pytest Suite
```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r requirements.txt
.venv/bin/pytest -v
```

### 2. Run the FastAPI Workbench Locally
```bash
.venv/bin/uvicorn backend.app.main:app --reload --port 8000
# Open http://localhost:8000/
```

### 3. Run the CLI or FastMCP Server Directly
```bash
# PR verification bot CLI (outputs execution-verified GitHub markdown)
.venv/bin/python -m backend.app.cli verify-pr --pr-id PR-001 --markdown

# Read-only incident diagnostics CLI
.venv/bin/python -m backend.app.cli diagnose --incident-id INC-001

# Standalone FastMCP server
.venv/bin/fastmcp run backend/app/mcp_server.py:mcp
```

### 4. Containerized Local Run
```bash
docker compose up --build
```

### 5. Re-Run the 30-Case Live AWS Bedrock Benchmark
```bash
eval "$(aws configure export-credentials --profile portfolio --format env)"
export AWS_REGION=us-west-2
.venv/bin/python benchmarks/run_benchmark.py --live --max-workers 2
```

---

## Repository Structure

```text
pr-verify-incident-agent/
├── .github/workflows/
│   ├── ci.yml                     # Offline pytest + benchmark invariant verification
│   └── pr-bot.yml                 # Execution-gated GitHub PR test bot workflow
├── backend/
│   ├── app/
│   │   ├── bedrock_client.py      # AWS Bedrock Claude Haiku 4.5 client + tenacity backoff
│   │   ├── cli.py                 # CLI for PR verification & incident diagnostics
│   │   ├── incident_diag.py       # Hop-capped read-only FastMCP incident agent
│   │   ├── main.py                # FastAPI ASGI endpoints + static UI serving
│   │   ├── mcp_server.py          # Read-only FastMCP("ci-incident-ops-mcp") server
│   │   ├── pr_verifier.py         # PR diff analyzer + real subprocess pytest execution gate
│   │   ├── schemas.py             # Pydantic v2 contracts & bound exceptions
│   │   └── telemetry.py           # OpenTelemetry span collector
│   └── lambda_handler.py          # AWS Lambda Function URL entrypoint for /api/*
├── benchmarks/
│   ├── live_bedrock_30ops.jsonl   # Raw live AWS Bedrock traces across all 30 cases
│   ├── results.json               # Aggregated benchmark metrics
│   └── run_benchmark.py           # 30-case live Bedrock evaluation harness
├── data/
│   ├── pr_cases_15.json           # 15 executable Python PR diffs (base + PR source)
│   └── incident_cases_15.json     # 15 production incidents with commits, diffs, and logs
├── docs/
│   ├── architecture.excalidraw & architecture.svg
│   └── sequence_diagram.excalidraw & sequence_diagram.svg
├── scripts/
│   ├── deploy_cloudfront.sh       # S3 OAC + CloudFront + Lambda + rate-limiter layer
│   ├── generate_excalidraw.py     # Excalidraw SVG/JSON generator
│   └── generate_seed_cases.py     # Deterministic 30-case dataset builder
└── tests/
    └── test_pr_and_incident_agent.py  # 18 offline-safe pytest tests
├── Dockerfile
├── docker-compose.yml
└── web/index.html                 # Charcoal/Cyan DevOps Engineering Blueprint workbench
```
