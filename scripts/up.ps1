$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $repoRoot

if (-not (Test-Path ".env")) {
    Write-Host "Creating local .env from .env.example with random generated secrets..." -ForegroundColor Cyan
    $content = Get-Content ".env.example" -Raw
    $rand = {
        $bytes = New-Object byte[] 24
        [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
        return ([System.BitConverter]::ToString($bytes) -replace "-", "").ToLower()
    }
    $content = $content -replace "change-me-postgres-admin-password", (& $rand)
    $content = $content -replace "change-me-app-db-password", (& $rand)
    $content = $content -replace "change-me-redis-password", (& $rand)
    $content = $content -replace "change-me-generate-at-least-32-random-bytes-here", ((& $rand) + (& $rand))
    $content = $content -replace "change-me-fictional-demo-password", "DemoStudio!2026"
    $content = $content -replace "change-me-synthetic-probe-password", (& $rand)
    $content = $content -replace "change-me-grafana-password", "admin-local-only"
    Set-Content -Path ".env" -Value $content -NoNewline
    Write-Host "Generated .env (gitignored). Do not commit this file." -ForegroundColor Green
}

docker compose up -d --build
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "Stack is up:" -ForegroundColor Green
Write-Host "  App (Edge):  http://localhost:8080"
Write-Host "  Prometheus:  http://localhost:9090"
Write-Host "  Grafana:     http://localhost:3000"
