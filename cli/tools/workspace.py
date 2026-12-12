"""
VOLT-AI 2.0 Workspace Discovery & Project Intelligence Tools.

Implements get_workspace, get_project_structure, detect_languages,
detect_frameworks, inspect_dependencies, and read_project_configuration.
"""
import json
import os
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Set

from cli.security import PERM_READ, is_sensitive_path
from cli.tools import ToolContext, ToolDefinition, ToolRegistry, ToolResult
from cli.tools.search import iter_workspace_files, load_ignore_patterns, is_ignored

EXT_TO_LANG: Dict[str, str] = {
    ".py": "Python",
    ".js": "JavaScript",
    ".jsx": "JavaScript (JSX)",
    ".ts": "TypeScript",
    ".tsx": "TypeScript (TSX)",
    ".java": "Java",
    ".c": "C",
    ".h": "C/C++ Header",
    ".cpp": "C++",
    ".hpp": "C++ Header",
    ".go": "Go",
    ".rs": "Rust",
    ".html": "HTML",
    ".css": "CSS",
    ".sql": "SQL",
    ".sh": "Shell",
    ".ps1": "PowerShell",
}

CONFIG_FILES = [
    "package.json",
    "pyproject.toml",
    "requirements.txt",
    "setup.py",
    "pom.xml",
    "go.mod",
    "Cargo.toml",
    "Dockerfile",
    "docker-compose.yml",
    "docker-compose.yaml",
    "tsconfig.json",
    "next.config.js",
    "next.config.mjs",
    "next.config.ts",
    "vite.config.ts",
    "vite.config.js",
    "pytest.ini",
    "README.md",
]


def _get_workspace_handler(args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
    root = ctx.policy.workspace_root
    is_git = (root / ".git").exists()
    return ToolResult(
        "get_workspace",
        True,
        f"workspace_root: {root}\npermission_mode: {ctx.policy.mode}\ngit_repository: {is_git}",
        metadata={"workspace_root": str(root), "mode": ctx.policy.mode, "is_git": is_git},
    )


def _get_project_structure_handler(args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
    max_depth = min(int(args.get("max_depth") or 3), 6)
    root = ctx.policy.workspace_root
    patterns = load_ignore_patterns(root)
    lines: List[str] = [f"{root.name}/"]

    def walk_tree(current: Path, prefix: str, depth: int) -> None:
        if depth > max_depth or len(lines) > 300:
            return
        try:
            entries = sorted(current.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower()))
        except OSError:
            return
        visible = []
        for entry in entries:
            rel = str(entry.relative_to(root)).replace("\\", "/")
            if is_ignored(rel, entry.name, patterns):
                continue
            if is_sensitive_path(entry):
                continue
            visible.append(entry)

        for idx, entry in enumerate(visible):
            if len(lines) > 300:
                lines.append(f"{prefix}... (truncated)")
                return
            is_last = idx == len(visible) - 1
            connector = "└── " if is_last else "├── "
            suffix = "/" if entry.is_dir() else ""
            lines.append(f"{prefix}{connector}{entry.name}{suffix}")
            if entry.is_dir():
                ext = "    " if is_last else "│   "
                walk_tree(entry, prefix + ext, depth + 1)

    walk_tree(root, "", 1)
    return ToolResult("get_project_structure", True, "\n".join(lines), truncated=len(lines) > 300)


def _detect_languages_handler(args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
    counts: Counter = Counter()
    for fp in iter_workspace_files(ctx.policy.workspace_root):
        lang = EXT_TO_LANG.get(fp.suffix.lower())
        if lang:
            counts[lang] += 1
    if not counts:
        return ToolResult("detect_languages", True, "No recognized source languages detected.")
    lines = [f"{lang}: {cnt} file(s)" for lang, cnt in counts.most_common()]
    return ToolResult("detect_languages", True, "\n".join(lines), metadata=dict(counts))


def _detect_frameworks_handler(args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
    root = ctx.policy.workspace_root
    detected: Set[str] = set()

    # Check Node / JS / TS frameworks
    pkg_json = root / "package.json"
    if pkg_json.exists():
        detected.add("Node.js")
        try:
            data = json.loads(pkg_json.read_text(encoding="utf-8", errors="ignore"))
            deps = {**data.get("dependencies", {}), **data.get("devDependencies", {})}
            if "react" in deps:
                detected.add("React")
            if "next" in deps:
                detected.add("Next.js")
            if "express" in deps:
                detected.add("Express")
            if "typescript" in deps:
                detected.add("TypeScript")
        except Exception:
            pass

    # Check Python frameworks
    py_text = ""
    for fn in ("pyproject.toml", "requirements.txt", "setup.py"):
        p = root / fn
        if p.exists():
            try:
                py_text += "\n" + p.read_text(encoding="utf-8", errors="ignore").lower()
            except OSError:
                pass
    if "fastapi" in py_text:
        detected.add("FastAPI")
    if "django" in py_text:
        detected.add("Django")
    if "flask" in py_text:
        detected.add("Flask")
    if "pytest" in py_text or (root / "pytest.ini").exists():
        detected.add("pytest")

    # Check Java / Spring Boot
    pom = root / "pom.xml"
    if pom.exists():
        detected.add("Maven (Java)")
        try:
            if "spring-boot" in pom.read_text(encoding="utf-8", errors="ignore").lower():
                detected.add("Spring Boot")
        except OSError:
            pass

    # Check Go / Rust / Docker
    if (root / "go.mod").exists():
        detected.add("Go Modules")
    if (root / "Cargo.toml").exists():
        detected.add("Rust Cargo")
    if (root / "Dockerfile").exists() or (root / "docker-compose.yml").exists() or (root / "docker-compose.yaml").exists():
        detected.add("Docker")

    out = "\n".join(sorted(detected)) if detected else "No specific frameworks detected."
    return ToolResult("detect_frameworks", True, out, metadata={"frameworks": sorted(detected)})


def _inspect_dependencies_handler(args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
    root = ctx.policy.workspace_root
    sections: List[str] = []

    req = root / "requirements.txt"
    if req.exists():
        sections.append("=== requirements.txt ===\n" + req.read_text(encoding="utf-8", errors="ignore")[:3000])

    pyproj = root / "pyproject.toml"
    if pyproj.exists():
        sections.append("=== pyproject.toml ===\n" + pyproj.read_text(encoding="utf-8", errors="ignore")[:3000])

    pkg = root / "package.json"
    if pkg.exists():
        sections.append("=== package.json ===\n" + pkg.read_text(encoding="utf-8", errors="ignore")[:3000])

    for fn in ("go.mod", "Cargo.toml", "pom.xml"):
        fp = root / fn
        if fp.exists():
            sections.append(f"=== {fn} ===\n" + fp.read_text(encoding="utf-8", errors="ignore")[:3000])

    return ToolResult("inspect_dependencies", True, "\n\n".join(sections) or "No dependency manifest files found.")


def _read_project_configuration_handler(args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
    root = ctx.policy.workspace_root
    found: List[str] = []
    for name in CONFIG_FILES:
        p = root / name
        if p.exists() and p.is_file():
            content = p.read_text(encoding="utf-8", errors="ignore")[:2500]
            found.append(f"--- {name} ---\n{content}")
    return ToolResult("read_project_configuration", True, "\n\n".join(found) or "No standard configuration files found.")


def register_workspace_tools(registry: ToolRegistry) -> None:
    registry.register(ToolDefinition(
        name="get_workspace",
        description="Get the current authorized workspace root path, permission mode, and git status.",
        parameters={"type": "object", "properties": {}, "required": []},
        permission_level=PERM_READ,
        handler=_get_workspace_handler,
        read_only_safe=True,
    ))
    registry.register(ToolDefinition(
        name="get_project_structure",
        description="Return a clean directory tree of the workspace respecting .gitignore and .voltignore.",
        parameters={
            "type": "object",
            "properties": {"max_depth": {"type": "integer", "description": "Maximum folder depth (default 3, max 6)."}},
            "required": [],
        },
        permission_level=PERM_READ,
        handler=_get_project_structure_handler,
        read_only_safe=True,
    ))
    registry.register(ToolDefinition(
        name="detect_languages",
        description="Detect programming languages used in the workspace and count files per language.",
        parameters={"type": "object", "properties": {}, "required": []},
        permission_level=PERM_READ,
        handler=_detect_languages_handler,
        read_only_safe=True,
    ))
    registry.register(ToolDefinition(
        name="detect_frameworks",
        description="Detect web, backend, test, and container frameworks (FastAPI, React, Next.js, Django, Spring Boot, Docker, etc.).",
        parameters={"type": "object", "properties": {}, "required": []},
        permission_level=PERM_READ,
        handler=_detect_frameworks_handler,
        read_only_safe=True,
    ))
    registry.register(ToolDefinition(
        name="inspect_dependencies",
        description="Read dependency manifests (package.json, pyproject.toml, requirements.txt, pom.xml, go.mod, Cargo.toml).",
        parameters={"type": "object", "properties": {}, "required": []},
        permission_level=PERM_READ,
        handler=_inspect_dependencies_handler,
        read_only_safe=True,
    ))
    registry.register(ToolDefinition(
        name="read_project_configuration",
        description="Read project configuration files (Dockerfiles, README, tsconfig, pytest.ini, etc.).",
        parameters={"type": "object", "properties": {}, "required": []},
        permission_level=PERM_READ,
        handler=_read_project_configuration_handler,
        read_only_safe=True,
    ))
