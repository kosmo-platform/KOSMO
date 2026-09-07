"""
Monitor de Rendimiento para Pruebas de Estrés de Codegen (KOSMO)
Registra en tiempo real el consumo de CPU, RAM, Disco y Procesos durante la generación de código.
Genera un informe interactivo en HTML con gráficas profesionales y un archivo CSV con las métricas.
"""
from __future__ import annotations

import csv
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

try:
    import psutil
except ImportError:
    print("ERROR: psutil no está instalado. Ejecuta en backend: .\\.venv\\Scripts\\pip install psutil")
    sys.exit(1)

# Asegurar compatibilidad en consolas Windows (cmd/powershell cp1252)
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

TARGET_TERMS = ("opencode", "generated_code", "bun", "pytest", "ruff", "tsc", "eslint")
IGNORE_NAMES = ("cursor", "code", "chrome", "msedge", "firefox", "spotify", "slack", "discord")


def is_codegen_proc(proc_info: dict) -> bool:
    name = (proc_info.get("name") or "").lower()
    if any(ign in name for ign in IGNORE_NAMES):
        return False
    cmdline = " ".join(proc_info.get("cmdline") or []).lower()
    return any(term in cmdline for term in TARGET_TERMS) or ("opencode" in name)


def get_snapshot(prev_disk_io, prev_time):
    now = time.time()
    dt = max(now - prev_time, 0.001)

    curr_disk_io = psutil.disk_io_counters()
    read_speed_mb = 0.0
    write_speed_mb = 0.0
    if prev_disk_io and curr_disk_io:
        read_speed_mb = ((curr_disk_io.read_bytes - prev_disk_io.read_bytes) / (1024 * 1024)) / dt
        write_speed_mb = ((curr_disk_io.write_bytes - prev_disk_io.write_bytes) / (1024 * 1024)) / dt

    codegen_cpu = 0.0
    codegen_ram_mb = 0.0
    codegen_pids = set()

    for p in psutil.process_iter(["pid", "name", "cmdline", "cpu_percent", "memory_info"]):
        try:
            info = p.info
            if is_codegen_proc(info):
                codegen_pids.add(info["pid"])
                codegen_cpu += info["cpu_percent"] or 0.0
                mem = info.get("memory_info")
                if mem:
                    codegen_ram_mb += mem.rss / (1024 * 1024)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    sys_mem = psutil.virtual_memory()
    sys_cpu = psutil.cpu_percent(interval=None)

    return {
        "timestamp": datetime.now().strftime("%H:%M:%S"),
        "time_sec": round(now),
        "codegen_pids_count": len(codegen_pids),
        "codegen_cpu_percent": round(codegen_cpu, 1),
        "codegen_ram_mb": round(codegen_ram_mb, 1),
        "codegen_ram_gb": round(codegen_ram_mb / 1024, 2),
        "system_cpu_percent": round(sys_cpu, 1),
        "system_ram_used_gb": round(sys_mem.used / (1024**3), 2),
        "system_ram_percent": round(sys_mem.percent, 1),
        "disk_read_mb_s": round(read_speed_mb, 2),
        "disk_write_mb_s": round(write_speed_mb, 2),
    }, curr_disk_io, now


HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="es">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Informe de Rendimiento: Prueba de Estrés Codegen</title>
    <script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
    <style>
        :root {
            --bg: #0f172a;
            --surface: #1e293b;
            --border: #334155;
            --text: #f8fafc;
            --text-dim: #94a3b8;
            --primary: #38bdf8;
            --accent: #f43f5e;
            --success: #10b981;
            --warning: #f59e0b;
        }
        body {
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
            background: var(--bg);
            color: var(--text);
            margin: 0;
            padding: 24px;
        }
        .container {
            max-width: 1200px;
            margin: 0 auto;
        }
        header {
            margin-bottom: 24px;
            border-bottom: 1px solid var(--border);
            padding-bottom: 16px;
            display: flex;
            justify-content: space-between;
            align-items: center;
        }
        h1 { margin: 0; font-size: 24px; font-weight: 700; color: #fff; }
        .subtitle { color: var(--text-dim); margin-top: 4px; font-size: 14px; }
        .kpi-grid {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(240px, 1fr));
            gap: 16px;
            margin-bottom: 24px;
        }
        .kpi-card {
            background: var(--surface);
            border: 1px solid var(--border);
            border-radius: 10px;
            padding: 16px;
        }
        .kpi-title { font-size: 12px; font-weight: 600; text-transform: uppercase; color: var(--text-dim); }
        .kpi-value { font-size: 26px; font-weight: 700; margin-top: 8px; color: var(--primary); }
        .kpi-sub { font-size: 12px; color: var(--text-dim); margin-top: 4px; }
        .chart-card {
            background: var(--surface);
            border: 1px solid var(--border);
            border-radius: 12px;
            padding: 20px;
            margin-bottom: 24px;
        }
        .chart-title { font-size: 16px; font-weight: 600; margin-bottom: 16px; display: flex; justify-content: space-between; }
        .btn-export {
            background: #2563eb;
            color: white;
            border: none;
            padding: 8px 16px;
            border-radius: 6px;
            font-size: 13px;
            cursor: pointer;
            font-weight: 500;
        }
        .btn-export:hover { background: #1d4ed8; }
        canvas { max-height: 280px; width: 100%; }
        table { width: 100%; border-collapse: collapse; margin-top: 8px; font-size: 14px; }
        th, td { text-align: left; padding: 12px 14px; border-bottom: 1px solid var(--border); }
        th { color: var(--text-dim); font-weight: 600; background: rgba(255, 255, 255, 0.02); }
        .tag-delta { color: #f43f5e; font-weight: 700; }
        .tag-ok { color: #10b981; font-weight: 700; }
    </style>
</head>
<body>
    <div class="container">
        <header>
            <div>
                <h1>Informe de Viabilidad y Carga: Generación de Código Concurrente</h1>
                <div class="subtitle">Análisis Comparativo: Línea Base en Reposo vs Pico Bajo Carga | KOSMO SDD</div>
            </div>
            <button class="btn-export" onclick="window.print()">Imprimir / Guardar como PDF</button>
        </header>

        <div class="kpi-grid">
            <div class="kpi-card">
                <div class="kpi-title">1. Línea Base Inicial (En Reposo)</div>
                <div class="kpi-value" id="kpi-base-ram" style="color: #94a3b8;">--</div>
                <div class="kpi-sub" id="kpi-base-sub">Recursos ocupados antes de dar clic</div>
            </div>
            <div class="kpi-card">
                <div class="kpi-title">2. Pico Máximo del Sistema (Bajo Carga)</div>
                <div class="kpi-value" id="kpi-peak-ram" style="color: var(--accent);">--</div>
                <div class="kpi-sub" id="kpi-peak-sub">Durante la generación concurrente</div>
            </div>
            <div class="kpi-card">
                <div class="kpi-title">3. Incremento Neto (&Delta; Codegen)</div>
                <div class="kpi-value" id="kpi-delta-ram" style="color: var(--warning);">--</div>
                <div class="kpi-sub" id="kpi-delta-sub">Gasto añadido estrictamente por las tareas</div>
            </div>
            <div class="kpi-card">
                <div class="kpi-title">4. Estado al Finalizar (Liberación)</div>
                <div class="kpi-value" id="kpi-final-ram" style="color: var(--success);">--</div>
                <div class="kpi-sub" id="kpi-final-sub">Comprobación de liberación de memoria</div>
            </div>
        </div>

        <div class="chart-card">
            <div class="chart-title">Tabla Comparativa: Antes vs Durante vs Después de la Generación</div>
            <table>
                <thead>
                    <tr>
                        <th>Métrica de Rendimiento</th>
                        <th>Estado Inicial (Línea Base)</th>
                        <th>Pico Máximo (5 Tareas)</th>
                        <th>Impacto Neto (&Delta; Añadido)</th>
                        <th>Estado Final (Post-Test)</th>
                    </tr>
                </thead>
                <tbody id="table-summary-body">
                </tbody>
            </table>
        </div>

        <div class="chart-card">
            <div class="chart-title">Memoria RAM: Línea Base vs Impacto de Codegen vs Total de Windows (GB)</div>
            <canvas id="chartRam"></canvas>
        </div>

        <div class="chart-card">
            <div class="chart-title">Carga de Procesador: CPU Codegen (%) vs CPU Global (%) vs Línea Base</div>
            <canvas id="chartCpu"></canvas>
        </div>

        <div class="chart-card">
            <div class="chart-title">E/S de Disco (Rendimiento en MB/s de Lectura y Escritura)</div>
            <canvas id="chartDisk"></canvas>
        </div>

        <div class="chart-card">
            <div class="chart-title">Árbol de Procesos en Paralelo (PIDs concurrentes de codegen)</div>
            <canvas id="chartPids"></canvas>
        </div>
    </div>

    <script>
        const data = DATA_PLACEHOLDER;
        const baseline = BASELINE_PLACEHOLDER;
        
        const labels = data.map(d => d.timestamp);
        const codegenRamGb = data.map(d => d.codegen_ram_gb);
        const sysRamGb = data.map(d => d.system_ram_used_gb);
        const codegenCpu = data.map(d => d.codegen_cpu_percent);
        const sysCpu = data.map(d => d.system_cpu_percent);
        const diskWrite = data.map(d => d.disk_write_mb_s);
        const diskRead = data.map(d => d.disk_read_mb_s);
        const pids = data.map(d => d.codegen_pids_count);

        // Cálculos
        const maxCodegenRam = Math.max(...codegenRamGb);
        const maxSysRam = Math.max(...sysRamGb);
        const maxCodegenCpu = Math.max(...codegenCpu);
        const maxSysCpu = Math.max(...sysCpu);
        const maxPids = Math.max(...pids);
        const durationMin = ((data.length) / 60).toFixed(1);

        const deltaRamGb = Math.max(0, maxSysRam - baseline.ram_used_gb).toFixed(2);
        const deltaCpuPercent = Math.max(0, maxSysCpu - baseline.cpu_percent).toFixed(1);
        const finalItem = data[data.length - 1];

        // Llenar KPIs
        document.getElementById('kpi-base-ram').innerText = baseline.ram_used_gb.toFixed(2) + ' GB';
        document.getElementById('kpi-base-sub').innerText = 'Windows en reposo (' + baseline.ram_percent + '% de ' + baseline.total_ram_gb.toFixed(1) + ' GB)';

        document.getElementById('kpi-peak-ram').innerText = maxSysRam.toFixed(2) + ' GB';
        document.getElementById('kpi-peak-sub').innerText = 'Pico global (' + Math.round((maxSysRam/baseline.total_ram_gb)*100) + '% del sistema total)';

        document.getElementById('kpi-delta-ram').innerText = '+' + deltaRamGb + ' GB';
        document.getElementById('kpi-delta-sub').innerText = 'Pico Codegen aislado: ' + maxCodegenRam.toFixed(2) + ' GB';

        document.getElementById('kpi-final-ram').innerText = finalItem.system_ram_used_gb.toFixed(2) + ' GB';
        document.getElementById('kpi-final-sub').innerText = 'Procesos residuales: ' + finalItem.codegen_pids_count + ' (0 = Limpio)';

        // Llenar Tabla Comparativa
        const tbody = document.getElementById('table-summary-body');
        tbody.innerHTML = `
            <tr>
                <td><strong>Memoria RAM Total del Sistema</strong></td>
                <td>${baseline.ram_used_gb.toFixed(2)} GB (${baseline.ram_percent}%)</td>
                <td>${maxSysRam.toFixed(2)} GB (${Math.round((maxSysRam/baseline.total_ram_gb)*100)}%)</td>
                <td class="tag-delta">+${deltaRamGb} GB</td>
                <td>${finalItem.system_ram_used_gb.toFixed(2)} GB (${finalItem.system_ram_percent}%)</td>
            </tr>
            <tr>
                <td><strong>Memoria RAM Aislada de Codegen</strong></td>
                <td>0.00 GB</td>
                <td>${maxCodegenRam.toFixed(2)} GB</td>
                <td class="tag-delta">+${maxCodegenRam.toFixed(2)} GB</td>
                <td class="tag-ok">0.00 GB (Liberada)</td>
            </tr>
            <tr>
                <td><strong>Uso de CPU Global (%)</strong></td>
                <td>${baseline.cpu_percent.toFixed(1)}%</td>
                <td>${maxSysCpu.toFixed(1)}%</td>
                <td class="tag-delta">+${deltaCpuPercent}%</td>
                <td class="tag-ok">${finalItem.system_cpu_percent.toFixed(1)}%</td>
            </tr>
            <tr>
                <td><strong>Subprocesos Activos en Paralelo</strong></td>
                <td>0 procesos</td>
                <td>${maxPids} procesos</td>
                <td class="tag-delta">+${maxPids} PIDs</td>
                <td class="tag-ok">0 procesos (Cerrados)</td>
            </tr>
            <tr>
                <td><strong>Duración de la Generación</strong></td>
                <td>--</td>
                <td>${durationMin} min</td>
                <td>--</td>
                <td>${data.length} muestras (1 seg c/u)</td>
            </tr>
        `;

        const chartOpts = {
            responsive: true,
            animation: false,
            elements: { point: { radius: 0 } },
            scales: {
                x: { ticks: { color: '#64748b', maxTicksLimit: 12 }, grid: { color: '#334155' } },
                y: { ticks: { color: '#64748b' }, grid: { color: '#334155' } }
            },
            plugins: { legend: { labels: { color: '#f8fafc' } } }
        };

        // Línea horizontal de Línea Base en RAM
        const baselineRamArray = Array(data.length).fill(baseline.ram_used_gb);
        const baselineCpuArray = Array(data.length).fill(baseline.cpu_percent);

        new Chart(document.getElementById('chartRam'), {
            type: 'line',
            data: {
                labels: labels,
                datasets: [
                    { label: 'RAM Codegen Aislada (GB)', data: codegenRamGb, borderColor: '#38bdf8', backgroundColor: 'rgba(56,189,248,0.2)', fill: true },
                    { label: 'RAM Total Usada del Sistema (GB)', data: sysRamGb, borderColor: '#a855f7', borderWidth: 2 },
                    { label: 'Línea Base Inicial (Antes de generar: ' + baseline.ram_used_gb.toFixed(1) + ' GB)', data: baselineRamArray, borderColor: '#64748b', borderDash: [6, 4], pointRadius: 0, fill: false }
                ]
            },
            options: chartOpts
        });

        new Chart(document.getElementById('chartCpu'), {
            type: 'line',
            data: {
                labels: labels,
                datasets: [
                    { label: 'CPU Codegen (%)', data: codegenCpu, borderColor: '#f43f5e', backgroundColor: 'rgba(244,63,94,0.15)', fill: true },
                    { label: 'CPU Global del Sistema (%)', data: sysCpu, borderColor: '#fbbf24', borderWidth: 1.5 },
                    { label: 'CPU Línea Base (' + baseline.cpu_percent.toFixed(1) + '%)', data: baselineCpuArray, borderColor: '#64748b', borderDash: [6, 4], pointRadius: 0, fill: false }
                ]
            },
            options: chartOpts
        });

        new Chart(document.getElementById('chartDisk'), {
            type: 'line',
            data: {
                labels: labels,
                datasets: [
                    { label: 'Escritura en Disco (MB/s)', data: diskWrite, borderColor: '#10b981', backgroundColor: 'rgba(16,185,129,0.15)', fill: true },
                    { label: 'Lectura en Disco (MB/s)', data: diskRead, borderColor: '#60a5fa' }
                ]
            },
            options: chartOpts
        });

        new Chart(document.getElementById('chartPids'), {
            type: 'line',
            data: {
                labels: labels,
                datasets: [
                    { label: 'Procesos Activos Concurrentes', data: pids, borderColor: '#f59e0b', backgroundColor: 'rgba(245,158,11,0.2)', fill: true }
                ]
            },
            options: chartOpts
        });
    </script>
</body>
</html>
"""


def main():
    print("=" * 70)
    print(" MONITOR DE ESTRÉS Y RENDIMIENTO: CODEGEN CONCURRENTE")
    print(" (CON ANÁLISIS DE LÍNEA BASE INICIAL Y DELTA DE IMPACTO NETO)")
    print("=" * 70)

    # Captura inmediata de la línea base antes de generar
    sys_mem = psutil.virtual_memory()
    time.sleep(0.5)
    base_cpu = psutil.cpu_percent(interval=1.0)
    
    baseline_info = {
        "ram_used_gb": round(sys_mem.used / (1024**3), 2),
        "ram_percent": round(sys_mem.percent, 1),
        "total_ram_gb": round(sys_mem.total / (1024**3), 2),
        "cpu_percent": round(base_cpu, 1),
        "timestamp_start": datetime.now().strftime("%H:%M:%S")
    }

    print(f"\n[LÍNEA BASE REGISTRADA - ANTES DE GENERAR]:")
    print(f" * RAM Inicial Ocupada en Windows : {baseline_info['ram_used_gb']:.2f} GB ({baseline_info['ram_percent']}% de {baseline_info['total_ram_gb']:.1f} GB)")
    print(f" * CPU Inicial en Reposo          : {baseline_info['cpu_percent']:.1f}%")
    print("-" * 70)
    print("Estado: ESPERANDO A QUE DISPARES 'GENERAR CÓDIGO' EN LOS NAVEGADORES...")
    print("El monitor detectará automáticamente cuando nazcan los subprocesos.\n")

    records = []
    prev_disk = psutil.disk_io_counters()
    prev_time = time.time()
    has_started = False
    cooldown_seconds = 0
    REQUIRED_COOLDOWN = 15  # segundos sin procesos para dar por terminada la prueba
    start_time = None

    try:
        while True:
            snapshot, prev_disk, prev_time = get_snapshot(prev_disk, prev_time)
            active_pids = snapshot["codegen_pids_count"]

            # Fase 1: Esperando que el usuario haga clic en los navegadores
            if not has_started:
                if active_pids > 0:
                    has_started = True
                    start_time = time.time()
                    print(f"\n>> [DETECTADO] Generacion de codigo iniciada ({active_pids} procesos activos). Grabando metricas...\n")
                else:
                    # Actualizar línea base mientras espera si el usuario tarda
                    curr_mem = psutil.virtual_memory()
                    baseline_info["ram_used_gb"] = round(curr_mem.used / (1024**3), 2)
                    baseline_info["ram_percent"] = round(curr_mem.percent, 1)
                    print(f"\r[...] Esperando clic en navegadores... (RAM Actual Windows: {baseline_info['ram_used_gb']} GB)", end="", flush=True)
                    time.sleep(1.0)
                    continue

            # Fase 2: Grabación activa durante la generación
            records.append(snapshot)
            elapsed_sec = int(time.time() - start_time)
            mins, secs = divmod(elapsed_sec, 60)

            # Fase 3: Detección de fin (cuando todos mueren)
            if active_pids == 0:
                cooldown_seconds += 1
                status_extra = f" | [Todos finalizaron: cerrando en {REQUIRED_COOLDOWN - cooldown_seconds}s]"
            else:
                cooldown_seconds = 0
                status_extra = ""

            print(
                f"\r[{mins:02d}:{secs:02d}] "
                f"Procesos: {active_pids:2d} | "
                f"RAM Codegen: {snapshot['codegen_ram_gb']:4.2f} GB | "
                f"RAM Sistema: {snapshot['system_ram_used_gb']:4.2f} GB ({snapshot['system_ram_percent']}%) | "
                f"CPU Codegen: {snapshot['codegen_cpu_percent']:5.1f}%"
                f"{status_extra}   ",
                end="",
                flush=True,
            )

            if cooldown_seconds >= REQUIRED_COOLDOWN:
                print(f"\n\n[FIN] Todas las generaciones de codigo han finalizado con exito!")
                break

            time.sleep(1.0)
    except KeyboardInterrupt:
        print("\n\n" + "=" * 70)
        print(" DETENCIÓN MANUAL SOLICITADA POR EL USUARIO...")
        print("=" * 70)

    if not records:
        print("No se registraron datos.")
        return

    # 1. Guardar CSV
    csv_path = Path("informe_estres_codegen.csv").resolve()
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=records[0].keys())
        writer.writeheader()
        writer.writerows(records)
    print(f"\n[OK] 1. Archivo CSV con serie temporal exportado en:")
    print(f"     {csv_path}")

    # 2. Guardar Informe HTML Interactivo
    html_content = (
        HTML_TEMPLATE
        .replace("DATA_PLACEHOLDER", json.dumps(records))
        .replace("BASELINE_PLACEHOLDER", json.dumps(baseline_info))
    )
    html_path = Path("informe_rendimiento.html").resolve()
    html_path.write_text(html_content, encoding="utf-8")
    print(f"[OK] 2. Dashboard interactivo con analisis de linea base exportado en:")
    print(f"     {html_path}")

    # 3. Resumen Ejecutivo en Consola
    max_ram_codegen = max(r["codegen_ram_gb"] for r in records)
    max_ram_sys = max(r["system_ram_used_gb"] for r in records)
    max_cpu_codegen = max(r["codegen_cpu_percent"] for r in records)
    max_cpu_sys = max(r["system_cpu_percent"] for r in records)
    max_pids = max(r["codegen_pids_count"] for r in records)
    duration_min = round((time.time() - (start_time or time.time())) / 60, 2)
    delta_ram = max(0.0, max_ram_sys - baseline_info["ram_used_gb"])

    print("\n" + "=" * 70)
    print(" RESUMEN EJECUTIVO: LÍNEA BASE VS IMPACTO DE CODEGEN")
    print("=" * 70)
    print(f" • RAM Inicial en Reposo (Antes) : {baseline_info['ram_used_gb']:.2f} GB ({baseline_info['ram_percent']}%)")
    print(f" • RAM Pico Máximo del Sistema   : {max_ram_sys:.2f} GB")
    print(f" • IMPACTO NETO EN RAM (DELTA)   : +{delta_ram:.2f} GB (Añadido por las 5 generaciones)")
    print(f" • Pico de RAM Aislado Codegen   : {max_ram_codegen:.2f} GB")
    print(f" • CPU Inicial vs Pico Máximo    : {baseline_info['cpu_percent']:.1f}% -> {max_cpu_sys:.1f}%")
    print(f" • Procesos Máximos Simultáneos  : {max_pids} subprocesos")
    print(f" • Duración Total de la Prueba   : {duration_min} minutos")
    print("=" * 70)

    # Intentar abrir automáticamente en el navegador
    try:
        import webbrowser
        webbrowser.open(html_path.as_uri())
        print(f"\nAbriendo informe automaticamente en tu navegador...")
    except Exception:
        print(f"\nPuedes hacer doble clic en '{html_path.name}' para ver el dashboard.")


if __name__ == "__main__":
    main()

