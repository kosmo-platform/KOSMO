<div align="right">
  <a href="README.md">🇪🇸 Español</a> | <a href="README.en.md">🇬🇧 English</a>
</div>

# KOSMO — Plataforma de Desarrollo Guiada por Especificaciones (SDD)

KOSMO es una plataforma web para diseñar software modular (Visión, Requisitos, Construir Solución) y generar código fuente funcional con asistencia de Inteligencia Artificial (OpenAI, Anthropic, Google Gemini, DeepSeek).

---

## Elige tu Método de Instalación

| Método | ¿Qué necesitas tener instalado? | Ideal para |
| :--- | :--- | :--- |
| **Opción 1: Con Docker** | Docker Desktop (o Docker Engine + Compose) | Inicio rápido. Todo el sistema corre dentro de contenedores. |
| **Opción 2: Instalación Local** | Python 3.12+, PostgreSQL 16+, Bun (o Node 20+), Git y Docker | Para desarrollar y editar código directamente en tu sistema. Requiere Docker para aislar la generación de código. |

---

## Opción 1: Instalación con Docker

Levanta toda la aplicación (Base de Datos, Backend y Frontend) con dos comandos:

### 1. Requisitos
* **Docker Desktop** (en Windows o macOS) o **Docker Engine + Docker Compose** (en Linux) instalado y en ejecución.

### 2. Preparar configuración
Abre tu terminal en la raíz del proyecto y ejecuta:

```bash
python prepare.py
```
> *Este comando genera automáticamente el archivo `.env.docker` con contraseñas y claves de seguridad únicas.*

### 3. Iniciar servicios
```bash
docker compose up -d --build
```

### 4. Puntos de Acceso
* **Frontend Web:** [http://localhost:5173](http://localhost:5173)
* **Documentación API (Swagger):** [http://localhost:8000/docs](http://localhost:8000/docs)
* **Salud del Sistema:** [http://localhost:8000/health](http://localhost:8000/health)

Para apagar la aplicación cuando termines:
```bash
docker compose down
```

En Windows, Docker Desktop debe usar contenedores Linux/WSL 2. Si la generación falla con `CODEGEN_HOST_WORKSPACE_ROOT must be configured`, el backend quedó con una configuración anterior: ejecuta de nuevo `docker compose up -d --build` y, si persiste, recrea el backend con `docker compose up -d --force-recreate backend`. No es un error del modelo ni del código generado.

---

## Opción 2: Instalación Local

Ejecuta KOSMO de forma directa en tu sistema operativo:

### 1. Requisitos previos en tu equipo
Debes tener instaladas las siguientes herramientas:
* **Git:** Para clonar y gestionar el repositorio.
* **Python 3.12 o superior:** Para el backend con FastAPI y Uvicorn (debe incluir `pip` y `venv`).
* **PostgreSQL 16 o superior:** Servidor de base de datos instalado y corriendo en tu equipo (puerto 5432).
* **Bun** (recomendado, `bun.sh`) o **Node.js 20+**: Para el frontend en React y Vite.
* **Docker:** Necesario para aislar la generación de código en contenedores seguros.

### 2. Preparar archivos de entorno
En la raíz del proyecto ejecuta:

```bash
python prepare.py
```
> *Detecta tu sistema operativo, crea los archivos `backend/.env` y `frontend/.env` con claves criptográficas seguras y verifica o crea la base de datos `kosmo_db` si tienes PostgreSQL activo.*

### 3. Iniciar el Backend (FastAPI)
En tu primera terminal:

```bash
cd backend

# 1. Crear y activar el entorno virtual
python -m venv .venv
source .venv/bin/activate       # En Windows: .\.venv\Scripts\Activate.ps1

# 2. Instalar dependencias
pip install --upgrade pip
pip install -r requirements.txt

# 3. Aplicar migraciones a la base de datos
python scripts/apply_migrations.py

# 4. Iniciar el servidor
uvicorn app.main:app --reload --port 8000
```

### 4. Iniciar el Frontend (React + Vite)
En una segunda terminal:

```bash
cd frontend

# Instalar librerías e iniciar servidor de desarrollo
bun install
bun run dev
```
*(Si usas Node.js, ejecuta `npm install` y luego `npm run dev`).*

Abre tu navegador en [http://localhost:5173](http://localhost:5173).

---

## Primeros Pasos tras la Instalación

1. **Crear tu cuenta:** En [http://localhost:5173](http://localhost:5173), haz clic en **Registrarse** para crear tu primer usuario local.
2. **Configurar tu API Key de IA:** Inicia sesión, entra a **Ajustes → API Keys** y registra tu clave de OpenAI, Gemini, Anthropic o DeepSeek.
3. **Crear tu Proyecto:** Haz clic en **Nuevo Proyecto** y comienza a generar especificaciones y código guiado por agentes.

---

## Comandos Útiles

| Acción | Comando |
| :--- | :--- |
| **Verificar archivos de configuración** | `python prepare.py --check` |
| **Regenerar claves y archivos .env** | `python prepare.py --force` |
| **Pruebas automáticas del backend** | `cd backend && pytest` |
| **Revisión de código del frontend** | `cd frontend && bun run lint` |
| **Guía del paquete ZIP para evaluadores** | Consulta [install/README.md](install/README.md) |
