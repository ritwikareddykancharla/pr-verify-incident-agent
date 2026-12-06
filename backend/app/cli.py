"""CLI for running PR Verification Bot and Read-Only Incident Diagnostics."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from backend.app.bedrock_client import BedrockClient, RecordedBedrockClient
from backend.app.incident_diag import IncidentDiagnosticsAgent
from backend.app.mcp_server import ReadOnlyOpsToolkit, load_incident_cases, load_pr_cases
from backend.app.pr_verifier import PRVerificationAgent


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="ci-ops-agent",
        description="Execution-verified PR test bot and read-only FastMCP incident diagnostics CLI.",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_pr = sub.add_parser("verify-pr", help="Verify a seeded PR ID or local Python file + diff.")
    p_pr.add_argument("--pr-id", help="Seeded PR ID (PR-001..PR-015)")
    p_pr.add_argument("--diff-file", help="Path to unified diff file")
    p_pr.add_argument("--source-file", help="Path to changed Python source file")
    p_pr.add_argument("--live", action="store_true", help="Force live AWS Bedrock call")
    p_pr.add_argument("--markdown", action="store_true", help="Print GitHub PR comment markdown")

    p_inc = sub.add_parser("diagnose", help="Diagnose a seeded incident ID via read-only FastMCP.")
    p_inc.add_argument("--incident-id", required=True, help="Seeded incident ID (INC-001..INC-015)")
    p_inc.add_argument("--live", action="store_true", help="Force live AWS Bedrock call")

    args = parser.parse_args()
    client = BedrockClient() if args.live else RecordedBedrockClient(allow_live_fallback=True)
    toolkit = ReadOnlyOpsToolkit(max_hops=6)

    if args.cmd == "verify-pr":
        agent = PRVerificationAgent(toolkit=toolkit, bedrock_client=client)
        if args.pr_id:
            cases = load_pr_cases()
            if args.pr_id not in cases:
                print(f"Unknown PR ID: {args.pr_id}", file=sys.stderr)
                return 2
            payload = cases[args.pr_id]
        elif args.diff_file and args.source_file:
            src_path = Path(args.source_file)
            payload = {
                "pr_id": f"PR-{src_path.stem.upper()}",
                "title": f"Verify changes to {src_path.name}",
                "file_path": str(src_path),
                "module_name": src_path.stem,
                "diff": Path(args.diff_file).read_text(encoding="utf-8"),
                "pr_source": src_path.read_text(encoding="utf-8"),
                "existing_tests": [],
            }
        else:
            print("Provide --pr-id or both --diff-file and --source-file.", file=sys.stderr)
            return 2

        res = agent.verify_pr(payload)
        if args.markdown:
            print(res.pr_comment_markdown)
        else:
            print(json.dumps(res.model_dump(), indent=2))
        return 0

    if args.cmd == "diagnose":
        cases = load_incident_cases()
        if args.incident_id not in cases:
            print(f"Unknown incident ID: {args.incident_id}", file=sys.stderr)
            return 2
        agent = IncidentDiagnosticsAgent(toolkit=toolkit, bedrock_client=client, max_hops=6)
        res = agent.diagnose_incident(cases[args.incident_id])
        print(json.dumps(res.model_dump(), indent=2))
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
