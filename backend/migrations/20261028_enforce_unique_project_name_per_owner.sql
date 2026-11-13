-- Migración: Unicidad del nombre de proyecto por usuario para proyectos activos
-- Previene que un mismo usuario tenga múltiples proyectos activos con el mismo nombre (insensible a mayúsculas y espacios).

CREATE UNIQUE INDEX IF NOT EXISTS uq_projects_owner_active_name
ON projects (owner_id, LOWER(TRIM(name)))
WHERE deleted_at IS NULL;
