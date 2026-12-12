"""
VOLT-AI 2.0 Context Management Engine.

Provides lazy workspace summary caching, token estimation, duplicate context
elimination, large-file chunking, and conversation history compression
to run efficiently on ordinary 16 GB RAM laptops.
"""
import ast
import json
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from cli.security import scrub_secrets


def estimate_tokens(text: str) -> int:
    """Fast heuristic token estimator (~4 chars per token)."""
    if not text:
        return 0
    return max(1, len(text) // 4)


def estimate_messages_tokens(messages: List[Dict[str, Any]]) -> int:
    total = 0
    for msg in messages:
        content = msg.get("content") or ""
        if isinstance(content, list):
            total += estimate_tokens(json.dumps(content))
        else:
            total += estimate_tokens(str(content))
        if msg.get("tool_calls"):
            total += estimate_tokens(json.dumps(msg["tool_calls"]))
    return total


def chunk_text(text: str, max_chars: int = 12000) -> List[str]:
    """Split large file content into line-aligned chunks."""
    if len(text) <= max_chars:
        return [text]
    lines = text.splitlines(keepends=True)
    chunks: List[str] = []
    buf: List[str] = []
    size = 0
    for line in lines:
        if size + len(line) > max_chars and buf:
            chunks.append("".join(buf))
            buf = []
            size = 0
        buf.append(line)
        size += len(line)
    if buf:
        chunks.append("".join(buf))
    return chunks


class ContextManager:
    """Manages workspace summary cache, deduplication, and token budget compression."""

    def __init__(self, workspace_root: Path, max_context_tokens: int = 24000) -> None:
        self.workspace_root = workspace_root
        self.max_context_tokens = max_context_tokens
        self._summary_cache: Optional[str] = None
        self._summary_ts: float = 0.0
        self._read_files_seen: Dict[str, str] = {}

    def build_repo_map(self, max_files: int = 80, max_chars: int = 4000) -> str:
        """
        Build a compact, AST/regex-based symbol map (classes, functions, exports)
        across the workspace so the agent can locate relevant files on Turn 1.
        """
        from cli.tools.search import BINARY_EXTENSIONS, iter_workspace_files

        sym_rx = re.compile(
            r"^\s*(?:export\s+)?(?:async\s+)?(?:function|class|interface|type|const|fn|func|struct)\s+([A-Za-z_][A-Za-z0-9_]*)"
        )
        lines: List[str] = []
        total_chars = 0
        file_count = 0

        for fp in iter_workspace_files(self.workspace_root):
            if fp.suffix.lower() in BINARY_EXTENSIONS:
                continue
            if fp.suffix.lower() not in (".py", ".js", ".jsx", ".ts", ".tsx", ".go", ".rs", ".java", ".c", ".cpp"):
                continue
            rel = str(fp.relative_to(self.workspace_root)).replace("\\", "/")
            symbols: List[str] = []
            try:
                text = fp.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue

            if fp.suffix == ".py":
                try:
                    tree = ast.parse(text)
                    for node in tree.body:
                        if isinstance(node, ast.ClassDef):
                            symbols.append(f"class {node.name}")
                        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                            symbols.append(f"def {node.name}")
                except SyntaxError:
                    pass
            else:
                for raw_line in text.splitlines()[:250]:
                    m = sym_rx.match(raw_line)
                    if m:
                        symbols.append(m.group(1))

            if symbols:
                entry = f"{rel}: {', '.join(symbols[:12])}"
                if len(symbols) > 12:
                    entry += f" (+{len(symbols) - 12} more)"
                if total_chars + len(entry) > max_chars:
                    lines.append("... (repo map truncated)")
                    break
                lines.append(entry)
                total_chars += len(entry) + 1
                file_count += 1
                if file_count >= max_files:
                    break

        return "\n".join(lines) if lines else "(no source symbols indexed)"

    def get_lazy_workspace_summary(self, force: bool = False) -> str:
        """Build a compact, cached workspace overview + repo map without reading full file bodies."""
        now = time.time()
        if not force and self._summary_cache and (now - self._summary_ts) < 30.0:
            return self._summary_cache

        from cli.tools.workspace import (
            _detect_frameworks_handler,
            _detect_languages_handler,
            _get_project_structure_handler,
        )
        from cli.security import SecurityPolicy
        from cli.tools import ToolContext

        ctx = ToolContext(policy=SecurityPolicy(self.workspace_root, mode="read_only"))
        langs = _detect_languages_handler({}, ctx).output
        fws = _detect_frameworks_handler({}, ctx).output
        tree = _get_project_structure_handler({"max_depth": 2}, ctx).output
        repo_map = self.build_repo_map()

        summary = (
            f"Workspace: {self.workspace_root}\n"
            f"Languages:\n{langs}\n\n"
            f"Frameworks:\n{fws}\n\n"
            f"Top-Level Structure:\n{tree}\n\n"
            f"Repo Map (Key Symbols):\n{repo_map}"
        )
        self._summary_cache = scrub_secrets(summary) or summary
        self._summary_ts = now
        return self._summary_cache

    def invalidate_cache(self) -> None:
        self._summary_cache = None

    def record_file_read(self, rel_path: str, sha: str) -> bool:
        """Return True if this exact file+sha was already read in full recently."""
        prev = self._read_files_seen.get(rel_path)
        self._read_files_seen[rel_path] = sha
        return prev == sha

    def compress_messages(self, messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        Keep system messages, the initial user prompt, and the most recent turns intact,
        while compacting older bulky tool outputs when total tokens exceed budget.
        """
        if estimate_messages_tokens(messages) <= self.max_context_tokens or len(messages) <= 8:
            return messages

        compressed: List[Dict[str, Any]] = []
        keep_tail = 6
        cutoff = max(2, len(messages) - keep_tail)

        for idx, msg in enumerate(messages):
            if idx == 0 or idx >= cutoff or msg.get("role") == "system":
                compressed.append(msg)
                continue
            if msg.get("role") == "tool":
                content = str(msg.get("content") or "")
                if len(content) > 600:
                    compacted = content[:350] + "\n...[older tool output compacted]...\n" + content[-150:]
                    compressed.append({**msg, "content": compacted})
                    continue
            compressed.append(msg)

        return compressed
