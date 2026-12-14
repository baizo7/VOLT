# ⚡ VOLT-AI 2.0

**Standalone Multi-Model Agentic Coding Engine, Router & Observability Platform**

![VOLT-AI 2.0 Terminal Demo](assets/volt-demo.gif)

[![PyPI Version](https://img.shields.io/badge/pypi-v2.0.0-blue.svg)](https://pypi.org/project/volt-ai/)
[![Author: Baizo](https://img.shields.io/badge/Author-Baizo%20%28S%20Sanjai%29-blue.svg)](https://github.com/baizo7)
[![Model License: Apache 2.0](https://img.shields.io/badge/Model%20License-Apache%202.0%20%28Open%20Source%29-green.svg)](LICENSE)
[![Platform License: Proprietary](https://img.shields.io/badge/Platform%20License-Proprietary%20%2F%20Source--Available-red.svg)](LICENSE)
[![Python 3.9+](https://img.shields.io/badge/python-3.9+-blue.svg)](https://www.python.org/)
[![Tests](https://img.shields.io/badge/tests-239%20passed-brightgreen.svg)]()
[![Cloud Endpoint](https://img.shields.io/badge/Render-Live%20Endpoint-46E3B7.svg)](https://volt-ai-lmgz.onrender.com)
[![Hugging Face Spaces](https://img.shields.io/badge/%F0%9F%A4%97%20Hugging%20Face-Spaces%20Demo-blue)](https://huggingface.co/spaces/baizo/volt-ai-studio)
[![BYOK Architecture](https://img.shields.io/badge/Access-Bring--Your--Own--Key%20%28BYOK%29-orange.svg)]()

---

> ### ⚠️ Intellectual Property & Licensing Notice
> **The VOLT-AI Model (`volt-ai-1.0` specifications, weights, and inference schema) is released as Open Source under the Apache License 2.0.**
>
> The **VOLT-AI Platform, Core Coordination Engine, Dynamic Multi-Model Router, Secret Scrubbing Pipeline, and Observability Backend** are proprietary intellectual property created by **S Sanjai (Baizo)**. All platform rights are strictly reserved. Commercial redistribution, unauthorized resale, or hosting of competing SaaS proxy services without express prior written permission is prohibited. See [LICENSE](LICENSE) for full legal terms and credits.

---

## 🌟 Overview

VOLT-AI provides autonomous multi-model coordination, dynamic specialist fallback, real-time observability, and a community developer portal:

- **1-Command Global Install**: `pip install volt-ai` gives immediate terminal access with zero heavy dependencies.
- **Free Community Tier (Zero Setup Required)**: Anyone can start coding immediately with `VOLT-AI` without an API key (up to 30 free daily requests).
- **Google Authentication & Web Developer Portal**: Visit [volt-ai-lmgz.onrender.com/login](https://volt-ai-lmgz.onrender.com/login) to sign in with Google or instant developer demo, manage your profile, and generate a personal `volt_live_...` API key with 50 free requests per day.
- **Bring-Your-Own-Key (BYOK) for Unlimited Power**: Provide your personal provider key (OpenRouter, DeepSeek, Gemini, or OpenAI) for 100% unlimited requests billed to your provider at zero markup.
- **Multi-Model Specialist Roster**: Automatically routes requests across 5 dedicated open-weight specialists:
  - ⚡ **Fast Coder**: Quick code generation and syntax repair (`Qwen2.5-Coder-1.5B` / `32B`).
  - 🧠 **Deep Reasoner**: Step-by-step chain-of-thought, architectural planning, and algorithm design (`DeepSeek-R1`).
  - 🏗️ **Heavy Coder**: Large-scale refactoring, systems engineering, and multi-file codebases (`Qwen2.5-Coder-32B`).
  - 📐 **Math Specialist**: Numerical proofs, matrix operations, and mathematical reasoning (`Qwen2.5-Math-7B`).
  - 👁️ **Vision Specialist**: UI mockup analysis, screenshot-to-code, and visual inspection (`Qwen2-VL-7B`).
- **Two-Pass Reasoning Pipeline**: When complex architectural tasks are detected, the reasoning specialist designs a verified blueprint first, which the coding specialist then turns into modular, production-ready code.
- **Burst Rate Limiting**: Built-in SlowAPI protection with tier-aware quotas (10 req/min for unauthenticated community IPs; 30 req/min for portal keys; 120 req/min for BYOK) and Cloudflare `CF-Connecting-IP` support.
- **Universal Drop-in Proxy**: OpenAI & Anthropic API compatible proxy supporting Cursor, Aider, OpenCode, VS Code extensions, and native SDKs.
- **Zero-Leak Secret Redaction**: In-flight regex redaction strips API keys, AWS credentials, GitHub tokens, and private keys before PostgreSQL persistence.
- **Live Observability Dashboard**: Real-time glassmorphism analytics dashboard tracking tokens, latency, cost, and test pass rates.

---

## 🔑 3 Ways to Access VOLT-AI

| Tier | API Key Required? | Quota / Limits | Rate Limit | Best For |
| :--- | :--- | :--- | :--- | :--- |
| **1. Free Starter** | ❌ None | **30 free requests / day** | 10 req / min per IP | Instant testing, quick CLI queries, casual terminal scripting |
| **2. Portal Developer Key** | ⚡ `volt_live_...` (1-Click Generate) | **50 free requests / day** | 30 req / min | Personal developer projects, VS Code / Cursor plugins, scripts |
| **3. BYOK (Bring Your Own Key)** | 🔑 OpenRouter, DeepSeek, Gemini, OpenAI | ♾️ **Unlimited** | 120 req / min | Power users, large codebases, continuous development |

---

## 🚀 Quickstart: Install via PyPI

Install the lightweight, zero-dependency CLI on any system (Windows, macOS, Linux):

```bash
pip install volt-ai
```

### 1. Test Connectivity
```bash
volt test
```
*Expected output: `[+] Success! Response from VOLT-AI: 'PONG'`*

### 2. Generate Code Immediately (Free Community Tier)
```bash
# Generate single-pass code
volt code "Write a fast thread-safe LRU cache in Python"

# Auto-write generated code blocks directly to files
volt code -w "Create a modern responsive Tailwind landing page with a hero and pricing grid"
```

### 3. Inspect Specialist Catalog
```bash
volt models
```

---

## 🛠️ Developer Setup & Terminal Activation

Configure your terminal to route through the central VOLT-AI server or attach your personal provider key for unlimited requests:

### Activate VOLT-AI
```bash
volt activate
```
This interactive prompt configures:
1. **Central Server URL** (default: `https://volt-ai-lmgz.onrender.com`)
2. **Developer Username / Session ID**
3. **Default Project Name**
4. **Provider API Key (Optional)**: OpenRouter, DeepSeek, Google Gemini, or OpenAI key for unlimited BYOK quota.

Configuration is saved locally to `~/.volt-ai/config.json`.

---

## 💻 CLI Commands & Usage

The `volt` CLI provides comprehensive terminal commands:

| Command | Description | Example |
| :--- | :--- | :--- |
| `volt activate` | Configure server URL, session ID, and personal provider key | `volt activate --user sanjai` |
| `volt code [prompt]` | Generate code or answer technical questions | `volt code "Build a FastAPI rate limiter"` |
| `volt code -f [file]` | Attach file context to the prompt | `volt code -f app/security.py "Find security flaws"` |
| `volt code -i [image]`| Attach UI mockup for visual inspection (Qwen2-VL) | `volt code -i mockup.png "Generate HTML/CSS"` |
| `volt code -w` / `-a` | Auto-extract and write code files to disk | `volt code -w "Create script.py to parse logs"` |
| `volt chat` | Interactive multi-turn terminal chat session | `volt chat` (Supports `/write`, `/apply`, `/models`, `/clear`) |
| `volt models` | View specialist models, licenses, and pipeline tracks | `volt models` |
| `volt test` | Send a ping health check through the proxy | `volt test` |
| `volt usage` | Inspect personal token consumption and request stats | `volt usage` |
| `volt dashboard` | Open the real-time glassmorphism web dashboard | `volt dashboard` |
| `volt docs` | Open the web documentation & installation guide in browser | `volt docs` (or `volt install`) |
| `volt env` | Print shell export statements for `OPENAI_BASE_URL` | `volt env --shell powershell` |

---

## 🤖 VOLT-AI 2.0 Agentic Coding Engine

VOLT-AI 2.0 adds an autonomous local agent execution layer on top of the multi-model router:

### Agentic CLI Commands
```bash
volt agent                                 # Launch interactive agent REPL in current workspace
volt agent "Analyse this project"          # Run autonomous project exploration & task execution
volt agent --read-only "Review codebase"   # Strict read-only codebase audit
volt agent --workspace PATH --auto-edit    # Auto-approve workspace edits
volt plan "Implement authentication"       # Read-only architectural planning
volt resume [session_id]                   # Resume interrupted SQLite session
volt sessions                              # List or delete saved sessions
volt status / volt diff / volt rollback    # Inspect workspace, diffs, or undo agent edits
volt permissions [mode]                    # View/set mode: read_only | approval | auto_edit | trusted
volt config [--set key=value]              # View/update ~/.volt-ai/config.json
volt doctor                                # Verify Python, Git, SQLite, tools, and server health
volt --version                             # Print VOLT-AI 2.0.0
```

### Interactive Slash Commands (`volt agent` & `volt chat`)
```text
/plan [task]            Switch to read-only planning mode, or plan <task>
/acceptedit [--save]    Switch to auto_edit mode (auto-approve workspace file edits)
/auto [--save]          Switch to trusted mode (auto-approve edits & safe commands)
/ask [--save]           Switch to approval mode (prompt before edits/commands)
/readonly [--save]      Switch to read_only mode
/permissions [m]        View or set mode (add --save to persist default)
/key [api_key]          View or paste/update your provider API key live
/info / /usage          Show workspace diagnostics, auth tier, or token usage
/tasks / /diff          View session tasks or git diff
/checkpoint / /rollback Save or restore non-destructive agent edit checkpoints
/clear / /exit          Start a new chat (with visual divider) or exit
```

### Permission Modes & Security Architecture
- **`read_only`**: Read/search/inspect only. Blocks all file edits and shell commands.
- **`approval`** *(default)*: Allows workspace reads/searches; shows a **pre-edit unified diff preview** and prompts `[y]es / [n]o / [a]uto-edit` before file modifications, deletions, or commands.
- **`auto_edit`**: Auto-approves workspace file writes/edits; still prompts for terminal commands and deletions.
- **`trusted`**: Allows configured workspace operations while enforcing path-traversal, symlink/Windows-junction escape checks, `.env`/private-key protection, dangerous-command guardrails, and secret redaction.

### Local Tool Registry (40 Tools)
- **Filesystem**: `read_file`, `read_multiple_files`, `write_file`, `edit_file`, `apply_patch`, `create_directory`, `list_directory`, `get_file_info`, `move_file`, `delete_file`
- **Search**: `find_files`, `glob_search`, `grep_search`, `search_code`, `find_symbol`, `find_references`
- **Workspace**: `get_workspace`, `get_project_structure`, `detect_languages`, `detect_frameworks`, `inspect_dependencies`, `read_project_configuration`
- **Terminal**: `execute_command`, `get_command_output`, `run_tests`, `run_build`, `run_linter`, `run_formatter`
- **Git**: `git_status`, `git_diff`, `git_log`, `git_show`, `git_branch`, `git_checkpoint`, `git_restore_checkpoint`
- **Tasks & Subagents**: `create_task`, `update_task`, `list_tasks`, `complete_task`, `delegate_subtask`

### Key v2.0 Capabilities
- **True Upstream SSE Streaming**: Direct token-by-token and `tool_calls` streaming with multi-signal intent routing (`app/coordinator.py`).
- **AST/Regex Repo Map & Lazy Context**: Indexes key classes, functions, and symbols on Turn 1 while respecting `.gitignore` and `.voltignore`.
- **SQLite Session Recovery & Responsive `Ctrl+C`**: Interrupt any running request, tool batch, or subprocess cleanly and resume later with `volt resume`.
- **Terminal UX**: Framed status cards, `ThinkingIndicator` spinners, live streaming subprocess output, `/` tab-completion (`pyreadline3` on Windows), and old-vs-new chat boundary dividers.

### Upgrade & Troubleshooting
```bash
pip install -U volt-ai
volt doctor
```
- **Cold starts / 502**: Run `volt doctor` to verify server health and configure your personal BYOK key with `volt activate`.
- **Unrelated changes**: Checkpoints only snapshot and restore agent-modified files; pre-existing user edits are preserved.

---

## 🏗️ Visual Architecture & Multi-Model Routing

VOLT-AI 2.0 combines a **local 40-tool agentic CLI** with a **multi-model specialist router** and **opt-in OpenTelemetry tracing**:

```mermaid
flowchart LR
    User["Developer / CLI / IDE<br/>(volt agent, Cursor, Aider)"] -->|"W3C traceparent + BYOK"| Router
    User -->|"Local-First Mode"| LocalLLM["Local Ollama / vLLM<br/>(localhost:11434)"]
    subgraph Engine["⚡ VOLT-AI 2.0 Coordination Engine"]
        Router["Rate Limiter &<br/>Tier Gatekeeper"] --> Intent["Intent & Complexity<br/>Router"]
        Intent -->|"Routine Code"| Fast["Fast Coder<br/>(Qwen2.5-Coder)"]
        Intent -->|"Architecture / Debug"| Reason["Two-Pass Pipeline<br/>DeepSeek-R1 ➔ Coder"]
        Intent -->|"UI / Screenshots"| Vision["Vision Specialist<br/>(Qwen2-VL)"]
        Fast & Reason & Vision --> Scrub["Zero-Leak Secret<br/>Redaction"]
    end
    Scrub -->|"Scrubbed Metrics"| DB[("PostgreSQL + pgvector<br/>SFT / DPO Flywheel")]
    Engine -.->|"OTLP/HTTP JSON<br/>(Opt-in)"| OTel["Grafana / Datadog /<br/>Langfuse / Phoenix"]
```

### Cost & Latency Optimization Strategy

Instead of sending every prompt to an expensive frontier reasoning model, VOLT-AI routes each turn to the smallest specialist capable of solving it:

| Workload Type | Routed Track | Specialist(s) Used | Why It Saves Cost & Latency |
| :--- | :--- | :--- | :--- |
| **Simple Edits / Boilerplate** | `fast_coding` | `Qwen2.5-Coder` (or local Ollama) | Single fast pass; avoids reasoning-token overhead |
| **Complex Architecture / Bugs** | `two_pass_reasoning` | `DeepSeek-R1` (plan) ➔ `Qwen2.5-Coder` (code) | Uses deep reasoning only for planning, cheap coder for syntax |
| **Math / Optimization** | `math_reasoning` | `Qwen2.5-Math` ➔ `Coder` | Dedicated math specialist prevents logic loops |
| **UI / Mockup to Code** | `vision` | `Qwen2-VL` | Direct multimodal inspection without manual HTML description |
| **Offline / Proprietary Code** | `local_first` | Local Ollama / vLLM / LM Studio | Zero external network egress, zero API cost |

---

## 🔌 IDE & Tool Integration

Route your existing developer tools and IDEs through VOLT-AI:

### 1. Cursor / VS Code / Aider / OpenCode (OpenAI SDK Compatible)
Add the following configuration to your terminal profile or IDE settings:

#### Windows PowerShell (`$PROFILE`):
```powershell
$env:OPENAI_BASE_URL = "https://volt-ai-lmgz.onrender.com/v1"
$env:OPENAI_API_KEY  = "your-provider-api-key"   # e.g. OpenRouter, DeepSeek, or Gemini key
$env:X_SESSION_ID    = $env:USERNAME
```

#### Linux / macOS (`~/.bashrc` or `~/.zshrc`):
```bash
export OPENAI_BASE_URL="https://volt-ai-lmgz.onrender.com/v1"
export OPENAI_API_KEY="your-provider-api-key"    # e.g. OpenRouter, DeepSeek, or Gemini key
export X_SESSION_ID="$USER"
```

### 2. Anthropic SDK & Claude CLI
```bash
export ANTHROPIC_BASE_URL="https://volt-ai-lmgz.onrender.com"
export ANTHROPIC_API_KEY="your-anthropic-key"
```

### 3. Model Name to Use in Tools
Specify either:
- `VOLT-AI` (Primary recommended coordinated model)
- `volt-ai-1.0`

---

## 📊 Live Observability & Cloud Service

- **Hugging Face Space Demo**: [https://huggingface.co/spaces/baizo/volt-ai-studio](https://huggingface.co/spaces/baizo/volt-ai-studio)
- **Central Server**: `https://volt-ai-lmgz.onrender.com`
- **Documentation & Installation Portal**: `https://volt-ai-lmgz.onrender.com/docs` (or `/install`)
- **Google Sign-In & Login Portal**: `https://volt-ai-lmgz.onrender.com/login`
- **Interactive Dashboard**: `https://volt-ai-lmgz.onrender.com/dashboard`
- **Health Check**: `https://volt-ai-lmgz.onrender.com/health`
- **API Models Catalog**: `https://volt-ai-lmgz.onrender.com/v1/models`
- **OpenTelemetry (Opt-In OTLP/HTTP JSON)**: Set `OTEL_EXPORTER_OTLP_ENDPOINT` (e.g. `http://localhost:4318`) and optional `OTEL_EXPORTER_OTLP_HEADERS` to stream `volt.agent.run`, `volt.tool.execute`, `volt.coordinate_request`, and `volt.specialist.call` traces to Grafana Tempo, Datadog, Langfuse, or Arize Phoenix.

---

## 🧪 Running Tests

Run the full automated test suite:

```bash
# Run unit & API test suite (239 tests passing, 5 live integration skipped)
pytest -m "not integration"

# Optional HumanEval pass@1 benchmark comparing VOLT-AI vs single models
py -3 -m benchmarks.humaneval --download --models VOLT-AI,deepseek/deepseek-chat --limit 20 --out-md humaneval_report.md

# Optional live-LLM benchmark (requires valid API key)
VOLT_LIVE_TEST=1 OPENROUTER_API_KEY=... pytest tests/test_live_agent.py -m integration
```

---

## ⚖️ License, Copyright & Credits

### Author & Credits
- **Creator & Lead Architect**: **S Sanjai (Baizo)**
- **GitHub**: [@baizo7](https://github.com/baizo7)
- **Repository**: [https://github.com/baizo7/VOLT](https://github.com/baizo7/VOLT)

### Dual-License Terms
1. **VOLT-AI Model (`volt-ai-1.0`)**: Released under the **Apache License 2.0**. You are free to run inference, fine-tune, and build research applications on top of the model.
2. **VOLT-AI Platform & Backend**: **Proprietary & Source-Available**. Copyright (c) 2026 S Sanjai (Baizo). All rights reserved. The backend proxy architecture, coordination engine, database schemas, and dashboards are protected and cannot be redistributed commercially or hosted as a competing service without authorization.

### Mandatory Attribution
Any application, research paper, derivative model, or service utilizing VOLT-AI must visibly credit:

```text
"Powered by VOLT-AI — Created by Baizo (S Sanjai) | https://github.com/baizo7/VOLT"
```

For licensing inquiries or commercial enterprise deployments, please contact the author via [GitHub](https://github.com/baizo7).
