<div align="right">
  <a href="README.md">🇪🇸 Español</a> | <a href="README.en.md">🇬🇧 English</a>
</div>

# SDD-PIIF-24-01

This project is a platform divided into a Backend and a Frontend.

## Tech Stack
- **Backend:** FastAPI
- **Frontend:** React + Vite (TanStack Start)
- **AI Agents:** LangChain and DeepAgents

---

## Prerequisites

Before starting, you need to have **Python** and **Bun** installed on your system.

### macOS / Linux

1. **Install Python:** It is recommended to use `brew` (on macOS) or the package manager of your respective Linux distribution (`apt`, `pacman`, etc.).
   ```bash
   brew install python
   ```
2. **Install Bun:**
   ```bash
   curl -fsSL https://bun.sh/install | bash
   ```

### Windows

**Option 1: Automated/Console Installation (Recommended)**
1. **Install Python:** Download the `.exe` installer from [python.org/downloads](https://www.python.org/downloads/) and make sure to check the **"Add Python to PATH"** option during installation.
2. **Install Bun:** Open a PowerShell terminal and run:
   ```powershell
   powershell -c "irm bun.sh/install.ps1 | iex"
   ```

**Option 2: Manual Download (Binaries/Compressed)**
- **Python (.zip):** Download the "Windows embeddable package" from [python.org/downloads/windows](https://www.python.org/downloads/windows/). (Requires manual configuration of environment variables and pip).
- **Bun (.zip):** Go to [Bun releases on GitHub](https://github.com/oven-sh/bun/releases/latest), download `bun-windows-x64.zip` from the "Assets" section, unzip it, and add the folder containing the `.exe` to your system's `PATH` environment variable.

---

## Environment Variables Configuration (.env)

The project uses environment variables for its local configuration.
- Both in the `backend` and `frontend` folders there is a file named `.env.example`.
- You must create a new file named `.env` in each folder by copying the content of the example files.

---

## Backend

To run the backend, open a terminal and go to the corresponding folder:
```bash
cd backend
```

### Installation and Execution Commands

1. **Install main dependencies:**
   ```bash
   pip install -r requirements.txt
   ```
   *This command reads the dependencies file and downloads all necessary packages.*

2. **Install isolated dependencies (DeepAgents):**
   ```bash
   pip install "deepagents>=0.6.0" --no-deps
   ```
   *This must be run separately to install the agent orchestrator without its sub-dependencies, preventing version conflicts.*

3. **Run the local server:**
   ```bash
   uvicorn app.main:app --reload
   ```
   *Starts the FastAPI server in development mode (automatically reloads when saving changes).*

---

## Frontend

To run the user interface, open a new terminal and go to the corresponding folder:
```bash
cd frontend
```

### Installation and Execution Commands

1. **Install project dependencies:**
   ```bash
   bun install
   ```
   *Quickly downloads all React/Vite libraries defined in the project using Bun.*

2. **Run the development server:**
   ```bash
   bun run dev
   ```
   *Starts the web application so it can be viewed and tested in the browser.*
