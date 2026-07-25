# Persistencia, Versionado y Consistencia

La plataforma ya conserva contexto en Supabase. Mantén los documentos de diseño versionados e inmutables; una fila “actual” solo apunta a una versión. Esto permite auditoría, reintentos y detectar que un upstream cambió durante la generación.

## Modelo lógico

| Entidad | Responsabilidad |
|---|---|
| `agent_runs` | ejecución, modelo, actor, snapshots, estado y telemetría. |
| `artifact_versions` | contenido inmutable de cada artefacto y su hash. |
| `design_artifacts` | puntero por spec a versiones de Markdown, JSON, research y review. |
| `design_reviews` | puntuación, brechas y decisión por intento. |
| `artifact_dependencies` | versiones upstream usadas por cada diseño. |

## Esquema SQL orientativo

```sql
create table agent_runs (
  id uuid primary key,
  project_id uuid not null,
  spec_id uuid not null,
  phase text not null check (phase = 'design'),
  status text not null check (status in ('running', 'blocked', 'completed', 'failed')),
  model_provider text not null,
  model_name text not null,
  context_hash text not null,
  created_at timestamptz not null default now(),
  completed_at timestamptz
);

create table artifact_versions (
  id uuid primary key,
  spec_id uuid not null,
  artifact_key text not null check (artifact_key in ('design_markdown', 'design_json', 'research', 'design_review')),
  version integer not null,
  content jsonb not null,
  sha256 text not null,
  created_by_run_id uuid references agent_runs(id),
  created_at timestamptz not null default now(),
  unique (spec_id, artifact_key, version)
);

create table design_reviews (
  id uuid primary key,
  spec_id uuid not null,
  design_json_version integer not null,
  attempt smallint not null check (attempt between 1 and 3),
  status text not null check (status in ('passed', 'repair', 'blocked', 'failed')),
  score numeric(5,2),
  findings jsonb not null default '[]'::jsonb,
  created_at timestamptz not null default now()
);
```

Guarda Markdown como `{ "markdown": "..." }` y JSON semántico como el objeto validado. RLS debe permitir leer artefactos solo a miembros del proyecto y escribirlos únicamente al servicio de agentes. El contenido de prompts, secretos y razonamiento interno no se almacena en estas tablas.

## Condición de finalización atómica

La transacción de `finalize_design` debe comprobar simultáneamente que:

1. el review `passed` referencia la última versión de `design_json`;
2. la versión de requisitos y los hashes upstream son iguales a los usados por el run;
3. ninguna otra finalización ya actualizó la spec;
4. la spec cambia de `requirements-approved` a `design-generated`.

Si cualquier condición falla, el diseño queda como borrador auditado y el agente debe regenerar con la nueva instantánea.
