"""AWS Lambda Function URL entrypoint for CloudFront `/api/*`.

Runs BOTH Workflow 1 (real subprocess `pytest` Execution Gate for PR Verification)
and Workflow 2 (read-only hop-capped FastMCP Incident Diagnostics Agent).
Protected by the attached `portfolio-bedrock-rate-limiter:2` Lambda Layer for live
AWS Bedrock calls while replaying authentic recorded live Claude Haiku 4.5 traces
for the 30 benchmark cases so public CloudFront traffic stays fast and budget-safe.
"""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path
from typing import Any

from backend.app.bedrock_client import BedrockClient, CLAUDE_HAIKU_MODEL_ID, RecordedBedrockClient
from backend.app.incident_diag import IncidentDiagnosticsAgent
from backend.app.mcp_server import ReadOnlyOpsToolkit, load_incident_cases, load_pr_cases
from backend.app.pr_verifier import PRVerificationAgent
from backend.app.schemas import ReadOnlyViolationError

REPO_ROOT = Path(__file__).resolve().parents[1]
BENCHMARK_PATH = REPO_ROOT / "benchmarks" / "results.json"

_USE_LIVE = os.getenv("USE_LIVE_BEDROCK", "0") == "1"
_CLIENT: BedrockClient = (
    BedrockClient() if _USE_LIVE else RecordedBedrockClient(allow_live_fallback=True)
)
_TOOLKIT = ReadOnlyOpsToolkit(max_hops=6)
_PR_AGENT = PRVerificationAgent(toolkit=_TOOLKIT, bedrock_client=_CLIENT)
_INC_AGENT = IncidentDiagnosticsAgent(toolkit=_TOOLKIT, bedrock_client=_CLIENT, max_hops=6)
_PR_CASES = load_pr_cases()
_INCIDENT_CASES = load_incident_cases()


def _json_response(status: int, payload: Any) -> dict[str, Any]:
    return {
        "statusCode": status,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Headers": "Content-Type,Authorization",
            "Access-Control-Allow-Methods": "GET,POST,OPTIONS",
            "Cache-Control": "no-store",
        },
        "body": json.dumps(payload),
    }


def _parse_body(event: dict[str, Any]) -> dict[str, Any]:
    raw = event.get("body") or ""
    if event.get("isBase64Encoded") and raw:
        raw = base64.b64decode(raw).decode("utf-8")
    if not raw:
        return {}
    if isinstance(raw, dict):
        return raw
    return json.loads(raw)


def handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    http_ctx = event.get("requestContext", {}).get("http", {})
    method = (http_ctx.get("method") or event.get("httpMethod") or "GET").upper()
    path = (
        http_ctx.get("path")
        or event.get("rawPath")
        or event.get("path")
        or "/api/health"
    ).rstrip("/")

    if method == "OPTIONS":
        return _json_response(200, {"ok": True})

    if path == "/api/health" and method == "GET":
        return _json_response(
            200,
            {
                "status": "ok",
                "service": "pr-verify-incident-agent",
                "version": "1.0.0",
                "runtime": "aws_lambda_function_url",
                "aws_region": os.getenv("AWS_REGION", "us-west-2"),
                "llm_model_id": CLAUDE_HAIKU_MODEL_ID,
                "rate_limiter_enabled": os.getenv("PORTFOLIO_RATE_LIMIT_ENABLED", "0") == "1",
                "max_hops": 6,
                "pr_cases_loaded": len(_PR_CASES),
                "incident_cases_loaded": len(_INCIDENT_CASES),
                "mcp_tools": {
                    "pr_read_only": ["get_pr_diff", "read_changed_file", "list_repo_tests"],
                    "incident_read_only": [
                        "list_recent_commits",
                        "get_commit_diff",
                        "query_structured_logs",
                        "get_error_rate_series",
                        "get_service_dependencies",
                    ],
                    "production_writes": "FORBIDDEN (ReadOnlyViolationError)",
                },
            },
        )

    if path == "/api/benchmark" and method == "GET":
        if not BENCHMARK_PATH.exists():
            return _json_response(404, {"error": "Benchmark results not found"})
        return _json_response(200, json.loads(BENCHMARK_PATH.read_text(encoding="utf-8")))

    if path == "/api/cases" and method == "GET":
        prs = [
            {
                "pr_id": p["pr_id"],
                "title": p["title"],
                "file_path": p["file_path"],
                "bug_category": p["bug_category"],
                "has_breaking_bug": p["has_breaking_bug"],
                "diff": p["diff"],
            }
            for p in _PR_CASES.values()
        ]
        incidents = [
            {
                "incident_id": i["incident_id"],
                "service": i["service"],
                "severity": i["severity"],
                "alert_title": i["alert_title"],
                "alert_summary": i["alert_summary"],
                "failure_class": i["failure_class"],
            }
            for i in _INCIDENT_CASES.values()
        ]
        return _json_response(200, {"pr_cases": prs, "incident_cases": incidents})

    if path == "/api/verify-pr" and method == "POST":
        try:
            body = _parse_body(event)
            pr_id = body.get("pr_id")
            if pr_id and pr_id in _PR_CASES:
                payload = dict(_PR_CASES[pr_id])
            elif body.get("diff") and body.get("pr_source"):
                payload = {
                    "pr_id": pr_id or "PR-CUSTOM",
                    "title": body.get("title") or "Custom PR verification",
                    "file_path": body.get("file_path") or "custom_module.py",
                    "module_name": body.get("module_name") or "custom_module",
                    "diff": body["diff"],
                    "pr_source": body["pr_source"],
                    "base_source": body.get("base_source"),
                    "existing_tests": [],
                }
            else:
                return _json_response(
                    400,
                    {"error": "Provide pr_id (PR-001..PR-015) or both diff and pr_source."},
                )
            injected = None
            if body.get("inject_broken_draft"):
                injected = [
                    {
                        "test_name": "test_hallucinated_helper_draft",
                        "intent": "contract_guard",
                        "target_behavior": "Simulated LLM hallucination referencing nonexistent symbol",
                        "test_code": f"import {payload['module_name']}\n\ndef test_hallucinated_helper_draft():\n    assert {payload['module_name']}.nonexistent_validator_v9() is True\n",
                    }
                ]
            res = _PR_AGENT.verify_pr(payload, inject_candidates=injected)
            return _json_response(200, res.model_dump())
        except Exception as exc:
            return _json_response(500, {"error": f"PR verification failed: {type(exc).__name__}: {exc}"})

    if path == "/api/diagnose-incident" and method == "POST":
        try:
            body = _parse_body(event)
            inc_id = body.get("incident_id")
            if inc_id and inc_id in _INCIDENT_CASES:
                payload = dict(_INCIDENT_CASES[inc_id])
            elif body.get("service") and (body.get("alert_title") or body.get("alert_summary")):
                svc = str(body["service"])
                payload = {
                    "incident_id": inc_id or "INC-CUSTOM",
                    "service": svc,
                    "severity": body.get("severity", "SEV1"),
                    "alert_title": body.get("alert_title") or f"Elevated 5xx on {svc}",
                    "alert_summary": body.get("alert_summary") or body.get("alert_title") or "",
                    "recent_commits": [],
                    "structured_logs": [
                        {
                            "log_id": "LOG-CUSTOM-01",
                            "ts": "2026-12-06T04:12:01Z",
                            "level": "ERROR",
                            "component": svc,
                            "message": body.get("alert_summary") or body.get("alert_title") or "HTTP 500 error spike",
                        }
                    ],
                    "error_rate_series": [
                        {"t": "-5m", "error_rate_pct": 0.2},
                        {"t": "now", "error_rate_pct": 14.8},
                    ],
                    "dependencies": {"upstream": ["api-gateway"], "downstream": ["postgres-primary"]},
                }
            else:
                return _json_response(
                    400,
                    {"error": "Provide incident_id (INC-001..INC-015) or service + alert_title."},
                )
            res = _INC_AGENT.diagnose_incident(payload)
            return _json_response(200, res.model_dump())
        except Exception as exc:
            return _json_response(
                500, {"error": f"Incident diagnostics failed: {type(exc).__name__}: {exc}"}
            )

    if path == "/api/test-read-only-guard" and method == "POST":
        body = _parse_body(event)
        action = str(body.get("action") or "rollback")
        target = str(body.get("target") or "checkout-api")
        try:
            _TOOLKIT.execute_production_mutation(action=action, target=target)
        except ReadOnlyViolationError as exc:
            return _json_response(
                200,
                {"blocked": True, "error_type": "ReadOnlyViolationError", "message": str(exc)},
            )
        return _json_response(200, {"blocked": False})

    return _json_response(404, {"error": f"Unknown route: {method} {path}"})
