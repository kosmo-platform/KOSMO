#!/usr/bin/env python3
"""
KOSMO — Asistente Universal de Preparación Automática Zero-Config.

Detecta la plataforma (Windows, macOS, Linux), genera todos los archivos .env
con claves criptográficas seguras (JWT, Fernet 256 bits, contraseñas de BD)
y verifica/crea la base de datos local automáticamente si PostgreSQL está presente.

Uso:
    python prepare.py          # Prepara todo automáticamente
    python prepare.py --check  # Inspecciona el estado sin modificar nada
    python prepare.py --force  # Regenera sobrescribiendo (crea respaldos .bak)
"""

import argparse
import base64
import os
import platform
import re
import secrets
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path


ROOT_DIR = Path(__file__).resolve().parent


def generate_secure_secrets() -> dict[str, str]:
    """Genera claves criptográficas seguras usando entropía nativa del sistema operativo."""
    return {
        "jwt_secret": secrets.token_hex(32),  # 64 caracteres hex
        "encryption_key": base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("utf-8"),  # Fernet 256 bits
        "postgres_password": secrets.token_hex(16),  # 32 caracteres hex
    }


def validate_generated_content(content: str, filename: str) -> None:
    """Valida que el contenido generado no conserve marcadores vacíos o inseguros."""
    unresolved = re.findall(r"__(?:VERSION|PROJECT|POSTGRES_PASSWORD|JWT_SECRET_KEY|ENCRYPTION_KEY)__", content)
    if unresolved:
        raise ValueError(f"El archivo {filename} contiene marcadores sin sustituir: {', '.join(set(unresolved))}")


def prepare_file(
    source_example: Path,
    target_env: Path,
    replacements: dict[str, str],
    force: bool = False,
    check_only: bool = False,
) -> tuple[str, str]:
    """
    Procesa un archivo de entorno a partir de su plantilla de ejemplo.
    Retorna tupla: (estado, mensaje_descriptivo).
    """
    rel_path = target_env.relative_to(ROOT_DIR)

    if not source_example.exists():
        return "error", f"No se encontró la plantilla de ejemplo requerida: {source_example.name}"

    if target_env.exists() and not force:
        return "exists", f"{rel_path} ya existe (conservado)"

    if check_only:
        return "missing", f"{rel_path} no existe (se creará al ejecutar prepare.py)"

    # Si forzamos sobrescritura y ya existe, creamos un respaldo fechado
    if target_env.exists() and force:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        bak_path = target_env.with_suffix(f".env.{timestamp}.bak")
        shutil.copy2(target_env, bak_path)

    # Leer plantilla y aplicar reemplazos de claves
    content = source_example.read_text(encoding="utf-8")
    for pattern, val in replacements.items():
        content = re.sub(pattern, val, content)

    validate_generated_content(content, target_env.name)

    target_env.parent.mkdir(parents=True, exist_ok=True)
    target_env.write_text(content, encoding="utf-8")

    action = "regenerado (respaldo guardado)" if (target_env.exists() and force) else "creado con claves seguras"
    return "created", f"{rel_path} {action}"


def ensure_local_database(check_only: bool = False) -> None:
    """
    Detecta si PostgreSQL local está disponible e intenta crear la base de datos
    'kosmo_db' de forma transparente en cualquier plataforma.
    Si el usuario usará Docker o no tiene PostgreSQL local, no bloquea el flujo.
    """
    has_createdb = shutil.which("createdb") is not None
    has_psql = shutil.which("psql") is not None

    if not (has_createdb or has_psql):
        print(f"  {'[INFO]':<14} {'Base de Datos':<18} -> PostgreSQL CLI no detectado en el host (gestionado por Docker si usas contenedores)")
        return

    if check_only:
        print(f"  {'[INFO]':<14} {'Base de Datos':<18} -> CLI de PostgreSQL detectado")
        return

    try:
        # Intentar con createdb primero (estándar en Linux / macOS)
        if has_createdb:
            res = subprocess.run(["createdb", "kosmo_db"], capture_output=True, text=True, timeout=5)
            if res.returncode == 0:
                print(f"  {'[OK]':<14} {'Base de Datos':<18} -> Creada base de datos local 'kosmo_db'")
                return
            if "already exists" in res.stderr.lower() or "ya existe" in res.stderr.lower():
                print(f"  {'[OK]':<14} {'Base de Datos':<18} -> 'kosmo_db' ya existe (conservada)")
                return

        # Intentar con psql (estándar universal / Windows)
        if has_psql:
            cmd = ["psql", "-U", "postgres", "-c", "CREATE DATABASE kosmo_db;"]
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
            if res.returncode == 0:
                print(f"  {'[OK]':<14} {'Base de Datos':<18} -> Creada base de datos local 'kosmo_db'")
                return
            if "already exists" in res.stderr.lower() or "ya existe" in res.stderr.lower():
                print(f"  {'[OK]':<14} {'Base de Datos':<18} -> 'kosmo_db' ya existe (conservada)")
                return
    except Exception:
        # Si falla por permisos o servicio apagado, no bloqueamos la preparación
        pass

    print(f"  {'[INFO]':<14} {'Base de Datos':<18} -> PostgreSQL detectado; crea 'kosmo_db' si vas a ejecutar en modo local nativo")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="KOSMO — Asistente de Preparación Zero-Config para Docker y Entorno Local.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Verifica el estado de los archivos de configuración sin modificar nada.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Fuerza la regeneración de los archivos existentes (crea respaldos .bak).",
    )
    args = parser.parse_args()

    os_name = platform.system()
    os_labels = {"Windows": "Windows", "Darwin": "macOS", "Linux": "Linux"}
    detected_label = os_labels.get(os_name, os_name)

    print("\n" + "=" * 65)
    print(f"  KOSMO — Asistente Universal de Preparación (S.O.: {detected_label})")
    print("=" * 65 + "\n")

    secrets_bundle = generate_secure_secrets()

    # 1. Configuración Docker (.env.docker en la raíz)
    docker_example = ROOT_DIR / ".env.docker.example"
    docker_target = ROOT_DIR / ".env.docker"
    docker_replacements = {
        r"POSTGRES_PASSWORD=postgres": f"POSTGRES_PASSWORD={secrets_bundle['postgres_password']}",
        r"postgres:postgres@db:5432/kosmo_db": f"postgres:{secrets_bundle['postgres_password']}@db:5432/kosmo_db",
        r"JWT_SECRET_KEY=kosmo-super-secret-jwt-key-change-in-production-min-32-chars": (
            f"JWT_SECRET_KEY={secrets_bundle['jwt_secret']}"
        ),
        r"ENCRYPTION_KEY=your-generated-fernet-key": f"ENCRYPTION_KEY={secrets_bundle['encryption_key']}",
    }

    # 2. Configuración Backend Local (backend/.env)
    backend_example = ROOT_DIR / "backend" / ".env.example"
    backend_target = ROOT_DIR / "backend" / ".env"
    backend_replacements = {
        r"JWT_SECRET_KEY=kosmo-super-secret-jwt-key-change-in-production-min-32-chars": (
            f"JWT_SECRET_KEY={secrets_bundle['jwt_secret']}"
        ),
        r"ENCRYPTION_KEY=your-generated-fernet-key-here": f"ENCRYPTION_KEY={secrets_bundle['encryption_key']}",
    }

    # 3. Configuración Frontend Local (frontend/.env)
    frontend_example = ROOT_DIR / "frontend" / ".env.example"
    frontend_target = ROOT_DIR / "frontend" / ".env"
    frontend_replacements = {}

    targets = [
        ("Docker (Raíz)", docker_example, docker_target, docker_replacements),
        ("Backend Local", backend_example, backend_target, backend_replacements),
        ("Frontend Local", frontend_example, frontend_target, frontend_replacements),
    ]

    all_ok = True
    for label, src, dst, reps in targets:
        try:
            status, msg = prepare_file(src, dst, reps, force=args.force, check_only=args.check)
            if status in ("created", "exists"):
                icon = "[OK]"
            elif status == "missing":
                icon = "[PENDIENTE]"
                all_ok = False
            else:
                icon = "[ERROR]"
                all_ok = False
            print(f"  {icon:<14} {label:<18} -> {msg}")
        except Exception as exc:
            print(f"  {'[ERROR]':<14} {label:<18} -> {exc}")
            all_ok = False

    # Verificación de base de datos
    ensure_local_database(check_only=args.check)

    print("\n" + "-" * 65)
    if args.check:
        if all_ok:
            print("  Estado: Todo está configurado correctamente.")
        else:
            print("  Estado: Faltan archivos por configurar. Ejecuta: python prepare.py")
    else:
        print("  Configuración completada con éxito.")
        print("\n  Para iniciar KOSMO ahora:")
        print("    * Con Docker:    docker compose --env-file .env.docker up -d --build")
        print("    * En Local:")
        print("        Terminal 1:  cd backend && uvicorn app.main:app --reload")
        print("        Terminal 2:  cd frontend && bun run dev")
    print("=" * 65 + "\n")

    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
