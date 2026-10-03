param(
    [ValidateSet('start', 'stop', 'status', 'logs', 'backup', 'update')]
    [string]$Action = 'start',
    [string]$Version
)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot

function Invoke-Docker {
    & docker @args
    if ($LASTEXITCODE -ne 0) { throw "Docker falló. Revisa el mensaje anterior (código $LASTEXITCODE)." }
}
function Invoke-Compose { Invoke-Docker compose --env-file .env.docker -f compose.yaml @args }
function Backup-Kosmo {
    $backupDir = Join-Path $PSScriptRoot ('backups/' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
    New-Item -ItemType Directory -Path $backupDir -Force | Out-Null
    Invoke-Compose exec -T db pg_dump -U postgres -d kosmo_db -Fc -f /tmp/kosmo-backup.dump
    $dbId = Invoke-Compose ps -q db
    Invoke-Docker cp "${dbId}:/tmp/kosmo-backup.dump" (Join-Path $backupDir 'database.dump')
    Invoke-Compose exec -T backend tar -czf /tmp/kosmo-workspaces.tar.gz -C /workspaces .
    $backendId = Invoke-Compose ps -q backend
    Invoke-Docker cp "${backendId}:/tmp/kosmo-workspaces.tar.gz" (Join-Path $backupDir 'workspaces.tar.gz')
    Copy-Item -LiteralPath .env.docker -Destination (Join-Path $backupDir '.env.docker')
    Write-Host "Respaldo privado: $backupDir"
}

try {
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) { throw 'Instala e inicia Docker Desktop.' }
    $composeVersion = Invoke-Docker compose version --short
    if ($composeVersion -notmatch '^v?(\d+)\.(\d+)' -or [int]$Matches[1] -lt 2 -or ([int]$Matches[1] -eq 2 -and [int]$Matches[2] -lt 24)) {
        throw 'Actualiza Docker Compose a la versión 2.24 o superior.'
    }
    $dockerOs = Invoke-Docker info --format '{{.OSType}}'
    if ($dockerOs -ne 'linux') { throw 'Docker debe ejecutar contenedores Linux.' }
    if (-not (Test-Path -LiteralPath .env.docker)) {
        if ($Action -ne 'start') { throw 'Primero ejecuta: .\kosmo.ps1 -Action start' }
        Write-Host 'Generando configuración privada para esta instalación...'
        $config = Invoke-Docker run --rm --mount "type=bind,source=$PSScriptRoot,target=/installer,readonly" python:3.12-alpine python /installer/configure.py
        [IO.File]::WriteAllLines((Join-Path $PSScriptRoot '.env.docker'), [string[]]$config, [Text.UTF8Encoding]::new($false))
        $config = $null
    }
    Invoke-Docker run --rm --mount "type=bind,source=$PSScriptRoot,target=/installer,readonly" python:3.12-alpine python /installer/configure.py --validate
    switch ($Action) {
        start { Invoke-Compose pull --policy missing; Invoke-Compose up -d --wait --wait-timeout 600 }
        stop { Invoke-Compose down }
        status { Invoke-Compose ps -a }
        logs { Invoke-Compose logs --tail 100 --follow frontend backend codegen-init }
        backup { Backup-Kosmo }
        update {
            if ($Version -notmatch '^[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,127}$') { throw 'Uso: .\kosmo.ps1 -Action update -Version v1.0.1' }
            Backup-Kosmo
            $previousVersion = $env:KOSMO_VERSION
            try {
                $env:KOSMO_VERSION = $Version
                Invoke-Compose pull
                Invoke-Compose run --rm --no-deps codegen-init
            } finally { $env:KOSMO_VERSION = $previousVersion }
            Copy-Item -LiteralPath .env.docker -Destination .env.docker.previous
            $config = (Get-Content -LiteralPath .env.docker.previous) -replace '^KOSMO_VERSION=.*$', "KOSMO_VERSION=$Version"
            [IO.File]::WriteAllLines((Join-Path $PSScriptRoot '.env.docker'), [string[]]$config, [Text.UTF8Encoding]::new($false))
            Invoke-Compose up -d --wait --wait-timeout 600 --force-recreate
        }
    }
    if ($Action -in @('start', 'update')) {
        $portLine = Get-Content -LiteralPath .env.docker | Where-Object { $_ -match '^KOSMO_PORT=' }
        $port = ($portLine -split '=', 2)[1]
        Write-Host "`nKOSMO listo: http://localhost:$port"
    }
} catch {
    Write-Error $_
    exit 1
}
