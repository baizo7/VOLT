"""
VOLT-AI 2.0 Search Tools.

Implements find_files, glob_search, grep_search, search_code,
find_symbol, and find_references while respecting .gitignore / .voltignore.
"""
import ast
import fnmatch
import os
import re
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set

from cli.security import PERM_READ, is_sensitive_path
from cli.tools import ToolContext, ToolDefinition, ToolRegistry, ToolResult

DEFAULT_IGNORE_DIRS: Set[str] = {
    ".git",
    "node_modules",
    ".venv",
    "venv",
    "__pycache__",
    ".next",
    "dist",
    "build",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "target",
    ".idea",
    ".vscode",
}

BINARY_EXTENSIONS: Set[str] = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".pdf", ".zip", ".tar",
    ".gz", ".whl", ".exe", ".dll", ".so", ".dylib", ".bin", ".safetensors",
    ".pt", ".pth", ".onnx", ".sqlite", ".db", ".pyc", ".pyo",
}


def load_ignore_patterns(workspace_root: Path) -> List[str]:
    patterns: List[str] = []
    for fname in (".gitignore", ".voltignore"):
        ig = workspace_root / fname
        if ig.exists() and ig.is_file():
            try:
                for line in ig.read_text(encoding="utf-8", errors="ignore").splitlines():
                    s = line.strip()
                    if s and not s.startswith("#"):
                        patterns.append(s.rstrip("/"))
            except OSError:
                pass
    return patterns


def is_ignored(rel_path: str, name: str, patterns: List[str]) -> bool:
    if name in DEFAULT_IGNORE_DIRS:
        return True
    for pat in patterns:
        if fnmatch.fnmatch(name, pat) or fnmatch.fnmatch(rel_path, pat):
            return True
    return False


def iter_workspace_files(
    workspace_root: Path,
    subdir: Optional[str] = None,
    max_files: int = 5000,
) -> Iterable[Path]:
    base = workspace_root if not subdir else (workspace_root / subdir)
    if not base.exists():
        return
    patterns = load_ignore_patterns(workspace_root)
    count = 0
    for root, dirs, files in os.walk(base, followlinks=False):
        root_p = Path(root)
        rel_root = str(root_p.relative_to(workspace_root)).replace("\\", "/")
        if rel_root == ".":
            rel_root = ""
        # Prune ignored directories in-place
        dirs[:] = [
            d for d in sorted(dirs)
            if not is_ignored(f"{rel_root}/{d}".lstrip("/"), d, patterns)
        ]
        for fname in sorted(files):
            rel_file = f"{rel_root}/{fname}".lstrip("/")
            if is_ignored(rel_file, fname, patterns):
                continue
            fp = root_p / fname
            if is_sensitive_path(fp):
                continue
            yield fp
            count += 1
            if count >= max_files:
                return


def _find_files_handler(args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
    pattern = args.get("pattern") or "*"
    subdir = args.get("path")
    if subdir:
        ctx.policy.validate_path(subdir, for_write=False)
    matches: List[str] = []
    for fp in iter_workspace_files(ctx.policy.workspace_root, subdir=subdir):
        rel = str(fp.relative_to(ctx.policy.workspace_root)).replace("\\", "/")
        if fnmatch.fnmatch(fp.name, pattern) or fnmatch.fnmatch(rel, pattern):
            matches.append(rel)
            if len(matches) >= 200:
                break
    return ToolResult("find_files", True, "\n".join(matches) or "No matching files found.", truncated=len(matches) >= 200)


def _glob_search_handler(args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
    pattern = args["pattern"]
    subdir = args.get("path")
    if subdir:
        ctx.policy.validate_path(subdir, for_write=False)
    matches: List[str] = []
    for fp in iter_workspace_files(ctx.policy.workspace_root, subdir=subdir):
        rel = str(fp.relative_to(ctx.policy.workspace_root)).replace("\\", "/")
        if fnmatch.fnmatch(rel, pattern) or fnmatch.fnmatch(fp.name, pattern):
            matches.append(rel)
            if len(matches) >= 200:
                break
    return ToolResult("glob_search", True, "\n".join(matches) or "No matching files found.", truncated=len(matches) >= 200)


def _grep_search_handler(args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
    query = args["query"]
    is_regex = bool(args.get("regex", False))
    case_sensitive = bool(args.get("case_sensitive", False))
    file_pattern = args.get("file_pattern")
    subdir = args.get("path")
    if subdir:
        ctx.policy.validate_path(subdir, for_write=False)

    flags = 0 if case_sensitive else re.IGNORECASE
    try:
        rx = re.compile(query if is_regex else re.escape(query), flags)
    except re.error as err:
        return ToolResult("grep_search", False, "", f"Invalid regex: {err}")

    hits: List[str] = []
    for fp in iter_workspace_files(ctx.policy.workspace_root, subdir=subdir):
        if fp.suffix.lower() in BINARY_EXTENSIONS:
            continue
        rel = str(fp.relative_to(ctx.policy.workspace_root)).replace("\\", "/")
        if file_pattern and not (fnmatch.fnmatch(fp.name, file_pattern) or fnmatch.fnmatch(rel, file_pattern)):
            continue
        try:
            if fp.stat().st_size > 1_000_000:
                continue
            text = fp.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for lineno, line in enumerate(text.splitlines(), start=1):
            if rx.search(line):
                hits.append(f"{rel}:{lineno}: {line.strip()[:220]}")
                if len(hits) >= 120:
                    return ToolResult("grep_search", True, "\n".join(hits), truncated=True)

    return ToolResult("grep_search", True, "\n".join(hits) or "No matches found.")


def _find_symbol_handler(args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
    symbol = args["symbol"]
    subdir = args.get("path")
    if subdir:
        ctx.policy.validate_path(subdir, for_write=False)

    hits: List[str] = []
    # Multi-language definition regex
    sym_rx = re.compile(
        rf"(?:^|\s)(?:async\s+def|def|class|function|async\s+function|const|let|var|interface|type|struct|enum|fn|func)\s+{re.escape(symbol)}\b"
    )
    for fp in iter_workspace_files(ctx.policy.workspace_root, subdir=subdir):
        if fp.suffix.lower() in BINARY_EXTENSIONS:
            continue
        rel = str(fp.relative_to(ctx.policy.workspace_root)).replace("\\", "/")
        try:
            text = fp.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue

        if fp.suffix == ".py":
            try:
                tree = ast.parse(text)
                for node in ast.walk(tree):
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.name == symbol:
                        kind = "class" if isinstance(node, ast.ClassDef) else "def"
                        hits.append(f"{rel}:{node.lineno}: [{kind}] {symbol}")
                continue
            except SyntaxError:
                pass

        for lineno, line in enumerate(text.splitlines(), start=1):
            if sym_rx.search(line):
                hits.append(f"{rel}:{lineno}: {line.strip()[:200]}")

        if len(hits) >= 80:
            break

    return ToolResult("find_symbol", True, "\n".join(hits) or f"Symbol '{symbol}' not found.")


def _find_references_handler(args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
    symbol = args["symbol"]
    return _grep_search_handler(
        {"query": rf"\b{re.escape(symbol)}\b", "regex": True, "case_sensitive": True, "path": args.get("path")},
        ctx,
    )


def register_search_tools(registry: ToolRegistry) -> None:
    registry.register(ToolDefinition(
        name="find_files",
        description="Find files in the workspace matching a filename or glob pattern (respects .gitignore/.voltignore).",
        parameters={
            "type": "object",
            "properties": {
                "pattern": {"type": "string", "description": "Filename or glob pattern (e.g. '*.py')."},
                "path": {"type": "string", "description": "Optional subdirectory to search."},
            },
            "required": [],
        },
        permission_level=PERM_READ,
        handler=_find_files_handler,
        read_only_safe=True,
    ))
    registry.register(ToolDefinition(
        name="glob_search",
        description="Search workspace files using a glob pattern.",
        parameters={
            "type": "object",
            "properties": {
                "pattern": {"type": "string", "description": "Glob pattern such as '**/*.ts' or 'tests/*.py'."},
                "path": {"type": "string", "description": "Optional subdirectory."},
            },
            "required": ["pattern"],
        },
        permission_level=PERM_READ,
        handler=_glob_search_handler,
        read_only_safe=True,
    ))
    registry.register(ToolDefinition(
        name="grep_search",
        description="Search file contents across the workspace by text or regular expression.",
        parameters={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search query or regex pattern."},
                "regex": {"type": "boolean", "description": "Treat query as regex."},
                "case_sensitive": {"type": "boolean", "description": "Case-sensitive search."},
                "file_pattern": {"type": "string", "description": "Optional filename filter (e.g. '*.py')."},
                "path": {"type": "string", "description": "Optional subdirectory."},
            },
            "required": ["query"],
        },
        permission_level=PERM_READ,
        handler=_grep_search_handler,
        read_only_safe=True,
    ))
    registry.register(ToolDefinition(
        name="search_code",
        description="Search source code across the workspace (alias for grep_search).",
        parameters={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Code text or regex pattern."},
                "regex": {"type": "boolean"},
                "file_pattern": {"type": "string"},
                "path": {"type": "string"},
            },
            "required": ["query"],
        },
        permission_level=PERM_READ,
        handler=_grep_search_handler,
        read_only_safe=True,
    ))
    registry.register(ToolDefinition(
        name="find_symbol",
        description="Find function, class, type, or symbol definitions across the workspace.",
        parameters={
            "type": "object",
            "properties": {
                "symbol": {"type": "string", "description": "Exact symbol name."},
                "path": {"type": "string", "description": "Optional subdirectory."},
            },
            "required": ["symbol"],
        },
        permission_level=PERM_READ,
        handler=_find_symbol_handler,
        read_only_safe=True,
    ))
    registry.register(ToolDefinition(
        name="find_references",
        description="Find all references to a symbol across the workspace.",
        parameters={
            "type": "object",
            "properties": {
                "symbol": {"type": "string", "description": "Symbol identifier."},
                "path": {"type": "string", "description": "Optional subdirectory."},
            },
            "required": ["symbol"],
        },
        permission_level=PERM_READ,
        handler=_find_references_handler,
        read_only_safe=True,
    ))
