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

Write-Host "Waiting for API edge health check..." -ForegroundColor Cyan
for ($i = 0; $i -lt 30; $i++) {
    try {
        $h = Invoke-RestMethod -Uri "http://localhost:8080/api/health" -TimeoutSec 2
        if ($h.status -eq "ok") { break }
    } catch {}
    Start-Sleep -Seconds 2
}

& "$PSScriptRoot\smoke.ps1"
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$demoPw = (Get-Content ".env" | Where-Object { $_ -match "^DEMO_USER_PASSWORD=" } | Select-Object -First 1) -replace "^DEMO_USER_PASSWORD=", ""

Write-Host ""
Write-Host "Stack is running and smoke-tested:" -ForegroundColor Green
Write-Host "  Studio UI:   http://localhost:8080"
Write-Host "  Grafana:     http://127.0.0.1:3000"
Write-Host "  Prometheus:  http://127.0.0.1:9090/alerts"
Write-Host ""
Write-Host "Sign in right away:" -ForegroundColor Cyan
Write-Host "  1) Click 'Create account' on http://localhost:8080 for 10 fresh trial credits, OR"
Write-Host "  2) Click 'Fill Alice' (alice@fictional.edxso.demo) with DEMO_USER_PASSWORD: $demoPw"
Write-Host ""
Write-Host "Run full verification suites:" -ForegroundColor Cyan
Write-Host "  python scripts/verify_part_a.py   # idempotency, retries, refunds, SIGKILL recovery"
Write-Host "  python scripts/verify_part_b.py   # Postgres RLS, Nginx 429/403, RBAC, alerts"
