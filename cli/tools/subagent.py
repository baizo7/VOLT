"""
VOLT-AI 2.0 Subagent Delegation Tool.

Allows the main AgentOrchestrator to delegate isolated read-only exploration
or analysis subtasks to a bounded child AgentOrchestrator without polluting
the parent conversation context.
"""
from typing import Any, Dict

from cli.security import PERM_READ
from cli.tools import ToolContext, ToolDefinition, ToolRegistry, ToolResult


def _delegate_subtask_handler(args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
    llm_client = ctx.extra.get("llm_client")
    session_store = ctx.extra.get("session_store")
    if llm_client is None:
        return ToolResult("delegate_subtask", False, "", "Subagent delegation unavailable: no LLMClient in context.")

    from cli.agent import AgentOrchestrator

    task_prompt = str(args["task"])
    max_steps = min(int(args.get("max_steps") or 8), 12)
    child = AgentOrchestrator(
        workspace=ctx.policy.workspace_root,
        llm_client=llm_client,
        mode="read_only",
        model=str(args.get("model") or ctx.extra.get("model") or "VOLT-AI"),
        max_steps=max_steps,
        session_store=session_store,
        quiet=True,
    )
    report = child.run(task_prompt, plan_only=False, stream=False)
    summary = (
        f"[Subagent {report['session_id']} | status={report['status']} | "
        f"iterations={report['iterations']} | tools={report['tool_calls_count']}]\n"
        f"{report.get('final_answer') or '(no summary returned)'}"
    )
    return ToolResult(
        "delegate_subtask",
        report["status"] in ("completed", "partial"),
        summary,
        error=None if report["status"] in ("completed", "partial") else report.get("final_answer"),
        metadata={"child_session_id": report["session_id"], "iterations": report["iterations"]},
    )


def register_subagent_tools(registry: ToolRegistry) -> None:
    registry.register(ToolDefinition(
        name="delegate_subtask",
        description="Delegate an isolated read-only exploration or code-analysis subtask to a bounded child agent.",
        parameters={
            "type": "object",
            "properties": {
                "task": {"type": "string", "description": "Clear, self-contained read-only analysis task."},
                "max_steps": {"type": "integer", "description": "Max child iterations (default 8, max 12)."},
                "model": {"type": "string", "description": "Optional specialist/model override."},
            },
            "required": ["task"],
        },
        permission_level=PERM_READ,
        handler=_delegate_subtask_handler,
        read_only_safe=True,
    ))
