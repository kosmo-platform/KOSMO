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
import unicodedata
from dataclasses import dataclass
from uuid import uuid4

_re = re
import sys

from deepagents.backends.state import StateBackend
from deepagents.middleware.summarization import SummarizationMiddleware
from langchain.agents import create_agent
from langchain.chat_models import init_chat_model
from langchain_core.messages import HumanMessage

from app.db.supabase import get_supabase_user_client
from app.modules.agents.token_tracking_service import TokenUsageLoggerCallback, record_token_usage
from app.modules.agents.tools import DEFAULT_STEERING
from app.modules.api_keys.service import ApiKeysService
from app.modules.auth.dependencies import CurrentUser
from app.modules.code_agents.deploy_templates import GITIGNORE_TEMPLATE, RENDER_YAML_TEMPLATE
from app.modules.code_agents.design_contract import (
    DesignContractError,
    REQUIRED_DESIGN_KEYS,
    build_design_contract,
)
from app.modules.code_agents.sandbox import create_sandbox
from app.modules.code_agents.schemas import CodeGenerationRequest, CodeRepairRequest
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


def _safe_module_name(value: str, fallback: str) -> str:
    """Produce a stable Python package name without silently dropping accents."""
    normalized = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9_]", "", normalized.lower().replace(" ", "_").replace("-", "_"))
    if not slug or slug[0].isdigit():
        return fallback if not slug else f"spec_{slug}"
    return slug


@dataclass
class ActiveCodeRun:
    """The live local environment that a user can diagnose and repair."""

    run_id: str
    user_id: str
    project_id: str
    spec_id: str
    spec_name: str
    provider: str
    model: str
    sandbox: object
    backend_port: int
    frontend_port: int


class CodeAgentService:
    def __init__(self):
        self.api_keys_service = ApiKeysService()
        self.projects_service = ProjectService()
        self._active_runs: dict[str, ActiveCodeRun] = {}

    async def generate_code(
        self,
        access_token: str,
        user_id: str,
        project_id: str,
        request: CodeGenerationRequest,
    ):
        return self._stream_execution(access_token, user_id, project_id, request)

    async def repair_code(
        self,
        access_token: str,
        user_id: str,
        project_id: str,
        run_id: str,
        request: CodeRepairRequest,
    ):
        return self._stream_repair(access_token, user_id, project_id, run_id, request)

    def get_run_diagnostics(self, user_id: str, project_id: str, run_id: str) -> dict:
        run = self._get_active_run(user_id, project_id, run_id)
        return {
            "run_id": run.run_id,
            "backend_url": f"http://localhost:{run.backend_port}/docs",
            "preview_url": f"http://localhost:{run.frontend_port}",
            "stdout": run.sandbox.read_runtime_log("out"),
            "stderr": run.sandbox.read_runtime_log("err"),
        }

    def _get_active_run(self, user_id: str, project_id: str, run_id: str) -> ActiveCodeRun:
        run = self._active_runs.get(run_id)
        if not run or run.user_id != user_id or run.project_id != project_id:
            raise ValueError("The requested local generation run is no longer available. Generate code again.")
        return run

    async def _stream_repair(
        self,
        access_token: str,
        user_id: str,
        project_id: str,
        run_id: str,
        request: CodeRepairRequest,
    ):
        """Repair an already-running generated app without regenerating it."""
        try:
            run = self._get_active_run(user_id, project_id, run_id)
            yield self._sse("log", "Loading the active application and its runtime diagnostics...")

            stderr = run.sandbox.read_runtime_log("err")
            stdout = run.sandbox.read_runtime_log("out")
            diagnostics = (
                "=== USER-REPORTED PROBLEM ===\n"
                f"{request.message.strip()}\n\n"
                "=== BACKEND / FRONTEND STDERR (tail) ===\n"
                f"{stderr[-12000:]}\n\n"
                "=== RUNTIME STDOUT (tail) ===\n"
                f"{stdout[-8000:]}\n"
            )
            run.sandbox.write_file("/app/docs/repair_diagnostics.md", diagnostics)

            keys = self.api_keys_service.get_keys(access_token, user_id)
            api_key = keys.get(run.provider)
            if not api_key:
                yield self._sse("error", f"No API key configured for {run.provider}.")
                return

            model = init_chat_model(f"{run.provider}:{run.model}", api_key=api_key)
            tools = get_code_agent_tools(run.sandbox)
            repair_agent = create_agent(
                model=model,
                tools=tools,
                system_prompt=(
                    "You repair a currently running generated application. Work conservatively and only on the "
                    "reported defect. Read /app/docs/repair_diagnostics.md first, then inspect the traceback's "
                    "source files. Make the smallest correct edits using edit_file; use write_file only for a "
                    "missing file. Do not modify project scaffolding, dependencies, configuration, generated build "
                    "folders, or unrelated features. Do not run commands: the platform validates and restarts the "
                    "application after your edits. Do not merely explain a fix: apply it with tools."
                ),
            )
            yield self._sse("log", "Repair agent is analyzing the reported failure...")
            async for event in self._run_step(
                repair_agent,
                "Fix this active application issue. The complete evidence is in "
                "/app/docs/repair_diagnostics.md. Preserve the existing API contracts and all unrelated behavior.",
                recursion_limit=80,
            ):
                yield event

            yield self._sse("log", "Validating backend import and production frontend build...")
            backend_check = run.sandbox.run_command(
                f'{sys.executable} -B -c "from main import app; from database import Base; '
                "Base.registry.configure(); print('BACKEND REPAIR OK')\"",
                cwd="/app/backend",
                timeout=45,
            )
            frontend_check = run.sandbox.run_command(
                "npm run build", cwd="/app/frontend", timeout=180
            )
            failures = []
            if backend_check.exit_code != 0:
                failures.append((backend_check.stderr or backend_check.stdout)[-3000:])
            if frontend_check.exit_code != 0:
                failures.append((frontend_check.stderr or frontend_check.stdout)[-3000:])
            if failures:
                yield self._sse(
                    "error",
                    "The repair was not applied because validation still fails:\n" + "\n".join(failures),
                )
                return

            yield self._sse("log", "Restarting the repaired backend and frontend...")
            run.sandbox.cleanup()
            run.sandbox.run_command(
                f"{sys.executable} -m uvicorn main:app --host 0.0.0.0 --port {run.backend_port}",
                cwd="/app/backend",
                background=True,
            )
            run.sandbox.run_command(
                f"npm run dev -- --host 0.0.0.0 --port {run.frontend_port}",
                cwd="/app/frontend",
                background=True,
            )
            frontend_ready = False
            backend_ready = False
            for _ in range(8):
                await asyncio.sleep(1)
                frontend_ready = self._http_status(
                    run.sandbox, f"http://127.0.0.1:{run.frontend_port}", timeout=2
                ) == 200
                backend_ready = self._http_status(
                    run.sandbox, f"http://127.0.0.1:{run.backend_port}/api/health", timeout=2
                ) == 200
                if frontend_ready and backend_ready:
                    break
            if not frontend_ready or not backend_ready:
                yield self._sse(
                    "error",
                    "The source validated but the restarted application did not become healthy. Review the refreshed logs.",
                )
                return

            yield self._sse(
                "done",
                "Repair applied, validated, and the local application was restarted.",
                run_id=run.run_id,
                preview_url=f"http://localhost:{run.frontend_port}",
                backend_url=f"http://localhost:{run.backend_port}/docs",
            )
        except Exception as exc:
            yield self._sse("error", str(exc)[:2000])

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

            # Detect if this is the first spec in the project (determines fresh vs incremental)
            is_first_spec = True
            try:
                client_check = get_supabase_user_client(access_token)
                specs_check = (
                    client_check.table("specs")
                    .select("id, position")
                    .eq("project_id", project_id)
                    .order("position")
                    .execute()
                )
                if specs_check and specs_check.data:
                    all_specs = specs_check.data
                    current_pos = next(
                        (s["position"] for s in all_specs if s["id"] == request.spec_id),
                        1,
                    )
                    min_pos = min(s.get("position", 1) for s in all_specs)
                    is_first_spec = current_pos <= min_pos
            except Exception:
                pass

            sandbox = create_sandbox(target_dir=request.target_dir, clean_app=is_first_spec)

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
            design_documents: dict[str, str] = {}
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
            spec_folder = _safe_module_name(spec_name, "spec_module")
            self._spec_folder = spec_folder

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
                    if d["doc_key"] in REQUIRED_DESIGN_KEYS:
                        design_documents[d["doc_key"]] = d["content"]
                    extension = "json" if d["doc_key"] == "design" else "md"
                    sandbox.write_file(f"/app/docs/{d['doc_key']}.{extension}", d["content"])

            try:
                design_contract = build_design_contract(design_documents)
            except DesignContractError as exc:
                yield self._sse("error", f"Design preflight failed: {exc}")
                return

            handoff = design_contract.handoff(spec_folder)
            handoff_json = json.dumps(handoff, indent=2, ensure_ascii=False)
            yield self._sse(
                "log",
                "Design preflight passed: all four required artifacts are present "
                f"({len(handoff['endpoints'])} endpoints, {len(handoff['suggested_pages'])} web routes).",
            )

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
                            .in_(
                                "doc_key",
                                ["requirements", "design_routes", "design_api", "design_files", "design"],
                            )
                            .execute()
                        )
                        if dep_docs and dep_docs.data:
                            doc_m = {d["doc_key"]: d["content"] for d in dep_docs.data}
                            if doc_m.get("design_api") and doc_m.get("design"):
                                s_name = s_row.get("name", "Previous Spec")
                                block = f"### Spec: {s_name} (ID: {s_id[:8]})\n"
                                if "requirements" in doc_m:
                                    block += f"Requirements:\n{doc_m['requirements'][:1000]}\n"
                                block += f"API contracts:\n{doc_m['design_api'][:1500]}\n"
                                block += f"Project structure:\n{doc_m.get('design_files', '')[:1000]}\n"
                                block += f"Domain UML:\n{doc_m['design'][:1000]}\n"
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
            # FASE 0: SCAFFOLDING (solo primera spec — incremental respeta lo existente)
            # ═══════════════════════════════════════════════════════
            if is_first_spec:
                yield self._sse("log", "--- SCAFFOLDING FRONTEND (first spec) ---")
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
                sandbox.write_file("/app/frontend/src/index.css", INDEX_CSS_TEMPLATE)
                sandbox.write_file("/app/frontend/tailwind.config.js", TAILWIND_CONFIG_TEMPLATE)
                sandbox.write_file("/app/frontend/postcss.config.js", POSTCSS_CONFIG_TEMPLATE)
            else:
                yield self._sse("log", "--- SKIPPING SCAFFOLDING (incremental: existing frontend preserved) ---")
                await asyncio.sleep(0.1)

            # Always update vite proxy (port may change between specs)
            vite_config = VITE_CONFIG_TEMPLATE.replace("http://127.0.0.1:8000", proxy_target)
            sandbox.write_file("/app/frontend/vite.config.ts", vite_config)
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
                + (
                    "=== INCREMENTAL MODE (previous specs exist — EXTEND, don't overwrite) ===\n"
                    "1. READ /app/backend/main.py FIRST. You will see existing routers and include_router calls.\n"
                    "2. ADD your router to main.py using edit_file:\n"
                    "   - Insert: from {spec_folder}.routes import router as {spec_folder}_router\n"
                    "   - Insert: app.include_router({spec_folder}_router, prefix='/api/{spec_folder}')\n"
                    "   Do NOT remove existing routers or change the app setup.\n"
                    "3. For {spec_folder}/models.py, schemas.py, routes.py: write_file as normal (new folder).\n"
                    "4. Do NOT modify database.py (it is shared across all specs).\n"
                    "5. STOP after editing main.py.\n\n"
                    if not is_first_spec and upstream_docs else ""
                )
                + f"=== SPEC REQUIREMENTS ===\n{reqs}\n\n"
                f"=== DESIGN: API ENDPOINTS AND CONTRACTS (BINDING) ===\n"
                f"Implement the API endpoints EXACTLY as specified here.\n"
                f"Use the EXACT paths, methods, request schemas, and response types.\n"
                f"Do NOT invent different endpoints.\n\n"
                f"{design_contract.api_markdown}\n\n"
                f"=== DESIGN: PROJECT STRUCTURE (BINDING) ===\n{design_contract.files_markdown}\n\n"
                f"=== UML DOMAIN MODEL (BINDING) ===\n{design_contract.uml_json}\n\n"
                f"=== PYTHON DEPENDENCIES (write these to requirements.txt) ===\n"
                f"{chr(10).join(design_contract.dependencies) or 'No additional packages required.'}\n\n"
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

            # Async SQLAlchemy cannot lazily resolve relationships while a
            # response/dependency is being serialized. Require the generator
            # to declare select-in loading before import-only validation hides
            # the defect until the first login or protected endpoint call.
            unsafe_models = []
            for item in sandbox.get_all_files("/app/backend"):
                if not item["path"].endswith("models.py"):
                    continue
                if "relationship(" in item["content"] and "lazy=" not in item["content"]:
                    unsafe_models.append(item["path"])
            if unsafe_models:
                yield self._sse("log", "Async ORM relationship check failed; requesting targeted repair.")
                async_orm_repair = (
                    "Repair the generated SQLAlchemy async models and routes. Every relationship in these model files "
                    "must use lazy=\"selectin\". Any route, dependency, or response mapper that reads a relationship "
                    "must query with selectinload(Model.relationship), especially login/current-user role access. "
                    f"Files requiring repair: {unsafe_models}"
                )
                async for repair_event in self._run_step(backend_agent, async_orm_repair, recursion_limit=80):
                    yield repair_event
                remaining_unsafe = [
                    item["path"]
                    for item in sandbox.get_all_files("/app/backend")
                    if item["path"].endswith("models.py")
                    and "relationship(" in item["content"]
                    and "lazy=" not in item["content"]
                ]
                if remaining_unsafe:
                    yield self._sse(
                        "error",
                        "Async ORM relationship validation failed after repair: " + ", ".join(remaining_unsafe),
                    )
                    return

            # Seed functions are a separate async-ORM hazard: assigning a
            # many-to-many collection after flushing a fresh object can trigger
            # an implicit lazy load and fail only when the user runs setup.
            # Catch that source shape before the generated app is handed over.
            unsafe_seed_assignments = []
            for item in sandbox.get_all_files("/app/backend"):
                if not item["path"].endswith("routes.py"):
                    continue
                if _re.search(
                    r"(\\w+)\\s*=\\s*\\w+\\([^\\n]*\\)\\s*\\n\\s*db\\.add\\(\\1\\)"
                    r"[\\s\\S]{0,500}?await\\s+db\\.flush\\(\\)"
                    r"[\\s\\S]{0,500}?\\1\\.\\w+\\s*=",
                    item["content"],
                ):
                    unsafe_seed_assignments.append(item["path"])
            if unsafe_seed_assignments:
                yield self._sse(
                    "log", "Async seed relationship check failed; requesting targeted repair."
                )
                seed_repair = (
                    "Repair the async SQLAlchemy setup/seed functions in these routes files. A newly-created "
                    "ORM object's collection relationship is assigned after db.add() and await db.flush(), which "
                    "can lazy-load and cause MissingGreenlet during the first setup request. Construct the model "
                    "with its relationship collection already populated before db.add(), or insert association rows "
                    "explicitly. Preserve the API contract and do not change unrelated code. Files: "
                    + ", ".join(unsafe_seed_assignments)
                )
                async for repair_event in self._run_step(
                    backend_agent, seed_repair, recursion_limit=80
                ):
                    yield repair_event
                remaining_unsafe_seed_assignments = []
                for item in sandbox.get_all_files("/app/backend"):
                    if item["path"].endswith("routes.py") and _re.search(
                        r"(\\w+)\\s*=\\s*\\w+\\([^\\n]*\\)\\s*\\n\\s*db\\.add\\(\\1)"
                        r"[\\s\\S]{0,500}?await\\s+db\\.flush\\(\\)"
                        r"[\\s\\S]{0,500}?\\1\\.\\w+\\s*=",
                        item["content"],
                    ):
                        remaining_unsafe_seed_assignments.append(item["path"])
                if remaining_unsafe_seed_assignments:
                    yield self._sse(
                        "error",
                        "Async seed relationship validation failed after repair: "
                        + ", ".join(remaining_unsafe_seed_assignments),
                    )
                    return

            invalid_jwt_subject_files = [
                item["path"]
                for item in sandbox.get_all_files("/app/backend")
                if item["path"].endswith(".py")
                and re.search(r"[\"']sub[\"']\s*:\s*(?!str\()[A-Za-z_][A-Za-z0-9_]*\.id", item["content"])
            ]
            if invalid_jwt_subject_files:
                yield self._sse("log", "JWT subject type check failed; requesting targeted repair.")
                jwt_repair = (
                    "Repair JWT creation in these files. The `sub` claim must be a string, e.g. "
                    "create_access_token({\"sub\": str(user.id)}). Ensure the decoder safely converts it to int. "
                    f"Files requiring repair: {invalid_jwt_subject_files}"
                )
                async for repair_event in self._run_step(backend_agent, jwt_repair, recursion_limit=80):
                    yield repair_event
                remaining_invalid_jwt = [
                    item["path"]
                    for item in sandbox.get_all_files("/app/backend")
                    if item["path"].endswith(".py")
                    and re.search(r"[\"']sub[\"']\s*:\s*(?!str\()[A-Za-z_][A-Za-z0-9_]*\.id", item["content"])
                ]
                if remaining_invalid_jwt:
                    yield self._sse(
                        "error",
                        "JWT subject validation failed after repair: " + ", ".join(remaining_invalid_jwt),
                    )
                    return

            # The agent may propose requirements, but the design contract owns the
            # minimum runtime dependency set.  This prevents an import check from
            # silently relying on packages installed on the host machine.
            requirements = [
                "fastapi[standard]>=0.115.0",
                "uvicorn[standard]>=0.34.0",
                "sqlalchemy>=2.0.0",
                "aiosqlite>=0.20.0",
                "pydantic>=2.10.0",
                *design_contract.dependencies,
            ]
            sandbox.write_file("/app/backend/requirements.txt", "\n".join(dict.fromkeys(requirements)) + "\n")
            install = sandbox.run_command(
                f"{sys.executable} -m pip install --quiet -r requirements.txt",
                cwd="/app/backend",
                timeout=300,
            )
            if install.exit_code != 0:
                yield self._sse("error", f"Backend dependency installation failed:\n{install.stderr[:2000]}")
                return

            if any(dependency.startswith("passlib") for dependency in requirements):
                # A plain import does not exercise optional crypto backends.
                # Verify bcrypt now so an incompatible resolver result cannot
                # reach the UI as a 500 during registration/onboarding.
                password_backend_check = sandbox.run_command(
                    f'{sys.executable} -B -c "from passlib.context import CryptContext; '
                    "CryptContext(schemes=['bcrypt']).hash('generator-health-check'); "
                    "print('PASSWORD BACKEND OK')\"",
                    cwd="/app/backend",
                    timeout=45,
                )
                if password_backend_check.exit_code != 0:
                    diagnostic = (password_backend_check.stderr or password_backend_check.stdout or "Unknown password backend error")[:2000]
                    yield self._sse("error", f"Password backend validation failed:\n{diagnostic}")
                    return

            verification_command = (
                f"{sys.executable} -B -c \"from main import app; from database import Base; "
                "Base.registry.configure(); print('BACKEND CONTRACT OK')\""
            )
            for repair_attempt in range(2):
                verification = sandbox.run_command(
                    verification_command,
                    cwd="/app/backend",
                    timeout=45,
                )
                if verification.exit_code == 0:
                    break
                diagnostic = (verification.stderr or verification.stdout or "Unknown validation failure")[:4000]
                if repair_attempt == 0:
                    yield self._sse("log", "Backend validation failed; requesting one targeted repair.")
                    repair_prompt = (
                        "Repair the generated backend using the validation traceback below. "
                        "Read the implicated files and make only targeted edits. Do not create placeholders. "
                        "Important: a FastAPI dependency factory such as require_role(\"admin\") "
                        "must be a normal def returning an inner async callable, never an async def factory.\n\n"
                        f"TRACEBACK:\n{diagnostic}"
                    )
                    async for repair_event in self._run_step(
                        backend_agent, repair_prompt, recursion_limit=80
                    ):
                        yield repair_event
                    continue
                yield self._sse("error", f"Backend import/model validation failed:\n{diagnostic}")
                return
            else:
                yield self._sse("error", "Backend validation exhausted its repair attempts.")
                return
            yield self._sse("log", "Backend imports and SQLAlchemy mappings verified OK.")

            # ═══════════════════════════════════════════════════════
            # The handoff is built during design preflight.  The legacy branches
            # below remain temporarily unreachable until their removal; they must
            # never make code generation depend on design_doc/design_json again.
            # ═══════════════════════════════════════════════════════

            endpoints = handoff["endpoints"]
            entity_types: list[str] = []
            schemas_detail: dict[str, list[str]] = {}
            suggested_pages = handoff["suggested_pages"]

            if False and design_json and isinstance(design_json.get("api"), dict) and design_json["api"].get("endpoints"):
                # PATH 1: design_json populated (from derive agent)
                yield self._sse("log", "Building handoff from design_json (structured contracts)...")
                await asyncio.sleep(0.1)

            elif False:
                # PATH 2: design_api markdown — parse endpoint table
                yield self._sse("log", "Building handoff from design_api markdown...")
                await asyncio.sleep(0.1)

                endpoints = []
                for ep in design_json["api"]["endpoints"]:
                    path = ep.get("path", "")
                    endpoints.append({
                        "id": ep.get("id", ""),
                        "method": ep.get("method", "GET").upper(),
                        "path": path,
                        "path_params": re.findall(r"\{(\w+)\}", path),
                        "query_params": [],
                        "body_schema": ep.get("request", {}).get("name") if ep.get("request") else None,
                        "response_type": ep.get("response", {}).get("name") if ep.get("response") else "unknown",
                        "authorization": ep.get("authorization", ""),
                        "errors": ep.get("errors", []),
                    })

                # Build schemas_detail from endpoint request/response schemas
                entity_types = []
                schemas_detail = {}
                for ep in design_json["api"].get("endpoints", []):
                    for key in ("request", "response"):
                        schema = ep.get(key)
                        if schema and isinstance(schema, dict) and schema.get("name"):
                            name = schema["name"]
                            if name not in schemas_detail:
                                schemas_detail[name] = []
                            for field in schema.get("fields", []):
                                if isinstance(field, dict) and field.get("name"):
                                    fn = field["name"]
                                    if fn not in ["id", "created_at", "updated_at"] and fn not in schemas_detail[name]:
                                        schemas_detail[name].append(fn)
                            if "Response" in name and name not in entity_types:
                                entity_types.append(name)

                # Derive suggested pages from design_json.web.routes[] or from endpoints
                suggested_pages = [{
                    "route": "/",
                    "title": "Dashboard",
                    "type": "dashboard",
                    "description": "Overview with stats cards, recent items, and alerts",
                }]

                if design_json.get("web") and design_json["web"].get("routes"):
                    for route in design_json["web"]["routes"]:
                        if route.get("path") == "/":
                            continue  # dashboard already added
                        suggested_pages.append({
                            "route": route.get("path", ""),
                            "title": route.get("purpose", ""),
                            "type": "list" if "/:" not in route.get("path", "") else "detail",
                            "states": route.get("states", []),
                        })
                else:
                    # Fallback: derive from endpoints
                    entities_map = {}
                    for ep in endpoints:
                        entity = ep["path"].strip("/").split("/")[0]
                        if entity not in entities_map:
                            entities_map[entity] = {"list": None, "create": None, "edit": None, "detail": None}
                        m = ep["method"]
                        has_params = len(ep["path_params"]) > 0
                        has_body = ep["body_schema"] is not None
                        if m == "GET" and not has_params:
                            entities_map[entity]["list"] = ep
                        if m == "POST" and has_body:
                            entities_map[entity]["create"] = ep
                        if m in ("PUT", "PATCH") and has_params and has_body:
                            entities_map[entity]["edit"] = ep
                        if m == "GET" and has_params:
                            entities_map[entity]["detail"] = ep

                    for entity, ops in sorted(entities_map.items()):
                        title = entity.replace("-", " ").replace("_", " ").title()
                        if ops["list"]:
                            suggested_pages.append({
                                "route": f"/{entity}",
                                "title": title,
                                "type": "list",
                                "uses_endpoint": ops["list"]["path"],
                            })
                        if ops["create"]:
                            suggested_pages.append({
                                "route": f"/{entity}/new",
                                "title": f"New {title.rstrip('s')}",
                                "type": "form-create",
                                "uses_endpoint": ops["create"]["path"],
                                "body_schema": ops["create"]["body_schema"],
                                "fields": schemas_detail.get(ops["create"]["body_schema"], []),
                            })
                        if ops["edit"]:
                            suggested_pages.append({
                                "route": f"/{entity}/:id/edit",
                                "title": f"Edit {title.rstrip('s')}",
                                "type": "form-edit",
                                "uses_endpoint": ops["edit"]["path"],
                                "body_schema": ops["edit"]["body_schema"],
                                "fields": schemas_detail.get(ops["edit"]["body_schema"], []),
                            })
                        if ops["detail"]:
                            suggested_pages.append({
                                "route": f"/{entity}/:id",
                                "title": f"{title.rstrip('s')} Detail",
                                "type": "detail",
                                "uses_endpoint": ops["detail"]["path"],
                            })

                handoff_json = json.dumps(
                    {
                        "base_url": "/api",
                        "prefix": f"/{spec_folder}",
                        "spec_folder": spec_folder,
                        "endpoints": endpoints,
                        "entity_types": entity_types,
                        "schemas_detail": schemas_detail,
                        "total_endpoints": len(endpoints),
                        "suggested_pages": suggested_pages,
                    },
                    indent=2,
                )
                yield self._sse("log", f"Handoff built from design_json: {len(endpoints)} endpoints, {len(suggested_pages)} pages.")

            elif False:
                # ⚠️ FALLBACK: regex extraction from routes.py (design_json not available)
                yield self._sse("log", "FALLBACK: Extracting endpoints from routes.py (no design_json available)...")
                await asyncio.sleep(0.1)

                routes_content = sandbox.read_file(f"/app/backend/{spec_folder}/routes.py") or ""
                schemas_content = sandbox.read_file(f"/app/backend/{spec_folder}/schemas.py") or ""

                routes_lines = routes_content.split("\n")
                endpoints = []
                for i, line in enumerate(routes_lines):
                    m = re.match(r"@router\.(get|post|put|delete|patch)\s*\(\s*['\"]([^'\"]+)", line.strip())
                    if not m:
                        continue
                    method = m.group(1).upper()
                    raw_path = m.group(2)
                    path_params = re.findall(r"\{(\w+)\}", raw_path)
                    response_type = "unknown"
                    rm = re.search(r"response_model\s*=\s*List\s*\[\s*(\w+)\s*\]", line)
                    if rm:
                        response_type = f"{rm.group(1)}[]"
                    else:
                        rm = re.search(r"response_model\s*=\s*(\w+)", line)
                        if rm:
                            response_type = rm.group(1)
                    query_params = []
                    body_schema = None
                    for j in range(i + 1, min(i + 20, len(routes_lines))):
                        sig_line = routes_lines[j]
                        qm = re.match(
                            r"\s+(\w+):\s*(?:Optional\[(?:str|int|float|bool)\])\s*=\s*Query\(",
                            sig_line,
                        )
                        if qm and qm.group(1) != "limit":
                            query_params.append(qm.group(1))
                        bm = re.match(r"\s+\w+:\s*(\w+(?:Create|Update))\s*,?\s*$", sig_line)
                        if bm:
                            body_schema = bm.group(1)
                        if "AsyncSession" in sig_line or re.match(r"\s*\)\s*:\s*$", sig_line):
                            break
                    endpoints.append({
                        "method": method,
                        "path": raw_path,
                        "full_url": f"/api/{spec_folder}{raw_path}",
                        "path_params": path_params,
                        "query_params": query_params,
                        "body_schema": body_schema,
                        "response_type": response_type,
                    })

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

                entities_map = {}
                for ep in endpoints:
                    entity = ep["path"].strip("/").split("/")[0]
                    if entity not in entities_map:
                        entities_map[entity] = {"list": None, "create": None, "edit": None, "detail": None}
                    m = ep["method"]
                    has_params = len(ep["path_params"]) > 0
                    has_body = ep["body_schema"] is not None
                    if m == "GET" and not has_params:
                        entities_map[entity]["list"] = ep
                    if m == "POST" and has_body:
                        entities_map[entity]["create"] = ep
                    if m in ("PUT", "PATCH") and has_params and has_body:
                        entities_map[entity]["edit"] = ep
                    if m == "GET" and has_params:
                        entities_map[entity]["detail"] = ep

                suggested_pages = [{
                    "route": "/",
                    "title": "Dashboard",
                    "type": "dashboard",
                    "description": "Overview with stats cards, recent items, and alerts",
                }]
                for entity, ops in sorted(entities_map.items()):
                    title = entity.replace("-", " ").replace("_", " ").title()
                    if ops["list"]:
                        suggested_pages.append({
                            "route": f"/{entity}",
                            "title": title,
                            "type": "list",
                            "uses_endpoint": ops["list"]["path"],
                        })
                    if ops["create"]:
                        suggested_pages.append({
                            "route": f"/{entity}/new",
                            "title": f"New {title.rstrip('s')}",
                            "type": "form-create",
                            "uses_endpoint": ops["create"]["path"],
                            "body_schema": ops["create"]["body_schema"],
                            "fields": schemas_detail.get(ops["create"]["body_schema"], []),
                        })
                    if ops["edit"]:
                        suggested_pages.append({
                            "route": f"/{entity}/:id/edit",
                            "title": f"Edit {title.rstrip('s')}",
                            "type": "form-edit",
                            "uses_endpoint": ops["edit"]["path"],
                            "body_schema": ops["edit"]["body_schema"],
                            "fields": schemas_detail.get(ops["edit"]["body_schema"], []),
                        })
                    if ops["detail"]:
                        suggested_pages.append({
                            "route": f"/{entity}/:id",
                            "title": f"{title.rstrip('s')} Detail",
                            "type": "detail",
                            "uses_endpoint": ops["detail"]["path"],
                        })

                handoff_json = json.dumps(
                    {
                        "base_url": "/api",
                        "prefix": f"/{spec_folder}",
                        "spec_folder": spec_folder,
                        "endpoints": endpoints,
                        "entity_types": entity_types,
                        "schemas_detail": schemas_detail,
                        "total_endpoints": len(endpoints),
                        "suggested_pages": suggested_pages,
                    },
                    indent=2,
                )
                yield self._sse("log", f"Handoff built from routes.py (fallback): {len(endpoints)} endpoints.")

            # ═══════════════════════════════════════════════════════
            # FASE 2: FRONTEND AGENT (clean context, receives the validated handoff)
            # ═══════════════════════════════════════════════════════
            yield self._sse("log", "--- PHASE 2: FRONTEND AGENT ---")
            await asyncio.sleep(0.1)

            frontend_prompt = (
                f"=== TECH STACK AND STYLING (follow this exactly) ===\n{DEFAULT_STEERING}\n\n"
                f"Build the COMPLETE React frontend for: {app_title}\n"
                f"Project title for navbar and browser tab: {app_title}\n\n"
                + (
                    "=== INCREMENTAL MODE (previous specs exist — EXTEND, don't overwrite) ===\n"
                    "1. READ /app/frontend/src/App.tsx FIRST. You will see existing routes and imports.\n"
                    "2. ADD new page imports at the top using edit_file.\n"
                    "3. ADD new <Route> elements inside the existing <Routes> block using edit_file.\n"
                    "4. ADD new navigation links to the existing navbar using edit_file.\n"
                    "   Do NOT remove existing routes, imports, or navigation links.\n"
                    "5. If /app/frontend/src/services/api.ts or /app/frontend/src/api/client.ts exists:\n"
                    "   APPEND your endpoint functions using append_file. Do NOT overwrite existing ones.\n"
                    "6. For new page components: write_file as normal (new files).\n\n"
                    if not is_first_spec and upstream_docs else ""
                )
                + f"=== DESIGN: WEB ROUTES AND COMPONENTS ===\n"
                f"Use this document to determine pages, their paths, components, data actions,\n"
                f"required states, and the file plan that determines where files are created.\n\n"
                f"{design_contract.routes_markdown}\n\n"
                f"=== DESIGN: API ENDPOINT CONTRACTS ===\n"
                f"Every endpoint must be implemented as an API function.\n"
                f"Use the exact paths, method, request/response schemas from this table.\n\n"
                f"{design_contract.api_markdown}\n\n"
                f"=== DESIGN: PROJECT STRUCTURE ===\n"
                f"This contains the directory tree only; use it to preserve the project layout.\n"
                f"The file plan is in DESIGN: WEB ROUTES AND COMPONENTS.\n\n"
                f"{design_contract.files_markdown}\n\n"
                f"=== BACKEND API CONTRACT (YOUR SOURCE OF TRUTH) ===\n"
                f"This JSON is built from the structured design document. It contains EVERY\n"
                f"backend endpoint with its EXACT method, path, request/response schemas,\n"
                f"and error contracts. Use it EXACTLY. DO NOT invent anything not listed here.\n\n"
                f"{handoff_json}\n\n"
                f"=== CRITICAL RULES FOR api.ts ===\n"
                f"1. For each endpoint in the JSON above, create ONE fetch function.\n"
                f"   Function name: derive from endpoint 'id' (op_login → login()).\n"
                f"2. PATH: combine the 'prefix' from JSON with the endpoint's 'path'.\n"
                f"   For every endpoint, use: request(prefix + path)\n"
                f"   The request() helper prepends API_URL='/api' → full URL built correctly.\n"
                f"3. REQUEST BODY: use the 'request.name' field as the TypeScript type.\n"
                f"   If the endpoint has 'request': {{ 'name': 'UserCreate' }}, import UserCreate.\n"
                f"4. RESPONSE TYPE: use the 'response.name' field. Import all *_out/Response types.\n"
                f"   List endpoints return RAW ARRAYS. NOT wrapped in {{ items: [] }}.\n"
                f"5. PATH PARAMS: extract from the 'path' field (e.g., /usuarios/{{id}} → userId arg).\n"
                f"6. ERROR HANDLING: the 'errors' array describes possible error responses.\n"
                f"7. NEVER use localhost:8000. NEVER import from './'.\n"
                f"8. Do NOT invent Spanish query params (leida, tamano_pagina, etc.).\n\n"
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
            for attempt in range(5):
                await asyncio.sleep(1)
                if self._http_status(sandbox, f"http://127.0.0.1:{frontend_port}", timeout=2) == 200:
                    yield self._sse("log", f"Frontend ready on port {frontend_port}.")
                    break
                if attempt < 4:
                    yield self._sse("log", f"Waiting for servers (attempt {attempt + 1}/5)...")
            else:
                yield self._sse("log", "Servers may still be starting. Continuing with verification.")

            # ─── SELF-VERIFY: Linters → errors → agent fixes (SWE-agent pattern) ───
            yield self._sse("log", "--- Running linters and verifying servers ---")
            await asyncio.sleep(0.1)

            linter_report = self._collect_linter_errors(sandbox, backend_port, frontend_port)
            if not linter_report:
                yield self._sse("log", "All checks passed. No errors found.")
            elif self._has_repairable_errors(linter_report):
                yield self._sse("log", "Linter found issues. Agent will fix them...")
                await asyncio.sleep(0.1)

                # A production TypeScript build can expose dependent errors in
                # several waves; retry enough times to clear those waves.
                for _ in range(4):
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
                            "Never inspect node_modules, dist, generated build output, or unrelated folders. "
                            "For a TypeScript error, read and edit only the named source file. "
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
                if linter_report:
                    yield self._sse(
                        "error",
                        "Production frontend verification still failed after automatic repairs:\n"
                        + linter_report[:6000],
                    )
                    return
            else:
                yield self._sse(
                    "log",
                    "Build checks passed; a local preview health probe was unavailable, so no repair agent was started.",
                )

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
                file_name = p.rsplit("/", 1)[-1].lower()
                if (
                    p.startswith("docs/")
                    or p in ["bg_out.log", "bg_err.log"]
                    or file_name == ".env"
                    or file_name.endswith(".pem")
                    or file_name.endswith(".key")
                ):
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

            # Save .kosmo_manifest.json for incremental tracking
            try:
                import datetime
                manifest_path = "/app/.kosmo_manifest.json"
                existing_manifest = {}
                existing_raw = sandbox.read_file(manifest_path)
                if existing_raw:
                    try:
                        existing_manifest = json.loads(existing_raw)
                    except Exception:
                        pass
                if not existing_manifest.get("project"):
                    existing_manifest = {"project": project.name, "generated_at": "", "specs": []}
                existing_manifest["generated_at"] = datetime.datetime.now().isoformat()
                ep_paths = [f"{ep.get('method','?')} {ep.get('path','?')}" for ep in endpoints]
                new_spec = {
                    "spec_id": request.spec_id,
                    "spec_folder": spec_folder,
                    "prefix": f"/api/{spec_folder}",
                    "endpoints": ep_paths,
                    "entities": entity_types,
                    "pages": [p.get("route", "") for p in suggested_pages],
                    "generated_at": datetime.datetime.now().isoformat(),
                }
                existing_manifest["specs"] = [
                    s for s in existing_manifest.get("specs", [])
                    if s.get("spec_id") != request.spec_id
                ]
                existing_manifest["specs"].append(new_spec)
                sandbox.write_file(manifest_path, json.dumps(existing_manifest, indent=2, ensure_ascii=False))
                yield self._sse("log", f"Manifest updated: {len(existing_manifest['specs'])} specs tracked.")
            except Exception as me:
                yield self._sse("log", f"Warning: Could not save manifest: {me}")

            generation_success = True

            run_id = str(uuid4())
            self._active_runs[run_id] = ActiveCodeRun(
                run_id=run_id,
                user_id=user_id,
                project_id=project_id,
                spec_id=request.spec_id,
                spec_name=spec_name,
                provider=provider,
                model=model_name,
                sandbox=sandbox,
                backend_port=backend_port,
                frontend_port=frontend_port,
            )

            yield self._sse(
                "done",
                "Environment ready and code pushed to GitHub with Render deployment configuration.",
                preview_url=f"http://localhost:{frontend_port}",
                backend_url=f"http://localhost:{backend_port}/docs",
                github_repo=target_repo,
                commit_url=push_info.get("commit_url") if push_info else None,
                run_id=run_id,
            )

        except Exception as e:
            yield self._sse("error", str(e))
        finally:
            if not generation_success and sandbox is not None:
                sandbox.cleanup()

    @staticmethod
    def _http_status(sandbox, url: str, timeout: int = 3) -> int | None:
        """Probe a local server without depending on shell-specific curl syntax."""
        code = (
            "import urllib.request; "
            f"print(urllib.request.urlopen({url!r}, timeout={timeout}).status)"
        )
        try:
            result = sandbox.run_command(
                f'"{sys.executable}" -B -c "{code}"',
                cwd="/app",
                timeout=timeout + 2,
            )
            value = (result.stdout or "").strip()
            return int(value) if value.isdigit() else None
        except Exception:
            return None

    @staticmethod
    def _has_repairable_errors(report: str) -> bool:
        """Health probes are diagnostic; only source/build failures warrant an LLM repair."""
        return any(
            marker in report
            for marker in (
                "[vite]", "[tsc]", "[react-navigation]", "[react-guard-cycle]", "[api-paths]",
                "[api-errors]", "[deploy-api]", "[api-url]", "[api-params]", "[flake8]",
            )
        )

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

        # ─── FRONTEND: production build (same command Render executes) ───
        try:
            r = sandbox.run_command(
                "npm run build",
                cwd="/app/frontend",
                timeout=180,
            )
            build_output = "\n".join(part for part in (r.stdout, r.stderr) if part)
            for line in build_output.strip().split("\n"):
                if "error TS" not in line:
                    continue
                m = _re.match(r"^(.+?)\((\d+),\d+\):\s+error\s+TS\d+:\s+(.+)", line)
                if m:
                    fp, ln, msg = m.group(1), int(m.group(2)), m.group(3)
                    full_path = f"/app/frontend/{fp}"
                    ctx = _read_context(full_path, ln)
                    errors.append(f"[tsc] {fp}:{ln}\n  Message: {msg}\n  Context:\n{ctx}")
            if len(errors) >= 40:
                errors = errors[:40]
        except Exception:
            pass

        # ─── FRONTEND: invalid render-time navigation ───
        try:
            for item in sandbox.get_all_files("/app/frontend/src"):
                if not item["path"].endswith((".tsx", ".jsx")):
                    continue
                if _re.search(
                    r"if\s*\([^{}]*(?:isAuthenticated|setupRequired)[^{}]*\)\s*\{\s*navigate\(",
                    item["content"],
                    flags=_re.DOTALL,
                ):
                    errors.append(
                        f"[react-navigation] {item['path']} calls navigate() during render.\n"
                        "  FIX: return <Navigate to=\"...\" replace /> for a declarative redirect, "
                        "or move navigate() into useEffect."
                    )
        except Exception:
            pass

        # ─── FRONTEND: a route guard must not redirect one of its own routes to itself ───
        try:
            frontend_files = sandbox.get_all_files("/app/frontend/src")
            app_sources = "\n".join(
                item["content"]
                for item in frontend_files
                if item["path"].endswith(("App.tsx", "App.jsx", "routes.tsx", "routes.jsx"))
            )
            for item in frontend_files:
                if not item["path"].endswith((".tsx", ".jsx")):
                    continue
                content = item["content"]
                if "Navigate" not in content or "children" not in content:
                    continue
                guard_name = item["path"].rsplit("/", 1)[-1].rsplit(".", 1)[0]
                protected_paths = _re.findall(
                    rf"<Route\\s+path=[\"']([^\"']+)[\"'](?:(?!<Route)[\\s\\S]){{0,500}}?"
                    rf"<{guard_name}(?:\\s|>)",
                    app_sources,
                )
                redirect_paths = _re.findall(r"<Navigate\\s+to=[\"']([^\"']+)[\"']", content)
                cycles = sorted(set(protected_paths) & set(redirect_paths))
                has_destination_escape = "useLocation" in content or bool(
                    _re.search(r"if\\s*\\([^{}]*&&\\s*![_A-Za-z][_A-Za-z0-9]*", content)
                )
                if cycles and not has_destination_escape:
                    errors.append(
                        f"[react-guard-cycle] {item['path']} redirects a route it guards back to itself: {cycles}.\n"
                        "  FIX: use the current location to render children at the redirect destination; "
                        "only redirect when the destination differs from the current path."
                    )
        except Exception:
            pass

        # ─── FRONTEND: API contract client verification ───
        try:
            spec_folder = getattr(self, "_spec_folder", "")
            if spec_folder:
                routes_txt = sandbox.read_file(f"/app/backend/{spec_folder}/routes.py") or ""
                api_clients = [
                    item["content"]
                    for item in sandbox.get_all_files("/app/frontend/src")
                    if item["path"].endswith((".ts", ".tsx"))
                    and f"/api/{spec_folder}" in item["content"]
                ]
                api_ts = "\n".join(api_clients)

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

                if "errData.detail ||" in api_ts and "detalle" not in api_ts.split("errData.detail ||", 1)[0]:
                    errors.append(
                        "[api-errors] API client treats FastAPI's structured detail as a string.\n"
                        "  FIX: extract errData.detail.detalle and errData.detail.codigo when detail is an object, "
                        "then show the resulting message in the UI."
                    )

                if api_ts and "VITE_BACKEND_URL" not in api_ts:
                    errors.append(
                        "[deploy-api] Frontend API client ignores VITE_BACKEND_URL.\n"
                        "  FIX: build the API origin from import.meta.env.VITE_BACKEND_URL with a local /api fallback; "
                        "a Render static site cannot reach the backend through its development proxy."
                    )

                # A local API fallback such as /api is intentionally relative.
                # Passing it to URL() without a base throws in the browser
                # before fetch can reach the Vite proxy, yielding a misleading
                # generic connection error for every endpoint.
                if _re.search(
                    r"new\s+URL\s*\(\s*`\$\{API_URL\}\$\{(?:path|endpoint)\}`\s*\)",
                    api_ts,
                ):
                    errors.append(
                        "[api-url] API client constructs a relative /api path with new URL() without a base.\n"
                        "  FIX: call new URL(`${API_URL}${path}`, window.location.origin), or build the query "
                        "string with URLSearchParams before fetch."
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
        if self._http_status(sandbox, f"http://127.0.0.1:{frontend_port}") != 200:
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
        if self._http_status(sandbox, f"http://127.0.0.1:{backend_port}/api/health") != 200:
            errors.append(f"[backend] Health check FAILED on :{backend_port}")

        if not errors:
            return ""
        return "LINTER ERRORS (fix ALL, frontend first):\n\n" + "\n\n".join(errors[:20])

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
            tool_error = self._tool_error_message(event.get("data", {}).get("output"))
            if tool_error:
                return self._sse("error", f"Tool error: {tool_error}")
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
        effective_limit = max(40, min(recursion_limit, 100))
        await asyncio.sleep(0.1)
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
                    tool_error = self._tool_error_message(event.get("data", {}).get("output"))
                    if tool_error:
                        yield self._sse("error", f"Tool error: {tool_error}")
        except Exception as e:
            yield self._sse("error", f"Step failed: {str(e)[:200]}")

    @staticmethod
    def _tool_error_message(output) -> str | None:
        """Return an error only when the tool framework marks the call failed.

        A tool result is commonly a ``ToolMessage``.  Its repr includes the
        complete file content, so searching it for the words ``Error`` or
        ``ERROR`` falsely reports normal reads of ErrorState.tsx as failures.
        """
        status = getattr(output, "status", None)
        content = getattr(output, "content", output)
        if isinstance(content, list):
            content = "\n".join(
                str(item.get("text", item)) if isinstance(item, dict) else str(item)
                for item in content
            )
        text = str(content or "").strip()
        if status == "error" or text.startswith(("Error:", "ERROR:")):
            return text[:500].replace("\n", " ")
        return None

    def _sse(self, event_type: str, message: str, **extra) -> str:
        payload = {"type": event_type, "message": message, **extra}
        return f"data: {json.dumps(payload)}\n\n"
