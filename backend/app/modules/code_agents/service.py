"""
CodeGenerationService: orchestrates code generation with specialized sub-agents.

Flow:
  Backend agent (clean context) → generates FastAPI + SQLite backend
  Frontend agent (clean context, receives JSON handoff) → generates React + Vite frontend
  Verify → linter scan + auto-fix loop
"""

import asyncio
import json
import re

_re = re
import sys

from deepagents.backends.state import StateBackend
from deepagents.middleware.summarization import SummarizationMiddleware
from langchain.agents import create_agent
from langchain.chat_models import init_chat_model
from langchain_core.messages import HumanMessage

from app.db.supabase import get_supabase_user_client
from app.modules.agents.tools import DEFAULT_STEERING
from app.modules.api_keys.service import ApiKeysService
from app.modules.auth.dependencies import CurrentUser
from app.modules.code_agents.deploy_templates import GITIGNORE_TEMPLATE, RENDER_YAML_TEMPLATE
from app.modules.code_agents.sandbox import create_sandbox
from app.modules.code_agents.schemas import CodeGenerationRequest
from app.modules.code_agents.subagent_specs import BACKEND_SYSTEM_PROMPT, FRONTEND_SYSTEM_PROMPT
from app.modules.code_agents.templates import (
    INDEX_CSS_TEMPLATE,
    POSTCSS_CONFIG_TEMPLATE,
    TAILWIND_CONFIG_TEMPLATE,
    VITE_CONFIG_TEMPLATE,
    database_template,
)
from app.modules.code_agents.tools import get_code_agent_tools
from app.modules.projects.service import ProjectService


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
        sandbox = None
        generation_success = False
        try:
            yield self._sse("log", "Initializing code generation environment...")
            await asyncio.sleep(0.1)

            keys = self.api_keys_service.get_keys(access_token, user_id)
            provider = request.provider or "deepseek"

            best_model = {
                "deepseek": "deepseek-v4-flash",
                "google": "gemini-2.5-flash",
                "openai": "gpt-4o",
                "anthropic": "claude-sonnet-4",
            }
            model_name = request.model or best_model.get(provider, "gpt-4o")
            api_key = keys.get(provider)
            if not api_key:
                raise ValueError(f"No API key configured for {provider}")

            yield self._sse("log", "Creating local sandbox...")
            await asyncio.sleep(0.1)

            sandbox = create_sandbox(target_dir=request.target_dir)

            # Pick random non-conflicting ports (KOSMO uses 8000 and 5173)
            import random

            backend_port = random.randint(12444, 12999)
            frontend_port = random.randint(13000, 13555)
            proxy_target = f"http://127.0.0.1:{backend_port}"
            yield self._sse("log", f"Using ports: backend={backend_port}, frontend={frontend_port}")
            llm = init_chat_model(f"{provider}:{model_name}", api_key=api_key)
            # Cheaper LLM for verification steps (no creativity needed)
            verify_model = "deepseek-v4-flash" if provider == "deepseek" else "gpt-4o-mini"
            verify_llm = init_chat_model(f"{provider}:{verify_model}", api_key=api_key)
            tools = get_code_agent_tools(sandbox)

            backend_agent = create_agent(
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
                system_prompt=BACKEND_SYSTEM_PROMPT,
            )

            frontend_agent = create_agent(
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
                system_prompt=FRONTEND_SYSTEM_PROMPT,
            )

            yield self._sse("log", "Loading requirements and design...")
            await asyncio.sleep(0.1)

            current_user = CurrentUser(id=user_id, email=None, access_token=access_token)
            project = self.projects_service.get_project(project_id, current_user)

            reqs = ""
            design = ""
            design_doc = ""
            if not request.spec_name:
                yield self._sse("error", "spec_name is required from the frontend")
                return
            spec_name = request.spec_name
            self._spec_name = spec_name
            app_title = project.name
            db_name = re.sub(
                r"[^a-z0-9_]", "", app_title.lower().replace(" ", "_").replace("-", "_")
            )
            if not db_name or db_name[0].isdigit():
                db_name = "app_" + db_name
            spec_folder = re.sub(
                r"[^a-z0-9_]", "", spec_name.lower().replace(" ", "_").replace("-", "_")
            )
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
                    elif d["doc_key"] == "design_doc":
                        design_doc = d["content"]
                    sandbox.write_file(f"/app/docs/{d['doc_key']}.md", d["content"])

            if not design_doc:
                yield self._sse("log", "WARNING: No design document (design_doc) found. Code generation will rely on requirements only.")

            # Load accumulated context from all previously completed specs in project
            upstream_docs = ""
            try:
                specs_res = (
                    client.table("specs")
                    .select("id, name, position")
                    .eq("project_id", project_id)
                    .order("position")
                    .execute()
                )
                if specs_res and specs_res.data:
                    prev_spec_blocks = []
                    for s_row in specs_res.data:
                        s_id = s_row["id"]
                        if s_id == request.spec_id:
                            continue
                        dep_docs = (
                            client.table("documents")
                            .select("doc_key, content")
                            .eq("project_id", project_id)
                            .eq("spec_id", s_id)
                            .in_("doc_key", ["requirements", "design_doc", "design"])
                            .execute()
                        )
                        if dep_docs and dep_docs.data:
                            doc_m = {d["doc_key"]: d["content"] for d in dep_docs.data}
                            if doc_m.get("design_doc") or doc_m.get("design"):
                                s_name = s_row.get("name", "Previous Spec")
                                block = f"### Spec: {s_name} (ID: {s_id[:8]})\n"
                                if "requirements" in doc_m:
                                    block += f"Requirements:\n{doc_m['requirements'][:1000]}\n"
                                if "design_doc" in doc_m:
                                    block += f"Architecture & Endpoints:\n{doc_m['design_doc'][:1500]}\n"
                                prev_spec_blocks.append(block)

                    if prev_spec_blocks:
                        upstream_docs = (
                            "## ACCUMULATED PREVIOUS SPECS IN PROJECT (Use their existing endpoints, routes, models, and components — do NOT duplicate):\n\n"
                            + "\n---\n".join(prev_spec_blocks)
                        )
                        sandbox.write_file("/app/docs/upstream_specs.md", upstream_docs)
            except Exception as e:
                print(f"Error loading accumulated specs for code generation: {e}")

            # Create spec folder inside backend
            sandbox.run_command(f"mkdir -p /app/backend/{spec_folder}", cwd="/app")
            sandbox.write_file(f"/app/backend/{spec_folder}/__init__.py", "")

            sandbox.write_file(
                "/app/docs/tech_stack.md",
                "Frontend: React Vite TS Tailwind. Backend: FastAPI. DB: SQLite.",
            )

            # ═══════════════════════════════════════════════════════
            # FASE 0: SCAFFOLDING (runs first, blocks until complete)
            # ═══════════════════════════════════════════════════════
            yield self._sse("log", "--- SCAFFOLDING FRONTEND ---")
            await asyncio.sleep(0.1)

            sandbox.run_command(
                "npm create vite@5 . -- --template react-ts", cwd="/app/frontend", timeout=600
            )
            sandbox.run_command("npm install", cwd="/app/frontend", timeout=300)
            sandbox.run_command(
                "npm install -D tailwindcss@3 postcss autoprefixer && npm install lucide-react react-router-dom@6",
                cwd="/app/frontend",
                timeout=300,
            )
            vite_config = VITE_CONFIG_TEMPLATE.replace("http://127.0.0.1:8000", proxy_target)
            sandbox.write_file("/app/frontend/vite.config.ts", vite_config)
            sandbox.write_file("/app/frontend/src/index.css", INDEX_CSS_TEMPLATE)
            sandbox.write_file("/app/frontend/tailwind.config.js", TAILWIND_CONFIG_TEMPLATE)
            sandbox.write_file("/app/frontend/postcss.config.js", POSTCSS_CONFIG_TEMPLATE)
            index_html = sandbox.read_file("/app/frontend/index.html") or ""
            index_html = re.sub(
                r"<title>.*?</title>", f"<title>{app_title}</title>", index_html, flags=re.DOTALL
            )
            sandbox.write_file("/app/frontend/index.html", index_html)
            yield self._sse("log", "Frontend scaffolded.")

            # ═══════════════════════════════════════════════════════
            # FASE 1: BACKEND AGENT (clean context, no prior messages)
            # ═══════════════════════════════════════════════════════
            yield self._sse("log", "--- PHASE 1: BACKEND AGENT ---")
            await asyncio.sleep(0.1)

            # Backend agent: single invoke with all requirements (fresh context)
            backend_prompt = (
                f"=== TECH STACK (follow this exactly) ===\n{DEFAULT_STEERING}\n\n"
                f"Build the COMPLETE FastAPI backend for spec: {spec_name}\n"
                f"The spec folder is: {spec_folder}\n"
                f"Module path: /app/backend/{spec_folder}/\n\n"
                f"=== DATABASE TEMPLATE (write EXACTLY to /app/backend/database.py) ===\n"
                f"{database_template(db_name)}\n\n"
                f"=== PREVIOUS SPECS CONTEXT IN PROJECT ===\n"
                f"{upstream_docs or 'Initial spec in project.'}\n\n"
                f"=== SPEC REQUIREMENTS ===\n{reqs}\n\n"
                f"=== FULL-STACK DESIGN (API endpoints, data model, components) ===\n"
                f"Implement the API endpoints EXACTLY as specified in this design document.\n"
                f"Use the EXACT paths, methods, request schemas, and response types from the API table.\n"
                f"Do NOT invent different endpoints — implement what the design specifies.\n\n"
                f"{design_doc}\n\n"
                f"=== UML DOMAIN MODEL ===\n{design}\n\n"
                f"main.py MUST include: from {spec_folder}.routes import router\n"
                f"main.py MUST register: app.include_router(router, prefix='/api/{spec_folder}')\n"
                f"STOP after writing main.py. Platform handles install and imports automatically."
            )
            async for event in backend_agent.astream_events(
                {"messages": [HumanMessage(content=backend_prompt)]},
                config={"recursion_limit": 160},
                version="v2",
            ):
                sse = await self._stream_event(event)
                if sse:
                    yield sse
            yield self._sse("log", "Backend agent completed.")

            # Install deps + verify backend imports (agent may have done pip, verify again)
            sandbox.run_command(
                f"{sys.executable} -m pip install --quiet fastapi[standard] sqlalchemy aiosqlite pydantic",
                cwd="/app/backend",
                timeout=300,
            )
            for _ in range(2):
                r = sandbox.run_command(
                    f"{sys.executable} -c \"from main import app; print('IMPORTS OK')\"",
                    cwd="/app/backend",
                    timeout=30,
                )
                if r.exit_code == 0:
                    yield self._sse("log", "Backend imports verified OK.")
                    break
                match = re.search(r"No module named '(\w+)'", r.stderr or "")
                if match:
                    sandbox.run_command(
                        f"{sys.executable} -m pip install --quiet {match.group(1)}",
                        cwd="/app/backend",
                        timeout=60,
                    )
                else:
                    yield self._sse("error", f"Backend import failed:\n{(r.stderr or '')[:300]}")
                    break

            # Extract backend handoff for frontend agent (FULL endpoint info)
            routes_content = sandbox.read_file(f"/app/backend/{spec_folder}/routes.py") or ""
            schemas_content = sandbox.read_file(f"/app/backend/{spec_folder}/schemas.py") or ""

            routes_lines = routes_content.split("\n")
            endpoints = []
            for i, line in enumerate(routes_lines):
                m = re.match(r"@router\.(get|post|put|delete)\s*\(\s*['\"]([^'\"]+)", line.strip())
                if not m:
                    continue
                method = m.group(1).upper()
                raw_path = m.group(2)

                # Path params: {param_name} inside the path
                path_params = re.findall(r"\{(\w+)\}", raw_path)

                # Response type: response_model=List[Xxx] or response_model=Xxx
                response_type = "unknown"
                rm = re.search(r"response_model\s*=\s*List\s*\[\s*(\w+)\s*\]", line)
                if rm:
                    response_type = f"{rm.group(1)}[]"
                else:
                    rm = re.search(r"response_model\s*=\s*(\w+)", line)
                    if rm:
                        response_type = rm.group(1)

                # Query params + body schema: scan function signature (next 20 lines)
                query_params = []
                body_schema = None
                for j in range(i + 1, min(i + 20, len(routes_lines))):
                    sig_line = routes_lines[j]
                    # Query param: name: Optional[type] = Query(
                    qm = re.match(
                        r"\s+(\w+):\s*(?:Optional\[(?:str|int|float|bool)\])\s*=\s*Query\(",
                        sig_line,
                    )
                    if qm and qm.group(1) != "limit":
                        query_params.append(qm.group(1))
                    # Body schema: param: SchemaName,
                    bm = re.match(r"\s+\w+:\s*(\w+(?:Create|Update))\s*,?\s*$", sig_line)
                    if bm:
                        body_schema = bm.group(1)
                    # Stop scanning function when we hit db param or end of signature
                    if "AsyncSession" in sig_line or re.match(r"\s*\)\s*:\s*$", sig_line):
                        break

                endpoints.append(
                    {
                        "method": method,
                        "path": raw_path,
                        "full_url": f"/api{raw_path}",
                        "path_params": path_params,
                        "query_params": query_params,
                        "body_schema": body_schema,
                        "response_type": response_type,
                    }
                )

            entity_types = []
            schemas_detail = {}
            current_cls = None
            for line in schemas_content.split("\n"):
                m_cls = re.match(r"class (\w+)\s*\(", line.strip())
                if m_cls:
                    current_cls = m_cls.group(1)
                    schemas_detail[current_cls] = []
                    if "Response" in current_cls:
                        entity_types.append(current_cls)
                elif current_cls:
                    m_fld = re.match(r"\s+(\w+)\s*:\s*", line)
                    if m_fld:
                        fld_name = m_fld.group(1)
                        if fld_name not in ["model_config", "id", "created_at", "updated_at"]:
                            schemas_detail[current_cls].append(fld_name)

            # Derive suggested pages from endpoints (guarantees ALL views get created)
            entities = {}
            for ep in endpoints:
                entity = ep["path"].strip("/").split("/")[0]
                if entity not in entities:
                    entities[entity] = {"list": None, "create": None, "edit": None, "detail": None}
                method = ep["method"]
                has_params = len(ep["path_params"]) > 0
                has_body = ep["body_schema"] is not None
                if method == "GET" and not has_params:
                    entities[entity]["list"] = ep
                if method == "POST" and has_body:
                    entities[entity]["create"] = ep
                if method == "PUT" and has_params and has_body:
                    entities[entity]["edit"] = ep
                if method == "GET" and has_params:
                    entities[entity]["detail"] = ep

            suggested_pages = [
                {
                    "route": "/",
                    "title": "Dashboard",
                    "type": "dashboard",
                    "description": "Overview with stats cards, recent items, and alerts",
                }
            ]
            for entity, ops in sorted(entities.items()):
                title = entity.replace("-", " ").replace("_", " ").title()
                if ops["list"]:
                    suggested_pages.append(
                        {
                            "route": f"/{entity}",
                            "title": title,
                            "type": "list",
                            "uses_endpoint": ops["list"]["path"],
                        }
                    )
                if ops["create"]:
                    suggested_pages.append(
                        {
                            "route": f"/{entity}/new",
                            "title": f"New {title.rstrip('s')}",
                            "type": "form-create",
                            "uses_endpoint": ops["create"]["path"],
                            "body_schema": ops["create"]["body_schema"],
                            "fields": schemas_detail.get(ops["create"]["body_schema"], []),
                        }
                    )
                if ops["edit"]:
                    suggested_pages.append(
                        {
                            "route": f"/{entity}/:id/edit",
                            "title": f"Edit {title.rstrip('s')}",
                            "type": "form-edit",
                            "uses_endpoint": ops["edit"]["path"],
                            "body_schema": ops["edit"]["body_schema"],
                            "fields": schemas_detail.get(ops["edit"]["body_schema"], []),
                        }
                    )
                if ops["detail"]:
                    suggested_pages.append(
                        {
                            "route": f"/{entity}/:id",
                            "title": f"{title.rstrip('s')} Detail",
                            "type": "detail",
                            "uses_endpoint": ops["detail"]["path"],
                        }
                    )

            handoff_json = json.dumps(
                {
                    "base_url": "/api",
                    "prefix": "/api",
                    "spec_folder": spec_folder,
                    "endpoints": endpoints,
                    "entity_types": entity_types,
                    "schemas_detail": schemas_detail,
                    "total_endpoints": len(endpoints),
                    "suggested_pages": suggested_pages,
                },
                indent=2,
            )

            # ═══════════════════════════════════════════════════════
            # FASE 2: FRONTEND AGENT (clean context, receives JSON handoff)
            # ═══════════════════════════════════════════════════════
            yield self._sse("log", "--- PHASE 2: FRONTEND AGENT ---")
            await asyncio.sleep(0.1)

            frontend_prompt = (
                f"=== TECH STACK AND STYLING (follow this exactly) ===\n{DEFAULT_STEERING}\n\n"
                f"Build the COMPLETE React frontend for: {app_title}\n"
                f"Project title for navbar and browser tab: {app_title}\n\n"
                f"=== FULL-STACK DESIGN (web routes, components, API contracts) ===\n"
                f"Use the web routes and component specs from this design document.\n"
                f"Each web route specifies its path, components, and required states.\n\n"
                f"{design_doc}\n\n"
                f"=== BACKEND API CONTRACT (YOUR SOURCE OF TRUTH) ===\n"
                f"This JSON contains EVERY backend endpoint with its EXACT path, query params,\n"
                f"path params, body schema name, and response type. Use it EXACTLY.\n"
                f"DO NOT invent paths, params, or types not listed here.\n\n"
                f"{handoff_json}\n\n"
                f"=== CRITICAL RULES FOR api.ts ===\n"
                f"1. For each endpoint in the JSON above, create ONE fetch function.\n"
                f"2. PATH: combine the 'prefix' from JSON with the endpoint's 'path'.\n"
                f"   For every endpoint in the JSON, use: request(prefix + path)\n"
                f"   The request() helper prepends API_URL='/api' → full URL built correctly.\n"
                f"3. QUERY PARAMS: ONLY use params from the 'query_params' array in the JSON.\n"
                f'   If query_params is ["status"], send ONLY status.\n'
                f"   Do NOT invent Spanish params (leida, tamano_pagina, dias_maximo, etc.).\n"
                f"4. PATH PARAMS: if 'path_params' has [\"product_id\"], pass it as a function arg.\n"
                f"5. BODY: if 'body_schema' is \"ProductCreate\", use JSON.stringify(data).\n"
                f"6. RESPONSE: if 'response_type' is \"ProductResponse[]\", use ProductResponse[].\n"
                f"   List endpoints return RAW ARRAYS. NOT wrapped in {{ items: [] }}.\n"
                f"7. NEVER use localhost:8000. NEVER import from './'.\n\n"
                f"=== PAGES TO CREATE (strict order) ===\n"
                f"STEP 1 (REQUIRED): Create ALL 'form-create' and 'form-edit' pages FIRST.\n"
                f"  Use the 'body_schema' fields from the JSON as form inputs.\n"
                f"  These are NOT optional — every form-create/form-edit MUST be created.\n"
                f"STEP 2: Create 'list', 'detail', and 'dashboard' pages.\n"
                f"Page types:\n"
                f"  'dashboard'  → overview with stats cards + alerts panel\n"
                f"  'list'       → table/cards with search, filter, loading/empty/error states\n"
                f"  'form-create'→ REQUIRED. Form with all body_schema fields + validation\n"
                f"  'form-edit'  → REQUIRED. Pre-filled via GET, saves via PUT + body_schema\n"
                f"  'detail'     → view with tabs for info/history/adjustments\n\n"
                f"=== SPEC REQUIREMENTS ===\n{reqs[:3000]}\n\n"
                f"Scaffolding (Vite + Tailwind + deps) is ALREADY DONE.\n"
                f"The project is at /app/frontend/ with vite.config.ts, index.css,\n"
                f"tailwind.config.js, postcss.config.js, and index.html already configured.\n"
                f"DO NOT run create-vite or npm install again.\n"
                f"Generate: api.ts → components → pages → App.tsx\n"
                f'App.tsx navbar MUST use EXACT title: "{app_title}"\n'
                f"DO NOT stop until all frontend files are created."
            )
            async for event in frontend_agent.astream_events(
                {"messages": [HumanMessage(content=frontend_prompt)]},
                config={"recursion_limit": 160},
                version="v2",
            ):
                sse = await self._stream_event(event)
                if sse:
                    yield sse
            yield self._sse("log", "Frontend agent completed.")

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

            # Wait for servers to be ready (retry loop, no fixed sleep waste)
            yield self._sse("log", "--- Waiting for servers to be ready ---")
            for attempt in range(4):
                await asyncio.sleep(2)
                try:
                    r = sandbox.run_command(
                        f"curl -s -m 2 -o /dev/null -w '%{{http_code}}' http://127.0.0.1:{frontend_port}",
                        cwd="/app", timeout=3,
                    )
                    if "200" in (r.stdout or ""):
                        yield self._sse("log", f"Frontend ready on port {frontend_port}.")
                        break
                except Exception:
                    pass
                if attempt < 3:
                    yield self._sse("log", f"Waiting for servers (attempt {attempt + 1}/4)...")
            else:
                yield self._sse("log", "Servers may still be starting. Continuing with verification.")

            # ─── SELF-VERIFY: Linters → errors → agent fixes (SWE-agent pattern) ───
            yield self._sse("log", "--- Running linters and verifying servers ---")
            await asyncio.sleep(0.1)

            linter_report = self._collect_linter_errors(sandbox, backend_port, frontend_port)
            if not linter_report:
                yield self._sse("log", "All checks passed. No errors found.")
            else:
                yield self._sse("log", "Linter found issues. Agent will fix them...")
                await asyncio.sleep(0.1)

                for _ in range(2):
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
                        system_prompt=(
                            "Fix REAL errors ONE at a time. Be conservative. "
                            "Use edit_file for TARGETED fixes (changing a single line). "
                            "Use write_file ONLY for creating new files that are missing. "
                            "If [vite] says file missing: CREATE it with write_file. "
                            "CRITICAL — you are FORBIDDEN from using: run_command, npm, npx, "
                            "vite, curl, node. These commands DO NOT work in the sandbox. "
                            "CRITICAL — do NOT modify: package.json, vite.config.ts, "
                            "tailwind.config.js, postcss.config.js, tsconfig.json, "
                            "index.html, main.tsx. These files are already correct. "
                            "Only use: edit_file, write_file, read_file, list_files. "
                            "Do NOT rewrite entire files for small fixes. "
                            "A false positive fix is WORSE than a missed error. "
                            "If you're not 100% certain, SKIP it."
                        ),
                    )
                    async for sse in self._run_step(verify_agent, verify_msg, recursion_limit=40):
                        yield sse
                    await asyncio.sleep(1)

                    linter_report = self._collect_linter_errors(
                        sandbox, backend_port, frontend_port
                    )
                    if not linter_report:
                        yield self._sse("log", "All errors fixed.")
                        break

            # ═══════════════════════════════════════════════════════
            # FASE 4: MAPPING & AUTO-PUSH TO GITHUB
            # ═══════════════════════════════════════════════════════
            yield self._sse("log", "--- PHASE 4: PACKAGING & PUSHING TO GITHUB ---")
            await asyncio.sleep(0.1)

            # Ensure backend requirements.txt exists in sandbox
            if not sandbox.read_file("/app/backend/requirements.txt"):
                req_content = (
                    "fastapi[standard]>=0.115.0\n"
                    "uvicorn[standard]>=0.34.0\n"
                    "sqlalchemy>=2.0.0\n"
                    "aiosqlite>=0.20.0\n"
                    "pydantic>=2.10.0\n"
                )
                sandbox.write_file("/app/backend/requirements.txt", req_content)

            raw_files = sandbox.get_all_files("/app")
            mapped_files = []
            for item in raw_files:
                p = item["path"]
                if p.startswith("docs/") or p in ["bg_out.log", "bg_err.log"]:
                    continue
                if p.startswith("backend/") or p.startswith("frontend/"):
                    mapped_files.append({"path": f"src/{p}", "content": item["content"]})
                else:
                    mapped_files.append({"path": p, "content": item["content"]})

            safe_name = re.sub(r"[^a-zA-Z0-9-]", "-", project.name.lower()).strip("-")
            backend_svc_name = f"{safe_name}-backend"
            frontend_svc_name = f"{safe_name}-frontend"

            render_yaml = RENDER_YAML_TEMPLATE.format(
                backend_service_name=backend_svc_name,
                frontend_service_name=frontend_svc_name,
            )
            mapped_files.append({"path": "render.yaml", "content": render_yaml})
            mapped_files.append({"path": ".gitignore", "content": GITIGNORE_TEMPLATE})

            target_repo = request.repo_name
            if not target_repo:
                try:
                    p_data = client.table("projects").select("*").eq("id", project_id).execute()
                    if p_data and p_data.data:
                        row = p_data.data[0]
                        target_repo = (
                            row.get("github_repo") or row.get("repo_name") or row.get("repository")
                        )
                except Exception:
                    pass

            if not target_repo:
                try:
                    from app.modules.github.service import GitHubService

                    gh_svc = GitHubService()
                    status = gh_svc.get_status(access_token, user_id)
                    if status.connected and status.username:
                        target_repo = f"{status.username}/{safe_name}"
                except Exception:
                    pass

            push_info = None
            if target_repo:
                try:
                    yield self._sse("log", f"Pushing mapped code to GitHub repo: {target_repo}...")
                    from app.modules.github.schemas import GitFile, GitPushRequest
                    from app.modules.github.service import GitHubService

                    gh_svc = GitHubService()

                    git_files = [
                        GitFile(path=f["path"], content=f["content"]) for f in mapped_files
                    ]
                    push_req = GitPushRequest(
                        repo_name=target_repo,
                        branch="main",
                        message=f"feat: generated code for spec '{spec_name}' [KOSMO]",
                        files=git_files,
                    )
                    push_info = gh_svc.push_files(access_token, user_id, push_req)
                    yield self._sse(
                        "log",
                        f"GitHub Push Successful! Commit: {push_info.get('commit_sha', '')[:7]}",
                    )
                except Exception as push_err:
                    yield self._sse("log", f"GitHub Push Notice: {str(push_err)[:150]}")
            else:
                yield self._sse(
                    "log", "GitHub repo not specified or GitHub not connected. Code mapped locally."
                )

            generation_success = True

            yield self._sse(
                "done",
                "Environment ready and code pushed to GitHub with Render deployment configuration.",
                preview_url=f"http://localhost:{frontend_port}",
                backend_url=f"http://localhost:{backend_port}/docs",
                github_repo=target_repo,
                commit_url=push_info.get("commit_url") if push_info else None,
            )

        except Exception as e:
            yield self._sse("error", str(e))
        finally:
            if not generation_success and sandbox is not None:
                sandbox.cleanup()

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
                cwd="/app/frontend",
                timeout=60,
            )
            for line in (r.stdout or "").strip().split("\n"):
                if "error TS" not in line:
                    continue
                m = _re.match(r"^(.+?)\((\d+),\d+\):\s+error\s+TS\d+:\s+(.+)", line)
                if m:
                    fp, ln, msg = m.group(1), int(m.group(2)), m.group(3)
                    full_path = f"/app/frontend/{fp}"
                    ctx = _read_context(full_path, ln)
                    errors.append(f"[tsc] {fp}:{ln}\n  Message: {msg}\n  Context:\n{ctx}")
            if len(errors) >= 20:
                errors = errors[:20]
        except Exception:
            pass

        # ─── FRONTEND: api.ts path verification (unified check) ───
        try:
            spec_folder = getattr(self, "_spec_folder", "")
            if spec_folder:
                routes_txt = sandbox.read_file(f"/app/backend/{spec_folder}/routes.py") or ""
                api_ts = sandbox.read_file("/app/frontend/src/services/api.ts") or ""

                backend_patterns = set()
                for line in routes_txt.split("\n"):
                    m = _re.match(r"@router\.\w+\s*\(\s*['\"]([^'\"]+)", line.strip())
                    if m:
                        raw_p = m.group(1).split("?")[0].rstrip("/")
                        norm_p = _re.sub(r"\{[^}]+\}", "{param}", raw_p)
                        backend_patterns.add(norm_p)

                all_paths = _re.findall(r"""request<[^>]+>\s*\(\s*['\"`]([^'\"`]+)""", api_ts)
                wrong = []
                for p in all_paths:
                    clean = p.strip()
                    if clean.startswith(f"/{spec_folder}/"):
                        clean = clean[len(f"/{spec_folder}/") :]
                    elif clean.startswith(f"/api/{spec_folder}/"):
                        clean = clean[len(f"/api/{spec_folder}/") :]
                    clean = clean.split("?")[0].rstrip("/")
                    norm_clean = _re.sub(r"\$\{[^}]+\}", "{param}", clean)
                    norm_clean = _re.sub(r"\{[^}]+\}", "{param}", norm_clean)
                    if norm_clean and norm_clean not in backend_patterns:
                        wrong.append(p)

                if wrong:
                    errors.append(
                        f"[api-paths] Paths in api.ts NOT found in routes.py.\n"
                        f"  Wrong paths: {wrong[:5]}\n"
                        f"  Valid from routes.py: {sorted(backend_patterns)[:10]}\n"
                        f"  FIX: make api.ts paths match routes.py route patterns."
                    )

                spanish_params = [
                    "leida",
                    "tamano_pagina",
                    "dias_maximo",
                    "pagina",
                    "por_pagina",
                    "ordenar_por",
                    "direccion",
                ]
                for sp in spanish_params:
                    if sp in api_ts:
                        errors.append(
                            f"[api-params] Invented Spanish query param '{sp}' in api.ts.\n"
                            f"  FIX: use only params from routes.py."
                        )
                        break
        except Exception:
            pass

        # ─── FRONTEND: health check ───
        try:
            r = sandbox.run_command(
                f"curl -s -m 3 -o /dev/null -w '%{{http_code}}' http://127.0.0.1:{frontend_port}",
                cwd="/app",
                timeout=5,
            )
            if "200" not in (r.stdout or ""):
                errors.append(f"[frontend] Not responding on :{frontend_port}")
        except Exception:
            errors.append(f"[frontend] Not responding on :{frontend_port}")

        # ─── BACKEND: flake8 ───
        try:
            r = sandbox.run_command(
                "python -m flake8 --select=E,F --max-line-length=120 /app/backend/",
                cwd="/app",
                timeout=30,
            )
            for line in (r.stdout or "").strip().split("\n"):
                if not line.strip():
                    continue
                m = _re.match(r"^(.+?):(\d+):\d+:\s+(.+)", line)
                if m:
                    fp, ln, msg = m.group(1), int(m.group(2)), m.group(3)
                    ctx = _read_context(fp, ln)
                    errors.append(f"[flake8] {fp}:{ln}\n  Message: {msg}\n  Context:\n{ctx}")
        except Exception:
            pass

        # ─── BACKEND: health check ───
        try:
            r = sandbox.run_command(
                f"curl -s -m 3 http://127.0.0.1:{backend_port}/api/health",
                cwd="/app",
                timeout=5,
            )
            if not r.stdout or '"status":"ok"' not in r.stdout.replace(" ", ""):
                errors.append(f"[backend] Health check FAILED on :{backend_port}")
        except Exception:
            errors.append(f"[backend] Health check FAILED on :{backend_port}")

        if not errors:
            return ""
        return "LINTER ERRORS (fix ALL, frontend first):\n\n" + "\n\n".join(errors[:8])

    async def _stream_event(self, event: dict) -> str | None:
        """Convert an astream_events event into SSE string. Returns None for uninteresting events."""
        kind = event["event"]
        if kind == "on_chat_model_stream":
            chunk = event["data"]["chunk"]
            if getattr(chunk, "content", None):
                msg = chunk.content.replace("\n", "\\n").replace("\r", "")
                if msg:
                    return self._sse("stream", msg)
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
            return self._sse("log", f"Tool: {name}{detail}")
        elif kind == "on_tool_end":
            output = str(event.get("data", {}).get("output", ""))
            if "ERROR" in output or "Error" in output:
                short = output[:200].replace("\n", " ")
                return self._sse("error", f"Tool error: {short}")
        return None

    @staticmethod
    def _summarize_python(content: str) -> str:
        """Extract class/function signatures + field names to reduce tokens."""
        import re as _re

        lines = []
        for line in content.split("\n"):
            stripped = line.strip()
            if _re.match(r"^(class |def )", stripped):
                lines.append(stripped.rstrip(":"))
            elif _re.match(r"^\s+\w+\s*=", stripped) and "Column" in stripped:
                m = _re.match(r"\s+(\w+)\s*=", stripped)
                if m:
                    lines.append(f"    {m.group(1)}")
        return "\n".join(lines) if lines else content[:500]

    async def _run_step(self, agent, prompt: str, recursion_limit: int = 250):
        """Execute one incremental step. Yields SSE events."""
        effective_limit = max(recursion_limit, 250)
        await asyncio.sleep(1)  # Space out API calls
        try:
            async for event in agent.astream_events(
                {"messages": [("user", prompt)]},
                config={"recursion_limit": effective_limit},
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
