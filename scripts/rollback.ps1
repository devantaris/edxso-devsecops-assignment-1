$ErrorActionPreference = "Stop"

param(
    [string]$TargetTag = ""
)

$repoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $repoRoot

if (-not $TargetTag) {
    if (-not (Test-Path ".last_deployed_tag")) {
        throw "No .last_deployed_tag file found and no -TargetTag specified."
    }
    $TargetTag = (Get-Content ".last_deployed_tag" -Raw).Trim()
}

$envText = Get-Content ".env" -Raw
$envText = $envText -replace "IMAGE_TAG=[^\r\n]+", "IMAGE_TAG=$TargetTag"
Set-Content -Path ".env" -Value $envText -NoNewline

Write-Host "Rolling back services to IMAGE_TAG=$TargetTag..." -ForegroundColor Yellow
docker compose up -d --no-build
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Start-Sleep -Seconds 5
& "$PSScriptRoot\smoke.ps1"
Write-Host "Rollback to $TargetTag complete." -ForegroundColor Green
