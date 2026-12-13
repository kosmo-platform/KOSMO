"""Hardened Git environment and workspace sanitization for untrusted repositories."""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

GIT_ENV_ALLOWLIST = frozenset(
    {
        "PATH",
        "HOME",
        "USER",
        "LOGNAME",
        "LANG",
        "LC_ALL",
        "LC_CTYPE",
        "TMPDIR",
        "TEMP",
        "TMP",
        "SYSTEMROOT",
        "WINDIR",
        "COMSPEC",
        "PATHEXT",
    }
)


def build_sanitized_git_environment() -> dict[str, str]:
    """Minimal environment for Git: no backend secrets, no global/system config."""
    env = {key: value for key, value in os.environ.items() if key in GIT_ENV_ALLOWLIST}
    env.setdefault("HOME", "/tmp")
    env["GIT_CONFIG_GLOBAL"] = os.devnull
    env["GIT_CONFIG_SYSTEM"] = os.devnull
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    env["GIT_TERMINAL_PROMPT"] = "0"
    return env


def sanitize_git_workspace(cwd: Path) -> None:
    """Remove hooks/config/symlink vectors before backend-side Git operations.

    Generated workspaces are untrusted. Hooks, fsmonitor, include, pushurl,
    url.*.insteadOf, external worktrees and filters can execute code or leak
    credentials in the backend process when Git runs.
    """
    git_dir = cwd / ".git"
    if git_dir.is_symlink() or git_dir.is_file():
        git_dir.unlink()
        return
    if not git_dir.exists() or not git_dir.is_dir():
        return
    for candidate_rel in ("config", "HEAD", "info", "info/attributes", "objects", "refs"):
        candidate = git_dir / candidate_rel
        if candidate.is_symlink():
            if candidate_rel == "config":
                raise ValueError("workspace .git/config must not be a symlink")
            candidate.unlink(missing_ok=True)

    hooks = git_dir / "hooks"
    if hooks.is_symlink():
        hooks.unlink()
    elif hooks.exists():
        shutil.rmtree(hooks, ignore_errors=True)
    hooks.mkdir(parents=True, exist_ok=True)

    quiet_env = build_sanitized_git_environment()
    config_file = git_dir / "config"
    if config_file.is_file():
        listed = subprocess.run(
            ["git", "config", "--file", str(config_file), "--no-includes", "--name-only", "--list"],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            env=quiet_env,
            timeout=30,
        )
        dynamic_keys: list[str] = []
        if listed.returncode == 0 and listed.stdout:
            for line in listed.stdout.splitlines():
                key = line.strip()
                normalized_key = key.lower()
                if (
                    normalized_key.startswith(("include.", "includeif.", "filter.", "url.", "credential."))
                    or normalized_key in {"http.proxy", "http.extraheader", "remote.origin.pushurl"}
                    or (normalized_key.startswith("remote.") and normalized_key.endswith(".pushurl"))
                ):
                    dynamic_keys.append(key)

        unset_keys = [
            "core.hooksPath",
            "core.fsmonitor",
            "core.sshCommand",
            "core.worktree",
            "core.attributesFile",
            "credential.helper",
            "core.pager",
            "core.editor",
            "http.proxy",
            "http.extraHeader",
            "remote.origin.pushurl",
            *dict.fromkeys(dynamic_keys),
        ]
        for key in unset_keys:
            subprocess.run(
                ["git", "config", "--file", str(config_file), "--unset-all", key],
                cwd=str(cwd),
                capture_output=True,
                text=True,
                env=quiet_env,
                timeout=30,
            )
    if config_file.is_file() or (git_dir / "HEAD").is_file():
        for args in (
            ["config", "--file", str(config_file), "--remove-section", "filter"],
            ["config", "--file", str(config_file), "core.fsmonitor", "false"],
            ["config", "--file", str(config_file), "core.hooksPath", str(hooks)],
        ):
            subprocess.run(
                ["git", *args],
                cwd=str(cwd),
                capture_output=True,
                text=True,
                env=quiet_env,
                timeout=30,
            )
