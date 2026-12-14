"""
VOLT-AI 2.0 Local-First Runtime Discovery & Background Daemon Manager.

Supports:
- Detecting local OpenAI-compatible runtimes (Ollama, LM Studio, vLLM, local VOLT proxy)
- Managing a 100% local VOLT FastAPI proxy daemon on 127.0.0.1:8000 (~/.volt-ai/server.pid)
"""
import json
import os
import signal
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

CONFIG_DIR = Path.home() / ".volt-ai"
PID_FILE = CONFIG_DIR / "server.pid"
LOG_FILE = CONFIG_DIR / "server.log"

LOCAL_PROVIDERS: Dict[str, Dict[str, Any]] = {
    "ollama": {
        "name": "Ollama",
        "base_url": "http://127.0.0.1:11434/v1",
        "probe_url": "http://127.0.0.1:11434/api/tags",
        "default_model": "qwen2.5-coder:7b",
    },
    "lmstudio": {
        "name": "LM Studio",
        "base_url": "http://127.0.0.1:1234/v1",
        "probe_url": "http://127.0.0.1:1234/v1/models",
        "default_model": "local-model",
    },
    "vllm": {
        "name": "vLLM / Local OpenAI",
        "base_url": "http://127.0.0.1:8080/v1",
        "probe_url": "http://127.0.0.1:8080/v1/models",
        "default_model": "qwen2.5-coder:7b",
    },
    "volt_local": {
        "name": "VOLT Local Proxy",
        "base_url": "http://127.0.0.1:8000/v1",
        "probe_url": "http://127.0.0.1:8000/health",
        "default_model": "VOLT-AI",
    },
}


def _probe_json(url: str, timeout: float = 1.0) -> Optional[Dict[str, Any]]:
    try:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status == 200:
                return json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception:
        pass
    return None


def detect_local_providers(timeout: float = 0.8) -> List[Dict[str, Any]]:
    """Probe localhost for running Ollama, LM Studio, vLLM, or local VOLT proxy."""
    found: List[Dict[str, Any]] = []
    for key, info in LOCAL_PROVIDERS.items():
        data = _probe_json(info["probe_url"], timeout=timeout)
        if data is None:
            continue
        models: List[str] = []
        if key == "ollama" and isinstance(data.get("models"), list):
            models = [m.get("name", "") for m in data["models"] if m.get("name")]
        elif isinstance(data.get("data"), list):
            models = [m.get("id", "") for m in data["data"] if m.get("id")]
        found.append({
            "provider": key,
            "name": info["name"],
            "base_url": info["base_url"],
            "models": models,
            "default_model": models[0] if models else info["default_model"],
        })
    return found


def resolve_local_endpoint(
    provider: Optional[str] = None,
    custom_url: Optional[str] = None,
    custom_model: Optional[str] = None,
) -> Optional[Dict[str, str]]:
    """
    Resolve a local OpenAI-compatible base_url and model.
    If custom_url is given, returns it directly; otherwise checks preferred provider
    or auto-discovers any running local runtime.
    """
    if custom_url:
        return {
            "provider": provider or "custom_local",
            "base_url": custom_url.rstrip("/"),
            "model": custom_model or "qwen2.5-coder:7b",
        }
    if provider and provider in LOCAL_PROVIDERS:
        info = LOCAL_PROVIDERS[provider]
        return {
            "provider": provider,
            "base_url": info["base_url"],
            "model": custom_model or info["default_model"],
        }
    detected = detect_local_providers()
    if detected:
        # Prefer volt_local -> ollama -> lmstudio -> vllm
        order = {"volt_local": 0, "ollama": 1, "lmstudio": 2, "vllm": 3}
        detected.sort(key=lambda d: order.get(d["provider"], 99))
        top = detected[0]
        return {
            "provider": top["provider"],
            "base_url": top["base_url"],
            "model": custom_model or top["default_model"],
        }
    return None


def _is_pid_running(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def get_local_daemon_status(host: str = "127.0.0.1", port: int = 8000) -> Dict[str, Any]:
    """Return status of the local VOLT background proxy daemon."""
    pid: Optional[int] = None
    if PID_FILE.exists():
        try:
            pid = int(PID_FILE.read_text(encoding="utf-8").strip())
        except Exception:
            pid = None
    alive = _is_pid_running(pid) if pid else False
    health = _probe_json(f"http://{host}:{port}/health", timeout=1.0)
    return {
        "running": bool(alive or health is not None),
        "pid": pid if alive else None,
        "url": f"http://{host}:{port}",
        "healthy": health is not None,
    }


def start_local_daemon(host: str = "127.0.0.1", port: int = 8000, wait_sec: float = 5.0) -> Dict[str, Any]:
    """Start the local VOLT FastAPI proxy server as a background daemon."""
    status = get_local_daemon_status(host, port)
    if status["running"] and status["healthy"]:
        return {**status, "already_running": True}

    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    log_fp = open(LOG_FILE, "a", encoding="utf-8")
    cmd = [sys.executable, "-m", "uvicorn", "main:app", "--host", host, "--port", str(port)]
    kwargs: Dict[str, Any] = {
        "stdout": log_fp,
        "stderr": log_fp,
        "stdin": subprocess.DEVNULL,
    }
    if sys.platform == "win32":
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS
    else:
        kwargs["start_new_session"] = True

    proc = subprocess.Popen(cmd, **kwargs)
    PID_FILE.write_text(str(proc.pid), encoding="utf-8")

    deadline = time.monotonic() + wait_sec
    healthy = False
    while time.monotonic() < deadline:
        if _probe_json(f"http://{host}:{port}/health", timeout=0.5) is not None:
            healthy = True
            break
        time.sleep(0.25)

    return {
        "running": _is_pid_running(proc.pid) or healthy,
        "pid": proc.pid,
        "url": f"http://{host}:{port}",
        "healthy": healthy,
        "log_file": str(LOG_FILE),
        "already_running": False,
    }


def stop_local_daemon() -> bool:
    """Stop the background local VOLT proxy daemon if running."""
    if not PID_FILE.exists():
        return False
    try:
        pid = int(PID_FILE.read_text(encoding="utf-8").strip())
    except Exception:
        PID_FILE.unlink(missing_ok=True)
        return False

    stopped = False
    try:
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, timeout=5)
            stopped = True
        else:
            os.kill(pid, signal.SIGTERM)
            stopped = True
    except Exception:
        stopped = not _is_pid_running(pid)
    finally:
        PID_FILE.unlink(missing_ok=True)
    return stopped
