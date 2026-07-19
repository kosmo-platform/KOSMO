"""
CodeGenerationService: orchestrates incremental code generation.

Flow (12 steps):
  Backend: database.py → models.py → schemas.py → routes.py → main.py → install + init DB
  Frontend: scaffolding → api.ts → components → pages → App.tsx → start servers
"""

import asyncio
import json
import re
import sys
from langchain.chat_models import init_chat_model
from langchain.agents import create_agent
from deepagents.middleware.summarization import SummarizationMiddleware
from deepagents.backends.state import StateBackend

from app.modules.api_keys.service import ApiKeysService
from app.modules.projects.service import ProjectService
from app.db.supabase import get_supabase_user_client
from app.modules.code_agents.sandbox import LocalSandbox, AbstractSandbox
from app.modules.code_agents.tools import get_code_agent_tools
from app.modules.code_agents.prompts import SYSTEM_PROMPT
from app.modules.code_agents.templates import (
    DATABASE_TEMPLATE,
    VITE_CONFIG_TEMPLATE,
    INDEX_CSS_TEMPLATE,
    TAILWIND_CONFIG_TEMPLATE,
    POSTCSS_CONFIG_TEMPLATE,
)
from app.modules.code_agents.schemas import CodeGenerationRequest
from app.modules.auth.dependencies import CurrentUser


class CodeAgentService:
    def __init__(self):
        self.api_keys_service = ApiKeysService()
        self.projects_service = ProjectService()

    async def generate_code(
        self,
        access_token: str,
        user_id: str,
        project_id: str,
        request: CodeGenerationRequest,
    ):
        return self._stream_execution(access_token, user_id, project_id, request)

    async def _stream_execution(
        self,
        access_token: str,
        user_id: str,
        project_id: str,
        request: CodeGenerationRequest,
    ):
        try:
            yield self._sse("log", "Initializing code generation environment...")
            await asyncio.sleep(0.1)

            keys = self.api_keys_service.get_keys(access_token, user_id)
            provider = request.provider or "deepseek"
            model_name = request.model or ("deepseek-chat" if provider == "deepseek" else "gpt-4o")
            api_key = keys.get(provider)
            if not api_key:
                raise ValueError(f"No API key configured for {provider}")

            yield self._sse("log", "Creating local sandbox...")
            await asyncio.sleep(0.1)

            sandbox = LocalSandbox()

            # Pick random non-conflicting ports (KOSMO uses 8000 and 5173)
            import random
            backend_port = random.randint(12444, 12999)
            frontend_port = random.randint(13000, 13555)
            proxy_target = f"http://127.0.0.1:{backend_port}"
            yield self._sse("log", f"Using ports: backend={backend_port}, frontend={frontend_port}")
            llm = init_chat_model(
                f"{provider}:{model_name}", api_key=api_key
            )
            # Cheaper LLM for verification steps (no creativity needed)
            verify_model = "deepseek-chat" if provider == "deepseek" else "gpt-4o-mini"
            verify_llm = init_chat_model(
                f"{provider}:{verify_model}", api_key=api_key
            )
            tools = get_code_agent_tools(sandbox)

            agent = create_agent(
                model=llm,
                tools=tools,
                middleware=[
                    SummarizationMiddleware(
                        model=llm,
                        backend=StateBackend(),
                        trigger=("tokens", 100000),
                        keep=("tokens", 10000),
                    ),
                ],
                system_prompt=SYSTEM_PROMPT,
            )

            yield self._sse("log", "Loading requirements and design...")
            await asyncio.sleep(0.1)

            current_user = CurrentUser(
                id=user_id, email=None, access_token=access_token
            )
            project = self.projects_service.get_project(project_id, current_user)

            reqs = ""
            design = ""
            if not request.spec_name:
                yield self._sse("error", "spec_name is required from the frontend")
                return
            spec_name = request.spec_name
            spec_folder = re.sub(r'[^a-z0-9_]', '', spec_name.lower().replace(" ", "_").replace("-", "_"))
            if not spec_folder or spec_folder[0].isdigit():
                spec_folder = "spec_" + spec_folder

            client = get_supabase_user_client(access_token)

            # Read documents
            docs_res = (
                client.table("documents")
                .select("doc_key, content")
                .eq("project_id", project_id)
                .eq("spec_id", request.spec_id)
                .execute()
            )
            if docs_res and docs_res.data:
                for d in docs_res.data:
                    if d["doc_key"] == "requirements":
                        reqs = d["content"]
                    elif d["doc_key"] == "design":
                        design = d["content"]
                    sandbox.write_file(f"/app/docs/{d['doc_key']}.md", d["content"])

            # Create spec folder inside backend
            sandbox.run_command(f"mkdir -p /app/backend/{spec_folder}", cwd="/app")
            sandbox.write_file(f"/app/backend/{spec_folder}/__init__.py", "")
            spec_path = f"/app/backend/{spec_folder}"

            sandbox.write_file("/app/docs/tech_stack.md", "Frontend: React Vite TS Tailwind. Backend: FastAPI. DB: SQLite.")

            # ═══════════════════════════════════════════════════════
            # FASE 1: BACKEND
            # ═══════════════════════════════════════════════════════
            yield self._sse("log", "--- PHASE 1: BACKEND ---")
            await asyncio.sleep(0.1)

            # PASO 1: database.py (template — in backend root, shared across specs)
            yield self._sse("log", "Step 1/6: Creating database.py...")
            await asyncio.sleep(0.1)
            async for sse in self._run_step(agent, (
                f"Write /app/backend/database.py with EXACTLY this content:\n"
                f"{DATABASE_TEMPLATE}\n"
                f"Do NOT modify it. Copy it exactly."
            ), recursion_limit=20):
                yield sse

            db_content = sandbox.read_file("/app/backend/database.py") or ""

            # PASO 2: models.py (inside spec folder)

            yield self._sse("log", f"Step 2/6: Creating models.py for spec '{spec_name}'...")
            await asyncio.sleep(0.1)
            models_context = (
                f"Write {spec_path}/models.py with ONLY SQLAlchemy ORM models for spec '{spec_name}'.\n"
                f"NO methods, NO business logic. ONLY Column definitions and relationships.\n\n"
                f"Requirements:\n{reqs}\n\nDesign:\n{design}\n\n"
            )
            if db_content:
                models_context += f"database.py (import Base from here):\n{db_content}\n\n"
            models_context += (
                f"Instructions:\n"
                f"- from database import Base (absolute import from /app/backend/database.py)\n"
                f"- from sqlalchemy import Column, Integer, String, Float, Boolean, DateTime, ForeignKey, relationship\n"
                f"- from datetime import datetime\n"
                f"- Each class inherits from Base\n"
                f"- Include __tablename__ for each class\n"
                f"- created_at = Column(DateTime, default=datetime.utcnow)\n"
                f"- updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)\n"
                f"- Write ONLY model classes. NO methods. NO routes. NO FastAPI.\n"
                f"Write EXACTLY to {spec_path}/models.py"
            )
            async for sse in self._run_step(agent, models_context):
                yield sse

            models_content = sandbox.read_file(f"{spec_path}/models.py") or ""

            # PASO 3: schemas.py
            yield self._sse("log", "Step 3/6: Creating schemas.py...")
            await asyncio.sleep(0.1)
            schemas_context = (
                f"Write {spec_path}/schemas.py with ONLY Pydantic v2 schemas for spec '{spec_name}'.\n"
                f"NO routes. NO models. NO functions.\n\n"
                f"models.py SUMMARY (classes and fields):\n{self._summarize_python(models_content)}\n\n"
                f"Instructions:\n"
                f"- from .models import Paciente, InformacionMedica (RELATIVE import within this package)\n"
                f"- from pydantic import BaseModel, ConfigDict\n"
                f"- from typing import Optional\n"
                f"- from datetime import datetime\n"
                f"- ConfigDict(from_attributes=True) in response schemas\n"
                f"- Create: XxxCreate, XxxUpdate, XxxResponse for each model\n"
                f"Write EXACTLY to {spec_path}/schemas.py"
            )
            async for sse in self._run_step(agent, schemas_context):
                yield sse

            schemas_content = sandbox.read_file(f"{spec_path}/schemas.py") or ""

            # PASO 4: routes.py
            yield self._sse("log", "Step 4/6: Creating routes.py...")
            await asyncio.sleep(0.1)
            routes_context = (
                f"Write {spec_path}/routes.py with ALL CRUD endpoints for spec '{spec_name}'.\n\n"
                f"Requirements:\n{reqs}\n\n"
                f"models.py SUMMARY (classes and fields):\n{self._summarize_python(models_content)}\n\n"
                f"schemas.py SUMMARY:\n{self._summarize_python(schemas_content)}\n\n"
                f"database.py:\n{db_content}\n\n"
                f"Instructions:\n"
                f"- from database import get_db (ABSOLUTE import)\n"
                f"- from .models import Paciente, InformacionMedica (RELATIVE import)\n"
                f"- from .schemas import PacienteCreate, PacienteUpdate (RELATIVE import)\n"
                f"- router = APIRouter()\n"
                f"- Use Depends(get_db) for DB sessions\n"
                f"- Implement: POST create, GET list (?search=&estado= params), GET by id, PUT update, PUT status changes\n"
                f"- @router.get('') NOT @router.get('/'). NEVER trailing slashes\n"
                f"- Handle errors with try/except + HTTPException\n"
                f"- No auth, no permissions. Prototype.\n"
                f"Write EXACTLY to {spec_path}/routes.py"
            )
            async for sse in self._run_step(agent, routes_context):
                yield sse

            routes_content = sandbox.read_file(f"{spec_path}/routes.py") or ""

            # PASO 5: main.py (in backend root)
            yield self._sse("log", "Step 5/6: Creating main.py...")
            await asyncio.sleep(0.1)
            main_context = (
                f"Write /app/backend/main.py - FastAPI entry point.\n"
                f"This is the ONLY file in /app/backend/ root besides database.py.\n\n"
                f"database.py:\n{db_content}\n\n"
                f"routes.py SUMMARY (router import needed):\n{self._summarize_python(routes_content)}\n\n"
                f"Write EXACTLY:\n"
                f"from fastapi import FastAPI\n"
                f"from fastapi.middleware.cors import CORSMiddleware\n"
                f"from database import engine, Base\n"
                f"from {spec_folder}.routes import router\n\n"
                f"app = FastAPI()\n"
                f"app.add_middleware(CORSMiddleware, allow_origins=['*'], allow_methods=['*'], allow_headers=['*'])\n"
                f"app.include_router(router, prefix='/api')\n\n"
                f"@app.on_event('startup')\n"
                f"async def startup():\n"
                f"    async with engine.begin() as conn:\n"
                f"        await conn.run_sync(Base.metadata.create_all)\n\n"
                f"@app.get('/api/health')\n"
                f"async def health():\n"
                f"    return {{'status': 'ok'}}\n\n"
                f"Write EXACTLY to /app/backend/main.py"
            )
            async for sse in self._run_step(agent, main_context, recursion_limit=20):
                yield sse

            # ─── Verify Python imports before installing deps ───
            yield self._sse("log", "Verifying Python imports...")
            await asyncio.sleep(0.1)
            try:
                r = sandbox.run_command(
                    f"{sys.executable} -c \"from main import app; print('IMPORTS OK')\"",
                    cwd="/app/backend", timeout=30,
                )
                if r.exit_code == 0:
                    yield self._sse("log", "Python imports verified OK.")
                else:
                    yield self._sse("error", f"Import errors:\n{r.stderr[:500]}")
            except Exception as e:
                yield self._sse("error", f"Import check failed: {str(e)[:100]}")

            # PASO 6: Install deps directly (no agent needed, avoids recursion waste)
            yield self._sse("log", "Step 6/6: Installing backend dependencies...")
            await asyncio.sleep(0.1)
            try:
                r = sandbox.run_command(
                    f"{sys.executable} -m pip install --quiet fastapi uvicorn sqlalchemy aiosqlite pydantic",
                    cwd="/app/backend", timeout=300,
                )
                yield self._sse("log", f"pip install: {'OK' if r.exit_code == 0 else 'FAILED'}")
            except Exception as e:
                yield self._sse("error", f"pip install: {str(e)[:100]}")
                yield sse

            yield self._sse("log", "Backend ready. Moving to frontend...")
            await asyncio.sleep(0.1)

            # ═══════════════════════════════════════════════════════
            # FASE 2: FRONTEND
            # ═══════════════════════════════════════════════════════
            yield self._sse("log", "--- PHASE 2: FRONTEND ---")
            await asyncio.sleep(0.1)

            # PASO 7: Scaffolding — Vite 5 + TailwindCSS v3 (LLM-friendly stack)
            yield self._sse("log", "Step 7/12: Scaffolding frontend (this may take 1-2 minutes)...")
            await asyncio.sleep(0.1)

            try:
                r = sandbox.run_command(
                    "npm create vite@5 . -- --template react-ts",
                    cwd="/app/frontend", timeout=600,
                )
                yield self._sse("log", f"create-vite@5: {'OK' if r.exit_code == 0 else 'FAILED'}")
            except Exception as e:
                yield self._sse("error", f"create-vite: {str(e)[:100]}")

            try:
                r = sandbox.run_command("npm install", cwd="/app/frontend", timeout=300)
                yield self._sse("log", f"npm install: {'OK' if r.exit_code == 0 else 'FAILED'}")
            except Exception as e:
                yield self._sse("error", f"npm install: {str(e)[:100]}")

            try:
                r = sandbox.run_command(
                    "npm install -D tailwindcss@3 postcss autoprefixer && npm install lucide-react react-router-dom",
                    cwd="/app/frontend", timeout=300,
                )
                yield self._sse("log", f"npm deps: {'OK' if r.exit_code == 0 else 'FAILED'}")
            except Exception as e:
                yield self._sse("error", f"npm deps: {str(e)[:100]}")

            # Write all config files directly (agent tends to use wrong Tailwind version)
            vite_config = VITE_CONFIG_TEMPLATE.replace("http://127.0.0.1:8000", proxy_target)
            sandbox.write_file("/app/frontend/vite.config.ts", vite_config)
            sandbox.write_file("/app/frontend/src/index.css", INDEX_CSS_TEMPLATE)
            sandbox.write_file("/app/frontend/tailwind.config.js", TAILWIND_CONFIG_TEMPLATE)
            sandbox.write_file("/app/frontend/postcss.config.js", POSTCSS_CONFIG_TEMPLATE)
            yield self._sse("log", "Configuration files written directly.")
            await asyncio.sleep(0.1)

            # PASO 8: api.ts
            yield self._sse("log", "Step 8/12: Creating API client...")
            await asyncio.sleep(0.1)
            async for sse in self._run_step(agent, (
                f"Create /app/frontend/src/services/api.ts.\n"
                f"Requirements:\n{reqs[:2000]}\n\n"
                f"Backend endpoints (functions exposed):\n{self._summarize_python(routes_content)}\n\n"
                f"const API_URL = '/api';\n"
                f"Write TypeScript interfaces for data types.\n"
                f"Write async fetch functions for each endpoint using API_URL.\n"
                f"NEVER use localhost:8000. Use fetch(`${{API_URL}}/endpoint`).\n"
                f"Include try/catch in every function. Export typed functions.\n"
                f"Create ONLY this file."
            ), recursion_limit=30):
                yield sse

            api_content = sandbox.read_file("/app/frontend/src/services/api.ts") or ""

            # PASO 9: Components
            yield self._sse("log", "Step 9/12: Creating React components...")
            await asyncio.sleep(0.1)
            async for sse in self._run_step(agent, (
                f"Create React components for a PUBLIC PROTOTYPE in /app/frontend/src/components/.\n\n"
                f"API client (import from '../services/api'):\n{api_content[:600]}\n\n"
                f"UX RULES: Use lucide-react icons (NO emojis). TailwindCSS on EVERY element.\n"
                f"rounded-2xl, shadow-sm, bg-white, border, hover:shadow-md, transition-all.\n\n"
                f"YOU MUST CREATE THESE 3 UTILITY COMPONENTS FIRST (required by all pages):\n"
                f"1. Skeleton.tsx — animated loading placeholder using animate-pulse bg-slate-200 rounded-lg\n"
                f"2. EmptyState.tsx — centered icon + title + description + optional action button\n"
                f"3. ErrorState.tsx — error icon + message + retry button\n\n"
                f"THEN create at least 2 domain-specific components based on the requirements.\n"
                f"Each domain component must:\n"
                f"- Import from '../services/api' (NOT from '../api')\n"
                f"- Show Skeleton while loading, EmptyState when no data, ErrorState on failure\n"
                f"- Forms must validate required fields before submit\n"
                f"- NO auth. NO login. Public prototype.\n\n"
                f"Create ONLY files in /app/frontend/src/components/"
            )):
                yield sse

            # PASO 10: Pages
            yield self._sse("log", "Step 10/12: Creating page components...")
            await asyncio.sleep(0.1)
            # List existing components so pages can import them
            existing_comps = sandbox.list_files("/app/frontend/src/components")
            comp_list = ", ".join([c.replace(".tsx", "") for c in existing_comps if c.endswith(".tsx")])
            async for sse in self._run_step(agent, (
                f"Create React pages in /app/frontend/src/pages/.\n"
                f"Requirements:\n{reqs[:2000]}\n\n"
                f"Available components you MUST use (in /app/frontend/src/components/): {comp_list}\n"
                f"Import them like: import Skeleton from '../components/Skeleton';\n"
                f"DO NOT import components that are NOT in this list: {comp_list}\n"
                f"Each page imports API from '../services/api'. Use useEffect to fetch data.\n"
                f"Show Skeleton while loading, EmptyState when no data, ErrorState on failure.\n"
                f"Apply TailwindCSS on EVERY element.\n"
                f"FILE EXTENSION MUST BE .tsx (NOT .jsx, NOT .js).\n"
                f"Create ONLY files in /app/frontend/src/pages/"
            )):
                yield sse

            # PASO 11: App.tsx
            yield self._sse("log", "Step 11/12: Creating App.tsx...")
            await asyncio.sleep(0.1)
            page_files = sandbox.list_files("/app/frontend/src/pages")
            page_names = [f.replace(".tsx", "").replace(".jsx", "") for f in page_files if f.endswith((".tsx", ".jsx"))]
            page_list = ", ".join(page_names) if page_names else "(check with list_files)"
            async for sse in self._run_step(agent, (
                f"OVERWRITE /app/frontend/src/App.tsx.\n"
                f"The current file is the Vite template. Replace it completely.\n\n"
                f"Available pages: {page_list}\n\n"
                f"Write App.tsx importing EXACTLY these pages from ./pages/ (NOT from ./): {page_list}\n"
                f"IMPORT: import PageName from './pages/PageName';\n"
                f"DO NOT import from './' or './PageName' — ALWAYS use './pages/PageName'.\n"
                f"DO NOT import Home, About, or Contact unless they are in the list above.\n"
                f"Use: import {{ BrowserRouter, Routes, Route }} from 'react-router-dom'\n"
                f"<BrowserRouter><Routes> with a <Route> for each page listed above\n"
                f"Add a Navbar with links to each page\n"
                f"Use TailwindCSS: min-h-screen bg-slate-50 on root\n"
                f"NO auth. NO login. NO protected routes.\n"
                f"Create ONLY this file. OVERWRITE the existing one."
            ), recursion_limit=20):
                yield sse

            # ═══════════════════════════════════════════════════════
            # FASE 3: START SERVERS + SELF-VERIFY (SWE-agent pattern)
            # ═══════════════════════════════════════════════════════
            yield self._sse("log", "--- PHASE 3: STARTING SERVERS ---")
            await asyncio.sleep(0.1)

            try:
                sandbox.run_command(
                    f"{sys.executable} -m uvicorn main:app --host 0.0.0.0 --port {backend_port}",
                    cwd="/app/backend",
                    background=True,
                )
                yield self._sse("log", f"Backend started on port {backend_port}.")
            except Exception as e:
                yield self._sse("error", f"Error starting backend: {str(e)[:100]}")

            try:
                sandbox.run_command(
                    f"npm run dev -- --host 0.0.0.0 --port {frontend_port}",
                    cwd="/app/frontend",
                    background=True,
                )
                yield self._sse("log", f"Frontend started on port {frontend_port}.")
            except Exception as e:
                yield self._sse("error", f"Error starting frontend: {str(e)[:100]}")

            await asyncio.sleep(2)

            # ─── SELF-VERIFY: Linters → errors → agent fixes (SWE-agent pattern) ───
            yield self._sse("log", "--- Running linters and verifying servers ---")
            await asyncio.sleep(0.1)

            linter_report = self._collect_linter_errors(sandbox, backend_port, frontend_port)
            if not linter_report:
                yield self._sse("log", "All checks passed. No errors found.")
            else:
                yield self._sse("log", f"Linter found issues. Agent will fix them...")
                await asyncio.sleep(0.1)

                for verify_attempt in range(2):
                    verify_msg = (
                        f"Fix the errors found by the linter and health checks.\n\n"
                        f"The [vite] errors tell you: WHICH file has the broken import and WHAT is missing.\n"
                        f"To fix a [vite] error:\n"
                        f"- If the imported file DOES NOT exist → CREATE it with write_file\n"
                        f"- If the import PATH is wrong → fix the path in the existing file with write_file\n"
                        f"- Example: 'Cannot resolve ../components/Skeleton' means you must CREATE Skeleton.tsx\n"
                        f"- Example: 'Cannot resolve ../api' means change '../api' to '../services/api'\n\n"
                        f"Do NOT explore directories. Do NOT lint random files.\n"
                        f"Fix ONLY the errors below. One fix per turn.\n\n"
                        f"{linter_report}\n\n"
                        f"After fixing ALL errors, you're done."
                    )
                    verify_agent = create_agent(
                        model=verify_llm,
                        tools=tools,
                        system_prompt="Fix specific errors. If [vite] says file missing: CREATE it. If path wrong: FIX it. Do NOT explore. Do NOT lint random paths. One write_file per error.",
                    )
                    async for sse in self._run_step(verify_agent, verify_msg, recursion_limit=20):
                        yield sse
                    await asyncio.sleep(1)

                    linter_report = self._collect_linter_errors(sandbox, backend_port, frontend_port)
                    if not linter_report:
                        yield self._sse("log", "All errors fixed.")
                        break

            yield self._sse(
                "done",
                "Environment ready.",
                preview_url=f"http://localhost:{frontend_port}",
                backend_url=f"http://localhost:{backend_port}/docs",
            )

        except Exception as e:
            yield self._sse("error", str(e))

    def _collect_linter_errors(self, sandbox, backend_port, frontend_port) -> str:
        """Run linters + health checks. Return short error report with 30-line context per error.
        Frontend errors come FIRST (user-facing). Returns empty string if clean."""
        import re as _re
        errors = []

        # ─── FRONTEND: Vite import errors (from dev server logs) ───
        try:
            r = sandbox.run_command(
                "grep 'Failed to resolve' /app/../bg_err.log 2>/dev/null | sort -u | head -10",
                cwd="/app", timeout=5,
            )
            for line in (r.stdout or "").strip().split("\n"):
                if not line.strip():
                    continue
                m = _re.search(r'Failed to resolve import "(.+?)" from "(.+?)"', line)
                if m:
                    missing_import = m.group(1)
                    source_file = m.group(2)
                    full_path = f"/app/frontend/{source_file}"
                    ctx = sandbox.run_command(
                        f"head -15 {full_path} 2>/dev/null",
                        cwd="/app", timeout=5,
                    )
                    errors.append(
                        f"[vite] {source_file}\n"
                        f"  Cannot resolve: {missing_import}\n"
                        f"  FIX: Check if the file exists. Create it OR fix the import path.\n"
                        f"  Context:\n{ctx.stdout[:400] or '(empty)'}"
                    )
        except Exception:
            pass

        # ─── FRONTEND: tsc type errors ───
        try:
            r = sandbox.run_command(
                "npx tsc --noEmit --pretty false 2>&1 | head -20",
                cwd="/app/frontend", timeout=60,
            )
            for line in (r.stdout or "").strip().split("\n"):
                if "error TS" not in line:
                    continue
                m = _re.match(r'^(.+?)\((\d+),\d+\):\s+error\s+TS\d+:\s+(.+)', line)
                if m:
                    fp, ln, msg = m.group(1), int(m.group(2)), m.group(3)
                    full = f"/app/frontend/{fp}"
                    ctx = sandbox.run_command(
                        f"sed -n '{max(1,ln-15)},{ln+15}p' {full} 2>/dev/null || head -30 {full}",
                        cwd="/app", timeout=10,
                    )
                    errors.append(
                        f"[tsc] {fp}:{ln}\n  Message: {msg}\n"
                        f"  Context:\n{ctx.stdout[:800] or '(empty)'}"
                    )
        except Exception:
            pass

        # ─── FRONTEND: health check ───
        try:
            r = sandbox.run_command(
                f"curl -s -m 3 -o /dev/null -w '%{{http_code}}' http://127.0.0.1:{frontend_port}",
                cwd="/app", timeout=5,
            )
            if "200" not in (r.stdout or ""):
                errors.append(f"[frontend] Not responding on :{frontend_port}")
        except Exception:
            errors.append(f"[frontend] Not responding on :{frontend_port}")

        # ─── BACKEND: flake8 ───
        try:
            r = sandbox.run_command(
                "python -m flake8 --select=E,F --max-line-length=120 /app/backend/",
                cwd="/app", timeout=30,
            )
            for line in (r.stdout or "").strip().split("\n"):
                if not line.strip():
                    continue
                m = _re.match(r'^(.+?):(\d+):\d+:\s+(.+)', line)
                if m:
                    fp, ln, msg = m.group(1), int(m.group(2)), m.group(3)
                    ctx = sandbox.run_command(
                        f"sed -n '{max(1,ln-15)},{ln+15}p' {fp} 2>/dev/null || head -30 {fp}",
                        cwd="/app", timeout=10,
                    )
                    errors.append(
                        f"[flake8] {fp}:{ln}\n  Message: {msg}\n"
                        f"  Context:\n{ctx.stdout[:800] or '(empty)'}"
                    )
        except Exception:
            pass

        # ─── BACKEND: health check ───
        try:
            r = sandbox.run_command(
                f"curl -s -m 3 http://127.0.0.1:{backend_port}/api/health",
                cwd="/app", timeout=5,
            )
            if not r.stdout or '"status":"ok"' not in r.stdout.replace(" ", ""):
                errors.append(f"[backend] Health check FAILED on :{backend_port}")
        except Exception:
            errors.append(f"[backend] Health check FAILED on :{backend_port}")

        if not errors:
            return ""
        return "LINTER ERRORS (fix ALL, frontend first):\n\n" + "\n\n".join(errors[:8])
        return "LINTER ERRORS (fix ALL before done):\n\n" + "\n\n".join(errors[:6])

    @staticmethod
    def _summarize_python(content: str) -> str:
        """Extract class/function signatures + field names to reduce tokens."""
        import re as _re
        lines = []
        for line in content.split('\n'):
            stripped = line.strip()
            if _re.match(r'^(class |def )', stripped):
                lines.append(stripped.rstrip(':'))
            elif _re.match(r'^\s+\w+\s*=', stripped) and 'Column' in stripped:
                m = _re.match(r'\s+(\w+)\s*=', stripped)
                if m:
                    lines.append(f"    {m.group(1)}")
        return '\n'.join(lines) if lines else content[:500]

    async def _run_step(self, agent, prompt: str, recursion_limit: int = 40):
        """Execute one incremental step. Yields SSE events."""
        await asyncio.sleep(2)  # Space out API calls
        try:
            async for event in agent.astream_events(
                {"messages": [("user", prompt)]},
                config={"recursion_limit": recursion_limit},
                version="v2",
            ):
                kind = event["event"]
                if kind == "on_chat_model_stream":
                    chunk = event["data"]["chunk"]
                    if getattr(chunk, "content", None):
                        msg = chunk.content.replace("\n", "\\n").replace("\r", "")
                        if msg:
                            yield self._sse("stream", msg)
                elif kind == "on_tool_start":
                    name = event["name"]
                    inp = event.get("data", {}).get("input", {})
                    detail = ""
                    try:
                        if isinstance(inp, dict):
                            path = inp.get("path", "")
                            if path:
                                detail = f" ({path})"
                            cmd = inp.get("command", "")
                            if cmd:
                                detail = f" [{cmd[:50]}]"
                    except Exception:
                        pass
                    yield self._sse("log", f"Tool: {name}{detail}")
                elif kind == "on_tool_end":
                    output = str(event.get("data", {}).get("output", ""))
                    if "ERROR" in output or "Error" in output:
                        short = output[:200].replace("\n", " ")
                        yield self._sse("error", f"Tool error: {short}")
        except Exception as e:
            yield self._sse("error", f"Step failed: {str(e)[:200]}")

    def _sse(self, event_type: str, message: str, **extra) -> str:
        payload = {"type": event_type, "message": message, **extra}
        return f"data: {json.dumps(payload)}\n\n"
