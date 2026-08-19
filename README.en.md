<div align="right">
  <a href="README.md">🇪🇸 Español</a> | <a href="README.en.md">🇬🇧 English</a>
</div>

# SDD-PIIF-24-01

A web platform for specification-driven software design. Authenticated users create projects, split them into *specs*, and work through discovery, roadmap, specifications, overview, requirements, design, and tasks with LLM assistance.

## How it works

```text
React + TanStack Start ── Supabase session / JWT ──> FastAPI
        │                                            │
        │ <──── JSON and SSE progress events ────────┤
        │                                            │
        └──── Supabase Auth ──── JWT ────> Supabase (RLS, data, documents)
                                                     │
                                      encrypted per-user keys
                                                     │
                                           OpenAI / Google / Anthropic /
                                           DeepSeek and, optionally, GitHub
```

- The **frontend** (`frontend/`) uses React 19, TanStack Start/Router, React Query, Vite, and Supabase JS. It maintains the browser session and sends its JWT as an `Authorization: Bearer ...` header to the API.
- The **backend** (`backend/`) uses FastAPI. It validates the JWT with Supabase, performs database operations on behalf of that user so RLS policies apply, and exposes its API under `/api/v1`.
- Agent phases are started through `POST /api/v1/agents/projects/{project_id}/generate/stream`. The UI receives progress and rubric evaluations over Server-Sent Events (SSE); documents, specs, proposals, and configurations are stored in Supabase.
- LLM provider keys are not frontend environment variables. Each user adds them in **Settings → API Keys**; the backend encrypts them with `ENCRYPTION_KEY` before storage.
- GitHub integration is optional and uses the GitHub key added by the user in the same settings area.

> **Current scope:** this checkout contains UI and historical references for code generation, but no versioned source or active FastAPI router for `backend/app/modules/code_agents`. This guide does not claim a code-generation/deployment flow is available.

## Requirements

| Tool | Required version | Purpose |
| --- | --- | --- |
| Git | Any recent version | Clone the repository. |
| Python | **3.11 or newer** | Backend and migration tools. |
| Bun | Current stable version | Frontend dependencies, development, and build. |
| Supabase project | Required | Auth, database, and RLS policies. |
| LLM API key | Required only for agent generation/chat | Added in the UI after sign-in. |

Docker is not required for the documented local workflow.

## 1. Get the code

```bash
git clone <REPOSITORY_URL>
cd SDD-PIIF-24-01
```

Replace `<REPOSITORY_URL>` with the URL provided by the team. Unless stated otherwise, run the following commands from the repository root.

## 2. Install prerequisites

### Windows (PowerShell)

1. Install [Git for Windows](https://git-scm.com/download/win).
2. Install Python 3.11+ from [python.org](https://www.python.org/downloads/) and select **Add Python to PATH**.
3. Install Bun:

   ```powershell
   powershell -c "irm bun.sh/install.ps1 | iex"
   ```

4. Close and reopen PowerShell, then verify:

   ```powershell
   py --version
   bun --version
   git --version
   ```

### macOS (Terminal)

1. Install the Xcode command-line tools when they are not already available:

   ```bash
   xcode-select --install
   ```

2. With [Homebrew](https://brew.sh/), install Python and Bun:

   ```bash
   brew install python bun
   ```

3. Verify the tools:

   ```bash
   python3 --version
   bun --version
   git --version
   ```

### Linux (Ubuntu/Debian)

```bash
sudo apt update
sudo apt install -y git python3 python3-venv python3-pip curl
curl -fsSL https://bun.sh/install | bash
```

Open a new terminal (or load the `PATH` printed by Bun's installer), then verify:

```bash
python3 --version
bun --version
git --version
```

For other distributions, install the equivalent packages for Git, Python 3.11+, the `venv` module, `pip`, and `curl`, then use Bun's official installer.

## 3. Configure Supabase and environment files

The application needs one Supabase project accessible to both services. Create a development project or request access to the team's project, then obtain the values from **Project Settings → API** and the database connection string.

### 3.1 Create `.env` files

**Windows (PowerShell)**

```powershell
Copy-Item backend\.env.example backend\.env
Copy-Item frontend\.env.example frontend\.env
```

**macOS/Linux**

```bash
cp backend/.env.example backend/.env
cp frontend/.env.example frontend/.env
```

`.env` files are local only and must never be committed.

### 3.2 Fill in `backend/.env`

Keep `API_V1_PREFIX=/api/v1` and set at least the following values:

| Variable | Expected value |
| --- | --- |
| `SUPABASE_URL` | HTTPS URL of the Supabase project. |
| `SUPABASE_ANON_KEY` | Project public/anon key. |
| `SUPABASE_SERVICE_ROLE_KEY` | Service key; required by routes or jobs that perform administrative work. Never expose it to the frontend. |
| `ENCRYPTION_KEY` | Stable Fernet key used to encrypt user API keys. |
| `BACKEND_CORS_ORIGINS` | Comma-separated origins allowed to call the local API. |
| `DATABASE_URL` | Required only when applying SQL migrations. |

After backend dependencies are installed (step 4), generate a Fernet key if you do not already have one:

```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

On Windows, use `py -c ...` instead if that is the available Python command.

For the documented local development setup, configure CORS to include the frontend development port and the usual Vite ports:

```dotenv
BACKEND_CORS_ORIGINS=http://localhost:8080,http://localhost:3000,http://localhost:5173
```

Do not change `ENCRYPTION_KEY` after users have saved LLM keys: values encrypted by the old key cannot be decrypted by a different one.

### 3.3 Fill in `frontend/.env`

Set values from the same Supabase project in the existing variables. The browser requires at least:

```dotenv
VITE_SUPABASE_URL=https://<project-ref>.supabase.co
VITE_SUPABASE_PUBLISHABLE_KEY=<publishable-or-anon-key>
VITE_BACKEND_URL=http://localhost:8000
```

Also fill `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, `SUPABASE_PROJECT_ID`, and their existing `VITE_` equivalents in `.env.example`; some server-rendering paths use the non-`VITE_` versions as fallbacks. `VITE_*` values are shipped to the browser, so never put `SUPABASE_SERVICE_ROLE_KEY` or any private credential in them.

## 4. Install and start the backend

Open a first terminal.

### Windows (PowerShell)

```powershell
cd backend
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m pip install "deepagents>=0.6.0" --no-deps
python -m uvicorn app.main:app --reload --port 8000
```

If PowerShell blocks activation of an environment you just created, run `Set-ExecutionPolicy -Scope Process Bypass` once in that session and activate it again.

### macOS/Linux

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m pip install "deepagents>=0.6.0" --no-deps
python -m uvicorn app.main:app --reload --port 8000
```

`deepagents` is intentionally installed separately with `--no-deps` so it does not replace backend-pinned package versions. Do not omit it: the agent modules import it while FastAPI starts.

The API should be available at:

- Health: <http://localhost:8000/health>
- Interactive API documentation: <http://localhost:8000/docs>

## 5. Apply migrations to a new Supabase project

Run this **once for each new development database**. It requires a valid `DATABASE_URL` in `backend/.env`.

With the virtual environment active, from `backend/` run:

```bash
python scripts/apply_migrations.py
```

The script applies `backend/migrations/` in order and records each filename in `private.app_migrations`, so rerunning it skips already applied migrations. Run it before registering users in a new database.

Do not automatically run `frontend/supabase/migrations/` as well: that folder contains historical frontend integration migrations. Coordinate any use of both histories with the team to avoid diverging schema sources.

## 6. Install and start the frontend

Open a **second** terminal from the repository root:

```bash
cd frontend
bun install
bun run dev
```

In this project, the Vite/TanStack Start development server attempts to use `http://localhost:8080`. Open the URL printed by the terminal. If the port is occupied, free it or use another Vite port and add that origin to `BACKEND_CORS_ORIGINS` before making API calls.

## 7. Verify the installation

With both processes running:

**Windows (PowerShell)**

```powershell
Invoke-RestMethod http://localhost:8000/health
```

**macOS/Linux**

```bash
curl http://localhost:8000/health
```

Expected response:

```json
{"status":"ok","service":"KOSMO API"}
```

Then open the frontend, create an account or sign in with a user from the configured Supabase project, and create a project. To test an assisted phase, add a valid OpenAI, Google, Anthropic, or DeepSeek key in **Settings → API Keys** and select its provider/model in agent settings.

## Development validation

From `frontend/`:

```bash
bun run lint
bun run build
```

From `backend/`, with its virtual environment active:

```bash
python -m ruff format --check .
python -m ruff check .
```

The frontend production build was verified locally while preparing this guide. Backend tests require the test environment selected by the team and must not use real provider keys.

## Troubleshooting

| Symptom | Likely cause and solution |
| --- | --- |
| The frontend loads but API requests fail with CORS errors. | Add the actual frontend origin to `BACKEND_CORS_ORIGINS`; include `http://localhost:8080` for the standard setup. Restart FastAPI. |
| The frontend reports missing Supabase variables. | Fill `VITE_SUPABASE_URL` and `VITE_SUPABASE_PUBLISHABLE_KEY` in `frontend/.env`, then restart `bun run dev`. |
| The backend fails at startup because configuration is missing. | Check `SUPABASE_URL` and `SUPABASE_ANON_KEY` in `backend/.env`; Pydantic requires them when the application loads. |
| An API key cannot be saved. | Set a valid, stable Fernet `ENCRYPTION_KEY` in `backend/.env`; do not replace it when saved keys exist. |
| Tables are missing or RLS denies data. | Check `DATABASE_URL` and run `python scripts/apply_migrations.py` against the correct development Supabase project. |
| `bun run dev` cannot bind port 8080. | Free the port or start on another one, then update backend CORS with the new origin. |

## Security

- Do not commit `.env`, Supabase service keys, `DATABASE_URL`, GitHub tokens, or LLM API keys.
- `VITE_*` variables are public browser values; only use the Supabase URL and publishable/anon key there.
- Use a development Supabase project for classes, demonstrations, and tests. Do not run migrations against production without authorization and a backup.
