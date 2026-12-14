"""
VOLT-AI 2.0 LLM Client with Native Tool Calling & Structured-Action Fallback.

Communicates with the VOLT-AI proxy (/v1/chat/completions), supports streaming
SSE content + tool_calls deltas, maintains a model capability registry, and
provides a validated JSON-action fallback for models without native tool calling.
"""
import json
import re
import threading
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

try:
    from app.otel import SPAN_KIND_CLIENT, current_traceparent, start_span
except ImportError:  # pragma: no cover - standalone CLI fallback
    SPAN_KIND_CLIENT = 3

    def current_traceparent() -> Optional[str]:
        return None

    from contextlib import nullcontext as start_span  # type: ignore


MODEL_CAPABILITY_REGISTRY: Dict[str, Dict[str, Any]] = {
    "VOLT-AI": {"native_tools": True, "structured_json": True, "vision": True, "streaming": True, "context_window": 128000},
    "claude": {"native_tools": True, "structured_json": True, "vision": True, "streaming": True, "context_window": 200000},
    "gpt-": {"native_tools": True, "structured_json": True, "vision": True, "streaming": True, "context_window": 128000},
    "openai/": {"native_tools": True, "structured_json": True, "vision": True, "streaming": True, "context_window": 128000},
    "gemini": {"native_tools": True, "structured_json": True, "vision": True, "streaming": True, "context_window": 1000000},
    "deepseek": {"native_tools": True, "structured_json": True, "vision": False, "streaming": True, "context_window": 65536},
    "qwen/": {"native_tools": True, "structured_json": True, "vision": False, "streaming": True, "context_window": 32768},
    "local/": {"native_tools": False, "structured_json": True, "vision": False, "streaming": True, "context_window": 32768},
}


def get_client_model_capabilities(model: str) -> Dict[str, Any]:
    if model in MODEL_CAPABILITY_REGISTRY:
        return dict(MODEL_CAPABILITY_REGISTRY[model])
    lower = (model or "").lower()
    for prefix, caps in MODEL_CAPABILITY_REGISTRY.items():
        if lower.startswith(prefix.lower()):
            return dict(caps)
    return {"native_tools": True, "structured_json": True, "vision": False, "streaming": True, "context_window": 32768}


@dataclass
class LLMResponse:
    content: str = ""
    tool_calls: List[Dict[str, Any]] = field(default_factory=list)
    finish_reason: str = "stop"
    tokens_in: int = 0
    tokens_out: int = 0
    specialist: str = ""
    track: str = ""
    used_fallback_parser: bool = False


def build_fallback_tool_instructions(tools: List[Dict[str, Any]]) -> str:
    """Build strict JSON-action prompt instructions for models without native tool calling."""
    summaries = []
    for t in tools:
        fn = t.get("function") or {}
        summaries.append({
            "name": fn.get("name"),
            "description": fn.get("description"),
            "parameters": fn.get("parameters"),
        })
    return (
        "TOOL CALLING MODE (STRICT JSON ACTION SCHEMA):\n"
        "If you need to invoke a local tool, respond ONLY with a JSON block in this exact format:\n"
        "```json\n"
        '{"tool": "<tool_name>", "arguments": {<key>: <value>}}\n'
        "```\n"
        "Or for multiple independent read-only tools:\n"
        "```json\n"
        '{"actions": [{"tool": "<tool_name>", "arguments": {...}}]}\n'
        "```\n"
        "Do NOT invent tool names. Only use tools from this catalog:\n"
        + json.dumps(summaries, indent=2)
    )


def parse_structured_action_fallback(
    text: str,
    allowed_tool_names: Optional[set] = None,
) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    """
    Parse and validate structured JSON tool actions from model text output.
    Returns (tool_calls_list, validation_error).
    Never executes arbitrary code; rejects unknown tools or malformed arguments.
    """
    if not text or not text.strip():
        return [], None

    candidates: List[str] = []
    # Extract fenced ```json ... ``` blocks first
    for m in re.finditer(r"```(?:json)?\s*\n(.*?)```", text, re.S | re.I):
        candidates.append(m.group(1).strip())
    stripped = text.strip()
    if stripped.startswith("{") and stripped.endswith("}"):
        candidates.append(stripped)

    parsed_calls: List[Dict[str, Any]] = []
    for raw_json in candidates:
        try:
            obj = json.loads(raw_json)
        except json.JSONDecodeError:
            continue
        if not isinstance(obj, dict):
            continue

        actions = []
        if "actions" in obj and isinstance(obj["actions"], list):
            actions = obj["actions"]
        elif "action" in obj and isinstance(obj["action"], dict):
            actions = [obj["action"]]
        elif "tool" in obj:
            actions = [obj]
        else:
            continue

        for act in actions:
            if not isinstance(act, dict):
                return [], "Malformed action entry: expected JSON object."
            tool_name = act.get("tool")
            arguments = act.get("arguments", {})
            if not isinstance(tool_name, str) or not tool_name.strip():
                return [], "Malformed action: missing valid 'tool' string."
            if allowed_tool_names is not None and tool_name not in allowed_tool_names:
                return [], f"Rejected unauthorized or unknown fallback tool '{tool_name}'."
            if not isinstance(arguments, dict):
                return [], f"Rejected action for '{tool_name}': 'arguments' must be a JSON object."
            parsed_calls.append({
                "id": f"call_fb_{uuid.uuid4().hex[:10]}",
                "type": "function",
                "function": {
                    "name": tool_name,
                    "arguments": json.dumps(arguments),
                },
            })
        if parsed_calls:
            return parsed_calls, None

    return [], None


class LLMClient:
    """OpenAI-compatible client for VOLT-AI 2.0 Agent Orchestrator."""

    def __init__(
        self,
        server_url: str,
        api_key: Optional[str] = None,
        user: Optional[str] = None,
        project: Optional[str] = None,
        timeout: int = 180,
        local_only: bool = False,
        hybrid: bool = False,
        local_base_url: Optional[str] = None,
        local_model: Optional[str] = None,
    ) -> None:
        self.server_url = server_url.rstrip("/")
        self.api_key = api_key
        self.user = user or "cli-agent"
        self.project = project or "volt-agent"
        self.timeout = timeout
        self.local_only = local_only
        self.hybrid = hybrid
        self.local_base_url = local_base_url.rstrip("/") if local_base_url else None
        self.local_model = local_model

    def _resolve_target_endpoint(self, model: str, sensitive_context: bool = False) -> Tuple[str, str, bool]:
        """
        Return (chat_completions_url, wire_model, is_local_route).
        Enforces strict local-only routing when local_only=True, or hybrid failover
        when offline or handling sensitive/proprietary context.
        """
        from cli.local_runtime import resolve_local_endpoint

        def _local_url_and_model() -> Optional[Tuple[str, str]]:
            if self.local_base_url:
                base = self.local_base_url
                url = f"{base}/chat/completions" if base.endswith("/v1") else f"{base}/v1/chat/completions"
                return url, (self.local_model or model)
            ep = resolve_local_endpoint(custom_model=self.local_model)
            if ep:
                base = ep["base_url"].rstrip("/")
                url = f"{base}/chat/completions" if base.endswith("/v1") else f"{base}/v1/chat/completions"
                m = ep["model"] if model == "VOLT-AI" else model
                return url, m
            return None

        if self.local_only or sensitive_context:
            local_res = _local_url_and_model()
            if local_res:
                return local_res[0], local_res[1], True
            if self.local_only:
                raise RuntimeError(
                    "Local-only mode is active, but no local LLM runtime (Ollama/LM Studio/vLLM/VOLT daemon) was found. "
                    "Start Ollama or run 'volt serve start'."
                )
            if sensitive_context:
                raise RuntimeError(
                    "Sensitive workspace context requires a local LLM runtime; refusing remote cloud transmission."
                )

        if self.hybrid:
            if not self.warmup_server(timeout_sec=2.0):
                local_res = _local_url_and_model()
                if local_res:
                    return local_res[0], local_res[1], True

        return f"{self.server_url}/v1/chat/completions", model, False

    def warmup_server(self, timeout_sec: float = 10.0) -> bool:
        """Best-effort health ping to wake sleeping cloud instances before agent execution."""
        try:
            req = urllib.request.Request(f"{self.server_url}/health", method="GET")
            with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
                return resp.status == 200
        except Exception:
            return False

    def chat_completion(
        self,
        messages: List[Dict[str, Any]],
        model: str = "VOLT-AI",
        tools: Optional[List[Dict[str, Any]]] = None,
        tool_choice: Optional[Any] = "auto",
        role_hint: Optional[str] = None,
        temperature: float = 0.2,
        stream: bool = True,
        on_token: Optional[Callable[[str], None]] = None,
        sensitive_context: bool = False,
    ) -> LLMResponse:
        url, wire_model, is_local_route = self._resolve_target_endpoint(model, sensitive_context=sensitive_context)
        caps = get_client_model_capabilities("local/" if is_local_route else wire_model)
        use_native_tools = bool(tools and caps.get("native_tools", True))

        send_messages = list(messages)
        if tools and not use_native_tools:
            fb_instr = build_fallback_tool_instructions(tools)
            if send_messages and send_messages[0].get("role") == "system":
                send_messages[0] = {
                    **send_messages[0],
                    "content": str(send_messages[0].get("content", "")) + "\n\n" + fb_instr,
                }
            else:
                send_messages.insert(0, {"role": "system", "content": fb_instr})

        payload: Dict[str, Any] = {
            "model": wire_model,
            "messages": send_messages,
            "temperature": temperature,
            "stream": stream,
        }
        if use_native_tools:
            payload["tools"] = tools
            if tool_choice is not None:
                payload["tool_choice"] = tool_choice

        headers = {
            "Content-Type": "application/json",
            "User-Agent": "VOLT-AI-CLI/2.0",
            "X-Session-Id": self.user,
            "X-Project": self.project,
        }
        if role_hint:
            headers["X-Volt-Role"] = role_hint
        if self.api_key and not is_local_route:
            headers["Authorization"] = f"Bearer {self.api_key}"

        with start_span(
            "volt.llm.request",
            kind=SPAN_KIND_CLIENT,
            attributes={
                "volt.model": wire_model,
                "volt.role_hint": role_hint or "",
                "volt.stream": bool(stream),
                "volt.local_route": bool(is_local_route),
            },
        ) as span:
            tp = current_traceparent()
            if tp:
                headers["traceparent"] = tp

            req = urllib.request.Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers=headers,
                method="POST",
            )

            # Execute blocking socket I/O in a daemon thread so main thread remains
            # immediately interruptible by Ctrl+C (KeyboardInterrupt) on Windows.
            done_evt = threading.Event()
            holder: Dict[str, Any] = {}

            def _worker() -> None:
                try:
                    with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                        specialist = resp.headers.get("x-volt-specialists") or ""
                        track = resp.headers.get("x-volt-track") or ""
                        if stream:
                            res_obj = self._read_sse_stream(resp, on_token=on_token, cancel_event=done_evt)
                        else:
                            raw = json.loads(resp.read().decode("utf-8"))
                            choice = (raw.get("choices") or [{}])[0]
                            msg = choice.get("message") or {}
                            usage = raw.get("usage") or {}
                            res_obj = LLMResponse(
                                content=msg.get("content") or "",
                                tool_calls=msg.get("tool_calls") or [],
                                finish_reason=choice.get("finish_reason") or "stop",
                                tokens_in=int(usage.get("prompt_tokens") or 0),
                                tokens_out=int(usage.get("completion_tokens") or 0),
                            )
                        res_obj.specialist = specialist
                        res_obj.track = track
                        holder["result"] = res_obj
                except BaseException as exc:
                    holder["error"] = exc
                finally:
                    done_evt.set()

            t = threading.Thread(target=_worker, daemon=True)
            t.start()
            try:
                while not done_evt.wait(timeout=0.05):
                    pass
            except KeyboardInterrupt:
                done_evt.set()
                raise

            if "error" in holder:
                err = holder["error"]
                if hasattr(span, "set_error"):
                    span.set_error(str(err))
                if isinstance(err, urllib.error.HTTPError):
                    err_body = err.read().decode("utf-8", errors="replace")
                    if err.code in (401, 502) and "key" in err_body.lower():
                        err_body += " | Tip: Run '/key <your-key>' or 'volt activate' to attach your BYOK provider key."
                    raise RuntimeError(f"HTTP {err.code}: {err_body}") from err
                raise err

            result: LLMResponse = holder["result"]
            if result.tokens_in == 0:
                result.tokens_in = max(1, len(json.dumps(send_messages)) // 4)
            if result.tokens_out == 0 and (result.content or result.tool_calls):
                result.tokens_out = max(1, (len(result.content or "") + len(json.dumps(result.tool_calls))) // 4)
            if hasattr(span, "set_attributes"):
                span.set_attributes({
                    "volt.specialist": result.specialist,
                    "volt.track": result.track,
                    "volt.tokens.input": result.tokens_in,
                    "volt.tokens.output": result.tokens_out,
                    "volt.finish_reason": result.finish_reason,
                })

        # If model didn't support native tools and returned structured JSON text, parse it
        if tools and not result.tool_calls and result.content:
            allowed = {
                (t_def.get("function") or {}).get("name")
                for t_def in tools
                if (t_def.get("function") or {}).get("name")
            }
            fb_calls, fb_err = parse_structured_action_fallback(result.content, allowed)
            if fb_err:
                raise RuntimeError(f"Fallback tool validation failed: {fb_err}")
            if fb_calls:
                result.tool_calls = fb_calls
                result.finish_reason = "tool_calls"
                result.used_fallback_parser = True

        return result

    def _read_sse_stream(
        self,
        resp: Any,
        on_token: Optional[Callable[[str], None]] = None,
        cancel_event: Optional[threading.Event] = None,
    ) -> LLMResponse:
        content_parts: List[str] = []
        tc_acc: Dict[int, Dict[str, Any]] = {}
        finish_reason = "stop"
        tokens_in = 0
        tokens_out = 0

        for raw_line in resp:
            if cancel_event is not None and cancel_event.is_set():
                break
            line = raw_line.decode("utf-8", errors="replace").strip()
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if not payload or payload == "[DONE]":
                continue
            try:
                chunk = json.loads(payload)
            except json.JSONDecodeError:
                continue

            if chunk.get("error"):
                err_obj = chunk["error"]
                err_msg = err_obj.get("message", str(err_obj)) if isinstance(err_obj, dict) else str(err_obj)
                raise RuntimeError(f"Upstream stream error: {err_msg}")

            if chunk.get("usage"):
                tokens_in = int(chunk["usage"].get("prompt_tokens") or tokens_in)
                tokens_out = int(chunk["usage"].get("completion_tokens") or tokens_out)

            for ch in chunk.get("choices") or []:
                if ch.get("finish_reason"):
                    finish_reason = ch["finish_reason"]
                delta = ch.get("delta") or {}
                if delta.get("content"):
                    piece = delta["content"]
                    content_parts.append(piece)
                    if on_token:
                        on_token(piece)
                for tc in delta.get("tool_calls") or []:
                    idx = int(tc.get("index", 0))
                    if idx not in tc_acc:
                        entry: Dict[str, Any] = {
                            "id": tc.get("id") or f"call_{uuid.uuid4().hex[:10]}",
                            "type": tc.get("type", "function"),
                            "function": {
                                "name": (tc.get("function") or {}).get("name", ""),
                                "arguments": (tc.get("function") or {}).get("arguments", ""),
                            },
                        }
                        if "extra_content" in tc:
                            entry["extra_content"] = tc["extra_content"]
                        tc_acc[idx] = entry
                    else:
                        if tc.get("id"):
                            tc_acc[idx]["id"] = tc["id"]
                        if "extra_content" in tc:
                            tc_acc[idx]["extra_content"] = tc["extra_content"]
                        fn = tc.get("function") or {}
                        if fn.get("name"):
                            tc_acc[idx]["function"]["name"] += fn["name"]
                        if fn.get("arguments"):
                            tc_acc[idx]["function"]["arguments"] += fn["arguments"]

        tool_calls = [tc_acc[k] for k in sorted(tc_acc.keys())]
        if tool_calls and finish_reason == "stop":
            finish_reason = "tool_calls"

        return LLMResponse(
            content="".join(content_parts),
            tool_calls=tool_calls,
            finish_reason=finish_reason,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
        )
