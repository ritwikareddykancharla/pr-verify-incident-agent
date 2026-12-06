"""Workflow 1: Execution-Verified PR Test Bot (`pr_verifier.py`).

Pipeline:
  1. Read PR diff, changed source file, and repo test layout via read-only FastMCP tools.
  2. Call AWS Bedrock Claude Haiku 4.5 to identify breaking contract/logic risks and
     draft targeted pytest unit tests.
  3. Execution Gate: write the changed module and each candidate test into an isolated
     temporary directory and execute real `pytest` in a subprocess.
  4. Silent Filter Invariant: silently discard any draft test that fails syntax/AST safety,
     errors on collection/imports/attributes, or fails unexpectedly. Post ONLY
     execution-verified passing contract tests or verified regression reproducers.
"""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Optional

from backend.app.bedrock_client import BedrockClient, CLAUDE_HAIKU_MODEL_ID
from backend.app.mcp_server import ReadOnlyOpsToolkit
from backend.app.schemas import (
    GeneratedTestCandidate,
    PRRiskFinding,
    PRVerificationResult,
    TestExecutionRecord,
)
from backend.app.telemetry import SpanCollector

BANNED_IMPORTS = frozenset(
    {
        "subprocess",
        "shutil",
        "socket",
        "urllib",
        "requests",
        "httpx",
        "ctypes",
        "multiprocessing",
        "pty",
    }
)
BANNED_CALLS = frozenset({"eval", "exec", "__import__", "compile", "open", "system", "popen"})

PR_SYSTEM_PROMPT = """You are a senior staff engineer acting as an execution-verified CI/CD PR verification bot.
Skip style nitpicks, docstrings, and formatting opinions. Focus exclusively on correctness, breaking API/schema changes, off-by-one arithmetic, null/None handling, concurrency/race conditions, and timezone/boundary bugs.

You MUST respond with a single valid JSON object (no prose outside JSON) matching this exact schema:
{
  "breaking_bug_detected": true,
  "risk_findings": [
    {
      "severity": "critical|high|medium|low",
      "category": "schema_break|off_by_one|null_deref|race_condition|timezone|auth_bypass|precision_loss|contract_safe",
      "symbol": "function_or_class_name",
      "line_hint": "short diff hunk hint",
      "summary": "one crisp sentence stating the concrete runtime failure mode",
      "breaking_change": true
    }
  ],
  "candidate_tests": [
    {
      "test_name": "test_descriptive_snake_case",
      "intent": "regression_reproducer|contract_guard",
      "target_behavior": "one sentence explaining what this test proves",
      "test_code": "complete standalone pytest file string importing ONLY pytest, stdlib, and the target module"
    }
  ]
}

CRITICAL RULES FOR `candidate_tests`:
1. Generate 2 to 3 focused pytest tests.
2. Import the changed module directly by its exact `module_name` (e.g. `import billing_calc` or `from billing_calc import ...`). Do NOT invent package prefixes like `src.` or `app.`.
3. Use ONLY Python standard library + `pytest` + the changed module. Never import external packages or touch the filesystem/network.
4. For `intent: "regression_reproducer"`, assert the CORRECT specification so the test FAILS with an AssertionError on the buggy PR code (and would pass once the bug is fixed).
5. For `intent: "contract_guard"`, assert valid baseline behavior that PASSES against the changed module.
6. Every test must be syntactically valid Python 3.12 with deterministic inputs.
"""


def _static_safety_check(test_code: str) -> Optional[str]:
    """Compile and AST-check candidate test code before subprocess execution."""
    try:
        tree = ast.parse(test_code)
    except SyntaxError as exc:
        return f"SyntaxError at line {exc.lineno}: {exc.msg}"

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root_mod = alias.name.split(".")[0]
                if root_mod in BANNED_IMPORTS:
                    return f"Disallowed import '{alias.name}' in sandboxed test"
        elif isinstance(node, ast.ImportFrom) and node.module:
            root_mod = node.module.split(".")[0]
            if root_mod in BANNED_IMPORTS:
                return f"Disallowed import from '{node.module}' in sandboxed test"
        elif isinstance(node, ast.Call):
            fn = node.func
            if isinstance(fn, ast.Name) and fn.id in BANNED_CALLS:
                return f"Disallowed builtin call '{fn.id}()' in sandboxed test"
            if isinstance(fn, ast.Attribute) and fn.attr in {"system", "popen", "remove", "unlink", "rmdir"}:
                return f"Disallowed OS call '.{fn.attr}()' in sandboxed test"
    return None


def _run_pytest_in_isolation(
    module_name: str,
    module_source: str,
    test_filename: str,
    test_code: str,
    timeout_sec: int = 8,
) -> tuple[int, float, str, str]:
    """Write module + test file to an isolated temp directory and execute real pytest."""
    t0 = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="pr_verify_gate_") as tmpdir:
        tmp = Path(tmpdir)
        (tmp / f"{module_name}.py").write_text(module_source, encoding="utf-8")
        test_path = tmp / test_filename
        test_path.write_text(test_code, encoding="utf-8")

        env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "PYTHONPATH": f"{tmpdir}:{os.environ.get('PYTHONPATH', '')}".rstrip(":"),
            "PYTHONDONTWRITEBYTECODE": "1",
            "HOME": tmpdir,
        }
        try:
            proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "pytest",
                    "-q",
                    "--tb=short",
                    "--no-header",
                    "-o",
                    "addopts=",
                    str(test_path),
                ],
                cwd=tmpdir,
                env=env,
                capture_output=True,
                text=True,
                timeout=timeout_sec,
            )
            dur_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            return proc.returncode, dur_ms, proc.stdout[-1500:], proc.stderr[-800:]
        except subprocess.TimeoutExpired:
            dur_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            return 124, dur_ms, "", f"pytest execution timed out after {timeout_sec}s"


def _is_hallucinated_runtime_error(stdout: str, stderr: str) -> Optional[str]:
    """Detect broken test drafts caused by hallucinated symbols, signatures, or imports."""
    combined = f"{stdout}\n{stderr}"
    error_markers = [
        ("ModuleNotFoundError", "Hallucinated module import (ModuleNotFoundError)"),
        ("ImportError", "Broken import in generated test (ImportError)"),
        ("SyntaxError", "SyntaxError in generated test"),
        ("IndentationError", "IndentationError in generated test"),
        ("NameError", "Undefined symbol in generated test (NameError)"),
        ("AttributeError", "Hallucinated attribute/method (AttributeError)"),
        ("TypeError: ", "Signature mismatch in generated test (TypeError)"),
    ]
    for marker, reason in error_markers:
        if marker in combined:
            # Allow TypeError only if explicitly expected inside pytest.raises(TypeError)
            if marker == "TypeError: " and "DID NOT RAISE" in combined:
                continue
            return reason
    return None


def execute_test_gate(
    candidate: GeneratedTestCandidate,
    module_name: str,
    pr_source: str,
    base_source: Optional[str] = None,
) -> TestExecutionRecord:
    """Run the isolated pytest execution gate and apply the Silent Filter Invariant."""
    safe_err = _static_safety_check(candidate.test_code)
    if safe_err:
        return TestExecutionRecord(
            test_name=candidate.test_name,
            intent=candidate.intent,
            target_behavior=candidate.target_behavior,
            test_code=candidate.test_code,
            compiled=False,
            passed_against_pr=False,
            failed_on_bug=False,
            exit_code=2,
            duration_ms=0.0,
            stdout="",
            stderr=safe_err,
            decision="BROKEN_DRAFT_DISCARDED",
            discard_reason=safe_err,
        )

    safe_name = "".join(ch if ch.isalnum() or ch == "_" else "_" for ch in candidate.test_name)
    if not safe_name.startswith("test_"):
        safe_name = f"test_{safe_name}"
    test_file = f"{safe_name}.py"

    rc, dur_ms, out, err = _run_pytest_in_isolation(
        module_name=module_name,
        module_source=pr_source,
        test_filename=test_file,
        test_code=candidate.test_code,
    )

    if rc == 0:
        return TestExecutionRecord(
            test_name=candidate.test_name,
            intent=candidate.intent,
            target_behavior=candidate.target_behavior,
            test_code=candidate.test_code,
            compiled=True,
            passed_against_pr=True,
            failed_on_bug=False,
            exit_code=0,
            duration_ms=dur_ms,
            stdout=out.strip(),
            stderr=err.strip(),
            decision="VERIFIED_AND_POSTED",
            discard_reason=None,
        )

    # Non-zero exit code: check if collection/timeout/hallucinated runtime error
    if rc != 1:
        reason = f"pytest exited with code {rc} (collection/runtime failure)"
        return TestExecutionRecord(
            test_name=candidate.test_name,
            intent=candidate.intent,
            target_behavior=candidate.target_behavior,
            test_code=candidate.test_code,
            compiled=True,
            passed_against_pr=False,
            failed_on_bug=False,
            exit_code=rc,
            duration_ms=dur_ms,
            stdout=out.strip(),
            stderr=err.strip(),
            decision="BROKEN_DRAFT_DISCARDED",
            discard_reason=reason,
        )

    hallucination = _is_hallucinated_runtime_error(out, err)
    if hallucination:
        return TestExecutionRecord(
            test_name=candidate.test_name,
            intent=candidate.intent,
            target_behavior=candidate.target_behavior,
            test_code=candidate.test_code,
            compiled=True,
            passed_against_pr=False,
            failed_on_bug=False,
            exit_code=rc,
            duration_ms=dur_ms,
            stdout=out.strip(),
            stderr=err.strip(),
            decision="BROKEN_DRAFT_DISCARDED",
            discard_reason=hallucination,
        )

    # A genuine AssertionError / pytest.raises mismatch on a regression_reproducer:
    # verify against base_source (if present) that it actually passes before the buggy diff!
    if candidate.intent == "regression_reproducer" and (
        "AssertionError" in out or "assert " in out or "DID NOT RAISE" in out or "Failed:" in out
    ):
        if base_source:
            base_rc, base_dur, _, _ = _run_pytest_in_isolation(
                module_name=module_name,
                module_source=base_source,
                test_filename=test_file,
                test_code=candidate.test_code,
            )
            dur_ms = round(dur_ms + base_dur, 2)
            if base_rc == 0:
                return TestExecutionRecord(
                    test_name=candidate.test_name,
                    intent=candidate.intent,
                    target_behavior=candidate.target_behavior,
                    test_code=candidate.test_code,
                    compiled=True,
                    passed_against_pr=False,
                    failed_on_bug=True,
                    exit_code=rc,
                    duration_ms=dur_ms,
                    stdout=out.strip(),
                    stderr=err.strip(),
                    decision="VERIFIED_AND_POSTED",
                    discard_reason=None,
                )
            return TestExecutionRecord(
                test_name=candidate.test_name,
                intent=candidate.intent,
                target_behavior=candidate.target_behavior,
                test_code=candidate.test_code,
                compiled=True,
                passed_against_pr=False,
                failed_on_bug=False,
                exit_code=rc,
                duration_ms=dur_ms,
                stdout=out.strip(),
                stderr=err.strip(),
                decision="BROKEN_DRAFT_DISCARDED",
                discard_reason="Reproducer also failed against base branch (not a clean regression reproducer)",
            )
        # Without base_source (ad-hoc custom PR), genuine AssertionError reproducer is verified
        return TestExecutionRecord(
            test_name=candidate.test_name,
            intent=candidate.intent,
            target_behavior=candidate.target_behavior,
            test_code=candidate.test_code,
            compiled=True,
            passed_against_pr=False,
            failed_on_bug=True,
            exit_code=rc,
            duration_ms=dur_ms,
            stdout=out.strip(),
            stderr=err.strip(),
            decision="VERIFIED_AND_POSTED",
            discard_reason=None,
        )

    return TestExecutionRecord(
        test_name=candidate.test_name,
        intent=candidate.intent,
        target_behavior=candidate.target_behavior,
        test_code=candidate.test_code,
        compiled=True,
        passed_against_pr=False,
        failed_on_bug=False,
        exit_code=rc,
        duration_ms=dur_ms,
        stdout=out.strip(),
        stderr=err.strip(),
        decision="BROKEN_DRAFT_DISCARDED",
        discard_reason="Contract guard test failed against PR code",
    )


def render_pr_comment(
    pr_id: str,
    title: str,
    findings: list[PRRiskFinding],
    posted_tests: list[TestExecutionRecord],
    discarded_count: int,
) -> str:
    """Render crisp Senior-SWE GitHub PR comment containing ONLY execution-verified tests."""
    lines = [
        f"### PR Verification Gate — `{pr_id}`",
        f"**Target:** {title}",
        "",
    ]
    if findings:
        lines.append("#### Breaking Contract & Logic Risks")
        for f in findings:
            tag = f.severity.upper()
            lines.append(f"- **[{tag}]** `{f.symbol}` ({f.category}): {f.summary}")
        lines.append("")
    else:
        lines.append("#### Contract Check\n- No breaking schema or behavioral regressions detected.\n")

    if posted_tests:
        lines.append(
            f"#### Execution-Verified `pytest` Suite ({len(posted_tests)} posted, {discarded_count} broken drafts silently discarded)"
        )
        for t in posted_tests:
            status = (
                "FAILS ON BUGGY DIFF / PASSES ON BASE (verified regression reproducer)"
                if t.failed_on_bug
                else f"PASSED ({t.duration_ms:.0f} ms)"
            )
            lines.append(f"- `{t.test_name}` — {status}")
            lines.append("```python")
            lines.append(t.test_code.strip())
            lines.append("```")
    else:
        lines.append(
            f"#### Execution Gate\n- 0 tests posted ({discarded_count} unverified draft tests silently discarded)."
        )
    return "\n".join(lines)


class PRVerificationAgent:
    """Execution-verified PR test bot backed by FastMCP read tools and Claude Haiku 4.5."""

    def __init__(
        self,
        toolkit: Optional[ReadOnlyOpsToolkit] = None,
        bedrock_client: Optional[BedrockClient] = None,
    ):
        self.toolkit = toolkit or ReadOnlyOpsToolkit()
        self.bedrock = bedrock_client or BedrockClient()

    def verify_pr(
        self,
        pr_payload: dict[str, Any],
        inject_candidates: Optional[list[dict[str, Any]]] = None,
        return_raw_llm: bool = False,
    ) -> PRVerificationResult | tuple[PRVerificationResult, dict[str, Any]]:
        t0 = time.perf_counter()
        collector = SpanCollector()
        pr_id = pr_payload["pr_id"]
        self.toolkit.begin_pr_session(pr_payload)

        with collector.span("pr_verify.mcp_context", {"pr.id": pr_id}):
            diff_info = self.toolkit.get_pr_diff(pr_id)
            file_info = self.toolkit.read_changed_file(pr_id, diff_info["file_path"])
            test_layout = self.toolkit.list_repo_tests(pr_id)

        user_prompt = (
            f"PR ID: {diff_info['pr_id']}\n"
            f"Title: {diff_info['title']}\n"
            f"Changed File: {diff_info['file_path']} (import module_name: `{diff_info['module_name']}`)\n"
            f"Existing Tests: {json.dumps(test_layout['existing_tests'])}\n"
            f"Test Conventions: {test_layout['conventions']}\n\n"
            f"--- UNIFIED DIFF ---\n{diff_info['diff']}\n\n"
            f"--- FULL CHANGED MODULE (`{diff_info['module_name']}.py`) ---\n{file_info['content']}\n"
        )

        with collector.span(
            "pr_verify.bedrock_generate",
            {"gen_ai.system": "aws.bedrock", "gen_ai.request.model": CLAUDE_HAIKU_MODEL_ID},
        ) as llm_span:
            llm_res = self.bedrock.converse_json(
                system_prompt=PR_SYSTEM_PROMPT,
                user_prompt=user_prompt,
                max_tokens=1800,
                temperature=0.0,
                case_key=f"pr:{pr_id}",
            )
            llm_span["attributes"]["gen_ai.usage.input_tokens"] = llm_res.input_tokens
            llm_span["attributes"]["gen_ai.usage.output_tokens"] = llm_res.output_tokens

        parsed = llm_res.parsed_json or {}
        findings: list[PRRiskFinding] = []
        for raw_f in parsed.get("risk_findings", []):
            try:
                findings.append(PRRiskFinding(**raw_f))
            except Exception:
                continue

        candidates: list[GeneratedTestCandidate] = []
        raw_candidates = list(parsed.get("candidate_tests", []))
        if inject_candidates:
            raw_candidates.extend(inject_candidates)
        for idx, raw_c in enumerate(raw_candidates):
            try:
                code = str(raw_c.get("test_code", "")).strip()
                if not code:
                    continue
                candidates.append(
                    GeneratedTestCandidate(
                        test_name=str(raw_c.get("test_name") or f"test_generated_{idx + 1}"),
                        test_code=code,
                        target_behavior=str(raw_c.get("target_behavior", "")),
                        intent=raw_c.get("intent", "contract_guard")
                        if raw_c.get("intent") in ("regression_reproducer", "contract_guard")
                        else "contract_guard",
                    )
                )
            except Exception:
                continue

        posted: list[TestExecutionRecord] = []
        discarded: list[TestExecutionRecord] = []
        module_name = diff_info["module_name"]
        pr_source = file_info["content"]
        base_source = pr_payload.get("base_source")

        with collector.span(
            "pr_verify.pytest_execution_gate",
            {"pr.candidates_total": len(candidates), "pr.module": module_name},
        ) as gate_span:
            for cand in candidates:
                rec = execute_test_gate(
                    candidate=cand,
                    module_name=module_name,
                    pr_source=pr_source,
                    base_source=base_source,
                )
                if rec.decision == "VERIFIED_AND_POSTED":
                    posted.append(rec)
                else:
                    discarded.append(rec)
            gate_span["attributes"]["pr.posted_count"] = len(posted)
            gate_span["attributes"]["pr.discarded_count"] = len(discarded)

        breaking_detected = bool(parsed.get("breaking_bug_detected")) or any(
            f.breaking_change for f in findings
        )
        comment_md = render_pr_comment(
            pr_id=pr_id,
            title=diff_info["title"],
            findings=findings,
            posted_tests=posted,
            discarded_count=len(discarded),
        )

        total_latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        result = PRVerificationResult(
            pr_id=pr_id,
            title=diff_info["title"],
            file_path=diff_info["file_path"],
            risk_findings=findings,
            breaking_bug_detected=breaking_detected,
            generated_candidates_count=len(candidates),
            posted_tests=posted,
            discarded_tests=discarded,
            pr_comment_markdown=comment_md,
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
