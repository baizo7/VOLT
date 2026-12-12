"""
Unit tests for VOLT-AI 2.0 Improvements:
- True upstream SSE streaming (stream_specialist_live)
- Repo Map symbol indexing (ContextManager.build_repo_map)
- Pre-edit diff preview inside approval callbacks
- Live streaming subprocess output in terminal tools
- Multi-line input continuation
"""
import json
import sys
from contextlib import asynccontextmanager
from unittest.mock import MagicMock, patch
import pytest

from app.coordinator import stream_specialist_live
from cli.context import ContextManager
from cli.main import _read_multiline_input
from cli.security import SecurityPolicy
from cli.tools import ToolContext, create_default_registry
from cli.tools.terminal import _run_subprocess


@pytest.mark.asyncio
async def test_stream_specialist_live_streams_upstream_sse():
    sse_lines = [
        'data: {"id":"1","choices":[{"index":0,"delta":{"role":"assistant"},"finish_reason":null}]}',
        'data: {"id":"1","choices":[{"index":0,"delta":{"content":"Hello "},"finish_reason":null}]}',
        'data: {"id":"1","choices":[{"index":0,"delta":{"content":"VOLT"},"finish_reason":"stop"}]}',
        "data: [DONE]",
    ]

    class _FakeResp:
        status_code = 200

        async def aiter_lines(self):
            for line in sse_lines:
                yield line

    class _FakeClient:
        @asynccontextmanager
        async def stream(self, method, url, **kwargs):
            yield _FakeResp()

    stats = {}
    chunks = []
    async for chunk in stream_specialist_live(
        client=_FakeClient(),
        specialist_key="fast_coder",
        messages=[{"role": "user", "content": "hi"}],
        out_model="VOLT-AI",
        client_auth_header="Bearer sk-or-v1-test-key",
        stats_out=stats,
    ):
        chunks.append(chunk.decode("utf-8"))

    joined = "".join(chunks)
    assert "Hello " in joined
    assert "VOLT" in joined
    assert "data: [DONE]" in joined
    assert stats["content"] == "Hello VOLT"


def test_repo_map_symbol_indexing(tmp_path):
    (tmp_path / "service.py").write_text(
        "class AuthService:\n    pass\n\ndef verify_token(tok):\n    return True\n",
        encoding="utf-8",
    )
    (tmp_path / "ui.ts").write_text(
        "export function renderCard() {}\nexport class Panel {}\n",
        encoding="utf-8",
    )
    cm = ContextManager(tmp_path)
    repo_map = cm.build_repo_map()
    assert "service.py: class AuthService, def verify_token" in repo_map
    assert "ui.ts: renderCard, Panel" in repo_map

    summary = cm.get_lazy_workspace_summary()
    assert "Repo Map (Key Symbols):" in summary


def test_pre_edit_diff_preview_in_approval(tmp_path):
    target = tmp_path / "app.py"
    target.write_text("def greet():\n    return 'hi'\n", encoding="utf-8")

    captured_args = {}

    def _approve(tool_name, summary, args):
        captured_args.update(args)
        return True

    reg = create_default_registry()
    ctx = ToolContext(policy=SecurityPolicy(tmp_path, mode="approval", approval_callback=_approve))
    res = reg.execute(
        "edit_file",
        {"path": "app.py", "target": "return 'hi'", "replacement": "return 'hello'"},
        ctx,
    )
    assert res.ok
    assert "_preview_diff" in captured_args
    assert "-    return 'hi'" in captured_args["_preview_diff"]
    assert "+    return 'hello'" in captured_args["_preview_diff"]


def test_terminal_streaming_output_and_secret_scrub(tmp_path, capsys):
    cmd = f'"{sys.executable}" -c "print(\'hello_stream\'); print(\'sk-ant-1234567890abcdefghij12345\')"'
    res = _run_subprocess(cmd, tmp_path, timeout_sec=10, stream_live=True)
    assert res.ok
    out = capsys.readouterr().out
    assert "hello_stream" in out
    assert "sk-ant-" not in out
    assert "[REDACTED]" in out


def test_multiline_input_continuation():
    with patch("builtins.input", side_effect=["line one \\", "line two"]):
        res = _read_multiline_input("volt> ")
    assert res == "line one \nline two"


def test_delegate_subtask_read_only_isolation(tmp_path):
    from cli.llm_client import LLMResponse
    from cli.session import SessionStore

    (tmp_path / "module_a.py").write_text("SECRET_FLAG = 'ok_subagent'\n", encoding="utf-8")
    mock_llm = MagicMock()
    mock_llm.chat_completion.side_effect = [
        LLMResponse(
            tool_calls=[{"id": "s1", "type": "function", "function": {"name": "read_file", "arguments": '{"path": "module_a.py"}'}}],
            finish_reason="tool_calls",
        ),
        LLMResponse(content="module_a defines SECRET_FLAG='ok_subagent'.", finish_reason="stop"),
    ]

    reg = create_default_registry()
    store = SessionStore(tmp_path / "sub_sess.db")
    ctx = ToolContext(
        policy=SecurityPolicy(tmp_path, mode="approval"),
        extra={"llm_client": mock_llm, "session_store": store, "model": "VOLT-AI"},
    )
    res = reg.execute("delegate_subtask", {"task": "Inspect module_a.py"}, ctx)
    assert res.ok
    assert "ok_subagent" in res.output


def test_coordinator_multi_signal_routing():
    from app.coordinator import analyze_intent

    sec = analyze_intent([{"role": "user", "content": "Check for SQL injection vulnerability"}], has_tools=True)
    assert sec["specialists"] == ["deep_reasoner"]

    dbg = analyze_intent([{"role": "user", "content": "Fix this Traceback error in FastAPI"}], has_tools=True)
    assert dbg["specialists"] == ["heavy_coder"]


def test_llm_client_warmup_server(monkeypatch):
    from cli.llm_client import LLMClient

    client = LLMClient(server_url="http://testserver")
    mock_resp = MagicMock()
    mock_resp.status = 200
    mock_resp.__enter__.return_value = mock_resp
    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **k: mock_resp)
    assert client.warmup_server() is True

    monkeypatch.setattr("urllib.request.urlopen", MagicMock(side_effect=OSError("down")))
    assert client.warmup_server() is False
