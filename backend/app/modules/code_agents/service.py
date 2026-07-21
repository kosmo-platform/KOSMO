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
            self._spec_name = spec_name
            app_title = project.name
            spec_folder = re.sub(r'[^a-z0-9_]', '', spec_name.lower().replace(" ", "_").replace("-", "_"))
            self._spec_folder = spec_folder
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

            # Load upstream specs context (for specs with dependencies)
            try:
                dep_data = client.table("specs").select("dependencies").eq("id", request.spec_id).execute()
                if dep_data and dep_data.data and dep_data.data[0].get("dependencies"):
                    dep_ids = dep_data.data[0]["dependencies"]
                    upstream_docs = "## UPSTREAM SPECS (already generated — use their endpoints, do NOT recreate):\n\n"
                    for dep_id in dep_ids:
                        dep_docs = client.table("documents").select("doc_key,content") \
                            .eq("project_id", project_id).eq("spec_id", dep_id).execute()
                        if dep_docs and dep_docs.data:
                            dep_name = str(dep_id)[:8]
                            for d in dep_docs.data:
                                if d["doc_key"] == "requirements":
                                    upstream_docs += f"### Spec {dep_name} endpoints/entities:\n"
                                    upstream_docs += d["content"][:1500] + "\n\n"
                                    break
                    sandbox.write_file("/app/docs/upstream_specs.md", upstream_docs)
            except Exception:
                pass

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
                f"Do NOT modify it. Copy it exactly. STOP after write_file."
            ), recursion_limit=30):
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
                f"Write EXACTLY to {spec_path}/models.py. STOP after write_file."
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
                f"- Use read_file to check models.py before importing. Import EXACT class names (no translation).\n"
                f"- from pydantic import BaseModel, ConfigDict\n"
                f"- from typing import Optional\n"
                f"- from datetime import datetime\n"
                f"- ConfigDict(from_attributes=True) in response schemas\n"
                f"- Create: XxxCreate, XxxUpdate, XxxResponse for each model\n"
                f"Write EXACTLY to {spec_path}/schemas.py. STOP after write_file."
            )
            async for sse in self._run_step(agent, schemas_context):
                yield sse

            schemas_content = sandbox.read_file(f"{spec_path}/schemas.py") or ""

            # PASO 4a: routes.py HEADER (imports + router setup)
            yield self._sse("log", "Step 4a/6: Creating routes.py header...")
            await asyncio.sleep(0.1)
            async for sse in self._run_step(agent, (
                f"Write the HEADER of {spec_path}/routes.py — ONLY imports and router setup.\n"
                f"Do NOT write any endpoints yet.\n\n"
                f"models.py SUMMARY:\n{self._summarize_python(models_content)}\n\n"
                f"schemas.py SUMMARY:\n{self._summarize_python(schemas_content)}\n\n"
                f"Write ONLY:\n"
                f"- All necessary imports (FastAPI, SQLAlchemy, database, .models, .schemas)\n"
                f"- Use EXACT class names from models.py and schemas.py. Do NOT translate.\n"
                f"- router = APIRouter()\n"
                f"- NO endpoints. Just the header.\n"
                f"STOP after write_file. Do NOT read back.\n"
                f"Write to {spec_path}/routes.py"
            ), recursion_limit=30):
                yield sse

            # PASO 4b: append_file → main entity endpoints (from requirements)
            yield self._sse("log", "Step 4b/6: Appending main endpoints to routes.py...")
            await asyncio.sleep(0.1)
            async for sse in self._run_step(agent, (
                f"Append endpoints to {spec_path}/routes.py using append_file.\n"
                f"The file already has imports and router = APIRouter().\n\n"
                f"Requirements:\n{reqs[:2000]}\n\n"
                f"Append endpoints ONLY for the MAIN entities from the requirements:\n"
                f"- POST create, GET list (?search=&estado=), GET by id, PUT update, PUT status change\n"
                f"- Each endpoint: 5-10 lines. No docstrings.\n"
                f"- Use Depends(get_db). Handle errors with try/except + HTTPException.\n"
                f"- @router.get('') NOT @router.get('/').\n"
                f"- List endpoints return RAW ARRAYS: return [XxxResponse.model_validate(r) for r in results]\n"
                f"  Do NOT wrap in {{}} objects. Just return the array directly.\n"
                f"- Use EXACT class names from models.py and schemas.py. Do NOT translate.\n"
                f"STOP after append_file. One call only."
            ), recursion_limit=40):
                yield sse

            # PASO 4c: append_file → secondary endpoints (alerts, adjustments)
            yield self._sse("log", "Step 4c/6: Appending secondary endpoints to routes.py...")
            await asyncio.sleep(0.1)
            async for sse in self._run_step(agent, (
                f"Append more endpoints to {spec_path}/routes.py using append_file.\n\n"
                f"Requirements:\n{reqs[:2000]}\n\n"
                f"Append ONLY endpoints for secondary entities from the requirements:\n"
                f"- Stock alerts: GET list, POST create, PUT acknowledge/resolve\n"
                f"- Expiration alerts: GET list, POST create\n"
                f"- Inventory adjustments: GET list, POST create\n"
                f"- CSV import: POST upload with file\n"
                f"- Movement history: GET list (read-only)\n"
                f"- Do NOT add CRUD for StockThreshold, ModificationHistory, ImportError,\n"
                f"  ExpirationConfig, ProductImportReport (these are auto-managed).\n"
                f"Each endpoint: 5-10 lines. No docstrings.\n"
                f"List endpoints return RAW ARRAYS (not wrapped objects).\n"
                f"Use EXACT class names from models.py and schemas.py. Do NOT translate.\n"
                f"STOP after append_file. One call only."
            ), recursion_limit=40):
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
                f"app.include_router(router, prefix='/api/{spec_folder}')\n\n"
                f"@app.on_event('startup')\n"
                f"async def startup():\n"
                f"    async with engine.begin() as conn:\n"
                f"        await conn.run_sync(Base.metadata.create_all)\n\n"
                f"@app.get('/api/health')\n"
                f"async def health():\n"
                f"    return {{'status': 'ok'}}\n\n"
                f"Write EXACTLY to /app/backend/main.py. STOP after write_file."
            )
            async for sse in self._run_step(agent, main_context, recursion_limit=20):
                yield sse

            # PASO 6: Install deps + auto-fix missing modules
            yield self._sse("log", "Step 6/6: Installing backend dependencies...")
            await asyncio.sleep(0.1)

            base_pkgs = "fastapi[standard] sqlalchemy aiosqlite pydantic"
            sandbox.run_command(f"{sys.executable} -m pip install --quiet {base_pkgs}", cwd="/app/backend", timeout=300)
            yield self._sse("log", "Base packages installed.")

            # Auto-install missing modules (max 2 attempts)
            for fix_attempt in range(2):
                r = sandbox.run_command(
                    f"{sys.executable} -c \"from main import app; print('IMPORTS OK')\"",
                    cwd="/app/backend", timeout=30,
                )
                if r.exit_code == 0:
                    yield self._sse("log", "Python imports verified OK.")
                    break
                match = re.search(r"No module named '(\w+)'", r.stderr or "")
                if match:
                    missing = match.group(1)
                    yield self._sse("log", f"Auto-installing missing module: {missing}")
                    sandbox.run_command(f"{sys.executable} -m pip install --quiet {missing}", cwd="/app/backend", timeout=60)
                else:
                    yield self._sse("error", f"Import check failed (not a missing module):\n{(r.stderr or '')[:300]}")
                    break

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

            # Overwrite browser tab title (default is "Vite + React + TS")
            index_html = sandbox.read_file("/app/frontend/index.html") or ""
            index_html = re.sub(
                r"<title>.*?</title>",
                f"<title>{app_title}</title>",
                index_html,
                flags=re.DOTALL,
            )
            sandbox.write_file("/app/frontend/index.html", index_html)
            await asyncio.sleep(0.1)

            # PASO 8a: api.ts HEADER (FRONTEND reads BACKEND)
            yield self._sse("log", "Step 8a/12: Creating API types...")
            await asyncio.sleep(0.1)
            async for sse in self._run_step(agent, (
                f"FRONTEND STEP: You are writing the API client for React.\n"
                f"FIRST, read these BACKEND files to see the exact data types:\n"
                f"  1. read_file('/app/backend/{spec_folder}/routes.py') — EXACT endpoints, paths, methods, query params\n"
                f"  2. read_file('/app/backend/{spec_folder}/schemas.py') — EXACT data types, field names, enums\n\n"
                f"THEN write /app/frontend/src/services/api.ts with ONLY:\n"
                f"- const API_URL = '/api';\n"
                f"- async function request<T>(endpoint, options?) helper\n"
                f"- TypeScript interfaces matching schemas.py EXACTLY (same field names)\n"
                f"- NO fetch functions yet.\n\n"
                f"Match backend types character-for-character. Do NOT invent fields.\n"
                f"STOP after write_file."
            ), recursion_limit=30):
                yield sse

            # PASO 8b: append_file → API functions (FRONTEND reads BACKEND)
            yield self._sse("log", "Step 8b/12: Appending API functions...")
            await asyncio.sleep(0.1)
            async for sse in self._run_step(agent, (
                f"FRONTEND STEP: You are adding API functions to React.\n"
                f"FIRST, re-read file('/app/backend/{spec_folder}/routes.py') to see the EXACT endpoints.\n"
                f"For each @router.get/post/put/delete you see, create ONE fetch function using append_file.\n\n"
                f"Match EXACTLY:\n"
                f"- TRANSFORM every path from routes.py by prepending '/{spec_folder}/':\n"
                f"    @router.get('/products')       → request('/{spec_folder}/products')\n"
                f"    @router.post('/categories')    → request('/{spec_folder}/categories')\n"
                f"    @router.get('/stock-alerts')   → request('/{spec_folder}/stock-alerts')\n"
                f"    ... and so on for EVERY endpoint you find in routes.py.\n"
                f"  The request() helper prepends API_URL='/api' → full URL = /api/{spec_folder}/route.\n"
                f"  This is the ONLY valid prefix. Do NOT invent different prefixes for different endpoints.\n"
                f"- QUERY PARAMS from routes.py: if routes.py has 'search' and 'estado', ONLY send search and estado.\n"
                f"  Do NOT add page, per_page, sort_by, sort_order unless routes.py has them.\n"
                f"- RESPONSE TYPE: The backend returns RAW ARRAYS for list endpoints.\n"
                f"  Use request<Product[]>(), request<Category[]>() — arrays, NOT PaginatedResponse.\n"
                f"  In components: const products = await getProducts(); setProducts(products);\n"
                f"- NEVER use localhost:8000. NEVER add params the backend doesn't accept.\n\n"
                f"Do NOT create functions for endpoints that don't exist. Do NOT invent query params.\n"
                f"STOP after append_file. One call only."
            ), recursion_limit=35):
                yield sse

            api_content = sandbox.read_file("/app/frontend/src/services/api.ts") or ""

            # PASO 9: Components (READ api.ts FIRST for EXACT function names)
            yield self._sse("log", "Step 9/12: Creating React components...")
            await asyncio.sleep(0.1)
            async for sse in self._run_step(agent, (
                f"FRONTEND STEP: Create React components for a PUBLIC PROTOTYPE in /app/frontend/src/components/.\n\n"
                f"FIRST, read_file('/app/frontend/src/services/api.ts') to see the EXACT function names.\n"
                f"Use ONLY the EXACT function names from api.ts. Do not invent function names.\n\n"
                f"UX RULES: Use lucide-react icons (NO emojis). TailwindCSS on EVERY element.\n"
                f"rounded-2xl, shadow-sm, bg-white, border, hover:shadow-md, transition-all.\n\n"
                f"YOU MUST CREATE THESE 3 UTILITY COMPONENTS FIRST (required by all pages):\n"
                f"1. Skeleton.tsx — animated loading placeholder using animate-pulse bg-slate-200 rounded-lg\n"
                f"2. EmptyState.tsx — centered icon + title + description + optional action button\n"
                f"3. ErrorState.tsx — error icon + message + retry button\n\n"
                f"THEN create at least 2 domain-specific components based on the requirements.\n"
                f"Each domain component must:\n"
                f"- Import EXACT function names from '../services/api' (NOT from '../api')\n"
                f"- Show Skeleton while loading, EmptyState when no data, ErrorState on failure\n"
                f"- Forms must validate required fields before submit\n"
                f"- NO auth. NO login. Public prototype.\n\n"
                f"RULES FOR BUTTONS (CRITICAL — buttons without onClick are bugs):\n"
                f"- Every <button> MUST have an onClick handler or type=\"submit\".\n"
                f"- A button without onClick is a CRITICAL BUG that will fail verification.\n"
                f"- Domain components with action buttons (Add, Create, Edit) should accept\n"
                f"  callback props (onAddProduct?, onEdit?) instead of importing useNavigate.\n"
                f"  Define the interface: interface Props {{ onAddProduct?: () => void; }}\n"
                f"- When using EmptyState with actionLabel, ALWAYS include onAction prop.\n"
                f"- setState for boolean variables MUST use true/false, NEVER null/undefined.\n\n"
                f"Do NOT run tsc or verify. STOP after write_file."
            )):
                yield sse

            # PASO 10: Pages
            yield self._sse("log", "Step 10/12: Creating page components...")
            await asyncio.sleep(0.1)
            existing_comps = sandbox.list_files("/app/frontend/src/components")
            comp_list = ", ".join([c.replace(".tsx", "") for c in existing_comps if c.endswith(".tsx")])
            async for sse in self._run_step(agent, (
                f"FRONTEND STEP: Create React pages in /app/frontend/src/pages/.\n\n"
                f"FIRST, read_file('/app/frontend/src/services/api.ts') for EXACT function names.\n"
                f"Use ONLY functions from api.ts. Do NOT invent function names or query params.\n\n"
                f"IMPORTANT — For each domain component you import, read its .tsx file FIRST to see\n"
                f"what callback props it expects (onAddProduct, onEdit, etc.). If a component\n"
                f"defines callback props, you MUST pass them using useNavigate:\n"
                f"  <ProductList onAddProduct={{() => navigate('/products/new')}} />\n"
                f"Components without required callbacks will have DEAD buttons (critical bug).\n\n"
                f"Requirements:\n{reqs[:2000]}\n\n"
                f"Available components you MUST use (in /app/frontend/src/components/): {comp_list}\n"
                f"Import them like: import Skeleton from '../components/Skeleton';\n"
                f"DO NOT import components that are NOT in this list: {comp_list}\n"
                f"Each page imports API from '../services/api'. Use useEffect to fetch data.\n"
                f"Show Skeleton while loading, EmptyState when no data, ErrorState on failure.\n"
                f"Apply TailwindCSS on EVERY element.\n"
                f"FILE EXTENSION MUST BE .tsx (NOT .jsx, NOT .js).\n"
                f"Create ONLY files in /app/frontend/src/pages/. STOP after write_file."
            ), recursion_limit=60):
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
                f"CRITICAL — Navbar brand title MUST BE EXACTLY: \"{app_title}\"\n"
                f"Do NOT invent a different name like 'PharmaFlow' or 'MedTrack'.\n"
                f"The EXACT string for the navbar brand is: \"{app_title}\"\n"
                f"Use TailwindCSS: min-h-screen bg-slate-50 on root\n"
                f"NO auth. NO login. NO protected routes.\n"
                f"Do NOT run tsc or verify. STOP after write_file."
            ), recursion_limit=30):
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
                    async for sse in self._run_step(verify_agent, verify_msg, recursion_limit=25):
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
        """Run linters + health checks. Return short error report with context per error.
        Frontend errors come FIRST (user-facing). Returns empty string if clean.

        Uses Python file I/O (sandbox.read_file) instead of Unix commands (grep/head/sed)
        so the method works identically on Windows, Linux, and macOS."""
        import re as _re
        errors = []

        def _read_context(file_path: str, line_no: int, radius: int = 15) -> str:
            """Read a window of lines around line_no from a file using Python I/O."""
            content = sandbox.read_file(file_path)
            if not content:
                return "(file not found or empty)"
            all_lines = content.split("\n")
            start = max(0, line_no - 1 - radius)
            end = min(len(all_lines), line_no - 1 + radius + 1)
            snippet = "\n".join(all_lines[start:end])
            return snippet[:800] if snippet else "(empty)"

        # ─── FRONTEND: Vite import errors (from dev server logs) ───
        try:
            bg_err = sandbox.read_file("bg_err.log") or ""
            seen = set()
            for line in bg_err.split("\n"):
                if "Failed to resolve import" not in line:
                    continue
                if line.strip() in seen:
                    continue
                seen.add(line.strip())
                m = _re.search(r'Failed to resolve import "(.+?)" from "(.+?)"', line)
                if m:
                    missing_import = m.group(1)
                    source_file = m.group(2)
                    full_path = f"/app/frontend/{source_file}"
                    ctx = _read_context(full_path, 1, radius=7)
                    errors.append(
                        f"[vite] {source_file}\n"
                        f"  Cannot resolve: {missing_import}\n"
                        f"  FIX: Check if the file exists. Create it OR fix the import path.\n"
                        f"  Context:\n{ctx}"
                    )
                if len(errors) >= 10:
                    break
        except Exception:
            pass

        # ─── FRONTEND: tsc type errors ───
        try:
            r = sandbox.run_command(
                "npx tsc --noEmit --pretty false 2>&1",
                cwd="/app/frontend", timeout=60,
            )
            for line in (r.stdout or "").strip().split("\n"):
                if "error TS" not in line:
                    continue
                m = _re.match(r'^(.+?)\((\d+),\d+\):\s+error\s+TS\d+:\s+(.+)', line)
                if m:
                    fp, ln, msg = m.group(1), int(m.group(2)), m.group(3)
                    full_path = f"/app/frontend/{fp}"
                    ctx = _read_context(full_path, ln)
                    errors.append(
                        f"[tsc] {fp}:{ln}\n  Message: {msg}\n"
                        f"  Context:\n{ctx}"
                    )
            if len(errors) >= 20:
                errors = errors[:20]
        except Exception:
            pass

        # ─── FRONTEND: api.ts prefix check ───
        try:
            api_ts = sandbox.read_file("/app/frontend/src/services/api.ts") or ""
            expected_prefix = f"/{getattr(self, '_spec_folder', '')}/"
            if expected_prefix != "//":  # only scan if spec_folder is known
                all_paths = _re.findall(
                    r"""request<[^>]+>\s*\(\s*['"`]([^'"`]+)""", api_ts
                )
                wrong = [p for p in all_paths if not p.startswith(expected_prefix)]
                if wrong:
                    sample = ", ".join(wrong[:5])
                    errors.append(
                        f"[api-paths] api.ts paths missing prefix '{expected_prefix}'.\n"
                        f"  Wrong paths: {sample}\n"
                        f"  FIX: prepend '{expected_prefix}' to every request() path.\n"
                        f"  Expected: {expected_prefix}products, {expected_prefix}categories, etc."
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
                    ctx = _read_context(fp, ln)
                    errors.append(
                        f"[flake8] {fp}:{ln}\n  Message: {msg}\n"
                        f"  Context:\n{ctx}"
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
        await asyncio.sleep(1)  # Space out API calls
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
