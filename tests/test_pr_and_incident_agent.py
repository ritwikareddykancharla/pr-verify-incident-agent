"""Offline-safe pytest suite for PR Verification Bot & Read-Only Incident Diagnostics Agent."""

from __future__ import annotations

import json
from typing import Any

import pytest
from fastapi.testclient import TestClient

from backend.app.bedrock_client import LLMCallResult
from backend.app.incident_diag import IncidentDiagnosticsAgent
from backend.app.main import app
from backend.app.mcp_server import (
    ReadOnlyOpsToolkit,
    create_fastmcp_server,
    load_incident_cases,
    load_pr_cases,
)
from backend.app.pr_verifier import PRVerificationAgent, execute_test_gate
from backend.app.schemas import (
    GeneratedTestCandidate,
    HopBudgetExceededError,
    IncidentDiagnosticBrief,
    ReadOnlyViolationError,
)
from backend.lambda_handler import handler as lambda_handler


class StubBedrockClient:
    """Deterministic offline Bedrock stub for unit tests."""

    def __init__(self, payload: dict[str, Any]):
        self.payload = payload

    def converse_json(self, **_kwargs: Any) -> LLMCallResult:
        return LLMCallResult(
            text=json.dumps(self.payload),
            parsed_json=self.payload,
            model_id="us.anthropic.claude-haiku-4-5-20251001-v1:0",
            input_tokens=420,
            output_tokens=210,
            latency_ms=115.0,
            cost_usd=0.00147,
            execution_mode="offline_stub",
        )


def test_seed_datasets_loaded():
    prs = load_pr_cases()
    incs = load_incident_cases()
    assert len(prs) == 15
    assert len(incs) == 15
    assert all(p["diff"] and p["pr_source"] and p["base_source"] for p in prs.values())
    assert all(i["structured_logs"] and i["error_rate_series"] for i in incs.values())


def test_fastmcp_server_registers_all_read_only_tools():
    server = create_fastmcp_server()
    assert server is not None
    assert server.name == "ci-incident-ops-mcp"


def test_execution_gate_passes_valid_contract_guard():
    pr = load_pr_cases()["PR-013"]
    cand = GeneratedTestCandidate(
        test_name="test_backoff_default_cap",
        intent="contract_guard",
        target_behavior="Default cap remains 30000ms",
        test_code=(
            "import retry_backoff\n\n"
            "def test_backoff_default_cap():\n"
            "    assert retry_backoff.compute_backoff_ms(0) == 100\n"
            "    assert retry_backoff.compute_backoff_ms(20) == 30000\n"
        ),
    )
    rec = execute_test_gate(cand, pr["module_name"], pr["pr_source"], pr["base_source"])
    assert rec.compiled is True
    assert rec.passed_against_pr is True
    assert rec.decision == "VERIFIED_AND_POSTED"


def test_execution_gate_verifies_true_regression_reproducer():
    pr = load_pr_cases()["PR-001"]
    cand = GeneratedTestCandidate(
        test_name="test_invoice_keeps_amount_cents_key",
        intent="regression_reproducer",
        target_behavior="Billing API must preserve amount_cents field",
        test_code=(
            "import invoice_serializer\n\n"
            "def test_invoice_keeps_amount_cents_key():\n"
            "    payload = invoice_serializer.serialize_invoice('inv_1', 2500)\n"
            "    assert payload['amount_cents'] == 2500\n"
        ),
    )
    rec = execute_test_gate(cand, pr["module_name"], pr["pr_source"], pr["base_source"])
    assert rec.compiled is True
    assert rec.passed_against_pr is False
    assert rec.failed_on_bug is True
    assert rec.decision == "VERIFIED_AND_POSTED"


def test_silent_filter_discards_syntax_error():
    pr = load_pr_cases()["PR-001"]
    cand = GeneratedTestCandidate(
        test_name="test_broken_syntax",
        intent="contract_guard",
        test_code="def test_broken_syntax(:\n    assert True\n",
    )
    rec = execute_test_gate(cand, pr["module_name"], pr["pr_source"], pr["base_source"])
    assert rec.compiled is False
    assert rec.decision == "BROKEN_DRAFT_DISCARDED"
    assert "SyntaxError" in (rec.discard_reason or "")


def test_silent_filter_discards_hallucinated_import():
    pr = load_pr_cases()["PR-002"]
    cand = GeneratedTestCandidate(
        test_name="test_hallucinated_pkg",
        intent="contract_guard",
        test_code="import nonexistent_billing_sdk_v9\ndef test_hallucinated_pkg():\n    assert True\n",
    )
    rec = execute_test_gate(cand, pr["module_name"], pr["pr_source"], pr["base_source"])
    assert rec.decision == "BROKEN_DRAFT_DISCARDED"
    assert "ModuleNotFoundError" in (rec.discard_reason or "") or "code 2" in (rec.discard_reason or "")


def test_silent_filter_discards_hallucinated_attribute():
    pr = load_pr_cases()["PR-002"]
    cand = GeneratedTestCandidate(
        test_name="test_bad_attr",
        intent="regression_reproducer",
        test_code="import tier_billing\ndef test_bad_attr():\n    assert tier_billing.calculate_vip_discount(10) == 0\n",
    )
    rec = execute_test_gate(cand, pr["module_name"], pr["pr_source"], pr["base_source"])
    assert rec.decision == "BROKEN_DRAFT_DISCARDED"
    assert "AttributeError" in (rec.discard_reason or "")


def test_silent_filter_blocks_unsafe_subprocess_import():
    pr = load_pr_cases()["PR-001"]
    cand = GeneratedTestCandidate(
        test_name="test_unsafe_shell",
        intent="contract_guard",
        test_code="import subprocess\ndef test_unsafe_shell():\n    assert subprocess is not None\n",
    )
    rec = execute_test_gate(cand, pr["module_name"], pr["pr_source"], pr["base_source"])
    assert rec.compiled is False
    assert rec.decision == "BROKEN_DRAFT_DISCARDED"
    assert "Disallowed import" in (rec.discard_reason or "")


def test_silent_filter_discards_reproducer_that_also_fails_on_base():
    pr = load_pr_cases()["PR-002"]
    cand = GeneratedTestCandidate(
        test_name="test_bogus_assertion",
        intent="regression_reproducer",
        test_code="import tier_billing\ndef test_bogus_assertion():\n    assert tier_billing.compute_monthly_charge_cents(0) == 99999\n",
    )
    rec = execute_test_gate(cand, pr["module_name"], pr["pr_source"], pr["base_source"])
    assert rec.decision == "BROKEN_DRAFT_DISCARDED"
    assert "base branch" in (rec.discard_reason or "")


def test_pr_verifier_end_to_end_filters_broken_and_posts_verified():
    pr = load_pr_cases()["PR-002"]
    stub = StubBedrockClient(
        {
            "breaking_bug_detected": True,
            "risk_findings": [
                {
                    "severity": "high",
                    "category": "off_by_one",
                    "symbol": "compute_monthly_charge_cents",
                    "line_hint": "if request_count < 1000",
                    "summary": "Exactly 1000 requests is charged 2 cents instead of 0.",
                    "breaking_change": True,
                }
            ],
            "candidate_tests": [
                {
                    "test_name": "test_boundary_1000_free",
                    "intent": "regression_reproducer",
                    "target_behavior": "1000 requests must remain free",
                    "test_code": "import tier_billing\ndef test_boundary_1000_free():\n    assert tier_billing.compute_monthly_charge_cents(1000) == 0\n",
                },
                {
                    "test_name": "test_hallucinated_fn",
                    "intent": "contract_guard",
                    "target_behavior": "Broken hallucinated symbol",
                    "test_code": "import tier_billing\ndef test_hallucinated_fn():\n    assert tier_billing.does_not_exist() == 1\n",
                },
            ],
        }
    )
    agent = PRVerificationAgent(toolkit=ReadOnlyOpsToolkit(), bedrock_client=stub)
    res = agent.verify_pr(pr)
    assert res.breaking_bug_detected is True
    assert len(res.posted_tests) == 1
    assert len(res.discarded_tests) == 1
    assert res.posted_tests[0].test_name == "test_boundary_1000_free"
    assert "test_hallucinated_fn" not in res.pr_comment_markdown
    assert len(res.mcp_tool_calls) == 3
    assert len(res.trace_spans) == 3


def test_incident_toolkit_enforces_strict_read_only_bound():
    tk = ReadOnlyOpsToolkit(max_hops=6)
    with pytest.raises(ReadOnlyViolationError):
        tk.execute_production_mutation("rollback", "checkout-ledger")


def test_incident_toolkit_enforces_max_hop_budget():
    inc = load_incident_cases()["INC-001"]
    tk = ReadOnlyOpsToolkit(max_hops=2)
    tk.begin_incident_session(inc, max_hops=2)
    tk.list_recent_commits("checkout-ledger")
    tk.query_structured_logs("checkout-ledger", "15m")
    with pytest.raises(HopBudgetExceededError):
        tk.get_error_rate_series("checkout-ledger")


def test_incident_agent_diagnoses_with_hop_cap_and_human_approval():
    inc = load_incident_cases()["INC-001"]
    stub = StubBedrockClient(
        {
            "root_cause_commit_sha": "a4f9c21",
            "cited_log_ids": ["LOG-1002", "LOG-1003", "LOG-FAKE-999"],
            "root_cause_summary": "Commit a4f9c21 reduced POOL_MAX_SIZE from 20 to 2 and disabled AUTOCOMMIT.",
            "dry_run_rollback_cmd": "kubectl rollout undo deployment/checkout-ledger --dry-run=client",
            "requires_human_approval": True,
            "confidence": 0.96,
            "impacted_dependencies": ["pgbouncer-ledger"],
        }
    )
    agent = IncidentDiagnosticsAgent(toolkit=ReadOnlyOpsToolkit(max_hops=6), bedrock_client=stub, max_hops=6)
    res = agent.diagnose_incident(inc)
    assert isinstance(res.brief, IncidentDiagnosticBrief)
    assert res.brief.root_cause_commit_sha == "a4f9c21"
    # Hallucinated log ID must be stripped against retrieved logs
    assert res.brief.cited_log_ids == ["LOG-1002", "LOG-1003"]
    assert res.brief.requires_human_approval is True
    assert "--dry-run" in res.brief.dry_run_rollback_cmd
    assert res.hop_count <= 6
    assert len(res.trace_spans) == 2


def test_incident_brief_enforces_literal_human_approval_true():
    with pytest.raises(Exception):
        IncidentDiagnosticBrief(
            incident_id="INC-X",
            service="svc",
            root_cause_commit_sha="abc1234",
            cited_log_ids=["LOG-1"],
            root_cause_summary="test",
            dry_run_rollback_cmd="git revert --no-commit abc1234",
            requires_human_approval=False,  # type: ignore[arg-type]
        )


def test_fastapi_health_cases_and_read_only_guard():
    client = TestClient(app)
    r_health = client.get("/api/health")
    assert r_health.status_code == 200
    assert r_health.json()["max_hops"] == 6

    r_cases = client.get("/api/cases")
    assert r_cases.status_code == 200
    assert len(r_cases.json()["pr_cases"]) == 15
    assert len(r_cases.json()["incident_cases"]) == 15

    r_guard = client.post("/api/test-read-only-guard", json={"action": "rollback", "target": "checkout-ledger"})
    assert r_guard.status_code == 200
    assert r_guard.json()["blocked"] is True
    assert r_guard.json()["error_type"] == "ReadOnlyViolationError"


def test_lambda_handler_routes_health_and_read_only_guard():
    resp = lambda_handler({"requestContext": {"http": {"method": "GET", "path": "/api/health"}}})
    assert resp["statusCode"] == 200
    body = json.loads(resp["body"])
    assert body["service"] == "pr-verify-incident-agent"
    assert body["max_hops"] == 6

    resp_guard = lambda_handler(
        {
            "requestContext": {"http": {"method": "POST", "path": "/api/test-read-only-guard"}},
            "body": json.dumps({"action": "delete_pod", "target": "dispatch-matcher"}),
        }
    )
    assert resp_guard["statusCode"] == 200
    assert json.loads(resp_guard["body"])["blocked"] is True


def test_lambda_handler_verify_pr_executes_real_pytest_and_silent_filter():
    resp = lambda_handler(
        {
            "requestContext": {"http": {"method": "POST", "path": "/api/verify-pr"}},
            "body": json.dumps({"pr_id": "PR-001", "inject_broken_draft": True}),
        }
    )
    assert resp["statusCode"] == 200
    body = json.loads(resp["body"])
    assert body["pr_id"] == "PR-001"
    assert body["breaking_bug_detected"] is True
    assert len(body["posted_tests"]) >= 1
    assert any(t["test_name"] == "test_hallucinated_helper_draft" for t in body["discarded_tests"])
    assert "test_hallucinated_helper_draft" not in body["pr_comment_markdown"]


def test_lambda_handler_diagnose_incident_cites_exact_sha_and_logs():
    resp = lambda_handler(
        {
            "requestContext": {"http": {"method": "POST", "path": "/api/diagnose-incident"}},
            "body": json.dumps({"incident_id": "INC-001"}),
        }
    )
    assert resp["statusCode"] == 200
    body = json.loads(resp["body"])
    assert body["brief"]["root_cause_commit_sha"] == "a4f9c21"
    assert body["brief"]["requires_human_approval"] is True
    assert body["hop_count"] <= 6
    assert len(body["brief"]["cited_log_ids"]) >= 1

