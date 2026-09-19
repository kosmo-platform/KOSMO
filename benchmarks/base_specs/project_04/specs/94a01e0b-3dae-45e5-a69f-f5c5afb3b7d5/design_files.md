```text
src/
├── backend/
│   ├── pyproject.toml [Nuevo]
│   ├── uv.lock [Nuevo]
│   ├── backend/
│   │   ├── __init__.py [Nuevo]
│   │   ├── main.py [Nuevo]
│   │   ├── database.py [Nuevo]
│   │   ├── auth/
│   │   │   ├── __init__.py [Nuevo]
│   │   │   ├── models.py [Nuevo]
│   │   │   ├── schemas.py [Nuevo]
│   │   │   ├── services.py [Nuevo]
│   │   │   └── routes.py [Nuevo]
│   │   └── pacientes/
│   │       ├── __init__.py [Nuevo]
│   │       ├── models.py [Nuevo]
│   │       ├── schemas.py [Nuevo]
│   │       ├── services.py [Nuevo]
│   │       └── routes.py [Nuevo]
└── frontend/
    ├── index.html [Nuevo]
    ├── package.json [Nuevo]
    ├── vite.config.ts [Nuevo]
    ├── tsconfig.json [Nuevo]
    ├── tailwind.config.js [Nuevo]
    ├── postcss.config.js [Nuevo]
    └── src/
        ├── main.tsx [Nuevo]
        ├── App.tsx [Nuevo]
        ├── index.css [Nuevo]
        ├── api/
        │   ├── client.ts [Nuevo]
        │   ├── pacientes.ts [Nuevo]
        │   └── auth.ts [Nuevo]
        ├── components/
        │   ├── layout/
        │   │   └── Layout.tsx [Nuevo]
        │   └── ui/
        │       ├── Button.tsx [Nuevo]
        │       ├── Input.tsx [Nuevo]
        │       ├── Modal.tsx [Nuevo]
        │       └── Badge.tsx [Nuevo]
        ├── context/
        │   └── AuthContext.tsx [Nuevo]
        └── pages/
            ├── SetupWizard.tsx [Nuevo]
            ├── Login.tsx [Nuevo]
            ├── Pacientes/
            │   ├── PacienteList.tsx [Nuevo]
            │   ├── PacienteForm.tsx [Nuevo]
            │   └── PacienteDetail.tsx [Nuevo]
            ├── Expediente/
            │   ├── ExpedienteView.tsx [Nuevo]
            │   ├── ConsultaForm.tsx [Nuevo]
            │   ├── OrdenMedicaForm.tsx [Nuevo]
            │   └── IngresoForm.tsx [Nuevo]
            └── Auditoria/
                └── AuditoriaView.tsx [Nuevo]
```