"""Benchmark de Concurrencia en Docker para KOSMO SDD.

Ejecuta N tareas concurrentes de generación de código utilizando la estrategia
canónica `ContainerStrategy` sobre contenedores Docker aislados (`kosmo-codegen-runner:latest`).

Características principales:
1. Lee variables y API keys desde su propio archivo `benchmarks/.env`.
2. Aislamiento estricto de base de datos (`FORBIDDEN_ENV_KEYS`): ningún runner toca PostgreSQL.
3. Concurrencia real simultánea mediante `asyncio.gather` con la arquitectura canónica de KOSMO.
4. Telemetría a 1.0 Hz (CPU, RAM del host, RAM de Docker con docker-py, I/O de disco).
5. Generación de informe CSV y reporte interactivo HTML profesional con Chart.js.

Uso:
    python benchmark_docker_concurrency.py --concurrency 5
    python benchmark_docker_concurrency.py --concurrency 10
    python benchmark_docker_concurrency.py --concurrency 11
"""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import csv
import datetime
import json
import os
import shutil
import sys
import time
from pathlib import Path
from typing import Any

import psutil

# ── 1. Carga de Rutas y Configuración de Entorno Propio ──────────────────────────
BENCHMARK_DIR = Path(__file__).resolve().parent
REPO_ROOT = BENCHMARK_DIR.parent
BACKEND_DIR = REPO_ROOT / "backend"

if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

# Cargar .env propio de benchmarks primero; fallback a backend/.env
ENV_FILE = BENCHMARK_DIR / ".env"
BACKEND_ENV_FILE = BACKEND_DIR / ".env"

try:
    from dotenv import load_dotenv

    if ENV_FILE.exists():
        load_dotenv(str(ENV_FILE), override=True)
    elif BACKEND_ENV_FILE.exists():
        load_dotenv(str(BACKEND_ENV_FILE), override=False)
except ImportError:
    pass

# Importar infraestructura canónica de KOSMO
from app.core.config import settings
from app.modules.codegen.engine import OpenCodeEngine
from app.modules.codegen.parsers import OpenCodeEventParser
from app.modules.codegen.schemas import CodegenTask
from app.modules.codegen.strategies.container import ContainerStrategy
from app.modules.codegen.templates import write_workspace
from report_generator import generate_html_report


# ── 2. Configuración Predeterminada ─────────────────────────────────────────────
DEFAULT_PROVIDER = os.getenv("BENCHMARK_PROVIDER", "deepseek")
DEFAULT_MODEL = os.getenv("BENCHMARK_MODEL", "deepseek-v4-flash")
DEFAULT_IMAGE = os.getenv("CODEGEN_CONTAINER_IMAGE", "kosmo-codegen-runner:latest")
DEFAULT_CPUS = float(os.getenv("DOCKER_CONTAINER_CPUS", "2.0"))
DEFAULT_MEMORY = os.getenv("DOCKER_CONTAINER_MEMORY", "1g")
DEFAULT_TIMEOUT_MINUTES = int(os.getenv("BENCHMARK_TIMEOUT_MINUTES", "45"))

BASE_WORKSPACES_DIR = Path(
    os.getenv(
        "BENCHMARK_WORKSPACES_DIR",
        "/tmp/kosmo_benchmarks" if os.name != "nt" else str(Path.home() / "benchmark_workspaces"),
    )
)
REPORTS_DIR = BENCHMARK_DIR / "reports"


# ── 3. Lectura de Credenciales Propias ─────────────────────────────────────────
def get_benchmark_api_keys() -> dict[str, str]:
    """Obtiene el mapa de API keys activas desde el .env del benchmark."""
    keys: dict[str, str] = {}
    ds_key = os.getenv("DEEPSEEK_API_KEY", "").strip()
    if ds_key and ds_key != "tu_deepseek_api_key_aqui":
        keys["deepseek"] = ds_key
        keys["DEEPSEEK_API_KEY"] = ds_key

    for provider, env_var in [
        ("openai", "OPENAI_API_KEY"),
        ("anthropic", "ANTHROPIC_API_KEY"),
        ("google", "GOOGLE_GENERATIVE_AI_API_KEY"),
    ]:
        val = os.getenv(env_var, "").strip()
        if val:
            keys[provider] = val
            keys[env_var] = val

    return keys


# ── 4. Descubrimiento de Proyectos Base ─────────────────────────────────────────
def discover_base_projects() -> list[dict[str, Any]]:
    """Descubre especificaciones base desde benchmarks/base_specs o repositorios locales."""
    specs_root = BENCHMARK_DIR / "base_specs"
    found: list[dict[str, Any]] = []

    if specs_root.exists():
        for pdir in sorted(specs_root.iterdir()):
            if not pdir.is_dir():
                continue
            specs_dir = pdir / "specs"
            if not specs_dir.exists():
                continue

            manifest_file = specs_dir / "project" / "manifest.json"
            specs_meta = []
            if manifest_file.exists():
                with contextlib.suppress(Exception):
                    manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
                    specs_meta = manifest.get("specs", [])

            first_spec_id = None
            first_spec_name = None
            for s in specs_dir.iterdir():
                if s.is_dir() and s.name != "project":
                    first_spec_id = s.name
                    meta = next((m for m in specs_meta if m.get("id") == s.name), None)
                    first_spec_name = meta.get("name") if meta else s.name
                    break

            docs: dict[str, Any] = {"project": {}, "specs": {}}
            proj_specs = specs_dir / "project"
            for k, fn in [("brief", "brief.md"), ("roadmap", "roadmap.md"), ("steering", "steering.md")]:
                fpath = proj_specs / fn
                if fpath.exists():
                    docs["project"][k] = fpath.read_text(encoding="utf-8", errors="replace")

            if first_spec_id:
                spec_path = specs_dir / first_spec_id
                docs["specs"][first_spec_id] = {}
                for dk, fn in [
                    ("overview", "overview.md"),
                    ("requirements", "requirements.md"),
                    ("design", "design.json"),
                    ("design_files", "design_files.md"),
                    ("tasks", "tasks.md"),
                ]:
                    df = spec_path / fn
                    if df.exists():
                        docs["specs"][first_spec_id][dk] = df.read_text(encoding="utf-8", errors="replace")

            # Detectar dominio desde brief.md
            domain = pdir.name
            brief_text = docs["project"].get("brief", "")
            if brief_text:
                first_line = brief_text.splitlines()[0].replace("#", "").strip()
                if first_line:
                    domain = first_line

            found.append({
                "project_id": pdir.name,
                "project_name": domain,
                "domain": domain,
                "source_specs": specs_dir,
                "spec_id": first_spec_id,
                "spec_name": first_spec_name or "Módulo Principal",
                "specs_meta": specs_meta,
                "docs": docs,
            })

    return found


# ── 5. Preparación de Workspaces ───────────────────────────────────────────────
def prepare_workspaces(
    concurrency: int,
    projects: list[dict[str, Any]],
    api_keys: dict[str, str],
    provider: str,
    model: str,
    target_root: Path,
) -> list[tuple[CodegenTask, str, str]]:
    if target_root.exists():
        shutil.rmtree(target_root, ignore_errors=True)
    target_root.mkdir(parents=True, exist_ok=True)

    prepared = []
    num_p = len(projects)

    for i in range(concurrency):
        p_data = projects[i % num_p]
        ws_name = f"workspace_docker_{i+1:02d}"
        ws_dir = target_root / ws_name
        ws_dir.mkdir(parents=True, exist_ok=True)

        # Copiar carpeta specs completa al workspace
        shutil.copytree(p_data["source_specs"], ws_dir / "specs", dirs_exist_ok=True)

        task = CodegenTask(
            user_id="benchmark_user",
            access_token="bench_token",
            project_id=f"{p_data['project_id']}_{i+1:02d}",
            project_name=p_data["project_name"],
            spec_id=p_data["spec_id"],
            spec_name=p_data["spec_name"],
            level=settings.codegen_level or "full",
            retention="keep",
            sync_github=False,
            stack="fastapi-react",
            prompt="",
            provider=provider,
            model=model,
            api_keys=api_keys,
            repo_name=None,
            branch="main",
            workspace_dir=ws_dir,
            documents=p_data["docs"],
            specs=p_data["specs_meta"],
            timeout_minutes=DEFAULT_TIMEOUT_MINUTES,
            implemented_spec_ids=set(),
        )

        # Escribir opencode.json, skills, AGENTS.md, render.yaml, etc.
        write_workspace(ws_dir, task, task.documents)
        prepared.append((task, ws_name, p_data["domain"]))

    return prepared


# ── 6. Monitoreo en Segundo Plano ──────────────────────────────────────────────
async def monitor_hardware(
    active_states: dict[int, dict[str, Any]],
    csv_file: Path,
    stop_event: asyncio.Event,
    container_image: str,
) -> None:
    csv_file.parent.mkdir(parents=True, exist_ok=True)
    f = open(csv_file, "w", newline="", encoding="utf-8")
    writer = csv.writer(f)
    writer.writerow([
        "timestamp",
        "time_sec",
        "active_runners",
        "system_ram_used_gb",
        "system_ram_percent",
        "system_cpu_percent",
        "docker_ram_gb",
        "docker_max_container_ram_mb",
        "docker_avg_container_ram_mb",
        "net_rx_mb_s",
        "net_tx_mb_s",
        "disk_read_mb_s",
        "disk_write_mb_s",
    ])

    start_time = time.monotonic()
    time_prev = start_time
    disk_prev = psutil.disk_io_counters()
    net_prev = psutil.net_io_counters()

    import docker
    docker_client = None
    with contextlib.suppress(Exception):
        docker_client = docker.from_env()

    try:
        while not stop_event.is_set():
            t_now = time.monotonic()
            dt = max(0.1, t_now - time_prev)
            time_prev = t_now

            sys_mem = psutil.virtual_memory()
            sys_cpu = psutil.cpu_percent(interval=None)
            disk_now = psutil.disk_io_counters()
            net_now = psutil.net_io_counters()

            disk_w = ((disk_now.write_bytes - disk_prev.write_bytes) / dt) / (1024**2)
            disk_r = ((disk_now.read_bytes - disk_prev.read_bytes) / dt) / (1024**2)
            disk_prev = disk_now

            net_rx = ((net_now.bytes_recv - net_prev.bytes_recv) / dt) / (1024**2) if net_prev else 0.0
            net_tx = ((net_now.bytes_sent - net_prev.bytes_sent) / dt) / (1024**2) if net_prev else 0.0
            net_prev = net_now

            docker_ram = 0.0
            container_rams: list[float] = []
            if docker_client:
                with contextlib.suppress(Exception):
                    runners = docker_client.containers.list(filters={"ancestor": container_image})
                    for c in runners:
                        stats = c.stats(stream=False)
                        usage = stats.get("memory_stats", {}).get("usage", 0)
                        docker_ram += usage / (1024**3)
                        container_rams.append(usage / (1024**2))

            max_cont_ram = max(container_rams, default=0.0)
            avg_cont_ram = (sum(container_rams) / len(container_rams)) if container_rams else 0.0
            active_cnt = sum(1 for s in active_states.values() if not s.get("finished", False))

            writer.writerow([
                datetime.datetime.now().strftime("%H:%M:%S"),
                round(t_now - start_time, 1),
                active_cnt,
                round(sys_mem.used / (1024**3), 3),
                sys_mem.percent,
                sys_cpu,
                round(docker_ram, 3),
                round(max_cont_ram, 1),
                round(avg_cont_ram, 1),
                round(net_rx, 2),
                round(net_tx, 2),
                round(disk_r, 2),
                round(disk_w, 2),
            ])
            f.flush()
            await asyncio.sleep(1.0)
    finally:
        f.close()


# ── 7. Ejecutor de Tarea en Contenedor ──────────────────────────────────────────
async def run_single_runner(
    idx: int,
    task: CodegenTask,
    ws_name: str,
    domain: str,
    strategy: ContainerStrategy,
    engine: OpenCodeEngine,
    states: dict[int, dict[str, Any]],
) -> None:
    t_start = time.monotonic()
    states[idx] = {
        "num": f"{idx:02d}",
        "ws": ws_name,
        "spec": task.spec_name,
        "domain": domain,
        "finished": False,
        "status": "EJECUTANDO",
        "step": 0,
        "tool": "",
        "error": None,
        "start_time": datetime.datetime.now().strftime("%H:%M:%S"),
    }

    handle = strategy.provision(task)
    print(f"  [>] Lanzando runner #{idx:02d} ({ws_name} - {domain})...")

    try:
        async for ev in strategy.execute(handle, engine, task):
            if ev.kind == "step_start":
                step_num = ev.payload.get("step", states[idx]["step"] + 1)
                states[idx]["step"] = step_num
                print(f"  [{ws_name}] Paso {step_num} iniciado")
            elif ev.kind == "tool_call":
                tool_name = ev.payload.get("name", "")
                states[idx]["tool"] = tool_name
                print(f"  [{ws_name}] Herramienta invocada: {tool_name}")
            elif ev.kind == "error":
                err_msg = ev.payload.get("message", "Error desconocido")
                states[idx]["error"] = err_msg
                print(f"  [!] [{ws_name}] ERROR: {err_msg}")
        if states[idx]["error"]:
            states[idx]["status"] = "ERROR"
            print(f"  [X] Runner #{idx:02d} ({ws_name}) finalizado con error: {states[idx]['error']}")
        else:
            states[idx]["status"] = "EXITO"
            print(f"  [✓] Runner #{idx:02d} ({ws_name}) completó generación exitosamente.")
    except Exception as exc:
        states[idx]["status"] = "ERROR"
        states[idx]["error"] = str(exc)
        print(f"  [X] Runner #{idx:02d} ({ws_name}) excepción: {exc}")
    finally:
        t_end = time.monotonic()
        dur_sec = round(t_end - t_start, 1)
        m = int(dur_sec // 60)
        s = int(dur_sec % 60)
        states[idx]["dur_sec"] = dur_sec
        states[idx]["duration"] = f"{m}m {s:02d}s"
        states[idx]["finished"] = True
        strategy.cleanup(handle, retain_files=True)


# ── 8. Auditoría de Archivos y Tests Generados ─────────────────────────────────
def audit_workspaces(target_root: Path, states: dict[int, dict[str, Any]]) -> list[dict[str, Any]]:
    audited = []
    for idx, s in sorted(states.items()):
        ws_dir = target_root / s["ws"]
        src_dir = ws_dir / "src"

        back_files = 0
        front_files = 0
        tests_text = "Sin tests"
        build_text = "No generado"

        if src_dir.exists():
            back_root = src_dir / "backend"
            if back_root.exists():
                back_files = len([
                    p for p in back_root.rglob("*")
                    if p.is_file() and ".venv" not in p.parts and ".pytest_cache" not in p.parts and "__pycache__" not in p.parts
                ])
                test_dir = back_root / "tests"
                if test_dir.exists():
                    test_files = len(list(test_dir.glob("test_*.py")))
                    tests_text = f"{test_files} suites"

            front_root = src_dir / "frontend"
            if front_root.exists():
                front_files = len([
                    p for p in front_root.rglob("*")
                    if p.is_file() and "node_modules" not in p.parts and "dist" not in p.parts
                ])
                if (front_root / "dist" / "index.html").exists():
                    build_text = "Exitoso (dist/)"

        item = {
            **s,
            "backend": back_files,
            "frontend": front_files,
            "total": back_files + front_files,
            "tests": tests_text,
            "build": build_text,
        }
        audited.append(item)
    return audited


# ── 9. Función Principal ───────────────────────────────────────────────────────
async def main_async() -> None:
    parser = argparse.ArgumentParser(description="KOSMO SDD — Benchmark de Concurrencia en Docker")
    parser.add_argument("--concurrency", type=int, default=5, help="Cantidad de procesos concurrentes (ej. 5, 10, 11)")
    parser.add_argument("--provider", type=str, default=DEFAULT_PROVIDER, help="Proveedor LLM (default: deepseek)")
    parser.add_argument("--model", type=str, default=DEFAULT_MODEL, help="Modelo LLM (default: deepseek-v4-flash)")
    parser.add_argument("--image", type=str, default=DEFAULT_IMAGE, help="Imagen Docker del Runner")
    parser.add_argument("--memory", type=str, default=DEFAULT_MEMORY, help="Límite RAM por contenedor (ej. 1g, 800m)")
    parser.add_argument("--cpus", type=float, default=DEFAULT_CPUS, help="Límite CPUs por contenedor (ej. 2.0)")
    args = parser.parse_args()

    concurrency = args.concurrency
    api_keys = get_benchmark_api_keys()

    if not api_keys.get(args.provider):
        print(f"\n[ERROR] No se encontró API Key para el proveedor '{args.provider}'.")
        print(f"Por favor configure DEEPSEEK_API_KEY en: {ENV_FILE}")
        sys.exit(1)

    projects = discover_base_projects()
    if not projects:
        print("\n[ERROR] No se encontraron proyectos base en benchmarks/base_specs/")
        sys.exit(1)

    # Sobrescribir settings de KOSMO para el runner
    settings.codegen_strategy = "container"
    settings.codegen_container_image = args.image
    settings.codegen_container_memory = args.memory
    settings.codegen_container_cpus = args.cpus

    target_root = BASE_WORKSPACES_DIR / f"run_{concurrency}_docker"
    csv_file = REPORTS_DIR / f"informe_estres_{concurrency}_docker.csv"
    html_file = REPORTS_DIR / f"informe_rendimiento_{concurrency}_docker.html"

    print("=" * 70)
    print(f"  KOSMO SDD — BENCHMARK DE CONCURRENCIA EN DOCKER ({concurrency} RUNNERS)")
    print("=" * 70)
    print(f"  * Concurrencia       : {concurrency} contenedores simultáneos")
    print(f"  * Proveedor / Modelo : {args.provider} / {args.model}")
    print(f"  * Imagen Runner      : {args.image}")
    print(f"  * Límites Docker     : {args.cpus} CPUs, {args.memory} RAM por contenedor")
    print(f"  * Workspaces Root    : {target_root}")
    print(f"  * Reportes Salida    : {REPORTS_DIR}")
    print("=" * 70)

    # 1. Preparar workspaces
    print(f"\n[1/3] Preparando {concurrency} workspaces con arquitectura KOSMO canónica...")
    prepared = prepare_workspaces(concurrency, projects, api_keys, args.provider, args.model, target_root)

    # 2. Iniciar monitoreo
    print(f"\n[2/3] Iniciando telemetría de hardware (1.0 Hz) y lanzando contenedores...")
    states: dict[int, dict[str, Any]] = {}
    stop_event = asyncio.Event()
    strategy = ContainerStrategy()
    engine = OpenCodeEngine()

    monitor_task = asyncio.create_task(monitor_hardware(states, csv_file, stop_event, args.image))

    # 3. Ejecutar los N contenedores concurrentemente a la vez
    t0 = time.monotonic()
    await asyncio.gather(*(
        run_single_runner(i + 1, task, ws_name, domain, strategy, engine, states)
        for i, (task, ws_name, domain) in enumerate(prepared)
    ))

    t_total = time.monotonic() - t0
    stop_event.set()
    await monitor_task

    # 4. Auditoría y generación de reporte HTML
    print(f"\n[3/3] Auditando código generado y compilando informe técnico HTML...")
    audited_workspaces = audit_workspaces(target_root, states)
    platform_info = f"{sys.platform} ({psutil.virtual_memory().total / (1024**3):.1f} GB RAM, Docker ContainerStrategy)"

    generate_html_report(
        csv_path=csv_file,
        output_html=html_file,
        workspaces=audited_workspaces,
        concurrency=concurrency,
        provider=args.provider,
        model=args.model,
        platform_info=platform_info,
    )

    # Resumen final en consola
    print("\n" + "=" * 70)
    print(f"  BENCHMARK DE {concurrency} CONTENEDORES COMPLETADO CON ÉXITO")
    print("=" * 70)
    print(f"  * Duración Total   : {int(t_total // 60)}m {int(t_total % 60):02d}s ({t_total:.1f} s)")
    print(f"  * Archivo CSV      : {csv_file}")
    print(f"  * Reporte HTML     : {html_file}")
    print("=" * 70)


def main() -> None:
    asyncio.run(main_async())


if __name__ == "__main__":
    main()
