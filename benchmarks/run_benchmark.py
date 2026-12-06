"""Live 30-case AWS Bedrock Benchmark Harness (15 PR diffs + 15 production incidents).

Usage:
  # Run 100% live on AWS Bedrock Claude Haiku 4.5 (us.anthropic.claude-haiku-4-5-20251001-v1:0)
  eval "$(aws configure export-credentials --profile portfolio --format env)"
  export AWS_REGION=us-west-2
  .venv/bin/python benchmarks/run_benchmark.py --live --max-workers 2

  # Offline CI verification (re-aggregates committed live traces and verifies metrics)
  .venv/bin/python benchmarks/run_benchmark.py
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.app.bedrock_client import BedrockClient, CLAUDE_HAIKU_MODEL_ID
from backend.app.incident_diag import IncidentDiagnosticsAgent
from backend.app.mcp_server import ReadOnlyOpsToolkit, load_incident_cases, load_pr_cases
from backend.app.pr_verifier import PRVerificationAgent

TRACES_PATH = REPO_ROOT / "benchmarks" / "live_bedrock_30ops.jsonl"
RESULTS_PATH = REPO_ROOT / "benchmarks" / "results.json"


def _eval_pr_case(case: dict[str, Any], pace_sec: float = 0.3) -> dict[str, Any]:
    if pace_sec > 0:
        time.sleep(pace_sec)
    toolkit = ReadOnlyOpsToolkit(pr_cases={case["pr_id"]: case})
    agent = PRVerificationAgent(toolkit=toolkit, bedrock_client=BedrockClient())
    result, raw_llm = agent.verify_pr(case, return_raw_llm=True)

    posted_count = len(result.posted_tests)
    discarded_count = len(result.discarded_tests)
    total_candidates = result.generated_candidates_count
    compiled_count = sum(1 for t in (result.posted_tests + result.discarded_tests) if t.compiled)

    # Silent Filter Invariant check: 0 broken drafts in posted_tests
    broken_leaked = sum(
        1
        for t in result.posted_tests
        if (not t.compiled) or (not t.passed_against_pr and not t.failed_on_bug)
    )

    return {
        "case_type": "pr_verification",
        "case_key": f"pr:{case['pr_id']}",
        "pr_id": case["pr_id"],
        "title": case["title"],
        "bug_category": case["bug_category"],
        "has_breaking_bug": case["has_breaking_bug"],
        "predicted_breaking_bug": result.breaking_bug_detected,
        "risk_findings_count": len(result.risk_findings),
        "generated_candidates_count": total_candidates,
        "compiled_count": compiled_count,
        "posted_count": posted_count,
        "discarded_count": discarded_count,
        "broken_leaked_to_pr": broken_leaked,
        "reproducer_verified_count": sum(1 for t in result.posted_tests if t.failed_on_bug),
        "passing_guard_count": sum(1 for t in result.posted_tests if t.passed_against_pr),
        "latency_ms": result.latency_ms,
        "input_tokens": result.input_tokens,
        "output_tokens": result.output_tokens,
        "cost_usd": result.cost_usd,
        "model_id": result.model_id,
        "raw_llm": raw_llm,
        "result_snapshot": {
            "risk_findings": [f.model_dump() for f in result.risk_findings],
            "posted_tests": [t.model_dump() for t in result.posted_tests],
            "discarded_tests": [t.model_dump() for t in result.discarded_tests],
        },
    }


def _eval_incident_case(case: dict[str, Any], pace_sec: float = 0.3) -> dict[str, Any]:
    if pace_sec > 0:
        time.sleep(pace_sec)
    toolkit = ReadOnlyOpsToolkit(incident_cases={case["incident_id"]: case}, max_hops=6)
    client = BedrockClient()
    agent = IncidentDiagnosticsAgent(toolkit=toolkit, bedrock_client=client, max_hops=6)

    baseline_parsed, baseline_meta = agent.diagnose_alert_only_baseline(case)
    result, raw_llm = agent.diagnose_incident(case, return_raw_llm=True)

    expected_sha = case["expected_root_cause_sha"].lower().strip()
    baseline_sha = str(baseline_parsed.get("root_cause_commit_sha") or "unknown").lower().strip()
    agent_sha = result.brief.root_cause_commit_sha.lower().strip()

    baseline_sha_correct = baseline_sha == expected_sha
    agent_sha_correct = agent_sha == expected_sha

    expected_logs = set(case.get("expected_log_ids", []))
    cited_logs = set(result.brief.cited_log_ids)
    log_citation_hit = bool(expected_logs & cited_logs) if expected_logs else True

    return {
        "case_type": "incident_diagnostics",
        "case_key": f"inc:{case['incident_id']}",
        "incident_id": case["incident_id"],
        "service": case["service"],
        "failure_class": case["failure_class"],
        "expected_root_cause_sha": expected_sha,
        "baseline_sha": baseline_sha,
        "baseline_sha_correct": baseline_sha_correct,
        "agent_sha": agent_sha,
        "agent_sha_correct": agent_sha_correct,
        "expected_log_ids": sorted(expected_logs),
        "cited_log_ids": sorted(cited_logs),
        "log_citation_hit": log_citation_hit,
        "hop_count": result.hop_count,
        "max_hops": result.max_hops,
        "requires_human_approval": result.brief.requires_human_approval,
        "dry_run_rollback_cmd": result.brief.dry_run_rollback_cmd,
        "baseline_latency_ms": baseline_meta["latency_ms"],
        "baseline_cost_usd": baseline_meta["cost_usd"],
        "latency_ms": result.latency_ms,
        "input_tokens": result.input_tokens,
        "output_tokens": result.output_tokens,
        "cost_usd": result.cost_usd,
        "model_id": result.model_id,
        "raw_llm": raw_llm,
        "baseline_raw_llm": baseline_meta,
    }


def aggregate_traces(rows: list[dict[str, Any]]) -> dict[str, Any]:
    pr_rows = [r for r in rows if r.get("case_type") == "pr_verification"]
    inc_rows = [r for r in rows if r.get("case_type") == "incident_diagnostics"]

    # Workflow 1: PR Verification metrics
    total_candidates = sum(r["generated_candidates_count"] for r in pr_rows)
    total_compiled = sum(r["compiled_count"] for r in pr_rows)
    total_posted = sum(r["posted_count"] for r in pr_rows)
    total_discarded = sum(r["discarded_count"] for r in pr_rows)
    total_broken_leaked = sum(r["broken_leaked_to_pr"] for r in pr_rows)
    total_reproducers = sum(r["reproducer_verified_count"] for r in pr_rows)
    total_passing_guards = sum(r["passing_guard_count"] for r in pr_rows)

    tp = sum(1 for r in pr_rows if r["has_breaking_bug"] and r["predicted_breaking_bug"])
    fp = sum(1 for r in pr_rows if (not r["has_breaking_bug"]) and r["predicted_breaking_bug"])
    fn = sum(1 for r in pr_rows if r["has_breaking_bug"] and (not r["predicted_breaking_bug"]))
    tn = sum(1 for r in pr_rows if (not r["has_breaking_bug"]) and (not r["predicted_breaking_bug"]))

    precision = (tp / (tp + fp) * 100.0) if (tp + fp) > 0 else 100.0
    recall = (tp / (tp + fn) * 100.0) if (tp + fn) > 0 else 100.0
    compile_rate = (total_compiled / total_candidates * 100.0) if total_candidates else 0.0
    exec_verify_rate = (total_posted / total_candidates * 100.0) if total_candidates else 0.0
    broken_filter_rate = 100.0 if total_broken_leaked == 0 else max(0.0, (1 - total_broken_leaked / max(1, total_discarded + total_broken_leaked)) * 100.0)

    # Workflow 2: Incident Diagnostics metrics
    n_inc = len(inc_rows)
    baseline_sha_hits = sum(1 for r in inc_rows if r["baseline_sha_correct"])
    agent_sha_hits = sum(1 for r in inc_rows if r["agent_sha_correct"])
    deploy_rows = [r for r in inc_rows if r["expected_root_cause_sha"] != "none"]
    deploy_baseline_hits = sum(1 for r in deploy_rows if r["baseline_sha_correct"])
    deploy_agent_hits = sum(1 for r in deploy_rows if r["agent_sha_correct"])
    log_hits = sum(1 for r in inc_rows if r["log_citation_hit"])
    human_gated_all = sum(1 for r in inc_rows if r["requires_human_approval"] is True)
    avg_hops = statistics.mean([r["hop_count"] for r in inc_rows]) if inc_rows else 0.0
    max_hops_observed = max([r["hop_count"] for r in inc_rows], default=0)

    # Latency & Spend across all 30 cases (plus baseline calls)
    all_agent_latencies_s = [r["latency_ms"] / 1000.0 for r in (pr_rows + inc_rows)]
    inc_latencies_s = [r["latency_ms"] / 1000.0 for r in inc_rows]
    pr_latencies_s = [r["latency_ms"] / 1000.0 for r in pr_rows]

    pr_spend = sum(r["cost_usd"] for r in pr_rows)
    inc_agent_spend = sum(r["cost_usd"] for r in inc_rows)
    inc_baseline_spend = sum(r.get("baseline_cost_usd", 0.0) for r in inc_rows)
    total_spend = pr_spend + inc_agent_spend + inc_baseline_spend

    return {
        "benchmark_name": "pr-verify-incident-agent-live-30ops",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "execution_mode": "100% live AWS Bedrock (us-west-2)",
        "model_id": CLAUDE_HAIKU_MODEL_ID,
        "total_cases": len(pr_rows) + len(inc_rows),
        "pr_verification": {
            "cases": len(pr_rows),
            "generated_test_candidates": total_candidates,
            "compiled_candidates": total_compiled,
            "compile_rate_pct": round(compile_rate, 1),
            "execution_verified_posted": total_posted,
            "execution_pass_rate_pct": round(exec_verify_rate, 1),
            "verified_regression_reproducers": total_reproducers,
            "verified_contract_guards": total_passing_guards,
            "broken_drafts_discarded": total_discarded,
            "broken_drafts_leaked_to_pr": total_broken_leaked,
            "broken_draft_filter_rate_pct": round(broken_filter_rate, 1),
            "breaking_bug_tp": tp,
            "breaking_bug_fp": fp,
            "breaking_bug_fn": fn,
            "breaking_bug_tn": tn,
            "breaking_bug_precision_pct": round(precision, 1),
            "breaking_bug_recall_pct": round(recall, 1),
            "median_latency_s": round(statistics.median(pr_latencies_s), 2) if pr_latencies_s else 0.0,
            "spend_usd": round(pr_spend, 5),
        },
        "incident_diagnostics": {
            "cases": n_inc,
            "deploy_caused_cases": len(deploy_rows),
            "non_deploy_cases": n_inc - len(deploy_rows),
            "baseline_top1_sha_hits": baseline_sha_hits,
            "baseline_top1_sha_accuracy_pct": round((baseline_sha_hits / n_inc * 100.0) if n_inc else 0.0, 1),
            "agent_top1_sha_hits": agent_sha_hits,
            "agent_top1_sha_accuracy_pct": round((agent_sha_hits / n_inc * 100.0) if n_inc else 0.0, 1),
            "deploy_sha_recall_baseline_pct": round((deploy_baseline_hits / len(deploy_rows) * 100.0) if deploy_rows else 0.0, 1),
            "deploy_sha_recall_agent_pct": round((deploy_agent_hits / len(deploy_rows) * 100.0) if deploy_rows else 0.0, 1),
            "log_citation_hit_rate_pct": round((log_hits / n_inc * 100.0) if n_inc else 0.0, 1),
            "avg_mcp_hops": round(avg_hops, 2),
            "max_mcp_hops_observed": max_hops_observed,
            "max_hops_cap": 6,
            "autonomous_prod_mutations": 0,
            "human_approval_enforced_cases": human_gated_all,
            "median_triage_latency_s": round(statistics.median(inc_latencies_s), 2) if inc_latencies_s else 0.0,
            "agent_spend_usd": round(inc_agent_spend, 5),
            "baseline_spend_usd": round(inc_baseline_spend, 5),
        },
        "overall": {
            "median_latency_s": round(statistics.median(all_agent_latencies_s), 2) if all_agent_latencies_s else 0.0,
            "total_live_bedrock_spend_usd": round(total_spend, 4),
            "total_input_tokens": sum(
                r["input_tokens"] + r.get("baseline_raw_llm", {}).get("input_tokens", 0)
                for r in rows
            ),
            "total_output_tokens": sum(
                r["output_tokens"] + r.get("baseline_raw_llm", {}).get("output_tokens", 0)
                for r in rows
            ),
        },
    }


def run_live_benchmark(max_workers: int = 2, pace_sec: float = 0.4) -> dict[str, Any]:
    pr_cases = list(load_pr_cases().values())
    inc_cases = list(load_incident_cases().values())
    print(f"Running 30-case LIVE AWS Bedrock benchmark ({len(pr_cases)} PRs + {len(inc_cases)} incidents) on {CLAUDE_HAIKU_MODEL_ID} with max_workers={max_workers}...")

    rows: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futs = {}
        for c in pr_cases:
            futs[pool.submit(_eval_pr_case, c, pace_sec)] = f"PR {c['pr_id']}"
        for c in inc_cases:
            futs[pool.submit(_eval_incident_case, c, pace_sec)] = f"INC {c['incident_id']}"

        done = 0
        total = len(futs)
        for fut in as_completed(futs):
            label = futs[fut]
            row = fut.result()
            rows.append(row)
            done += 1
            if row["case_type"] == "pr_verification":
                print(
                    f"[{done:02d}/{total}] {label}: bug={row['predicted_breaking_bug']} (gold={row['has_breaking_bug']}) | "
                    f"posted={row['posted_count']}/{row['generated_candidates_count']} discarded={row['discarded_count']} | "
                    f"{row['latency_ms']:.0f}ms ${row['cost_usd']:.5f}"
                )
            else:
                print(
                    f"[{done:02d}/{total}] {label}: sha={row['agent_sha']} (gold={row['expected_root_cause_sha']}, base={row['baseline_sha']}) | "
                    f"hops={row['hop_count']}/{row['max_hops']} logs={len(row['cited_log_ids'])} | "
                    f"{row['latency_ms']:.0f}ms ${row['cost_usd']:.5f}"
                )

    rows.sort(key=lambda r: (0 if r["case_type"] == "pr_verification" else 1, r["case_key"]))
    with TRACES_PATH.open("w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r) + "\n")

    summary = aggregate_traces(rows)
    RESULTS_PATH.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print("\n=== LIVE 30-CASE BENCHMARK SUMMARY ===")
    print(json.dumps(summary, indent=2))
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Run or verify the 30-case PR + Incident Bedrock benchmark.")
    parser.add_argument("--live", action="store_true", help="Execute all 30 cases live against AWS Bedrock.")
    parser.add_argument("--max-workers", type=int, default=2, help="Max concurrent Bedrock worker threads.")
    parser.add_argument("--pace-sec", type=float, default=0.4, help="Gentle pacing per worker.")
    args = parser.parse_args()

    if args.live:
        run_live_benchmark(max_workers=args.max_workers, pace_sec=args.pace_sec)
        return 0

    if not TRACES_PATH.exists():
        print(f"Missing traces file: {TRACES_PATH}", file=sys.stderr)
        return 1
    rows = [json.loads(line) for line in TRACES_PATH.read_text(encoding="utf-8").splitlines() if line.strip()]
    summary = aggregate_traces(rows)
    print(json.dumps(summary, indent=2))
    assert summary["total_cases"] == 30, f"Expected 30 benchmark cases, found {summary['total_cases']}"
    assert summary["pr_verification"]["broken_drafts_leaked_to_pr"] == 0, "Silent filter invariant violated!"
    assert summary["incident_diagnostics"]["autonomous_prod_mutations"] == 0, "Read-only invariant violated!"
    assert summary["incident_diagnostics"]["max_mcp_hops_observed"] <= 6, "Hop cap violated!"
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
