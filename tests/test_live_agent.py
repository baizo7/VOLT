"""
Opt-in Live LLM Benchmark & End-to-End Agent Verification.

Skipped by default in CI; enable explicitly with:
  VOLT_LIVE_TEST=1 OPENROUTER_API_KEY=... py -3 -m pytest tests/test_live_agent.py -m integration
"""
import os
from pathlib import Path
import pytest

from cli.agent import AgentOrchestrator
from cli.llm_client import LLMClient
from cli.session import SessionStore


@pytest.mark.integration
def test_live_agent_read_only_benchmark(tmp_path):
    if os.environ.get("VOLT_LIVE_TEST") != "1":
        pytest.skip("Set VOLT_LIVE_TEST=1 to run live LLM agent benchmark.")
    api_key = (
        os.environ.get("OPENROUTER_API_KEY")
        or os.environ.get("GEMINI_API_KEY")
        or os.environ.get("DEEPSEEK_API_KEY")
        or os.environ.get("OPENAI_API_KEY")
    )
    if not api_key:
        pytest.skip("No live API key found in environment.")

    (tmp_path / "hello.py").write_text("def greet():\n    return 'volt-live-ok'\n", encoding="utf-8")
    server = os.environ.get("VOLT_SERVER_URL", "https://volt-ai-lmgz.onrender.com")
    client = LLMClient(server_url=server, api_key=api_key, user="live-bench", project="bench")
    orch = AgentOrchestrator(
        workspace=tmp_path,
        llm_client=client,
        mode="read_only",
        max_steps=6,
        session_store=SessionStore(tmp_path / "live_sess.db"),
        quiet=True,
    )
    report = orch.run("Read hello.py and report the exact string returned by greet().", stream=False)
    assert report["status"] == "completed"
    assert "volt-live-ok" in report["final_answer"]
