import os, sys, glob, ast, json
from pathlib import Path

run_name = sys.argv[1] if len(sys.argv) > 1 else 'run_15_docker'
workspaces_root = Path(f'/tmp/kosmo_benchmarks/{run_name}')
ws_dirs = sorted([d for d in workspaces_root.iterdir() if d.is_dir() and d.name.startswith('workspace_docker_')])

print(f"Total workspaces auditados: {len(ws_dirs)}")
print("=" * 80)

def is_source_file(p: Path) -> bool:
    parts = p.parts
    return not any(x in parts for x in [".venv", "node_modules", "__pycache__", ".git", ".ruff_cache", ".pytest_cache", "dist"])

audit_results = []

for ws in ws_dirs:
    ws_name = ws.name
    src_dir = ws / "src"
    backend_dir = src_dir / "backend"
    frontend_dir = src_dir / "frontend"
    
    # 1. Archivos Python y sintaxis AST
    all_py = list(backend_dir.rglob("*.py")) if backend_dir.exists() else []
    py_files = [f for f in all_py if is_source_file(f)]
    
    syntax_errors = []
    py_classes = []
    py_functions = []
    py_routes = []
    
    for pf in py_files:
        try:
            tree = ast.parse(pf.read_text(encoding="utf-8", errors="replace"))
            for node in ast.walk(tree):
                if isinstance(node, ast.ClassDef):
                    py_classes.append(node.name)
                elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    py_functions.append(node.name)
                    for deco in node.decorator_list:
                        deco_name = ""
                        if isinstance(deco, ast.Call) and isinstance(deco.func, ast.Attribute):
                            deco_name = deco.func.attr
                        elif isinstance(deco, ast.Attribute):
                            deco_name = deco.attr
                        if deco_name in ["get", "post", "put", "delete", "patch"]:
                            py_routes.append((deco_name.upper(), node.name))
        except Exception as e:
            syntax_errors.append((str(pf.name), str(e)))

    # 2. Frontend React / TSX
    all_ts = list(frontend_dir.rglob("*.ts*")) if frontend_dir.exists() else []
    ts_files = [f for f in all_ts if is_source_file(f)]
    tsx_components = [f.stem for f in ts_files if f.suffix == ".tsx"]
    has_client_ts = (frontend_dir / "src" / "api" / "client.ts").exists() or any("client.ts" in str(f) for f in ts_files)
    has_dist = (frontend_dir / "dist").exists()
    
    # 3. Tests
    test_files = [f for f in py_files if "test" in f.name.lower()] + [f for f in ts_files if "test" in f.name.lower() or "spec" in f.name.lower()]
    
    # 4. Model compliance vs design.json
    spec_dir = ws / "specs"
    design_classes = []
    for dj in spec_dir.rglob("design.json"):
        try:
            d = json.loads(dj.read_text(encoding="utf-8"))
            for n in d.get("nodes", []):
                cname = n.get("data", {}).get("name")
                if cname:
                    design_classes.append(cname)
        except Exception:
            pass

    implemented_classes = set(py_classes)
    missing_design_classes = [c for c in design_classes if c not in implemented_classes]
    compliance = round((len(design_classes) - len(missing_design_classes)) / max(1, len(design_classes)) * 100, 1)
    
    res = {
        "ws": ws_name,
        "py_files": len(py_files),
        "ts_files": len(ts_files),
        "total_files": len(py_files) + len(ts_files),
        "syntax_errors": syntax_errors,
        "classes_count": len(py_classes),
        "functions_count": len(py_functions),
        "routes_count": len(py_routes),
        "components_count": len(tsx_components),
        "has_dist": has_dist,
        "has_client_ts": has_client_ts,
        "tests_count": len(test_files),
        "test_files": [f.name for f in test_files],
        "compliance_rate": compliance,
    }
    audit_results.append(res)
    
    print(f"[{ws_name}] Código Fuente: {res['total_files']} arch. (Py: {res['py_files']}, TS/TSX: {res['ts_files']}) | Endpoints: {res['routes_count']} | Tests: {res['tests_count']} | Build dist: {has_dist}")
    print(f"   - Clases AST: {res['classes_count']} | Funciones: {res['functions_count']} | Cobertura design.json: {res['compliance_rate']}%")
    if syntax_errors:
        print(f"   - [!] ERRORES DE SINTAXIS: {syntax_errors}")
    else:
        print("   - [✓] Cero errores sintácticos (compilación AST limpia)")
    print("-" * 80)

print("\n" + "=" * 80)
print("RESUMEN GLOBAL DE CALIDAD Y COMPLETITUD:")
print(f"Proyectos generados exitosamente: {len(audit_results)}/10")
print(f"Total archivos fuente Python: {sum(r['py_files'] for r in audit_results)}")
print(f"Total archivos fuente TS/TSX: {sum(r['ts_files'] for r in audit_results)}")
print(f"Total archivos de código generados: {sum(r['total_files'] for r in audit_results)}")
print(f"Total endpoints API creados: {sum(r['routes_count'] for r in audit_results)}")
print(f"Total archivos de prueba (tests): {sum(r['tests_count'] for r in audit_results)}")
print(f"Total errores de sintaxis: {sum(len(r['syntax_errors']) for r in audit_results)}")
print(f"Compilación de frontend (dist/): {sum(1 for r in audit_results if r['has_dist'])}/10")
print("=" * 80)
