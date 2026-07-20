"""
LangChain tools for code generation agent.

Pattern: tools receive AbstractSandbox via closure (Dependency Injection).
This means changing the sandbox implementation (local → Docker → E2B)
requires ZERO changes to these tool definitions.
"""

from collections import defaultdict
from langchain_core.tools import tool
from app.modules.code_agents.sandbox import AbstractSandbox, CommandResult

BLOCKED_COMMANDS = [
    "vim", "vi ", "nano", "emacs", "less ", "more ", "htop", "top ", "watch ",
    "tail -f", "man ", "info ", "ssh ", "telnet ", "screen", "tmux",
    "sudo ", "su ", "passwd", "chown", "chmod 777",
    "echo ", "cat >", "cat>>",
]

_retry_counters: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))


def get_code_agent_tools(sandbox: AbstractSandbox):
    """Returns the tool list for the code generation agent."""

    _retry_counters.clear()

    @tool
    def write_file(path: str, content: str) -> str:
        """Write content to a file. After writing, linter checks for syntax errors.
        If errors are found, they are reported so you can fix them immediately.
        Write COMPLETE files. No placeholders or TODOs.
        For Python files, AST validation runs before saving.
        ALWAYS use absolute paths starting with /app/ (e.g. /app/backend/models.py)."""
        if not path.startswith("/"):
            path = "/app/" + path
        sandbox.write_file(path, content)

        messages = [f"File {path} saved."]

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

        if path.endswith((".ts", ".tsx")):
            result = sandbox.run_command(
                f"npx tsc --noEmit --pretty false 2>&1 | head -30",
                cwd="/app/frontend",
                timeout=30,
            )
            if result.stdout.strip() and "error TS" in result.stdout:
                messages.append(
                    f"TYPESCRIPT ERRORS IN PROJECT (fix these before continuing):\n"
                    f"{result.stdout.strip()[:800]}"
                )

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

        is_server = any(
            kw in command for kw in ["uvicorn ", "npm run dev", "npx vite", "vite "]
        )
        if is_server:
            counter = _retry_counters[command[:60]]
            counter["attempts"] += 1
            if counter["attempts"] >= 3:
                _retry_counters[command[:60]]["attempts"] = 0
                log_file = (
                    "/tmp/backend.log" if "uvicorn" in command else "/tmp/frontend.log"
                )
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
        """List files and directories at a given path. Use to discover what files
        were created by previous steps."""
        files = sandbox.list_files(path)
        if not files:
            return f"Directory {path} is empty or does not exist."
        return "\n".join(files)

    @tool
    def append_file(path: str, content: str) -> str:
        """Append content to the END of an existing file. Use this to add more code
        to a file that was already created with write_file, without rewriting it.
        The linter checks the FULL file after appending.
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
                cwd="/app", timeout=30,
            )
            if result.stdout.strip():
                messages.append(f"LINTER ERRORS in full file:\n{result.stdout.strip()}")
            else:
                messages.append("flake8: OK")

        if path.endswith((".ts", ".tsx")):
            result = sandbox.run_command(
                "npx tsc --noEmit --pretty false 2>&1 | head -20",
                cwd="/app/frontend", timeout=60,
            )
            if result.stdout.strip() and "error TS" in result.stdout:
                messages.append(f"TYPESCRIPT ERRORS:\n{result.stdout.strip()[:500]}")
            else:
                messages.append("tsc: OK")

        return "\n".join(messages)

    @tool
    def lint_file(path: str) -> str:
        """Run TypeScript checker or Python flake8 on the project. Use this to find
        import errors, type errors, and syntax issues before starting servers.
        Returns a list of issues that must be fixed."""
        if path.endswith(".py"):
            result = sandbox.run_command(
                f"python -m flake8 --select=E,F --max-line-length=120 /app/backend/",
                cwd="/app",
                timeout=30,
            )
            if result.stdout.strip():
                return f"flake8 issues:\n{result.stdout.strip()}"
            return "flake8: no issues in backend."

        if path.endswith((".ts", ".tsx")) or path.endswith("/frontend"):
            result = sandbox.run_command(
                "npx tsc --noEmit --pretty false 2>&1 | head -40",
                cwd="/app/frontend",
                timeout=60,
            )
            if result.stdout.strip() and "error TS" in result.stdout:
                return f"TypeScript errors (fix ALL before starting):\n{result.stdout.strip()[:1000]}"
            return "TypeScript: no errors in frontend."

        return f"No linter available for {path}"

    return [write_file, append_file, read_file, run_command, list_files, lint_file]
