```text
src/
├── backend/
│   ├── pyproject.toml [Nuevo]
│   ├── uv.lock [Nuevo]
│   └── backend/
│       ├── __init__.py [Nuevo]
│       ├── main.py [Nuevo]
│       ├── database.py [Nuevo]
│       └── catalogo_productos/ [Nuevo]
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
        │   └── catalogo.ts [Nuevo]
        ├── types/
        │   └── catalogo.ts [Nuevo]
        ├── components/
        │   ├── ProductForm.tsx [Nuevo]
        │   ├── ProductTable.tsx [Nuevo]
        │   ├── CategoryTree.tsx [Nuevo]
        │   ├── PresentationForm.tsx [Nuevo]
        │   ├── PriceForm.tsx [Nuevo]
        │   ├── ExcelUpload.tsx [Nuevo]
        │   └── SearchBar.tsx [Nuevo]
        └── pages/
            ├── ProductosPage.tsx [Nuevo]
            ├── CategoriasPage.tsx [Nuevo]
            ├── CargaMasivaPage.tsx [Nuevo]
            └── ConsultaProductoPage.tsx [Nuevo]
```