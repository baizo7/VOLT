"""
Lightweight, zero-dependency OpenTelemetry (OTLP/HTTP JSON) tracer for VOLT-AI.

Emits W3C-compatible distributed traces for multi-agent coordinator hops,
specialist LLM calls, and local CLI agent/tool executions whenever
OTEL_EXPORTER_OTLP_ENDPOINT (or OTEL_EXPORTER_OTLP_TRACES_ENDPOINT) is set.
Never blocks or fails primary execution if the collector is unreachable.
"""

from __future__ import annotations

import atexit
import contextvars
import json
import logging
import os
import queue
import threading
import time
import urllib.error
import urllib.request
import uuid
from contextlib import contextmanager
from typing import Any, Dict, Iterator, List, Optional, Tuple

logger = logging.getLogger("volt.otel")

_CURRENT_TRACE_ID: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar(
    "volt_otel_trace_id", default=None
)
_CURRENT_SPAN_ID: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar(
    "volt_otel_span_id", default=None
)

# OTLP SpanKind enum values
SPAN_KIND_INTERNAL = 1
SPAN_KIND_SERVER = 2
SPAN_KIND_CLIENT = 3

# OTLP StatusCode enum values
STATUS_UNSET = 0
STATUS_OK = 1
STATUS_ERROR = 2


def _new_trace_id() -> str:
    return uuid.uuid4().hex


def _new_span_id() -> str:
    return uuid.uuid4().hex[:16]


def parse_traceparent(header_value: Optional[str]) -> Optional[Tuple[str, str]]:
    """Parse W3C traceparent header ('00-<32hex>-<16hex>-<2hex>') -> (trace_id, span_id)."""
    if not header_value or not isinstance(header_value, str):
        return None
    parts = header_value.strip().split("-")
    if len(parts) != 4:
        return None
    _version, trace_id, span_id, _flags = parts
    if len(trace_id) != 32 or len(span_id) != 16:
        return None
    try:
        int(trace_id, 16)
        int(span_id, 16)
    except ValueError:
        return None
    if trace_id == "0" * 32 or span_id == "0" * 16:
        return None
    return trace_id.lower(), span_id.lower()


def current_traceparent() -> Optional[str]:
    """Return W3C traceparent header for the active span, if any."""
    tid = _CURRENT_TRACE_ID.get()
    sid = _CURRENT_SPAN_ID.get()
    if tid and sid:
        return f"00-{tid}-{sid}-01"
    return None


def _parse_otlp_headers(raw: str) -> Dict[str, str]:
    headers: Dict[str, str] = {}
    for pair in (raw or "").split(","):
        if "=" not in pair:
            continue
        k, v = pair.split("=", 1)
        k = k.strip()
        v = v.strip()
        if k:
            headers[k] = v
    return headers


def _encode_otlp_value(val: Any) -> Optional[Dict[str, Any]]:
    if val is None:
        return None
    if isinstance(val, bool):
        return {"boolValue": val}
    if isinstance(val, int):
        return {"intValue": str(val)}
    if isinstance(val, float):
        return {"doubleValue": val}
    if isinstance(val, (list, tuple)):
        encoded = [_encode_otlp_value(item) for item in val]
        return {"arrayValue": {"values": [e for e in encoded if e is not None]}}
    return {"stringValue": str(val)[:1024]}


def _encode_attributes(attrs: Dict[str, Any]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for k, v in attrs.items():
        encoded = _encode_otlp_value(v)
        if encoded is not None:
            out.append({"key": str(k), "value": encoded})
    return out


class OTLPSpan:
    """Mutable in-flight span recorded and exported on context exit."""

    def __init__(
        self,
        name: str,
        trace_id: str,
        span_id: str,
        parent_span_id: Optional[str],
        kind: int,
        attributes: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.name = name
        self.trace_id = trace_id
        self.span_id = span_id
        self.parent_span_id = parent_span_id
        self.kind = kind
        self.attributes: Dict[str, Any] = dict(attributes or {})
        self.start_ns = time.time_ns()
        self.end_ns: Optional[int] = None
        self.status_code = STATUS_OK
        self.status_message = ""
        self.events: List[Dict[str, Any]] = []

    def set_attribute(self, key: str, value: Any) -> None:
        if value is not None:
            self.attributes[key] = value

    def set_attributes(self, attrs: Dict[str, Any]) -> None:
        for k, v in attrs.items():
            if v is not None:
                self.attributes[k] = v

    def add_event(self, name: str, attributes: Optional[Dict[str, Any]] = None) -> None:
        self.events.append({
            "timeUnixNano": str(time.time_ns()),
            "name": name,
            "attributes": _encode_attributes(attributes or {}),
        })

    def set_error(self, message: str) -> None:
        self.status_code = STATUS_ERROR
        self.status_message = str(message)[:512]

    def to_otlp_dict(self) -> Dict[str, Any]:
        end_ns = self.end_ns if self.end_ns is not None else time.time_ns()
        span_dict: Dict[str, Any] = {
            "traceId": self.trace_id,
            "spanId": self.span_id,
            "name": self.name,
            "kind": self.kind,
            "startTimeUnixNano": str(self.start_ns),
            "endTimeUnixNano": str(end_ns),
            "attributes": _encode_attributes(self.attributes),
            "status": {
                "code": self.status_code,
                **({"message": self.status_message} if self.status_message else {}),
            },
        }
        if self.parent_span_id:
            span_dict["parentSpanId"] = self.parent_span_id
        if self.events:
            span_dict["events"] = self.events
        return span_dict


class VoltOTelExporter:
    """Background OTLP/HTTP JSON span exporter."""

    def __init__(self) -> None:
        self._queue: queue.Queue[Dict[str, Any]] = queue.Queue(maxsize=2048)
        self._worker_started = False
        self._lock = threading.Lock()
        self._service_name_override: Optional[str] = None

    def set_service_name(self, name: str) -> None:
        self._service_name_override = name

    def get_endpoint(self) -> Optional[str]:
        if os.environ.get("VOLT_OTEL_ENABLED", "").strip().lower() in ("0", "false", "no", "off"):
            return None
        traces_ep = os.environ.get("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", "").strip()
        if traces_ep:
            return traces_ep
        base_ep = os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT", "").strip()
        if not base_ep:
            return None
        return base_ep.rstrip("/") + "/v1/traces"

    def is_enabled(self) -> bool:
        return self.get_endpoint() is not None

    def _service_name(self) -> str:
        return (
            os.environ.get("OTEL_SERVICE_NAME", "").strip()
            or self._service_name_override
            or "volt-ai"
        )

    def _ensure_worker(self) -> None:
        if self._worker_started:
            return
        with self._lock:
            if self._worker_started:
                return
            t = threading.Thread(target=self._worker_loop, name="volt-otel-exporter", daemon=True)
            t.start()
            self._worker_started = True
            atexit.register(self.flush, 1.5)

    def enqueue(self, span: OTLPSpan) -> None:
        if not self.is_enabled():
            return
        self._ensure_worker()
        try:
            self._queue.put_nowait(span.to_otlp_dict())
        except queue.Full:
            # Drop oldest silently to avoid memory growth or blocking
            pass

    def build_payload(self, spans: List[Dict[str, Any]]) -> Dict[str, Any]:
        return {
            "resourceSpans": [
                {
                    "resource": {
                        "attributes": _encode_attributes({
                            "service.name": self._service_name(),
                            "service.version": "2.0.1",
                            "telemetry.sdk.name": "volt-otel-lite",
                            "telemetry.sdk.language": "python",
                        })
                    },
                    "scopeSpans": [
                        {
                            "scope": {"name": "volt.ai", "version": "2.0.1"},
                            "spans": spans,
                        }
                    ],
                }
            ]
        }

    def _post_batch(self, endpoint: str, spans: List[Dict[str, Any]]) -> None:
        if not spans:
            return
        payload = json.dumps(self.build_payload(spans)).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            **_parse_otlp_headers(os.environ.get("OTEL_EXPORTER_OTLP_HEADERS", "")),
        }
        req = urllib.request.Request(endpoint, data=payload, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=3.0):
                pass
        except Exception as exc:
            logger.debug(f"OTLP export failed (non-fatal): {exc}")

    def _worker_loop(self) -> None:
        while True:
            try:
                first = self._queue.get(timeout=1.0)
            except queue.Empty:
                continue
            batch = [first]
            while len(batch) < 64:
                try:
                    batch.append(self._queue.get_nowait())
                except queue.Empty:
                    break
            endpoint = self.get_endpoint()
            if endpoint:
                self._post_batch(endpoint, batch)
            for _ in batch:
                self._queue.task_done()

    def flush(self, timeout_sec: float = 2.0) -> None:
        """Drain queued spans synchronously (used on process exit or in tests)."""
        endpoint = self.get_endpoint()
        if not endpoint:
            return
        deadline = time.monotonic() + timeout_sec
        batch: List[Dict[str, Any]] = []
        while time.monotonic() < deadline:
            try:
                batch.append(self._queue.get_nowait())
                self._queue.task_done()
            except queue.Empty:
                break
        if batch:
            self._post_batch(endpoint, batch)


_EXPORTER = VoltOTelExporter()


def get_exporter() -> VoltOTelExporter:
    return _EXPORTER


@contextmanager
def start_span(
    name: str,
    *,
    kind: int = SPAN_KIND_INTERNAL,
    attributes: Optional[Dict[str, Any]] = None,
    traceparent: Optional[str] = None,
) -> Iterator[OTLPSpan]:
    """
    Context manager that creates an OTLP span, propagates trace/span context,
    records errors automatically, and enqueues the finished span if OTel is enabled.
    """
    parent_trace_id = _CURRENT_TRACE_ID.get()
    parent_span_id = _CURRENT_SPAN_ID.get()

    if not parent_trace_id and traceparent:
        parsed = parse_traceparent(traceparent)
        if parsed:
            parent_trace_id, parent_span_id = parsed

    trace_id = parent_trace_id or _new_trace_id()
    span_id = _new_span_id()

    span = OTLPSpan(
        name=name,
        trace_id=trace_id,
        span_id=span_id,
        parent_span_id=parent_span_id,
        kind=kind,
        attributes=attributes,
    )

    tok_trace = _CURRENT_TRACE_ID.set(trace_id)
    tok_span = _CURRENT_SPAN_ID.set(span_id)
    try:
        yield span
    except Exception as exc:
        span.set_error(f"{type(exc).__name__}: {exc}")
        raise
    finally:
        span.end_ns = time.time_ns()
        _CURRENT_SPAN_ID.reset(tok_span)
        _CURRENT_TRACE_ID.reset(tok_trace)
        _EXPORTER.enqueue(span)
