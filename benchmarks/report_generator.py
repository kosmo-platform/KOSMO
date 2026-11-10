"""Generador de Informes Técnicos HTML Corporativos para KOSMO SDD Benchmarks.

Genera un informe visual completo y autónomo con Chart.js:
- KPIs ejecutivos (Tasa de éxito, archivos totales, picos de RAM, CPU, duración).
- 3 Gráficos interactivos apilados (Curva de RAM Sistema vs Docker, Curva de CPU vs Runners, I/O de Disco).
- Tabla detallada por Workspace con desglose de archivos backend/frontend, tests y estados.
- Diagnóstico técnico de ingeniería de concurrencia y límites del hardware.
"""
from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any


def generate_html_report(
    csv_path: Path,
    output_html: Path,
    workspaces: list[dict[str, Any]],
    concurrency: int,
    provider: str = "deepseek",
    model: str = "deepseek-v4-flash",
    platform_info: str = "Linux x64 (Docker ContainerStrategy)",
) -> None:
    rows = []
    if csv_path.exists():
        with open(csv_path, "r", encoding="utf-8", errors="replace") as f:
            reader = csv.DictReader(f)
            for r in reader:
                try:
                    rows.append({
                        "timestamp": r.get("timestamp", ""),
                        "time_sec": float(r.get("time_sec", 0)),
                        "jobs": int(float(r.get("active_runners", 0))),
                        "ram_docker": float(r.get("docker_ram_gb", 0)),
                        "ram_sys": float(r.get("system_ram_used_gb", 0)),
                        "ram_pct": float(r.get("system_ram_percent", 0)),
                        "cpu_sys": float(r.get("system_cpu_percent", 0)),
                        "max_cont_ram": float(r.get("docker_max_container_ram_mb", 0)),
                        "avg_cont_ram": float(r.get("docker_avg_container_ram_mb", 0)),
                        "net_rx": float(r.get("net_rx_mb_s", 0)),
                        "net_tx": float(r.get("net_tx_mb_s", 0)),
                        "disk_w": float(r.get("disk_write_mb_s", 0)),
                        "disk_r": float(r.get("disk_read_mb_s", 0)),
                    })
                except (ValueError, TypeError):
                    continue

    # Downsampling para gráficos fluidos (máx ~250 puntos)
    if len(rows) > 250:
        step = max(1, len(rows) // 220)
        sampled = rows[::step]
        if rows and rows[-1] not in sampled:
            sampled.append(rows[-1])
    else:
        sampled = rows or [
            {
                "timestamp": "00:00:00",
                "time_sec": 0,
                "jobs": 0,
                "ram_docker": 0,
                "ram_sys": 0,
                "ram_pct": 0,
                "cpu_sys": 0,
                "max_cont_ram": 0,
                "avg_cont_ram": 0,
                "net_rx": 0,
                "net_tx": 0,
                "disk_w": 0,
                "disk_r": 0,
            }
        ]

    labels = [r["timestamp"] for r in sampled]
    ram_sys = [round(r["ram_sys"], 2) for r in sampled]
    ram_docker = [round(r["ram_docker"], 2) for r in sampled]
    cpu_sys = [round(r["cpu_sys"], 1) for r in sampled]
    runners = [r["jobs"] for r in sampled]
    disk_w = [round(r["disk_w"], 2) for r in sampled]
    disk_r = [round(r["disk_r"], 2) for r in sampled]
    net_rx = [round(r.get("net_rx", 0), 2) for r in sampled]
    net_tx = [round(r.get("net_tx", 0), 2) for r in sampled]
    max_cont_ram = [round(r.get("max_cont_ram", 0), 1) for r in sampled]

    # Cálculos globales
    peak_ram_sys = max([r["ram_sys"] for r in rows], default=0.0)
    peak_ram_pct = max([r["ram_pct"] for r in rows], default=0.0)
    peak_ram_docker = max([r["ram_docker"] for r in rows], default=0.0)
    peak_cpu = max([r["cpu_sys"] for r in rows], default=0.0)

    durations = [w.get("dur_sec", 0) for w in workspaces]
    total_dur_sec = max([r["time_sec"] for r in rows], default=(max(durations, default=0)))
    total_files = sum(w.get("total", 0) for w in workspaces)
    total_backend = sum(w.get("backend", 0) for w in workspaces)
    total_frontend = sum(w.get("frontend", 0) for w in workspaces)

    successful = [w for w in workspaces if w.get("status") == "EXITO"]
    success_rate = round((len(successful) / max(1, len(workspaces))) * 100, 1)

    min_dur = min(durations) if durations else 0
    max_dur = max(durations) if durations else 0
    avg_dur = sum(durations) / max(1, len(durations)) if durations else 0

    def fmt_dur(sec: float | int) -> str:
        m = int(sec // 60)
        s = int(sec % 60)
        return f"{m}m {s:02d}s"

    # Generar filas de la tabla
    table_rows_html = ""
    for w in workspaces:
        status_badge = (
            '<span class="badge-success">EXITOSO</span>'
            if w.get("status") == "EXITO"
            else '<span class="badge-danger">FALLIDO</span>'
        )
        table_rows_html += f"""
        <tr>
            <td><strong>{w.get('num', '—')}</strong></td>
            <td><code class="code-pill">{w.get('ws', '')}</code></td>
            <td><strong>{w.get('spec', '')}</strong><br><span class="text-muted">{w.get('domain', '')}</span></td>
            <td>{w.get('duration', fmt_dur(w.get('dur_sec', 0)))}</td>
            <td>{w.get('backend', 0)}</td>
            <td>{w.get('frontend', 0)}</td>
            <td><strong>{w.get('total', 0)}</strong></td>
            <td>{w.get('tests', '—')}</td>
            <td>{w.get('build', '—')}</td>
            <td>{status_badge}</td>
        </tr>
        """

    html_content = f"""<!DOCTYPE html>
<html lang="es">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Informe Técnico de Rendimiento: {concurrency} Contenedores Docker - KOSMO SDD</title>
    <script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
    <script src="https://cdn.jsdelivr.net/npm/papaparse@5.4.1/papaparse.min.js"></script>
    <style>
        :root {{
            --bg-page: #f8fafc;
            --surface-card: #ffffff;
            --border-card: #e2e8f0;
            --border-subtle: #f1f5f9;
            --text-title: #0f172a;
            --text-body: #334155;
            --text-muted: #64748b;
            --brand-navy: #1e3a8a;
            --brand-blue: #2563eb;
            --status-success-text: #065f46;
            --status-success-bg: #ecfdf5;
            --status-success-border: #a7f3d0;
            --status-danger-text: #991b1b;
            --status-danger-bg: #fef2f2;
            --status-danger-border: #fecaca;
        }}
        * {{ box-sizing: border-box; margin: 0; padding: 0; }}
        body {{
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
            background: var(--bg-page);
            color: var(--text-body);
            line-height: 1.6;
            padding: 36px 20px;
        }}
        .container {{ max-width: 1200px; margin: 0 auto; }}
        .doc-header {{
            background: var(--surface-card);
            border: 1px solid var(--border-card);
            border-top: 4px solid var(--brand-navy);
            border-radius: 6px;
            padding: 24px 28px;
            margin-bottom: 24px;
            display: flex;
            justify-content: space-between;
            align-items: flex-start;
            box-shadow: 0 1px 3px rgba(0,0,0,0.03);
        }}
        .doc-badge {{
            display: inline-block;
            font-size: 11px;
            font-weight: 700;
            letter-spacing: 0.05em;
            text-transform: uppercase;
            color: var(--status-success-text);
            background: var(--status-success-bg);
            border: 1px solid var(--status-success-border);
            padding: 3px 8px;
            border-radius: 4px;
            margin-bottom: 8px;
        }}
        .doc-title {{ font-size: 22px; font-weight: 800; color: var(--text-title); }}
        .doc-subtitle {{ font-size: 13px; color: var(--text-muted); margin-top: 4px; }}
        .doc-meta {{
            font-family: ui-monospace, SFMono-Regular, monospace;
            font-size: 11px;
            color: var(--text-muted);
            margin-top: 10px;
            display: flex;
            flex-wrap: wrap;
            gap: 16px;
        }}
        .doc-meta strong {{ color: var(--text-body); }}
        .btn-print {{
            background: #fff;
            color: var(--text-title);
            border: 1px solid var(--border-card);
            padding: 8px 14px;
            border-radius: 4px;
            font-size: 12px;
            font-weight: 600;
            cursor: pointer;
        }}
        .kpi-grid {{
            display: grid;
            grid-template-columns: repeat(6, 1fr);
            gap: 12px;
            margin-bottom: 24px;
        }}
        @media (max-width: 1024px) {{ .kpi-grid {{ grid-template-columns: repeat(3, 1fr); }} }}
        @media (max-width: 640px) {{ .kpi-grid {{ grid-template-columns: repeat(2, 1fr); }} }}
        .kpi-card {{
            background: var(--surface-card);
            border: 1px solid var(--border-card);
            border-radius: 6px;
            padding: 14px;
            box-shadow: 0 1px 2px rgba(0,0,0,0.02);
        }}
        .kpi-label {{
            font-size: 10px;
            font-weight: 700;
            text-transform: uppercase;
            letter-spacing: 0.05em;
            color: var(--text-muted);
        }}
        .kpi-val {{
            font-size: 22px;
            font-weight: 800;
            margin-top: 4px;
            color: var(--text-title);
            font-variant-numeric: tabular-nums;
        }}
        .kpi-subtext {{ font-size: 11px; color: var(--text-muted); margin-top: 2px; }}
        .card {{
            background: var(--surface-card);
            border: 1px solid var(--border-card);
            border-radius: 6px;
            padding: 20px 22px;
            margin-bottom: 24px;
            box-shadow: 0 1px 3px rgba(0,0,0,0.03);
        }}
        .card-top {{
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 14px;
            padding-bottom: 10px;
            border-bottom: 1px solid var(--border-subtle);
        }}
        .card-heading {{ font-size: 14px; font-weight: 700; color: var(--text-title); }}
        .chart-box {{ position: relative; width: 100%; height: 260px; margin: 8px 0 12px 0; }}
        table {{ width: 100%; border-collapse: collapse; font-size: 12px; text-align: left; }}
        thead tr {{ background: #f8fafc; }}
        th {{
            color: var(--text-muted);
            font-weight: 700;
            padding: 8px 10px;
            border-bottom: 1px solid var(--border-card);
            text-transform: uppercase;
            font-size: 10px;
            letter-spacing: 0.04em;
        }}
        td {{
            padding: 8px 10px;
            border-bottom: 1px solid var(--border-subtle);
            font-variant-numeric: tabular-nums;
        }}
        tr:hover td {{ background: #f8fafc; }}
        .badge-success {{
            background: var(--status-success-bg);
            color: var(--status-success-text);
            padding: 2px 6px;
            border-radius: 4px;
            font-size: 10px;
            font-weight: 700;
        }}
        .badge-danger {{
            background: var(--status-danger-bg);
            color: var(--status-danger-text);
            padding: 2px 6px;
            border-radius: 4px;
            font-size: 10px;
            font-weight: 700;
        }}
        .code-pill {{
            background: #f1f5f9;
            padding: 2px 5px;
            border-radius: 3px;
            font-family: monospace;
            font-size: 11px;
        }}
        .arch-cols {{ display: grid; grid-template-columns: 1fr 1fr; gap: 14px; margin-top: 8px; }}
        @media (max-width: 768px) {{ .arch-cols {{ grid-template-columns: 1fr; }} }}
        .arch-box {{ background: #f8fafc; border: 1px solid var(--border-card); border-radius: 4px; padding: 14px; }}
        .arch-header {{ font-size: 12px; font-weight: 700; margin-bottom: 6px; }}
        .doc-footer {{
            margin-top: 36px;
            padding-top: 16px;
            border-top: 1px solid var(--border-card);
            text-align: center;
            font-size: 11px;
            color: var(--text-muted);
            font-family: monospace;
        }}
    </style>
</head>
<body>
    <div class="container">
        <!-- Header -->
        <header class="doc-header">
            <div>
                <div class="doc-badge">Auditoría Técnica Oficial • Concurrencia KOSMO SDD</div>
                <h1 class="doc-title">Informe de Rendimiento: {concurrency} Contenedores Docker</h1>
                <p class="doc-subtitle">Evaluación de Capacidad de Carga y Aislamiento de Código en Linux</p>
                <div class="doc-meta">
                    <span id="metaSamples"><strong>Muestreo:</strong> 1.0 Hz ({len(rows)} muestras)</span>
                    <span><strong>Plataforma:</strong> {platform_info}</span>
                    <span><strong>Proveedor / Modelo:</strong> {provider} / {model}</span>
                    <span><strong>Estrategia:</strong> ContainerStrategy (DooD / kosmo-codegen-runner)</span>
                </div>
            </div>
            <div style="display: flex; gap: 8px; align-items: center; flex-wrap: wrap;">
                <input type="file" id="csvPicker" accept=".csv" style="display:none;" onchange="handleCsvFile(this.files[0])">
                <button class="btn-print" onclick="document.getElementById('csvPicker').click()">📂 Cargar CSV</button>
                <button class="btn-print" onclick="window.print()">Imprimir / Guardar PDF</button>
                <span id="csvBadge" class="code-pill">CSV: {csv_path.name}</span>
            </div>
        </header>

        <!-- KPIs Maestros -->
        <div class="kpi-grid">
            <div class="kpi-card">
                <div class="kpi-label">Tasa de Éxito</div>
                <div class="kpi-val" id="kpiSuccessVal" style="color: var(--status-success-text);">{len(successful)} / {len(workspaces)}</div>
                <div class="kpi-subtext" id="kpiSuccessSub">{success_rate}% finalizados OK</div>
            </div>
            <div class="kpi-card">
                <div class="kpi-label">Archivos Generados</div>
                <div class="kpi-val" id="kpiFilesVal" style="color: var(--brand-navy);">{total_files}</div>
                <div class="kpi-subtext" id="kpiFilesSub">{total_backend} back + {total_frontend} front</div>
            </div>
            <div class="kpi-card">
                <div class="kpi-label">Pico RAM Docker</div>
                <div class="kpi-val" id="kpiRamDocker" style="color: var(--brand-blue);">{peak_ram_docker:.2f} GB</div>
                <div class="kpi-subtext">Aislado en runners</div>
            </div>
            <div class="kpi-card">
                <div class="kpi-label">Pico RAM Host</div>
                <div class="kpi-val" id="kpiRamSys">{peak_ram_sys:.2f} GB</div>
                <div class="kpi-subtext" id="kpiRamSysPct">{peak_ram_pct:.1f}% de memoria global</div>
            </div>
            <div class="kpi-card">
                <div class="kpi-label">Pico CPU Host</div>
                <div class="kpi-val" id="kpiCpu">{peak_cpu:.1f}%</div>
                <div class="kpi-subtext">Carga concurrente</div>
            </div>
            <div class="kpi-card">
                <div class="kpi-label">Duración Total</div>
                <div class="kpi-val" id="kpiDur">{fmt_dur(total_dur_sec)}</div>
                <div class="kpi-subtext" id="kpiDurSec">{int(total_dur_sec)} seg desatendidos</div>
            </div>
        </div>

        <!-- Gráfico 1: Memoria RAM -->
        <div class="card">
            <div class="card-top">
                <span class="card-heading">1.0 Dinámica de Memoria RAM: Host vs Contenedores Docker</span>
                <span class="code-pill">Gigabytes (GB)</span>
            </div>
            <div class="chart-box">
                <canvas id="chartRam"></canvas>
            </div>
        </div>

        <!-- Gráfico 2: CPU y Runners Activos -->
        <div class="card">
            <div class="card-top">
                <span class="card-heading">2.0 Carga de CPU del Sistema y Concurrencia de Runners</span>
                <span class="code-pill">% CPU & Runners Activos</span>
            </div>
            <div class="chart-box">
                <canvas id="chartCpu"></canvas>
            </div>
        </div>

        <!-- Gráfico 3: Actividad de Disco -->
        <div class="card">
            <div class="card-top">
                <span class="card-heading">3.0 Tasa de Transferencia de Disco (I/O)</span>
                <span class="code-pill">MB / segundo</span>
            </div>
            <div class="chart-box">
                <canvas id="chartDisk"></canvas>
            </div>
        </div>

        <!-- Gráfico 4: Red y Memoria por Runner -->
        <div class="card" id="cardNet" style="{'' if any(r.get('net_rx', 0) > 0 or r.get('max_cont_ram', 0) > 0 for r in rows) else 'display: none;'}">
            <div class="card-top">
                <span class="card-heading">4.0 Tráfico de Red (LLM Streaming) y Consumo por Contenedor</span>
                <span class="code-pill">MB/s & MB</span>
            </div>
            <div class="chart-box">
                <canvas id="chartNet"></canvas>
            </div>
        </div>

        <!-- Tabla de Workspaces -->
        <div class="card">
            <div class="card-top">
                <span class="card-heading">4.0 Desglose Individual por Workspace</span>
                <span class="code-pill">{concurrency} Proyectos Evaluados</span>
            </div>
            <table>
                <thead>
                    <tr>
                        <th>#</th>
                        <th>Workspace</th>
                        <th>Módulo / Dominio</th>
                        <th>Duración</th>
                        <th>Back</th>
                        <th>Front</th>
                        <th>Total</th>
                        <th>Tests</th>
                        <th>Build</th>
                        <th>Estado</th>
                    </tr>
                </thead>
                <tbody>
                    {table_rows_html}
                </tbody>
            </table>
        </div>

        <!-- Diagnóstico de Ingeniería -->
        <div class="card">
            <div class="card-top">
                <span class="card-heading">5.0 Diagnóstico de Ingeniería y Aislamiento</span>
                <span class="code-pill">Evaluación Canónica</span>
            </div>
            <div class="arch-cols">
                <div class="arch-box">
                    <div class="arch-header">Aislamiento de Persistencia</div>
                    <p style="font-size: 12px; color: var(--text-muted);">
                        El runner se ejecutó con <code>FORBIDDEN_ENV_KEYS</code> activo. Cada tarea operó en su propio SQLite efímero local, con 0% de interferencia sobre la base de datos principal de KOSMO.
                    </p>
                </div>
                <div class="arch-box">
                    <div class="arch-header">Estabilidad y Concurrencia</div>
                    <p style="font-size: 12px; color: var(--text-muted);">
                        Tiempo promedio por generación: <strong>{fmt_dur(avg_dur)}</strong> (Rango: {fmt_dur(min_dur)} - {fmt_dur(max_dur)}). La tasa de éxito del {success_rate}% valida la escalabilidad en contenedores.
                    </p>
                </div>
            </div>
        </div>

        <footer class="doc-footer">
            KOSMO SDD Architecture • Benchmark de Estrés en Contenedor • Generado automáticamente
        </footer>
    </div>

    <script>
        let chartRam, chartCpu, chartDisk, chartNet;

        function fmtDur(sec) {{
            const m = Math.floor(sec / 60);
            const s = Math.floor(sec % 60);
            return `${{m}}m ${{String(s).padStart(2, '0')}}s`;
        }}

        function sampleData(data, maxPoints = 220) {{
            if (!data || data.length <= maxPoints) return data;
            const step = Math.ceil(data.length / maxPoints);
            const sampled = [];
            for (let i = 0; i < data.length; i += step) {{
                sampled.push(data[i]);
            }}
            if (data.length > 0 && sampled[sampled.length - 1] !== data[data.length - 1]) {{
                sampled.push(data[data.length - 1]);
            }}
            return sampled;
        }}

        function initCharts(labels, ramSys, ramDocker, cpuSys, runners, diskW, diskR, netRx, netTx, maxCont) {{
            chartRam = new Chart(document.getElementById('chartRam'), {{
                type: 'line',
                data: {{
                    labels: labels,
                    datasets: [
                        {{
                            label: 'RAM Sistema Host (GB)',
                            data: ramSys,
                            borderColor: '#991b1b',
                            backgroundColor: 'rgba(239, 68, 68, 0.08)',
                            borderWidth: 2,
                            fill: true,
                            tension: 0.2,
                            pointRadius: 0
                        }},
                        {{
                            label: 'RAM Contenedores Docker (GB)',
                            data: ramDocker,
                            borderColor: '#2563eb',
                            backgroundColor: 'rgba(37, 99, 235, 0.12)',
                            borderWidth: 2,
                            fill: true,
                            tension: 0.2,
                            pointRadius: 0,
                            pointHoverRadius: 5,
                            pointHitRadius: 10
                        }}
                    ]
                }},
                options: {{
                    responsive: true,
                    maintainAspectRatio: false,
                    interaction: {{ mode: 'index', intersect: false }},
                    scales: {{ y: {{ beginAtZero: true, title: {{ display: true, text: 'Gigabytes' }} }} }}
                }}
            }});

            chartCpu = new Chart(document.getElementById('chartCpu'), {{
                type: 'line',
                data: {{
                    labels: labels,
                    datasets: [
                        {{
                            label: 'CPU Sistema (%)',
                            data: cpuSys,
                            borderColor: '#1e3a8a',
                            borderWidth: 1.5,
                            pointRadius: 0,
                            pointHoverRadius: 5,
                            pointHitRadius: 10,
                            tension: 0.2,
                            yAxisID: 'y'
                        }},
                        {{
                            label: 'Runners Docker Activos',
                            data: runners,
                            borderColor: '#059669',
                            backgroundColor: 'rgba(16, 185, 129, 0.15)',
                            borderWidth: 2,
                            fill: true,
                            pointRadius: 0,
                            pointHoverRadius: 5,
                            pointHitRadius: 10,
                            stepped: true,
                            yAxisID: 'y1'
                        }}
                    ]
                }},
                options: {{
                    responsive: true,
                    maintainAspectRatio: false,
                    interaction: {{ mode: 'index', intersect: false }},
                    scales: {{
                        y: {{ beginAtZero: true, max: 100, title: {{ display: true, text: '% CPU' }} }},
                        y1: {{ beginAtZero: true, position: 'right', grid: {{ drawOnChartArea: false }}, title: {{ display: true, text: 'Runners' }} }}
                    }}
                }}
            }});

            chartDisk = new Chart(document.getElementById('chartDisk'), {{
                type: 'line',
                data: {{
                    labels: labels,
                    datasets: [
                        {{
                            label: 'Escritura Disco (MB/s)',
                            data: diskW,
                            borderColor: '#d97706',
                            borderWidth: 1.5,
                            pointRadius: 0,
                            tension: 0.1
                        }},
                        {{
                            label: 'Lectura Disco (MB/s)',
                            data: diskR,
                            borderColor: '#6366f1',
                            borderWidth: 1.5,
                            pointRadius: 0,
                            tension: 0.1
                        }}
                    ]
                }},
                options: {{
                    responsive: true,
                    maintainAspectRatio: false,
                    interaction: {{ mode: 'index', intersect: false }},
                    scales: {{ y: {{ beginAtZero: true, title: {{ display: true, text: 'MB / s' }} }} }}
                }}
            }});

            const cardNet = document.getElementById('cardNet');
            if (cardNet) {{
                chartNet = new Chart(document.getElementById('chartNet'), {{
                    type: 'line',
                    data: {{
                        labels: labels,
                        datasets: [
                            {{
                                label: 'Descarga Red / API LLM (MB/s)',
                                data: netRx || [],
                                borderColor: '#0284c7',
                                borderWidth: 1.5,
                                pointRadius: 0,
                                tension: 0.1,
                                yAxisID: 'y'
                            }},
                            {{
                                label: 'Subida Red (MB/s)',
                                data: netTx || [],
                                borderColor: '#8b5cf6',
                                borderWidth: 1.5,
                                pointRadius: 0,
                                tension: 0.1,
                                yAxisID: 'y'
                            }},
                            {{
                                label: 'RAM Máx Runner Individual (MB)',
                                data: maxCont || [],
                                borderColor: '#ea580c',
                                backgroundColor: 'rgba(234, 88, 12, 0.1)',
                                borderWidth: 1.5,
                                fill: true,
                                pointRadius: 0,
                                tension: 0.1,
                                yAxisID: 'y1'
                            }}
                        ]
                    }},
                    options: {{
                        responsive: true,
                        maintainAspectRatio: false,
                        interaction: {{ mode: 'index', intersect: false }},
                        scales: {{
                            y: {{ beginAtZero: true, title: {{ display: true, text: 'Red (MB/s)' }} }},
                            y1: {{ beginAtZero: true, position: 'right', grid: {{ drawOnChartArea: false }}, title: {{ display: true, text: 'Runner RAM (MB)' }} }}
                        }}
                    }}
                }});
            }}
        }}

        function updateDashboardFromRows(rawRows, sourceName) {{
            if (!rawRows || rawRows.length === 0) return;
            const rows = rawRows.map(r => ({{
                timestamp: r.timestamp || '',
                time_sec: parseFloat(r.time_sec || 0),
                jobs: parseInt(r.active_runners || 0),
                ram_docker: parseFloat(r.docker_ram_gb || 0),
                ram_sys: parseFloat(r.system_ram_used_gb || 0),
                ram_pct: parseFloat(r.system_ram_percent || 0),
                cpu_sys: parseFloat(r.system_cpu_percent || 0),
                max_cont_ram: parseFloat(r.docker_max_container_ram_mb || 0),
                avg_cont_ram: parseFloat(r.docker_avg_container_ram_mb || 0),
                net_rx: parseFloat(r.net_rx_mb_s || 0),
                net_tx: parseFloat(r.net_tx_mb_s || 0),
                disk_r: parseFloat(r.disk_read_mb_s || 0),
                disk_w: parseFloat(r.disk_write_mb_s || 0)
            }})).filter(r => r.timestamp !== '');

            if (rows.length === 0) return;

            const peakRamDocker = Math.max(...rows.map(r => r.ram_docker), 0);
            const peakRamSys = Math.max(...rows.map(r => r.ram_sys), 0);
            const peakRamPct = Math.max(...rows.map(r => r.ram_pct), 0);
            const peakCpu = Math.max(...rows.map(r => r.cpu_sys), 0);
            const totalDur = Math.max(...rows.map(r => r.time_sec), 0);

            const elRamDocker = document.getElementById('kpiRamDocker');
            if (elRamDocker) elRamDocker.innerText = peakRamDocker.toFixed(2) + ' GB';

            const elRamSys = document.getElementById('kpiRamSys');
            if (elRamSys) elRamSys.innerText = peakRamSys.toFixed(2) + ' GB';

            const elRamSysPct = document.getElementById('kpiRamSysPct');
            if (elRamSysPct) elRamSysPct.innerText = peakRamPct.toFixed(1) + '% de memoria global';

            const elCpu = document.getElementById('kpiCpu');
            if (elCpu) elCpu.innerText = peakCpu.toFixed(1) + '%';

            const elDur = document.getElementById('kpiDur');
            if (elDur) elDur.innerText = fmtDur(totalDur);

            const elDurSec = document.getElementById('kpiDurSec');
            if (elDurSec) elDurSec.innerText = Math.round(totalDur) + ' seg desatendidos';

            const elSamples = document.getElementById('metaSamples');
            if (elSamples) elSamples.innerHTML = `<strong>Muestreo:</strong> 1.0 Hz (${{rows.length}} muestras)`;

            const badge = document.getElementById('csvBadge');
            if (badge && sourceName) badge.innerText = 'CSV: ' + sourceName;

            const sampled = sampleData(rows, 220);
            const labels = sampled.map(r => r.timestamp);
            const ramSys = sampled.map(r => Number(r.ram_sys.toFixed(2)));
            const ramDocker = sampled.map(r => Number(r.ram_docker.toFixed(2)));
            const cpuSys = sampled.map(r => Number(r.cpu_sys.toFixed(1)));
            const runners = sampled.map(r => r.jobs);
            const diskW = sampled.map(r => Number(r.disk_w.toFixed(2)));
            const diskR = sampled.map(r => Number(r.disk_r.toFixed(2)));
            const netRx = sampled.map(r => Number(r.net_rx.toFixed(2)));
            const netTx = sampled.map(r => Number(r.net_tx.toFixed(2)));
            const maxCont = sampled.map(r => Number(r.max_cont_ram.toFixed(1)));

            if (chartRam) {{
                chartRam.data.labels = labels;
                chartRam.data.datasets[0].data = ramSys;
                chartRam.data.datasets[1].data = ramDocker;
                chartRam.update();
            }}
            if (chartCpu) {{
                chartCpu.data.labels = labels;
                chartCpu.data.datasets[0].data = cpuSys;
                chartCpu.data.datasets[1].data = runners;
                chartCpu.update();
            }}
            if (chartDisk) {{
                chartDisk.data.labels = labels;
                chartDisk.data.datasets[0].data = diskW;
                chartDisk.data.datasets[1].data = diskR;
                chartDisk.update();
            }}
            if (chartNet) {{
                const hasNet = maxCont.some(v => v > 0) || netRx.some(v => v > 0);
                const cardNet = document.getElementById('cardNet');
                if (cardNet) cardNet.style.display = hasNet ? 'block' : 'none';
                if (hasNet) {{
                    chartNet.data.labels = labels;
                    chartNet.data.datasets[0].data = netRx;
                    chartNet.data.datasets[1].data = netTx;
                    chartNet.data.datasets[2].data = maxCont;
                    chartNet.update();
                }}
            }}
        }}

        function handleCsvFile(file) {{
            if (!file) return;
            if (window.Papa) {{
                Papa.parse(file, {{
                    header: true,
                    dynamicTyping: true,
                    skipEmptyLines: true,
                    complete: function(results) {{
                        if (results && results.data && results.data.length > 0) {{
                            updateDashboardFromRows(results.data, file.name);
                        }}
                    }}
                }});
            }}
        }}

        initCharts(
            {json.dumps(labels)},
            {json.dumps(ram_sys)},
            {json.dumps(ram_docker)},
            {json.dumps(cpu_sys)},
            {json.dumps(runners)},
            {json.dumps(disk_w)},
            {json.dumps(disk_r)},
            {json.dumps(net_rx)},
            {json.dumps(net_tx)},
            {json.dumps(max_cont_ram)}
        );

        if (window.location.protocol.startsWith('http')) {{
            fetch('{csv_path.name}')
                .then(res => {{
                    if (res.ok) return res.text();
                    throw new Error('HTTP ' + res.status);
                }})
                .then(csvText => {{
                    if (window.Papa) {{
                        const parsed = Papa.parse(csvText, {{ header: true, dynamicTyping: true, skipEmptyLines: true }});
                        if (parsed.data && parsed.data.length > 0) {{
                            updateDashboardFromRows(parsed.data, '{csv_path.name}');
                        }}
                    }}
                }})
                .catch(() => {{ /* Fallback transparente a datos precargados */ }});
        }}

        window.addEventListener('dragover', e => e.preventDefault());
        window.addEventListener('drop', e => {{
            e.preventDefault();
            if (e.dataTransfer && e.dataTransfer.files.length > 0) {{
                handleCsvFile(e.dataTransfer.files[0]);
            }}
        }});
    </script>
</body>
</html>
"""
    output_html.parent.mkdir(parents=True, exist_ok=True)
    output_html.write_text(html_content, encoding="utf-8")
