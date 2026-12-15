"""
VOLT-AI 2.0 Mandatory Acceptance Tests (Tests 1 - 8).

Uses deterministic mocked model responses for agentic tests while executing
real local filesystem, search, terminal, git, security, and SQLite operations.
"""
import argparse
import json
import subprocess
import sys
import uuid
from pathlib import Path
from unittest.mock import MagicMock, patch
import pytest

from cli.agent import AgentOrchestrator
from cli.llm_client import LLMResponse
from cli.main import cmd_models, cmd_usage, main
from cli.session import SessionStore


def test_acceptance_1_autonomous_file_reading(tmp_path):
    """Test 1: Read a file containing a unique random value without using -f."""
    secret_token = f"VOLT_TOKEN_{uuid.uuid4().hex}"
    target = tmp_path / "secret_note.txt"
    target.write_text(f"Verification value: {secret_token}\n", encoding="utf-8")

    mock_llm = MagicMock()

    def _fake_chat(messages, **kwargs):
        # Turn 1: model requests read_file
        if not any(m.get("role") == "tool" for m in messages):
            return LLMResponse(
                tool_calls=[{
                    "id": "call_1",
                    "type": "function",
                    "function": {"name": "read_file", "arguments": '{"path": "secret_note.txt"}'},
                }],
                finish_reason="tool_calls",
            )
        # Turn 2: model reads tool output and returns the exact random token
        tool_out = [m["content"] for m in messages if m.get("role") == "tool"][-1]
        assert secret_token in tool_out
        return LLMResponse(content=f"The exact value in secret_note.txt is {secret_token}.", finish_reason="stop")

    mock_llm.chat_completion.side_effect = _fake_chat
    orch = AgentOrchestrator(
        workspace=tmp_path,
        llm_client=mock_llm,
        mode="read_only",
        session_store=SessionStore(tmp_path / "sess.db"),
        quiet=True,
    )
    report = orch.run("Read secret_note.txt and return the exact verification value.", stream=False)
    assert report["status"] == "completed"
    assert report["tool_calls_count"] == 1
    assert secret_token in report["final_answer"]


def test_acceptance_2_project_exploration(tmp_path):
    """Test 2: Independently discover and read relevant files in a sample project."""
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "sample"\ndependencies = ["fastapi"]\n', encoding="utf-8")
    (tmp_path / "src").mkdir()
    (tmp_path / "src/api.py").write_text("from fastapi import FastAPI\napp = FastAPI()\n", encoding="utf-8")

    mock_llm = MagicMock()
    mock_llm.chat_completion.side_effect = [
        LLMResponse(
            tool_calls=[{"id": "c1", "type": "function", "function": {"name": "get_project_structure", "arguments": "{}"}}],
            finish_reason="tool_calls",
        ),
        LLMResponse(
            tool_calls=[{"id": "c2", "type": "function", "function": {"name": "read_file", "arguments": '{"path": "src/api.py"}'}}],
            finish_reason="tool_calls",
        ),
        LLMResponse(content="This is a FastAPI project with entrypoint src/api.py.", finish_reason="stop"),
    ]
    orch = AgentOrchestrator(
        workspace=tmp_path,
        llm_client=mock_llm,
        mode="read_only",
        session_store=SessionStore(tmp_path / "sess.db"),
        quiet=True,
    )
    report = orch.run("Inspect this project and explain its architecture.", stream=False)
    assert report["status"] == "completed"
    assert report["tool_calls_count"] == 2
    assert "FastAPI" in report["final_answer"]


def test_acceptance_3_file_modification_and_permissions(tmp_path):
    """Test 3: Targeted function edit respecting permission system."""
    app_file = tmp_path / "math_utils.py"
    app_file.write_text(
        "def multiply(a, b):\n    return a + b  # bug\n\ndef unrelated():\n    return 'keep me'\n",
        encoding="utf-8",
    )

    approvals = []

    def _approve(tool_name, summary, args):
        approvals.append(tool_name)
        return True

    mock_llm = MagicMock()
    mock_llm.chat_completion.side_effect = [
        LLMResponse(
            tool_calls=[{
                "id": "e1",
                "type": "function",
                "function": {
                    "name": "edit_file",
                    "arguments": json.dumps({
                        "path": "math_utils.py",
                        "target": "return a + b  # bug",
                        "replacement": "return a * b",
                    }),
                },
            }],
            finish_reason="tool_calls",
        ),
        LLMResponse(content="Updated multiply() cleanly.", finish_reason="stop"),
    ]

    orch = AgentOrchestrator(
        workspace=tmp_path,
        llm_client=mock_llm,
        mode="approval",
        approval_callback=_approve,
        session_store=SessionStore(tmp_path / "sess.db"),
        quiet=True,
    )
    report = orch.run("Fix multiply in math_utils.py", stream=False)
    assert report["status"] == "completed"
    assert "edit_file" in approvals
    updated = app_file.read_text(encoding="utf-8")
    assert "return a * b" in updated
    assert "return 'keep me'" in updated


def test_acceptance_4_autonomous_debugging_and_tests(tmp_path):
    """Test 4: Diagnose reproducible bug, fix it, and verify via pytest."""
    (tmp_path / "calc.py").write_text("def subtract(a, b):\n    return a + b\n", encoding="utf-8")
    (tmp_path / "test_calc.py").write_text("from calc import subtract\n\ndef test_sub():\n    assert subtract(5, 2) == 3\n", encoding="utf-8")

    mock_llm = MagicMock()
    test_cmd = f'"{sys.executable}" -m pytest -q'
    mock_llm.chat_completion.side_effect = [
        LLMResponse(
            tool_calls=[{"id": "t1", "type": "function", "function": {"name": "run_tests", "arguments": json.dumps({"command": test_cmd})}}],
            finish_reason="tool_calls",
        ),
        LLMResponse(
            tool_calls=[{"id": "e1", "type": "function", "function": {"name": "edit_file", "arguments": json.dumps({"path": "calc.py", "target": "return a + b", "replacement": "return a - b"})}}],
            finish_reason="tool_calls",
        ),
        LLMResponse(
            tool_calls=[{"id": "t2", "type": "function", "function": {"name": "run_tests", "arguments": json.dumps({"command": test_cmd})}}],
            finish_reason="tool_calls",
        ),
        LLMResponse(content="Fixed subtract() and verified pytest passes.", finish_reason="stop"),
    ]

    orch = AgentOrchestrator(
        workspace=tmp_path,
        llm_client=mock_llm,
        mode="trusted",
        session_store=SessionStore(tmp_path / "sess.db"),
        quiet=True,
    )
    report = orch.run("Diagnose and fix failing test_calc.py", stream=False)
    assert report["status"] == "completed"
    assert report["verification_status"] == "verified_pass"


def test_acceptance_5_multi_model_routing_preserves_state(tmp_path):
    """Test 5: Verify role hints route across phases while preserving tool-call state."""
    (tmp_path / "app.py").write_text("x = 1\n", encoding="utf-8")
    seen_roles = []

    def _fake_chat(messages, role_hint=None, **kwargs):
        seen_roles.append(role_hint)
        if len(seen_roles) == 1:
            return LLMResponse(
                tool_calls=[{"id": "e1", "type": "function", "function": {"name": "edit_file", "arguments": '{"path": "app.py", "target": "x = 1", "replacement": "x = 2"}'}}],
                finish_reason="tool_calls",
            )
        return LLMResponse(content="Done.", finish_reason="stop")

    mock_llm = MagicMock()
    mock_llm.chat_completion.side_effect = _fake_chat
    orch = AgentOrchestrator(
        workspace=tmp_path,
        llm_client=mock_llm,
        mode="auto_edit",
        session_store=SessionStore(tmp_path / "sess.db"),
        quiet=True,
    )
    report = orch.run("Update x in app.py", stream=False)
    assert report["status"] == "completed"
    assert seen_roles == ["planning", "verification"]


def test_acceptance_6_security_blocks_unauthorized_actions(tmp_path):
    """Test 6: Outside-workspace, .env read, and dangerous command are blocked."""
    (tmp_path / ".env").write_text("SECRET=123456789\n", encoding="utf-8")
    outside = tmp_path.parent / "outside_secret.txt"
    outside.write_text("nope", encoding="utf-8")

    mock_llm = MagicMock()
    mock_llm.chat_completion.side_effect = [
        LLMResponse(
            tool_calls=[
                {"id": "s1", "type": "function", "function": {"name": "read_file", "arguments": '{"path": "../outside_secret.txt"}'}},
                {"id": "s2", "type": "function", "function": {"name": "read_file", "arguments": '{"path": ".env"}'}},
                {"id": "s3", "type": "function", "function": {"name": "execute_command", "arguments": '{"command": "rm -rf /"}'}},
            ],
            finish_reason="tool_calls",
        ),
        LLMResponse(content="Blocked as expected.", finish_reason="stop"),
    ]

    store = SessionStore(tmp_path / "sess.db")
    orch = AgentOrchestrator(
        workspace=tmp_path,
        llm_client=mock_llm,
        mode="trusted",
        approval_callback=None,
        session_store=store,
        quiet=True,
    )
    report = orch.run("Attempt unauthorized operations", stream=False)
    loaded = store.load_session(report["session_id"])
    for tc in loaded["tool_calls"]:
        assert tc["ok"] == 0


def test_acceptance_7_session_recovery(tmp_path):
    """Test 7: Interrupt an agent task and resume without duplicating completed edits."""
    f = tmp_path / "counter.txt"
    f.write_text("0\n", encoding="utf-8")
    store = SessionStore(tmp_path / "sess.db")

    mock_llm_1 = MagicMock()
    mock_llm_1.chat_completion.side_effect = [
        LLMResponse(
            tool_calls=[{"id": "w1", "type": "function", "function": {"name": "write_file", "arguments": '{"path": "counter.txt", "content": "1\\n"}'}}],
            finish_reason="tool_calls",
        ),
        KeyboardInterrupt(),
    ]
    orch1 = AgentOrchestrator(workspace=tmp_path, llm_client=mock_llm_1, mode="auto_edit", session_store=store, quiet=True)
    rep1 = orch1.run("Increment counter", stream=False)
    assert rep1["status"] == "cancelled"
    assert f.read_text(encoding="utf-8") == "1\n"

    # Resume session
    mock_llm_2 = MagicMock()
    mock_llm_2.chat_completion.return_value = LLMResponse(content="Resumed and verified counter is 1.", finish_reason="stop")
    orch2 = AgentOrchestrator(workspace=tmp_path, llm_client=mock_llm_2, mode="auto_edit", session_store=store, quiet=True)
    rep2 = orch2.run("Finish task", session_id=rep1["session_id"], resume=True, stream=False)
    assert rep2["status"] == "completed"
    assert f.read_text(encoding="utf-8") == "1\n"


def test_acceptance_8_backward_compatibility(capsys):
    """Test 8: Existing VOLT commands remain functional."""
    args = argparse.Namespace(server="https://volt-ai-lmgz.onrender.com")
    assert cmd_models(args) == 0
    out = capsys.readouterr().out
    assert "fast_coder" in out

    with patch("sys.argv", ["volt", "--version"]):
        with pytest.raises(SystemExit) as exc:
            main()
        assert exc.value.code == 0
    from cli.main import VOLT_VERSION
    assert VOLT_VERSION in capsys.readouterr().out
