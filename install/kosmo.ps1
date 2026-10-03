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
function Get-ConfigValue([string]$Key, [string]$Default) {
    $line = Get-Content -LiteralPath .env.docker | Where-Object { $_ -match "^$Key=" } | Select-Object -Last 1
    if ($null -eq $line) { return $Default }
    return ($line -split '=', 2)[1].Trim().Trim('"').Trim("'")
}
function Start-Kosmo([string]$Requested, [string]$Channel) {
    $releaseArgs = @('run', '--rm', '--mount', "type=bind,source=$PSScriptRoot,target=/installer,readonly", 'python:3.12-alpine', 'python', '/installer/release.py')
    if ($Requested) { $releaseArgs += @('--version', $Requested) }
    $target = (Invoke-Docker @releaseArgs | Select-Object -Last 1).Trim()
    if ($target -notmatch '^[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,127}$') { throw 'El CD no devolvió una versión válida.' }
    $current = Get-ConfigValue 'KOSMO_VERSION' ''
    $changing = $target -ne $current
    if ($changing) {
        $daemon = Invoke-Compose ps --status running -q codegen-daemon
        if ($daemon) {
            $runners = Invoke-Compose exec -T codegen-daemon docker ps -q
            if ($runners) { throw 'Hay una generación en curso. Espera a que termine y vuelve a iniciar.' }
        }
        $composeConfig = (Invoke-Compose config --format json | Out-String) | ConvertFrom-Json
        $volumeName = $composeConfig.volumes.postgres_data.name
        $volumes = @(Invoke-Docker volume ls --format '{{.Name}}')
        if ($volumes -contains $volumeName) {
            # Bring up the existing delivery to make a backup even after stop/down.
            Invoke-Compose up -d --wait --wait-timeout 180 db codegen-daemon backend
            Backup-Kosmo
        }
        Write-Host "Actualizando KOSMO a $target..."
    }
    $previousVersion = $env:KOSMO_VERSION
    try {
        $env:KOSMO_VERSION = $target
        Invoke-Compose pull --policy missing
        Invoke-Compose up -d --wait --wait-timeout 180 db codegen-daemon
        # Load the immutable runner before switching the backend to the new delivery.
        Invoke-Compose run --rm --no-deps codegen-init
    } finally { $env:KOSMO_VERSION = $previousVersion }
    if ($changing -or $Channel) {
        Copy-Item -LiteralPath .env.docker -Destination .env.docker.previous
        $config = (Get-Content -LiteralPath .env.docker) -replace '^KOSMO_VERSION=.*$', "KOSMO_VERSION=$target"
        if ($Channel) {
            if ($config -match '^KOSMO_UPDATE_CHANNEL=') {
                $config = $config -replace '^KOSMO_UPDATE_CHANNEL=.*$', "KOSMO_UPDATE_CHANNEL=$Channel"
            } else { $config += "KOSMO_UPDATE_CHANNEL=$Channel" }
        }
        [IO.File]::WriteAllLines((Join-Path $PSScriptRoot '.env.docker'), [string[]]$config, [Text.UTF8Encoding]::new($false))
        $config = $null
    }
    Invoke-Compose up -d --wait --wait-timeout 600
    Write-Host "Versión instalada: $target"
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
        start { Start-Kosmo '' '' }
        stop { Invoke-Compose down }
        status { Invoke-Compose ps -a }
        logs { Invoke-Compose logs --tail 100 --follow frontend backend codegen-init }
        backup { Backup-Kosmo }
        update {
            if (-not $Version) { $Version = 'latest' }
            $channel = 'pinned'
            if ($Version -in @('latest', 'edge')) { $channel = $Version }
            Start-Kosmo $Version $channel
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
