#!/usr/bin/env bash
set -euo pipefail
INSTALL_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$INSTALL_DIR"
ACTION="${1:-start}"

fail() { printf '%s\n' "$*" >&2; exit 1; }
command -v docker >/dev/null || fail 'Instala Docker Desktop (Windows/Mac) o Docker Engine + Compose (Linux).'
COMPOSE_VERSION="$(docker compose version --short)" || fail 'Falta el plugin Docker Compose.'
[[ "$COMPOSE_VERSION" =~ ^v?([0-9]+)\.([0-9]+) ]] || fail 'No se pudo comprobar la versión de Docker Compose.'
(( BASH_REMATCH[1] >= 2 && (BASH_REMATCH[1] > 2 || BASH_REMATCH[2] >= 24) )) || fail 'Actualiza Docker Compose a la versión 2.24 o superior.'
DOCKER_OS="$(docker info --format '{{.OSType}}' 2>/dev/null)" || fail 'Inicia Docker y verifica que tu usuario tenga permiso para utilizarlo.'
[[ "$DOCKER_OS" == linux ]] || fail 'Docker debe ejecutar contenedores Linux.'
if [[ ! -f .env.docker ]]; then
  [[ "$ACTION" == start ]] || fail 'Primero ejecuta: bash kosmo.sh start'
  printf '%s\n' 'Generando configuración privada para esta instalación...'
  CONFIG="$(docker run --rm --mount "type=bind,source=$INSTALL_DIR,target=/installer,readonly" python:3.12-alpine python /installer/configure.py)"
  (umask 077; printf '%s\n' "$CONFIG" > .env.docker)
  unset CONFIG
fi

docker run --rm --mount "type=bind,source=$INSTALL_DIR,target=/installer,readonly" python:3.12-alpine python /installer/configure.py --validate

compose() { docker compose --env-file .env.docker -f compose.yaml "$@"; }
backup() {
  local backup_dir="backups/$(date +%Y%m%d-%H%M%S)"
  mkdir -p "$backup_dir"
  chmod 700 "$backup_dir"
  compose exec -T db pg_dump -U postgres -d kosmo_db -Fc -f /tmp/kosmo-backup.dump
  docker cp "$(compose ps -q db):/tmp/kosmo-backup.dump" "$backup_dir/database.dump"
  compose exec -T backend tar -czf /tmp/kosmo-workspaces.tar.gz -C /workspaces .
  docker cp "$(compose ps -q backend):/tmp/kosmo-workspaces.tar.gz" "$backup_dir/workspaces.tar.gz"
  cp .env.docker "$backup_dir/.env.docker"
  printf 'Respaldo privado: %s\n' "$backup_dir"
}

case "$ACTION" in
  start)
    compose pull --policy missing
    compose up -d --wait --wait-timeout 600
    ;;
  stop) compose down ;;
  status) compose ps -a ;;
  logs) compose logs --tail 100 --follow frontend backend codegen-init ;;
  backup) backup ;;
  update)
    VERSION="${2:-}"
    [[ "$VERSION" =~ ^[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,127}$ ]] || fail 'Uso: bash kosmo.sh update v1.0.1'
    backup
    # Download first; keep the old config if a version does not exist.
    KOSMO_VERSION="$VERSION" compose pull
    KOSMO_VERSION="$VERSION" compose run --rm --no-deps codegen-init
    cp .env.docker .env.docker.previous
    sed "s/^KOSMO_VERSION=.*/KOSMO_VERSION=$VERSION/" .env.docker.previous > .env.docker
    chmod 600 .env.docker
    compose up -d --wait --wait-timeout 600 --force-recreate
    ;;
  *) fail 'Acciones: start, stop, status, logs, backup, update VERSION' ;;
esac
if [[ "$ACTION" == start || "$ACTION" == update ]]; then
  PORT="$(sed -n 's/^KOSMO_PORT=//p' .env.docker | tr -d '\r')"
  printf '\nKOSMO listo: http://localhost:%s\n' "${PORT:-3000}"
fi
