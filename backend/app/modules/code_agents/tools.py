"""
LangChain tools for code generation agent.

Pattern: tools receive AbstractSandbox via closure (Dependency Injection).
This means changing the sandbox implementation (local → Docker → E2B)
requires ZERO changes to these tool definitions.
"""

from collections import defaultdict

from langchain_core.tools import tool

from app.modules.code_agents.sandbox import AbstractSandbox

BLOCKED_COMMANDS = [
    "vim",
    "vi ",
    "nano",
    "emacs",
    "less ",
    "more ",
    "htop",
    "top ",
    "watch ",
    "tail -f",
    "man ",
    "info ",
    "ssh ",
    "telnet ",
    "screen",
    "tmux",
    "sudo ",
    "su ",
    "passwd",
    "chown",
    "chmod 777",
    "echo ",
    "cat >",
    "cat>>",
]

_retry_counters: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))


def get_code_agent_tools(sandbox: AbstractSandbox):
    """Returns the tool list for the code generation agent."""

    _retry_counters.clear()

    @tool
    def write_file(path: str, content: str) -> str:
        """Write content to a file. After writing, linter checks Python files (flake8).
        TypeScript verification runs automatically after ALL generation is complete.
        Write COMPLETE files. No placeholders or TODOs.
        ALWAYS use absolute paths starting with /app/ (e.g. /app/backend/models.py)."""
        if not path.startswith("/"):
            path = "/app/" + path
        sandbox.write_file(path, content)

        saved = sandbox.read_file(path)
        saved_len = len(saved) if saved else 0
        messages = [f"File {path} saved and verified ({saved_len} bytes)."]

        if path.endswith(".py"):
            result = sandbox.run_command(
                f"python -m flake8 --select=E,F --max-line-length=120 {path}",
                cwd="/app",
                timeout=30,
            )
            if result.stdout.strip():
                messages.append(
                    f"LINTER ERRORS IN {path} (fix these before continuing):\n"
                    f"{result.stdout.strip()}"
                )

        return "\n".join(messages)

    @tool
    def edit_file(path: str, old_string: str, new_string: str) -> str:
        """Replace old_string with new_string in a file. Use for TARGETED fixes
        without rewriting the entire file. The old_string must appear EXACTLY once.
        If it appears 0 times -> check trailing newline. If >1 times -> add context.

        Example: edit_file('/app/frontend/src/pages/ProductDetailPage.tsx',
                           'setToggling(null)',
                           'setToggling(false)')"""
        if not path.startswith("/"):
            path = "/app/" + path

        content = sandbox.read_file(path)
        if content is None:
            return f"Error: File {path} does not exist."

        occurrences = content.count(old_string)

        if occurrences == 0:
            if (
                old_string.endswith("\n")
                and len(old_string) > 1
                and content.endswith(old_string.rstrip("\n"))
            ):
                return (
                    "Error: old_string ends with newline but the file does not. "
                    "Remove the trailing \\n from old_string and try again."
                )
            return f"Error: old_string not found in {path}. Check whitespace and line endings."

        if occurrences > 1:
            return (
                f"Error: old_string appears {occurrences} times in {path}. "
                f"Add 1-2 surrounding lines to make the match unique."
            )

        new_content = content.replace(old_string, new_string)
        sandbox.write_file(path, new_content)

        messages = [f"Replaced 1 occurrence in {path}."]

        if path.endswith(".py"):
            result = sandbox.run_command(
                f"python -m flake8 --select=E,F --max-line-length=120 {path}",
                cwd="/app",
                timeout=30,
            )
            if result.stdout.strip():
                messages.append(f"flake8 AFTER edit:\n{result.stdout.strip()}")

        return "\n".join(messages)

    @tool
    def read_file(path: str) -> str:
        """Read the full content of a file. Use this to review previously
        generated code before creating the next file.
        ALWAYS use absolute paths starting with /app/ (e.g. /app/backend/models.py)."""
        if not path.startswith("/"):
            path = "/app/" + path
        content = sandbox.read_file(path)
        if content is None:
            return f"File {path} does not exist."
        return content

    @tool
    def run_command(command: str, cwd: str = "/app", background: bool = False) -> str:
        """Execute a shell command. Use for: npm install, pip install, npx create-vite,
        starting servers (background=True for uvicorn/npm run dev), creating directories.
        Blocked commands: vim, nano, sudo, echo (use write_file instead)."""
        cmd_lower = command.lower().strip()
        for blocked in BLOCKED_COMMANDS:
            if cmd_lower.startswith(blocked) or blocked in cmd_lower:
                return f"BLOCKED: '{blocked}' is not allowed. Use write_file for editing."

        # Guard: block commands that don't see sandbox filesystem
        if any(cmd_lower.startswith(kw) for kw in ["dir ", "ls ", "type ", "cat "]) and (
            "/app/" in command or "\\app\\" in command or "C:\\app\\" in command
        ):
                return (
                    "WARNING: 'dir/ls/type/cat' does NOT access sandbox files. "
                    "Use list_files() or read_file() instead. "
                    "write_file already confirms every save automatically."
                )
        if "pip install" in cmd_lower and "npx" not in cmd_lower:
            return "pip install is handled automatically by the platform. Skip it."

        # Block verify/debug commands that don't work in the sandbox
        if not background and any(kw in cmd_lower for kw in [
            "npm install", "npm run", "npx tsc", "npx vite", "npm build",
            "node -e", "curl ", "tasklist", "netstat",
        ]):
            return (
                "BLOCKED: npm/npx/vite/node/curl commands are not allowed during verification. "
                "Use edit_file, write_file, read_file, or list_files instead. "
                "The platform handles builds, installs, and server checks automatically."
            )

        is_server = any(kw in command for kw in ["uvicorn ", "npm run dev", "npx vite", "vite "])
        if is_server:
            counter = _retry_counters[command[:60]]
            counter["attempts"] += 1
            if counter["attempts"] >= 3:
                _retry_counters[command[:60]]["attempts"] = 0
                log_file = "/tmp/backend.log" if "uvicorn" in command else "/tmp/frontend.log"
                return (
                    f"DOOM LOOP BLOCKED: You tried to start this server 3 times. "
                    f"Do NOT restart it. Instead:\n"
                    f"1. read_file('{log_file}') to see error logs\n"
                    f"2. Fix the errors with write_file\n"
                    f"3. Only then retry with background=True"
                )

        result = sandbox.run_command(command, cwd=cwd, background=background)

        output = f"[CWD: {cwd}]\n"
        if result.stdout:
            output += f"STDOUT:\n{result.stdout}\n"
        if result.stderr:
            output += f"STDERR:\n{result.stderr}\n"
        if not result.stdout and not result.stderr:
            output += (
                "Command executed (no output)."
                if background
                else "Command executed successfully (no output)."
            )
        if result.exit_code != 0 and not background:
            output += f"EXIT CODE: {result.exit_code}\n"
        return output

    @tool
    def list_files(path: str) -> str:
        """List files at a path. Use to VERIFY files were saved after write_file.
        Reads from sandbox directly (NOT host filesystem). Use this instead of
        run_command dir/ls to check file existence.
        Absolute paths starting with /app/ (e.g. /app/frontend/src/components/)."""
        files = sandbox.list_files(path)
        if not files:
            return f"Directory {path} is empty or does not exist."
        return "\n".join(files)

    @tool
    def append_file(path: str, content: str) -> str:
        """Append content to the END of an existing file. Use this to add more code
        to a file that was already created with write_file, without rewriting it.
        Flake8 checks Python files after appending.
        ALWAYS use absolute paths starting with /app/.

        Example workflow:
        1. write_file('/app/backend/routes.py', 'imports... router = APIRouter()')
        2. append_file('/app/backend/routes.py', '@router.post("/products")...')
        3. append_file('/app/backend/routes.py', '@router.post("/categories")...')"""
        if not path.startswith("/"):
            path = "/app/" + path

        existing = sandbox.read_file(path) or ""
        sandbox.write_file(path, existing.rstrip() + "\n" + content)

        messages = [f"Appended to {path}."]

        if path.endswith(".py"):
            result = sandbox.run_command(
                f"python -m flake8 --select=E,F --max-line-length=120 {path}",
                cwd="/app",
                timeout=30,
            )
            if result.stdout.strip():
                messages.append(f"LINTER ERRORS in full file:\n{result.stdout.strip()}")
            else:
                messages.append("flake8: OK")

        return "\n".join(messages)

    @tool
    def lint_file(path: str) -> str:
        """Run flake8 on Python files. TypeScript verification runs automatically
        after ALL generation is complete via the post-generation scan."""
        if path.endswith(".py"):
            result = sandbox.run_command(
                "python -m flake8 --select=E,F --max-line-length=120 /app/backend/",
                cwd="/app",
                timeout=30,
            )
            if result.stdout.strip():
                return f"flake8 issues:\n{result.stdout.strip()}"
            return "flake8: no issues in backend."

        return f"No linter available for {path} (TypeScript verification runs post-generation)"

    @tool
    def search_code(pattern: str, path: str = "/app") -> str:
        """Search for a text pattern across files in the sandbox.
        Returns matching file paths and the lines where the pattern appears.
        Use this in INCREMENTAL MODE to find where to insert new code
        (e.g., search for 'include_router' to find where routers are registered,
        or search for '<Route' to find where routes are defined).

        Example: search_code('include_router', '/app/backend')
        Example: search_code('<Route', '/app/frontend/src')"""
        if not path.startswith("/"):
            path = "/app/" + path
        result = sandbox.run_command(
            f"grep -rn --include='*.py' --include='*.ts' --include='*.tsx' --include='*.js' "
            f"-e '{pattern}' {path} 2>/dev/null || echo 'No matches found'",
            cwd="/app",
            timeout=15,
        )
        output = result.stdout.strip() or "No matches found."
        if len(output) > 3000:
            output = output[:3000] + "\n... (truncated, add --include filter to narrow down)"
        return output

    return [write_file, append_file, edit_file, read_file, run_command, list_files, lint_file, search_code]
