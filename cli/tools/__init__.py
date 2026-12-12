"""
VOLT-AI 2.0 Centralized Tool Registry & Execution Engine.

Provides structured JSON-Schema tool definitions, argument validation,
permission gating, output truncation, execution timing, and OpenAI
function-calling schema export.
"""
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

from cli.security import SecurityPolicy, SecurityViolationError, scrub_secrets

DEFAULT_MAX_OUTPUT_CHARS = 32000


@dataclass
class ToolResult:
    tool_name: str
    ok: bool
    output: str
    error: Optional[str] = None
    truncated: bool = False
    duration_ms: int = 0
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_model_text(self) -> str:
        """Format result cleanly for LLM tool-response messages (secrets redacted)."""
        if self.ok:
            body = scrub_secrets(self.output) or ""
            if self.truncated:
                body += "\n...[output truncated due to size limit]"
            return body
        err = scrub_secrets(self.error or "Unknown tool error") or "Unknown tool error"
        out = scrub_secrets(self.output) or ""
        if out:
            return f"ERROR: {err}\n{out}"
        return f"ERROR: {err}"


@dataclass
class ToolDefinition:
    name: str
    description: str
    parameters: Dict[str, Any]
    permission_level: str
    handler: Callable[[Dict[str, Any], "ToolContext"], ToolResult]
    read_only_safe: bool = True
    max_output_chars: int = DEFAULT_MAX_OUTPUT_CHARS
    preview_fn: Optional[Callable[[Dict[str, Any], "ToolContext"], Optional[str]]] = None

    def to_openai_tool(self) -> Dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


@dataclass
class ToolContext:
    policy: SecurityPolicy
    session_id: str = "default"
    on_file_modified: Optional[Callable[[str, str], None]] = None
    extra: Dict[str, Any] = field(default_factory=dict)


def _check_type(val: Any, expected: str) -> bool:
    if expected == "string":
        return isinstance(val, str)
    if expected == "integer":
        return isinstance(val, int) and not isinstance(val, bool)
    if expected == "number":
        return isinstance(val, (int, float)) and not isinstance(val, bool)
    if expected == "boolean":
        return isinstance(val, bool)
    if expected == "array":
        return isinstance(val, list)
    if expected == "object":
        return isinstance(val, dict)
    return True


def validate_tool_arguments(schema: Dict[str, Any], args: Any) -> Tuple[bool, Optional[str]]:
    """Validate tool arguments against a JSON Schema object definition."""
    if not isinstance(args, dict):
        return False, "Tool arguments must be a JSON object."
    required = schema.get("required") or []
    for req_key in required:
        if req_key not in args or args[req_key] is None:
            return False, f"Missing required argument: '{req_key}'."

    props = schema.get("properties") or {}
    for key, val in args.items():
        if key not in props:
            continue
        if val is None:
            continue
        prop_schema = props[key]
        expected_type = prop_schema.get("type")
        if expected_type and not _check_type(val, expected_type):
            return False, f"Argument '{key}' must be of type '{expected_type}'."
        enum_vals = prop_schema.get("enum")
        if enum_vals and val not in enum_vals:
            return False, f"Argument '{key}' must be one of {enum_vals}."
    return True, None


def truncate_output(text: str, limit: int = DEFAULT_MAX_OUTPUT_CHARS) -> Tuple[str, bool]:
    if len(text) <= limit:
        return text, False
    head = int(limit * 0.7)
    tail = limit - head - 60
    if tail < 0:
        return text[:limit], True
    return text[:head] + "\n\n... [middle truncated] ...\n\n" + text[-tail:], True


class ToolRegistry:
    """Centralized registry for all VOLT-AI 2.0 local tools."""

    def __init__(self) -> None:
        self._tools: Dict[str, ToolDefinition] = {}

    def register(self, tool: ToolDefinition) -> None:
        self._tools[tool.name] = tool

    def get(self, name: str) -> Optional[ToolDefinition]:
        return self._tools.get(name)

    def list_tools(self) -> List[ToolDefinition]:
        return list(self._tools.values())

    def names(self) -> List[str]:
        return list(self._tools.keys())

    def to_openai_tools(self, read_only_only: bool = False) -> List[Dict[str, Any]]:
        tools = self._tools.values()
        if read_only_only:
            tools = [t for t in tools if t.read_only_safe]
        return [t.to_openai_tool() for t in tools]

    def execute(self, name: str, arguments: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        t0 = time.perf_counter()
        tool = self._tools.get(name)
        if not tool:
            return ToolResult(
                tool_name=name,
                ok=False,
                output="",
                error=f"Unknown tool: '{name}'",
                duration_ms=int((time.perf_counter() - t0) * 1000),
            )

        valid, err_msg = validate_tool_arguments(tool.parameters, arguments)
        if not valid:
            return ToolResult(
                tool_name=name,
                ok=False,
                output="",
                error=f"Invalid arguments for '{name}': {err_msg}",
                duration_ms=int((time.perf_counter() - t0) * 1000),
            )

        summary = _summarize_call(name, arguments)
        approval_args = dict(arguments)
        if tool.preview_fn is not None:
            try:
                preview_diff = tool.preview_fn(arguments, ctx)
                if preview_diff:
                    approval_args["_preview_diff"] = preview_diff
            except SecurityViolationError as sec_err:
                return ToolResult(
                    tool_name=name,
                    ok=False,
                    output="",
                    error=str(sec_err),
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                )
            except Exception:
                pass
        allowed, reason = ctx.policy.check_permission(name, tool.permission_level, summary, approval_args)
        if not allowed:
            return ToolResult(
                tool_name=name,
                ok=False,
                output="",
                error=reason,
                duration_ms=int((time.perf_counter() - t0) * 1000),
            )

        try:
            res = tool.handler(arguments, ctx)
            res.duration_ms = int((time.perf_counter() - t0) * 1000)
            if res.output:
                trimmed, was_trunc = truncate_output(res.output, tool.max_output_chars)
                res.output = trimmed
                res.truncated = res.truncated or was_trunc
            return res
        except SecurityViolationError as sec_err:
            return ToolResult(
                tool_name=name,
                ok=False,
                output="",
                error=str(sec_err),
                duration_ms=int((time.perf_counter() - t0) * 1000),
            )
        except Exception as exc:
            return ToolResult(
                tool_name=name,
                ok=False,
                output="",
                error=f"{type(exc).__name__}: {exc}",
                duration_ms=int((time.perf_counter() - t0) * 1000),
            )


def _summarize_call(name: str, args: Dict[str, Any]) -> str:
    if "path" in args:
        return f"{name}({args['path']})"
    if "command" in args:
        cmd = str(args["command"])
        return f"{name}({cmd[:80]}{'...' if len(cmd) > 80 else ''})"
    if "source" in args and "destination" in args:
        return f"{name}({args['source']} -> {args['destination']})"
    return f"{name}({', '.join(f'{k}={str(v)[:30]}' for k, v in list(args.items())[:3])})"


def create_default_registry() -> ToolRegistry:
    """Instantiate and populate the full VOLT-AI 2.0 tool registry."""
    from cli.tools.filesystem import register_filesystem_tools
    from cli.tools.search import register_search_tools
    from cli.tools.workspace import register_workspace_tools
    from cli.tools.terminal import register_terminal_tools
    from cli.tools.git_tools import register_git_tools
    from cli.tools.tasks import register_task_tools
    from cli.tools.subagent import register_subagent_tools

    registry = ToolRegistry()
    register_filesystem_tools(registry)
    register_search_tools(registry)
    register_workspace_tools(registry)
    register_terminal_tools(registry)
    register_git_tools(registry)
    register_task_tools(registry)
    register_subagent_tools(registry)
    return registry
