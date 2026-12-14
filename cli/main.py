#!/usr/bin/env python3
"""
VOLT-AI CLI - Multi-Model AI Coordination, Routing, and Observability Terminal Companion.
Activates local/team terminals to route through VOLT-AI and displays personal API usage.
"""
import argparse
import base64
import json
import mimetypes
import os
import re
import sys
import threading
import time
import urllib.request
import urllib.error
import urllib.parse
import webbrowser
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

VOLT_VERSION = "2.0.0"

CONFIG_DIR = Path.home() / ".volt-ai"
LEGACY_CONFIG_DIR = Path.home() / ".ai-observer"
CONFIG_FILE = CONFIG_DIR / "config.json"
LEGACY_CONFIG_FILE = LEGACY_CONFIG_DIR / "config.json"


def load_config() -> Dict[str, Any]:
    """Load local client configuration (checking ~/.volt-ai then ~/.ai-observer)."""
    for cfg_path in (CONFIG_FILE, LEGACY_CONFIG_FILE):
        if cfg_path.exists():
            try:
                with open(cfg_path, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                pass
    return {}


def save_config(cfg: Dict[str, Any]) -> None:
    """Save local client configuration."""
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)
    try:
        LEGACY_CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        with open(LEGACY_CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
    except Exception:
        pass


DEFAULT_SERVER = os.environ.get("VOLT_SERVER_URL") or os.environ.get("OBSERVER_SERVER_URL", "https://volt-ai-lmgz.onrender.com")


def normalize_url(url: str) -> str:
    """Ensure URL has scheme and trimmed trailing slashes."""
    raw = (url or "").strip().rstrip("/")
    if not raw or raw in ("hi", "test", "hello"):
        return DEFAULT_SERVER
    if not raw.startswith("http://") and not raw.startswith("https://"):
        return f"http://{raw}"
    return raw


def get_server_url(cfg: Dict[str, Any]) -> str:
    """Resolve active VOLT-AI server base URL."""
    return normalize_url(
        os.environ.get("VOLT_SERVER_URL")
        or os.environ.get("OBSERVER_SERVER_URL")
        or cfg.get("server_url")
        or DEFAULT_SERVER
    )


def cmd_activate(args: argparse.Namespace) -> int:
    """Activate or reconfigure VOLT-AI on the developer's computer."""
    cfg = load_config()
    raw_server = args.server or cfg.get("server_url")
    server = normalize_url(raw_server if raw_server and "://" in raw_server else DEFAULT_SERVER)
    user = args.user or cfg.get("user") or os.environ.get("USERNAME") or os.environ.get("USER") or "dev"
    project = args.project or cfg.get("project") or "default-project"
    key = args.key or cfg.get("api_key")

    if not args.non_interactive:
        print("=== ⚡ VOLT-AI Client Setup ===")
        input_server = input(f"Central VOLT-AI Server URL [{server}]: ").strip()
        if input_server:
            server = normalize_url(input_server)
        input_user = input(f"Developer Name / Session ID [{user}]: ").strip()
        if input_user:
            user = input_user
        input_proj = input(f"Default Project Name [{project}]: ").strip()
        if input_proj:
            project = input_proj
        if not key:
            print("\n⚡ VOLT-AI operates on a Bring-Your-Own-Key (BYOK) model.")
            print("To use the VOLT-AI model, please supply your personal provider API key")
            print("(e.g. OpenRouter [https://openrouter.ai/keys], DeepSeek, Gemini, or OpenAI).")
            input_key = input("Your Provider API Key [or enter to configure later]: ").strip()
            if input_key:
                key = input_key

    # Check connection to server
    print(f"\n[+] Verifying connection to VOLT-AI at {server}...")
    try:
        req = urllib.request.Request(f"{server}/health", headers={"User-Agent": "VOLT-AI-CLI/1.0"})
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            if data.get("ok"):
                print("    Connected! Server status: READY")
            else:
                print(f"    Server replied: {data}")
    except Exception as exc:
        print(f"    [!] Warning: Could not reach server at {server}/health ({exc}).")
        print("    You can still save this configuration and verify network connection.")

    new_cfg = {
        "server_url": server,
        "user": user,
        "project": project,
        "api_key": key or "",
    }
    save_config(new_cfg)
    print(f"[+] Saved configuration to: {CONFIG_FILE}")

    proxy_v1 = f"{server}/v1"
    is_claude = bool(key and key.startswith("sk-ant"))

    print("\n" + "=" * 60)
    print("⚡ VOLT-AI is activated for your terminal!")
    print("=" * 60)
    print(f"Developer ID : {user}")
    print(f"Project      : {project}")
    print(f"Proxy BaseURL: {proxy_v1}")
    if is_claude:
        print(f"Detected Key : Anthropic Claude ({key[:10]}...) [BYOK Active]")
    elif key:
        print(f"Detected Key : Provider API Key ({key[:8]}...) [BYOK Active]")
    else:
        print("Detected Key : None (⚠️ Key required when executing volt-coder tasks)")
    print("=" * 60)

    print("\nTo route your current terminal session through VOLT-AI, run:")
    if sys.platform == "win32":
        if is_claude:
            print("  PowerShell (Anthropic / Claude):")
            print(f'    $env:ANTHROPIC_BASE_URL="{server}"')
            print(f'    $env:ANTHROPIC_API_KEY="{key}"')
            print(f'    $env:VOLT_TASK_ID="{project}"')
            print(f'    $env:OBSERVER_TASK_ID="{project}"')
        else:
            print("  PowerShell (OpenAI / Gemini / OpenRouter):")
            print(f'    $env:OPENAI_BASE_URL="{proxy_v1}"')
            if key:
                print(f'    $env:OPENAI_API_KEY="{key}"')
            print(f'    $env:VOLT_TASK_ID="{project}"')
            print(f'    $env:OBSERVER_TASK_ID="{project}"')
            print("  PowerShell (Anthropic / Claude Messages API):")
            print(f'    $env:ANTHROPIC_BASE_URL="{server}"')
            if key:
                print(f'    $env:ANTHROPIC_API_KEY="{key}"')
    else:
        if is_claude:
            print("  Bash / Zsh (Anthropic / Claude):")
            print(f'    export ANTHROPIC_BASE_URL="{server}"')
            print(f'    export ANTHROPIC_API_KEY="{key}"')
            print(f'    export OBSERVER_TASK_ID="{project}"')
        else:
            print("  Bash / Zsh (OpenAI / Gemini / OpenRouter):")
            print(f'    export OPENAI_BASE_URL="{proxy_v1}"')
            if key:
                print(f'    export OPENAI_API_KEY="{key}"')
            print(f'    export OBSERVER_TASK_ID="{project}"')
            print("  Bash / Zsh (Anthropic / Claude Messages API):")
            print(f'    export ANTHROPIC_BASE_URL="{server}"')
            if key:
                print(f'    export ANTHROPIC_API_KEY="{key}"')

    print("\nFor IDEs (Cursor / VS Code Continue / Cline):")
    if is_claude:
        print(f"  - Provider         : Anthropic")
        print(f"  - Override Base URL: {server}")
        print(f"  - Model            : claude-3-5-sonnet-20241022 (or claude-3-5-haiku)")
        print(f"  - API Key          : your Claude key")
    else:
        print(f"  - Override Base URL: {proxy_v1}")
        print(f"  - Model            : gemini-3.1-flash-lite-preview, claude-3-5-sonnet, or gpt-4o")
        print(f"  - API Key          : your personal key")
    print("=" * 60)
    return 0


def cmd_usage(args: argparse.Namespace) -> int:
    """Fetch and print API usage metrics for the active developer or team."""
    cfg = load_config()
    server = (args.server or get_server_url(cfg)).rstrip("/")
    user = args.user or (None if args.all else cfg.get("user"))
    project = args.project or cfg.get("project")

    query_params = []
    if user:
        query_params.append(f"session_id={urllib.parse.quote(user)}")
    if project and not args.all:
        query_params.append(f"project={urllib.parse.quote(project)}")

    url = f"{server}/stats"
    if query_params:
        url += "?" + "&".join(query_params)

    admin_token = (
        getattr(args, "token", None)
        or os.environ.get("VOLT_ADMIN_KEY")
        or os.environ.get("VOLT_ADMIN_TOKEN")
        or os.environ.get("OBSERVER_ADMIN_KEY")
        or os.environ.get("OBSERVER_ADMIN_TOKEN")
        or cfg.get("admin_key")
    )

    headers = {"User-Agent": "VOLT-AI-CLI/1.0"}
    if admin_token:
        headers["X-Volt-Token"] = str(admin_token).strip()
        headers["X-Admin-Token"] = str(admin_token).strip()
        headers["Authorization"] = f"Bearer {str(admin_token).strip()}"
    if user:
        headers["X-Session-Id"] = user

    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=10) as resp:
            stats = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        server_detail = ""
        try:
            raw_body = exc.read().decode("utf-8", errors="replace")
            parsed = json.loads(raw_body)
            server_detail = parsed.get("error") or parsed.get("detail") or raw_body
        except Exception:
            server_detail = str(exc)

        if exc.code == 401 and args.all:
            print(f"\n[!] Error: Unable to fetch team-wide usage (--all) from {server}.", file=sys.stderr)
            print(f"    Server message: {server_detail}", file=sys.stderr)
            print("\nViewing organization-wide usage across all developers requires Administrator privileges.", file=sys.stderr)
            print("Please provide your admin key using the --token option:", file=sys.stderr)
            print("    volt usage --all --token <YOUR_ADMIN_KEY>", file=sys.stderr)
            print("Or set the VOLT_ADMIN_KEY environment variable in PowerShell:", file=sys.stderr)
            print('    $env:VOLT_ADMIN_KEY = "your_admin_key"', file=sys.stderr)
            return 1
        elif exc.code == 401:
            print(f"\n[!] Authentication Required (HTTP 401): {server_detail}", file=sys.stderr)
            return 1
        elif exc.code == 403:
            print(f"\n[!] Access Denied (HTTP 403): {server_detail}", file=sys.stderr)
            return 1
        else:
            print(f"Error: Unable to fetch usage from {url} (HTTP {exc.code}: {server_detail})", file=sys.stderr)
            return 1
    except Exception as exc:
        print(f"Error: Unable to fetch usage from {url} ({exc})", file=sys.stderr)
        return 1

    scope_label = f"Developer: {user or 'Entire Team'}"
    if project and not args.all:
        scope_label += f" | Project: {project}"

    print("\n" + "=" * 70)
    print(f" ⚡ VOLT-AI - Usage Analytics ({scope_label})")
    print(f" Server: {server}")
    print("=" * 70)

    if not stats:
        print(" No requests recorded yet for this filter.")
        print(f" Make requests using Base URL: {server}/v1")
        print("=" * 70)
        return 0

    header = f"{'Model':<30} {'Calls':<8} {'Avg Latency':<14} {'In Tokens':<12} {'Out Tokens':<12} {'Passes':<8}"
    print(header)
    print("-" * 70)

    total_calls = 0
    total_in = 0
    total_out = 0
    total_passes = 0
    total_fails = 0

    for row in stats:
        model = row.get("model", "unknown")[:28]
        calls = row.get("calls") or 0
        lat = f"{row.get('avg_latency_ms') or 0} ms"
        in_t = row.get("input_tokens") or 0
        out_t = row.get("output_tokens") or 0
        passes = row.get("passes") or 0
        fails = row.get("fails") or 0

        total_calls += calls
        total_in += in_t
        total_out += out_t
        total_passes += passes
        total_fails += fails

        print(f"{model:<30} {calls:<8} {lat:<14} {in_t:<12} {out_t:<12} {passes:<8}")

    print("-" * 70)
    print(f"{'TOTAL':<30} {total_calls:<8} {'-':<14} {total_in:<12} {total_out:<12} {total_passes:<8}")
    print("=" * 70)
    print(f"To open the interactive visual dashboard, run: volt dashboard\n")
    return 0


def cmd_dashboard(args: argparse.Namespace) -> int:
    """Open the web dashboard in the default browser."""
    cfg = load_config()
    server = (args.server or get_server_url(cfg)).rstrip("/")
    url = f"{server}/dashboard"
    if getattr(args, "admin", False):
        admin_token = (
            getattr(args, "token", None)
            or os.environ.get("VOLT_ADMIN_KEY")
            or os.environ.get("VOLT_ADMIN_TOKEN")
            or os.environ.get("OBSERVER_ADMIN_KEY")
            or os.environ.get("ADMIN_TOKEN")
        )
        if admin_token:
            url += f"?admin_token={urllib.parse.quote(admin_token)}"
        else:
            url += "?admin=true"
    else:
        user = getattr(args, "user", None) or cfg.get("user")
        if user:
            url += f"?user={urllib.parse.quote(user)}"
    print(f"[+] Opening VOLT-AI Dashboard: {url}")
    try:
        webbrowser.open(url)
    except Exception as exc:
        print(f"Could not open browser automatically: {exc}. Please visit: {url}")
    return 0


def cmd_docs(args: argparse.Namespace) -> int:
    """Open the web documentation & installation guide in default browser."""
    cfg = load_config()
    server = (getattr(args, "server", None) or get_server_url(cfg)).rstrip("/")
    url = f"{server}/docs"
    print(f"[+] Opening VOLT-AI Documentation: {url}")
    try:
        webbrowser.open(url)
    except Exception as exc:
        print(f"Could not open browser automatically: {exc}. Please visit: {url}")
    return 0


def cmd_test(args: argparse.Namespace) -> int:
    """Send a minimal test request to verify end-to-end proxy connectivity."""
    cfg = load_config()
    server = (args.server or get_server_url(cfg)).rstrip("/")
    raw_key = args.key or cfg.get("api_key") or os.environ.get("OPENAI_API_KEY")
    is_dummy = not raw_key or str(raw_key).strip().lower() in ("test-key", "test_key", "none", "null", "undefined", "your-api-key")
    key = None if is_dummy else str(raw_key).strip()
    if not key:
        print("[!] Note: No personal API key found in ~/.volt-ai/config.json.")
        print("    Operating under Free Community Tier (or run 'volt activate' to attach your personal provider key).")
    user = args.user or cfg.get("user") or "cli-tester"
    project = args.project or cfg.get("project") or "test-project"
    model = args.model or "VOLT-AI"

    print(f"[+] Testing proxy route at {server}/v1/chat/completions using model '{model}'...")
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": "Respond with the single word: PONG"}],
        "max_tokens": 10,
    }
    data = json.dumps(payload).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "X-Session-Id": user,
        "X-Project": project,
        "X-Task-Id": "cli-healthcheck",
    }
    if key:
        headers["Authorization"] = f"Bearer {key}"

    try:
        req = urllib.request.Request(f"{server}/v1/chat/completions", data=data, headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=60) as resp:
            body = json.loads(resp.read().decode("utf-8"))
            content = body["choices"][0]["message"]["content"]
            usage = body.get("usage", {})
            print(f"[+] Success! Response from {model}: {repr(content)}")
            print(f"    Tokens: {usage.get('prompt_tokens', 0)} in / {usage.get('completion_tokens', 0)} out")
            print(f"    Captured and logged into Observer database!")
            return 0
    except urllib.error.HTTPError as err:
        error_msg = err.read().decode("utf-8", errors="replace")
        print(f"[!] HTTP Error {err.code}: {error_msg}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"[!] Test failed: {exc}", file=sys.stderr)
        return 1


def cmd_env(args: argparse.Namespace) -> int:
    """Print export commands for terminal environments."""
    cfg = load_config()
    server = (args.server or get_server_url(cfg)).rstrip("/")
    key = cfg.get("api_key") or "your-api-key"
    proxy_v1 = f"{server}/v1"

    if args.shell == "powershell":
        print(f'$env:OPENAI_BASE_URL="{proxy_v1}"')
        print(f'$env:OPENAI_API_KEY="{key}"')
    else:
        print(f'export OPENAI_BASE_URL="{proxy_v1}"')
        print(f'export OPENAI_API_KEY="{key}"')
    return 0


# ────────── VOLT-AI Multi-Model Engine ──────────

VOLT_AI_CATALOG = [
    {
        "specialist": "fast_coder",
        "primary": "local/qwen2.5-coder:1.5b",
        "fallback": "qwen/qwen-2.5-coder-32b-instruct",
        "role": "Fast code generation & syntax repair",
        "license": "Apache 2.0",
        "track": "fast_coding (Default single-pass)"
    },
    {
        "specialist": "heavy_coder",
        "primary": "local/qwen2.5-coder:7b",
        "fallback": "qwen/qwen-2.5-coder-32b-instruct",
        "role": "Complex systems refactoring & multi-file architectures",
        "license": "Apache 2.0",
        "track": "two_pass_reasoning (Pass 2 Implementation)"
    },
    {
        "specialist": "deep_reasoner",
        "primary": "local/deepseek-r1:7b",
        "fallback": "deepseek-reasoner (DeepSeek-R1)",
        "role": "Chain-of-thought, algorithm design & system planning",
        "license": "MIT",
        "track": "two_pass_reasoning (Pass 1 Architecture Blueprint)"
    },
    {
        "specialist": "math_specialist",
        "primary": "local/qwen2.5-math:7b",
        "fallback": "qwen/qwen-2.5-coder-32b-instruct",
        "role": "Numerical formulas, proofs & algorithmic proofs",
        "license": "Apache 2.0",
        "track": "two_pass_reasoning (Pass 1 Mathematical Proof)"
    },
    {
        "specialist": "vision_specialist",
        "primary": "local/qwen2-vl:7b",
        "fallback": "qwen/qwen-2-vl-72b-instruct",
        "role": "UI mockups, screenshot analysis & visual inspection",
        "license": "Apache 2.0",
        "track": "vision (Multimodal Image Input)"
    }
]
# Backward-compatibility alias
OBSERVER_CODER_CATALOG = VOLT_AI_CATALOG


class ThinkingIndicator:
    """
    Threaded terminal spinner showing 'Thinking...' with elapsed time.
    Erases itself cleanly the moment the first streaming token arrives.
    """
    def __init__(self, message: str = "Thinking...", interval: float = 0.08):
        self.message = message
        self.interval = interval
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._is_tty = hasattr(sys.stdout, "isatty") and sys.stdout.isatty()
        self._last_len = 0
        self.frames = ["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"]
        try:
            "⠋".encode(getattr(sys.stdout, "encoding", None) or "utf-8")
        except Exception:
            self.frames = ["-", "\\", "|", "/"]

    def _spin(self) -> None:
        t0 = time.time()
        idx = 0
        while not self._stop_event.is_set():
            elapsed = time.time() - t0
            frame = self.frames[idx % len(self.frames)]
            idx += 1
            text = f"\r{frame} {self.message} ({elapsed:.1f}s)"
            self._last_len = max(self._last_len, len(text))
            try:
                sys.stdout.write(text)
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
        clear_len = max(self._last_len + 5, 50)
        try:
            sys.stdout.write("\r" + " " * clear_len + "\r")
            sys.stdout.flush()
        except Exception:
            pass

    def __enter__(self) -> "ThinkingIndicator":
        self.start()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.stop()


def query_observer_coder(
    messages: list,
    server: str,
    key: Optional[str] = None,
    user: Optional[str] = None,
    project: Optional[str] = None,
    temperature: float = 0.2,
    stream: bool = True,
    timeout: int = 180,
    show_indicator: bool = True,
) -> Tuple[str, Dict[str, Any]]:
    """
    Sends request to /v1/chat/completions for VOLT-AI.
    Returns (response_text, metadata_dict).
    If stream=True, streams tokens directly to stdout.
    Shows animated ThinkingIndicator until the first token arrives.
    """
    url = f"{server.rstrip('/')}/v1/chat/completions"
    payload = {
        "model": "VOLT-AI",
        "messages": messages,
        "temperature": temperature,
        "stream": stream,
    }
    data = json.dumps(payload).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "VOLT-AI-CLI/1.0",
        "X-Session-Id": user or "cli-user",
        "X-Project": project or "cli-project",
    }
    if key:
        headers["Authorization"] = f"Bearer {key}"

    req = urllib.request.Request(url, data=data, headers=headers, method="POST")

    full_text = []
    meta: Dict[str, Any] = {}
    indicator = ThinkingIndicator("Thinking...") if show_indicator else None

    if stream:
        started_streaming = False
        if indicator:
            indicator.start()
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                meta["track"] = resp.headers.get("x-volt-track") or resp.headers.get("x-observer-track")
                meta["specialists"] = resp.headers.get("x-volt-specialists") or resp.headers.get("x-observer-specialists")
                meta["latency_ms"] = resp.headers.get("x-volt-latency-ms") or resp.headers.get("x-observer-latency-ms")

                for raw_line in resp:
                    line = raw_line.decode("utf-8", errors="replace").strip()
                    if line.startswith("data: "):
                        chunk_str = line[6:]
                        if chunk_str == "[DONE]":
                            break
                        try:
                            chunk = json.loads(chunk_str)
                            delta = chunk["choices"][0]["delta"]
                            if "content" in delta:
                                piece = delta["content"]
                                if not started_streaming:
                                    if indicator:
                                        indicator.stop()
                                        indicator = None
                                    started_streaming = True
                                full_text.append(piece)
                                sys.stdout.write(piece)
                                sys.stdout.flush()
                        except Exception:
                            pass
            if indicator:
                indicator.stop()
                indicator = None
            print()
            return "".join(full_text), meta
        except urllib.error.HTTPError as err:
            if indicator:
                indicator.stop()
                indicator = None
            err_body = err.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"HTTP {err.code}: {err_body}")
        finally:
            if indicator:
                indicator.stop()
    else:
        if indicator:
            indicator.start()
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                if indicator:
                    indicator.stop()
                    indicator = None
                meta["track"] = resp.headers.get("x-volt-track") or resp.headers.get("x-observer-track")
                meta["specialists"] = resp.headers.get("x-volt-specialists") or resp.headers.get("x-observer-specialists")
                meta["latency_ms"] = resp.headers.get("x-volt-latency-ms") or resp.headers.get("x-observer-latency-ms")
                body = json.loads(resp.read().decode("utf-8"))
                choice = body.get("choices", [{}])[0]
                text = choice.get("message", {}).get("content", "")
                if "volt_coordination" in body:
                    meta.update(body["volt_coordination"])
                elif "observer_coordination" in body:
                    meta.update(body["observer_coordination"])
                if "usage" in body:
                    meta["usage"] = body["usage"]
                return text, meta
        except urllib.error.HTTPError as err:
            if indicator:
                indicator.stop()
                indicator = None
            err_body = err.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"HTTP {err.code}: {err_body}")
        finally:
            if indicator:
                indicator.stop()


# Alias for query_observer_coder
query_volt_ai = query_observer_coder


LANGUAGE_DEFAULT_FILES = {
    "html": "index.html",
    "htm": "index.html",
    "css": "style.css",
    "js": "script.js",
    "javascript": "script.js",
    "ts": "app.ts",
    "typescript": "app.ts",
    "py": "app.py",
    "python": "app.py",
    "json": "data.json",
    "sql": "schema.sql",
    "sh": "script.sh",
    "bash": "script.sh",
    "powershell": "script.ps1",
    "ps1": "script.ps1",
    "go": "main.go",
    "rust": "main.rs",
    "rs": "main.rs",
    "c": "main.c",
    "cpp": "main.cpp",
    "java": "Main.java",
    "md": "README.md",
    "markdown": "README.md",
    "yaml": "config.yaml",
    "yml": "config.yml",
}


def extract_code_blocks(text: str) -> list[Dict[str, Any]]:
    """
    Extract code blocks from markdown text with intelligent filename detection.
    Returns list of dicts: {"filename": str, "language": str, "code": str, "bytes": int}
    """
    pattern = r"```([a-zA-Z0-9_\-\.\+]+)?(?:[ \t]+([^\n\r`]+))?\r?\n(.*?)```"
    matches = re.findall(pattern, text, re.DOTALL)
    blocks = []

    for i, (lang_raw, fname_raw, code_raw) in enumerate(matches):
        lang = (lang_raw or "").strip().lower()
        fname = (fname_raw or "").strip() if fname_raw else ""

        # Normalize clean code
        code = code_raw.rstrip() + "\n"

        # Check if first line contains a filename comment (e.g. <!-- file: index.html --> or // file: app.js)
        if not fname:
            first_line = code.split("\n", 1)[0].strip()
            comment_match = re.search(
                r"(?:<!--|//|#|/\*)\s*(?:file(?:name)?|path):\s*([a-zA-Z0-9_\-\.\/\\]+)",
                first_line,
                re.IGNORECASE,
            )
            if comment_match:
                fname = comment_match.group(1).strip()
                code = "\n".join(code.split("\n")[1:]).lstrip()

        # If still no filename, try to infer from language
        if not fname:
            fname = LANGUAGE_DEFAULT_FILES.get(lang, f"snippet_{i+1}.txt" if not lang else f"snippet_{i+1}.{lang}")

        # Sanitize filename (prevent escape outside current workspace)
        clean_fname = os.path.basename(fname) if ".." in fname else fname

        blocks.append({
            "filename": clean_fname,
            "language": lang,
            "code": code,
            "bytes": len(code.encode("utf-8")),
        })

    return blocks


def write_code_blocks(blocks: list[Dict[str, Any]], target_file: Optional[str] = None) -> list[str]:
    """
    Write extracted code blocks to disk. Creates parent directories if needed.
    Returns list of written file paths.
    """
    written = []
    if target_file and blocks:
        block = blocks[0]
        p = Path(target_file)
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(block["code"])
        written.append(str(p))
    else:
        for block in blocks:
            fname = block.get("filename")
            if not fname:
                continue
            p = Path(fname)
            p.parent.mkdir(parents=True, exist_ok=True)
            with open(p, "w", encoding="utf-8") as f:
                f.write(block["code"])
            written.append(str(p))
    return written


def cmd_models(args: argparse.Namespace) -> int:
    """List the specialist models, fallback tiers, licenses, and tracks in VOLT-AI."""
    cfg = load_config()
    server = (getattr(args, "server", None) or get_server_url(cfg)).rstrip("/")

    print("\n" + "=" * 80)
    print(" ⚡ VOLT-AI - Multi-Model Coordination Engine Roster")
    print(f" Connected Server: {server}")
    print("=" * 80)

    header = f"{'Specialist':<18} {'Primary (Local)':<25} {'Fallback (Cloud)':<25} {'License':<10}"
    print(header)
    print("-" * 80)

    for spec in VOLT_AI_CATALOG:
        print(f"{spec['specialist']:<18} {spec['primary']:<25} {spec['fallback']:<25} {spec['license']:<10}")
        print(f"  └─ Role: {spec['role']}")
        print(f"  └─ Activated by: {spec['track']}\n")

    print("-" * 80)
    print("Pipeline Tracks:")
    print("  • fast_coding        : Direct single-pass synthesis via Fast Coder (Qwen2.5-Coder)")
    print("  • two_pass_reasoning : DeepSeek-R1 / Qwen-Math Plan -> Qwen-Coder Implementation")
    print("  • vision             : Multimodal UI screenshot analysis via Qwen2-VL")
    print("=" * 80 + "\n")
    return 0


def cmd_code(args: argparse.Namespace) -> int:
    """Generate code or get technical answers via VOLT-AI."""
    cfg = load_config()
    server = (getattr(args, "server", None) or get_server_url(cfg)).rstrip("/")
    key = (
        getattr(args, "key", None)
        or cfg.get("api_key")
        or os.environ.get("OPENROUTER_API_KEY")
        or os.environ.get("OPENAI_API_KEY")
        or os.environ.get("DEEPSEEK_API_KEY")
        or os.environ.get("GEMINI_API_KEY")
    )
    if not key and sys.stdin.isatty():
        print("[⚡ VOLT-AI] No provider API key detected.")
        print("VOLT-AI operates on a Bring-Your-Own-Key (BYOK) model.")
        try:
            input_key = input("Enter your Provider API Key (OpenRouter, DeepSeek, Gemini, or OpenAI): ").strip()
            if input_key:
                key = input_key
                cfg["api_key"] = key
                save_config(cfg)
                print(f"[+] Saved API key to configuration: {CONFIG_FILE}\n")
        except (KeyboardInterrupt, EOFError):
            print("\nOperation cancelled.")
            return 1
    user = getattr(args, "user", None) or cfg.get("user") or "cli-coder"
    project = getattr(args, "project", None) or cfg.get("project") or "cli-code"

    # Assemble prompt text
    prompt = getattr(args, "prompt", None) or ""

    # Check piped stdin if no prompt passed as argument
    if not prompt and not sys.stdin.isatty():
        prompt = sys.stdin.read().strip()

    # Append file context if specified
    file_path = getattr(args, "file", None)
    if file_path:
        p = Path(file_path)
        if p.exists():
            with open(p, "r", encoding="utf-8", errors="replace") as f:
                file_content = f.read()
            prompt = f"File Context (`{p.name}`):\n```\n{file_content}\n```\n\nTask: {prompt}"
        else:
            print(f"[!] Warning: File '{file_path}' not found.", file=sys.stderr)

    if not prompt:
        print('Error: No prompt provided. Usage: volt code "Your instruction here" [-f file.py]', file=sys.stderr)
        return 1

    # Check image attachment if specified
    image_path = getattr(args, "image", None)
    content_payload: Any = prompt
    if image_path:
        imp = Path(image_path)
        if imp.exists():
            mime, _ = mimetypes.guess_type(str(imp))
            mime = mime or "image/png"
            with open(imp, "rb") as imf:
                b64_data = base64.b64encode(imf.read()).decode("utf-8")
            content_payload = [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64_data}"}}
            ]
        else:
            print(f"[!] Warning: Image file '{image_path}' not found.", file=sys.stderr)

    messages = [{"role": "user", "content": content_payload}]
    stream = not getattr(args, "no_stream", False)
    temperature = getattr(args, "temperature", 0.2)

    print(f"[⚡ VOLT-AI] Connecting to {server}...")

    t0 = time.perf_counter()
    try:
        text, meta = query_observer_coder(
            messages=messages,
            server=server,
            key=key,
            user=user,
            project=project,
            temperature=temperature,
            stream=stream,
        )
        if not stream:
            print(text)

        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        track = meta.get("track") or "fast_coding"
        specialists = (
            meta.get("specialists")
            or (meta.get("specialists_used") and ", ".join(meta["specialists_used"]))
            or "fast_coder"
        )

        # Print badge summary
        print(f"\n[{'='*15} ⚡ VOLT-AI Trace {'='*15}]")
        print(f"Track       : {track}")
        print(f"Specialists : {specialists}")
        print(f"Duration    : {elapsed_ms} ms")
        if meta.get("usage"):
            u = meta["usage"]
            print(f"Tokens      : {u.get('prompt_tokens', 0)} in / {u.get('completion_tokens', 0)} out")
        print("=" * 55 + "\n")

        # Extract clean code blocks
        blocks = extract_code_blocks(text)

        # Save to output file if requested
        out_file = getattr(args, "output", None)
        if out_file:
            if blocks:
                write_code_blocks(blocks, target_file=out_file)
            else:
                with open(out_file, "w", encoding="utf-8") as out_f:
                    out_f.write(text)
            print(f"[+] Clean code written to: {out_file}")

        # Auto-write files if --write or --apply is specified
        if getattr(args, "write", False) or getattr(args, "apply", False):
            if blocks:
                written_paths = write_code_blocks(blocks)
                for wp in written_paths:
                    size = os.path.getsize(wp)
                    print(f"[+] Created/Updated: {wp} ({size:,} bytes)")
            else:
                print("[!] No code blocks found to write.")
        elif not out_file and blocks:
            file_names = ", ".join(b["filename"] for b in blocks)
            print(f"[Tip: Run with -w to automatically write detected file(s): {file_names}]")

        return 0
    except Exception as exc:
        print(f"\n[!] VOLT-AI Error: {exc}", file=sys.stderr)
        return 1


def _resolve_auth_and_server(args: argparse.Namespace) -> Tuple[Dict[str, Any], str, Optional[str], str, str]:
    cfg = load_config()
    server = (getattr(args, "server", None) or get_server_url(cfg)).rstrip("/")
    key = (
        getattr(args, "key", None)
        or cfg.get("api_key")
        or os.environ.get("OPENROUTER_API_KEY")
        or os.environ.get("OPENAI_API_KEY")
        or os.environ.get("DEEPSEEK_API_KEY")
        or os.environ.get("GEMINI_API_KEY")
    )
    user = getattr(args, "user", None) or cfg.get("user") or "cli-agent"
    project = getattr(args, "project", None) or cfg.get("project") or Path(os.getcwd()).name
    return cfg, server, key, user, project


def _resolve_permission_mode(args: argparse.Namespace, cfg: Dict[str, Any]) -> str:
    if getattr(args, "read_only", False):
        return "read_only"
    if getattr(args, "auto_edit", False):
        return "auto_edit"
    if getattr(args, "trusted", False):
        return "trusted"
    return cfg.get("permission_mode", "approval")


_SLASH_COMPLETIONS = [
    "/help", "/plan", "/acceptedit", "/auto", "/ask", "/readonly",
    "/permissions", "/key", "/info", "/usage", "/activate",
    "/model", "/models", "/tools", "/context", "/status",
    "/tasks", "/diff", "/checkpoint", "/rollback", "/clear", "/exit",
]


def _setup_interactive_input() -> None:
    """Configure readline history (~/.volt-ai/history) and slash-command tab completion."""
    try:
        import readline  # type: ignore
    except Exception:
        return

    hist_file = CONFIG_DIR / "history"
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        if hist_file.exists():
            readline.read_history_file(str(hist_file))
        readline.set_history_length(500)
    except Exception:
        pass

    def _completer(text: str, state: int) -> Optional[str]:
        if text.startswith("/"):
            matches = [c for c in _SLASH_COMPLETIONS if c.startswith(text)]
        else:
            matches = []
        return matches[state] if state < len(matches) else None

    try:
        readline.set_completer(_completer)
        readline.parse_and_bind("tab: complete")
    except Exception:
        pass

    import atexit
    atexit.register(lambda: _save_readline_history(readline, hist_file))


def _save_readline_history(readline_mod: Any, hist_file: Path) -> None:
    try:
        readline_mod.write_history_file(str(hist_file))
    except Exception:
        pass


def _read_multiline_input(prompt_label: str) -> str:
    """Read input with trailing-backslash line continuation support."""
    first = input(prompt_label)
    if not first.endswith("\\"):
        return first.strip()
    lines = [first[:-1]]
    while True:
        nxt = input("... ")
        if nxt.endswith("\\"):
            lines.append(nxt[:-1])
        else:
            lines.append(nxt)
            break
    return "\n".join(lines).strip()


def _prompt_initial_api_key(cfg: Dict[str, Any], key: Optional[str]) -> Optional[str]:
    """Prompt interactively for an API key at startup if none is configured."""
    if key or not sys.stdin.isatty():
        return key
    from cli import ui
    print(f"\n  {ui.yellow('⚠')} {ui.bold('No provider API key detected.')}")
    print(f"  {ui.slate('VOLT-AI supports Bring-Your-Own-Key (OpenRouter, DeepSeek, Gemini, OpenAI, or VOLT Portal).')}")
    try:
        entered = input("  Paste API Key (or press ENTER for Free Community Tier): ").strip()
        if entered:
            cfg["api_key"] = entered
            save_config(cfg)
            print(f"  {ui.green('✓')} Saved API key to {CONFIG_FILE}\n")
            return entered
        print(f"  {ui.slate('Continuing under Free Community Tier. Use /key anytime to add a key.')}\n")
    except (KeyboardInterrupt, EOFError):
        print("\n  Operation cancelled.")
        raise
    return None


def _get_git_summary_line(workspace: Path) -> str:
    try:
        import subprocess
        proc = subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            cwd=str(workspace),
            capture_output=True,
            text=True,
            timeout=2,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return f"branch '{proc.stdout.strip()}'"
    except Exception:
        pass
    return ""


def cmd_agent(args: argparse.Namespace) -> int:
    """Run VOLT-AI 2.0 autonomous agentic coding engine on a local workspace."""
    from cli import ui
    from cli.agent import AgentOrchestrator
    from cli.llm_client import LLMClient
    from cli.session import SessionStore

    cfg, server, key, user, project = _resolve_auth_and_server(args)
    workspace = Path(getattr(args, "workspace", None) or os.getcwd()).resolve()
    if not workspace.exists() or not workspace.is_dir():
        print(f"[!] Workspace directory not found: {workspace}", file=sys.stderr)
        return 1

    local_only = (
        getattr(args, "local", False) is True
        or str(cfg.get("local_only", "")).lower() in ("1", "true", "yes")
        or os.environ.get("VOLT_LOCAL_ONLY", "").lower() in ("1", "true", "yes")
    )
    hybrid = (
        getattr(args, "hybrid", False) is True
        or str(cfg.get("hybrid", "")).lower() in ("1", "true", "yes")
    )
    local_url = getattr(args, "local_url", None) or cfg.get("local_url")
    local_model = cfg.get("local_model")

    if not local_only:
        try:
            key = _prompt_initial_api_key(cfg, key)
        except (KeyboardInterrupt, EOFError):
            return 1

    mode = _resolve_permission_mode(args, cfg)
    model = getattr(args, "model", None) or cfg.get("default_model") or "VOLT-AI"
    max_steps = int(getattr(args, "max_steps", None) or 25)

    prompt = " ".join(args.prompt).strip() if isinstance(args.prompt, list) else (args.prompt or "").strip()
    if not prompt and not sys.stdin.isatty():
        prompt = sys.stdin.read().strip()

    client = LLMClient(
        server_url=server,
        api_key=key,
        user=user,
        project=project,
        local_only=local_only,
        hybrid=hybrid,
        local_base_url=local_url,
        local_model=local_model,
    )
    store = SessionStore()
    orchestrator = AgentOrchestrator(
        workspace=workspace,
        llm_client=client,
        mode=mode,
        model=model,
        max_steps=max_steps,
        session_store=store,
        telemetry_server=None if local_only else server,
    )

    if prompt:
        report = orchestrator.run(prompt, plan_only=False, stream=True)
        return 0 if report["status"] in ("completed", "partial") else 1

    # Interactive Agent REPL when launched with no prompt (`volt agent`)
    _setup_interactive_input()
    ui.print_agent_banner(
        VOLT_VERSION,
        model,
        workspace,
        mode,
        "interactive",
        server=server,
        key_status=ui.mask_key(key),
        tools_count=len(orchestrator.registry.list_tools()),
        git_info=_get_git_summary_line(workspace),
    )
    print(" Enter any engineering task, or type /help for slash commands, 'exit' to quit.\n")

    active_session_id: Optional[str] = None
    while True:
        try:
            ui.print_prompt_bar(workspace, orchestrator.model, orchestrator.policy.mode)
            prompt_label = f"volt-agent [{orchestrator.policy.mode}]> "
            line = _read_multiline_input(prompt_label)
        except (KeyboardInterrupt, EOFError):
            ui.print_session_boundary("VOLT-AI Agent Session Ended")
            break
        if not line:
            continue
        if line.lower() in ("exit", "quit", "/exit"):
            ui.print_session_boundary("VOLT-AI Agent Session Ended")
            print("Goodbye!")
            break
        if line.startswith("/"):
            handled = _handle_agent_slash(line, orchestrator, active_session_id, args)
            if handled == "clear":
                active_session_id = None
            continue

        report = orchestrator.run(
            line,
            session_id=active_session_id,
            resume=bool(active_session_id),
            plan_only=False,
            stream=True,
        )
        active_session_id = report["session_id"]

    return 0


_PERMISSION_SLASH_ALIASES: Dict[str, str] = {
    "/acceptedit": "auto_edit",
    "/autoedit": "auto_edit",
    "/auto-edit": "auto_edit",
    "/auto": "trusted",
    "/trusted": "trusted",
    "/ask": "approval",
    "/approval": "approval",
    "/readonly": "read_only",
    "/read-only": "read_only",
}


def _apply_permission_slash(mode: str, orchestrator: Any = None, save: bool = False) -> str:
    """Apply a permission mode change to the active orchestrator and optionally persist it."""
    from cli import ui
    if orchestrator is not None:
        orchestrator.policy.set_mode(mode)
    if save:
        cfg = load_config()
        cfg["permission_mode"] = mode
        save_config(cfg)
    saved_note = " (saved as default)" if save else ""
    print(f"  {ui.green('✓')} Permission mode -> {ui.yellow(mode)}{saved_note}\n")
    return mode


def _handle_agent_slash(
    line: str,
    orchestrator: Any,
    session_id: Optional[str],
    args: argparse.Namespace,
) -> Optional[str]:
    parts = line.split(None, 1)
    cmd = parts[0].lower()
    arg = parts[1].strip() if len(parts) > 1 else ""
    save_flag = "--save" in arg.split()
    clean_arg = " ".join(tok for tok in arg.split() if tok != "--save").strip()

    if cmd in ("/help", "?", "/"):
        from cli import ui
        ui.print_slash_menu(is_agent=True)
        return "ok"
    if cmd in _PERMISSION_SLASH_ALIASES:
        _apply_permission_slash(_PERMISSION_SLASH_ALIASES[cmd], orchestrator=orchestrator, save=save_flag)
        return "ok"
    if cmd == "/plan":
        if not clean_arg:
            _apply_permission_slash("read_only", orchestrator=orchestrator, save=save_flag)
            return "ok"
        orchestrator.run(clean_arg, plan_only=True, stream=True)
        return "ok"
    if cmd == "/local":
        from cli import ui
        orchestrator.llm_client.local_only = not orchestrator.llm_client.local_only
        state = "ON (100% localhost)" if orchestrator.llm_client.local_only else "OFF (cloud/hybrid)"
        print(f"  {ui.cyan('•')} Local-only mode: {ui.yellow(state)}\n")
        return "ok"
    if cmd == "/model":
        if arg:
            orchestrator.model = arg
            print(f"[+] Active model switched to: {arg}\n")
        else:
            print(f"[i] Current model: {orchestrator.model}\n")
        return "ok"
    if cmd == "/key":
        from cli import ui
        new_key = clean_arg
        if not new_key and sys.stdin.isatty():
            print(f"  Current key: {ui.mask_key(orchestrator.llm_client.api_key)}")
            new_key = input("  Paste new API Key (or ENTER to keep current): ").strip()
        if new_key:
            cfg = load_config()
            cfg["api_key"] = new_key
            save_config(cfg)
            orchestrator.llm_client.api_key = new_key
            print(f"  {ui.green('✓')} Updated & saved API key: {ui.mask_key(new_key)}\n")
        else:
            print(f"  [i] Key status: {ui.mask_key(orchestrator.llm_client.api_key)}\n")
        return "ok"
    if cmd == "/info":
        from cli import ui
        ui.print_agent_banner(
            VOLT_VERSION,
            orchestrator.model,
            orchestrator.workspace,
            orchestrator.policy.mode,
            session_id or "interactive",
            server=orchestrator.llm_client.server_url,
            key_status=ui.mask_key(orchestrator.llm_client.api_key),
            tools_count=len(orchestrator.registry.list_tools()),
            git_info=_get_git_summary_line(orchestrator.workspace),
        )
        return "ok"
    if cmd == "/usage":
        usage_ns = argparse.Namespace(
            server=orchestrator.llm_client.server_url,
            user=orchestrator.llm_client.user,
            project=orchestrator.llm_client.project,
            all=False,
            token=None,
        )
        cmd_usage(usage_ns)
        return "ok"
    if cmd == "/activate":
        act_ns = argparse.Namespace(server=None, user=None, project=None, key=None, non_interactive=False)
        cmd_activate(act_ns)
        return "ok"
    if cmd in ("/models", "/specialists"):
        cmd_models(args)
        return "ok"
    if cmd == "/tools":
        for t in orchestrator.registry.list_tools():
            print(f"  • {t.name:<24} [{t.permission_level}] {t.description[:70]}")
        print()
        return "ok"
    if cmd == "/context":
        print("\n" + orchestrator.context_mgr.get_lazy_workspace_summary() + "\n")
        return "ok"
    if cmd == "/status":
        print(f"\nWorkspace: {orchestrator.workspace}\nMode: {orchestrator.policy.mode}\nModel: {orchestrator.model}\nSession: {session_id or 'new'}\n")
        return "ok"
    if cmd == "/tasks":
        if not session_id:
            print("[i] No active session tasks yet.\n")
        else:
            s = orchestrator.session_store.load_session(session_id)
            for t in (s or {}).get("tasks", []):
                print(f"  [{t['id']}] ({t['status']}) {t['title']}")
            print()
        return "ok"
    if cmd == "/diff":
        from cli.tools import ToolContext
        res = orchestrator.registry.execute("git_diff", {}, ToolContext(policy=orchestrator.policy))
        print("\n" + (res.output or res.error or "") + "\n")
        return "ok"
    if cmd == "/permissions":
        if clean_arg:
            try:
                _apply_permission_slash(clean_arg, orchestrator=orchestrator, save=save_flag)
            except ValueError as err:
                print(f"[!] {err}\n")
        else:
            print(f"[i] Current permission mode: {orchestrator.policy.mode}\n")
        return "ok"
    if cmd == "/checkpoint":
        from cli.tools.git_tools import create_workspace_checkpoint
        cp = create_workspace_checkpoint(orchestrator.workspace, session_id or "manual")
        print(f"[+] Created checkpoint: {cp['checkpoint_id']}\n")
        return "ok"
    if cmd == "/rollback":
        from cli.tools.git_tools import restore_workspace_checkpoint
        cp_id = arg
        if not cp_id and session_id:
            s = orchestrator.session_store.load_session(session_id)
            cp_id = (s or {}).get("checkpoint_id", "")
        if not cp_id:
            print("[!] No checkpoint ID provided or found in session.\n")
        else:
            restored = restore_workspace_checkpoint(orchestrator.workspace, cp_id)
            print(f"[+] Rolled back {cp_id}: {', '.join(restored) or 'no changes'}\n")
        return "ok"
    if cmd == "/clear":
        from cli import ui
        ui.print_session_boundary("Previous Chat Ended · New Chat Session Started")
        return "clear"
    print(f"[!] Unknown slash command '{cmd}'. Type /help for options.\n")
    return "ok"


def cmd_plan(args: argparse.Namespace) -> int:
    """Create a read-only architectural and execution plan for a task."""
    from cli.agent import AgentOrchestrator
    from cli.llm_client import LLMClient
    from cli.session import SessionStore

    cfg, server, key, user, project = _resolve_auth_and_server(args)
    workspace = Path(getattr(args, "workspace", None) or os.getcwd()).resolve()
    prompt = " ".join(args.prompt).strip() if isinstance(args.prompt, list) else (args.prompt or "").strip()
    if not prompt:
        print("[!] Error: Please provide a task description for 'volt plan'.", file=sys.stderr)
        return 1

    client = LLMClient(server_url=server, api_key=key, user=user, project=project)
    orchestrator = AgentOrchestrator(
        workspace=workspace,
        llm_client=client,
        mode="read_only",
        model=getattr(args, "model", None) or "VOLT-AI",
        session_store=SessionStore(),
    )
    report = orchestrator.run(prompt, plan_only=True, stream=True)
    return 0 if report["status"] in ("completed", "partial") else 1


def cmd_resume(args: argparse.Namespace) -> int:
    """Resume the latest or specified agent session."""
    from cli.agent import AgentOrchestrator
    from cli.llm_client import LLMClient
    from cli.session import SessionStore

    store = SessionStore()
    sid = getattr(args, "session_id", None)
    sess = store.load_session(sid) if sid else store.get_latest_session(os.getcwd())
    if not sess:
        sess = store.get_latest_session()
    if not sess:
        print("[!] No saved agent sessions found to resume.", file=sys.stderr)
        return 1

    cfg, server, key, user, project = _resolve_auth_and_server(args)
    workspace = Path(sess["workspace"]).resolve()
    mode = _resolve_permission_mode(args, {"permission_mode": sess.get("permission_mode", "approval")})
    follow_up = " ".join(args.prompt).strip() if getattr(args, "prompt", None) else "Continue and complete the remaining task."

    client = LLMClient(server_url=server, api_key=key, user=user, project=project)
    orchestrator = AgentOrchestrator(
        workspace=workspace,
        llm_client=client,
        mode=mode,
        model=sess.get("model", "VOLT-AI"),
        session_store=store,
    )
    report = orchestrator.run(follow_up, session_id=sess["session_id"], resume=True, stream=True)
    return 0 if report["status"] in ("completed", "partial") else 1


def cmd_sessions(args: argparse.Namespace) -> int:
    """List or delete saved agent sessions."""
    from cli.session import SessionStore

    store = SessionStore()
    if getattr(args, "delete", None):
        ok = store.delete_session(args.delete)
        print(f"[+] Deleted session {args.delete}" if ok else f"[!] Session {args.delete} not found.")
        return 0 if ok else 1

    rows = store.list_sessions(limit=25)
    if not rows:
        print("No saved agent sessions found.")
        return 0
    print(f"\n{'SESSION ID':<26} {'STATUS':<11} {'VERIF':<15} {'ITERS':<6} {'PROMPT'}")
    print("-" * 86)
    for r in rows:
        p = (r.get("task_prompt") or "").replace("\n", " ")[:36]
        print(f"{r['session_id']:<26} {r['status']:<11} {r.get('verification_status', ''):<15} {r.get('iterations', 0):<6} {p}")
    print()
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    """Display workspace, git, config, and latest session status."""
    from cli.session import SessionStore
    from cli.tools import ToolContext, create_default_registry
    from cli.security import SecurityPolicy

    cfg = load_config()
    ws = Path(os.getcwd()).resolve()
    store = SessionStore()
    latest = store.get_latest_session(str(ws))
    print(f"\n⚡ VOLT-AI {VOLT_VERSION} Status")
    print(f"  Workspace:       {ws}")
    print(f"  Server URL:      {get_server_url(cfg)}")
    print(f"  Permission Mode: {cfg.get('permission_mode', 'approval')}")
    print(f"  Latest Session:  {latest['session_id'] + ' (' + latest['status'] + ')' if latest else 'None'}")
    reg = create_default_registry()
    res = reg.execute("git_status", {}, ToolContext(policy=SecurityPolicy(ws, mode="read_only")))
    if res.ok:
        print("\nGit Status:\n" + res.output)
    print()
    return 0


def cmd_diff(args: argparse.Namespace) -> int:
    """Display git diff or latest agent session diffs."""
    from cli.security import SecurityPolicy
    from cli.tools import ToolContext, create_default_registry
    from cli import ui

    ws = Path(os.getcwd()).resolve()
    reg = create_default_registry()
    res = reg.execute("git_diff", {"staged": getattr(args, "staged", False)}, ToolContext(policy=SecurityPolicy(ws, mode="read_only")))
    if res.ok:
        ui.print_diff(res.output, max_lines=200)
        if res.output.strip() == "(no diff)":
            print("(no working tree diff)")
        return 0
    print(res.error or "Unable to compute diff.")
    return 1


def cmd_rollback(args: argparse.Namespace) -> int:
    """Safely roll back agent-modified files using the session checkpoint."""
    from cli.session import SessionStore
    from cli.tools.git_tools import restore_workspace_checkpoint

    store = SessionStore()
    cp_id = getattr(args, "checkpoint_id", None)
    ws = Path(os.getcwd()).resolve()
    if not cp_id:
        latest = store.get_latest_session(str(ws)) or store.get_latest_session()
        if latest:
            cp_id = latest.get("checkpoint_id")
    if not cp_id:
        print("[!] No checkpoint found to roll back.", file=sys.stderr)
        return 1
    try:
        restored = restore_workspace_checkpoint(ws, cp_id)
        print(f"[+] Rolled back checkpoint {cp_id}: {', '.join(restored) if restored else 'no files changed'}")
        return 0
    except Exception as exc:
        print(f"[!] Rollback failed: {exc}", file=sys.stderr)
        return 1


def cmd_permissions(args: argparse.Namespace) -> int:
    """View or set the default VOLT-AI 2.0 permission mode."""
    from cli.security import PERMISSION_MODES

    cfg = load_config()
    new_mode = getattr(args, "mode", None)
    if new_mode:
        if new_mode not in PERMISSION_MODES:
            print(f"[!] Invalid mode '{new_mode}'. Choose from: {', '.join(PERMISSION_MODES)}", file=sys.stderr)
            return 1
        cfg["permission_mode"] = new_mode
        save_config(cfg)
        print(f"[+] Default permission mode set to '{new_mode}'.")
        return 0
    print(f"Current default permission mode: {cfg.get('permission_mode', 'approval')}")
    print(f"Available modes: {', '.join(PERMISSION_MODES)}")
    return 0


def cmd_config(args: argparse.Namespace) -> int:
    """View or update VOLT CLI configuration."""
    cfg = load_config()
    if getattr(args, "set_kv", None):
        if "=" not in args.set_kv:
            print("[!] Use --set key=value", file=sys.stderr)
            return 1
        k, v = args.set_kv.split("=", 1)
        cfg[k.strip()] = v.strip()
        save_config(cfg)
        print(f"[+] Updated config '{k.strip()}'.")
        return 0
    safe_cfg = dict(cfg)
    if safe_cfg.get("api_key"):
        k = str(safe_cfg["api_key"])
        safe_cfg["api_key"] = f"{k[:6]}...{k[-4:]}" if len(k) > 10 else "***"
    print(json.dumps(safe_cfg, indent=2))
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    """Start, stop, or inspect the 100% local VOLT background proxy daemon."""
    from cli.local_runtime import get_local_daemon_status, start_local_daemon, stop_local_daemon

    action = getattr(args, "serve_action", "status") or "status"
    host = getattr(args, "host", "127.0.0.1") or "127.0.0.1"
    port = int(getattr(args, "port", 8000) or 8000)

    if action == "start":
        res = start_local_daemon(host=host, port=port)
        if res.get("already_running"):
            print(f"[i] Local VOLT daemon already running at {res['url']} (PID {res.get('pid')}).")
        else:
            print(f"[+] Started local VOLT daemon at {res['url']} (PID {res.get('pid')}, healthy={res.get('healthy')}).")
            print(f"    Logs: {res.get('log_file')}")
        return 0
    if action == "stop":
        ok = stop_local_daemon()
        print("[+] Stopped local VOLT daemon." if ok else "[i] No running local VOLT daemon found.")
        return 0
    st = get_local_daemon_status(host=host, port=port)
    print(f"Local VOLT Daemon: {'RUNNING' if st['running'] else 'STOPPED'} | URL: {st['url']} | Healthy: {st['healthy']} | PID: {st['pid']}")
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    """Diagnose local Python environment, git, SQLite, tools, local runtimes, and server connectivity."""
    import shutil
    from cli.local_runtime import detect_local_providers, get_local_daemon_status
    from cli.session import SessionStore
    from cli.tools import create_default_registry

    cfg = load_config()
    server = get_server_url(cfg)
    print(f"\n⚡ VOLT-AI {VOLT_VERSION} Doctor")
    print(f"  [✓] Python:          {sys.version.split()[0]} ({sys.executable})")
    print(f"  [✓] Workspace:       {os.getcwd()}")
    git_path = shutil.which("git")
    print(f"  [{'✓' if git_path else '!'}] Git binary:      {git_path or 'Not found in PATH'}")
    try:
        store = SessionStore()
        print(f"  [✓] Session SQLite:  {store.db_path}")
    except Exception as exc:
        print(f"  [✗] Session SQLite:  {exc}")
    reg = create_default_registry()
    print(f"  [✓] Local Tools:     {len(reg.list_tools())} registered")

    daemon = get_local_daemon_status()
    print(f"  [{'✓' if daemon['running'] else '-'}] Local Daemon:    {daemon['url']} ({'RUNNING' if daemon['running'] else 'stopped'})")
    local_runtimes = detect_local_providers()
    if local_runtimes:
        for rt in local_runtimes:
            models_preview = ", ".join(rt["models"][:3]) or rt["default_model"]
            print(f"  [✓] Local Runtime:   {rt['name']} at {rt['base_url']} ({models_preview})")
    else:
        print("  [-] Local Runtimes:  None detected on localhost (Ollama 11434 / LM Studio 1234 / vLLM 8080)")

    try:
        req = urllib.request.Request(f"{server.rstrip('/')}/health", method="GET")
        with urllib.request.urlopen(req, timeout=5) as resp:
            print(f"  [✓] Remote Server:   {server} (HTTP {resp.status})")
    except Exception as exc:
        print(f"  [!] Remote Server:   {server} unreachable ({exc})")
    print()
    return 0


def cmd_chat(args: argparse.Namespace) -> int:
    """Start an interactive multi-turn terminal chat with VOLT-AI (supports agent mode & slash commands)."""
    if getattr(args, "agent", False) is True:
        return cmd_agent(args)

    cfg = load_config()
    server = (getattr(args, "server", None) or get_server_url(cfg)).rstrip("/")
    key = (
        getattr(args, "key", None)
        or cfg.get("api_key")
        or os.environ.get("OPENROUTER_API_KEY")
        or os.environ.get("OPENAI_API_KEY")
        or os.environ.get("DEEPSEEK_API_KEY")
        or os.environ.get("GEMINI_API_KEY")
    )
    if not key and sys.stdin.isatty():
        print("[⚡ VOLT-AI] No provider API key detected.")
        print("VOLT-AI operates on a Bring-Your-Own-Key (BYOK) model.")
        try:
            input_key = input("Enter your Provider API Key (OpenRouter, DeepSeek, Gemini, or OpenAI): ").strip()
            if input_key:
                key = input_key
                cfg["api_key"] = key
                save_config(cfg)
                print(f"[+] Saved API key to configuration: {CONFIG_FILE}\n")
        except (KeyboardInterrupt, EOFError):
            print("\nOperation cancelled.")
            return 1
    user = getattr(args, "user", None) or cfg.get("user") or "cli-chat"
    project = getattr(args, "project", None) or cfg.get("project") or "cli-chat"

    from cli import ui
    _setup_interactive_input()
    chat_permission_mode = cfg.get("permission_mode", "approval")
    ui.print_chat_banner(VOLT_VERSION, server, key_status=ui.mask_key(key), mode=chat_permission_mode)

    history: list = []
    turn_num = 0

    while True:
        try:
            ui.print_prompt_bar(Path(os.getcwd()), "VOLT-AI", chat_permission_mode)
            prompt = _read_multiline_input(f"volt-ai [{chat_permission_mode}]> ")
        except (KeyboardInterrupt, EOFError):
            ui.print_session_boundary("VOLT-AI Chat Session Ended")
            break

        if not prompt:
            continue
        if prompt.lower() in ("exit", "quit", ":q", "/exit"):
            ui.print_session_boundary("VOLT-AI Chat Session Ended")
            print("Goodbye!")
            break
        if prompt.lower() == "/clear":
            history.clear()
            turn_num = 0
            ui.print_session_boundary("Previous Chat Ended · New Chat Session Started")
            continue
        if prompt.lower() in ("/models", "/specialists"):
            cmd_models(args)
            continue
        _chat_parts = prompt.split(None, 1)
        _chat_cmd = _chat_parts[0].lower()
        _chat_arg = _chat_parts[1].strip() if len(_chat_parts) > 1 else ""
        _chat_save = "--save" in _chat_arg.split()
        _chat_clean_arg = " ".join(tok for tok in _chat_arg.split() if tok != "--save").strip()
        if _chat_cmd in _PERMISSION_SLASH_ALIASES:
            chat_permission_mode = _apply_permission_slash(_PERMISSION_SLASH_ALIASES[_chat_cmd], save=_chat_save)
            continue
        if _chat_cmd == "/permissions":
            if _chat_clean_arg:
                from cli.security import PERMISSION_MODES
                if _chat_clean_arg not in PERMISSION_MODES:
                    print(f"[!] Invalid mode '{_chat_clean_arg}'. Choose from: {', '.join(PERMISSION_MODES)}\n")
                else:
                    chat_permission_mode = _apply_permission_slash(_chat_clean_arg, save=_chat_save)
            else:
                print(f"[i] Current permission mode: {chat_permission_mode}\n")
            continue
        if prompt.lower().startswith("/agent"):
            sub_task = prompt[6:].strip()
            agent_ns = argparse.Namespace(
                prompt=[sub_task] if sub_task else [],
                workspace=os.getcwd(),
                read_only=(chat_permission_mode == "read_only"),
                auto_edit=(chat_permission_mode == "auto_edit"),
                trusted=(chat_permission_mode == "trusted"),
                model="VOLT-AI",
                max_steps=25,
                server=server,
                key=key,
                user=user,
                project=project,
            )
            cmd_agent(agent_ns)
            continue
        if _chat_cmd == "/plan":
            if not _chat_clean_arg:
                chat_permission_mode = _apply_permission_slash("read_only", save=_chat_save)
                continue
            plan_ns = argparse.Namespace(
                prompt=[_chat_clean_arg],
                workspace=os.getcwd(),
                model="VOLT-AI",
                server=server,
                key=key,
                user=user,
                project=project,
            )
            cmd_plan(plan_ns)
            continue
        if _chat_cmd == "/key":
            new_key = _chat_clean_arg
            if not new_key and sys.stdin.isatty():
                print(f"  Current key: {ui.mask_key(key)}")
                new_key = input("  Paste new API Key (or ENTER to keep current): ").strip()
            if new_key:
                key = new_key
                cfg["api_key"] = new_key
                save_config(cfg)
                print(f"  {ui.green('✓')} Updated & saved API key: {ui.mask_key(new_key)}\n")
            else:
                print(f"  [i] Key status: {ui.mask_key(key)}\n")
            continue
        if _chat_cmd == "/info":
            ui.print_chat_banner(VOLT_VERSION, server, key_status=ui.mask_key(key), mode=chat_permission_mode)
            continue
        if _chat_cmd == "/usage":
            usage_ns = argparse.Namespace(server=server, user=user, project=project, all=False, token=None)
            cmd_usage(usage_ns)
            continue
        if _chat_cmd == "/activate":
            act_ns = argparse.Namespace(server=None, user=None, project=None, key=None, non_interactive=False)
            cmd_activate(act_ns)
            continue
        if prompt.lower() == "/tools":
            from cli.tools import create_default_registry
            for t in create_default_registry().list_tools():
                print(f"  • {t.name:<24} [{t.permission_level}] {t.description[:70]}")
            print()
            continue
        if prompt.lower() in ("/status", "/context", "/diff"):
            if prompt.lower() == "/status":
                cmd_status(args)
            elif prompt.lower() == "/diff":
                cmd_diff(args)
            elif prompt.lower() == "/context":
                from cli.context import ContextManager
                print("\n" + ContextManager(Path(os.getcwd())).get_lazy_workspace_summary() + "\n")
            continue
        if prompt.lower() in ("/help", "?", "/"):
            ui.print_slash_menu(is_agent=False)
            continue
        if prompt.lower() in ("/ls", "/dir"):
            files = [f.name for f in Path(".").iterdir() if not f.name.startswith(".")]
            print(f"\nFiles in {os.getcwd()}:")
            for fn in files[:30]:
                print(f"  • {fn}")
            print()
            continue
        if prompt.lower().startswith("/write") or prompt.lower().startswith("/save") or prompt.lower() == "/apply":
            parts = prompt.split(None, 1)
            target_name = parts[1].strip() if len(parts) > 1 else None
            if history:
                last_reply = ""
                for msg in reversed(history):
                    if msg.get("role") == "assistant":
                        last_reply = msg.get("content", "")
                        break
                blocks = extract_code_blocks(last_reply)
                if blocks:
                    written = write_code_blocks(blocks, target_file=target_name)
                    for wp in written:
                        print(f"[+] Created/Updated: {os.path.abspath(wp)} ({os.path.getsize(wp):,} bytes)")
                    print()
                else:
                    if target_name and last_reply:
                        with open(target_name, "w", encoding="utf-8") as f:
                            f.write(last_reply)
                        print(f"[+] Saved text response to {target_name}\n")
                    else:
                        print("[!] No code blocks found in the last response.\n")
            else:
                print("[!] No response to write yet.\n")
            continue

        history.append({"role": "user", "content": prompt})
        print()

        try:
            text, meta = query_observer_coder(
                messages=history,
                server=server,
                key=key,
                user=user,
                project=project,
                stream=True,
            )
            history.append({"role": "assistant", "content": text})
            track = meta.get("track") or "fast_coding"
            specialists = meta.get("specialists") or "fast_coder"
            print(f"\n[Track: {track} | Specialist: {specialists}]")

            blocks = extract_code_blocks(text)
            if blocks:
                auto_write = getattr(args, "write", False) or getattr(args, "apply", False)
                if auto_write:
                    written_paths = write_code_blocks(blocks)
                    for wp in written_paths:
                        print(f"    [+] Created: {os.path.abspath(wp)} ({os.path.getsize(wp):,} bytes)")
                else:
                    file_list = ", ".join(b["filename"] for b in blocks)
                    first_fname = blocks[0]["filename"]
                    print(f"\n[Detected {len(blocks)} code file(s): {file_list}]")
                    try:
                        choice = input(
                            f"[?] Write to disk now? (Press ENTER to write '{first_fname}', or type custom filename, or 'n' to skip): "
                        ).strip()
                        if choice.lower() in ("", "y", "yes"):
                            written_paths = write_code_blocks(blocks)
                            for wp in written_paths:
                                print(f"    [+] Created: {os.path.abspath(wp)} ({os.path.getsize(wp):,} bytes)")
                        elif choice.lower() not in ("n", "no", "skip"):
                            written_paths = write_code_blocks(blocks, target_file=choice)
                            for wp in written_paths:
                                print(f"    [+] Created: {os.path.abspath(wp)} ({os.path.getsize(wp):,} bytes)")
                        else:
                            print("    [Skipped file creation. You can write it later with: /write]")
                    except (KeyboardInterrupt, EOFError):
                        pass
            turn_num += 1
            ui.print_task_divider(f"End of Turn #{turn_num} · Next Prompt", style="turn")
        except KeyboardInterrupt:
            print("\n[Generation cancelled by user]\n")
            if history:
                history.pop()
            continue
        except Exception as exc:
            print(f"\n[!] Error: {exc}\n", file=sys.stderr)
            if history:
                history.pop()

    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="volt",
        description="⚡ VOLT-AI 2.0 CLI - Autonomous Multi-Model Agentic Coding Engine.",
    )
    parser.add_argument("-v", "--version", action="version", version=f"VOLT-AI {VOLT_VERSION}")
    parser.add_argument("--admin", action="store_true", help="Open visual dashboard in Admin mode")
    parser.add_argument("--token", help="Admin secret token")
    subparsers = parser.add_subparsers(dest="subcommand", help="Available subcommands")

    # agent (VOLT-AI 2.0 autonomous agent)
    p_agent = subparsers.add_parser("agent", help="Launch autonomous agentic coding workflow in local workspace")
    p_agent.add_argument("prompt", nargs="*", help="Task prompt (omit for interactive agent REPL)")
    p_agent.add_argument("--workspace", help="Target local workspace directory (default: current directory)")
    p_agent.add_argument("--read-only", action="store_true", help="Run in read-only inspection mode")
    p_agent.add_argument("--auto-edit", action="store_true", help="Automatically approve workspace file edits")
    p_agent.add_argument("--trusted", action="store_true", help="Trusted workspace mode")
    p_agent.add_argument("--local", action="store_true", help="Fully local-only mode (Ollama/LM Studio/vLLM/local daemon; zero cloud calls)")
    p_agent.add_argument("--hybrid", action="store_true", help="Hybrid mode: fail over to local runtime when offline or handling sensitive files")
    p_agent.add_argument("--local-url", help="Custom local OpenAI-compatible URL (e.g. http://127.0.0.1:11434/v1)")
    p_agent.add_argument("--model", default="VOLT-AI", help="Model or specialist (default: VOLT-AI)")
    p_agent.add_argument("--max-steps", type=int, default=25, help="Max agent iterations (default: 25)")
    p_agent.add_argument("--server", help="VOLT-AI server URL")
    p_agent.add_argument("--key", help="API key")
    p_agent.add_argument("--user", help="Developer username")
    p_agent.add_argument("--project", help="Project name")

    # plan
    p_plan = subparsers.add_parser("plan", help="Analyze workspace and generate a step-by-step plan (read-only)")
    p_plan.add_argument("prompt", nargs="+", help="Planning task description")
    p_plan.add_argument("--workspace", help="Workspace directory")
    p_plan.add_argument("--model", default="VOLT-AI", help="Model to use")
    p_plan.add_argument("--server", help="VOLT-AI server URL")
    p_plan.add_argument("--key", help="API key")
    p_plan.add_argument("--user", help="Developer username")
    p_plan.add_argument("--project", help="Project name")

    # resume
    p_resume = subparsers.add_parser("resume", help="Resume a previous or interrupted agent session")
    p_resume.add_argument("session_id", nargs="?", help="Optional session ID (defaults to latest)")
    p_resume.add_argument("--prompt", nargs="*", help="Optional follow-up instruction")
    p_resume.add_argument("--read-only", action="store_true")
    p_resume.add_argument("--auto-edit", action="store_true")
    p_resume.add_argument("--trusted", action="store_true")
    p_resume.add_argument("--server", help="VOLT-AI server URL")
    p_resume.add_argument("--key", help="API key")
    p_resume.add_argument("--user", help="Developer username")
    p_resume.add_argument("--project", help="Project name")

    # sessions
    p_sess = subparsers.add_parser("sessions", help="List or delete saved agent sessions")
    p_sess.add_argument("--delete", help="Delete session by ID")

    # status
    subparsers.add_parser("status", help="Show workspace, permission mode, and git status")

    # diff
    p_diff = subparsers.add_parser("diff", help="Show git diff for current workspace")
    p_diff.add_argument("--staged", action="store_true", help="Show staged changes")

    # rollback
    p_rb = subparsers.add_parser("rollback", help="Safely roll back agent edits from a checkpoint")
    p_rb.add_argument("checkpoint_id", nargs="?", help="Checkpoint ID (defaults to latest session checkpoint)")

    # permissions
    p_perm = subparsers.add_parser("permissions", help="View or set default agent permission mode")
    p_perm.add_argument("mode", nargs="?", help="Mode: read_only | approval | auto_edit | trusted")

    # config
    p_cfg = subparsers.add_parser("config", help="View or update local VOLT configuration")
    p_cfg.add_argument("--set", dest="set_kv", help="Set configuration key=value")

    # doctor
    subparsers.add_parser("doctor", help="Diagnose local environment, tools, git, and server health")

    # serve (local background proxy daemon)
    p_serve = subparsers.add_parser("serve", help="Manage fully local VOLT background proxy daemon (localhost:8000)")
    p_serve.add_argument("serve_action", nargs="?", choices=["start", "stop", "status"], default="status", help="Action: start | stop | status")
    p_serve.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    p_serve.add_argument("--port", type=int, default=8000, help="Bind port (default: 8000)")

    # activate
    p_act = subparsers.add_parser("activate", help="Configure and activate VOLT-AI in this terminal")
    p_act.add_argument("--server", help="VOLT-AI server URL (default: https://volt-ai-lmgz.onrender.com)")
    p_act.add_argument("--user", help="Your developer username / session ID")
    p_act.add_argument("--project", help="Default project tag")
    p_act.add_argument("--key", help="Your personal API key")
    p_act.add_argument("-y", "--non-interactive", action="store_true", help="Skip interactive prompts")

    # code / ask / run (VOLT-AI single-turn synthesis)
    p_code = subparsers.add_parser("code", aliases=["ask", "run"], help="Generate code or solve tasks with VOLT-AI")
    p_code.add_argument("prompt", nargs="?", default="", help="Instruction or coding task (or pipe via stdin)")
    p_code.add_argument("-f", "--file", help="File context to attach to prompt")
    p_code.add_argument("-i", "--image", help="Image or UI mockup file for visual inspection (Qwen2-VL)")
    p_code.add_argument("-o", "--output", help="Save generated response directly to file")
    p_code.add_argument("-w", "--write", "-a", "--apply", action="store_true", help="Auto-write detected code blocks directly to files in the current directory")
    p_code.add_argument("--no-stream", action="store_true", help="Disable live streaming output")
    p_code.add_argument("--temperature", type=float, default=0.2, help="Sampling temperature (default: 0.2)")
    p_code.add_argument("--server", help="VOLT-AI server URL")
    p_code.add_argument("--key", help="API key")
    p_code.add_argument("--user", help="Developer username")
    p_code.add_argument("--project", help="Project name")

    # chat (VOLT-AI multi-turn interactive session)
    p_chat = subparsers.add_parser("chat", help="Start an interactive multi-turn coding session with VOLT-AI")
    p_chat.add_argument("-w", "--write", "-a", "--apply", action="store_true", help="Automatically write all generated code blocks without prompting")
    p_chat.add_argument("--agent", action="store_true", help="Launch chat directly in autonomous agent mode")
    p_chat.add_argument("--server", help="VOLT-AI server URL")
    p_chat.add_argument("--key", help="API key")
    p_chat.add_argument("--user", help="Developer username")
    p_chat.add_argument("--project", help="Project name")

    # models / specialists
    p_models = subparsers.add_parser("models", aliases=["specialists"], help="List specialist models and routing tracks in VOLT-AI")
    p_models.add_argument("--server", help="VOLT-AI server URL")

    # usage / stats
    p_usage = subparsers.add_parser("usage", aliases=["stats"], help="View your API token usage and stats")
    p_usage.add_argument("--server", help="VOLT-AI server URL")
    p_usage.add_argument("--user", help="Filter by specific developer username")
    p_usage.add_argument("--project", help="Filter by project")
    p_usage.add_argument("--all", action="store_true", help="Show all team usage instead of just yours")
    p_usage.add_argument("--token", "--admin-key", dest="token", help="Admin secret key for team-wide statistics")

    # dashboard
    p_dash = subparsers.add_parser("dashboard", help="Open visual web dashboard in browser")
    p_dash.add_argument("--server", help="VOLT-AI server URL")
    p_dash.add_argument("--user", help="Developer username to view scoped personal dashboard")
    p_dash.add_argument("--admin", action="store_true", help="Open in Admin mode with full system visibility")
    p_dash.add_argument("--token", help="Admin secret token")

    # docs / install
    p_docs = subparsers.add_parser("docs", aliases=["install"], help="Open public documentation & installation guide in browser")
    p_docs.add_argument("--server", help="VOLT-AI server URL")

    # test
    p_test = subparsers.add_parser("test", help="Test connection and model response through proxy")
    p_test.add_argument("--server", help="VOLT-AI server URL")
    p_test.add_argument("--model", default="VOLT-AI", help="Model name to test (default: VOLT-AI)")
    p_test.add_argument("--key", help="Your personal API key")
    p_test.add_argument("--user", help="Developer username")
    p_test.add_argument("--project", help="Project name")

    # env
    p_env = subparsers.add_parser("env", help="Print shell export statements for OPENAI_BASE_URL")
    p_env.add_argument("--shell", choices=["bash", "zsh", "powershell"], default="powershell" if sys.platform == "win32" else "bash")
    p_env.add_argument("--server", help="VOLT-AI server URL")

    args = parser.parse_args()

    if not args.subcommand:
        if getattr(args, "admin", False) or getattr(args, "token", None):
            return cmd_dashboard(args)
        parser.print_help()
        return 0

    dispatch = {
        "agent": cmd_agent,
        "plan": cmd_plan,
        "resume": cmd_resume,
        "sessions": cmd_sessions,
        "status": cmd_status,
        "diff": cmd_diff,
        "rollback": cmd_rollback,
        "permissions": cmd_permissions,
        "config": cmd_config,
        "doctor": cmd_doctor,
        "serve": cmd_serve,
        "code": cmd_code,
        "ask": cmd_code,
        "run": cmd_code,
        "chat": cmd_chat,
        "models": cmd_models,
        "specialists": cmd_models,
        "activate": cmd_activate,
        "usage": cmd_usage,
        "stats": cmd_usage,
        "dashboard": cmd_dashboard,
        "docs": cmd_docs,
        "install": cmd_docs,
        "test": cmd_test,
        "env": cmd_env,
    }
    handler = dispatch.get(args.subcommand)
    if handler:
        return handler(args)
    return 0


def main_coder() -> int:
    """Dedicated entry point for 'volt-coder' and 'observer-coder' command line executables."""
    recognized = {
        "agent", "plan", "resume", "sessions", "status", "diff", "rollback",
        "permissions", "config", "doctor", "serve", "code", "ask", "run", "chat",
        "models", "specialists", "activate", "usage", "stats", "dashboard",
        "docs", "install", "test", "env", "--help", "-h", "--version", "-v",
    }
    if len(sys.argv) > 1 and sys.argv[1] not in recognized:
        sys.argv.insert(1, "code")
    elif len(sys.argv) == 1:
        sys.argv.append("chat")
    return main()


if __name__ == "__main__":
    sys.exit(main())

