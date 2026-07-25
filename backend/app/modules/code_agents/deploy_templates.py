"""
Templates for deployment configuration files (render.yaml and .gitignore).
"""

RENDER_YAML_TEMPLATE = """services:
  # Backend API (FastAPI)
  - type: web
    name: {backend_service_name}
    env: python
    plan: free
    buildCommand: cd src/backend && pip install -r requirements.txt
    startCommand: cd src/backend && uvicorn main:app --host 0.0.0.0 --port $PORT
    envVars:
      - key: PYTHON_VERSION
        value: 3.10.0

  # Frontend Web App (Static Site)
  - type: web
    name: {frontend_service_name}
    env: static
    buildCommand: cd src/frontend && npm install && npm run build
    staticPublishPath: src/frontend/dist
    envVars:
      - key: VITE_BACKEND_URL
        fromService:
          type: web
          name: {backend_service_name}
          property: host
    routes:
      - type: rewrite
        source: /*
        destination: /index.html
"""

GITIGNORE_TEMPLATE = """# Byte-compiled / optimized / DLL files
__pycache__/
*.py[cod]
*$py.class

# C extensions
*.so

# Distribution / packaging
.Python
build/
develop-eggs/
dist/
downloads/
eggs/
.eggs/
lib/
lib64/
parts/
sdist/
var/
wheels/
share/python-wheels/
*.egg-info/
.installed.cfg
*.egg

# PyInstaller
*.manifest
*.spec

# Installer logs
pip-log.txt
pip-delete-this-file.txt

# Unit test / coverage reports
htmlcov/
.tox/
.nox/
.coverage
.coverage.*
.cache
nosetests.xml
coverage.xml
*.cover
*.py.class
.hypothesis/
.pytest_cache/
cover/

# Environments
.env
.venv
env/
venv/
ENV/
env.bak/
venv.bak/

# Node / Frontend
node_modules/
npm-debug.log*
yarn-debug.log*
yarn-error.log*
.vite/
.tanstack/
.lovable/

# OS / IDE
.DS_Store
.vscode/
.idea/
*.swp
*.swo
bg_out.log
bg_err.log
"""
