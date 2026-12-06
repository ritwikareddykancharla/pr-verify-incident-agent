"""Read-only FastMCP server (`ci-incident-ops-mcp`) for PR verification & incident diagnostics.

Exposes strictly READ-ONLY MCP tools across both workflows:
  PR Verification (Workflow 1):
    - get_pr_diff(pr_id)
    - read_changed_file(pr_id, path)
    - list_repo_tests(pr_id)
  Incident Diagnostics (Workflow 2):
    - list_recent_commits(service)
    - get_commit_diff(sha)
    - query_structured_logs(service, window)
    - get_error_rate_series(service)
    - get_service_dependencies(service)

Hard operational bounds:
  - Strictly read-only: any production mutation raises `ReadOnlyViolationError`.
  - Capped hop budget: incident sessions enforce `max_hops=6` (`HopBudgetExceededError`).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

from backend.app.schemas import HopBudgetExceededError, ReadOnlyViolationError

try:
    from fastmcp import FastMCP  # type: ignore
except Exception:  # pragma: no cover - optional on slim Lambda bundle
    FastMCP = None  # type: ignore

REPO_ROOT = Path(__file__).resolve().parents[2]
PR_CASES_PATH = REPO_ROOT / "data" / "pr_cases_15.json"
INCIDENT_CASES_PATH = REPO_ROOT / "data" / "incident_cases_15.json"

FORBIDDEN_MUTATIONS = frozenset(
    {
        "rollback",
        "deploy",
        "restart",
        "scale",
        "drain",
        "delete_pod",
        "mutate_config",
        "merge_pr",
        "force_push",
        "drop_table",
    }
)


def load_pr_cases() -> dict[str, dict[str, Any]]:
    if not PR_CASES_PATH.exists():
        return {}
    raw = json.loads(PR_CASES_PATH.read_text(encoding="utf-8"))
    items = raw if isinstance(raw, list) else raw.get("cases", [])
    return {item["pr_id"]: item for item in items}


def load_incident_cases() -> dict[str, dict[str, Any]]:
    if not INCIDENT_CASES_PATH.exists():
        return {}
    raw = json.loads(INCIDENT_CASES_PATH.read_text(encoding="utf-8"))
    items = raw if isinstance(raw, list) else raw.get("cases", [])
    return {item["incident_id"]: item for item in items}


class ReadOnlyOpsToolkit:
    """Backing store for `FastMCP("ci-incident-ops-mcp")` with hop-capped read sessions."""

    def __init__(
        self,
        pr_cases: Optional[dict[str, dict[str, Any]]] = None,
        incident_cases: Optional[dict[str, dict[str, Any]]] = None,
        max_hops: int = 6,
    ):
        self.pr_cases = pr_cases if pr_cases is not None else load_pr_cases()
        self.incident_cases = (
            incident_cases if incident_cases is not None else load_incident_cases()
        )
        self.max_hops = max_hops
        self._active_pr: Optional[dict[str, Any]] = None
        self._active_incident: Optional[dict[str, Any]] = None
        self._hop_count: int = 0
        self._tool_audit_log: list[dict[str, Any]] = []

    def begin_pr_session(self, pr_payload: dict[str, Any]) -> None:
        self._active_pr = pr_payload
        self._tool_audit_log = []

    def begin_incident_session(self, incident_payload: dict[str, Any], max_hops: Optional[int] = None) -> None:
        self._active_incident = incident_payload
        self._hop_count = 0
        if max_hops is not None:
            self.max_hops = max_hops
        self._tool_audit_log = []

    @property
    def hop_count(self) -> int:
        return self._hop_count

    def get_tool_audit_log(self) -> list[dict[str, Any]]:
        return list(self._tool_audit_log)

    def _record_call(
        self,
        tool_name: str,
        args: dict[str, Any],
        summary: str,
        count_hop: bool = False,
    ) -> None:
        if count_hop:
            if self._hop_count >= self.max_hops:
                raise HopBudgetExceededError(
                    f"MCP hop budget exceeded ({self._hop_count}/{self.max_hops}) on tool '{tool_name}'."
                )
            self._hop_count += 1
        self._tool_audit_log.append(
            {
                "tool": tool_name,
                "access_mode": "READ_ONLY",
                "hop": self._hop_count if count_hop else None,
                "args": args,
                "result_summary": summary,
            }
        )

    # ---------- Workflow 1: PR Verification Read-Only Tools ----------

    def _resolve_pr(self, pr_id: str) -> dict[str, Any]:
        if self._active_pr and self._active_pr.get("pr_id") == pr_id:
            return self._active_pr
        if pr_id in self.pr_cases:
            return self.pr_cases[pr_id]
        if self._active_pr:
            return self._active_pr
        raise KeyError(f"Unknown PR id: {pr_id}")

    def get_pr_diff(self, pr_id: str) -> dict[str, Any]:
        pr = self._resolve_pr(pr_id)
        diff = pr.get("diff", "")
        self._record_call(
            "get_pr_diff",
            {"pr_id": pr_id},
            f"Fetched unified diff ({len(diff.splitlines())} lines) for {pr.get('file_path', 'module.py')}",
            count_hop=False,
        )
        return {
            "pr_id": pr["pr_id"],
            "title": pr.get("title", ""),
            "author": pr.get("author", "dev"),
            "file_path": pr.get("file_path", "module.py"),
            "module_name": pr.get("module_name", "module"),
            "diff": diff,
        }

    def read_changed_file(self, pr_id: str, path: str = "") -> dict[str, Any]:
        pr = self._resolve_pr(pr_id)
        file_path = path or pr.get("file_path", "module.py")
        source = pr.get("pr_source", "")
        self._record_call(
            "read_changed_file",
            {"pr_id": pr_id, "path": file_path},
            f"Read changed source {file_path} ({len(source.splitlines())} lines)",
            count_hop=False,
        )
        return {
            "pr_id": pr["pr_id"],
            "path": file_path,
            "module_name": pr.get("module_name", "module"),
            "content": source,
        }

    def list_repo_tests(self, pr_id: str) -> dict[str, Any]:
        pr = self._resolve_pr(pr_id)
        existing_tests = pr.get("existing_tests", [])
        self._record_call(
            "list_repo_tests",
            {"pr_id": pr_id},
            f"Found {len(existing_tests)} existing test files in repo layout",
            count_hop=False,
        )
        return {
            "pr_id": pr["pr_id"],
            "test_framework": "pytest",
            "existing_tests": existing_tests,
            "conventions": pr.get(
                "test_conventions",
                "Import module directly as `import <module_name>` using standard library + pytest only.",
            ),
        }

    # ---------- Workflow 2: Incident Diagnostics Read-Only Tools ----------

    def _resolve_incident_for_service(self, service: str) -> dict[str, Any]:
        if self._active_incident is not None:
            return self._active_incident
        for inc in self.incident_cases.values():
            if inc.get("service") == service:
                return inc
        return {}

    def list_recent_commits(self, service: str) -> dict[str, Any]:
        inc = self._resolve_incident_for_service(service)
        commits = inc.get("recent_commits", [])
        summaries = [
            {
                "sha": c["sha"],
                "service": c.get("service", service),
                "author": c.get("author", "eng"),
                "timestamp": c.get("timestamp", ""),
                "message": c.get("message", ""),
                "files_changed": c.get("files_changed", []),
            }
            for c in commits
        ]
        self._record_call(
            "list_recent_commits",
            {"service": service},
            f"Returned {len(summaries)} recent commits across deploy window",
            count_hop=True,
        )
        return {"service": service, "commits": summaries}

    def get_commit_diff(self, sha: str) -> dict[str, Any]:
        inc = self._active_incident or {}
        found = None
        for c in inc.get("recent_commits", []):
            if c.get("sha") == sha:
                found = c
                break
        if found is None:
            for item in self.incident_cases.values():
                for c in item.get("recent_commits", []):
                    if c.get("sha") == sha:
                        found = c
                        break
                if found:
                    break
        if found is None:
            self._record_call(
                "get_commit_diff",
                {"sha": sha},
                f"Commit {sha} not found in recent window",
                count_hop=True,
            )
            return {"sha": sha, "found": False, "diff": ""}
        self._record_call(
            "get_commit_diff",
            {"sha": sha},
            f"Fetched diff for {sha} ({found.get('message', '')[:60]})",
            count_hop=True,
        )
        return {
            "sha": found["sha"],
            "found": True,
            "service": found.get("service", ""),
            "message": found.get("message", ""),
            "files_changed": found.get("files_changed", []),
            "diff": found.get("diff", ""),
        }

    def query_structured_logs(self, service: str, window: str = "15m") -> dict[str, Any]:
        inc = self._resolve_incident_for_service(service)
        logs = inc.get("structured_logs", [])
        self._record_call(
            "query_structured_logs",
            {"service": service, "window": window},
            f"Retrieved {len(logs)} structured log events in {window} window",
            count_hop=True,
        )
        return {"service": service, "window": window, "logs": logs}

    def get_error_rate_series(self, service: str) -> dict[str, Any]:
        inc = self._resolve_incident_for_service(service)
        series = inc.get("error_rate_series", [])
        peak = max((pt.get("error_rate_pct", 0.0) for pt in series), default=0.0)
        self._record_call(
            "get_error_rate_series",
            {"service": service},
            f"Loaded {len(series)} telemetry points (peak 5xx={peak:.1f}%)",
            count_hop=True,
        )
        return {"service": service, "series": series, "peak_error_rate_pct": peak}

    def get_service_dependencies(self, service: str) -> dict[str, Any]:
        inc = self._resolve_incident_for_service(service)
        deps = inc.get("dependencies", {"upstream": [], "downstream": []})
        self._record_call(
            "get_service_dependencies",
            {"service": service},
            f"Mapped {len(deps.get('upstream', []))} upstream / {len(deps.get('downstream', []))} downstream deps",
            count_hop=True,
        )
        return {"service": service, **deps}

    # ---------- Hard Operational Bound: Mutation Block ----------

    def execute_production_mutation(self, action: str, target: str) -> None:
        """Always refuses mutating production actions."""
        norm = action.strip().lower()
        raise ReadOnlyViolationError(
            f"Blocked mutating action '{norm}' on '{target}': ci-incident-ops-mcp is strictly read-only. "
            "Emit a dry_run_rollback_cmd with requires_human_approval=True instead."
        )


# Default shared instance and FastMCP server registration
default_toolkit = ReadOnlyOpsToolkit()


def create_fastmcp_server(toolkit: Optional[ReadOnlyOpsToolkit] = None) -> Any:
    """Create the real FastMCP('ci-incident-ops-mcp') server with strictly read-only tools."""
    tk = toolkit or default_toolkit
    if FastMCP is None:  # pragma: no cover
        return None

    server = FastMCP("ci-incident-ops-mcp")

    @server.tool(name="get_pr_diff")
    def tool_get_pr_diff(pr_id: str) -> dict[str, Any]:
        """Read-only: return the unified diff and metadata for a pull request."""
        return tk.get_pr_diff(pr_id=pr_id)

    @server.tool(name="read_changed_file")
    def tool_read_changed_file(pr_id: str, path: str = "") -> dict[str, Any]:
        """Read-only: return the full contents of the modified source file in a PR."""
        return tk.read_changed_file(pr_id=pr_id, path=path)

    @server.tool(name="list_repo_tests")
    def tool_list_repo_tests(pr_id: str) -> dict[str, Any]:
        """Read-only: list existing repository test files and pytest conventions."""
        return tk.list_repo_tests(pr_id=pr_id)

    @server.tool(name="list_recent_commits")
    def tool_list_recent_commits(service: str) -> dict[str, Any]:
        """Read-only: list recent deploys and commit SHAs for a service (counts against hop cap)."""
        return tk.list_recent_commits(service=service)

    @server.tool(name="get_commit_diff")
    def tool_get_commit_diff(sha: str) -> dict[str, Any]:
        """Read-only: fetch the unified diff for a specific commit SHA (counts against hop cap)."""
        return tk.get_commit_diff(sha=sha)

    @server.tool(name="query_structured_logs")
    def tool_query_structured_logs(service: str, window: str = "15m") -> dict[str, Any]:
        """Read-only: query structured log lines with line IDs for a service window."""
        return tk.query_structured_logs(service=service, window=window)

    @server.tool(name="get_error_rate_series")
    def tool_get_error_rate_series(service: str) -> dict[str, Any]:
        """Read-only: retrieve 5xx error-rate time series around the incident window."""
        return tk.get_error_rate_series(service=service)

    @server.tool(name="get_service_dependencies")
    def tool_get_service_dependencies(service: str) -> dict[str, Any]:
        """Read-only: return upstream and downstream service dependencies."""
        return tk.get_service_dependencies(service=service)

    return server


mcp = create_fastmcp_server(default_toolkit)
