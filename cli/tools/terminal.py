"""
VOLT-AI 2.0 Local Terminal & Verification Tools.

Implements execute_command, get_command_output, run_tests,
run_build, run_linter, and run_formatter on the local machine.
"""
import importlib.util
import os
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from cli.security import PERM_EXECUTE, scrub_secrets
from cli.tools import ToolContext, ToolDefinition, ToolRegistry, ToolResult

_COMMAND_OUTPUTS: Dict[str, Dict[str, Any]] = {}


def _run_subprocess(
    command: str,
    cwd: Path,
    timeout_sec: int = 60,
    tool_name: str = "execute_command",
    stream_live: Optional[bool] = None,
) -> ToolResult:
    cmd_id = uuid.uuid4().hex[:8]
    env = os.environ.copy()
    if tool_name == "run_tests":
        env["PYTHONDONTWRITEBYTECODE"] = "1"

    if stream_live is None:
        stream_live = bool(hasattr(sys.stdout, "isatty") and sys.stdout.isatty() and not os.environ.get("PYTEST_CURRENT_TEST"))

    proc = subprocess.Popen(
        command,
        cwd=str(cwd),
        shell=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
        env=env,
    )
    out_lines: List[str] = []
    err_lines: List[str] = []

    def _drain(pipe: Any, dest: List[str], is_err: bool = False) -> None:
        try:
            for line in iter(pipe.readline, ""):
                clean_line = scrub_secrets(line) or ""
                dest.append(clean_line)
                if stream_live:
                    prefix = "    [stderr] " if is_err else "    "
                    try:
                        sys.stdout.write(prefix + clean_line)
                        sys.stdout.flush()
                    except Exception:
                        pass
        finally:
            try:
                pipe.close()
            except Exception:
                pass

    t_out = threading.Thread(target=_drain, args=(proc.stdout, out_lines, False), daemon=True)
    t_err = threading.Thread(target=_drain, args=(proc.stderr, err_lines, True), daemon=True)
    t_out.start()
    t_err.start()

    deadline = time.monotonic() + timeout_sec
    try:
        while proc.poll() is None:
            if time.monotonic() >= deadline:
                proc.kill()
                t_out.join(timeout=1)
                t_err.join(timeout=1)
                combined_partial = ("".join(out_lines) + "\n" + "".join(err_lines)).strip()
                _COMMAND_OUTPUTS[cmd_id] = {"command": command, "returncode": -1, "output": combined_partial}
                return ToolResult(
                    tool_name=tool_name,
                    ok=False,
                    output=combined_partial,
                    error=f"Command timed out after {timeout_sec}s (cmd_id={cmd_id}).",
                    metadata={"cmd_id": cmd_id, "timeout": True},
                )
            time.sleep(0.05)

        t_out.join(timeout=2)
        t_err.join(timeout=2)
        stdout = "".join(out_lines)
        stderr = "".join(err_lines)
        combined = stdout
        if stderr:
            combined = f"{stdout}\n[stderr]\n{stderr}".strip() if stdout else f"[stderr]\n{stderr}"
        _COMMAND_OUTPUTS[cmd_id] = {
            "command": command,
            "returncode": proc.returncode,
            "output": combined,
        }
        header = f"[cmd_id={cmd_id}] exit_code={proc.returncode}\n"
        return ToolResult(
            tool_name=tool_name,
            ok=(proc.returncode == 0),
            output=header + (combined or "(no output)"),
            error=None if proc.returncode == 0 else f"Command exited with code {proc.returncode}",
            metadata={"cmd_id": cmd_id, "exit_code": proc.returncode},
        )
    except KeyboardInterrupt:
        try:
            proc.kill()
        except Exception:
            pass
        raise


def _execute_command_handler(args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
    command = args["command"]
    timeout = min(int(args.get("timeout") or 60), 300)
    subdir = args.get("cwd")
    cwd = ctx.policy.validate_path(subdir, for_write=False) if subdir else ctx.policy.workspace_root
    return _run_subprocess(command, cwd, timeout_sec=timeout, tool_name="execute_command")


def _get_command_output_handler(args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
    cmd_id = args["cmd_id"]
    rec = _COMMAND_OUTPUTS.get(cmd_id)
    if not rec:
        return ToolResult("get_command_output", False, "", f"No recorded output for cmd_id '{cmd_id}'.")
    return ToolResult(
        "get_command_output",
        True,
        f"command: {rec['command']}\nexit_code: {rec['returncode']}\n{rec['output']}",
    )


def _detect_test_command(root: Path) -> Optional[str]:
    if (root / "pytest.ini").exists() or (root / "tests").exists() or (root / "pyproject.toml").exists():
        return f'"{sys.executable}" -m pytest'
    if (root / "package.json").exists():
        return "npm test"
    if (root / "Cargo.toml").exists():
        return "cargo test"
    if (root / "go.mod").exists():
        return "go test ./..."
    if (root / "pom.xml").exists():
        return "mvn test"
    return None


def _run_tests_handler(args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
    cmd = args.get("command") or _detect_test_command(ctx.policy.workspace_root)
    if not cmd:
        return ToolResult("run_tests", False, "", "Could not auto-detect test runner. Pass explicit 'command'.")
    timeout = min(int(args.get("timeout") or 120), 300)
    return _run_subprocess(cmd, ctx.policy.workspace_root, timeout_sec=timeout, tool_name="run_tests")


def _run_build_handler(args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
    root = ctx.policy.workspace_root
    cmd = args.get("command")
    if not cmd:
        if (root / "package.json").exists():
            cmd = "npm run build"
        elif (root / "Cargo.toml").exists():
            cmd = "cargo build"
        elif (root / "go.mod").exists():
            cmd = "go build ./..."
        elif (root / "pyproject.toml").exists():
            cmd = f'"{sys.executable}" -m compileall -q .'
        else:
            return ToolResult("run_build", False, "", "Could not auto-detect build command. Pass explicit 'command'.")
    timeout = min(int(args.get("timeout") or 120), 300)
    return _run_subprocess(cmd, root, timeout_sec=timeout, tool_name="run_build")


def _run_linter_handler(args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
    root = ctx.policy.workspace_root
    cmd = args.get("command")
    if not cmd:
        if (root / "package.json").exists():
            cmd = "npm run lint"
        elif (root / "Cargo.toml").exists():
            cmd = "cargo clippy"
        elif importlib.util.find_spec("ruff") is not None:
            cmd = f'"{sys.executable}" -m ruff check .'
        elif importlib.util.find_spec("flake8") is not None:
            cmd = f'"{sys.executable}" -m flake8 .'
        else:
            cmd = f'"{sys.executable}" -m compileall -q .'
    return _run_subprocess(cmd, root, timeout_sec=90, tool_name="run_linter")


def _run_formatter_handler(args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
    root = ctx.policy.workspace_root
    cmd = args.get("command")
    if not cmd:
        if (root / "package.json").exists():
            cmd = "npx prettier --check ."
        elif (root / "Cargo.toml").exists():
            cmd = "cargo fmt --check"
        elif importlib.util.find_spec("ruff") is not None:
            cmd = f'"{sys.executable}" -m ruff format --check .'
        elif importlib.util.find_spec("black") is not None:
            cmd = f'"{sys.executable}" -m black --check .'
        else:
            return ToolResult("run_formatter", True, "No Python formatter (ruff/black) installed; skipped formatting check.")
    return _run_subprocess(cmd, root, timeout_sec=90, tool_name="run_formatter")


def register_terminal_tools(registry: ToolRegistry) -> None:
    registry.register(ToolDefinition(
        name="execute_command",
        description="Execute a shell command locally inside the workspace directory.",
        parameters={
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "Shell command to execute."},
                "cwd": {"type": "string", "description": "Optional relative subdirectory."},
                "timeout": {"type": "integer", "description": "Timeout in seconds (default 60, max 300)."},
            },
            "required": ["command"],
        },
        permission_level=PERM_EXECUTE,
        handler=_execute_command_handler,
        read_only_safe=False,
    ))
    registry.register(ToolDefinition(
        name="get_command_output",
        description="Retrieve previously captured output for a command ID.",
        parameters={
            "type": "object",
            "properties": {"cmd_id": {"type": "string", "description": "Command ID returned by execute_command."}},
            "required": ["cmd_id"],
        },
        permission_level="read",
        handler=_get_command_output_handler,
        read_only_safe=True,
    ))
    registry.register(ToolDefinition(
        name="run_tests",
        description="Run the project's test suite (auto-detects pytest, npm test, cargo test, go test, etc.).",
        parameters={
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "Optional custom test command."},
                "timeout": {"type": "integer"},
            },
            "required": [],
        },
        permission_level=PERM_EXECUTE,
        handler=_run_tests_handler,
        read_only_safe=False,
    ))
    registry.register(ToolDefinition(
        name="run_build",
        description="Run the project build/compilation check.",
        parameters={
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "Optional custom build command."},
                "timeout": {"type": "integer"},
            },
            "required": [],
        },
        permission_level=PERM_EXECUTE,
        handler=_run_build_handler,
        read_only_safe=False,
    ))
    registry.register(ToolDefinition(
        name="run_linter",
        description="Run the project linter.",
        parameters={
            "type": "object",
            "properties": {"command": {"type": "string"}},
            "required": [],
        },
        permission_level=PERM_EXECUTE,
        handler=_run_linter_handler,
        read_only_safe=False,
    ))
    registry.register(ToolDefinition(
        name="run_formatter",
        description="Run the project code formatter.",
        parameters={
            "type": "object",
            "properties": {"command": {"type": "string"}},
            "required": [],
        },
        permission_level=PERM_EXECUTE,
        handler=_run_formatter_handler,
        read_only_safe=False,
    ))
