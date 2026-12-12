"""
VOLT-AI 2.0 Local Filesystem Tools.

Implements read_file, read_multiple_files, write_file, edit_file, apply_patch,
create_directory, list_directory, get_file_info, move_file, delete_file.
"""
import difflib
import hashlib
import os
import shutil
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from cli.security import PERM_DELETE, PERM_READ, PERM_WRITE
from cli.tools import ToolContext, ToolDefinition, ToolRegistry, ToolResult


def _is_binary_bytes(sample: bytes) -> bool:
    if not sample:
        return False
    if b"\x00" in sample:
        return True
    text_chars = bytearray({7, 8, 9, 10, 12, 13, 27} | set(range(0x20, 0x100)) - {0x7F})
    non_text = sample.translate(None, text_chars)
    return len(non_text) / len(sample) > 0.30


def _detect_eol_and_encoding(raw: bytes) -> Tuple[str, str]:
    eol = "\r\n" if b"\r\n" in raw else "\n"
    if raw.startswith(b"\xef\xbb\xbf"):
        return "utf-8-sig", eol
    for enc in ("utf-8", "cp1252", "latin-1"):
        try:
            raw.decode(enc)
            return enc, eol
        except UnicodeDecodeError:
            continue
    return "utf-8", eol


def _atomic_write_text(path: Path, text: str, encoding: str = "utf-8", eol: str = "\n") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    normalized = text.replace("\r\n", "\n")
    if eol == "\r\n":
        normalized = normalized.replace("\n", "\r\n")
    fd, tmp_name = tempfile.mkstemp(prefix=".volt_tmp_", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding=encoding, newline="") as f:
            f.write(normalized)
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _make_diff(old_text: str, new_text: str, rel_path: str) -> str:
    old_lines = old_text.splitlines(keepends=True)
    new_lines = new_text.splitlines(keepends=True)
    diff = difflib.unified_diff(
        old_lines,
        new_lines,
        fromfile=f"a/{rel_path}",
        tofile=f"b/{rel_path}",
        lineterm="",
    )
    return "".join(diff)


def _read_file_handler(args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
    p = ctx.policy.validate_path(args["path"], for_write=False)
    if not p.exists():
        return ToolResult("read_file", False, "", f"File not found: {args['path']}")
    if p.is_dir():
        return ToolResult("read_file", False, "", f"Path is a directory, not a file: {args['path']}")

    raw = p.read_bytes()
    if _is_binary_bytes(raw[:4096]):
        return ToolResult("read_file", False, "", f"Binary file cannot be read as text: {args['path']} ({len(raw)} bytes)")

    enc, _ = _detect_eol_and_encoding(raw)
    text = raw.decode(enc, errors="replace")
    lines = text.splitlines()
    total = len(lines)

    start_line = max(1, int(args.get("start_line") or 1))
    end_line = int(args.get("end_line") or total)
    if end_line < start_line:
        end_line = start_line
    # Cap default single read at 400 lines if no range specified and file is large
    if args.get("start_line") is None and args.get("end_line") is None and total > 400:
        end_line = 400
        truncated = True
    else:
        truncated = end_line < total

    end_line = min(end_line, total)
    slice_lines = lines[start_line - 1 : end_line]
    numbered = "\n".join(f"{idx}: {line}" for idx, line in enumerate(slice_lines, start=start_line))
    rel = str(p.relative_to(ctx.policy.workspace_root)).replace("\\", "/")
    sha = hashlib.sha256(raw).hexdigest()[:12]
    header = f"File: {rel} (lines {start_line}-{end_line} of {total}, sha256:{sha})\n"
    return ToolResult(
        "read_file",
        True,
        header + numbered,
        truncated=truncated,
        metadata={"path": rel, "total_lines": total, "sha256": sha},
    )


def _read_multiple_files_handler(args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
    paths = args["paths"]
    if not isinstance(paths, list) or not paths:
        return ToolResult("read_multiple_files", False, "", "'paths' must be a non-empty list.")
    parts: List[str] = []
    errors: List[str] = []
    for item in paths[:20]:
        res = _read_file_handler({"path": str(item), "start_line": 1, "end_line": 200}, ctx)
        if res.ok:
            parts.append(res.output)
        else:
            errors.append(f"{item}: {res.error}")
    out = "\n\n---\n\n".join(parts)
    if errors:
        out += ("\n\nErrors:\n" + "\n".join(errors)) if out else "\n".join(errors)
    return ToolResult("read_multiple_files", bool(parts) or not errors, out, error=None if parts else "; ".join(errors))


def _preview_write_diff(args: Dict[str, Any], ctx: ToolContext) -> Optional[str]:
    p = ctx.policy.validate_path(args["path"], for_write=True)
    rel = str(p.relative_to(ctx.policy.workspace_root)).replace("\\", "/")
    old_text = ""
    if p.exists() and p.is_file():
        raw = p.read_bytes()
        enc, _ = _detect_eol_and_encoding(raw)
        old_text = raw.decode(enc, errors="replace").replace("\r\n", "\n")
    return _make_diff(old_text, str(args["content"]).replace("\r\n", "\n"), rel)


def _preview_edit_diff(args: Dict[str, Any], ctx: ToolContext) -> Optional[str]:
    p = ctx.policy.validate_path(args["path"], for_write=True)
    if not p.exists() or not p.is_file():
        return None
    raw = p.read_bytes()
    enc, _ = _detect_eol_and_encoding(raw)
    old_text = raw.decode(enc, errors="replace").replace("\r\n", "\n")
    target = str(args["target"]).replace("\r\n", "\n")
    replacement = str(args["replacement"]).replace("\r\n", "\n")
    if target not in old_text:
        return None
    new_text = old_text.replace(target, replacement) if args.get("replace_all") else old_text.replace(target, replacement, 1)
    rel = str(p.relative_to(ctx.policy.workspace_root)).replace("\\", "/")
    return _make_diff(old_text, new_text, rel)


def _write_file_handler(args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
    p = ctx.policy.validate_path(args["path"], for_write=True)
    content = args["content"]
    rel = str(p.relative_to(ctx.policy.workspace_root)).replace("\\", "/")

    old_text = ""
    enc, eol = "utf-8", "\n"
    existed = p.exists()
    if existed:
        if p.is_dir():
            return ToolResult("write_file", False, "", f"Cannot overwrite directory: {rel}")
        raw = p.read_bytes()
        enc, eol = _detect_eol_and_encoding(raw)
        old_text = raw.decode(enc, errors="replace").replace("\r\n", "\n")

    _atomic_write_text(p, content, encoding=enc, eol=eol)
    diff = _make_diff(old_text, content.replace("\r\n", "\n"), rel)
    if ctx.on_file_modified:
        ctx.on_file_modified(rel, diff)
    action = "Updated" if existed else "Created"
    return ToolResult(
        "write_file",
        True,
        f"{action} {rel} ({len(content)} chars).",
        metadata={"path": rel, "diff": diff, "created": not existed},
    )


def _edit_file_handler(args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
    p = ctx.policy.validate_path(args["path"], for_write=True)
    if not p.exists() or p.is_dir():
        return ToolResult("edit_file", False, "", f"File not found: {args['path']}")

    raw = p.read_bytes()
    enc, eol = _detect_eol_and_encoding(raw)
    old_text = raw.decode(enc, errors="replace").replace("\r\n", "\n")

    target = str(args["target"]).replace("\r\n", "\n")
    replacement = str(args["replacement"]).replace("\r\n", "\n")
    replace_all = bool(args.get("replace_all", False))

    count = old_text.count(target)
    if count == 0:
        return ToolResult("edit_file", False, "", f"Target text not found in {args['path']}.")
    if count > 1 and not replace_all:
        return ToolResult(
            "edit_file",
            False,
            "",
            f"Target text matched {count} times in {args['path']}. Provide more surrounding context or set replace_all=true.",
        )

    new_text = old_text.replace(target, replacement) if replace_all else old_text.replace(target, replacement, 1)
    _atomic_write_text(p, new_text, encoding=enc, eol=eol)
    rel = str(p.relative_to(ctx.policy.workspace_root)).replace("\\", "/")
    diff = _make_diff(old_text, new_text, rel)
    if ctx.on_file_modified:
        ctx.on_file_modified(rel, diff)
    return ToolResult(
        "edit_file",
        True,
        f"Edited {rel} ({count if replace_all else 1} replacement(s)).\n{diff[:4000]}",
        metadata={"path": rel, "diff": diff},
    )


def _apply_patch_handler(args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
    p = ctx.policy.validate_path(args["path"], for_write=True)
    if not p.exists() or p.is_dir():
        return ToolResult("apply_patch", False, "", f"File not found: {args['path']}")

    raw = p.read_bytes()
    enc, eol = _detect_eol_and_encoding(raw)
    old_text = raw.decode(enc, errors="replace").replace("\r\n", "\n")
    orig_lines = old_text.splitlines()

    patch_lines = str(args["patch"]).replace("\r\n", "\n").splitlines()
    # Parse unified diff hunks
    hunks: List[Tuple[int, List[str], List[str]]] = []
    i = 0
    while i < len(patch_lines):
        line = patch_lines[i]
        if line.startswith("@@"):
            # Extract old start line: @@ -start,count +start,count @@
            parts = line.split("@@")[1].strip().split()
            old_range = parts[0][1:]  # strip '-'
            old_start = int(old_range.split(",")[0])
            i += 1
            expected: List[str] = []
            updated: List[str] = []
            while i < len(patch_lines) and not patch_lines[i].startswith("@@"):
                hl = patch_lines[i]
                if hl.startswith(" "):
                    expected.append(hl[1:])
                    updated.append(hl[1:])
                elif hl.startswith("-"):
                    expected.append(hl[1:])
                elif hl.startswith("+"):
                    updated.append(hl[1:])
                elif hl.startswith("\\"):
                    pass
                else:
                    expected.append(hl)
                    updated.append(hl)
                i += 1
            hunks.append((old_start, expected, updated))
        else:
            i += 1

    if not hunks:
        return ToolResult("apply_patch", False, "", "No valid unified diff hunks (@@ ... @@) found in patch.")

    result_lines = list(orig_lines)
    offset = 0
    for old_start, expected, updated in hunks:
        idx = max(0, old_start - 1 + offset)
        actual = result_lines[idx : idx + len(expected)]
        if actual != expected:
            # Fuzzy search nearby (+/- 15 lines)
            found_idx = None
            for delta in range(-15, 16):
                probe = idx + delta
                if 0 <= probe and result_lines[probe : probe + len(expected)] == expected:
                    found_idx = probe
                    break
            if found_idx is None:
                return ToolResult("apply_patch", False, "", f"Patch hunk conflict near line {old_start}.")
            idx = found_idx
        result_lines[idx : idx + len(expected)] = updated
        offset += len(updated) - len(expected)

    new_text = "\n".join(result_lines) + ("\n" if old_text.endswith("\n") else "")
    _atomic_write_text(p, new_text, encoding=enc, eol=eol)
    rel = str(p.relative_to(ctx.policy.workspace_root)).replace("\\", "/")
    diff = _make_diff(old_text, new_text, rel)
    if ctx.on_file_modified:
        ctx.on_file_modified(rel, diff)
    return ToolResult("apply_patch", True, f"Applied {len(hunks)} hunk(s) to {rel}.\n{diff[:4000]}", metadata={"path": rel, "diff": diff})


def _create_directory_handler(args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
    p = ctx.policy.validate_path(args["path"], for_write=True)
    p.mkdir(parents=True, exist_ok=True)
    rel = str(p.relative_to(ctx.policy.workspace_root)).replace("\\", "/")
    return ToolResult("create_directory", True, f"Directory ready: {rel}")


def _list_directory_handler(args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
    target = args.get("path") or "."
    p = ctx.policy.validate_path(target, for_write=False)
    if not p.exists() or not p.is_dir():
        return ToolResult("list_directory", False, "", f"Directory not found: {target}")
    entries = sorted(p.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower()))
    lines: List[str] = []
    for entry in entries[:250]:
        if entry.is_dir():
            lines.append(f"[DIR]  {entry.name}/")
        else:
            try:
                size = entry.stat().st_size
            except OSError:
                size = 0
            lines.append(f"[FILE] {entry.name} ({size} bytes)")
    rel = str(p.relative_to(ctx.policy.workspace_root)).replace("\\", "/") or "."
    return ToolResult("list_directory", True, f"Directory: {rel}\n" + "\n".join(lines), truncated=len(entries) > 250)


def _get_file_info_handler(args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
    p = ctx.policy.validate_path(args["path"], for_write=False)
    if not p.exists():
        return ToolResult("get_file_info", False, "", f"Path not found: {args['path']}")
    st = p.stat()
    rel = str(p.relative_to(ctx.policy.workspace_root)).replace("\\", "/")
    info = {
        "path": rel,
        "type": "directory" if p.is_dir() else "file",
        "size_bytes": st.st_size,
        "modified_ts": int(st.st_mtime),
    }
    return ToolResult("get_file_info", True, "\n".join(f"{k}: {v}" for k, v in info.items()), metadata=info)


def _move_file_handler(args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
    src = ctx.policy.validate_path(args["source"], for_write=True)
    dst = ctx.policy.validate_path(args["destination"], for_write=True)
    if not src.exists():
        return ToolResult("move_file", False, "", f"Source not found: {args['source']}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), str(dst))
    rel_src = str(src.relative_to(ctx.policy.workspace_root)).replace("\\", "/")
    rel_dst = str(dst.relative_to(ctx.policy.workspace_root)).replace("\\", "/")
    return ToolResult("move_file", True, f"Moved {rel_src} -> {rel_dst}")


def _delete_file_handler(args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
    p = ctx.policy.validate_path(args["path"], for_write=True)
    if not p.exists():
        return ToolResult("delete_file", False, "", f"Path not found: {args['path']}")
    rel = str(p.relative_to(ctx.policy.workspace_root)).replace("\\", "/")
    if p.is_dir():
        if any(p.iterdir()):
            return ToolResult("delete_file", False, "", f"Refusing to delete non-empty directory '{rel}'.")
        p.rmdir()
    else:
        p.unlink()
    return ToolResult("delete_file", True, f"Deleted {rel}")


def register_filesystem_tools(registry: ToolRegistry) -> None:
    registry.register(ToolDefinition(
        name="read_file",
        description="Read a text file inside the workspace with line numbers. Supports optional start_line and end_line.",
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Relative or workspace path to the file."},
                "start_line": {"type": "integer", "description": "1-based start line number."},
                "end_line": {"type": "integer", "description": "1-based inclusive end line number."},
            },
            "required": ["path"],
        },
        permission_level=PERM_READ,
        handler=_read_file_handler,
        read_only_safe=True,
    ))
    registry.register(ToolDefinition(
        name="read_multiple_files",
        description="Read multiple workspace files in one call (up to 20 files).",
        parameters={
            "type": "object",
            "properties": {
                "paths": {"type": "array", "items": {"type": "string"}, "description": "List of file paths."},
            },
            "required": ["paths"],
        },
        permission_level=PERM_READ,
        handler=_read_multiple_files_handler,
        read_only_safe=True,
    ))
    registry.register(ToolDefinition(
        name="write_file",
        description="Atomically create or overwrite a file in the workspace.",
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Target file path."},
                "content": {"type": "string", "description": "Complete file contents."},
            },
            "required": ["path", "content"],
        },
        permission_level=PERM_WRITE,
        handler=_write_file_handler,
        read_only_safe=False,
        preview_fn=_preview_write_diff,
    ))
    registry.register(ToolDefinition(
        name="edit_file",
        description="Perform a targeted search-and-replace edit on an existing workspace file.",
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Target file path."},
                "target": {"type": "string", "description": "Exact text to replace."},
                "replacement": {"type": "string", "description": "Replacement text."},
                "replace_all": {"type": "boolean", "description": "Replace all occurrences instead of requiring unique match."},
            },
            "required": ["path", "target", "replacement"],
        },
        permission_level=PERM_WRITE,
        handler=_edit_file_handler,
        read_only_safe=False,
        preview_fn=_preview_edit_diff,
    ))
    registry.register(ToolDefinition(
        name="apply_patch",
        description="Apply a unified diff patch to an existing workspace file.",
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Target file path."},
                "patch": {"type": "string", "description": "Unified diff patch containing @@ hunks."},
            },
            "required": ["path", "patch"],
        },
        permission_level=PERM_WRITE,
        handler=_apply_patch_handler,
        read_only_safe=False,
    ))
    registry.register(ToolDefinition(
        name="create_directory",
        description="Create a directory (including parent directories) inside the workspace.",
        parameters={
            "type": "object",
            "properties": {"path": {"type": "string", "description": "Directory path to create."}},
            "required": ["path"],
        },
        permission_level=PERM_WRITE,
        handler=_create_directory_handler,
        read_only_safe=False,
    ))
    registry.register(ToolDefinition(
        name="list_directory",
        description="List files and subdirectories in a workspace directory.",
        parameters={
            "type": "object",
            "properties": {"path": {"type": "string", "description": "Directory path (defaults to workspace root)."}},
            "required": [],
        },
        permission_level=PERM_READ,
        handler=_list_directory_handler,
        read_only_safe=True,
    ))
    registry.register(ToolDefinition(
        name="get_file_info",
        description="Inspect metadata (type, size, modified timestamp) for a workspace path.",
        parameters={
            "type": "object",
            "properties": {"path": {"type": "string", "description": "Workspace path."}},
            "required": ["path"],
        },
        permission_level=PERM_READ,
        handler=_get_file_info_handler,
        read_only_safe=True,
    ))
    registry.register(ToolDefinition(
        name="move_file",
        description="Move or rename a file within the workspace.",
        parameters={
            "type": "object",
            "properties": {
                "source": {"type": "string", "description": "Source path."},
                "destination": {"type": "string", "description": "Destination path."},
            },
            "required": ["source", "destination"],
        },
        permission_level=PERM_WRITE,
        handler=_move_file_handler,
        read_only_safe=False,
    ))
    registry.register(ToolDefinition(
        name="delete_file",
        description="Delete a file or empty directory within the workspace.",
        parameters={
            "type": "object",
            "properties": {"path": {"type": "string", "description": "Path to delete."}},
            "required": ["path"],
        },
        permission_level=PERM_DELETE,
        handler=_delete_file_handler,
        read_only_safe=False,
    ))
