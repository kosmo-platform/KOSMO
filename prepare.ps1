# KOSMO — Asistente de Preparación Zero-Config para Windows
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot

$pythonCmd = $null
if (Get-Command python -ErrorAction SilentlyContinue) {
    $pythonCmd = 'python'
} elseif (Get-Command py -ErrorAction SilentlyContinue) {
    $pythonCmd = 'py'
} elseif (Get-Command python3 -ErrorAction SilentlyContinue) {
    $pythonCmd = 'python3'
}

if (-not $pythonCmd) {
    Write-Error "No se encontró Python instalado en el sistema. Por favor instala Python 3.9 o superior."
    exit 1
}

& $pythonCmd (Join-Path $PSScriptRoot 'prepare.py') @args
exit $LASTEXITCODE
