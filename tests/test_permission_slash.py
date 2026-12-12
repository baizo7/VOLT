"""
Unit tests for VOLT-AI 2.0 Quick Permission Slash Commands
(/plan, /auto, /acceptedit, /ask, /readonly, /permissions).
"""
import argparse
from unittest.mock import MagicMock, patch

from cli.agent import AgentOrchestrator
from cli.main import _handle_agent_slash, cmd_chat
from cli.session import SessionStore


def test_agent_slash_permission_switches(tmp_path, capsys):
    orch = AgentOrchestrator(
        workspace=tmp_path,
        llm_client=MagicMock(),
        mode="approval",
        session_store=SessionStore(tmp_path / "sess.db"),
        quiet=True,
    )
    args = argparse.Namespace(server="http://testserver")

    _handle_agent_slash("/acceptedit", orch, None, args)
    assert orch.policy.mode == "auto_edit"

    _handle_agent_slash("/auto", orch, None, args)
    assert orch.policy.mode == "trusted"

    _handle_agent_slash("/plan", orch, None, args)
    assert orch.policy.mode == "read_only"

    _handle_agent_slash("/ask", orch, None, args)
    assert orch.policy.mode == "approval"

    _handle_agent_slash("/readonly", orch, None, args)
    assert orch.policy.mode == "read_only"

    _handle_agent_slash("/permissions auto_edit", orch, None, args)
    assert orch.policy.mode == "auto_edit"

    # /plan <task> triggers read-only plan run instead of only toggling mode
    with patch.object(orch, "run") as mock_run:
        _handle_agent_slash("/plan Design auth flow", orch, None, args)
        mock_run.assert_called_once_with("Design auth flow", plan_only=True, stream=True)


def test_chat_permission_slash_commands_and_prompt(capsys):
    mock_args = MagicMock()
    mock_args.server = "http://testserver"
    mock_args.key = "sk-test"
    mock_args.user = "tester"
    mock_args.project = "demo"
    mock_args.write = False
    mock_args.apply = False

    prompts_seen = []

    def _fake_input(prompt_str=""):
        prompts_seen.append(prompt_str)
        seq = ["/acceptedit", "/auto", "/plan", "/ask", "exit"]
        return seq[len(prompts_seen) - 1]

    with patch("builtins.input", side_effect=_fake_input):
        ret = cmd_chat(mock_args)

    assert ret == 0
    assert "volt-ai [approval]>" in prompts_seen[0]
    assert "volt-ai [auto_edit]>" in prompts_seen[1]
    assert "volt-ai [trusted]>" in prompts_seen[2]
    assert "volt-ai [read_only]>" in prompts_seen[3]
    assert "volt-ai [approval]>" in prompts_seen[4]


def test_initial_api_key_prompt_and_slash_key_info(tmp_path, capsys, monkeypatch):
    from cli.main import _prompt_initial_api_key
    cfg = {}
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("cli.main.save_config", lambda c: None)
    with patch("builtins.input", return_value="sk-or-v1-test1234567890"):
        res = _prompt_initial_api_key(cfg, None)
    assert res == "sk-or-v1-test1234567890"
    assert cfg["api_key"] == "sk-or-v1-test1234567890"

    orch = AgentOrchestrator(
        workspace=tmp_path,
        llm_client=MagicMock(server_url="https://volt-ai-lmgz.onrender.com", api_key=None),
        mode="approval",
        session_store=SessionStore(tmp_path / "sess.db"),
        quiet=True,
    )
    args = argparse.Namespace(server="https://volt-ai-lmgz.onrender.com")
    _handle_agent_slash("/key sk-or-v1-updated9999", orch, None, args)
    assert orch.llm_client.api_key == "sk-or-v1-updated9999"
    _handle_agent_slash("/info", orch, None, args)
    out = capsys.readouterr().out
    assert "BYOK Active" in out
    assert "local tools ready" in out
