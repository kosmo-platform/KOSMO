```text
src/
├── backend/
│   ├── pyproject.toml [Nuevo]
│   ├── uv.lock [Nuevo]
│   └── backend/
│       ├── __init__.py [Nuevo]
│       ├── main.py [Nuevo]
│       ├── database.py [Nuevo]
│       └── catalogo_productos/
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
        │   └── client.ts [Nuevo]
        ├── types/
        │   └── catalogo.ts [Nuevo]
        ├── components/
        │   ├── ProductoForm.tsx [Nuevo]
        │   ├── ProductoList.tsx [Nuevo]
        │   ├── CategoriaForm.tsx [Nuevo]
        │   ├── StockBadge.tsx [Nuevo]
        │   └── AjusteInventarioModal.tsx [Nuevo]
        └── pages/
            ├── ProductosPage.tsx [Nuevo]
            ├── CategoriasPage.tsx [Nuevo]
            ├── InventarioPage.tsx [Nuevo]
            └── ImportarCatalogoPage.tsx [Nuevo]
```