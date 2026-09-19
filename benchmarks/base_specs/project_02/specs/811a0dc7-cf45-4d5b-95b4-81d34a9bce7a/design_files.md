```text
src/
├── backend/
│   ├── pyproject.toml [Nuevo]
│   ├── uv.lock [Nuevo]
│   ├── backend/
│   │   ├── __init__.py [Nuevo]
│   │   ├── main.py [Nuevo]
│   │   ├── database.py [Nuevo]
│   │   ├── core/
│   │   │   ├── __init__.py [Nuevo]
│   │   │   ├── security.py [Nuevo]
│   │   │   └── deps.py [Nuevo]
│   │   └── identity_access/
│   │       ├── __init__.py [Nuevo]
│   │       ├── models.py [Nuevo]
│   │       ├── schemas.py [Nuevo]
│   │       ├── services.py [Nuevo]
│   │       └── routes.py [Nuevo]
│   └── app.db [Nuevo]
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
        │   └── auth.ts [Nuevo]
        ├── context/
        │   └── AuthContext.tsx [Nuevo]
        ├── components/
        │   ├── ProtectedRoute.tsx [Nuevo]
        │   └── RoleGate.tsx [Nuevo]
        └── pages/
            ├── SetupWizardPage.tsx [Nuevo]
            ├── LoginPage.tsx [Nuevo]
            ├── UsersPage.tsx [Nuevo]
            ├── RolesPage.tsx [Nuevo]
            ├── SecurityPolicyPage.tsx [Nuevo]
            └── DashboardPage.tsx [Nuevo]
```