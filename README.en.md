<div align="right">
  <a href="README.md">🇪🇸 Español</a> | <a href="README.en.md">🇬🇧 English</a>
</div>

# KOSMO — Spec-Driven Software Development Platform (SDD)

KOSMO is a web platform designed to build modular software (Vision, Requirements, Build Solution) and generate functional source code assisted by Artificial Intelligence (OpenAI, Anthropic, Google Gemini, DeepSeek).

---

## Choose Your Installation Method

| Method | What needs to be installed? | Best for |
| :--- | :--- | :--- |
| **Option 1: With Docker** | Docker Desktop (or Docker Engine + Compose) | Quick start. The entire system runs inside containers. |
| **Option 2: Local Setup** | Python 3.11+, PostgreSQL 15+, Bun (or Node 20+), Git, and Docker | Direct development and code editing on your system. Requires Docker to isolate code generation. |

---

## Option 1: Installation with Docker

Run the entire application (Database, Backend, and Frontend) with two simple commands:

### 1. Requirements
* **Docker Desktop** (on Windows or macOS) or **Docker Engine + Docker Compose** (on Linux) installed and running.

### 2. Prepare configuration
Open your terminal in the root directory of the project and run:

```bash
python prepare.py
```
> *This command automatically generates the `.env.docker` file with unique security keys and passwords.*

### 3. Start services
```bash
docker compose up -d --build
```

### 4. Access Points
* **Frontend Web:** [http://localhost:5173](http://localhost:5173)
* **API Documentation (Swagger):** [http://localhost:8000/docs](http://localhost:8000/docs)
* **System Health:** [http://localhost:8000/health](http://localhost:8000/health)

To stop the application when you are done:
```bash
docker compose down
```

---

## Option 2: Local Setup

Run KOSMO directly on your operating system:

### 1. Host Requirements
Make sure the following tools are installed on your machine:
* **Git:** To clone and manage the repository.
* **Python 3.11 or newer:** To run the backend with FastAPI and Uvicorn (must include `pip` and `venv`).
* **PostgreSQL 15 or newer:** Database server installed and running locally on port 5432.
* **Bun** (recommended, `bun.sh`) or **Node.js 20+**: To run the frontend with React and Vite.
* **Docker:** Required to isolate code generation in secure containers.

### 2. Prepare environment files
From the root directory of the project, run:

```bash
python prepare.py
```
> *Detects your operating system, creates `backend/.env` and `frontend/.env` with secure cryptographic keys, and verifies or creates the local `kosmo_db` database if PostgreSQL is running.*

### 3. Start the Backend (FastAPI)
In your first terminal:

```bash
cd backend

# 1. Create and activate the virtual environment
python -m venv .venv
source .venv/bin/activate       # On Windows: .\.venv\Scripts\Activate.ps1

# 2. Install dependencies
pip install --upgrade pip
pip install -r requirements.txt

# 3. Apply database migrations
python scripts/apply_migrations.py

# 4. Start the server
uvicorn app.main:app --reload --port 8000
```

### 4. Start the Frontend (React + Vite)
In a second terminal:

```bash
cd frontend

# Install packages and start the dev server
bun install
bun run dev
```
*(If using Node.js, run `npm install` and then `npm run dev`).*

Open your browser at [http://localhost:5173](http://localhost:5173).

---

## Getting Started After Installation

1. **Create an account:** At [http://localhost:5173](http://localhost:5173), click on **Sign Up** to create your local user account.
2. **Set up your AI API Key:** Log in, navigate to **Settings → API Keys**, and save your API key for OpenAI, Gemini, Anthropic, or DeepSeek.
3. **Create a Project:** Click **New Project** and begin generating specifications and code guided by agents.

---

## Useful Commands

| Task | Command |
| :--- | :--- |
| **Verify configuration files** | `python prepare.py --check` |
| **Regenerate keys and .env files** | `python prepare.py --force` |
| **Run backend automated tests** | `cd backend && pytest` |
| **Run frontend linter** | `cd frontend && bun run lint` |
| **Evaluator ZIP package guide** | See [install/README.md](install/README.md) |
