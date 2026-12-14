"""Tests for the HumanEval benchmark runner and evaluator."""

import gzip
import json
from pathlib import Path
from typing import Any, Dict

import httpx
import pytest

from benchmarks.humaneval import (
    SAMPLE_HUMANEVAL_PROBLEMS,
    build_executable_program,
    evaluate_humaneval_completion,
    format_humaneval_markdown_report,
    load_humaneval_problems,
    run_humaneval_benchmark,
)


def test_load_humaneval_jsonl_and_gz(tmp_path: Path) -> None:
    rows = [
        {
            "task_id": p.task_id,
            "prompt": p.prompt,
            "entry_point": p.entry_point,
            "test": p.test,
            "canonical_solution": "",
        }
        for p in SAMPLE_HUMANEVAL_PROBLEMS
    ]
    jsonl_path = tmp_path / "HumanEval.jsonl"
    jsonl_path.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")

    loaded = load_humaneval_problems(jsonl_path, limit=2)
    assert len(loaded) == 2
    assert loaded[0].task_id == "HumanEval/0"

    gz_path = tmp_path / "HumanEval.jsonl.gz"
    with gzip.open(gz_path, "wt", encoding="utf-8") as fh:
        fh.write("\n".join(json.dumps(r) for r in rows))

    loaded_gz = load_humaneval_problems(gz_path)
    assert len(loaded_gz) == 3
    assert loaded_gz[2].entry_point == "mean_absolute_deviation"


def test_evaluate_full_function_and_body_only_completions() -> None:
    p_close = SAMPLE_HUMANEVAL_PROBLEMS[0]
    full_code = (
        "```python\n"
        "def has_close_elements(numbers: List[float], threshold: float) -> bool:\n"
        "    for i, a in enumerate(numbers):\n"
        "        for b in numbers[i + 1:]:\n"
        "            if abs(a - b) < threshold:\n"
        "                return True\n"
        "    return False\n"
        "```"
    )
    res_full = evaluate_humaneval_completion(p_close, full_code, timeout_sec=5.0)
    assert res_full["passed"] is True
    assert res_full["error"] is None

    p_trunc = SAMPLE_HUMANEVAL_PROBLEMS[1]
    body_only = "    return number % 1.0"
    prog = build_executable_program(p_trunc, body_only)
    assert "def truncate_number" in prog
    res_body = evaluate_humaneval_completion(p_trunc, body_only, timeout_sec=5.0)
    assert res_body["passed"] is True


def test_evaluate_failure_and_timeout() -> None:
    p_trunc = SAMPLE_HUMANEVAL_PROBLEMS[1]
    wrong = "def truncate_number(number: float) -> float:\n    return 0.0\n"
    res_wrong = evaluate_humaneval_completion(p_trunc, wrong, timeout_sec=5.0)
    assert res_wrong["passed"] is False
    assert "AssertionError" in (res_wrong["error"] or "")

    infinite = "def truncate_number(number: float) -> float:\n    while True:\n        pass\n"
    res_timeout = evaluate_humaneval_completion(p_trunc, infinite, timeout_sec=0.5)
    assert res_timeout["passed"] is False
    assert "TimeoutExpired" in (res_timeout["error"] or "")


@pytest.mark.asyncio
async def test_run_humaneval_benchmark_mocked_comparison(monkeypatch: pytest.MonkeyPatch) -> None:
    solutions: Dict[str, str] = {
        "has_close_elements": (
            "def has_close_elements(numbers: List[float], threshold: float) -> bool:\n"
            "    for i, a in enumerate(numbers):\n"
            "        for b in numbers[i + 1:]:\n"
            "            if abs(a - b) < threshold:\n"
            "                return True\n"
            "    return False\n"
        ),
        "truncate_number": "def truncate_number(number: float) -> float:\n    return number % 1.0\n",
        "mean_absolute_deviation": (
            "def mean_absolute_deviation(numbers: List[float]) -> float:\n"
            "    mean = sum(numbers) / len(numbers)\n"
            "    return sum(abs(x - mean) for x in numbers) / len(numbers)\n"
        ),
    }

    def _handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        model = body["model"]
        prompt = body["messages"][-1]["content"]
        # VOLT-AI solves all 3; baseline fails truncate_number
        if "truncate_number" in prompt and model != "VOLT-AI":
            answer = "def truncate_number(number: float) -> float:\n    return 0.0\n"
        else:
            answer = next(v for k, v in solutions.items() if k in prompt)
        return httpx.Response(
            200,
            headers={"x-volt-specialists": "fast_coder" if model == "VOLT-AI" else ""},
            json={
                "choices": [{"message": {"content": f"```python\n{answer}\n```"}}],
                "usage": {"prompt_tokens": 50, "completion_tokens": 30},
            },
        )

    transport = httpx.MockTransport(_handler)
    orig_client = httpx.AsyncClient

    def _patched_client(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
        kwargs["transport"] = transport
        return orig_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", _patched_client)

    results = await run_humaneval_benchmark(
        problems=SAMPLE_HUMANEVAL_PROBLEMS,
        models=["VOLT-AI", "baseline-single"],
        base_url="http://mock-volt.local",
    )
    assert results["total_problems"] == 3
    assert results["models"]["VOLT-AI"]["pass_at_1"] == 1.0
    assert results["models"]["baseline-single"]["passes"] == 2
    assert results["models"]["baseline-single"]["fails"] == 1

    md = format_humaneval_markdown_report(results)
    assert "VOLT-AI" in md
    assert "100.0%" in md
    assert "66.7%" in md
