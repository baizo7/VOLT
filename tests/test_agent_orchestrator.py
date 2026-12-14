"""
Unit & Integration tests for VOLT-AI 2.0 Coordinator Tool Calling,
LLMClient Fallback Parser, ContextManager, SessionStore, and AgentOrchestrator.
"""
import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock
import pytest

import main
from cli.agent import AgentOrchestrator
from cli.context import ContextManager, estimate_messages_tokens
from cli.llm_client import LLMResponse, parse_structured_action_fallback
from cli.session import SessionStore


@pytest.mark.asyncio
async def test_coordinator_forwards_tools_and_returns_tool_calls(async_client, monkeypatch):
    mock_client = AsyncMock()
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "choices": [{
            "message": {
                "role": "assistant",
                "content": None,
                "tool_calls": [{
                    "id": "call_read_1",
                    "type": "function",
                    "function": {"name": "read_file", "arguments": '{"path": "app.py"}'},
                }],
            },
            "finish_reason": "tool_calls",
        }],
        "usage": {"prompt_tokens": 30, "completion_tokens": 12},
    }
    mock_client.post.return_value = mock_resp
    monkeypatch.setattr(main, "client", mock_client)

    payload = {
        "model": "VOLT-AI",
        "messages": [{"role": "user", "content": "Read app.py"}],
        "tools": [{"type": "function", "function": {"name": "read_file", "parameters": {"type": "object"}}}],
        "tool_choice": "auto",
        "stream": False,
    }
    resp = await async_client.post(
        "/v1/chat/completions",
        json=payload,
        headers={"Authorization": "Bearer sk-or-v1-test-key", "X-Volt-Role": "code_understanding"},
    )
    assert resp.status_code == 200
    data = resp.json()
    choice = data["choices"][0]
    assert choice["finish_reason"] == "tool_calls"
    assert choice["message"]["tool_calls"][0]["function"]["name"] == "read_file"
    assert resp.headers.get("x-volt-native-tools") == "true"

    # Verify upstream call received tools
    sent_json = mock_client.post.call_args.kwargs["json"]
    assert "tools" in sent_json
    assert sent_json["tool_choice"] == "auto"


@pytest.mark.asyncio
async def test_coordinator_streams_tool_call_deltas(async_client, monkeypatch):
    mock_client = AsyncMock()
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "choices": [{
            "message": {
                "role": "assistant",
                "content": None,
                "tool_calls": [{
                    "id": "call_stream_1",
                    "type": "function",
                    "function": {"name": "list_directory", "arguments": "{}"},
                }],
            },
            "finish_reason": "tool_calls",
        }],
        "usage": {"prompt_tokens": 10, "completion_tokens": 5},
    }
    mock_client.post.return_value = mock_resp
    monkeypatch.setattr(main, "client", mock_client)

    payload = {
        "model": "VOLT-AI",
        "messages": [{"role": "user", "content": "List files"}],
        "tools": [{"type": "function", "function": {"name": "list_directory", "parameters": {"type": "object"}}}],
        "stream": True,
    }
    resp = await async_client.post(
        "/v1/chat/completions",
        json=payload,
        headers={"Authorization": "Bearer sk-or-v1-test-key"},
    )
    assert resp.status_code == 200
    assert "list_directory" in resp.text
    assert '"finish_reason": "tool_calls"' in resp.text


def test_structured_action_fallback_validation():
    allowed = {"read_file", "grep_search"}
    valid_text = '```json\n{"tool": "read_file", "arguments": {"path": "main.py"}}\n```'
    calls, err = parse_structured_action_fallback(valid_text, allowed)
    assert err is None
    assert len(calls) == 1
    assert calls[0]["function"]["name"] == "read_file"

    # Reject unknown/unauthorized tool
    bad_tool = '```json\n{"tool": "arbitrary_exec", "arguments": {"cmd": "whoami"}}\n```'
    calls, err = parse_structured_action_fallback(bad_tool, allowed)
    assert err is not None and "Rejected" in err

    # Reject malformed arguments
    bad_args = '```json\n{"tool": "read_file", "arguments": "not-a-dict"}\n```'
    calls, err = parse_structured_action_fallback(bad_args, allowed)
    assert err is not None and "JSON object" in err


def test_context_manager_compression(tmp_path):
    (tmp_path / "app.py").write_text("print('hi')\n", encoding="utf-8")
    cm = ContextManager(tmp_path, max_context_tokens=200)
    msgs = [{"role": "system", "content": "sys"}, {"role": "user", "content": "task"}]
    for i in range(8):
        msgs.append({"role": "tool", "tool_call_id": f"c{i}", "content": "X" * 1000})
    assert estimate_messages_tokens(msgs) > 200
    compressed = cm.compress_messages(msgs)
    assert any("compacted" in (m.get("content") or "") for m in compressed)


def test_orchestrator_parallel_read_and_loop_detection(tmp_path):
    (tmp_path / "a.txt").write_text("alpha", encoding="utf-8")
    (tmp_path / "b.txt").write_text("beta", encoding="utf-8")

    # Sequence: 1) parallel read a.txt & b.txt; 2-4) repeat identical call to trigger loop notice; 5) final answer
    tc_parallel = [
        {"id": "c1", "type": "function", "function": {"name": "read_file", "arguments": '{"path": "a.txt"}'}},
        {"id": "c2", "type": "function", "function": {"name": "read_file", "arguments": '{"path": "b.txt"}'}},
    ]
    tc_repeat = [{"id": "cr", "type": "function", "function": {"name": "list_directory", "arguments": "{}"}}]

    responses = [
        LLMResponse(tool_calls=tc_parallel, finish_reason="tool_calls", tokens_in=10, tokens_out=5),
        LLMResponse(tool_calls=tc_repeat, finish_reason="tool_calls", tokens_in=10, tokens_out=5),
        LLMResponse(tool_calls=tc_repeat, finish_reason="tool_calls", tokens_in=10, tokens_out=5),
        LLMResponse(tool_calls=tc_repeat, finish_reason="tool_calls", tokens_in=10, tokens_out=5),
        LLMResponse(content="Read alpha and beta successfully.", finish_reason="stop", tokens_in=15, tokens_out=10),
    ]
    mock_llm = MagicMock()
    mock_llm.chat_completion.side_effect = responses

    store = SessionStore(db_path=tmp_path / "sessions.db")
    orch = AgentOrchestrator(
        workspace=tmp_path,
        llm_client=mock_llm,
        mode="read_only",
        session_store=store,
        quiet=True,
    )
    report = orch.run("Inspect files", stream=False)
    assert report["status"] == "completed"
    assert report["tool_calls_count"] == 5
    loaded = store.load_session(report["session_id"])
    assert any("Repeated identical tool call" in (m.get("content") or "") for m in loaded["messages"])


def test_llm_client_interruptible_by_ctrl_c(monkeypatch):
    import threading
    from cli.llm_client import LLMClient

    client = LLMClient(server_url="http://testserver")
    block_evt = threading.Event()

    def _blocking_urlopen(*args, **kwargs):
        block_evt.wait(timeout=5)
        raise RuntimeError("Should have been interrupted")

    monkeypatch.setattr("urllib.request.urlopen", _blocking_urlopen)

    def _interrupt_on_wait(self, timeout=None):
        if self is not block_evt:
            raise KeyboardInterrupt()
        return False

    monkeypatch.setattr(threading.Event, "wait", _interrupt_on_wait)
    with pytest.raises(KeyboardInterrupt):
        client.chat_completion([{"role": "user", "content": "hi"}], stream=False)
    block_evt.set()


def test_sse_stream_preserves_extra_content_and_raises_on_error():
    from cli.llm_client import LLMClient

    client = LLMClient(server_url="http://testserver")
    lines_ok = [
        b'data: {"choices":[{"index":0,"delta":{"tool_calls":[{"index":0,"id":"c1","type":"function","extra_content":{"google":{"thought_signature":"sig123"}},"function":{"name":"read_file","arguments":"{\\"path\\":\\"a.py\\"}"}}]}}]}\n',
        b'data: {"choices":[{"index":0,"delta":{},"finish_reason":"tool_calls"}]}\n',
        b"data: [DONE]\n",
    ]
    res = client._read_sse_stream(lines_ok)
    assert res.tool_calls[0]["extra_content"]["google"]["thought_signature"] == "sig123"

    lines_err = [
        b'data: {"error":{"message":"Function call is missing a thought_signature","code":502}}\n',
        b"data: [DONE]\n",
    ]
    with pytest.raises(RuntimeError, match="thought_signature"):
        client._read_sse_stream(lines_err)


def test_orchestrator_empty_response_marks_failed(tmp_path):
    mock_llm = MagicMock()
    mock_llm.chat_completion.return_value = LLMResponse(content="", tool_calls=[], finish_reason="stop")
    orch = AgentOrchestrator(
        workspace=tmp_path,
        llm_client=mock_llm,
        mode="read_only",
        session_store=SessionStore(tmp_path / "sess.db"),
        quiet=True,
    )
    report = orch.run("Do something", stream=False)
    assert report["status"] == "failed"
    assert "empty response" in report["final_answer"].lower()
