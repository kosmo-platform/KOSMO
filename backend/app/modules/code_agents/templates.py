"""
Code templates for infrastructure files. Forced at write time via Python.

Stack: React 18 + Vite 5 + TailwindCSS v3 + TypeScript 5
(v3 is LLM-friendly — all training data covers it; v4 changed syntax)
"""


def database_template(db_name: str) -> str:
    return (
        f"""
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase

DATABASE_URL = "sqlite+aiosqlite:///./{db_name}.db"
engine = create_async_engine(DATABASE_URL, echo=False)
async_session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


async def get_db():
    async with async_session() as session:
        yield session
""".strip()
        + "\n"
    )


# Vite 5 — no tailwindcss plugin (v3 uses PostCSS), no allowedHosts (Vite 5 doesn't require it)
VITE_CONFIG_TEMPLATE = (
    """
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  server: {
    host: '0.0.0.0',
    proxy: {
      '/api': 'http://127.0.0.1:8000',
    },
  },
})
""".strip()
    + "\n"
)

# TailwindCSS v3 — classic syntax that every LLM knows
INDEX_CSS_TEMPLATE = """@tailwind base;
@tailwind components;
@tailwind utilities;
"""

TAILWIND_CONFIG_TEMPLATE = """/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,ts,jsx,tsx}'],
  theme: {
    extend: {},
  },
  plugins: [],
}
"""

POSTCSS_CONFIG_TEMPLATE = """export default {
  plugins: {
    tailwindcss: {},
    autoprefixer: {},
  },
}
"""
