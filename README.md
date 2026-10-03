<div align="right">
  <a href="README.md">🇪🇸 Español</a> | <a href="README.en.md">🇬🇧 English</a>
</div>

# KOSMO — Plataforma de Desarrollo Guiada por Especificaciones (SDD)

Plataforma web para diseñar software modular (Requisitos, Arquitectura, Tareas) y generar código ejecutable con modelos de IA (OpenAI, Anthropic, Google Gemini, DeepSeek).

---

## 1. Preparación Automática (Comando Único)

Antes de iniciar por primera vez, ejecuta el asistente desde la raíz del proyecto:

```bash
python prepare.py
```

> **¿Qué hace este comando automáticamente en cualquier sistema operativo?**
> * Detecta si estás en Windows, macOS o Linux.
> * Genera todos los archivos de entorno (`.env.docker`, `backend/.env`, `frontend/.env`) si no existen.
> * Calcula claves criptográficas seguras (JWT y Fernet de 256 bits) y contraseñas de BD únicas.
> * Prepara o verifica la base de datos `kosmo_db` si tienes PostgreSQL instalado.
> * Conserva intactas tus configuraciones si ya las tenías creadas.

---

## 2. Iniciar la Aplicación

Elige cómo deseas ejecutar KOSMO:

### Opción A: Con Docker (Recomendado)
Levanta todo el stack (PostgreSQL, Backend y Frontend) en un solo comando:

```bash
docker compose up -d --build
```

* **Frontend Web:** [http://localhost:5173](http://localhost:5173)
* **Documentación API (Swagger):** [http://localhost:8000/docs](http://localhost:8000/docs)
* **Para detener:** `docker compose down`

---

### Opción B: En Local (Sin Docker)
Ejecuta KOSMO de forma nativa directamente en tu máquina:

1. **Backend (Terminal 1):**
   ```bash
   cd backend
   python -m venv .venv
   source .venv/bin/activate       # En Windows: .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   python scripts/apply_migrations.py
   uvicorn app.main:app --reload --port 8000
   ```

2. **Frontend (Terminal 2):**
   ```bash
   cd frontend
   bun install && bun run dev
   ```

Abre tu navegador en [http://localhost:5173](http://localhost:5173).

---

## Primeros Pasos tras Iniciar

1. **Crear tu cuenta:** En [http://localhost:5173](http://localhost:5173), haz clic en **Registrarse** para crear tu usuario.
2. **Configurar tu API Key de IA:** Ve a **Ajustes → API Keys** y registra tu clave de OpenAI, Gemini, Anthropic o DeepSeek.
3. **Crear un Proyecto:** Haz clic en **Nuevo Proyecto** y comienza a definir tu software fase por fase.

---

## Comandos Útiles

| Tarea | Comando |
| :--- | :--- |
| **Verificar estado de configuración** | `python prepare.py --check` |
| **Regenerar claves seguras** | `python prepare.py --force` |
| **Pruebas de Backend** | `cd backend && pytest` |
| **Linter de Frontend** | `cd frontend && bun run lint` |
