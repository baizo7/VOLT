"""
Unit tests for VOLT-AI 2.0 Local-First & Hybrid Routing
(Ollama, LM Studio, vLLM, and local VOLT background daemon).
"""
import argparse
from unittest.mock import MagicMock, patch
import pytest

from cli.llm_client import LLMClient
from cli.local_runtime import detect_local_providers, resolve_local_endpoint
from cli.main import cmd_doctor, cmd_serve


def test_detect_local_providers_discovers_ollama_and_lmstudio(monkeypatch):
    def _fake_probe(url, timeout=1.0):
        if "11434" in url:
            return {"models": [{"name": "qwen2.5-coder:7b"}, {"name": "deepseek-r1:7b"}]}
        if "1234" in url:
            return {"data": [{"id": "lmstudio-community/qwen2.5-7b"}]}
        return None

    monkeypatch.setattr("cli.local_runtime._probe_json", _fake_probe)
    found = detect_local_providers()
    providers = {d["provider"]: d for d in found}
    assert "ollama" in providers
    assert "qwen2.5-coder:7b" in providers["ollama"]["models"]
    assert "lmstudio" in providers


def test_llm_client_local_only_and_hybrid_routing(monkeypatch):
    # 1. local_only=True with detected Ollama routes strictly to 127.0.0.1:11434/v1/chat/completions
    monkeypatch.setattr(
        "cli.local_runtime.resolve_local_endpoint",
        lambda custom_model=None: {"provider": "ollama", "base_url": "http://127.0.0.1:11434/v1", "model": "qwen2.5-coder:7b"},
    )
    c_local = LLMClient("https://volt-ai-lmgz.onrender.com", local_only=True)
    url, wire_model, is_local = c_local._resolve_target_endpoint("VOLT-AI")
    assert url == "http://127.0.0.1:11434/v1/chat/completions"
    assert wire_model == "qwen2.5-coder:7b"
    assert is_local is True

    # 2. hybrid=True fails over to local when remote server is offline
    c_hybrid = LLMClient("https://volt-ai-lmgz.onrender.com", hybrid=True)
    monkeypatch.setattr(c_hybrid, "warmup_server", lambda timeout_sec=2.0: False)
    url_h, _, is_local_h = c_hybrid._resolve_target_endpoint("VOLT-AI")
    assert url_h == "http://127.0.0.1:11434/v1/chat/completions"
    assert is_local_h is True

    # 3. sensitive_context=True refuses remote cloud when no local runtime exists
    monkeypatch.setattr("cli.local_runtime.resolve_local_endpoint", lambda custom_model=None: None)
    with pytest.raises(RuntimeError, match="Sensitive workspace context"):
        c_hybrid._resolve_target_endpoint("VOLT-AI", sensitive_context=True)

    with pytest.raises(RuntimeError, match="Local-only mode is active"):
        c_local._resolve_target_endpoint("VOLT-AI")


def test_cmd_serve_and_doctor(capsys, monkeypatch):
    monkeypatch.setattr(
        "cli.local_runtime.start_local_daemon",
        lambda host="127.0.0.1", port=8000: {"running": True, "pid": 1234, "url": "http://127.0.0.1:8000", "healthy": True, "log_file": "server.log"},
    )
    monkeypatch.setattr("cli.local_runtime.stop_local_daemon", lambda: True)
    monkeypatch.setattr(
        "cli.local_runtime.get_local_daemon_status",
        lambda host="127.0.0.1", port=8000: {"running": True, "pid": 1234, "url": "http://127.0.0.1:8000", "healthy": True},
    )
    monkeypatch.setattr(
        "cli.local_runtime.detect_local_providers",
        lambda: [{"provider": "ollama", "name": "Ollama", "base_url": "http://127.0.0.1:11434/v1", "models": ["qwen2.5-coder:7b"], "default_model": "qwen2.5-coder:7b"}],
    )

    assert cmd_serve(argparse.Namespace(serve_action="start", host="127.0.0.1", port=8000)) == 0
    assert cmd_serve(argparse.Namespace(serve_action="status", host="127.0.0.1", port=8000)) == 0
    assert cmd_serve(argparse.Namespace(serve_action="stop", host="127.0.0.1", port=8000)) == 0

    with patch("urllib.request.urlopen", side_effect=OSError("offline")):
        assert cmd_doctor(argparse.Namespace()) == 0
    out = capsys.readouterr().out
    assert "Ollama" in out
    assert "Local Daemon" in out


def test_cli_help_and_agent_help_no_format_error(capsys):
    from cli.main import main

    with patch("sys.argv", ["volt", "-h"]):
        with pytest.raises(SystemExit) as exc:
            main()
        assert exc.value.code == 0
    assert "serve" in capsys.readouterr().out

    with patch("sys.argv", ["volt", "agent", "-h"]):
        with pytest.raises(SystemExit) as exc:
            main()
        assert exc.value.code == 0
    assert "--local" in capsys.readouterr().out
