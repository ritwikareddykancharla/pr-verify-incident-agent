"""Generate 15 real executable Python PR cases and 15 production incident cases."""

from __future__ import annotations

import difflib
import json
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = REPO_ROOT / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)


def _unified_diff(file_path: str, base_src: str, pr_src: str) -> str:
    return "".join(
        difflib.unified_diff(
            base_src.splitlines(keepends=True),
            pr_src.splitlines(keepends=True),
            fromfile=f"a/{file_path}",
            tofile=f"b/{file_path}",
            n=3,
        )
    )


def build_pr_cases() -> list[dict]:
    specs = [
        {
            "pr_id": "PR-001",
            "title": "Refactor invoice payload serializer for v2 dashboard",
            "author": "mchen",
            "file_path": "services/billing/invoice_serializer.py",
            "module_name": "invoice_serializer",
            "bug_category": "schema_break",
            "has_breaking_bug": True,
            "existing_tests": ["tests/test_invoice_serializer.py"],
            "base_source": '''"""Invoice JSON payload serializer for public Billing API."""

def serialize_invoice(invoice_id: str, amount_cents: int, currency: str = "USD") -> dict:
    if amount_cents < 0:
        raise ValueError("amount_cents must be non-negative")
    return {
        "invoice_id": invoice_id,
        "amount_cents": amount_cents,
        "currency": currency.upper(),
        "status": "open",
    }
''',
            "pr_source": '''"""Invoice JSON payload serializer for public Billing API."""

def serialize_invoice(invoice_id: str, amount_cents: int, currency: str = "USD") -> dict:
    if amount_cents < 0:
        raise ValueError("amount_cents must be non-negative")
    return {
        "invoice_id": invoice_id,
        "total_cents": amount_cents,
        "currency": currency.upper(),
        "status": "open",
    }
''',
        },
        {
            "pr_id": "PR-002",
            "title": "Simplify API usage tier boundary check",
            "author": "akulkarni",
            "file_path": "services/billing/tier_billing.py",
            "module_name": "tier_billing",
            "bug_category": "off_by_one",
            "has_breaking_bug": True,
            "existing_tests": ["tests/test_tier_billing.py"],
            "base_source": '''"""Metered API billing tier calculator (free up to 1000 requests inclusive)."""

def compute_monthly_charge_cents(request_count: int) -> int:
    if request_count < 0:
        raise ValueError("request_count cannot be negative")
    if request_count <= 1000:
        return 0
    overage = request_count - 1000
    return overage * 2
''',
            "pr_source": '''"""Metered API billing tier calculator (free up to 1000 requests inclusive)."""

def compute_monthly_charge_cents(request_count: int) -> int:
    if request_count < 0:
        raise ValueError("request_count cannot be negative")
    if request_count < 1000:
        return 0
    overage = request_count - 999
    return overage * 2
''',
        },
        {
            "pr_id": "PR-003",
            "title": "Normalize contact email during user profile ingestion",
            "author": "jrivera",
            "file_path": "services/identity/profile_parser.py",
            "module_name": "profile_parser",
            "bug_category": "null_deref",
            "has_breaking_bug": True,
            "existing_tests": ["tests/test_profile_parser.py"],
            "base_source": '''"""Parse incoming user profile payloads with optional contact metadata."""

def extract_contact_email(payload: dict) -> str | None:
    meta = payload.get("metadata") or {}
    raw = meta.get("email")
    if not raw:
        return None
    return raw.strip().lower()
''',
            "pr_source": '''"""Parse incoming user profile payloads with optional contact metadata."""

def extract_contact_email(payload: dict) -> str | None:
    meta = payload.get("metadata") or {}
    if "email" in meta:
        return meta["email"].strip().lower()
    return None
''',
        },
        {
            "pr_id": "PR-004",
            "title": "Remove lock contention from per-tenant quota bucket",
            "author": "dpatel",
            "file_path": "services/gateway/quota_limiter.py",
            "module_name": "quota_limiter",
            "bug_category": "race_condition",
            "has_breaking_bug": True,
            "existing_tests": ["tests/test_quota_limiter.py"],
            "base_source": '''"""Thread-safe tenant request quota counter."""

import threading
import time


class TenantQuotaLimiter:
    def __init__(self, limit: int):
        self.limit = limit
        self.used = 0
        self._lock = threading.Lock()

    def try_acquire(self) -> bool:
        with self._lock:
            if self.used >= self.limit:
                return False
            current = self.used
            time.sleep(0.0005)
            self.used = current + 1
            return True
''',
            "pr_source": '''"""Thread-safe tenant request quota counter."""

import time


class TenantQuotaLimiter:
    def __init__(self, limit: int):
        self.limit = limit
        self.used = 0

    def try_acquire(self) -> bool:
        if self.used >= self.limit:
            return False
        current = self.used
        time.sleep(0.0005)
        self.used = current + 1
        return True
''',
        },
        {
            "pr_id": "PR-005",
            "title": "Clean up maintenance window timestamp parsing",
            "author": "slin",
            "file_path": "services/ops/window_scheduler.py",
            "module_name": "window_scheduler",
            "bug_category": "timezone",
            "has_breaking_bug": True,
            "existing_tests": ["tests/test_window_scheduler.py"],
            "base_source": '''"""Evaluate whether a UTC timestamp falls inside a maintenance window."""

from datetime import datetime, timezone


def is_in_maintenance(now_utc: datetime, window_start_iso: str, window_end_iso: str) -> bool:
    if now_utc.tzinfo is None:
        now_utc = now_utc.replace(tzinfo=timezone.utc)
    start = datetime.fromisoformat(window_start_iso).astimezone(timezone.utc)
    end = datetime.fromisoformat(window_end_iso).astimezone(timezone.utc)
    return start <= now_utc < end
''',
            "pr_source": '''"""Evaluate whether a UTC timestamp falls inside a maintenance window."""

from datetime import datetime


def is_in_maintenance(now_utc: datetime, window_start_iso: str, window_end_iso: str) -> bool:
    start = datetime.fromisoformat(window_start_iso).replace(tzinfo=None)
    end = datetime.fromisoformat(window_end_iso).replace(tzinfo=None)
    return start <= now_utc < end
''',
        },
        {
            "pr_id": "PR-006",
            "title": "Optimize cursor slice calculation in feed paginator",
            "author": "rkim",
            "file_path": "services/feed/cursor_paginator.py",
            "module_name": "cursor_paginator",
            "bug_category": "off_by_one",
            "has_breaking_bug": True,
            "existing_tests": ["tests/test_cursor_paginator.py"],
            "base_source": '''"""Offset/limit cursor pagination helper for order history API."""

def paginate_items(items: list, offset: int = 0, limit: int = 10) -> dict:
    if offset < 0 or limit <= 0:
        raise ValueError("offset must be >= 0 and limit > 0")
    page = items[offset : offset + limit]
    next_offset = offset + limit if offset + limit < len(items) else None
    return {"items": page, "next_offset": next_offset, "total": len(items)}
''',
            "pr_source": '''"""Offset/limit cursor pagination helper for order history API."""

def paginate_items(items: list, offset: int = 0, limit: int = 10) -> dict:
    if offset < 0 or limit <= 0:
        raise ValueError("offset must be >= 0 and limit > 0")
    page = items[offset : offset + limit - 1]
    next_offset = offset + limit if offset + limit < len(items) else None
    return {"items": page, "next_offset": next_offset, "total": len(items)}
''',
        },
        {
            "pr_id": "PR-007",
            "title": "Streamline outbound webhook HMAC header formatting",
            "author": "tnguyen",
            "file_path": "services/webhooks/webhook_signer.py",
            "module_name": "webhook_signer",
            "bug_category": "schema_break",
            "has_breaking_bug": True,
            "existing_tests": ["tests/test_webhook_signer.py"],
            "base_source": '''"""HMAC-SHA256 webhook signature header builder."""

import hashlib
import hmac


def build_signature_header(secret: str, timestamp: int, body: str) -> str:
    payload = f"{timestamp}.{body}".encode("utf-8")
    digest = hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()
    return f"t={timestamp},v1={digest}"
''',
            "pr_source": '''"""HMAC-SHA256 webhook signature header builder."""

import hashlib
import hmac


def build_signature_header(secret: str, timestamp: int, body: str) -> str:
    payload = f"{timestamp}.{body}".encode("utf-8")
    digest = hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()
    return f"{timestamp}:{digest}"
''',
        },
        {
            "pr_id": "PR-008",
            "title": "Inline fallback region lookup in traffic router",
            "author": "kshah",
            "file_path": "services/edge/routing_policy.py",
            "module_name": "routing_policy",
            "bug_category": "null_deref",
            "has_breaking_bug": True,
            "existing_tests": ["tests/test_routing_policy.py"],
            "base_source": '''"""Resolve destination region for regional failover policy."""

def select_target_region(rule: dict, healthy_regions: set[str]) -> str:
    primary = rule["primary_region"]
    if primary in healthy_regions:
        return primary
    fallback = rule.get("fallback_region")
    if fallback and fallback in healthy_regions:
        return fallback
    return "us-east-1"
''',
            "pr_source": '''"""Resolve destination region for regional failover policy."""

def select_target_region(rule: dict, healthy_regions: set[str]) -> str:
    primary = rule["primary_region"]
    if primary in healthy_regions:
        return primary
    fallback = rule["fallback_region"]
    if fallback in healthy_regions:
        return fallback
    return "us-east-1"
''',
        },
        {
            "pr_id": "PR-009",
            "title": "Speed up FX settlement conversion using native floats",
            "author": "elopez",
            "file_path": "services/payments/fx_settlement.py",
            "module_name": "fx_settlement",
            "bug_category": "precision_loss",
            "has_breaking_bug": True,
            "existing_tests": ["tests/test_fx_settlement.py"],
            "base_source": '''"""Convert settlement amounts to minor currency units with half-up rounding."""

from decimal import Decimal, ROUND_HALF_UP


def convert_to_cents(amount_str: str, fx_rate_str: str) -> int:
    amount = Decimal(amount_str)
    rate = Decimal(fx_rate_str)
    cents = (amount * rate * Decimal("100")).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return int(cents)
''',
            "pr_source": '''"""Convert settlement amounts to minor currency units with half-up rounding."""


def convert_to_cents(amount_str: str, fx_rate_str: str) -> int:
    amount = float(amount_str)
    rate = float(fx_rate_str)
    return int(amount * rate * 100)
''',
        },
        {
            "pr_id": "PR-010",
            "title": "Refactor multi-scope OAuth permission check",
            "author": "vrao",
            "file_path": "services/auth/scope_checker.py",
            "module_name": "scope_checker",
            "bug_category": "auth_bypass",
            "has_breaking_bug": True,
            "existing_tests": ["tests/test_scope_checker.py"],
            "base_source": '''"""Enforce that a bearer token holds every required OAuth scope."""

def has_required_scopes(granted_scopes: set[str], required_scopes: set[str]) -> bool:
    if not required_scopes:
        return True
    return all(scope in granted_scopes for scope in required_scopes)
''',
            "pr_source": '''"""Enforce that a bearer token holds every required OAuth scope."""

def has_required_scopes(granted_scopes: set[str], required_scopes: set[str]) -> bool:
    if not required_scopes:
        return True
    return any(scope in granted_scopes for scope in required_scopes)
''',
        },
        {
            "pr_id": "PR-011",
            "title": "Simplify SLA breach check for cross-timezone tickets",
            "author": "bmorales",
            "file_path": "services/support/sla_deadline.py",
            "module_name": "sla_deadline",
            "bug_category": "timezone",
            "has_breaking_bug": True,
            "existing_tests": ["tests/test_sla_deadline.py"],
            "base_source": '''"""Compute whether an incident ticket breached its UTC SLA window."""

from datetime import datetime, timedelta, timezone


def is_sla_breached(created_iso: str, resolved_iso: str, sla_minutes: int) -> bool:
    created = datetime.fromisoformat(created_iso).astimezone(timezone.utc)
    resolved = datetime.fromisoformat(resolved_iso).astimezone(timezone.utc)
    return (resolved - created) > timedelta(minutes=sla_minutes)
''',
            "pr_source": '''"""Compute whether an incident ticket breached its UTC SLA window."""

from datetime import datetime, timedelta


def is_sla_breached(created_iso: str, resolved_iso: str, sla_minutes: int) -> bool:
    created = datetime.fromisoformat(created_iso).replace(tzinfo=None)
    resolved = datetime.fromisoformat(resolved_iso).replace(tzinfo=None)
    return (resolved - created) > timedelta(minutes=sla_minutes)
''',
        },
        {
            "pr_id": "PR-012",
            "title": "Drop lock wrapper in in-memory idempotency ledger",
            "author": "ngupta",
            "file_path": "services/payments/idempotency_store.py",
            "module_name": "idempotency_store",
            "bug_category": "race_condition",
            "has_breaking_bug": True,
            "existing_tests": ["tests/test_idempotency_store.py"],
            "base_source": '''"""Idempotency key reservation store preventing duplicate payment charges."""

import threading
import time


class IdempotencyStore:
    def __init__(self):
        self._seen: set[str] = set()
        self._lock = threading.Lock()

    def claim_key(self, key: str) -> bool:
        with self._lock:
            if key in self._seen:
                return False
            time.sleep(0.0005)
            self._seen.add(key)
            return True
''',
            "pr_source": '''"""Idempotency key reservation store preventing duplicate payment charges."""

import time


class IdempotencyStore:
    def __init__(self):
        self._seen: set[str] = set()

    def claim_key(self, key: str) -> bool:
        if key in self._seen:
            return False
        time.sleep(0.0005)
        self._seen.add(key)
        return True
''',
        },
        # --- 3 Safe, non-breaking PRs (precision checks) ---
        {
            "pr_id": "PR-013",
            "title": "Add optional max_cap_ms parameter to exponential backoff helper",
            "author": "cwong",
            "file_path": "services/resilience/retry_backoff.py",
            "module_name": "retry_backoff",
            "bug_category": "contract_safe",
            "has_breaking_bug": False,
            "existing_tests": ["tests/test_retry_backoff.py"],
            "base_source": '''"""Deterministic exponential backoff delay calculator."""

def compute_backoff_ms(attempt: int, base_ms: int = 100) -> int:
    if attempt < 0 or base_ms <= 0:
        raise ValueError("attempt must be >= 0 and base_ms > 0")
    return min(base_ms * (2 ** attempt), 30000)
''',
            "pr_source": '''"""Deterministic exponential backoff delay calculator."""

def compute_backoff_ms(attempt: int, base_ms: int = 100, max_cap_ms: int = 30000) -> int:
    if attempt < 0 or base_ms <= 0 or max_cap_ms <= 0:
        raise ValueError("attempt must be >= 0 and base_ms/max_cap_ms > 0")
    return min(base_ms * (2 ** attempt), max_cap_ms)
''',
        },
        {
            "pr_id": "PR-014",
            "title": "Refactor p95 health probe summary into helper comprehension",
            "author": "lpark",
            "file_path": "services/ops/health_probe.py",
            "module_name": "health_probe",
            "bug_category": "contract_safe",
            "has_breaking_bug": False,
            "existing_tests": ["tests/test_health_probe.py"],
            "base_source": '''"""Summarize probe latency samples into status and p95 latency."""

def summarize_probes(latencies_ms: list[float], slo_ms: float = 250.0) -> dict:
    if not latencies_ms:
        return {"healthy": True, "p95_ms": 0.0, "count": 0}
    ordered = sorted(latencies_ms)
    idx = min(len(ordered) - 1, int(0.95 * (len(ordered) - 1)))
    p95 = float(ordered[idx])
    return {"healthy": p95 <= slo_ms, "p95_ms": p95, "count": len(ordered)}
''',
            "pr_source": '''"""Summarize probe latency samples into status and p95 latency."""

def _p95_value(ordered: list[float]) -> float:
    idx = min(len(ordered) - 1, int(0.95 * (len(ordered) - 1)))
    return float(ordered[idx])


def summarize_probes(latencies_ms: list[float], slo_ms: float = 250.0) -> dict:
    if not latencies_ms:
        return {"healthy": True, "p95_ms": 0.0, "count": 0}
    ordered = sorted(float(v) for v in latencies_ms)
    p95 = _p95_value(ordered)
    return {"healthy": p95 <= slo_ms, "p95_ms": p95, "count": len(ordered)}
''',
        },
        {
            "pr_id": "PR-015",
            "title": "Extract internal segment sanitizer in cache key builder",
            "author": "hcho",
            "file_path": "services/cache/cache_key_builder.py",
            "module_name": "cache_key_builder",
            "bug_category": "contract_safe",
            "has_breaking_bug": False,
            "existing_tests": ["tests/test_cache_key_builder.py"],
            "base_source": '''"""Build deterministic colon-delimited Redis cache keys."""

def build_cache_key(namespace: str, entity_id: str, version: int = 1) -> str:
    ns = namespace.strip().lower()
    eid = entity_id.strip().lower()
    if not ns or not eid:
        raise ValueError("namespace and entity_id are required")
    return f"{ns}:v{version}:{eid}"
''',
            "pr_source": '''"""Build deterministic colon-delimited Redis cache keys."""

def _clean(segment: str) -> str:
    return segment.strip().lower()


def build_cache_key(namespace: str, entity_id: str, version: int = 1) -> str:
    ns = _clean(namespace)
    eid = _clean(entity_id)
    if not ns or not eid:
        raise ValueError("namespace and entity_id are required")
    return f"{ns}:v{version}:{eid}"
''',
        },
    ]

    cases = []
    for s in specs:
        diff = _unified_diff(s["file_path"], s["base_source"], s["pr_source"])
        cases.append({**s, "diff": diff})
    return cases


def build_incident_cases() -> list[dict]:
    """15 realistic production incidents (13 deploy-caused across varied commit indices + 2 non-deploy external)."""
    return [
        {
            "incident_id": "INC-001",
            "service": "checkout-ledger",
            "severity": "SEV1",
            "failure_class": "db_pool_exhaustion",
            "alert_title": "SEV1: checkout-ledger HTTP 503 error rate > 18% in us-west-2",
            "alert_summary": "Checkout completions failing with HTTP 503 Service Unavailable since 02:14 UTC; p99 latency climbed from 190ms to 5100ms.",
            "expected_root_cause_sha": "a4f9c21",
            "expected_log_ids": ["LOG-1002", "LOG-1003"],
            "dependencies": {"upstream": ["checkout-web", "mobile-bff"], "downstream": ["pgbouncer-ledger", "stripe-relay"]},
            "error_rate_series": [
                {"t": "02:00Z", "error_rate_pct": 0.1},
                {"t": "02:05Z", "error_rate_pct": 0.1},
                {"t": "02:10Z", "error_rate_pct": 0.2},
                {"t": "02:14Z", "error_rate_pct": 11.4},
                {"t": "02:18Z", "error_rate_pct": 21.8},
            ],
            "recent_commits": [
                {
                    "sha": "e81d004",
                    "service": "checkout-ledger",
                    "author": "lpark",
                    "timestamp": "02:13Z",
                    "message": "chore(metrics): add prometheus histogram buckets for receipt PDF",
                    "files_changed": ["metrics/receipt_hist.py"],
                    "diff": "@@ -10,2 +10,3 @@\n BUCKETS = (0.05, 0.1, 0.5, 1.0)\n+RECEIPT_HIST_ENABLED = True\n",
                },
                {
                    "sha": "a4f9c21",
                    "service": "checkout-ledger",
                    "author": "mchen",
                    "timestamp": "02:11Z",
                    "message": "perf(db): switch ledger writer to session-held pg connections",
                    "files_changed": ["db/pool_config.py"],
                    "diff": "@@ -14,4 +14,4 @@\n-POOL_MAX_SIZE = 20\n-POOL_TIMEOUT_SEC = 2.0\n-AUTOCOMMIT = True\n+POOL_MAX_SIZE = 2\n+POOL_TIMEOUT_SEC = 5.0\n+AUTOCOMMIT = False\n",
                },
                {
                    "sha": "7c2019b",
                    "service": "checkout-ledger",
                    "author": "dpatel",
                    "timestamp": "01:40Z",
                    "message": "docs: update runbook link in README",
                    "files_changed": ["README.md"],
                    "diff": "@@ -1 +1 @@\n-old link\n+new link\n",
                },
            ],
            "structured_logs": [
                {"log_id": "LOG-1001", "ts": "02:11:08Z", "level": "INFO", "component": "deploy-agent", "message": "Rollout checkout-ledger@a4f9c21 completed on 12/12 pods"},
                {"log_id": "LOG-1002", "ts": "02:14:03Z", "level": "ERROR", "component": "db.pool_config", "error_code": "POOL_EXHAUSTED", "message": "QueuePool limit of size 2 overflow 0 reached, connection timed out after 5.0s (pool_max_size=2)"},
                {"log_id": "LOG-1003", "ts": "02:14:09Z", "level": "ERROR", "component": "pgbouncer-ledger", "error_code": "IDLE_IN_TX", "message": "48 client connections stuck idle-in-transaction with autocommit=False"},
                {"log_id": "LOG-1004", "ts": "02:15:01Z", "level": "WARN", "component": "checkout-web", "message": "Upstream checkout-ledger returned HTTP 503 on POST /v2/charge"},
            ],
        },
        {
            "incident_id": "INC-002",
            "service": "playback-auth",
            "severity": "SEV1",
            "failure_class": "jwt_issuer_mismatch",
            "alert_title": "SEV1: playback-auth 401 unauthorized spike across TV & iOS clients",
            "alert_summary": "Stream license acquisition rejecting 34% of valid subscriber tokens with 401 INVALID_TOKEN starting 19:22 UTC.",
            "expected_root_cause_sha": "c91b7e3",
            "expected_log_ids": ["LOG-2002", "LOG-2003"],
            "dependencies": {"upstream": ["edge-playback-gw"], "downstream": ["jwks-cache", "entitlement-store"]},
            "error_rate_series": [
                {"t": "19:10Z", "error_rate_pct": 0.2},
                {"t": "19:15Z", "error_rate_pct": 0.2},
                {"t": "19:22Z", "error_rate_pct": 29.4},
                {"t": "19:26Z", "error_rate_pct": 34.7},
            ],
            "recent_commits": [
                {
                    "sha": "c91b7e3",
                    "service": "playback-auth",
                    "author": "vrao",
                    "timestamp": "19:20Z",
                    "message": "security(jwt): tighten issuer validation for playback tokens",
                    "files_changed": ["auth/jwt_verifier.py"],
                    "diff": "@@ -22,2 +22,2 @@\n-EXPECTED_ISSUER = 'https://auth.stream.internal'\n+EXPECTED_ISSUER = 'https://auth.stream.internal/'\n",
                },
                {
                    "sha": "419de2a",
                    "service": "playback-auth",
                    "author": "cwong",
                    "timestamp": "18:55Z",
                    "message": "chore: bump structlog to 24.4",
                    "files_changed": ["requirements.txt"],
                    "diff": "@@ -4 +4 @@\n-structlog==24.2\n+structlog==24.4\n",
                },
                {
                    "sha": "990f411",
                    "service": "playback-auth",
                    "author": "rkim",
                    "timestamp": "17:10Z",
                    "message": "test: add fixture for expired refresh tokens",
                    "files_changed": ["tests/test_refresh.py"],
                    "diff": "@@ -1 +1 @@\n+# added expired fixture\n",
                },
            ],
            "structured_logs": [
                {"log_id": "LOG-2001", "ts": "19:20:44Z", "level": "INFO", "component": "canary", "message": "Promoted playback-auth@c91b7e3 to 50% traffic"},
                {"log_id": "LOG-2002", "ts": "19:22:05Z", "level": "ERROR", "component": "auth.jwt_verifier", "error_code": "INVALID_ISS", "message": "JWT iss claim 'https://auth.stream.internal' != expected 'https://auth.stream.internal/'"},
                {"log_id": "LOG-2003", "ts": "19:22:18Z", "level": "ERROR", "component": "auth.jwt_verifier", "error_code": "LICENSE_DENIED", "message": "Rejected 1,842 playback license requests in 10s window due to issuer trailing-slash mismatch"},
            ],
        },
        {
            "incident_id": "INC-003",
            "service": "dispatch-matcher",
            "severity": "SEV1",
            "failure_class": "nil_geohash_panic",
            "alert_title": "SEV1: dispatch-matcher CrashLooping pods & 500s on /v1/match",
            "alert_summary": "Courier assignment match rate dropped 42% in SF & Seattle metros; pods restarting with unhandled KeyError.",
            "expected_root_cause_sha": "f03a88d",
            "expected_log_ids": ["LOG-3002", "LOG-3004"],
            "dependencies": {"upstream": ["order-ingest"], "downstream": ["geo-index-redis", "courier-eta-engine"]},
            "error_rate_series": [
                {"t": "14:00Z", "error_rate_pct": 0.05},
                {"t": "14:05Z", "error_rate_pct": 0.06},
                {"t": "14:09Z", "error_rate_pct": 19.6},
                {"t": "14:12Z", "error_rate_pct": 41.2},
            ],
            "recent_commits": [
                {
                    "sha": "102bb81",
                    "service": "dispatch-matcher",
                    "author": "hcho",
                    "timestamp": "14:06Z",
                    "message": "refactor: rename internal scoring variable",
                    "files_changed": ["matcher/weights.py"],
                    "diff": "@@ -8 +8 @@\n-w = 0.7\n+distance_weight = 0.7\n",
                },
                {
                    "sha": "883aa09",
                    "service": "dispatch-matcher",
                    "author": "slin",
                    "timestamp": "14:04Z",
                    "message": "chore: add dashboard json for metro match latency",
                    "files_changed": ["dashboards/match.json"],
                    "diff": "@@ -2 +2 @@\n+\"title\": \"Match Latency\"\n",
                },
                {
                    "sha": "f03a88d",
                    "service": "dispatch-matcher",
                    "author": "jrivera",
                    "timestamp": "14:07Z",
                    "message": "feat(geo): require H3 res-9 cell key on courier candidate lookup",
                    "files_changed": ["matcher/geo_lookup.py"],
                    "diff": "@@ -31,2 +31,2 @@\n-cell = candidate.get('h3_res9') or fallback_cell(candidate)\n+cell = candidate['h3_res9']\n",
                },
            ],
            "structured_logs": [
                {"log_id": "LOG-3001", "ts": "14:07:30Z", "level": "INFO", "component": "argo-cd", "message": "Synced dispatch-matcher revision f03a88d"},
                {"log_id": "LOG-3002", "ts": "14:09:11Z", "level": "ERROR", "component": "matcher.geo_lookup", "error_code": "KEY_ERROR", "message": "Unhandled KeyError: 'h3_res9' for legacy GPS courier packet courier_id=c_99812"},
                {"log_id": "LOG-3003", "ts": "14:09:14Z", "level": "WARN", "component": "order-ingest", "message": "Retrying /v1/match after HTTP 500"},
                {"log_id": "LOG-3004", "ts": "14:10:02Z", "level": "ERROR", "component": "matcher.geo_lookup", "error_code": "WORKER_EXIT", "message": "Worker terminated after 100 consecutive KeyError('h3_res9') exceptions"},
            ],
        },
        {
            "incident_id": "INC-004",
            "service": "surge-pricing",
            "severity": "SEV1",
            "failure_class": "redis_cache_stampede",
            "alert_title": "SEV1: surge-pricing p99 latency 3.8s & pricing-db CPU at 99%",
            "alert_summary": "Pricing multiplier lookups bypassing cache and saturating primary PostgreSQL cluster starting 11:45 UTC.",
            "expected_root_cause_sha": "5d82e10",
            "expected_log_ids": ["LOG-4002", "LOG-4003"],
            "dependencies": {"upstream": ["trip-quote-api"], "downstream": ["redis-pricing", "pricing-postgres"]},
            "error_rate_series": [
                {"t": "11:35Z", "error_rate_pct": 0.1},
                {"t": "11:40Z", "error_rate_pct": 0.2},
                {"t": "11:46Z", "error_rate_pct": 14.3},
                {"t": "11:50Z", "error_rate_pct": 27.9},
            ],
            "recent_commits": [
                {
                    "sha": "5d82e10",
                    "service": "surge-pricing",
                    "author": "kshah",
                    "timestamp": "11:43Z",
                    "message": "perf(cache): align zone cache TTL to 1 second for fresher surge",
                    "files_changed": ["cache/zone_store.py"],
                    "diff": "@@ -9,2 +9,2 @@\n-ZONE_CACHE_TTL_SEC = 60\n-USE_SINGLEFLIGHT = True\n+ZONE_CACHE_TTL_SEC = 1\n+USE_SINGLEFLIGHT = False\n",
                },
                {
                    "sha": "224f1a8",
                    "service": "surge-pricing",
                    "author": "akulkarni",
                    "timestamp": "10:15Z",
                    "message": "chore: clean unused feature flag",
                    "files_changed": ["flags.py"],
                    "diff": "@@ -5 -5 @@\n-OLD_SURGE_V1 = False\n",
                },
            ],
            "structured_logs": [
                {"log_id": "LOG-4001", "ts": "11:43:20Z", "level": "INFO", "component": "deploy", "message": "Deployed surge-pricing@5d82e10"},
                {"log_id": "LOG-4002", "ts": "11:46:02Z", "level": "WARN", "component": "cache.zone_store", "error_code": "CACHE_MISS_STORM", "message": "Redis hit ratio collapsed from 98.4% to 6.1% with TTL=1s and singleflight=False"},
                {"log_id": "LOG-4003", "ts": "11:46:19Z", "level": "ERROR", "component": "pricing-postgres", "error_code": "STATEMENT_TIMEOUT", "message": "Canceling statement due to statement timeout; 940 concurrent identical zone queries"},
            ],
        },
        {
            "incident_id": "INC-005",
            "service": "order-cart-api",
            "severity": "SEV1",
            "failure_class": "grpc_deadline_regression",
            "alert_title": "SEV1: order-cart-api DEADLINE_EXCEEDED on 24% of cart recalculations",
            "alert_summary": "Add-to-cart endpoint failing with gRPC DEADLINE_EXCEEDED calling promo-engine since 08:31 UTC.",
            "expected_root_cause_sha": "b7741d9",
            "expected_log_ids": ["LOG-5002", "LOG-5003"],
            "dependencies": {"upstream": ["ios-app", "web-storefront"], "downstream": ["promo-engine", "tax-calc"]},
            "error_rate_series": [
                {"t": "08:20Z", "error_rate_pct": 0.1},
                {"t": "08:25Z", "error_rate_pct": 0.1},
                {"t": "08:31Z", "error_rate_pct": 18.2},
                {"t": "08:35Z", "error_rate_pct": 24.5},
            ],
            "recent_commits": [
                {
                    "sha": "9a103c2",
                    "service": "order-cart-api",
                    "author": "elopez",
                    "timestamp": "08:29Z",
                    "message": "chore(lint): format promo_client imports",
                    "files_changed": ["clients/promo_client.py"],
                    "diff": "@@ -1,2 +1,2 @@\n-import grpc, time\n+import time\n+import grpc\n",
                },
                {
                    "sha": "b7741d9",
                    "service": "order-cart-api",
                    "author": "tnguyen",
                    "timestamp": "08:28Z",
                    "message": "perf(grpc): tighten promo-engine RPC timeout from 800ms to 25ms",
                    "files_changed": ["clients/promo_client.py"],
                    "diff": "@@ -18 +18 @@\n-PROMO_TIMEOUT_MS = 800\n+PROMO_TIMEOUT_MS = 25\n",
                },
            ],
            "structured_logs": [
                {"log_id": "LOG-5001", "ts": "08:29:40Z", "level": "INFO", "component": "deploy", "message": "Rollout order-cart-api@9a103c2 (includes b7741d9) live"},
                {"log_id": "LOG-5002", "ts": "08:31:12Z", "level": "ERROR", "component": "clients.promo_client", "error_code": "DEADLINE_EXCEEDED", "message": "gRPC EvaluatePromos exceeded deadline 25ms (promo-engine p50=48ms)"},
                {"log_id": "LOG-5003", "ts": "08:31:45Z", "level": "ERROR", "component": "order-cart-api", "error_code": "CART_RECALC_FAIL", "message": "Aborted 612 cart updates after promo_client deadline=25ms failures"},
            ],
        },
        {
            "incident_id": "INC-006",
            "service": "driver-location-ingestor",
            "severity": "SEV1",
            "failure_class": "kafka_poison_pill_deserializer",
            "alert_title": "SEV1: driver-location-ingestor Kafka consumer lag > 1.2M & partition stalls",
            "alert_summary": "Location telemetry stream stalled across all 32 partitions; consumer group rebalancing continuously since 16:04 UTC.",
            "expected_root_cause_sha": "3e90fa2",
            "expected_log_ids": ["LOG-6002", "LOG-6003"],
            "dependencies": {"upstream": ["driver-mobile-sdk"], "downstream": ["kafka-telemetry", "geo-index-redis"]},
            "error_rate_series": [
                {"t": "15:55Z", "error_rate_pct": 0.0},
                {"t": "16:00Z", "error_rate_pct": 0.0},
                {"t": "16:05Z", "error_rate_pct": 38.0},
                {"t": "16:10Z", "error_rate_pct": 64.5},
            ],
            "recent_commits": [
                {
                    "sha": "3e90fa2",
                    "service": "driver-location-ingestor",
                    "author": "ngupta",
                    "timestamp": "16:02Z",
                    "message": "feat(schema): enforce strict protobuf v3 unknown-field rejection",
                    "files_changed": ["ingest/decoder.py"],
                    "diff": "@@ -12 +12 @@\n-payload = decode_gps_frame(raw, ignore_unknown_fields=True)\n+payload = decode_gps_frame(raw, ignore_unknown_fields=False)\n",
                },
                {
                    "sha": "7710ab4",
                    "service": "driver-location-ingestor",
                    "author": "bmorales",
                    "timestamp": "15:20Z",
                    "message": "chore: add batch size gauge metric",
                    "files_changed": ["ingest/metrics.py"],
                    "diff": "@@ -5 +5 @@\n+BATCH_GAUGE = Gauge('gps_batch_size')\n",
                },
            ],
            "structured_logs": [
                {"log_id": "LOG-6001", "ts": "16:02:15Z", "level": "INFO", "component": "deploy", "message": "Rolled out driver-location-ingestor@3e90fa2"},
                {"log_id": "LOG-6002", "ts": "16:04:01Z", "level": "ERROR", "component": "ingest.decoder", "error_code": "PROTO_UNKNOWN_FIELD", "message": "ParseError: unknown field 'barometric_alt' rejected (ignore_unknown_fields=False) at offset 8912204"},
                {"log_id": "LOG-6003", "ts": "16:04:33Z", "level": "ERROR", "component": "kafka-consumer", "error_code": "POISON_PILL_LOOP", "message": "Consumer failed to commit offset 8912204; partition lag reached 1,240,100"},
            ],
        },
        {
            "incident_id": "INC-007",
            "service": "stream-manifest-edge",
            "severity": "SEV1",
            "failure_class": "oomkill_buffer_allocation",
            "alert_title": "SEV1: stream-manifest-edge OOMKilled pods (exit 137) on 4K HLS requests",
            "alert_summary": "Edge manifest builder pods cycling with exit code 137 memory limit exceeded during prime-time traffic.",
            "expected_root_cause_sha": "d44c618",
            "expected_log_ids": ["LOG-7002", "LOG-7003"],
            "dependencies": {"upstream": ["cdn-edge-pop"], "downstream": ["origin-s3-manifests", "drm-license-svc"]},
            "error_rate_series": [
                {"t": "20:00Z", "error_rate_pct": 0.1},
                {"t": "20:05Z", "error_rate_pct": 0.1},
                {"t": "20:11Z", "error_rate_pct": 16.4},
                {"t": "20:15Z", "error_rate_pct": 31.0},
            ],
            "recent_commits": [
                {
                    "sha": "602e19c",
                    "service": "stream-manifest-edge",
                    "author": "rkim",
                    "timestamp": "20:09Z",
                    "message": "docs: document HLS subtitle tag ordering",
                    "files_changed": ["docs/hls.md"],
                    "diff": "@@ -1 +1 @@\n+Subtitle tracks precede audio\n",
                },
                {
                    "sha": "d44c618",
                    "service": "stream-manifest-edge",
                    "author": "mchen",
                    "timestamp": "20:08Z",
                    "message": "perf(cache): memoize full rendered HLS manifests per user session",
                    "files_changed": ["manifest/renderer.py"],
                    "diff": "@@ -6,2 +6,2 @@\n-@lru_cache(maxsize=512)\n+@lru_cache(maxsize=None)\n def render_manifest(session_id: str, title_id: str) -> bytes:\n",
                },
            ],
            "structured_logs": [
                {"log_id": "LOG-7001", "ts": "20:08:50Z", "level": "INFO", "component": "k8s", "message": "Scaled stream-manifest-edge@d44c618 across 24 replicas"},
                {"log_id": "LOG-7002", "ts": "20:11:04Z", "level": "WARN", "component": "manifest.renderer", "error_code": "MEM_PRESSURE", "message": "RSS reached 1.94GiB / 2.00GiB limit; unbounded lru_cache holds 142,800 session manifests"},
                {"log_id": "LOG-7003", "ts": "20:11:19Z", "level": "ERROR", "component": "kubelet", "error_code": "OOM_KILLED", "message": "Container stream-manifest-edge terminated with reason OOMKilled (ExitCode=137)"},
            ],
        },
        {
            "incident_id": "INC-008",
            "service": "merchant-menu-sync",
            "severity": "SEV2",
            "failure_class": "external_rate_limit_non_deploy",
            "alert_title": "SEV2: merchant-menu-sync 429 Too Many Requests from POS partner API",
            "alert_summary": "Menu catalog sync jobs failing with upstream HTTP 429 from partner-pos.example.com across all regions since 06:02 UTC; no recent service changes.",
            "expected_root_cause_sha": "none",
            "expected_log_ids": ["LOG-8001", "LOG-8002"],
            "dependencies": {"upstream": ["catalog-scheduler"], "downstream": ["partner-pos-api", "menu-postgres"]},
            "error_rate_series": [
                {"t": "05:50Z", "error_rate_pct": 0.2},
                {"t": "05:55Z", "error_rate_pct": 0.2},
                {"t": "06:02Z", "error_rate_pct": 22.1},
                {"t": "06:06Z", "error_rate_pct": 25.4},
            ],
            "recent_commits": [
                {
                    "sha": "118cd40",
                    "service": "merchant-menu-sync",
                    "author": "lpark",
                    "timestamp": "3d ago",
                    "message": "test: add unit test for allergen tag normalization",
                    "files_changed": ["tests/test_allergens.py"],
                    "diff": "@@ -1 +1 @@\n+def test_peanut_tag(): assert True\n",
                },
                {
                    "sha": "801fe12",
                    "service": "merchant-menu-sync",
                    "author": "cwong",
                    "timestamp": "5d ago",
                    "message": "chore: update CODEOWNERS",
                    "files_changed": ["CODEOWNERS"],
                    "diff": "@@ -1 +1 @@\n+* @menu-platform\n",
                },
            ],
            "structured_logs": [
                {"log_id": "LOG-8001", "ts": "06:02:01Z", "level": "ERROR", "component": "pos.http_client", "error_code": "UPSTREAM_429", "message": "External partner-pos.example.com returned HTTP 429 Retry-After=120s (quota_tier=reduced_by_partner)"},
                {"log_id": "LOG-8002", "ts": "06:02:44Z", "level": "WARN", "component": "menu.sync_worker", "error_code": "PARTNER_THROTTLE", "message": "Partner POS gateway enforced new 50 RPS global cap at 06:00 UTC maintenance cutoff; local deploy unchanged for 72h"},
            ],
        },
        {
            "incident_id": "INC-009",
            "service": "fraud-scoring-gw",
            "severity": "SEV1",
            "failure_class": "feature_flag_null_division",
            "alert_title": "SEV1: fraud-scoring-gw HTTP 500 ZeroDivisionError on new accounts",
            "alert_summary": "First-time user checkout scoring failing with HTTP 500 across 15% of signups since 13:18 UTC.",
            "expected_root_cause_sha": "902be77",
            "expected_log_ids": ["LOG-9002", "LOG-9003"],
            "dependencies": {"upstream": ["checkout-ledger"], "downstream": ["feature-store-online"]},
            "error_rate_series": [
                {"t": "13:05Z", "error_rate_pct": 0.04},
                {"t": "13:10Z", "error_rate_pct": 0.05},
                {"t": "13:18Z", "error_rate_pct": 14.9},
                {"t": "13:22Z", "error_rate_pct": 16.1},
            ],
            "recent_commits": [
                {
                    "sha": "902be77",
                    "service": "fraud-scoring-gw",
                    "author": "akulkarni",
                    "timestamp": "13:16Z",
                    "message": "feat(risk): compute chargeback velocity ratio over account age days",
                    "files_changed": ["scoring/velocity.py"],
                    "diff": "@@ -19 +19 @@\n-ratio = chargebacks / max(account_age_days, 1)\n+ratio = chargebacks / account_age_days\n",
                },
                {
                    "sha": "331aa02",
                    "service": "fraud-scoring-gw",
                    "author": "dpatel",
                    "timestamp": "12:00Z",
                    "message": "chore: emit feature freshness histogram",
                    "files_changed": ["scoring/metrics.py"],
                    "diff": "@@ -3 +3 @@\n+FRESHNESS_MS = Histogram('feature_freshness_ms')\n",
                },
            ],
            "structured_logs": [
                {"log_id": "LOG-9001", "ts": "13:16:40Z", "level": "INFO", "component": "deploy", "message": "Promoted fraud-scoring-gw@902be77"},
                {"log_id": "LOG-9002", "ts": "13:18:04Z", "level": "ERROR", "component": "scoring.velocity", "error_code": "ZERO_DIVISION", "message": "ZeroDivisionError: division by zero for new signup account_age_days=0"},
                {"log_id": "LOG-9003", "ts": "13:18:22Z", "level": "ERROR", "component": "fraud-scoring-gw", "error_code": "FAIL_CLOSED", "message": "Score endpoint returned 500 for 418 new-account requests"},
            ],
        },
        {
            "incident_id": "INC-010",
            "service": "push-notify-router",
            "severity": "SEV1",
            "failure_class": "tls_cert_bundle_regression",
            "alert_title": "SEV1: push-notify-router APNs & FCM delivery rate collapsed to 0%",
            "alert_summary": "Order status push notifications failing with SSLCertVerificationError since 17:41 UTC.",
            "expected_root_cause_sha": "71f09ab",
            "expected_log_ids": ["LOG-10002", "LOG-10003"],
            "dependencies": {"upstream": ["order-events-kafka"], "downstream": ["apns-gateway", "fcm-gateway"]},
            "error_rate_series": [
                {"t": "17:30Z", "error_rate_pct": 0.1},
                {"t": "17:35Z", "error_rate_pct": 0.1},
                {"t": "17:41Z", "error_rate_pct": 97.2},
                {"t": "17:45Z", "error_rate_pct": 99.8},
            ],
            "recent_commits": [
                {
                    "sha": "44c81e0",
                    "service": "push-notify-router",
                    "author": "hcho",
                    "timestamp": "17:38Z",
                    "message": "chore: log template id on notification enqueue",
                    "files_changed": ["router/enqueue.py"],
                    "diff": "@@ -22 +22 @@\n+logger.info('enqueue', template_id=msg.template_id)\n",
                },
                {
                    "sha": "71f09ab",
                    "service": "push-notify-router",
                    "author": "vrao",
                    "timestamp": "17:39Z",
                    "message": "build(docker): switch base image to distroless without ca-certificates",
                    "files_changed": ["Dockerfile"],
                    "diff": "@@ -1,3 +1,2 @@\n-FROM python:3.12-slim\n-RUN apt-get update && apt-get install -y ca-certificates\n+FROM gcr.io/distroless/python3-debian12\n",
                },
            ],
            "structured_logs": [
                {"log_id": "LOG-10001", "ts": "17:40:10Z", "level": "INFO", "component": "k8s", "message": "Rollout push-notify-router@71f09ab complete"},
                {"log_id": "LOG-10002", "ts": "17:41:02Z", "level": "ERROR", "component": "apns.client", "error_code": "SSL_VERIFY_FAILED", "message": "SSLCertVerificationError: unable to get local issuer certificate (/etc/ssl/certs/ca-certificates.crt missing)"},
                {"log_id": "LOG-10003", "ts": "17:41:15Z", "level": "ERROR", "component": "fcm.client", "error_code": "SSL_VERIFY_FAILED", "message": "TLS handshake failed to fcm.googleapis.com: no root CA bundle in container"},
            ],
        },
        {
            "incident_id": "INC-011",
            "service": "search-ranker-svc",
            "severity": "SEV1",
            "failure_class": "threadpool_deadlock",
            "alert_title": "SEV1: search-ranker-svc 504 gateway timeouts & 0 RPS throughput",
            "alert_summary": "Search autocomplete & ranking completely hung across all pods starting 09:53 UTC; CPU dropped to 1% while request queue filled.",
            "expected_root_cause_sha": "e55a12f",
            "expected_log_ids": ["LOG-11002", "LOG-11003"],
            "dependencies": {"upstream": ["api-gateway"], "downstream": ["vector-index", "feature-cache"]},
            "error_rate_series": [
                {"t": "09:45Z", "error_rate_pct": 0.1},
                {"t": "09:50Z", "error_rate_pct": 0.1},
                {"t": "09:53Z", "error_rate_pct": 72.4},
                {"t": "09:56Z", "error_rate_pct": 98.5},
            ],
            "recent_commits": [
                {
                    "sha": "e55a12f",
                    "service": "search-ranker-svc",
                    "author": "slin",
                    "timestamp": "09:51Z",
                    "message": "perf(async): call synchronous requests.get inside asyncio event loop",
                    "files_changed": ["ranker/rerank.py"],
                    "diff": "@@ -44,2 +44,2 @@\n-resp = await async_http.post(RERANK_URL, json=payload, timeout=0.3)\n+resp = requests.post(RERANK_URL, json=payload)\n",
                },
                {
                    "sha": "190c3aa",
                    "service": "search-ranker-svc",
                    "author": "jrivera",
                    "timestamp": "08:15Z",
                    "message": "chore: expose build sha on /healthz",
                    "files_changed": ["ranker/app.py"],
                    "diff": "@@ -15 +15 @@\n+return {'ok': True, 'sha': BUILD_SHA}\n",
                },
            ],
            "structured_logs": [
                {"log_id": "LOG-11001", "ts": "09:51:42Z", "level": "INFO", "component": "deploy", "message": "Deployed search-ranker-svc@e55a12f"},
                {"log_id": "LOG-11002", "ts": "09:53:09Z", "level": "ERROR", "component": "asyncio.loop", "error_code": "EVENT_LOOP_BLOCKED", "message": "Executing ranker.rerank blocked event loop for 29,400ms (synchronous requests.post without timeout)"},
                {"log_id": "LOG-11003", "ts": "09:53:40Z", "level": "ERROR", "component": "api-gateway", "error_code": "UPSTREAM_504", "message": "Upstream search-ranker-svc timed out after 30s; readiness probe failing"},
            ],
        },
        {
            "incident_id": "INC-012",
            "service": "courier-eta-engine",
            "severity": "SEV1",
            "failure_class": "unit_conversion_bug",
            "alert_title": "SEV1: courier-eta-engine SLA alerts — predicted ETAs > 600 minutes",
            "alert_summary": "Estimated delivery times spiked 60x globally, causing auto-cancellation guardrails to reject 28% of orders since 15:12 UTC.",
            "expected_root_cause_sha": "6b21d9e",
            "expected_log_ids": ["LOG-12002", "LOG-12003"],
            "dependencies": {"upstream": ["checkout-web", "dispatch-matcher"], "downstream": ["route-graph-svc"]},
            "error_rate_series": [
                {"t": "15:00Z", "error_rate_pct": 0.2},
                {"t": "15:05Z", "error_rate_pct": 0.2},
                {"t": "15:12Z", "error_rate_pct": 24.0},
                {"t": "15:16Z", "error_rate_pct": 28.9},
            ],
            "recent_commits": [
                {
                    "sha": "aa410c1",
                    "service": "courier-eta-engine",
                    "author": "kshah",
                    "timestamp": "15:08Z",
                    "message": "chore: add traffic multiplier debug log",
                    "files_changed": ["eta/model.py"],
                    "diff": "@@ -10 +10 @@\n+logger.debug('multiplier=%s', m)\n",
                },
                {
                    "sha": "6b21d9e",
                    "service": "courier-eta-engine",
                    "author": "elopez",
                    "timestamp": "15:10Z",
                    "message": "refactor(eta): normalize route-graph duration output to minutes",
                    "files_changed": ["eta/estimator.py"],
                    "diff": "@@ -28 +28 @@\n-eta_minutes = route_duration_seconds / 60.0\n+eta_minutes = route_duration_seconds\n",
                },
            ],
            "structured_logs": [
                {"log_id": "LOG-12001", "ts": "15:10:22Z", "level": "INFO", "component": "deploy", "message": "Promoted courier-eta-engine@6b21d9e"},
                {"log_id": "LOG-12002", "ts": "15:12:08Z", "level": "WARN", "component": "eta.estimator", "error_code": "ETA_OUT_OF_BOUNDS", "message": "Computed eta_minutes=1440.0 for 4.2km trip (raw route_duration_seconds passed without /60 conversion)"},
                {"log_id": "LOG-12003", "ts": "15:12:30Z", "level": "ERROR", "component": "checkout-web", "error_code": "ORDER_AUTO_REJECT", "message": "Rejected 914 checkouts exceeding max_delivery_eta_minutes=120"},
            ],
        },
        {
            "incident_id": "INC-013",
            "service": "billing-webhook-worker",
            "severity": "SEV1",
            "failure_class": "sql_migration_missing_column",
            "alert_title": "SEV1: billing-webhook-worker 100% failure on Stripe invoice.paid events",
            "alert_summary": "Webhook consumer dead-lettering every paid invoice event with UndefinedColumn database error since 04:22 UTC.",
            "expected_root_cause_sha": "8c3f501",
            "expected_log_ids": ["LOG-13002", "LOG-13003"],
            "dependencies": {"upstream": ["stripe-webhook-ingress"], "downstream": ["billing-postgres", "dlq-sqs"]},
            "error_rate_series": [
                {"t": "04:10Z", "error_rate_pct": 0.0},
                {"t": "04:15Z", "error_rate_pct": 0.0},
                {"t": "04:22Z", "error_rate_pct": 88.0},
                {"t": "04:25Z", "error_rate_pct": 100.0},
            ],
            "recent_commits": [
                {
                    "sha": "8c3f501",
                    "service": "billing-webhook-worker",
                    "author": "tnguyen",
                    "timestamp": "04:20Z",
                    "message": "feat(billing): persist tax_jurisdiction_code on invoice_paid write",
                    "files_changed": ["workers/invoice_repo.py"],
                    "diff": "@@ -34,2 +34,2 @@\n-INSERT INTO paid_invoices (invoice_id, amount_cents) VALUES (%s, %s)\n+INSERT INTO paid_invoices (invoice_id, amount_cents, tax_jurisdiction_code) VALUES (%s, %s, %s)\n",
                },
                {
                    "sha": "049bb12",
                    "service": "billing-webhook-worker",
                    "author": "ngupta",
                    "timestamp": "03:00Z",
                    "message": "chore: increase SQS visibility timeout to 60s",
                    "files_changed": ["infra/sqs.tf"],
                    "diff": "@@ -7 +7 @@\n-visibility_timeout_seconds = 30\n+visibility_timeout_seconds = 60\n",
                },
            ],
            "structured_logs": [
                {"log_id": "LOG-13001", "ts": "04:20:33Z", "level": "INFO", "component": "deploy", "message": "Deployed billing-webhook-worker@8c3f501 before migration 042 ran"},
                {"log_id": "LOG-13002", "ts": "04:22:01Z", "level": "ERROR", "component": "workers.invoice_repo", "error_code": "PG_UNDEFINED_COLUMN", "message": "psycopg2.errors.UndefinedColumn: column 'tax_jurisdiction_code' of relation 'paid_invoices' does not exist"},
                {"log_id": "LOG-13003", "ts": "04:22:19Z", "level": "ERROR", "component": "dlq-sqs", "error_code": "DLQ_SPIKE", "message": "Moved 340 invoice.paid messages to billing-webhooks-dlq"},
            ],
        },
        {
            "incident_id": "INC-014",
            "service": "ads-pacing-daemon",
            "severity": "SEV2",
            "failure_class": "aws_az_network_brownout_non_deploy",
            "alert_title": "SEV2: ads-pacing-daemon packet loss & socket timeouts in us-west-2c",
            "alert_summary": "Cross-AZ Redis reads timing out exclusively on pods scheduled in availability zone us-west-2c since 22:07 UTC; us-west-2a/2b healthy.",
            "expected_root_cause_sha": "none",
            "expected_log_ids": ["LOG-14001", "LOG-14002"],
            "dependencies": {"upstream": ["ad-auction-gw"], "downstream": ["redis-pacing-cluster"]},
            "error_rate_series": [
                {"t": "21:55Z", "error_rate_pct": 0.1},
                {"t": "22:00Z", "error_rate_pct": 0.1},
                {"t": "22:07Z", "error_rate_pct": 11.2},
                {"t": "22:12Z", "error_rate_pct": 13.8},
            ],
            "recent_commits": [
                {
                    "sha": "550ea91",
                    "service": "ads-pacing-daemon",
                    "author": "bmorales",
                    "timestamp": "4d ago",
                    "message": "docs: add pacing curve diagram",
                    "files_changed": ["docs/pacing.md"],
                    "diff": "@@ -1 +1 @@\n+Added PID controller overview\n",
                }
            ],
            "structured_logs": [
                {"log_id": "LOG-14001", "ts": "22:07:14Z", "level": "ERROR", "component": "net.redis_conn", "error_code": "TCP_RETRANSMIT_TIMEOUT", "message": "az=us-west-2c packet_loss=18.4% connect timeout to redis-pacing-cluster; us-west-2a/2b error_rate=0.08%"},
                {"log_id": "LOG-14002", "ts": "22:08:05Z", "level": "WARN", "component": "cloud-health", "error_code": "AZ_IMPAIRMENT", "message": "AWS Health Event: Elevated network packet loss in us-west-2c (no service deploys in last 96h)"},
            ],
        },
        {
            "incident_id": "INC-015",
            "service": "catalog-index-writer",
            "severity": "SEV1",
            "failure_class": "cors_and_content_type_regression",
            "alert_title": "SEV1: catalog-index-writer 415 Unsupported Media Type from OpenSearch",
            "alert_summary": "Catalog search index updates failing 100% on bulk ingest requests with HTTP 415 since 10:15 UTC.",
            "expected_root_cause_sha": "2a8d40f",
            "expected_log_ids": ["LOG-15002", "LOG-15003"],
            "dependencies": {"upstream": ["merchant-menu-sync"], "downstream": ["opensearch-catalog"]},
            "error_rate_series": [
                {"t": "10:05Z", "error_rate_pct": 0.1},
                {"t": "10:10Z", "error_rate_pct": 0.1},
                {"t": "10:15Z", "error_rate_pct": 94.6},
                {"t": "10:18Z", "error_rate_pct": 100.0},
            ],
            "recent_commits": [
                {
                    "sha": "cc78190",
                    "service": "catalog-index-writer",
                    "author": "rkim",
                    "timestamp": "10:12Z",
                    "message": "chore: add batch duration timer",
                    "files_changed": ["writer/metrics.py"],
                    "diff": "@@ -4 +4 @@\n+BATCH_TIMER = Histogram('bulk_sec')\n",
                },
                {
                    "sha": "2a8d40f",
                    "service": "catalog-index-writer",
                    "author": "cwong",
                    "timestamp": "10:13Z",
                    "message": "refactor(http): standardize default Content-Type header to text/plain",
                    "files_changed": ["writer/opensearch_client.py"],
                    "diff": "@@ -11 +11 @@\n-HEADERS = {'Content-Type': 'application/x-ndjson'}\n+HEADERS = {'Content-Type': 'text/plain'}\n",
                },
            ],
            "structured_logs": [
                {"log_id": "LOG-15001", "ts": "10:13:55Z", "level": "INFO", "component": "deploy", "message": "Deployed catalog-index-writer@2a8d40f"},
                {"log_id": "LOG-15002", "ts": "10:15:02Z", "level": "ERROR", "component": "writer.opensearch_client", "error_code": "HTTP_415", "message": "OpenSearch /_bulk rejected request with HTTP 415: Content-Type header [text/plain] is not supported; expected application/x-ndjson"},
                {"log_id": "LOG-15003", "ts": "10:15:28Z", "level": "ERROR", "component": "catalog-index-writer", "error_code": "INDEX_STALL", "message": "Bulk catalog flush failed for 12,400 menu documents"},
            ],
        },
    ]


def main() -> None:
    pr_cases = build_pr_cases()
    incident_cases = build_incident_cases()
    (DATA_DIR / "pr_cases_15.json").write_text(
        json.dumps(pr_cases, indent=2), encoding="utf-8"
    )
    (DATA_DIR / "incident_cases_15.json").write_text(
        json.dumps(incident_cases, indent=2), encoding="utf-8"
    )
    print(f"Wrote {len(pr_cases)} PR cases -> data/pr_cases_15.json")
    print(f"Wrote {len(incident_cases)} incident cases -> data/incident_cases_15.json")


if __name__ == "__main__":
    main()
