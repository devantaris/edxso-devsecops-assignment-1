$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $repoRoot

$sha = (git rev-parse --short HEAD 2>$null)
if (-not $sha) { $sha = "local-" + (Get-Date -Format "yyyyMMddHHmmss") }

# Record current IMAGE_TAG so rollback can restore it immediately
$envText = Get-Content ".env" -Raw
if ($envText -match "IMAGE_TAG=([^\r\n]+)") {
    Set-Content -Path ".last_deployed_tag" -Value $matches[1].Trim()
}

$envText = $envText -replace "IMAGE_TAG=[^\r\n]+", "IMAGE_TAG=$sha"
Set-Content -Path ".env" -Value $envText -NoNewline

Write-Host "Deploying tag $sha..." -ForegroundColor Cyan
docker compose build api worker reconciler probe
if ($LASTEXITCODE -ne 0) { throw "Build failed" }

docker compose up -d
if ($LASTEXITCODE -ne 0) { throw "Deploy failed" }

Start-Sleep -Seconds 5
try {
    & "$PSScriptRoot\smoke.ps1"
    Write-Host "Deploy $sha verified and live." -ForegroundColor Green
} catch {
    Write-Host "Smoke check failed! Triggering automatic rollback..." -ForegroundColor Red
    & "$PSScriptRoot\rollback.ps1"
    throw
}
