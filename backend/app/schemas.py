"""Pydantic v2 contracts and hard operational-bound exceptions."""

from __future__ import annotations

from typing import Any, Literal, Optional
from pydantic import BaseModel, Field


class ReadOnlyViolationError(PermissionError):
    """Raised whenever any caller attempts a mutating production operation."""


class HopBudgetExceededError(RuntimeError):
    """Raised when an incident investigation exceeds its capped MCP hop budget."""


class PRRiskFinding(BaseModel):
    severity: Literal["critical", "high", "medium", "low"] = "high"
    category: str = Field(..., description="Risk class, e.g. schema_break, off_by_one, null_deref, race_condition, timezone")
    symbol: str = Field(..., description="Affected function, method, or schema field")
    line_hint: str = Field(default="", description="Diff hunk or approximate line reference")
    summary: str = Field(..., description="Concrete engineering explanation of the failure mode")
    breaking_change: bool = Field(default=True, description="True if public contract or correctness regresses")


class GeneratedTestCandidate(BaseModel):
    test_name: str
    test_code: str
    target_behavior: str = ""
    intent: Literal["regression_reproducer", "contract_guard"] = "contract_guard"


class TestExecutionRecord(BaseModel):
    test_name: str
    intent: Literal["regression_reproducer", "contract_guard"] = "contract_guard"
    target_behavior: str = ""
    test_code: str
    compiled: bool
    passed_against_pr: bool
    failed_on_bug: bool = False
    exit_code: int
    duration_ms: float
    stdout: str = ""
    stderr: str = ""
    decision: Literal["VERIFIED_AND_POSTED", "BROKEN_DRAFT_DISCARDED"]
    discard_reason: Optional[str] = None


class PRVerificationResult(BaseModel):
    pr_id: str
    title: str
    file_path: str
    risk_findings: list[PRRiskFinding] = Field(default_factory=list)
    breaking_bug_detected: bool = False
    generated_candidates_count: int = 0
    posted_tests: list[TestExecutionRecord] = Field(default_factory=list)
    discarded_tests: list[TestExecutionRecord] = Field(default_factory=list)
    pr_comment_markdown: str = ""
    mcp_tool_calls: list[dict[str, Any]] = Field(default_factory=list)
    trace_spans: list[dict[str, Any]] = Field(default_factory=list)
    latency_ms: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    execution_mode: str = "live_aws_bedrock"
    model_id: str = "us.anthropic.claude-haiku-4-5-20251001-v1:0"


class IncidentDiagnosticBrief(BaseModel):
    incident_id: str
    service: str
    root_cause_commit_sha: str = Field(
        ..., description="Exact short commit SHA identified as root cause, or 'none' if non-deploy."
    )
    cited_log_ids: list[str] = Field(
        default_factory=list,
        description="Structured log line IDs retrieved via query_structured_logs.",
    )
    root_cause_summary: str
    dry_run_rollback_cmd: str = Field(
        ..., description="Explicit dry-run rollback or mitigation command for operator review."
    )
    requires_human_approval: Literal[True] = True
    confidence: float = Field(default=0.85, ge=0.0, le=1.0)
    impacted_dependencies: list[str] = Field(default_factory=list)


class IncidentDiagnosticResult(BaseModel):
    incident_id: str
    service: str
    alert_title: str
    brief: IncidentDiagnosticBrief
    hop_count: int
    max_hops: int
    mcp_tool_calls: list[dict[str, Any]] = Field(default_factory=list)
    trace_spans: list[dict[str, Any]] = Field(default_factory=list)
    latency_ms: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    execution_mode: str = "live_aws_bedrock"
    model_id: str = "us.anthropic.claude-haiku-4-5-20251001-v1:0"
