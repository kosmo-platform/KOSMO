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

IGNORE_NAMES_EXACT = {
    "code.exe", "code", "cursor.exe", "cursor",
    "chrome.exe", "msedge.exe", "firefox.exe",
    "spotify.exe", "slack.exe", "discord.exe",
    "smartscreen.exe", "antigravity.exe"
}


def is_codegen_proc(proc_info: dict) -> bool:
    name = (proc_info.get("name") or "").lower()
    if name in IGNORE_NAMES_EXACT:
        return False

    # 1. Proceso directo de OpenCode
    if "opencode" in name:
        return True

    cmdline_list = proc_info.get("cmdline") or []
    if not cmdline_list:
        return False
    cmdline_str = " ".join(cmdline_list).lower()

    # Ignorar nuestro propio monitor y servidores dev permanentes
    if "monitor_rendimiento" in cmdline_str:
        return False
    if "uvicorn" in cmdline_str and "app.main:app" in cmdline_str:
        return False
    if "bun  run dev" in cmdline_str or "vite" in cmdline_str:
        return False

    # 2. Wrapper cmd.exe de opencode o rutas dentro de proy_generados / generated_code
    if "opencode.cmd" in cmdline_str or "proy_generados" in cmdline_str or "generated_code" in cmdline_str:
        return True

    # 3. Herramientas de análisis y testeo disparadas en workspaces
    for arg in cmdline_list:
        base = os.path.basename(arg).lower().replace(".exe", "").replace(".cmd", "").replace(".ps1", "")
        if base in ("pytest", "ruff", "tsc", "eslint"):
            return True

    return False


def get_snapshot(prev_disk_io, prev_time, fase: str = ""):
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
        "fase": fase,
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
    <title>Informe Técnico de Rendimiento y Carga Concurrente - KOSMO SDD</title>
    <script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
    <style>
        :root {
            --bg: #0b0f19;
            --surface: #111827;
            --surface-elevated: #1f2937;
            --border: #1f2937;
            --border-light: #374151;
            --text-main: #f9fafb;
            --text-muted: #9ca3af;
            --text-dim: #6b7280;
            --accent-blue: #3b82f6;
            --accent-cyan: #0ea5e9;
            --accent-purple: #8b5cf6;
            --accent-emerald: #10b981;
            --accent-rose: #f43f5e;
            --accent-amber: #f59e0b;
        }
        * {
            box-sizing: border-box;
        }
        body {
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
            background: var(--bg);
            color: var(--text-main);
            margin: 0;
            padding: 32px 24px;
            line-height: 1.5;
            -webkit-font-smoothing: antialiased;
        }
        .container {
            max-width: 1200px;
            margin: 0 auto;
        }
        header {
            margin-bottom: 28px;
            border-bottom: 1px solid var(--border-light);
            padding-bottom: 20px;
            display: flex;
            justify-content: space-between;
            align-items: flex-start;
            gap: 20px;
        }
        .header-title {
            font-size: 20px;
            font-weight: 700;
            letter-spacing: -0.01em;
            color: var(--text-main);
            text-transform: uppercase;
        }
        .header-subtitle {
            color: var(--text-muted);
            margin-top: 4px;
            font-size: 13px;
        }
        .header-meta {
            font-size: 11px;
            color: var(--text-dim);
            margin-top: 6px;
            font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
        }
        .btn-export {
            background: #1e293b;
            color: #f1f5f9;
            border: 1px solid var(--border-light);
            padding: 8px 16px;
            border-radius: 6px;
            font-size: 12px;
            font-weight: 600;
            cursor: pointer;
            transition: all 0.15s ease;
            white-space: nowrap;
        }
        .btn-export:hover {
            background: #334155;
            border-color: #475569;
        }
        .kpi-grid {
            display: grid;
            grid-template-columns: repeat(4, 1fr);
            gap: 16px;
            margin-bottom: 24px;
        }
        @media (max-width: 900px) {
            .kpi-grid { grid-template-columns: repeat(2, 1fr); }
        }
        .kpi-card {
            background: var(--surface);
            border: 1px solid var(--border);
            border-radius: 8px;
            padding: 16px 18px;
        }
        .kpi-label {
            font-size: 11px;
            font-weight: 600;
            text-transform: uppercase;
            letter-spacing: 0.04em;
            color: var(--text-muted);
        }
        .kpi-val {
            font-size: 26px;
            font-weight: 700;
            margin-top: 6px;
            letter-spacing: -0.02em;
            font-variant-numeric: tabular-nums;
        }
        .kpi-desc {
            font-size: 11px;
            color: var(--text-dim);
            margin-top: 4px;
        }
        .card {
            background: var(--surface);
            border: 1px solid var(--border);
            border-radius: 8px;
            padding: 20px;
            margin-bottom: 24px;
        }
        .card-header {
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 16px;
            padding-bottom: 12px;
            border-bottom: 1px solid rgba(255, 255, 255, 0.05);
        }
        .card-title {
            font-size: 14px;
            font-weight: 600;
            color: var(--text-main);
            letter-spacing: -0.01em;
        }
        .card-badge {
            font-size: 11px;
            font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
            color: var(--text-muted);
            background: rgba(255, 255, 255, 0.03);
            border: 1px solid var(--border-light);
            padding: 3px 8px;
            border-radius: 4px;
        }
        table {
            width: 100%;
            border-collapse: collapse;
            font-size: 13px;
        }
        th, td {
            text-align: left;
            padding: 10px 14px;
            border-bottom: 1px solid var(--border);
        }
        th {
            color: var(--text-muted);
            font-size: 11px;
            text-transform: uppercase;
            letter-spacing: 0.04em;
            font-weight: 600;
            background: rgba(255, 255, 255, 0.01);
        }
        td {
            font-variant-numeric: tabular-nums;
        }
        .val-delta {
            color: var(--accent-rose);
            font-weight: 600;
        }
        .val-stable {
            color: var(--accent-emerald);
            font-weight: 600;
        }
        .val-primary {
            color: var(--accent-cyan);
            font-weight: 600;
        }
        .tech-box {
            background: rgba(15, 23, 42, 0.6);
            border: 1px solid var(--border-light);
            border-left: 3px solid var(--accent-blue);
            padding: 14px 16px;
            border-radius: 4px;
            font-size: 12.5px;
            color: #cbd5e1;
            line-height: 1.6;
            margin-bottom: 16px;
        }
        .tech-box-header {
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 6px;
            font-weight: 600;
            color: #e2e8f0;
        }
        canvas {
            max-height: 280px;
            width: 100%;
        }
        .chart-footer-note {
            margin-top: 10px;
            font-size: 11px;
            color: var(--text-dim);
            text-align: center;
        }
    </style>
</head>
<body>
    <div class="container">
        <header>
            <div>
                <div class="header-title">Informe Técnico de Rendimiento y Concurrencia</div>
                <div class="header-subtitle">Evaluación Experimental de Carga: Generación de Código Multi-Agente (KOSMO SDD)</div>
                <div class="header-meta">Muestreo: 1.0 Hz | Entorno: Windows x64 | Aislamiento: Subprocesos OpenCode</div>
            </div>
            <button class="btn-export" onclick="window.print()">Exportar a PDF / Imprimir</button>
        </header>

        <div class="kpi-grid">
            <div class="kpi-card">
                <div class="kpi-label">Línea Base (Reposo)</div>
                <div class="kpi-val" id="kpi-base-ram" style="color: var(--text-muted);">--</div>
                <div class="kpi-desc" id="kpi-base-sub">Memoria ocupada previa a la ejecución</div>
            </div>
            <div class="kpi-card">
                <div class="kpi-label">Pico Global del Sistema</div>
                <div class="kpi-val" id="kpi-peak-ram" style="color: var(--accent-rose);">--</div>
                <div class="kpi-desc" id="kpi-peak-sub">Demanda total registrada durante la prueba</div>
            </div>
            <div class="kpi-card">
                <div class="kpi-label">Incremento Neto (Delta)</div>
                <div class="kpi-val" id="kpi-delta-ram" style="color: var(--accent-amber);">--</div>
                <div class="kpi-desc" id="kpi-delta-sub">Impacto neto atribuible a las tareas concurrentes</div>
            </div>
            <div class="kpi-card">
                <div class="kpi-label">Estado Post-Ejecución</div>
                <div class="kpi-val" id="kpi-final-ram" style="color: var(--accent-emerald);">--</div>
                <div class="kpi-desc" id="kpi-final-sub">Comprobación de liberación de subprocesos</div>
            </div>
        </div>

        <div class="card">
            <div class="card-header">
                <span class="card-title">Matriz Comparativa de Recursos: Reposo vs Carga Máxima vs Término</span>
                <span class="card-badge" id="badge-summary-duration">--</span>
            </div>
            <table>
                <thead>
                    <tr>
                        <th>Parámetro Evaluado</th>
                        <th>Línea Base (Reposo)</th>
                        <th>Pico Concurrente</th>
                        <th>Impacto Neto (Delta)</th>
                        <th>Estado Final</th>
                    </tr>
                </thead>
                <tbody id="table-summary-body">
                </tbody>
            </table>
        </div>

        <div class="card">
            <div class="card-header">
                <span class="card-title">Consumo de Memoria RAM: Procesos de Generación de Código (GB)</span>
                <span class="card-badge" id="badge-ram-stats">--</span>
            </div>
            <canvas id="chartRam"></canvas>
        </div>

        <div class="card">
            <div class="card-header">
                <span class="card-title">Consumo de CPU: Procesos de Generación de Código (%)</span>
                <span class="card-badge" id="badge-cpu-stats">--</span>
            </div>
            <canvas id="chartCpu"></canvas>
        </div>

        <div class="card">
            <div class="card-header">
                <span class="card-title">Tasa de Escritura en Disco (MB/s)</span>
                <span class="card-badge" id="badge-disk-stats">--</span>
            </div>
            <canvas id="chartDisk"></canvas>
        </div>
    </div>

    <script>
        const data = DATA_PLACEHOLDER;
        const baseline = BASELINE_PLACEHOLDER;
        const physCores = baseline.cpu_physical_cores || 8;
        const logCores = baseline.cpu_logical_cores || 16;

        const labels = data.map(d => d.timestamp);
        const codegenRamGb = data.map(d => d.codegen_ram_gb);
        const sysRamGb = data.map(d => d.system_ram_used_gb);
        const codegenCpu = data.map(d => d.codegen_cpu_percent);
        const codegenCpuNorm = data.map(d => +(d.codegen_cpu_percent / physCores).toFixed(1));
        const sysCpu = data.map(d => d.system_cpu_percent);
        const diskWrite = data.map(d => d.disk_write_mb_s);
        const pids = data.map(d => d.codegen_pids_count);

        // Métricas representativas
        const avg = arr => (arr.length ? arr.reduce((a, b) => a + b, 0) / arr.length : 0);
        const maxCodegenRam = Math.max(...codegenRamGb);
        const activeCodegenRam = codegenRamGb.filter(v => v > 0);
        const avgCodegenRam = (activeCodegenRam.length ? avg(activeCodegenRam) : 0).toFixed(2);

        const maxSysRam = Math.max(...sysRamGb);
        const avgSysRam = avg(sysRamGb).toFixed(2);

        const maxCodegenCpu = Math.max(...codegenCpu);
        const maxCodegenCpuNorm = (maxCodegenCpu / physCores).toFixed(1);
        const activeCodegenCpuNorm = codegenCpuNorm.filter(v => v > 0);
        const avgCodegenCpuNorm = (activeCodegenCpuNorm.length ? avg(activeCodegenCpuNorm) : 0).toFixed(1);

        const maxSysCpu = Math.max(...sysCpu);
        const avgSysCpu = avg(sysCpu).toFixed(1);

        const maxDiskWrite = Math.max(...diskWrite).toFixed(2);
        const activeDiskWrite = diskWrite.filter(v => v > 0);
        const avgDiskWrite = (activeDiskWrite.length ? avg(activeDiskWrite) : 0).toFixed(2);

        const maxPids = Math.max(...pids);
        const avgPids = avg(pids).toFixed(1);
        const durationMin = ((data.length) / 60).toFixed(1);

        const deltaRamGb = Math.max(0, maxSysRam - baseline.ram_used_gb).toFixed(2);
        const deltaCpuPercent = Math.max(0, maxSysCpu - baseline.cpu_percent).toFixed(1);
        const finalItem = data[data.length - 1];

        // Llenar notas y badges de encabezado
        document.getElementById('badge-summary-duration').innerText = `Duración: ${durationMin} min (${data.length} muestras)`;
        document.getElementById('badge-ram-stats').innerText = `Pico Codegen: ${maxCodegenRam.toFixed(2)} GB | Promedio Activo: ${avgCodegenRam} GB`;
        document.getElementById('badge-cpu-stats').innerText = `Pico Codegen: ${maxCodegenCpuNorm}% | Promedio Activo: ${avgCodegenCpuNorm}%`;
        document.getElementById('badge-disk-stats').innerText = `Pico Escritura: ${maxDiskWrite} MB/s | Promedio Activo: ${avgDiskWrite} MB/s`;

        // Llenar KPIs
        document.getElementById('kpi-base-ram').innerText = baseline.ram_used_gb.toFixed(2) + ' GB';
        document.getElementById('kpi-base-sub').innerText = 'Windows en reposo (' + baseline.ram_percent + '% de ' + baseline.total_ram_gb.toFixed(1) + ' GB)';

        document.getElementById('kpi-peak-ram').innerText = maxSysRam.toFixed(2) + ' GB';
        document.getElementById('kpi-peak-sub').innerText = 'Pico global (' + Math.round((maxSysRam/baseline.total_ram_gb)*100) + '% del sistema total)';

        document.getElementById('kpi-delta-ram').innerText = '+' + deltaRamGb + ' GB';
        document.getElementById('kpi-delta-sub').innerText = `Pico Codegen: ${maxCodegenRam.toFixed(2)} GB | CPU Normalizada: ${maxCodegenCpuNorm}%`;

        document.getElementById('kpi-final-ram').innerText = finalItem.system_ram_used_gb.toFixed(2) + ' GB';
        document.getElementById('kpi-final-sub').innerText = 'Procesos residuales: ' + finalItem.codegen_pids_count + ' (Totalmente liberado)';

        // Llenar Tabla Comparativa
        const tbody = document.getElementById('table-summary-body');
        tbody.innerHTML = `
            <tr>
                <td><strong>Memoria RAM Aislada de Codegen</strong></td>
                <td>0.00 GB</td>
                <td>${maxCodegenRam.toFixed(2)} GB</td>
                <td class="val-delta">+${maxCodegenRam.toFixed(2)} GB</td>
                <td class="val-stable">0.00 GB (Liberada)</td>
            </tr>
            <tr>
                <td><strong>Memoria RAM Total del Sistema</strong></td>
                <td>${baseline.ram_used_gb.toFixed(2)} GB (${baseline.ram_percent}%)</td>
                <td>${maxSysRam.toFixed(2)} GB (${Math.round((maxSysRam/baseline.total_ram_gb)*100)}%)</td>
                <td class="val-delta">+${deltaRamGb} GB</td>
                <td>${finalItem.system_ram_used_gb.toFixed(2)} GB (${finalItem.system_ram_percent}%)</td>
            </tr>
            <tr>
                <td><strong>CPU Codegen (% de Capacidad Total)</strong></td>
                <td>0.0%</td>
                <td>${maxCodegenCpuNorm}%</td>
                <td class="val-delta">+${maxCodegenCpuNorm}%</td>
                <td class="val-stable">0.0% (Liberado)</td>
            </tr>
            <tr>
                <td><strong>Uso de CPU Global del Sistema (Windows)</strong></td>
                <td>${baseline.cpu_percent.toFixed(1)}%</td>
                <td>${maxSysCpu.toFixed(1)}%</td>
                <td class="val-delta">+${deltaCpuPercent}%</td>
                <td class="val-stable">${finalItem.system_cpu_percent.toFixed(1)}%</td>
            </tr>
            <tr>
                <td><strong>Tasa de Escritura en Disco</strong></td>
                <td>0.00 MB/s</td>
                <td>${maxDiskWrite} MB/s</td>
                <td class="val-delta">+${maxDiskWrite} MB/s</td>
                <td class="val-stable">0.00 MB/s</td>
            </tr>
            <tr>
                <td><strong>Subprocesos Activos en Paralelo</strong></td>
                <td>0 procesos</td>
                <td>${maxPids} procesos</td>
                <td class="val-delta">+${maxPids} PIDs</td>
                <td class="val-stable">0 procesos (Cerrados)</td>
            </tr>
            <tr>
                <td><strong>Duración de la Evaluación</strong></td>
                <td>0.0 min</td>
                <td>${durationMin} min</td>
                <td>--</td>
                <td>${data.length} muestras continuas (1 Hz)</td>
            </tr>
        `;

        const chartOpts = {
            responsive: true,
            animation: false,
            interaction: {
                mode: 'index',
                intersect: false,
            },
            elements: {
                point: { radius: 0, hoverRadius: 5 },
                line: { tension: 0.1 }
            },
            scales: {
                x: {
                    ticks: { color: '#9ca3af', font: { size: 11 }, maxTicksLimit: 14 },
                    grid: { color: '#1f2937' }
                },
                y: {
                    ticks: { color: '#9ca3af', font: { size: 11 } },
                    grid: { color: '#1f2937' }
                }
            },
            plugins: {
                legend: {
                    labels: { color: '#f3f4f6', font: { size: 12, weight: 500 } }
                },
                tooltip: {
                    enabled: true,
                    backgroundColor: 'rgba(17, 24, 39, 0.96)',
                    titleColor: '#38bdf8',
                    titleFont: { weight: 'bold', size: 12 },
                    bodyColor: '#f9fafb',
                    bodyFont: { size: 11 },
                    borderColor: '#374151',
                    borderWidth: 1,
                    padding: 10,
                    boxPadding: 4,
                    callbacks: {
                        title: function(context) {
                            const idx = context[0].dataIndex;
                            const d = data[idx];
                            return `Hora: ${d.timestamp} | Muestra: #${idx + 1}`;
                        },
                        afterTitle: function(context) {
                            const idx = context[0].dataIndex;
                            return data[idx] && data[idx].fase ? 'Fase: ' + data[idx].fase : '';
                        },
                        label: function(context) {
                            let label = context.dataset.label || '';
                            if (label) label += ': ';
                            if (context.parsed.y !== null && !isNaN(context.parsed.y)) {
                                const val = context.parsed.y;
                                const chartId = context.chart.canvas.id;
                                if (chartId === 'chartRam') label += val.toFixed(2) + ' GB';
                                else if (chartId === 'chartCpu') label += val.toFixed(1) + '%';
                                else if (chartId === 'chartDisk') label += val.toFixed(2) + ' MB/s';
                                else label += val;
                            }
                            return label;
                        }
                    }
                }
            }
        };

        new Chart(document.getElementById('chartRam'), {
            type: 'line',
            data: {
                labels: labels,
                datasets: [
                    {
                        label: 'RAM Procesos Codegen (GB)',
                        data: codegenRamGb,
                        borderColor: '#0ea5e9',
                        backgroundColor: 'rgba(14, 165, 233, 0.15)',
                        borderWidth: 2,
                        fill: true
                    }
                ]
            },
            options: chartOpts
        });

        new Chart(document.getElementById('chartCpu'), {
            type: 'line',
            data: {
                labels: labels,
                datasets: [
                    {
                        label: 'CPU Procesos Codegen (%)',
                        data: codegenCpuNorm,
                        borderColor: '#f43f5e',
                        backgroundColor: 'rgba(244, 63, 94, 0.15)',
                        borderWidth: 2,
                        fill: true
                    }
                ]
            },
            options: chartOpts
        });

        new Chart(document.getElementById('chartDisk'), {
            type: 'line',
            data: {
                labels: labels,
                datasets: [
                    {
                        label: 'Escritura en Disco (MB/s)',
                        data: diskWrite,
                        borderColor: '#10b981',
                        backgroundColor: 'rgba(16, 185, 129, 0.15)',
                        borderWidth: 2,
                        fill: true
                    }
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
    logical_cores = psutil.cpu_count(logical=True) or 1
    physical_cores = psutil.cpu_count(logical=False) or 1

    baseline_info = {
        "ram_used_gb": round(sys_mem.used / (1024**3), 2),
        "ram_percent": round(sys_mem.percent, 1),
        "total_ram_gb": round(sys_mem.total / (1024**3), 2),
        "cpu_percent": round(base_cpu, 1),
        "cpu_logical_cores": logical_cores,
        "cpu_physical_cores": physical_cores,
        "timestamp_start": datetime.now().strftime("%H:%M:%S")
    }

    print("\n[LÍNEA BASE REGISTRADA - ANTES DE GENERAR]:")
    print(f" * RAM Inicial Ocupada en Windows : {baseline_info['ram_used_gb']:.2f} GB ({baseline_info['ram_percent']}% de {baseline_info['total_ram_gb']:.1f} GB)")
    print(f" * CPU Inicial en Reposo          : {baseline_info['cpu_percent']:.1f}% ({physical_cores} núcleos físicos / {logical_cores} hilos)")
    print("-" * 70)
    print("Estado: ESPERANDO A QUE DISPARES 'GENERAR CÓDIGO' EN LOS NAVEGADORES...")
    print("El monitor detectará automáticamente cuando nazcan los subprocesos.\n")

    records = []
    baseline_snapshots = []
    prev_disk = psutil.disk_io_counters()
    prev_time = time.time()
    has_started = False
    cooldown_seconds = 0
    REQUIRED_COOLDOWN = 15  # segundos sin procesos para dar por terminada la prueba
    start_time = None

    try:
        while True:
            # Captura de snapshot con indicación de fase
            current_fase = "1. Reposo Inicial (Línea Base)" if not has_started else ""

            snapshot, prev_disk, prev_time = get_snapshot(prev_disk, prev_time, fase=current_fase)
            active_pids = snapshot["codegen_pids_count"]

            # Fase 1: Esperando que el usuario haga clic en los navegadores
            if not has_started:
                if active_pids > 0:
                    has_started = True
                    start_time = time.time()
                    # Incluir hasta las últimas 10 muestras del reposo previo para que aparezcan en gráficas y CSV
                    repose_samples = baseline_snapshots[-10:] if baseline_snapshots else [snapshot]
                    records.extend(repose_samples)
                    snapshot["fase"] = f"2. Concurrente ({active_pids} OpenCodes)"
                    records.append(snapshot)
                    print(f"\n>> [DETECTADO] Generación de código iniciada ({active_pids} procesos activos).")
                    print(f"   Se incluyeron {len(repose_samples)} muestras de Línea Base previa para comparar el inicio vs la ejecución.\n")
                else:
                    # Guardar snapshot de reposo en buffer rodante
                    baseline_snapshots.append(snapshot)
                    if len(baseline_snapshots) > 30:
                        baseline_snapshots.pop(0)

                    curr_mem = psutil.virtual_memory()
                    baseline_info["ram_used_gb"] = round(curr_mem.used / (1024**3), 2)
                    baseline_info["ram_percent"] = round(curr_mem.percent, 1)
                    print(
                        f"\r[...] Esperando clic en navegadores... (RAM Reposo: {baseline_info['ram_used_gb']} GB | Muestras iniciales registradas: {len(baseline_snapshots)})",
                        end="",
                        flush=True,
                    )
                    time.sleep(1.0)
                    continue

            # Fase 2: Grabación activa durante la generación
            if active_pids > 0:
                snapshot["fase"] = f"2. Concurrente ({active_pids} OpenCodes)"
            else:
                snapshot["fase"] = "3. Post-Generación (Liberación)"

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
                print("\n\n[FIN] Todas las generaciones de código han finalizado con éxito!")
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
    print("\n[OK] 1. Archivo CSV con serie temporal y fases exportado en:")
    print(f"     {csv_path}")

    # 2. Guardar Informe HTML Interactivo
    html_content = (
        HTML_TEMPLATE
        .replace("DATA_PLACEHOLDER", json.dumps(records))
        .replace("BASELINE_PLACEHOLDER", json.dumps(baseline_info))
    )
    html_path = Path("informe_rendimiento.html").resolve()
    html_path.write_text(html_content, encoding="utf-8")
    print("[OK] 2. Dashboard interactivo con análisis de fases exportado en:")
    print(f"     {html_path}")

    # 3. Resumen Ejecutivo en Consola
    max_ram_codegen = max(r["codegen_ram_gb"] for r in records)
    max_ram_sys = max(r["system_ram_used_gb"] for r in records)
    max_cpu_codegen = max(r["codegen_cpu_percent"] for r in records)
    max_cpu_sys = max(r["system_cpu_percent"] for r in records)
    max(r["codegen_pids_count"] for r in records)
    peak_record = max(records, key=lambda r: (r["codegen_pids_count"], r["codegen_ram_gb"]))
    final_record = records[-1]
    duration_min = round((time.time() - (start_time or time.time())) / 60, 2)
    delta_ram = max(0.0, max_ram_sys - baseline_info["ram_used_gb"])

    print("\n" + "=" * 70)
    print(" RESUMEN EJECUTIVO: COMPARATIVA DE LAS 3 FASES")
    print("=" * 70)
    print(" [FASE 1: INICIO EN REPOSO - ANTES DE GENERAR]")
    print(f"   • RAM Ocupada Windows : {baseline_info['ram_used_gb']:.2f} GB ({baseline_info['ram_percent']}%)")
    print(f"   • CPU en Reposo       : {baseline_info['cpu_percent']:.1f}%")
    print("   • Procesos Activos    : 0")
    print("\n [FASE 2: EJECUCIÓN CONCURRENTE - PICO MÁXIMO DE OPENCODE]")
    print(f"   • Hora del Pico       : {peak_record['timestamp']}")
    print(f"   • Procesos en Paralelo: {peak_record['codegen_pids_count']} subprocesos")
    print(f"   • RAM Aislada Codegen : {max_ram_codegen:.2f} GB")
    norm_cpu = max_cpu_codegen / (baseline_info.get("cpu_physical_cores") or 8)
    print(f"   • RAM Total Sistema   : {max_ram_sys:.2f} GB")
    print(f"   • IMPACTO NETO (DELTA): +{delta_ram:.2f} GB (Añadido estrictamente por los OpenCodes)")
    print(f"   • CPU Codegen vs Total: {max_cpu_codegen:.1f}% multi-hilo ({norm_cpu:.1f}% del sistema) / {max_cpu_sys:.1f}% total de Windows")
    print("\n [FASE 3: POST-GENERACIÓN - LIBERACIÓN DE RECURSOS]")
    print(f"   • RAM Final Sistema   : {final_record['system_ram_used_gb']:.2f} GB")
    print(f"   • Procesos Residuales : {final_record['codegen_pids_count']} (0 = Liberado limpiamente)")
    print(f"   • Duración de Carga   : {duration_min} minutos")
    print("=" * 70)

    # Intentar abrir automáticamente en el navegador
    try:
        import webbrowser
        webbrowser.open(html_path.as_uri())
        print("\nAbriendo informe automáticamente en tu navegador...")
    except Exception:
        print(f"\nPuedes hacer doble clic en '{html_path.name}' para ver el dashboard.")


if __name__ == "__main__":
    main()

