"""
Unit tests for VOLT-AI 2.0 Local Tool Registry & Tool Implementations.
"""
import subprocess
import sys
from pathlib import Path
import pytest

from cli.security import SecurityPolicy
from cli.tools import ToolContext, create_default_registry


def _ctx(ws: Path, mode: str = "trusted") -> ToolContext:
    return ToolContext(policy=SecurityPolicy(ws, mode=mode))


def test_filesystem_tools_crud_and_patch(tmp_path):
    reg = create_default_registry()
    ctx = _ctx(tmp_path, mode="auto_edit")

    # create_directory & write_file
    assert reg.execute("create_directory", {"path": "src"}, ctx).ok
    w_res = reg.execute("write_file", {"path": "src/app.py", "content": "def add(a, b):\n    return a + b\n"}, ctx)
    assert w_res.ok

    # read_file & read_multiple_files
    r_res = reg.execute("read_file", {"path": "src/app.py"}, ctx)
    assert r_res.ok and "return a + b" in r_res.output

    rm_res = reg.execute("read_multiple_files", {"paths": ["src/app.py"]}, ctx)
    assert rm_res.ok and "add(a, b)" in rm_res.output

    # edit_file
    e_res = reg.execute(
        "edit_file",
        {"path": "src/app.py", "target": "return a + b", "replacement": "return int(a) + int(b)"},
        ctx,
    )
    assert e_res.ok
    assert "int(a) + int(b)" in (tmp_path / "src/app.py").read_text(encoding="utf-8")

    # apply_patch
    patch_text = "@@ -1,2 +1,2 @@\n def add(a, b):\n-    return int(a) + int(b)\n+    return float(a) + float(b)\n"
    p_res = reg.execute("apply_patch", {"path": "src/app.py", "patch": patch_text}, ctx)
    assert p_res.ok
    assert "float(a) + float(b)" in (tmp_path / "src/app.py").read_text(encoding="utf-8")

    # list_directory, get_file_info, move_file, delete_file
    assert "app.py" in reg.execute("list_directory", {"path": "src"}, ctx).output
    assert reg.execute("get_file_info", {"path": "src/app.py"}, ctx).ok
    assert reg.execute("move_file", {"source": "src/app.py", "destination": "src/calc.py"}, ctx).ok
    assert (tmp_path / "src/calc.py").exists()

    # delete_file requires approval in auto_edit mode
    assert reg.execute("delete_file", {"path": "src/calc.py"}, ctx).ok is False
    trusted_ctx = _ctx(tmp_path, mode="trusted")
    assert reg.execute("delete_file", {"path": "src/calc.py"}, trusted_ctx).ok is False  # no callback for delete
    del_ctx = ToolContext(policy=SecurityPolicy(tmp_path, mode="trusted", approval_callback=lambda *_: True))
    assert reg.execute("delete_file", {"path": "src/calc.py"}, del_ctx).ok is True


def test_eol_preservation(tmp_path):
    reg = create_default_registry()
    ctx = _ctx(tmp_path, mode="auto_edit")
    f = tmp_path / "win.txt"
    f.write_bytes(b"line1\r\nline2\r\n")

    res = reg.execute("edit_file", {"path": "win.txt", "target": "line2", "replacement": "line2_edited"}, ctx)
    assert res.ok
    assert f.read_bytes() == b"line1\r\nline2_edited\r\n"


def test_search_and_workspace_tools(tmp_path):
    reg = create_default_registry()
    ctx = _ctx(tmp_path, mode="read_only")

    (tmp_path / ".gitignore").write_text("ignored_dir/\n*.log\n", encoding="utf-8")
    (tmp_path / "ignored_dir").mkdir()
    (tmp_path / "ignored_dir/secret.py").write_text("def hidden(): pass\n", encoding="utf-8")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules/pkg.js").write_text("function nope() {}", encoding="utf-8")
    (tmp_path / "requirements.txt").write_text("fastapi>=0.110\npytest\n", encoding="utf-8")
    (tmp_path / "main.py").write_text("def compute_total(x):\n    return x * 2\n", encoding="utf-8")

    # find_files & glob_search respect ignores
    ff = reg.execute("find_files", {"pattern": "*.py"}, ctx)
    assert "main.py" in ff.output
    assert "ignored_dir" not in ff.output

    gs = reg.execute("glob_search", {"pattern": "*.py"}, ctx)
    assert "main.py" in gs.output

    # grep_search, search_code, find_symbol, find_references
    assert "compute_total" in reg.execute("grep_search", {"query": "compute_total"}, ctx).output
    assert "compute_total" in reg.execute("search_code", {"query": "compute_total"}, ctx).output
    assert "[def] compute_total" in reg.execute("find_symbol", {"symbol": "compute_total"}, ctx).output
    assert "main.py:1:" in reg.execute("find_references", {"symbol": "compute_total"}, ctx).output

    # workspace tools
    assert reg.execute("get_workspace", {}, ctx).ok
    assert "main.py" in reg.execute("get_project_structure", {}, ctx).output
    assert "Python" in reg.execute("detect_languages", {}, ctx).output
    fw = reg.execute("detect_frameworks", {}, ctx).output
    assert "FastAPI" in fw and "pytest" in fw
    assert "fastapi" in reg.execute("inspect_dependencies", {}, ctx).output
    assert "requirements.txt" in reg.execute("read_project_configuration", {}, ctx).output


def test_terminal_tools_and_timeout(tmp_path):
    reg = create_default_registry()
    ctx = _ctx(tmp_path, mode="trusted")

    res = reg.execute("execute_command", {"command": f'"{sys.executable}" -c "print(42)"'}, ctx)
    assert res.ok
    assert "42" in res.output
    cmd_id = res.metadata["cmd_id"]

    out_res = reg.execute("get_command_output", {"cmd_id": cmd_id}, ctx)
    assert out_res.ok and "42" in out_res.output

    # Timeout check
    t_res = reg.execute("execute_command", {"command": f'"{sys.executable}" -c "import time; time.sleep(3)"', "timeout": 1}, ctx)
    assert t_res.ok is False
    assert "timed out" in (t_res.error or "").lower()


def test_git_tools_and_safe_checkpoint_restore(tmp_path):
    subprocess.run(["git", "init"], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@volt.ai"], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Tester"], cwd=tmp_path, check=True, capture_output=True)

    user_file = tmp_path / "user_notes.txt"
    agent_file = tmp_path / "code.py"
    user_file.write_text("original user note\n", encoding="utf-8")
    agent_file.write_text("x = 1\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=tmp_path, check=True, capture_output=True)

    # Pre-existing unrelated user edit (must be preserved across agent checkpoint & restore!)
    user_file.write_text("unsaved user work\n", encoding="utf-8")

    reg = create_default_registry()
    ctx = _ctx(tmp_path, mode="trusted")
    assert reg.execute("git_status", {}, ctx).ok
    assert reg.execute("git_log", {}, ctx).ok
    assert reg.execute("git_branch", {}, ctx).ok

    cp_res = reg.execute("git_checkpoint", {"label": "before-edit", "files": ["code.py"]}, ctx)
    assert cp_res.ok
    cp_id = cp_res.metadata["checkpoint_id"]

    # Agent edits code.py
    reg.execute("write_file", {"path": "code.py", "content": "x = 999\n"}, ctx)
    assert "x = 999" in reg.execute("git_diff", {}, ctx).output

    # Restore checkpoint -> code.py returns to x = 1, user_notes.txt stays 'unsaved user work'
    rb_res = reg.execute("git_restore_checkpoint", {"checkpoint_id": cp_id}, ctx)
    assert rb_res.ok
    assert agent_file.read_text(encoding="utf-8") == "x = 1\n"
    assert user_file.read_text(encoding="utf-8") == "unsaved user work\n"


def test_task_management_tools(tmp_path):
    reg = create_default_registry()
    ctx = _ctx(tmp_path, mode="read_only")

    c_res = reg.execute("create_task", {"title": "Inspect codebase"}, ctx)
    assert c_res.ok
    tid = c_res.metadata["id"]

    assert reg.execute("update_task", {"task_id": tid, "status": "in_progress"}, ctx).ok
    assert "in_progress" in reg.execute("list_tasks", {}, ctx).output
    assert reg.execute("complete_task", {"task_id": tid, "notes": "Done"}, ctx).ok
    assert "completed" in reg.execute("list_tasks", {}, ctx).output
