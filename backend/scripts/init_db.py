"""
KOSMO — Inicializador de Base de Datos con SQLAlchemy 2.0 ORM.

Crea todas las tablas, índices y restricciones declaradas en los modelos ORM
(app.db.models) directamente sobre PostgreSQL utilizando `Base.metadata.create_all()`.

Es 100% independiente de Supabase y de los archivos .sql legacy.
Es idempotente: si las tablas ya existen, no las modifica ni las sobreescribe.
"""
from __future__ import annotations

import sys
from pathlib import Path

# Asegurar que el directorio raíz del backend esté en sys.path
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv
load_dotenv(ROOT / ".env")

from sqlalchemy import text
from app.db.base import Base
import app.db.models  # Registra todos los modelos ORM en Base.metadata
from app.db.session import get_sync_engine


def init_db() -> None:
    print("=" * 60)
    print("KOSMO — Inicialización de esquema con SQLAlchemy 2.0 ORM")
    print("=" * 60)

    engine = get_sync_engine()
    tables = list(Base.metadata.tables.keys())
    print(f"Modelos registrados en Base.metadata ({len(tables)} tablas):")
    for t in sorted(tables):
        print(f"  • {t}")

    print("\nAsegurando extensiones de PostgreSQL...")
    with engine.begin() as conn:
        try:
            conn.execute(text("CREATE EXTENSION IF NOT EXISTS pgcrypto;"))
            print("  ✓ Extensión 'pgcrypto' lista.")
        except Exception as exc:
            print(f"  ⚠ Advertencia con pgcrypto (puede que ya exista o requiera permisos): {exc}")

        print("\nEjecutando Base.metadata.create_all()...")
        Base.metadata.create_all(bind=conn)

    print("\n✓ ¡Todas las tablas e índices han sido creados exitosamente en PostgreSQL!")
    print("=" * 60)


if __name__ == "__main__":
    init_db()
