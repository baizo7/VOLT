"""
Standardized HumanEval Benchmark Runner & Comparator for VOLT-AI 2.0.

Loads standard OpenAI HumanEval JSONL/JSONL.GZ datasets, evaluates single
models vs. VOLT-AI's routed multi-model pipeline, verifies solutions in
timeout-bounded subprocesses, and generates JSON + Markdown reports.
"""

from __future__ import annotations

import argparse
import asyncio
import gzip
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

from benchmarks.runner import extract_code_block

OFFICIAL_HUMANEVAL_URL = (
    "https://github.com/openai/human-eval/raw/master/data/HumanEval.jsonl.gz"
)
DEFAULT_CACHE_PATH = Path.home() / ".volt-ai" / "benchmarks" / "HumanEval.jsonl.gz"


@dataclass
class HumanEvalProblem:
    task_id: str
    prompt: str
    entry_point: str
    test: str
    canonical_solution: str = ""


SAMPLE_HUMANEVAL_PROBLEMS: List[HumanEvalProblem] = [
    HumanEvalProblem(
        task_id="HumanEval/0",
        prompt=(
            "from typing import List\n\n\n"
            "def has_close_elements(numbers: List[float], threshold: float) -> bool:\n"
            '    """ Check if in given list of numbers, are any two numbers closer to each other than\n'
            "    given threshold.\n"
            "    >>> has_close_elements([1.0, 2.0, 3.0], 0.5)\n"
            "    False\n"
            "    >>> has_close_elements([1.0, 2.8, 3.0, 4.0, 5.0, 2.0], 0.3)\n"
            "    True\n"
            '    """\n'
        ),
        entry_point="has_close_elements",
        test=(
            "def check(candidate):\n"
            "    assert candidate([1.0, 2.0, 3.9, 4.0, 5.0, 2.2], 0.3) == True\n"
            "    assert candidate([1.0, 2.0, 3.9, 4.0, 5.0, 2.2], 0.05) == False\n"
            "    assert candidate([1.0, 2.0, 5.9, 4.0, 5.0], 0.95) == True\n"
            "    assert candidate([1.0, 2.0, 5.9, 4.0, 5.0], 0.8) == False\n"
        ),
    ),
    HumanEvalProblem(
        task_id="HumanEval/2",
        prompt=(
            "def truncate_number(number: float) -> float:\n"
            '    """ Given a positive floating point number, it can be decomposed into\n'
            "    and integer part (largest integer smaller than given number) and decimals\n"
            "    (leftover part always smaller than 1).\n\n"
            "    Return the decimal part of the number.\n"
            "    >>> truncate_number(3.5)\n"
            "    0.5\n"
            '    """\n'
        ),
        entry_point="truncate_number",
        test=(
            "def check(candidate):\n"
            "    assert candidate(3.5) == 0.5\n"
            "    assert abs(candidate(1.33) - 0.33) < 1e-6\n"
            "    assert abs(candidate(123.456) - 0.456) < 1e-6\n"
        ),
    ),
    HumanEvalProblem(
        task_id="HumanEval/4",
        prompt=(
            "from typing import List\n\n\n"
            "def mean_absolute_deviation(numbers: List[float]) -> float:\n"
            '    """ For a given list of input numbers, calculate Mean Absolute Deviation\n'
            "    around the mean of this dataset.\n"
            "    >>> mean_absolute_deviation([1.0, 2.0, 3.0, 4.0])\n"
            "    1.0\n"
            '    """\n'
        ),
        entry_point="mean_absolute_deviation",
        test=(
            "def check(candidate):\n"
            "    assert abs(candidate([1.0, 2.0, 3.0]) - 2.0 / 3.0) < 1e-6\n"
            "    assert abs(candidate([1.0, 2.0, 3.0, 4.0]) - 1.0) < 1e-6\n"
        ),
    ),
]


def download_humaneval_dataset(dest: Path = DEFAULT_CACHE_PATH) -> Path:
    """Download the official OpenAI HumanEval.jsonl.gz dataset to dest."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    urllib.request.urlretrieve(OFFICIAL_HUMANEVAL_URL, str(dest))
    return dest


def load_humaneval_problems(
    dataset_path: Optional[Path] = None,
    limit: Optional[int] = None,
) -> List[HumanEvalProblem]:
    """Load HumanEval problems from a .jsonl or .jsonl.gz file."""
    path = Path(dataset_path) if dataset_path else DEFAULT_CACHE_PATH
    if not path.exists():
        raise FileNotFoundError(
            f"HumanEval dataset not found at '{path}'. "
            "Pass --dataset <path> or --download to fetch it."
        )

    opener = gzip.open if path.suffix == ".gz" else open
    problems: List[HumanEvalProblem] = []
    with opener(path, "rt", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            problems.append(
                HumanEvalProblem(
                    task_id=row["task_id"],
                    prompt=row["prompt"],
                    entry_point=row["entry_point"],
                    test=row["test"],
                    canonical_solution=row.get("canonical_solution", ""),
                )
            )
            if limit is not None and len(problems) >= limit:
                break
    return problems


def build_executable_program(problem: HumanEvalProblem, model_output: str) -> str:
    """
    Combine model output with the HumanEval prompt and test harness.
    Handles both complete-function responses and body-only completions.
    """
    code = extract_code_block(model_output)
    has_def = f"def {problem.entry_point}" in code

    if has_def:
        # Preserve any top-level imports from the problem prompt if omitted by the model
        prompt_imports = "\n".join(
            ln for ln in problem.prompt.splitlines()
            if ln.startswith("import ") or ln.startswith("from ")
        )
        solution_block = f"{prompt_imports}\n{code}" if prompt_imports else code
    else:
        # Treat response as indented function body (or normalize indentation)
        lines = code.splitlines()
        if lines and not lines[0].startswith((" ", "\t")):
            lines = [("    " + ln if ln.strip() else "") for ln in lines]
        solution_block = problem.prompt.rstrip("\n") + "\n" + "\n".join(lines) + "\n"

    return (
        "from typing import *\n"
        f"{solution_block}\n\n"
        f"{problem.test}\n\n"
        f"check({problem.entry_point})\n"
    )


def evaluate_humaneval_completion(
    problem: HumanEvalProblem,
    model_output: str,
    timeout_sec: float = 5.0,
) -> Dict[str, Any]:
    """Run a single HumanEval solution in an isolated subprocess with timeout."""
    program = build_executable_program(problem, model_output)
    tmp_path = ""
    t0 = time.perf_counter()
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".py", encoding="utf-8", delete=False
        ) as tmp:
            tmp.write(program)
            tmp_path = tmp.name

        proc = subprocess.run(
            [sys.executable, tmp_path],
            capture_output=True,
            text=True,
            timeout=timeout_sec,
        )
        duration_ms = int((time.perf_counter() - t0) * 1000)
        if proc.returncode == 0:
            return {"passed": True, "error": None, "duration_ms": duration_ms}
        err_tail = (proc.stderr or proc.stdout or f"Exit code {proc.returncode}").strip().splitlines()
        return {
            "passed": False,
            "error": err_tail[-1][:200] if err_tail else f"Exit code {proc.returncode}",
            "duration_ms": duration_ms,
        }
    except subprocess.TimeoutExpired:
        return {
            "passed": False,
            "error": f"TimeoutExpired after {timeout_sec}s",
            "duration_ms": int((time.perf_counter() - t0) * 1000),
        }
    except Exception as exc:
        return {
            "passed": False,
            "error": f"{type(exc).__name__}: {exc}",
            "duration_ms": int((time.perf_counter() - t0) * 1000),
        }
    finally:
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


async def run_humaneval_task(
    client: httpx.AsyncClient,
    base_url: str,
    problem: HumanEvalProblem,
    model: str,
    api_key: Optional[str] = None,
    timeout_sec: float = 5.0,
) -> Dict[str, Any]:
    """Request a completion for a single HumanEval problem and verify it."""
    headers: Dict[str, str] = {
        "Content-Type": "application/json",
        "X-Task-Id": f"{problem.task_id}-{model}",
        "X-Project": "humaneval-benchmark",
    }
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    system_prompt = (
        "Complete the following Python function cleanly and accurately. "
        "Return only valid Python code (inside ```python ... ``` or plain code) "
        "implementing the full function signature."
    )
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": problem.prompt},
        ],
        "temperature": 0.0,
        "stream": False,
    }

    t0 = time.perf_counter()
    try:
        resp = await client.post(
            f"{base_url.rstrip('/')}/v1/chat/completions",
            json=payload,
            headers=headers,
        )
    except Exception as exc:
        return {
            "task_id": problem.task_id,
            "model": model,
            "passed": False,
            "latency_ms": int((time.perf_counter() - t0) * 1000),
            "tokens_in": 0,
            "tokens_out": 0,
            "specialists": "",
            "error": f"RequestError: {exc}",
        }

    latency_ms = int((time.perf_counter() - t0) * 1000)
    if resp.status_code != 200:
        return {
            "task_id": problem.task_id,
            "model": model,
            "passed": False,
            "latency_ms": latency_ms,
            "tokens_in": 0,
            "tokens_out": 0,
            "specialists": resp.headers.get("x-volt-specialists", ""),
            "error": f"HTTP {resp.status_code}: {resp.text[:160]}",
        }

    data = resp.json()
    content = (data.get("choices") or [{}])[0].get("message", {}).get("content") or ""
    usage = data.get("usage") or {}
    specialists = resp.headers.get("x-volt-specialists", "")
    eval_res = evaluate_humaneval_completion(problem, content, timeout_sec=timeout_sec)

    return {
        "task_id": problem.task_id,
        "model": model,
        "passed": eval_res["passed"],
        "latency_ms": latency_ms,
        "tokens_in": int(usage.get("prompt_tokens") or 0),
        "tokens_out": int(usage.get("completion_tokens") or 0),
        "specialists": specialists,
        "error": eval_res["error"],
    }


def summarize_humaneval_results(
    runs: List[Dict[str, Any]],
    models: List[str],
    total_problems: int,
) -> Dict[str, Any]:
    """Aggregate pass@1, latency percentiles, and token totals per model."""
    summary: Dict[str, Any] = {}
    for model in models:
        m_runs = [r for r in runs if r["model"] == model]
        passes = sum(1 for r in m_runs if r["passed"])
        total = len(m_runs)
        latencies = sorted(r["latency_ms"] for r in m_runs)
        avg_lat = int(sum(latencies) / total) if total else 0
        p50_lat = latencies[total // 2] if total else 0
        tok_in = sum(r.get("tokens_in", 0) for r in m_runs)
        tok_out = sum(r.get("tokens_out", 0) for r in m_runs)
        summary[model] = {
            "total": total,
            "passes": passes,
            "fails": total - passes,
            "pass_at_1": round((passes / total) if total else 0.0, 4),
            "avg_latency_ms": avg_lat,
            "p50_latency_ms": p50_lat,
            "tokens_in": tok_in,
            "tokens_out": tok_out,
        }

    return {
        "benchmark": "HumanEval",
        "total_problems": total_problems,
        "models": summary,
        "runs": runs,
    }


async def run_humaneval_benchmark(
    problems: List[HumanEvalProblem],
    models: Optional[List[str]] = None,
    base_url: str = "https://volt-ai-lmgz.onrender.com",
    api_key: Optional[str] = None,
    timeout_sec: float = 5.0,
) -> Dict[str, Any]:
    """Run HumanEval across one or more models and return aggregated results."""
    target_models = models or ["VOLT-AI"]
    runs: List[Dict[str, Any]] = []
    async with httpx.AsyncClient(timeout=120.0) as client:
        for model in target_models:
            for problem in problems:
                res = await run_humaneval_task(
                    client=client,
                    base_url=base_url,
                    problem=problem,
                    model=model,
                    api_key=api_key,
                    timeout_sec=timeout_sec,
                )
                runs.append(res)
    return summarize_humaneval_results(runs, target_models, len(problems))


def format_humaneval_markdown_report(results: Dict[str, Any]) -> str:
    """Format HumanEval comparison results into a clean Markdown leaderboard."""
    models_data = results.get("models", {})
    runs = results.get("runs", [])

    lines = [
        "# HumanEval Benchmark Report (VOLT-AI 2.0)",
        "",
        f"Problems evaluated: **{results.get('total_problems', 0)}**",
        "",
        "## Leaderboard (`pass@1`)",
        "",
        "| Model | Solved | Pass@1 | Avg Latency (ms) | P50 Latency (ms) | Tokens (In / Out) |",
        "| :--- | :---: | :---: | :---: | :---: | :---: |",
    ]

    sorted_models = sorted(
        models_data.items(),
        key=lambda item: item[1].get("pass_at_1", 0.0),
        reverse=True,
    )
    for model, stats in sorted_models:
        pct = f"{stats.get('pass_at_1', 0.0) * 100:.1f}%"
        lines.append(
            f"| `{model}` | {stats.get('passes', 0)}/{stats.get('total', 0)} | **{pct}** | "
            f"{stats.get('avg_latency_ms', 0)} | {stats.get('p50_latency_ms', 0)} | "
            f"{stats.get('tokens_in', 0)} / {stats.get('tokens_out', 0)} |"
        )

    lines.extend([
        "",
        "## Failed Tasks",
        "",
        "| Task ID | Model | Latency (ms) | Error |",
        "| :--- | :--- | :---: | :--- |",
    ])
    failed = [r for r in runs if not r.get("passed")]
    if not failed:
        lines.append("| *None* | - | - | All tasks passed |")
    else:
        for r in failed:
            err = (r.get("error") or "-").replace("\n", " ")
            if len(err) > 80:
                err = err[:77] + "..."
            lines.append(
                f"| `{r.get('task_id')}` | `{r.get('model')}` | {r.get('latency_ms', 0)} | {err} |"
            )

    return "\n".join(lines)


def _load_default_api_key() -> Optional[str]:
    key = os.environ.get("VOLT_API_KEY") or os.environ.get("OPENAI_API_KEY")
    if key:
        return key
    cfg_path = Path.home() / ".volt-ai" / "config.json"
    if cfg_path.exists():
        try:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
            return cfg.get("api_key") or None
        except Exception:
            pass
    return None


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Run HumanEval benchmark against VOLT-AI and baseline models.")
    parser.add_argument("--dataset", help="Path to HumanEval.jsonl or HumanEval.jsonl.gz")
    parser.add_argument("--download", action="store_true", help="Download official HumanEval.jsonl.gz if missing")
    parser.add_argument("--sample", action="store_true", help="Run built-in 3-problem HumanEval sanity subset")
    parser.add_argument("--models", default="VOLT-AI", help="Comma-separated models (e.g. VOLT-AI,deepseek/deepseek-chat)")
    parser.add_argument("--base-url", default="https://volt-ai-lmgz.onrender.com", help="VOLT-AI proxy base URL")
    parser.add_argument("--api-key", default=None, help="API key (defaults to VOLT_API_KEY / ~/.volt-ai/config.json)")
    parser.add_argument("--limit", type=int, default=None, help="Evaluate only the first N problems")
    parser.add_argument("--timeout", type=float, default=5.0, help="Per-problem execution timeout in seconds")
    parser.add_argument("--out-json", default=None, help="Write raw JSON results to file")
    parser.add_argument("--out-md", default=None, help="Write Markdown report to file")
    args = parser.parse_args(argv)

    if args.sample:
        problems = SAMPLE_HUMANEVAL_PROBLEMS[: args.limit] if args.limit else list(SAMPLE_HUMANEVAL_PROBLEMS)
    else:
        ds_path = Path(args.dataset) if args.dataset else DEFAULT_CACHE_PATH
        if args.download and not ds_path.exists():
            print(f"[+] Downloading HumanEval dataset to {ds_path}...")
            download_humaneval_dataset(ds_path)
        problems = load_humaneval_problems(ds_path, limit=args.limit)

    models = [m.strip() for m in args.models.split(",") if m.strip()]
    api_key = args.api_key or _load_default_api_key()

    print(f"[+] Running HumanEval ({len(problems)} problems) across models: {', '.join(models)}")
    results = asyncio.run(
        run_humaneval_benchmark(
            problems=problems,
            models=models,
            base_url=args.base_url,
            api_key=api_key,
            timeout_sec=args.timeout,
        )
    )
    md_report = format_humaneval_markdown_report(results)
    print("\n" + md_report)

    if args.out_json:
        Path(args.out_json).write_text(json.dumps(results, indent=2), encoding="utf-8")
    if args.out_md:
        Path(args.out_md).write_text(md_report, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
