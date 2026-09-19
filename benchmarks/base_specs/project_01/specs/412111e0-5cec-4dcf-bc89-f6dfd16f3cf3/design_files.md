```text
src/
├── backend/
│   ├── pyproject.toml [Nuevo]
│   ├── uv.lock [Nuevo]
│   └── backend/
│       ├── __init__.py [Nuevo]
│       ├── main.py [Nuevo]
│       ├── database.py [Nuevo]
│       └── pacientes_propietarios/ [Nuevo]
│           ├── __init__.py [Nuevo]
│           ├── models.py [Nuevo]
│           ├── schemas.py [Nuevo]
│           ├── services.py [Nuevo]
│           └── routes.py [Nuevo]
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
        │   └── pacientes.ts [Nuevo]
        ├── types/
        │   └── index.ts [Nuevo]
        ├── components/
        │   ├── layout/
        │   │   └── AppLayout.tsx [Nuevo]
        │   └── pacientes/
        │       ├── PacienteForm.tsx [Nuevo]
        │       ├── PropietarioForm.tsx [Nuevo]
        │       ├── PacienteSearch.tsx [Nuevo]
        │       ├── PacienteCard.tsx [Nuevo]
        │       └── FichaPaciente.tsx [Nuevo]
        ├── pages/
        │   ├── SetupWizard.tsx [Nuevo]
        │   ├── PacientesPage.tsx [Nuevo]
        │   ├── PacienteDetailPage.tsx [Nuevo]
        │   └── PropietariosPage.tsx [Nuevo]
        └── context/
            └── AuthContext.tsx [Nuevo]
```