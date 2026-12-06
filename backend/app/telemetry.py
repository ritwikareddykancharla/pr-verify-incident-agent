"""OpenTelemetry tracing helper with lightweight in-memory span capture for API responses."""

from __future__ import annotations

import time
import uuid
from contextlib import contextmanager
from typing import Any, Iterator

try:
    from opentelemetry import trace as otel_trace
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider

    _PROVIDER = TracerProvider(
        resource=Resource.create({"service.name": "pr-verify-incident-agent"})
    )
    otel_trace.set_tracer_provider(_PROVIDER)
    _TRACER = otel_trace.get_tracer("pr_verify_incident_agent", "1.0.0")
    OTEL_AVAILABLE = True
except Exception:
    _TRACER = None
    OTEL_AVAILABLE = False


class SpanCollector:
    """Collects structured OpenTelemetry-compatible spans for both OTel SDK and UI inspection."""

    def __init__(self, trace_id: str | None = None):
        self.trace_id = trace_id or uuid.uuid4().hex
        self.spans: list[dict[str, Any]] = []

    @contextmanager
    def span(self, name: str, attributes: dict[str, Any] | None = None) -> Iterator[dict[str, Any]]:
        span_id = uuid.uuid4().hex[:16]
        attrs = dict(attributes or {})
        t0 = time.perf_counter()
        record: dict[str, Any] = {
            "trace_id": self.trace_id,
            "span_id": span_id,
            "name": name,
            "attributes": attrs,
            "status": "OK",
            "duration_ms": 0.0,
        }
        otel_cm = _TRACER.start_as_current_span(name) if _TRACER is not None else None
        otel_span = None
        if otel_cm is not None:
            otel_span = otel_cm.__enter__()
            for k, v in attrs.items():
                if isinstance(v, (str, int, float, bool)):
                    otel_span.set_attribute(k, v)
        try:
            yield record
        except Exception as exc:
            record["status"] = f"ERROR: {type(exc).__name__}"
            record["attributes"]["error.message"] = str(exc)[:200]
            if otel_span is not None:
                otel_span.record_exception(exc)
            raise
        finally:
            record["duration_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)
            if otel_span is not None:
                for k, v in record["attributes"].items():
                    if isinstance(v, (str, int, float, bool)):
                        otel_span.set_attribute(k, v)
                otel_cm.__exit__(None, None, None)
            self.spans.append(record)
