<div align="right">
  <a href="README.md">🇪🇸 Español</a> | <a href="README.en.md">🇬🇧 English</a>
</div>

# SDD-PIIF-24-01

Este proyecto es una plataforma dividida en un Backend y un Frontend.

## Stack Tecnológico
- **Backend:** FastAPI
- **Frontend:** React + Vite (TanStack Start)
- **Agentes de IA:** LangChain y DeepAgents

---

## Requisitos Previos

Antes de comenzar, se necesita tener instalados **Python** y **Bun** en el sistema.

### macOS / Linux

1. **Instalar Python:** Se recomienda usar `brew` (en macOS) o el gestor de paquetes de la distribución de Linux respectiva (`apt`, `pacman`, etc.).
   ```bash
   brew install python
   ```
2. **Instalar Bun:**
   ```bash
   curl -fsSL https://bun.sh/install | bash
   ```

### Windows

**Opción 1: Instalación automatizada/consola (Recomendado)**
1. **Instalar Python:** Descarga el instalador `.exe` desde [python.org/downloads](https://www.python.org/downloads/) y asegúrate de marcar la opción **"Add Python to PATH"** durante la instalación.
2. **Instalar Bun:** Abre una terminal de PowerShell y ejecuta:
   ```powershell
   powershell -c "irm bun.sh/install.ps1 | iex"
   ```

**Opción 2: Descarga manual (Binarios/Comprimidos)**
- **Python (.zip):** Descarga el archivo "Windows embeddable package" desde [python.org/downloads/windows](https://www.python.org/downloads/windows/). (Requiere configuración manual de variables de entorno y pip).
- **Bun (.zip):** Ve a los [releases de Bun en GitHub](https://github.com/oven-sh/bun/releases/latest), descarga `bun-windows-x64.zip` desde la sección "Assets", descomprímelo y agrega la carpeta que contiene el `.exe` a la variable de entorno `PATH` de tu sistema.

---

## Configuración de Variables de Entorno (.env)

El proyecto utiliza variables de entorno para su configuración local.
- Tanto en la carpeta `backend` como en `frontend` existe un archivo llamado `.env.example`.
- Se debe crear un nuevo archivo llamado `.env` en cada carpeta copiando el contenido de los archivos de ejemplo.

---

## Backend

Para ejecutar el backend, se debe abrir una terminal y dirigirse a la carpeta correspondiente:
```bash
cd backend
```

### Comandos de Instalación y Ejecución

1. **Instalar las dependencias principales:**
   ```bash
   pip install -r requirements.txt
   ```
   *Este comando lee el archivo de dependencias y descarga todos los paquetes necesarios.*

2. **Instalar dependencias aisladas (DeepAgents):**
   ```bash
   pip install "deepagents>=0.6.0" --no-deps
   ```
   *Se debe ejecutar por separado para instalar el orquestador de agentes sin sus sub-dependencias, previniendo conflictos de versiones.*

3. **Ejecutar el servidor local:**
   ```bash
   uvicorn app.main:app --reload
   ```
   *Levanta el servidor de FastAPI en modo desarrollo (se actualiza automáticamente al guardar cambios).*

---

## Frontend

Para ejecutar la interfaz de usuario, se debe abrir una nueva terminal y dirigirse a la carpeta correspondiente:
```bash
cd frontend
```

### Comandos de Instalación y Ejecución

1. **Instalar las dependencias del proyecto:**
   ```bash
   bun install
   ```
   *Descarga velozmente todas las librerías de React/Vite definidas en el proyecto utilizando Bun.*

2. **Ejecutar el servidor de desarrollo:**
   ```bash
   bun run dev
   ```
   *Inicia la aplicación web para que se pueda visualizar y probar en el navegador.*
