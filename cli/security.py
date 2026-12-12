"""
VOLT-AI 2.0 Security & Permission Architecture.

Enforces workspace boundaries, symlink/Windows-junction escape prevention,
sensitive file protection, command injection guardrails, secret redaction,
and execution permission modes (read_only, approval, auto_edit, trusted).
"""
import os
import re
import stat
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple


PERMISSION_MODES = ("read_only", "approval", "auto_edit", "trusted")

# Tool permission levels
PERM_READ = "read"
PERM_WRITE = "write"
PERM_DELETE = "delete"
PERM_EXECUTE = "execute"
PERM_GIT_WRITE = "git_write"
PERM_SENSITIVE = "sensitive"

# Sensitive file patterns blocked by default without explicit authorization
SENSITIVE_FILENAMES = {
    ".env",
    ".env.local",
    ".env.production",
    ".env.development",
    ".env.staging",
    ".env.test",
    ".npmrc",
    ".pypirc",
    ".netrc",
    "id_rsa",
    "id_ed25519",
    "id_ecdsa",
    "id_dsa",
    "known_hosts",
    "credentials",
    "credentials.json",
    "secrets.json",
    "service-account.json",
    "token.json",
}

SENSITIVE_EXTENSIONS = {".pem", ".key", ".p12", ".pfx", ".jks", ".keystore"}

SENSITIVE_DIR_PARTS = {".ssh", ".aws", ".gnupg", ".kube"}

ALLOWED_TEMPLATE_ENV_FILES = {".env.example", ".env.template", ".env.sample"}

DANGEROUS_COMMAND_PATTERNS = [
    re.compile(r"(?i)\brm\s+-[a-z]*r[a-z]*f[a-z]*\b"),
    re.compile(r"(?i)\brm\s+-[a-z]*f[a-z]*r[a-z]*\b"),
    re.compile(r"(?i)\bdel\s+/[sqf]"),
    re.compile(r"(?i)\brmdir\s+/[sq]"),
    re.compile(r"(?i)\bremove-item\b.*-recurse.*-force"),
    re.compile(r"(?i)\bformat\s+[a-z]:"),
    re.compile(r"(?i)\bmkfs\b"),
    re.compile(r"(?i)\bdd\s+if="),
    re.compile(r"(?i)(?:curl|wget|irm|iwr)\b.*\|\s*(?:sh|bash|zsh|pwsh|powershell|iex)\b"),
    re.compile(r"(?i)\b(?:invoke-expression|iex)\b"),
    re.compile(r"(?i)\bshutdown\b|\breboot\b"),
    re.compile(r"(?i)\bgit\s+push\s+.*--force\b"),
    re.compile(r"(?i)\bgit\s+reset\s+--hard\b"),
]

# Secret redaction patterns aligned with app/security.py
SECRET_PATTERNS = [
    re.compile(r"sk-ant-[A-Za-z0-9_\-]{20,}"),
    re.compile(r"sk-or-[A-Za-z0-9_\-]{20,}"),
    re.compile(r"sk-[A-Za-z0-9_\-]{16,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]{30,}"),
    re.compile(r"(?i)bearer\s+[A-Za-z0-9._\-]{16,}"),
    re.compile(r"eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}"),
    re.compile(r"(?i)(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis|amqp):\/\/[^\s:@'\"]+:[^\s@'\"]+@[^\s'\"/]+[^\s'\"]*"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S),
    re.compile(r"(?i)((?:api[_-]?key|secret|token|password|auth_token|client_secret)\s*[=:]\s*)['\"]?[^\s'\"]{8,}['\"]?"),
    re.compile(r"AIza[0-9A-Za-z\-_]{35}"),
    re.compile(r"hf_[A-Za-z0-9]{20,}"),
    re.compile(r"(?i)((?:aws_secret_access_key|aws_secret_key|secret_key|secret_access_key)\s*[=:]\s*)['\"]?[A-Za-z0-9/+=]{40}['\"]?"),
]


class SecurityViolationError(PermissionError):
    """Raised when an operation violates workspace or security boundaries."""


def scrub_secrets(text: Optional[str]) -> Optional[str]:
    """Redact credentials and API keys from text before storage or remote transmission."""
    if not isinstance(text, str):
        return text
    out = text
    for pattern in SECRET_PATTERNS:
        out = pattern.sub(lambda m: (m.group(1) if m.lastindex else "") + "[REDACTED]", out)
    return out


def scrub_data(obj: Any) -> Any:
    """Recursively redact secrets inside nested JSON-like data structures."""
    if isinstance(obj, str):
        return scrub_secrets(obj)
    if isinstance(obj, list):
        return [scrub_data(x) for x in obj]
    if isinstance(obj, dict):
        return {k: scrub_data(v) for k, v in obj.items()}
    return obj


def _is_reparse_or_symlink(path: Path) -> bool:
    """Detect symlinks and Windows NTFS junctions/reparse points."""
    try:
        if path.is_symlink():
            return True
        st = os.lstat(path)
        if stat.S_ISLNK(st.st_mode):
            return True
        if sys.platform == "win32":
            attrs = getattr(st, "st_file_attributes", 0)
            file_attribute_reparse_point = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x0400)
            if attrs & file_attribute_reparse_point:
                return True
    except OSError:
        return False
    return False


def resolve_safe_path(workspace_root: Path, target_path: str) -> Path:
    """
    Resolve a user/model-provided path strictly inside workspace_root.
    Blocks directory traversal ('..'), symlink escapes, and Windows NTFS junctions
    that resolve outside the authorized workspace.
    """
    if not target_path or not isinstance(target_path, str):
        raise SecurityViolationError("Empty or invalid file path.")

    if "\x00" in target_path:
        raise SecurityViolationError("Null byte detected in path.")

    root_real = Path(os.path.realpath(workspace_root))
    raw = Path(target_path)
    candidate = raw if raw.is_absolute() else (root_real / raw)

    # Check every existing ancestor along the path for symlinks/junctions escaping workspace
    probe = candidate
    for part_path in [probe] + list(probe.parents):
        if part_path == root_real:
            break
        if part_path.exists() and _is_reparse_or_symlink(part_path):
            resolved_link = Path(os.path.realpath(part_path))
            try:
                resolved_link.relative_to(root_real)
            except ValueError as exc:
                raise SecurityViolationError(
                    f"Blocked symlink/junction escape outside workspace: '{target_path}' -> '{resolved_link}'"
                ) from exc

    resolved = Path(os.path.realpath(candidate))
    try:
        resolved.relative_to(root_real)
    except ValueError as exc:
        raise SecurityViolationError(
            f"Access denied: path '{target_path}' resolves outside workspace '{root_real}'."
        ) from exc

    return resolved


def is_sensitive_path(path: Path) -> bool:
    """Return True if path points to a credential, key, or sensitive environment file."""
    name_lower = path.name.lower()
    if name_lower in ALLOWED_TEMPLATE_ENV_FILES:
        return False
    if name_lower in SENSITIVE_FILENAMES or name_lower.startswith(".env."):
        return True
    if path.suffix.lower() in SENSITIVE_EXTENSIONS:
        return True
    parts_lower = {p.lower() for p in path.parts}
    if parts_lower & SENSITIVE_DIR_PARTS:
        return True
    return False


def is_dangerous_command(command: str) -> Tuple[bool, Optional[str]]:
    """Check whether a shell command matches high-risk/destructive patterns."""
    if not command:
        return False, None
    for pat in DANGEROUS_COMMAND_PATTERNS:
        m = pat.search(command)
        if m:
            return True, f"Matches high-risk command pattern: '{m.group(0)}'"
    return False, None


def wrap_untrusted_content(source: str, content: str) -> str:
    """
    Frame external/repository/command content as untrusted data so model instructions
    cannot be hijacked by prompt injection inside files or stdout.
    """
    clean = scrub_secrets(content) or ""
    return (
        f"<untrusted_data source=\"{source}\">\n"
        f"{clean}\n"
        f"</untrusted_data>"
    )


@dataclass
class ApprovalRecord:
    tool_name: str
    permission_level: str
    summary: str
    approved: bool
    mode: str


@dataclass
class SecurityPolicy:
    """Runtime permission policy and approval gate for VOLT-AI 2.0."""

    workspace_root: Path
    mode: str = "approval"
    allow_sensitive: bool = False
    approval_callback: Optional[Callable[[str, str, Dict[str, Any]], bool]] = None
    audit_log: List[ApprovalRecord] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.workspace_root = Path(os.path.realpath(self.workspace_root))
        if self.mode not in PERMISSION_MODES:
            raise ValueError(f"Invalid permission mode '{self.mode}'. Must be one of {PERMISSION_MODES}")

    def set_mode(self, mode: str) -> None:
        if mode not in PERMISSION_MODES:
            raise ValueError(f"Invalid permission mode '{mode}'. Must be one of {PERMISSION_MODES}")
        self.mode = mode

    def validate_path(self, target_path: str, for_write: bool = False) -> Path:
        """Resolve path inside workspace and enforce sensitive file protections."""
        resolved = resolve_safe_path(self.workspace_root, target_path)
        if is_sensitive_path(resolved) and not self.allow_sensitive:
            action = "modify" if for_write else "read"
            raise SecurityViolationError(
                f"Blocked attempt to {action} sensitive file '{resolved.name}'. "
                "Sensitive credentials and .env files are protected by default."
            )
        return resolved

    def check_permission(
        self,
        tool_name: str,
        permission_level: str,
        summary: str,
        args: Optional[Dict[str, Any]] = None,
    ) -> Tuple[bool, str]:
        """
        Evaluate whether a tool invocation is permitted under the active mode.
        Returns (allowed, reason).
        """
        args = args or {}

        # Read-only mode strictly blocks all mutations and command execution
        if self.mode == "read_only":
            if permission_level != PERM_READ:
                self.audit_log.append(ApprovalRecord(tool_name, permission_level, summary, False, self.mode))
                return False, f"Blocked '{tool_name}': workspace is in read_only mode."
            return True, "Allowed in read_only mode."

        # Read operations in workspace are allowed in all modes
        if permission_level == PERM_READ:
            return True, "Read operation permitted."

        # Dangerous command check applies in every mode (even trusted!)
        if permission_level == PERM_EXECUTE:
            cmd = str(args.get("command", ""))
            dangerous, reason = is_dangerous_command(cmd)
            if dangerous:
                if self.approval_callback:
                    approved = bool(self.approval_callback(tool_name, f"[HIGH RISK] {summary} ({reason})", args))
                    self.audit_log.append(ApprovalRecord(tool_name, PERM_EXECUTE, summary, approved, self.mode))
                    return approved, "Approved high-risk command." if approved else f"Denied high-risk command: {reason}"
                self.audit_log.append(ApprovalRecord(tool_name, PERM_EXECUTE, summary, False, self.mode))
                return False, f"Blocked dangerous command without explicit approval: {reason}"

        # Trusted mode permits non-dangerous workspace write/execute/git_write
        if self.mode == "trusted":
            if permission_level == PERM_DELETE:
                if self.approval_callback:
                    approved = bool(self.approval_callback(tool_name, summary, args))
                    self.audit_log.append(ApprovalRecord(tool_name, permission_level, summary, approved, self.mode))
                    return approved, "User approved." if approved else "User denied deletion."
                self.audit_log.append(ApprovalRecord(tool_name, permission_level, summary, False, self.mode))
                return False, f"Explicit approval required for '{tool_name}' ({permission_level})."
            self.audit_log.append(ApprovalRecord(tool_name, permission_level, summary, True, self.mode))
            return True, "Permitted in trusted mode."

        # Auto-edit mode permits file writes/edits automatically, asks for execute/delete/git_write
        if self.mode == "auto_edit" and permission_level == PERM_WRITE:
            self.audit_log.append(ApprovalRecord(tool_name, permission_level, summary, True, self.mode))
            return True, "Permitted in auto_edit mode."

        # Default 'approval' mode (or execute/delete/git_write in auto_edit): prompt user
        if self.approval_callback:
            approved = bool(self.approval_callback(tool_name, summary, args))
            self.audit_log.append(ApprovalRecord(tool_name, permission_level, summary, approved, self.mode))
            return approved, "Approved by user." if approved else "Denied by user."

        self.audit_log.append(ApprovalRecord(tool_name, permission_level, summary, False, self.mode))
        return False, f"Approval required for '{tool_name}' ({permission_level}) in '{self.mode}' mode."
