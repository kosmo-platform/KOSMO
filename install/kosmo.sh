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
config_value() { sed -n "s/^$1=//p" .env.docker | tr -d '\r' | tail -n 1; }
start_kosmo() {
  local requested="${1:-}" channel="${2:-}" target current changing=false daemon runners volume_name
  # macOS Bash 3.2 treats an empty array as unset under `set -u`.
  # Empty positional arguments are safe on both old and modern Bash.
  set --
  [[ -z "$requested" ]] || set -- --version "$requested"
  target="$(docker run --rm --mount "type=bind,source=$INSTALL_DIR,target=/installer,readonly" python:3.12-alpine python /installer/release.py "$@")"
  [[ "$target" =~ ^[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,127}$ ]] || fail 'El CD no devolvió una versión válida.'
  current="$(config_value KOSMO_VERSION)"
  [[ "$target" == "$current" ]] || changing=true
  if [[ "$changing" == true ]]; then
    daemon="$(compose ps --status running -q codegen-daemon)"
    if [[ -n "$daemon" ]]; then
      runners="$(compose exec -T codegen-daemon docker ps -q)"
      [[ -z "$runners" ]] || fail 'Hay una generación en curso. Espera a que termine y vuelve a iniciar.'
    fi
    # Compose's project name is validated by configure.py and stable across updates.
    volume_name="$(config_value KOSMO_PROJECT)_postgres_data"
    if docker volume ls --format '{{.Name}}' | { found=false; while IFS= read -r name; do [[ "$name" != "$volume_name" ]] || found=true; done; [[ "$found" == true ]]; }; then
      compose up -d --wait --wait-timeout 180 db codegen-daemon backend
      backup
    fi
    printf 'Actualizando KOSMO a %s...\n' "$target"
  fi
  KOSMO_VERSION="$target" compose pull --policy missing
  KOSMO_VERSION="$target" compose up -d --wait --wait-timeout 180 db codegen-daemon
  KOSMO_VERSION="$target" compose run --rm --no-deps codegen-init
  if [[ "$changing" == true || -n "$channel" ]]; then
    cp .env.docker .env.docker.previous
    sed "s/^KOSMO_VERSION=.*/KOSMO_VERSION=$target/" .env.docker.previous > .env.docker
    if [[ -n "$channel" ]]; then
      if [[ -n "$(config_value KOSMO_UPDATE_CHANNEL)" ]]; then
        sed "s/^KOSMO_UPDATE_CHANNEL=.*/KOSMO_UPDATE_CHANNEL=$channel/" .env.docker > .env.docker.tmp
        mv .env.docker.tmp .env.docker
      else
        printf 'KOSMO_UPDATE_CHANNEL=%s\n' "$channel" >> .env.docker
      fi
    fi
    chmod 600 .env.docker
  fi
  compose up -d --wait --wait-timeout 600
  printf 'Versión instalada: %s\n' "$target"
}

case "$ACTION" in
  start)
    start_kosmo
    ;;
  stop) compose down ;;
  status) compose ps -a ;;
  logs) compose logs --tail 100 --follow frontend backend codegen-init ;;
  backup) backup ;;
  update)
    VERSION="${2:-latest}"
    CHANNEL=pinned
    [[ "$VERSION" != latest && "$VERSION" != edge ]] || CHANNEL="$VERSION"
    start_kosmo "$VERSION" "$CHANNEL"
    ;;
  *) fail 'Acciones: start, stop, status, logs, backup, update VERSION' ;;
esac
if [[ "$ACTION" == start || "$ACTION" == update ]]; then
  PORT="$(sed -n 's/^KOSMO_PORT=//p' .env.docker | tr -d '\r')"
  printf '\nKOSMO listo: http://localhost:%s\n' "${PORT:-3000}"
fi
