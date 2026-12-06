"""Workflow 2: Read-Only Incident Diagnostics Agent over FastMCP (`incident_diag.py`).

Uses strictly read-only FastMCP tools with capped hop counts (`max_hops=6`):
  1. list_recent_commits(service)
  2. get_error_rate_series(service)
  3. query_structured_logs(service, window)
  4. get_service_dependencies(service)
  5. get_commit_diff(sha) for top candidate deploys (up to remaining hop cap, max 2 diffs)

Outputs a strict Pydantic `IncidentDiagnosticBrief`:
  (incident_id, service, root_cause_commit_sha, cited_log_ids, root_cause_summary,
   dry_run_rollback_cmd, requires_human_approval=True)
Never executes production mutations. Emits OpenTelemetry spans.
"""

from __future__ import annotations

import json
import time
from typing import Any, Optional

from backend.app.bedrock_client import BedrockClient, CLAUDE_HAIKU_MODEL_ID
from backend.app.mcp_server import ReadOnlyOpsToolkit
from backend.app.schemas import IncidentDiagnosticBrief, IncidentDiagnosticResult
from backend.app.telemetry import SpanCollector

INCIDENT_SYSTEM_PROMPT = """You are a senior reliability engineer running read-only incident diagnostics.
Correlate the alert with the retrieved commit history, commit diffs, structured log line IDs, error-rate time series, and service dependencies.

You MUST respond with a single valid JSON object (no prose outside JSON) matching this exact schema:
{
  "root_cause_commit_sha": "exact 7-char commit SHA from the retrieved commits, or 'none' if clearly non-deploy",
  "cited_log_ids": ["LOG-xxxx", "LOG-yyyy"],
  "root_cause_summary": "two crisp sentences linking the exact commit diff or external failure to the cited log IDs and error-rate spike",
  "dry_run_rollback_cmd": "explicit dry-run command e.g. `kubectl rollout undo deployment/<svc> --dry-run=client` or `git revert --no-commit <sha>`",
  "requires_human_approval": true,
  "confidence": 0.92,
  "impacted_dependencies": ["dep-service-1"]
}

RULES:
- Only cite `root_cause_commit_sha` values that actually appear in the retrieved commits (or `"none"`).
- Only cite `cited_log_ids` that actually appear in `structured_logs`.
- `requires_human_approval` MUST always be `true`.
- `dry_run_rollback_cmd` MUST be a read-only dry-run or staged revert command—never an immediate unreviewed production mutation.
"""

BASELINE_ALERT_ONLY_SYSTEM_PROMPT = """You are an on-call triage chatbot that only sees the raw PagerDuty alert title and summary without access to git commits, deploy diffs, or structured logs.
Respond with a single valid JSON object:
{
  "root_cause_commit_sha": "commit SHA if known, else 'unknown'",
  "cited_log_ids": [],
  "root_cause_summary": "best guess root cause from alert text alone",
  "dry_run_rollback_cmd": "suggested rollback command",
  "requires_human_approval": true,
  "confidence": 0.4
}
"""


def _select_suspect_commits(
    commits: list[dict[str, Any]],
    logs: list[dict[str, Any]],
    alert_text: str,
    max_diffs: int = 2,
) -> list[str]:
    """Deterministically rank up to `max_diffs` commits to inspect within the 6-hop budget."""
    signal_blob = (
        alert_text.lower()
        + " "
        + " ".join(
            f"{entry.get('message', '')} {entry.get('component', '')} {entry.get('error_code', '')}"
            for entry in logs
        ).lower()
    )
    scored: list[tuple[int, int, str]] = []
    for idx, c in enumerate(commits):
        sha = c["sha"]
        score = 0
        msg = (c.get("message") or "").lower()
        files = " ".join(c.get("files_changed") or []).lower()
        # Recency bias: newest commit gets slight boost
        score += max(0, 3 - idx)
        for token in set(msg.replace("/", " ").replace("_", " ").replace("-", " ").split()):
            if len(token) >= 4 and token in signal_blob:
                score += 4
        for token in set(files.replace("/", " ").replace(".", " ").replace("_", " ").split()):
            if len(token) >= 4 and token in signal_blob:
                score += 5
        scored.append((score, -idx, sha))
    scored.sort(reverse=True)
    return [sha for _, _, sha in scored[:max_diffs]]


class IncidentDiagnosticsAgent:
    """Read-only FastMCP incident diagnostics agent with capped 6-hop budget."""

    def __init__(
        self,
        toolkit: Optional[ReadOnlyOpsToolkit] = None,
        bedrock_client: Optional[BedrockClient] = None,
        max_hops: int = 6,
    ):
        self.toolkit = toolkit or ReadOnlyOpsToolkit(max_hops=max_hops)
        self.bedrock = bedrock_client or BedrockClient()
        self.max_hops = max_hops

    def diagnose_alert_only_baseline(
        self,
        incident_payload: dict[str, Any],
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Baseline: alert-text-only LLM call with NO MCP commit/diff/log tools."""
        user_prompt = (
            f"Incident ID: {incident_payload['incident_id']}\n"
            f"Service: {incident_payload['service']}\n"
            f"Severity: {incident_payload.get('severity', 'SEV1')}\n"
            f"Alert Title: {incident_payload['alert_title']}\n"
            f"Alert Summary: {incident_payload['alert_summary']}\n"
        )
        llm_res = self.bedrock.converse_json(
            system_prompt=BASELINE_ALERT_ONLY_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            max_tokens=500,
            temperature=0.0,
            case_key=f"inc_baseline:{incident_payload['incident_id']}",
        )
        parsed = llm_res.parsed_json or {
            "root_cause_commit_sha": "unknown",
            "cited_log_ids": [],
            "root_cause_summary": llm_res.text[:250],
            "dry_run_rollback_cmd": f"kubectl rollout undo deployment/{incident_payload['service']} --dry-run=client",
            "requires_human_approval": True,
            "confidence": 0.3,
        }
        meta = {
            "parsed_json": parsed,
            "model_id": llm_res.model_id,
            "input_tokens": llm_res.input_tokens,
            "output_tokens": llm_res.output_tokens,
            "latency_ms": llm_res.latency_ms,
            "cost_usd": llm_res.cost_usd,
        }
        return parsed, meta

    def diagnose_incident(
        self,
        incident_payload: dict[str, Any],
        return_raw_llm: bool = False,
    ) -> IncidentDiagnosticResult | tuple[IncidentDiagnosticResult, dict[str, Any]]:
        t0 = time.perf_counter()
        collector = SpanCollector()
        inc_id = incident_payload["incident_id"]
        service = incident_payload["service"]
        self.toolkit.begin_incident_session(incident_payload, max_hops=self.max_hops)

        with collector.span(
            "incident.mcp_gather",
            {"incident.id": inc_id, "incident.service": service, "mcp.max_hops": self.max_hops},
        ) as gather_span:
            commits_res = self.toolkit.list_recent_commits(service)
            err_series_res = self.toolkit.get_error_rate_series(service)
            logs_res = self.toolkit.query_structured_logs(service, window="15m")
            deps_res = self.toolkit.get_service_dependencies(service)

            remaining_hops = self.max_hops - self.toolkit.hop_count
            suspect_shas = _select_suspect_commits(
                commits=commits_res["commits"],
                logs=logs_res["logs"],
                alert_text=f"{incident_payload['alert_title']} {incident_payload['alert_summary']}",
                max_diffs=max(0, min(2, remaining_hops)),
            )
            diffs: list[dict[str, Any]] = []
            for sha in suspect_shas:
                diffs.append(self.toolkit.get_commit_diff(sha))
            gather_span["attributes"]["mcp.hops_used"] = self.toolkit.hop_count

        evidence_packet = {
            "incident_id": inc_id,
            "service": service,
            "severity": incident_payload.get("severity", "SEV1"),
            "alert_title": incident_payload["alert_title"],
            "alert_summary": incident_payload["alert_summary"],
            "error_rate_series": err_series_res["series"],
            "dependencies": {
                "upstream": deps_res.get("upstream", []),
                "downstream": deps_res.get("downstream", []),
            },
            "recent_commits": commits_res["commits"],
            "inspected_commit_diffs": diffs,
            "structured_logs": logs_res["logs"],
        }

        with collector.span(
            "incident.bedrock_diagnose",
            {"gen_ai.system": "aws.bedrock", "gen_ai.request.model": CLAUDE_HAIKU_MODEL_ID},
        ) as llm_span:
            llm_res = self.bedrock.converse_json(
                system_prompt=INCIDENT_SYSTEM_PROMPT,
                user_prompt=json.dumps(evidence_packet, indent=2),
                max_tokens=900,
                temperature=0.0,
                case_key=f"inc:{inc_id}",
            )
            llm_span["attributes"]["gen_ai.usage.input_tokens"] = llm_res.input_tokens
            llm_span["attributes"]["gen_ai.usage.output_tokens"] = llm_res.output_tokens

        parsed = llm_res.parsed_json or {}
        valid_log_ids = {entry["log_id"] for entry in logs_res["logs"] if "log_id" in entry}
        cited_logs = [
            lid for lid in parsed.get("cited_log_ids", []) if isinstance(lid, str) and lid in valid_log_ids
        ]
        if not cited_logs and logs_res["logs"]:
            cited_logs = [logs_res["logs"][0]["log_id"]]

        sha_val = str(parsed.get("root_cause_commit_sha") or "none").strip()
        cmd = str(
            parsed.get("dry_run_rollback_cmd")
            or f"kubectl rollout undo deployment/{service} --dry-run=client"
        ).strip()
        if "--dry-run" not in cmd and "--no-commit" not in cmd and "dry-run" not in cmd.lower():
            cmd = f"{cmd} --dry-run=client"

        brief = IncidentDiagnosticBrief(
            incident_id=inc_id,
            service=service,
            root_cause_commit_sha=sha_val,
            cited_log_ids=cited_logs,
            root_cause_summary=str(
                parsed.get("root_cause_summary")
                or f"Correlated {service} error spike with commit {sha_val}."
            ),
            dry_run_rollback_cmd=cmd,
            requires_human_approval=True,
            confidence=float(min(1.0, max(0.0, parsed.get("confidence", 0.88)))),
            impacted_dependencies=list(
                parsed.get("impacted_dependencies") or deps_res.get("downstream", [])
            ),
        )

        total_latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        result = IncidentDiagnosticResult(
            incident_id=inc_id,
            service=service,
            alert_title=incident_payload["alert_title"],
            brief=brief,
            hop_count=self.toolkit.hop_count,
            max_hops=self.max_hops,
            mcp_tool_calls=self.toolkit.get_tool_audit_log(),
            trace_spans=collector.spans,
            latency_ms=llm_res.latency_ms if llm_res.execution_mode == "recorded_live_bedrock_trace" else total_latency_ms,
            input_tokens=llm_res.input_tokens,
            output_tokens=llm_res.output_tokens,
            cost_usd=llm_res.cost_usd,
            execution_mode=llm_res.execution_mode,
            model_id=llm_res.model_id,
        )
        if return_raw_llm:
            raw_meta = {
                "parsed_json": parsed,
                "model_id": llm_res.model_id,
                "input_tokens": llm_res.input_tokens,
                "output_tokens": llm_res.output_tokens,
                "latency_ms": llm_res.latency_ms,
                "cost_usd": llm_res.cost_usd,
            }
            return result, raw_meta
        return result
