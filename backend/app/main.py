"""FastAPI ASGI service exposing both PR Verification Bot and Incident Diagnostics Agent."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel

from backend.app.bedrock_client import BedrockClient, CLAUDE_HAIKU_MODEL_ID, RecordedBedrockClient
from backend.app.incident_diag import IncidentDiagnosticsAgent
from backend.app.mcp_server import ReadOnlyOpsToolkit, load_incident_cases, load_pr_cases
from backend.app.pr_verifier import PRVerificationAgent
from backend.app.schemas import ReadOnlyViolationError

REPO_ROOT = Path(__file__).resolve().parents[2]
WEB_DIR = REPO_ROOT / "web"
BENCHMARK_PATH = REPO_ROOT / "benchmarks" / "results.json"

_USE_LIVE = os.getenv("USE_LIVE_BEDROCK", "0") == "1"
_CLIENT: BedrockClient = (
    BedrockClient() if _USE_LIVE else RecordedBedrockClient(allow_live_fallback=True)
)
_TOOLKIT = ReadOnlyOpsToolkit()
_PR_AGENT = PRVerificationAgent(toolkit=_TOOLKIT, bedrock_client=_CLIENT)
_INC_AGENT = IncidentDiagnosticsAgent(toolkit=_TOOLKIT, bedrock_client=_CLIENT, max_hops=6)
_PR_CASES = load_pr_cases()
_INCIDENT_CASES = load_incident_cases()

app = FastAPI(
    title="CI/CD PR Verification & Incident Diagnostics Agent",
    version="1.0.0",
    description="Execution-verified PR pytest bot and read-only FastMCP incident diagnostics service.",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class VerifyPRRequest(BaseModel):
    pr_id: Optional[str] = None
    title: Optional[str] = None
    file_path: Optional[str] = "module.py"
    module_name: Optional[str] = "custom_module"
    diff: Optional[str] = None
    pr_source: Optional[str] = None
    base_source: Optional[str] = None
    inject_broken_draft: bool = False


class DiagnoseIncidentRequest(BaseModel):
    incident_id: Optional[str] = None
    service: Optional[str] = None
    alert_title: Optional[str] = None
    alert_summary: Optional[str] = None


class MutationGuardTestRequest(BaseModel):
    action: str = "rollback"
    target: str = "checkout-api"


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "service": "pr-verify-incident-agent",
        "version": "1.0.0",
        "runtime": "fastapi",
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
    }


@app.get("/api/benchmark")
def get_benchmark() -> dict[str, Any]:
    if not BENCHMARK_PATH.exists():
        raise HTTPException(status_code=404, detail="Benchmark results not yet generated")
    return json.loads(BENCHMARK_PATH.read_text(encoding="utf-8"))


@app.get("/api/cases")
def list_cases() -> dict[str, Any]:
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
    return {"pr_cases": prs, "incident_cases": incidents}


@app.post("/api/verify-pr")
def verify_pr(req: VerifyPRRequest) -> dict[str, Any]:
    if req.pr_id and req.pr_id in _PR_CASES:
        payload = dict(_PR_CASES[req.pr_id])
    elif req.diff and req.pr_source:
        payload = {
            "pr_id": req.pr_id or "PR-CUSTOM",
            "title": req.title or "Custom PR verification",
            "file_path": req.file_path or "custom_module.py",
            "module_name": req.module_name or "custom_module",
            "diff": req.diff,
            "pr_source": req.pr_source,
            "base_source": req.base_source,
            "existing_tests": [],
        }
    else:
        raise HTTPException(
            status_code=400,
            detail="Provide a seeded pr_id (PR-001..PR-015) or both diff and pr_source.",
        )

    injected = None
    if req.inject_broken_draft:
        injected = [
            {
                "test_name": "test_hallucinated_helper_draft",
                "intent": "contract_guard",
                "target_behavior": "Simulated LLM hallucination referencing nonexistent symbol",
                "test_code": f"import {payload['module_name']}\n\ndef test_hallucinated_helper_draft():\n    assert {payload['module_name']}.nonexistent_validator_v9() is True\n",
            }
        ]
    res = _PR_AGENT.verify_pr(payload, inject_candidates=injected)
    return res.model_dump()


@app.post("/api/diagnose-incident")
def diagnose_incident(req: DiagnoseIncidentRequest) -> dict[str, Any]:
    if req.incident_id and req.incident_id in _INCIDENT_CASES:
        payload = dict(_INCIDENT_CASES[req.incident_id])
    elif req.service and (req.alert_title or req.alert_summary):
        payload = {
            "incident_id": req.incident_id or "INC-CUSTOM",
            "service": req.service,
            "severity": "SEV1",
            "alert_title": req.alert_title or f"Elevated 5xx on {req.service}",
            "alert_summary": req.alert_summary or req.alert_title or "",
            "recent_commits": [],
            "structured_logs": [
                {
                    "log_id": "LOG-CUSTOM-01",
                    "ts": "2026-12-06T04:12:01Z",
                    "level": "ERROR",
                    "component": req.service,
                    "message": req.alert_summary or req.alert_title or "HTTP 500 error spike",
                }
            ],
            "error_rate_series": [{"t": "-5m", "error_rate_pct": 0.2}, {"t": "now", "error_rate_pct": 14.8}],
            "dependencies": {"upstream": ["api-gateway"], "downstream": ["postgres-primary"]},
        }
    else:
        raise HTTPException(
            status_code=400,
            detail="Provide a seeded incident_id (INC-001..INC-015) or service + alert_title.",
        )
    res = _INC_AGENT.diagnose_incident(payload)
    return res.model_dump()


@app.post("/api/test-read-only-guard")
def test_read_only_guard(req: MutationGuardTestRequest) -> dict[str, Any]:
    try:
        _TOOLKIT.execute_production_mutation(action=req.action, target=req.target)
    except ReadOnlyViolationError as exc:
        return {"blocked": True, "error_type": "ReadOnlyViolationError", "message": str(exc)}
    return {"blocked": False}


@app.get("/")
def serve_index() -> FileResponse:
    return FileResponse(WEB_DIR / "index.html")


@app.get("/{asset_name}")
def serve_web_asset(asset_name: str) -> FileResponse:
    allowed = {
        "architecture.svg",
        "sequence_diagram.svg",
        "architecture.excalidraw",
        "sequence_diagram.excalidraw",
    }
    if asset_name in allowed and (WEB_DIR / asset_name).exists():
        return FileResponse(WEB_DIR / asset_name)
    raise HTTPException(status_code=404, detail="Not found")
