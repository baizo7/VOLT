"""
VOLT-AI 2.0 Git Integration & Safe Checkpoint Tools.

Implements git_status, git_diff, git_log, git_show, git_branch,
git_checkpoint, and git_restore_checkpoint without ever discarding
pre-existing unrelated user changes.
"""
import json
import subprocess
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from cli.security import PERM_GIT_WRITE, PERM_READ
from cli.tools import ToolContext, ToolDefinition, ToolRegistry, ToolResult


CHECKPOINTS_DIR = Path.home() / ".volt-ai" / "checkpoints"


def _run_git(args_list: List[str], cwd: Path, timeout: int = 20) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git"] + args_list,
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )


def _is_git_repo(root: Path) -> bool:
    try:
        proc = _run_git(["rev-parse", "--is-inside-work-tree"], root)
        return proc.returncode == 0 and "true" in (proc.stdout or "").lower()
    except Exception:
        return False


def _git_status_handler(args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
    root = ctx.policy.workspace_root
    if not _is_git_repo(root):
        return ToolResult("git_status", False, "", "Not a git repository.")
    proc = _run_git(["status", "--short", "--branch"], root)
    return ToolResult("git_status", proc.returncode == 0, proc.stdout or "(clean working tree)", error=proc.stderr or None)


def _git_diff_handler(args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
    root = ctx.policy.workspace_root
    if not _is_git_repo(root):
        return ToolResult("git_diff", False, "", "Not a git repository.")
    cmd = ["diff"]
    if args.get("staged"):
        cmd.append("--staged")
    if args.get("path"):
        ctx.policy.validate_path(args["path"], for_write=False)
        cmd.extend(["--", args["path"]])
    proc = _run_git(cmd, root)
    return ToolResult("git_diff", proc.returncode == 0, proc.stdout or "(no diff)", error=proc.stderr or None)


def _git_log_handler(args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
    root = ctx.policy.workspace_root
    if not _is_git_repo(root):
        return ToolResult("git_log", False, "", "Not a git repository.")
    limit = min(int(args.get("limit") or 10), 50)
    proc = _run_git(["log", f"-n{limit}", "--oneline", "--decorate"], root)
    return ToolResult("git_log", proc.returncode == 0, proc.stdout or "(no commits)", error=proc.stderr or None)


def _git_show_handler(args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
    root = ctx.policy.workspace_root
    if not _is_git_repo(root):
        return ToolResult("git_show", False, "", "Not a git repository.")
    ref = str(args.get("ref") or "HEAD")
    if ref.startswith("-"):
        return ToolResult("git_show", False, "", "Invalid git ref.")
    proc = _run_git(["show", "--stat", ref], root)
    return ToolResult("git_show", proc.returncode == 0, proc.stdout or "", error=proc.stderr or None)


def _git_branch_handler(args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
    root = ctx.policy.workspace_root
    if not _is_git_repo(root):
        return ToolResult("git_branch", False, "", "Not a git repository.")
    proc = _run_git(["branch", "--list", "-vv"], root)
    return ToolResult("git_branch", proc.returncode == 0, proc.stdout or "", error=proc.stderr or None)


def create_workspace_checkpoint(
    workspace_root: Path,
    session_id: str,
    label: str = "agent-checkpoint",
    files: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """
    Create a non-destructive checkpoint snapshot of specific files (or git stash create hash)
    without altering working tree, staged changes, or git history.
    """
    CHECKPOINTS_DIR.mkdir(parents=True, exist_ok=True)
    cp_id = f"cp_{int(time.time())}_{uuid.uuid4().hex[:6]}"
    stash_sha = None
    if _is_git_repo(workspace_root):
        try:
            proc = _run_git(["stash", "create"], workspace_root)
            if proc.returncode == 0 and proc.stdout.strip():
                stash_sha = proc.stdout.strip()
        except Exception:
            pass

    file_snapshots: Dict[str, Optional[str]] = {}
    for rel in (files or []):
        fp = workspace_root / rel
        if fp.exists() and fp.is_file():
            try:
                file_snapshots[rel] = fp.read_text(encoding="utf-8", errors="replace")
            except OSError:
                pass
        else:
            file_snapshots[rel] = None  # Did not exist before checkpoint

    record = {
        "checkpoint_id": cp_id,
        "session_id": session_id,
        "workspace_root": str(workspace_root),
        "label": label,
        "created_at": time.time(),
        "git_stash_sha": stash_sha,
        "file_snapshots": file_snapshots,
    }
    cp_path = CHECKPOINTS_DIR / f"{cp_id}.json"
    cp_path.write_text(json.dumps(record, indent=2), encoding="utf-8")
    return record


def restore_workspace_checkpoint(
    workspace_root: Path,
    checkpoint_id: str,
    agent_modified_files: Optional[Dict[str, Optional[str]]] = None,
) -> List[str]:
    """
    Restore only files snapshotted in the checkpoint (or agent_modified_files)
    without touching unrelated user modifications.
    """
    cp_path = CHECKPOINTS_DIR / f"{checkpoint_id}.json"
    if not cp_path.exists():
        raise FileNotFoundError(f"Checkpoint '{checkpoint_id}' not found.")
    data = json.loads(cp_path.read_text(encoding="utf-8"))
    snapshots: Dict[str, Optional[str]] = dict(data.get("file_snapshots") or {})
    if agent_modified_files:
        for k, v in agent_modified_files.items():
            if k not in snapshots:
                snapshots[k] = v

    restored: List[str] = []
    for rel, orig_content in snapshots.items():
        fp = (workspace_root / rel).resolve()
        try:
            fp.relative_to(workspace_root.resolve())
        except ValueError:
            continue
        if orig_content is None:
            if fp.exists() and fp.is_file():
                fp.unlink()
                restored.append(f"removed:{rel}")
        else:
            fp.parent.mkdir(parents=True, exist_ok=True)
            fp.write_text(orig_content, encoding="utf-8")
            restored.append(f"restored:{rel}")
    return restored


def _git_checkpoint_handler(args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
    label = str(args.get("label") or "agent-checkpoint")
    files = args.get("files") or []
    for f in files:
        ctx.policy.validate_path(str(f), for_write=False)
    rec = create_workspace_checkpoint(ctx.policy.workspace_root, ctx.session_id, label=label, files=files)
    return ToolResult(
        "git_checkpoint",
        True,
        f"Created safe checkpoint {rec['checkpoint_id']} (git_stash={rec.get('git_stash_sha') or 'none'}, files={len(rec['file_snapshots'])}).",
        metadata=rec,
    )


def _git_restore_checkpoint_handler(args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
    cp_id = args["checkpoint_id"]
    restored = restore_workspace_checkpoint(ctx.policy.workspace_root, cp_id, ctx.extra.get("pre_edit_snapshots"))
    return ToolResult(
        "git_restore_checkpoint",
        True,
        f"Restored checkpoint {cp_id}: {', '.join(restored) if restored else 'no agent file changes needed restoration'}.",
        metadata={"checkpoint_id": cp_id, "restored": restored},
    )


def register_git_tools(registry: ToolRegistry) -> None:
    registry.register(ToolDefinition(
        name="git_status",
        description="Show git working tree status and active branch.",
        parameters={"type": "object", "properties": {}, "required": []},
        permission_level=PERM_READ,
        handler=_git_status_handler,
        read_only_safe=True,
    ))
    registry.register(ToolDefinition(
        name="git_diff",
        description="Inspect unstaged or staged git diff in the workspace.",
        parameters={
            "type": "object",
            "properties": {
                "staged": {"type": "boolean", "description": "Inspect staged changes (--staged)."},
                "path": {"type": "string", "description": "Optional file path filter."},
            },
            "required": [],
        },
        permission_level=PERM_READ,
        handler=_git_diff_handler,
        read_only_safe=True,
    ))
    registry.register(ToolDefinition(
        name="git_log",
        description="Show recent git commits.",
        parameters={
            "type": "object",
            "properties": {"limit": {"type": "integer", "description": "Number of commits (default 10, max 50)."}},
            "required": [],
        },
        permission_level=PERM_READ,
        handler=_git_log_handler,
        read_only_safe=True,
    ))
    registry.register(ToolDefinition(
        name="git_show",
        description="Show commit summary for a git ref (default HEAD).",
        parameters={
            "type": "object",
            "properties": {"ref": {"type": "string", "description": "Commit hash or ref."}},
            "required": [],
        },
        permission_level=PERM_READ,
        handler=_git_show_handler,
        read_only_safe=True,
    ))
    registry.register(ToolDefinition(
        name="git_branch",
        description="List local git branches.",
        parameters={"type": "object", "properties": {}, "required": []},
        permission_level=PERM_READ,
        handler=_git_branch_handler,
        read_only_safe=True,
    ))
    registry.register(ToolDefinition(
        name="git_checkpoint",
        description="Create a non-destructive checkpoint before making agent edits.",
        parameters={
            "type": "object",
            "properties": {
                "label": {"type": "string"},
                "files": {"type": "array", "items": {"type": "string"}},
            },
            "required": [],
        },
        permission_level=PERM_GIT_WRITE,
        handler=_git_checkpoint_handler,
        read_only_safe=False,
    ))
    registry.register(ToolDefinition(
        name="git_restore_checkpoint",
        description="Safely restore agent-modified files from a checkpoint without discarding unrelated user changes.",
        parameters={
            "type": "object",
            "properties": {"checkpoint_id": {"type": "string"}},
            "required": ["checkpoint_id"],
        },
        permission_level=PERM_GIT_WRITE,
        handler=_git_restore_checkpoint_handler,
        read_only_safe=False,
    ))
