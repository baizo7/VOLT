"""
Unit tests for VOLT-AI 2.0 Terminal Theme & Boundary Dividers.
"""
from pathlib import Path
from unittest.mock import MagicMock, patch

from cli import ui
from cli.main import cmd_chat


def test_agy_banners_and_dividers_unicode_and_ascii(capsys, monkeypatch):
    # Test Unicode mode
    monkeypatch.setattr(ui, "USE_UNICODE", True)
    ui.print_agent_banner("2.0.0", "VOLT-AI", Path("D:/projects/VOLT"), "approval", "sess_123")
    ui.print_chat_banner("2.0.0", "https://volt-ai-lmgz.onrender.com")
    ui.print_task_divider("Task Complete", style="task")
    ui.print_session_boundary("Previous Chat Ended · New Chat Session Started")
    out_uni = capsys.readouterr().out
    assert "Agentic Coding Engine" in out_uni
    assert "VOLT-AI - Interactive Multi-Model Terminal" in out_uni
    assert "Task Complete" in out_uni
    assert "Previous Chat Ended" in out_uni
    assert "╭" in out_uni and "═" in out_uni

    # Test ASCII fallback mode (e.g. legacy cp1252 console)
    monkeypatch.setattr(ui, "USE_UNICODE", False)
    ui.print_agent_banner("2.0.0", "VOLT-AI", Path("D:/projects/VOLT"), "approval", "sess_123")
    ui.print_session_boundary("Old vs New")
    out_ascii = capsys.readouterr().out
    assert "+--" in out_ascii
    assert "Old vs New" in out_ascii


def test_final_report_emits_task_divider_and_checklist(capsys, monkeypatch):
    monkeypatch.setattr(ui, "USE_UNICODE", True)
    ui.print_final_report({
        "status": "completed",
        "verification_status": "verified_pass",
        "iterations": 3,
        "tool_calls_count": 4,
        "tokens_in": 120,
        "tokens_out": 80,
        "duration_sec": 1.25,
        "modified_files": ["app.py"],
        "checkpoint_id": "cp_123",
        "tasks": [
            {"id": "t1", "title": "Inspect project", "status": "completed"},
            {"id": "t2", "title": "Run tests", "status": "in_progress"},
        ],
    })
    out = capsys.readouterr().out
    assert "Execution Summary" in out
    assert "Inspect project" in out
    assert "Ready for Next Task" in out


def test_chat_turn_and_clear_dividers(capsys):
    mock_args = MagicMock()
    mock_args.server = "http://testserver"
    mock_args.key = "sk-test"
    mock_args.user = "tester"
    mock_args.project = "demo"
    mock_args.write = False
    mock_args.apply = False

    with patch("cli.main.query_observer_coder", return_value=("Hello!", {"track": "fast_coding", "specialists": "fast_coder"})):
        with patch("builtins.input", side_effect=["hi", "/clear", "exit"]):
            ret = cmd_chat(mock_args)
    assert ret == 0
    out = capsys.readouterr().out
    assert "End of Turn #1" in out
    assert "Previous Chat Ended · New Chat Session Started" in out
    assert "VOLT-AI Chat Session Ended" in out


def test_agy_cli_prompt_bar_and_slash_menu(capsys, tmp_path):
    ui.print_prompt_bar(tmp_path, "VOLT-AI", "auto_edit")
    ui.print_assistant_header("VOLT-AI", "heavy_coder")
    ui.print_slash_menu(is_agent=True)
    out = capsys.readouterr().out
    assert "mode: auto_edit" in out
    assert "heavy_coder" in out
    assert "/acceptedit" in out
    assert "/checkpoint" in out
