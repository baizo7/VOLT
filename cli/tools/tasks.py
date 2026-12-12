"""
VOLT-AI 2.0 Agent Task Management Tools.

Implements create_task, update_task, list_tasks, and complete_task
for tracking multi-step execution plans inside an agent session.
"""
import uuid
from typing import Any, Dict, List

from cli.security import PERM_READ
from cli.tools import ToolContext, ToolDefinition, ToolRegistry, ToolResult


def _get_task_store(ctx: ToolContext) -> List[Dict[str, Any]]:
    tasks = ctx.extra.setdefault("tasks", [])
    return tasks


def _create_task_handler(args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
    tasks = _get_task_store(ctx)
    task = {
        "id": f"t_{uuid.uuid4().hex[:6]}",
        "title": args["title"],
        "status": args.get("status") or "pending",
        "notes": args.get("notes") or "",
    }
    tasks.append(task)
    return ToolResult("create_task", True, f"Created task {task['id']}: {task['title']} [{task['status']}]", metadata=task)


def _update_task_handler(args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
    tasks = _get_task_store(ctx)
    tid = args["task_id"]
    for t in tasks:
        if t["id"] == tid:
            if "status" in args and args["status"]:
                t["status"] = args["status"]
            if "title" in args and args["title"]:
                t["title"] = args["title"]
            if "notes" in args and args["notes"] is not None:
                t["notes"] = args["notes"]
            return ToolResult("update_task", True, f"Updated task {tid}: [{t['status']}] {t['title']}", metadata=t)
    return ToolResult("update_task", False, "", f"Task '{tid}' not found.")


def _list_tasks_handler(args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
    tasks = _get_task_store(ctx)
    if not tasks:
        return ToolResult("list_tasks", True, "No tasks in current session.")
    lines = [f"[{t['id']}] ({t['status']}) {t['title']}" + (f" - {t['notes']}" if t.get("notes") else "") for t in tasks]
    return ToolResult("list_tasks", True, "\n".join(lines), metadata={"count": len(tasks)})


def _complete_task_handler(args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
    tasks = _get_task_store(ctx)
    tid = args["task_id"]
    for t in tasks:
        if t["id"] == tid:
            t["status"] = "completed"
            if args.get("notes"):
                t["notes"] = args["notes"]
            return ToolResult("complete_task", True, f"Completed task {tid}: {t['title']}", metadata=t)
    return ToolResult("complete_task", False, "", f"Task '{tid}' not found.")


def register_task_tools(registry: ToolRegistry) -> None:
    registry.register(ToolDefinition(
        name="create_task",
        description="Create a tracked subtask in the current agent session.",
        parameters={
            "type": "object",
            "properties": {
                "title": {"type": "string", "description": "Short imperative task title."},
                "status": {"type": "string", "enum": ["pending", "in_progress", "completed", "blocked"]},
                "notes": {"type": "string"},
            },
            "required": ["title"],
        },
        permission_level=PERM_READ,
        handler=_create_task_handler,
        read_only_safe=True,
    ))
    registry.register(ToolDefinition(
        name="update_task",
        description="Update status, title, or notes for an existing session task.",
        parameters={
            "type": "object",
            "properties": {
                "task_id": {"type": "string"},
                "status": {"type": "string", "enum": ["pending", "in_progress", "completed", "blocked", "failed"]},
                "title": {"type": "string"},
                "notes": {"type": "string"},
            },
            "required": ["task_id"],
        },
        permission_level=PERM_READ,
        handler=_update_task_handler,
        read_only_safe=True,
    ))
    registry.register(ToolDefinition(
        name="list_tasks",
        description="List all tasks tracked in the current agent session.",
        parameters={"type": "object", "properties": {}, "required": []},
        permission_level=PERM_READ,
        handler=_list_tasks_handler,
        read_only_safe=True,
    ))
    registry.register(ToolDefinition(
        name="complete_task",
        description="Mark a session task as completed.",
        parameters={
            "type": "object",
            "properties": {
                "task_id": {"type": "string"},
                "notes": {"type": "string"},
            },
            "required": ["task_id"],
        },
        permission_level=PERM_READ,
        handler=_complete_task_handler,
        read_only_safe=True,
    ))
