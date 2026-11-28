# KOSMO SDD — Suite de Benchmarks de Concurrencia en Docker

Esta suite automatiza las pruebas de estrés y rendimiento de generación de código mediante **contenedores Docker persistentes por corrida (`kosmo-codegen-runner:latest`)** utilizando la arquitectura canónica de KOSMO (`ContainerStrategy` + `exec_create`, sin acceso a PostgreSQL vía `FORBIDDEN_ENV_KEYS`).

Permite evaluar la capacidad de carga concurrente para **5, 10 y 11 ejecuciones simultáneas**, midiendo el impacto en CPU, memoria RAM (host y contenedores), I/O de disco y tasa de éxito con tests y build completo.

---

## 1. Estructura de la Suite

```text
benchmarks/
├── .env.example                     # Plantilla de variables de entorno
├── benchmark_docker_concurrency.py  # Script automatizador maestro (--concurrency N)
├── report_generator.py              # Generador de informes HTML corporativos con Chart.js
├── README.md                        # Esta guía
├── base_specs/                      # Especificaciones reales multi-dominio de KOSMO
│   ├── project_01/                  # Dominio 1 (Clínica Veterinaria / Pacientes)
│   ├── project_02/                  # Dominio 2 (Ferretería / Catálogo y Stock)
│   ├── project_03/                  # Dominio 3 (Supermercado / Punto de Venta)
│   ├── project_04/                  # Dominio 4 (Farmacia / Lotes y Vencimientos)
│   └── project_05/                  # Dominio 5 (Taller Mecánico / Órdenes)
└── reports/                         # Carpeta ignorada en Git donde se exportan:
    ├── informe_estres_5_docker.csv
    ├── informe_rendimiento_5_docker.html
    └── ...
```

---

## 2. Preparación Inicial (En la Máquina Virtual Linux)

### Paso 1: Configurar el archivo `.env`
Copia la plantilla y coloca tu API key activa:
```bash
cd benchmarks
cp .env.example .env
nano .env
```
Asegúrate de configurar al menos:
```env
BENCHMARK_PROVIDER=deepseek
BENCHMARK_MODEL=deepseek-chat
DEEPSEEK_API_KEY=tu_clave_real_aqui
```

### Paso 2: Construir la imagen del Runner Docker (si no se ha construido)
Desde la raíz del backend:
```bash
cd ../backend
docker build -t kosmo-codegen-runner:latest app/modules/codegen/runner/
cd ../benchmarks
```

---

## 3. Ejecución de los Benchmarks

Recomendamos ejecutar los benchmarks dentro de una sesión persistente con `tmux` para evitar interrupciones si se corta la conexión SSH:

```bash
tmux new -s bench
```

### A. Ejecución para 5 Procesos Concurrentes
```bash
python benchmark_docker_concurrency.py --concurrency 5
```

### B. Ejecución para 10 Procesos Concurrentes
```bash
python benchmark_docker_concurrency.py --concurrency 10
```

### C. Ejecución para 11 Procesos Concurrentes
```bash
python benchmark_docker_concurrency.py --concurrency 11
```

> **Parámetros opcionales (defaults del script: `--memory 1g`, `--cpus 2.0`):**
> - `--memory 800m`: Ajusta el límite de RAM por contenedor (útil para 10 y 11 si el host tiene menos de 16 GB).
> - `--cpus 1.5`: Ajusta la cuota de CPU asignada a cada runner (`kosmo-codegen-runner:latest`, ~2.06 GB con `playwright-core` + `chromium-headless-shell`).

Para salir de `tmux` sin detener el proceso: presiona `Ctrl + B` y luego `D`.  
Para reconectarte: `tmux attach -t bench`.

---

## 4. Visualización de los Reportes HTML vía SSH

Para visualizar el informe interactivo generado con gráficos de Chart.js en tu navegador local de Windows:

1. **Inicia un servidor HTTP ligero en la VM:**
   ```bash
   python3 -m http.server 8080 --directory reports
   ```
2. **Conéctate desde tu máquina local creando un túnel SSH:**
   ```cmd
   ssh -L 8080:localhost:8080 usuario@<IP_DE_LA_VM>
   ```
3. **Abre en tu navegador:**
   - `http://localhost:8080/informe_rendimiento_5_docker.html`
   - `http://localhost:8080/informe_rendimiento_10_docker.html`
   - `http://localhost:8080/informe_rendimiento_11_docker.html`

---

## 5. Tomar Capturas de Pantalla en Linux (Headless)

Si deseas exportar el HTML directamente a imagen PNG en la VM sin interfaz gráfica:
```bash
chromium-browser --headless=new --screenshot=reports/captura_5.png --window-size=1280,2600 --default-background-color=00000000 reports/informe_rendimiento_5_docker.html
```
