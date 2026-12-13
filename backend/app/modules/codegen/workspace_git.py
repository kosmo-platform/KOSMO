"""Operaciones locales sobre el workspace de codegen: huellas, Git checkpoints y limpieza."""
from __future__ import annotations

import contextlib
import hashlib
import os
import re
import shutil
import subprocess
from pathlib import Path

from app.core.config import settings
from app.core.git_security import build_sanitized_git_environment, sanitize_git_workspace
from app.modules.codegen.schemas import CodegenTask


def workspace_subtree_fingerprint(
    workspace: Path,
    rel_roots: tuple[str, ...],
    *,
    top_files: tuple[str, ...] = (),
    ignore_migrations_after: set[str] | None = None,
) -> str:
    """Huella SHA-256 de un subconjunto de rutas (excluye `.kosmo/`, cachés y borradores Alembic)."""
    skip_dirs = {
        ".git", ".kosmo", ".venv", "node_modules", "dist", "build",
        "__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache",
    }
    file_hash_entries: list[tuple[str, bytes]] = []
    for rel_root in rel_roots:
        subtree_root_dir = workspace / rel_root
        if not subtree_root_dir.exists():
            continue
        for walk_root, dirs, files in os.walk(subtree_root_dir):
            dirs[:] = sorted(dir_name for dir_name in dirs if dir_name not in skip_dirs)
            for fname in sorted(files):
                fpath = Path(walk_root) / fname
                if fpath.is_symlink():
                    continue
                relative_path = fpath.relative_to(workspace).as_posix()
                if (
                    ignore_migrations_after is not None
                    and relative_path.startswith("src/backend/migrations/versions/")
                    and fname.endswith(".py")
                    and fname not in ignore_migrations_after
                ):
                    continue
                with contextlib.suppress(OSError):
                    file_hash_entries.append((relative_path, fpath.read_bytes()))
    for top_name in top_files:
        top_file = workspace / top_name
        if top_file.is_file() and not top_file.is_symlink():
            with contextlib.suppress(OSError):
                file_hash_entries.append((top_name, top_file.read_bytes()))
    digest = hashlib.sha256()
    for relative_path, file_sha256_bytes in sorted(file_hash_entries, key=lambda item: item[0]):
        digest.update(relative_path.encode("utf-8"))
        digest.update(b"\0")
        digest.update(hashlib.sha256(file_sha256_bytes).digest())
        digest.update(b"\0")
    return digest.hexdigest()


def workspace_backend_fingerprint(
    workspace: Path,
    *,
    ignore_migrations_after: set[str] | None = None,
) -> str:
    """Huella SHA-256 de código fuente backend + configuración de despliegue."""
    return workspace_subtree_fingerprint(
        workspace,
        ("src/backend",),
        top_files=("Dockerfile", "render.yaml"),
        ignore_migrations_after=ignore_migrations_after,
    )


def workspace_non_e2e_fingerprint(
    workspace: Path,
    *,
    ignore_migrations_after: set[str] | None = None,
) -> str:
    """Huella SHA-256 de archivos fuente/build (excluye `.kosmo/`, cachés y borradores Alembic)."""
    return workspace_subtree_fingerprint(
        workspace,
        ("src",),
        top_files=("Dockerfile", "render.yaml"),
        ignore_migrations_after=ignore_migrations_after,
    )


def baseline_migration_files(workspace: Path) -> set[str]:
    """Lista las migraciones Alembic existentes al inicio de la pasada."""
    versions = workspace / "src" / "backend" / "migrations" / "versions"
    if not versions.exists():
        return set()
    return {migration_file.name for migration_file in versions.glob("*.py")}


def remove_draft_migrations(workspace: Path, baseline: set[str]) -> None:
    """Elimina migraciones borrador generadas fuera de la línea base."""
    versions = workspace / "src" / "backend" / "migrations" / "versions"
    if not versions.exists():
        return
    for path in versions.glob("*.py"):
        if path.name not in baseline:
            with contextlib.suppress(OSError):
                path.unlink(missing_ok=True)


def git_head_sha(workspace: Path) -> str | None:
    """Devuelve el SHA del commit HEAD actual si existe un repositorio Git."""
    if not (workspace / ".git").exists():
        return None
    try:
        sanitize_git_workspace(workspace)
        git_result = subprocess.run(
            ["git", "rev-parse", "--verify", "HEAD"],
            cwd=str(workspace),
            env=git_safe_env(),
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        return git_result.stdout.strip() if git_result.returncode == 0 and git_result.stdout.strip() else None
    except Exception:
        return None


def git_safe_env() -> dict[str, str]:
    """Entorno Git sanitizado (sin secretos del backend) con `safe.directory=*`."""
    env = build_sanitized_git_environment()
    env["GIT_CONFIG_COUNT"] = "1"
    env["GIT_CONFIG_KEY_0"] = "safe.directory"
    env["GIT_CONFIG_VALUE_0"] = "*"
    return env


def create_git_checkpoint(workspace: Path, spec_id: str | None) -> str | None:
    """Crea un commit efímero en `refs/kosmo/wip-*` (sin mover HEAD) para salvar Pasada 0."""
    if not (workspace / ".git").exists():
        return None
    env = git_safe_env()
    try:
        sanitize_git_workspace(workspace)
        # Usa un índice temporal para capturar archivos tracked + untracked bajo src/ sin ensuciar HEAD.
        tmp_index = workspace / ".kosmo" / ".wip-index"
        tmp_index.parent.mkdir(parents=True, exist_ok=True)
        idx_env = {**env, "GIT_INDEX_FILE": str(tmp_index)}
        with contextlib.suppress(OSError):
            tmp_index.unlink(missing_ok=True)
        head_tree = subprocess.run(
            ["git", "read-tree", "HEAD"],
            cwd=str(workspace),
            env=idx_env,
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        if head_tree.returncode != 0:
            return None
        subprocess.run(
            ["git", "add", "-A", "src"],
            cwd=str(workspace),
            env=idx_env,
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        tree_res = subprocess.run(
            ["git", "write-tree"],
            cwd=str(workspace),
            env=idx_env,
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        with contextlib.suppress(OSError):
            tmp_index.unlink(missing_ok=True)
        tree_sha = tree_res.stdout.strip()
        if tree_res.returncode != 0 or not tree_sha:
            return None
        commit_res = subprocess.run(
            ["git", "commit-tree", tree_sha, "-p", "HEAD", "-m", f"kosmo-wip:{spec_id or 'spec'}"],
            cwd=str(workspace),
            env={
                **env,
                "GIT_AUTHOR_NAME": "KOSMO",
                "GIT_AUTHOR_EMAIL": "kosmo@kosmo.local",
                "GIT_COMMITTER_NAME": "KOSMO",
                "GIT_COMMITTER_EMAIL": "kosmo@kosmo.local",
            },
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        checkpoint_sha = commit_res.stdout.strip()
        if commit_res.returncode != 0 or not checkpoint_sha:
            return None
        ref_suffix = re.sub(r"[^a-zA-Z0-9._-]+", "-", str(spec_id or "default"))
        subprocess.run(
            ["git", "update-ref", f"refs/kosmo/wip-{ref_suffix}", checkpoint_sha],
            cwd=str(workspace),
            env=env,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        return checkpoint_sha
    except Exception:
        return None


def restore_git_checkpoint(workspace: Path, checkpoint_sha: str) -> bool:
    """Restaura los archivos de `src/` desde un checkpoint WIP sin mover HEAD."""
    if not checkpoint_sha or not (workspace / ".git").exists():
        return False
    env = git_safe_env()
    try:
        sanitize_git_workspace(workspace)
        git_result = subprocess.run(
            ["git", "checkout", checkpoint_sha, "--", "src"],
            cwd=str(workspace),
            env=env,
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        subprocess.run(
            ["git", "reset", "HEAD", "--", "src"],
            cwd=str(workspace),
            env=env,
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        return git_result.returncode == 0
    except Exception:
        return False


def restore_git_baseline(workspace: Path, head_sha: str) -> None:
    """Revierte el workspace al commit base `head_sha` eliminando restos no versionados."""
    if not head_sha or not (workspace / ".git").exists():
        return
    env = git_safe_env()
    with contextlib.suppress(Exception):
        sanitize_git_workspace(workspace)
        subprocess.run(
            ["git", "reset", "--hard", head_sha],
            cwd=str(workspace),
            env=env,
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        subprocess.run(
            ["git", "clean", "-fd", "-e", ".kosmo"],
            cwd=str(workspace),
            env=env,
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        # `git clean -fd` (sin `-x`) deja archivos ignorados como `__pycache__/*.pyc`,
        # dejando carpetas fantasma de módulos fallidos (ej. `compras_y_abastecimiento/`).
        src_dir = workspace / "src"
        if src_dir.exists():
            for pycache in list(src_dir.rglob("__pycache__")):
                if pycache.is_dir() and not pycache.is_symlink():
                    shutil.rmtree(pycache, ignore_errors=True)
            for root, dirs, files in os.walk(src_dir, topdown=False):
                root_path = Path(root)
                if root_path == src_dir or root_path.is_symlink():
                    continue
                if not dirs and not files:
                    with contextlib.suppress(OSError):
                        root_path.rmdir()


def clean_first_spec_workspace(workspace: Path) -> None:
    """Limpia artefactos de intentos previos cuando aún no hay ninguna spec aprobada."""
    if not workspace.exists():
        return
    for entry in list(workspace.iterdir()):
        if entry.name == ".git":
            continue
        with contextlib.suppress(OSError):
            if entry.is_symlink() or entry.is_file():
                entry.unlink(missing_ok=True)
            elif entry.is_dir():
                shutil.rmtree(entry, ignore_errors=True)


def cleanup_ephemeral_artifacts(workspace: Path) -> None:
    """Elimina entornos y builds efímeros para no consumir disco.

    El código fuente se conserva (o se elimina según ``retention``); lo que
    nunca debe persistir son ``.venv``, ``node_modules``, ``dist`` ni caches
    de herramientas. En la siguiente generación se recrean desde el código
    clonado de GitHub.
    """
    for ephemeral_rel_path in (
        "src/backend/.venv",
        "src/frontend/node_modules",
        "src/frontend/dist",
        "dist",
        "build",
        ".venv",
        ".pytest_cache",
        ".ruff_cache",
        ".mypy_cache",
        ".kosmo/.bun-cache",
        ".kosmo/opencode-home",
        "src/backend/.pytest_cache",
        "src/backend/.ruff_cache",
        "src/backend/.mypy_cache",
    ):
        target = workspace / ephemeral_rel_path
        if target.is_symlink():
            with contextlib.suppress(OSError):
                target.unlink(missing_ok=True)
        elif target.is_dir():
            shutil.rmtree(target, ignore_errors=True)
        elif target.is_file():
            with contextlib.suppress(OSError):
                target.unlink(missing_ok=True)
    for db_dir in (workspace, workspace / "src" / "backend"):
        if not db_dir.is_dir():
            continue
        for pattern in ("*.db", "*.db-wal", "*.db-shm", "*.sqlite", "*.sqlite3"):
            for db_file in db_dir.glob(pattern):
                if db_file.is_file():
                    with contextlib.suppress(OSError):
                        db_file.unlink(missing_ok=True)


def commit_message(task: CodegenTask) -> str:
    """Mensaje del commit desde la plantilla del sistema (CODEGEN_COMMIT_MESSAGE_TEMPLATE)."""
    name = task.spec_name or "scaffold"
    try:
        return settings.codegen_commit_message_template.format(spec_name=name, spec_id=task.spec_id or "")
    except (KeyError, ValueError):
        prefix = "chore" if not task.spec_id else "feat"
        return f"{prefix}({name}): generación de código — spec {task.spec_id}"
