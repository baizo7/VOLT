"""
VOLT-AI 2.0 Terminal User Experience — Cyber Agentic Theme.

Provides clean ANSI styling (with automatic non-TTY & non-UTF8 ASCII fallback),
rounded box-drawing header cards, compact tool-call trees, diff highlighting,
interactive approval prompts, and unmistakable task/chat boundary dividers.
"""
import os
import shutil
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional


def _enable_windows_ansi() -> bool:
    if sys.platform == "win32":
        try:
            os.system("")  # Enables VT100 escape sequences on Windows 10+ CMD/PowerShell
        except Exception:
            pass
    return sys.stdout.isatty()


def _supports_unicode() -> bool:
    enc = (getattr(sys.stdout, "encoding", None) or "utf-8").lower()
    if "utf" in enc:
        return True
    try:
        "╭─│╰━═✓▸".encode(enc)
        return True
    except (UnicodeEncodeError, LookupError):
        return False


USE_COLOR = _enable_windows_ansi()
USE_UNICODE = _supports_unicode()


def _term_width(min_w: int = 60, max_w: int = 96) -> int:
    cols = shutil.get_terminal_size((80, 24)).columns
    return max(min_w, min(cols - 2, max_w))


def c(text: str, code: str) -> str:
    if not USE_COLOR:
        return text
    return f"\033[{code}m{text}\033[0m"


def bold(text: str) -> str:
    return c(text, "1")


def dim(text: str) -> str:
    return c(text, "2")


def slate(text: str) -> str:
    return c(text, "90")


def accent(text: str) -> str:
    return c(text, "94")


def cyan(text: str) -> str:
    return c(text, "96" if USE_COLOR else "36")


def green(text: str) -> str:
    return c(text, "92" if USE_COLOR else "32")


def yellow(text: str) -> str:
    return c(text, "93" if USE_COLOR else "33")


def red(text: str) -> str:
    return c(text, "91" if USE_COLOR else "31")


def magenta(text: str) -> str:
    return c(text, "95" if USE_COLOR else "35")


def _box_chars() -> Dict[str, str]:
    if USE_UNICODE:
        return {
            "tl": "╭", "tr": "╮", "bl": "╰", "br": "╯",
            "h": "─", "v": "│", "heavy": "━", "double": "═",
            "ok": "✓", "fail": "✗", "arrow": "▸", "dot": "●",
            "branch": "├─", "end": "└─",
        }
    return {
        "tl": "+", "tr": "+", "bl": "+", "br": "+",
        "h": "-", "v": "|", "heavy": "=", "double": "=",
        "ok": "[OK]", "fail": "[X]", "arrow": ">", "dot": "*",
        "branch": "+-", "end": "`-",
    }


def print_task_divider(label: str, style: str = "task") -> None:
    """
    Draw a full-width centered-label horizontal rule to separate tasks or chat turns.
    style: 'task' (heavy line), 'turn' (light line), 'session' (double line).
    """
    ch = _box_chars()
    width = _term_width()
    if style == "session":
        line_char = ch["double"]
        color_fn = accent
    elif style == "task":
        line_char = ch["heavy"]
        color_fn = cyan
    else:
        line_char = ch["h"]
        color_fn = slate

    padded_label = f" {label.strip()} "
    remaining = max(8, width - len(padded_label))
    left = remaining // 2
    right = remaining - left
    bar_left = color_fn(line_char * left)
    bar_right = color_fn(line_char * right)
    label_styled = bold(padded_label) if style != "turn" else slate(padded_label)
    print(f"\n{bar_left}{label_styled}{bar_right}\n")


def print_session_boundary(label: str = "Previous Chat Ended · New Chat Session Started") -> None:
    """Draw an unmistakable double-line separator between old chat and new chat."""
    print_task_divider(label, style="session")


def mask_key(key: Optional[str]) -> str:
    if not key:
        return "Free Community Tier (no personal key)"
    k = key.strip()
    if len(k) <= 10:
        return "BYOK Active (***)"
    return f"BYOK Active ({k[:6]}...{k[-4:]})"


def print_agent_banner(
    version: str,
    model: str,
    workspace: Path,
    mode: str,
    session_id: str,
    specialist: str = "auto",
    server: str = "",
    key_status: str = "",
    tools_count: int = 0,
    git_info: str = "",
) -> None:
    ch = _box_chars()
    width = _term_width()
    inner = width - 2
    title = f" ⚡ VOLT-AI {version} · Agentic Coding Engine "
    top_fill = max(2, inner - len(title))
    print("\n" + accent(ch["tl"] + ch["h"] * 2) + bold(cyan(title)) + accent(ch["h"] * max(0, top_fill - 2) + ch["tr"]))
    print(f" {accent(ch['v'])} {slate('Workspace:')}  {workspace}")
    if git_info:
        print(f" {accent(ch['v'])} {slate('Git:')}        {git_info}")
    print(f" {accent(ch['v'])} {slate('Model:')}      {bold(model)} {slate('(' + specialist + ')')}   {slate('Mode:')} {yellow(mode)}")
    if server:
        print(f" {accent(ch['v'])} {slate('Server:')}     {server}")
    if key_status:
        print(f" {accent(ch['v'])} {slate('Auth Tier:')}  {green(key_status) if 'BYOK' in key_status else yellow(key_status)}")
    if tools_count:
        print(f" {accent(ch['v'])} {slate('Tools:')}      {tools_count} local tools ready   {slate('Session:')} {cyan(session_id)}")
    else:
        print(f" {accent(ch['v'])} {slate('Session:')}    {cyan(session_id)}")
    print(accent(ch["bl"] + ch["h"] * inner + ch["br"]) + "\n")


def print_chat_banner(version: str, server: str, key_status: str = "", mode: str = "approval") -> None:
    ch = _box_chars()
    width = _term_width()
    inner = width - 2
    title = f" ⚡ VOLT-AI - Interactive Multi-Model Terminal (v{version}) "
    top_fill = max(2, inner - len(title))
    print("\n" + accent(ch["tl"] + ch["h"] * 2) + bold(cyan(title)) + accent(ch["h"] * max(0, top_fill - 2) + ch["tr"]))
    print(f" {accent(ch['v'])} {slate('Server:')}    {server}")
    if key_status:
        print(f" {accent(ch['v'])} {slate('Auth Tier:')} {green(key_status) if 'BYOK' in key_status else yellow(key_status)}   {slate('Mode:')} {yellow(mode)}")
    print(f" {accent(ch['v'])} {slate('Commands:')}  /agent, /plan, /acceptedit, /auto, /key, /info, /clear, /exit")
    print(accent(ch["bl"] + ch["h"] * inner + ch["br"]) + "\n")


def print_assistant_header(model: str = "VOLT-AI", specialist: str = "auto") -> None:
    ch = _box_chars()
    print(f"  {accent(ch['dot'])} {bold(cyan(model))} {slate('· ' + specialist)}")


def print_prompt_bar(workspace: Path, model: str, mode: str) -> None:
    """Render a compact status bar right above the user input prompt."""
    ch = _box_chars()
    width = _term_width()
    print(slate(ch["h"] * width))
    print(f"  {bold(cyan('⚡ VOLT'))} {slate('·')} {slate(workspace.name or str(workspace))} {slate('·')} {accent(model)} {slate('·')} mode: {yellow(mode)}")


def print_slash_menu(is_agent: bool = False) -> None:
    """Render a clean two-column slash command palette."""
    ch = _box_chars()
    width = _term_width()
    print(f"\n  {bold(cyan('Slash Commands'))}  {slate(ch['h'] * max(10, width - 18))}")
    items = [
        ("/plan [task]", "Read-only planning mode, or plan <task>"),
        ("/acceptedit", "Auto-approve workspace file edits (auto_edit)"),
        ("/auto", "Autonomous edits & safe commands (trusted)"),
        ("/ask", "Prompt before edits & commands (approval)"),
        ("/readonly", "Strict read-only mode (read_only)"),
        ("/permissions", "View/set mode (add --save to persist)"),
        ("/key [api_key]", "View or paste/update your provider API key"),
        ("/info", "Show full server, key, workspace & tool info"),
        ("/usage", "Show personal API token usage & stats"),
        ("/activate", "Run full VOLT-AI configuration wizard"),
        ("/model [name]", "Switch active model"),
        ("/tools", "List local tools"),
        ("/context", "Show workspace summary"),
        ("/status /diff", "Workspace & git diff status"),
        ("/clear", "Start a new chat (old vs new divider)"),
        ("/exit", "End session"),
    ]
    if is_agent:
        items.insert(8, ("/tasks", "Show active session tasks"))
        items.insert(10, ("/checkpoint", "Save non-destructive checkpoint"))
        items.insert(11, ("/rollback", "Undo agent edits from checkpoint"))
    for cmd, desc in items:
        print(f"  {cyan(f'{cmd:<16}')} {slate(desc)}")
    print()


def print_tool_start(name: str, summary: str) -> None:
    ch = _box_chars()
    print(f"  {slate(ch['branch'])} {cyan(ch['arrow'])} {bold(name)} {slate(summary)}")


class ThinkingIndicator:
    """
    Threaded terminal spinner showing 'Thinking...' with elapsed time.
    Erases itself cleanly the moment the first streaming token arrives or on stop().
    """

    def __init__(self, message: str = "Thinking...", interval: float = 0.08):
        self.message = message
        self.interval = interval
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._is_tty = hasattr(sys.stdout, "isatty") and sys.stdout.isatty()
        self._last_len = 0
        self.frames = ["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"] if USE_UNICODE else ["-", "\\", "|", "/"]

    def _spin(self) -> None:
        t0 = time.time()
        idx = 0
        while not self._stop_event.is_set():
            elapsed = time.time() - t0
            frame = self.frames[idx % len(self.frames)]
            idx += 1
            raw_text = f"{frame} {self.message} ({elapsed:.1f}s)"
            self._last_len = max(self._last_len, len(raw_text) + 2)
            styled = f"\r  {cyan(frame)} {slate(self.message)} {slate(f'({elapsed:.1f}s)')}"
            try:
                sys.stdout.write(styled)
                sys.stdout.flush()
            except Exception:
                break
            if self._stop_event.wait(self.interval):
                break

    def start(self) -> "ThinkingIndicator":
        if not self._is_tty:
            return self
        self._stop_event.clear()
        self._last_len = 0
        self._thread = threading.Thread(target=self._spin, daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        if not self._is_tty:
            return
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=0.5)
        self._thread = None
        if self._last_len > 0:
            try:
                sys.stdout.write("\r" + (" " * self._last_len) + "\r")
                sys.stdout.flush()
            except Exception:
                pass
            self._last_len = 0

    def __enter__(self) -> "ThinkingIndicator":
        return self.start()

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.stop()


def print_tool_result(name: str, ok: bool, duration_ms: int, error: Optional[str] = None) -> None:
    ch = _box_chars()
    if ok:
        print(f"  {slate(ch['end'])} {green(ch['ok'])} {slate(f'{name} ({duration_ms}ms)')}")
    else:
        print(f"  {slate(ch['end'])} {red(ch['fail'])} {red(f'{name} failed ({duration_ms}ms): {error}')}")


def print_tasks_checklist(tasks: List[Dict[str, Any]]) -> None:
    if not tasks:
        return
    ch = _box_chars()
    print(f"  {bold('Tasks:')}")
    for t in tasks:
        st = t.get("status", "pending")
        if st == "completed":
            icon = green(f"[{ch['ok']}]")
        elif st == "in_progress":
            icon = yellow(f"[{ch['arrow']}]")
        elif st in ("failed", "blocked"):
            icon = red(f"[{ch['fail']}]")
        else:
            icon = slate("[ ]")
        print(f"    {icon} {t.get('title', '')}")


def print_diff(diff_text: str, max_lines: int = 40) -> None:
    if not diff_text:
        return
    lines = diff_text.splitlines()
    for line in lines[:max_lines]:
        if line.startswith("+++") or line.startswith("---"):
            print("    " + bold(line))
        elif line.startswith("+"):
            print("    " + green(line))
        elif line.startswith("-"):
            print("    " + red(line))
        elif line.startswith("@@"):
            print("    " + cyan(line))
        else:
            print("    " + slate(line))
    if len(lines) > max_lines:
        print(f"    {slate(f'... ({len(lines) - max_lines} more diff lines)')}")


def interactive_approval_prompt(
    tool_name: str,
    summary: str,
    args: Dict[str, Any],
    on_switch_auto_edit: Optional[Any] = None,
) -> bool:
    """Prompt the user in the terminal before mutating files or running commands."""
    if not sys.stdin.isatty():
        return False

    print(f"\n  {yellow('⚠ Approval Required:')} {bold(tool_name)} -> {summary}")
    if tool_name in ("execute_command", "run_tests", "run_build", "run_linter", "run_formatter"):
        if "command" in args:
            print(f"    {slate('Command:')} {args['command']}")
    elif tool_name in ("edit_file", "write_file", "apply_patch") and "path" in args:
        print(f"    {slate('Target:')}  {args['path']}")
        if args.get("_preview_diff"):
            print(f"    {slate('Diff Preview:')}")
            print_diff(args["_preview_diff"], max_lines=25)

    while True:
        try:
            ans = input("  Allow? [y]es / [n]o / [a]uto-edit mode: ").strip().lower()
        except (KeyboardInterrupt, EOFError):
            print("\n  [Approval cancelled]")
            return False
        if ans in ("y", "yes"):
            return True
        if ans in ("n", "no", ""):
            return False
        if ans in ("a", "auto", "auto-edit"):
            if on_switch_auto_edit:
                on_switch_auto_edit()
            return True
        print("  Please enter 'y', 'n', or 'a'.")


def print_final_report(report: Dict[str, Any]) -> None:
    ch = _box_chars()
    status = report.get("status", "unknown")
    verif = report.get("verification_status", "unverified")
    dur = report.get("duration_sec", 0.0)
    status_colored = green(status.upper()) if status == "completed" else yellow(status.upper())

    print()
    print(f"  {bold('Execution Summary')}  {slate('|')}  Status: {status_colored}  {slate('|')}  Verification: {cyan(verif)}")
    print(
        f"  {slate('Iterations:')} {report.get('iterations', 0)}  "
        f"{slate('Tool Calls:')} {report.get('tool_calls_count', 0)}  "
        f"{slate('Tokens:')} {report.get('tokens_in', 0)} in / {report.get('tokens_out', 0)} out  "
        f"{slate('Duration:')} {dur:.2f}s"
    )
    if report.get("tasks"):
        print_tasks_checklist(report["tasks"])
    mods = report.get("modified_files") or []
    if mods:
        print(f"  {slate('Modified Files:')} {', '.join(mods)}")
    if report.get("checkpoint_id"):
        print(f"  {slate('Checkpoint:')}     {report['checkpoint_id']} (use 'volt rollback' to undo agent edits)")
    if status in ("failed", "partial", "cancelled") and report.get("final_answer"):
        label = red("Error:") if status == "failed" else yellow("Note:")
        print(f"  {label} {report['final_answer']}")

    icon = ch["ok"] if status == "completed" else ch["arrow"]
    print_task_divider(f"{icon} Task {status.title()} ({dur:.2f}s) · Ready for Next Task", style="task")
