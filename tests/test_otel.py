"""Tests for VOLT-AI lightweight OpenTelemetry (OTLP/HTTP JSON) tracing."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any, Dict, List

import pytest

from app import otel


def test_otel_disabled_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", raising=False)
    monkeypatch.delenv("VOLT_OTEL_ENABLED", raising=False)

    exp = otel.VoltOTelExporter()
    assert exp.is_enabled() is False
    assert exp.get_endpoint() is None


def test_otel_endpoint_resolution_and_opt_out(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://localhost:4318/")
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", raising=False)
    monkeypatch.delenv("VOLT_OTEL_ENABLED", raising=False)

    exp = otel.VoltOTelExporter()
    assert exp.is_enabled() is True
    assert exp.get_endpoint() == "http://localhost:4318/v1/traces"

    monkeypatch.setenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", "https://collector.example.com/custom/traces")
    assert exp.get_endpoint() == "https://collector.example.com/custom/traces"

    monkeypatch.setenv("VOLT_OTEL_ENABLED", "false")
    assert exp.is_enabled() is False


def test_traceparent_parsing_and_nested_spans(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", raising=False)

    incoming_tid = "4bf92f3577b34da6a3ce929d0e0e4736"
    incoming_sid = "00f067aa0ba902b7"
    parsed = otel.parse_traceparent(f"00-{incoming_tid}-{incoming_sid}-01")
    assert parsed == (incoming_tid, incoming_sid)
    assert otel.parse_traceparent("invalid-header") is None

    with otel.start_span("volt.root", traceparent=f"00-{incoming_tid}-{incoming_sid}-01") as root:
        assert root.trace_id == incoming_tid
        assert root.parent_span_id == incoming_sid
        tp = otel.current_traceparent()
        assert tp == f"00-{incoming_tid}-{root.span_id}-01"

        with otel.start_span("volt.child", attributes={"volt.specialist": "fast_coder", "volt.tokens": 42}) as child:
            assert child.trace_id == incoming_tid
            assert child.parent_span_id == root.span_id
            assert child.attributes["volt.specialist"] == "fast_coder"
            assert child.attributes["volt.tokens"] == 42

    assert otel.current_traceparent() is None


def test_span_error_recording_and_otlp_payload() -> None:
    with pytest.raises(RuntimeError, match="boom"):
        with otel.start_span("volt.failing") as sp:
            raise RuntimeError("boom")

    otlp_dict = sp.to_otlp_dict()
    assert otlp_dict["status"]["code"] == otel.STATUS_ERROR
    assert "RuntimeError: boom" in otlp_dict["status"]["message"]

    payload = otel.get_exporter().build_payload([otlp_dict])
    res_spans = payload["resourceSpans"]
    assert len(res_spans) == 1
    spans = res_spans[0]["scopeSpans"][0]["spans"]
    assert len(spans) == 1
    assert spans[0]["name"] == "volt.failing"


def test_otlp_http_export_end_to_end(monkeypatch: pytest.MonkeyPatch) -> None:
    received: List[Dict[str, Any]] = []

    class _Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(length).decode("utf-8")
            received.append({
                "path": self.path,
                "auth": self.headers.get("Authorization"),
                "payload": json.loads(body),
            })
            self.send_response(200)
            self.end_headers()

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

    server = HTTPServer(("127.0.0.1", 0), _Handler)
    port = server.server_address[1]
    srv_thread = threading.Thread(target=server.serve_forever, daemon=True)
    srv_thread.start()

    try:
        monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", f"http://127.0.0.1:{port}")
        monkeypatch.setenv("OTEL_EXPORTER_OTLP_HEADERS", "Authorization=Bearer test-otel-token")
        monkeypatch.setenv("OTEL_SERVICE_NAME", "volt-test-service")
        monkeypatch.delenv("VOLT_OTEL_ENABLED", raising=False)

        with otel.start_span("volt.agent.run", attributes={"volt.model": "VOLT-AI"}) as parent:
            with otel.start_span("volt.tool.execute", attributes={"volt.tool.name": "read_file", "volt.tool.ok": True}):
                pass
            parent.set_attribute("volt.iterations", 1)

        otel.get_exporter().flush(timeout_sec=2.0)

        assert len(received) >= 1
        req_item = received[0]
        assert req_item["path"] == "/v1/traces"
        assert req_item["auth"] == "Bearer test-otel-token"
        res_attrs = {a["key"]: a["value"] for a in req_item["payload"]["resourceSpans"][0]["resource"]["attributes"]}
        assert res_attrs["service.name"] == {"stringValue": "volt-test-service"}

        all_spans = [
            s
            for item in received
            for s in item["payload"]["resourceSpans"][0]["scopeSpans"][0]["spans"]
        ]
        names = {s["name"] for s in all_spans}
        assert "volt.agent.run" in names
        assert "volt.tool.execute" in names
    finally:
        server.shutdown()
        server.server_close()
